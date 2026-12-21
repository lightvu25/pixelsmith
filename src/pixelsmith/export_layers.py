"""Level 3 Layered PNG Export, Closed Manifest Schema & Isolated Export-Root Security (M3-A)."""
from __future__ import annotations

import errno
import io
import json
import os
import posixpath
import re
import secrets
import stat
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw

from . import __version__
from .anatomy import (
    SpecError,
    check_closed_keys,
    check_no_approval_keys,
    establish_trusted_workspace_root,
    is_int_strict,
    is_num_strict,
    is_symlink_or_junction,
    resolve_contained_file,
    validate_rel_posix_syntax,
    verify_entry_contained,
)
from .grid import Grid
from .safety import StagedPackagePublisher
from .palette import to_hex

MANIFEST_SCHEMA = "pixelsmith-layer-manifest/1"

_MANIFEST_TOP_REQ = {
    "schema",
    "app",
    "version",
    "name",
    "size",
    "ppu",
    "loop",
    "pivot",
    "direction",
    "palette",
    "layers",
    "frames",
}
_MANIFEST_TOP_OPT = {"pivot_norm_unity", "normal_sheet", "split_vfx", "body_normal_sheet", "combat_events"}
_MANIFEST_SPLIT_VFX_REQ = {"vfx_back", "body", "vfx_front"}
_COMBAT_EVENTS_TOP_REQ = {
    "schema",
    "name",
    "canvas_size",
    "ground_y",
    "ground_offset_from_bottom_px",
    "ground_pivot_norm_unity",
    "hit_frames",
    "vfx_layers",
    "frames",
}
_COMBAT_EVENTS_FRAME_REQ = {
    "index",
    "id",
    "duration_ms",
    "kind",
    "events",
    "hitstop_ms",
    "impact_xy",
    "recoil_px",
    "screen_shake",
}
_MANIFEST_SIZE_REQ = {"w", "h"}
_MANIFEST_LAYER_REQ = {"id", "name", "z", "visible", "opacity"}
_MANIFEST_FRAME_REQ = {"index", "id", "kind", "duration_ms", "events", "flattened_png", "layer_pngs"}
_MANIFEST_FRAME_OPT = {"normal_png"}
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_POSIX_ESCAPE_ERRNOS = {errno.ELOOP, getattr(errno, "EMLINK", errno.ELOOP), errno.ENOTDIR}

# Optional deterministic test hooks (always None in production) used by R55-19i/R55-19j tests.
_TEST_HOOK_BEFORE_RECHECK = None
_TEST_HOOK_AFTER_RECHECK = None


def _abs_str(path: Path | str) -> str:
    raw = os.fspath(path)
    if hasattr(os, "abspath"):
        return str(os.abspath(raw))
    return os.path.abspath(raw)


def _use_posix_dir_fd() -> bool:
    return sys.platform != "win32" and getattr(os, "name", "posix") == "posix"


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Closed Manifest Builder, Deterministic Serializer & Strict Validator
# ---------------------------------------------------------------------------


def build_manifest_dict(
    spec: Any,
    frames: Sequence[Any],
    *,
    normal_maps: bool = False,
    split_vfx: bool = False,
    body_normal_sheet: Optional[bool] = None,
    combat_events: bool = False,
) -> Dict[str, Any]:
    """Build a closed pixelsmith-layer-manifest/1 dictionary from resolved M2 frames."""
    lspec = spec.layers_spec
    if lspec is None:
        raise SpecError("layers_spec is required for layered manifest", code="invalid-spec-field")
    g0 = frames[0].grid
    pivot_norm = [0.5, 0.0] if spec.pivot == "bottom" else [0.5, 0.5]
    layers_meta = [
        {
            "id": ld.id,
            "name": ld.name,
            "z": int(ld.z),
            "visible": bool(ld.visible),
            "opacity": int(ld.opacity),
        }
        for ld in lspec.layers
    ]
    frames_meta = []
    for idx, fr in enumerate(frames):
        f_entry: Dict[str, Any] = {
            "index": int(idx),
            "id": str(fr.spec.id),
            "kind": str(fr.spec.kind),
            "duration_ms": int(fr.spec.duration_ms),
            "events": [str(ev) for ev in fr.spec.events],
            "flattened_png": f"frames/{spec.name}_{idx:02d}.png",
            "layer_pngs": {ld.id: f"layers/{ld.id}/frame_{idx:03d}.png" for ld in lspec.layers},
        }
        if normal_maps:
            f_entry["normal_png"] = f"frames/{spec.name}_{idx:02d}_normal.png"
        frames_meta.append(f_entry)
    manifest: Dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "app": "pixelsmith",
        "version": str(__version__),
        "name": str(spec.name),
        "size": {"w": int(g0.width), "h": int(g0.height)},
        "ppu": int(spec.ppu),
        "loop": bool(spec.loop),
        "pivot": str(spec.pivot),
        "pivot_norm_unity": pivot_norm,
        "direction": str(spec.direction),
        "palette": [to_hex(c) for c in g0.palette],
        "layers": layers_meta,
        "frames": frames_meta,
    }
    if normal_maps:
        manifest["normal_sheet"] = f"{spec.name}_normal.png"
    if split_vfx:
        manifest["split_vfx"] = {
            "vfx_back": f"{spec.name}_vfx_back.png",
            "body": f"{spec.name}_body.png",
            "vfx_front": f"{spec.name}_vfx_front.png",
        }
        include_bn = bool(normal_maps) if body_normal_sheet is None else bool(body_normal_sheet)
        if include_bn:
            manifest["body_normal_sheet"] = f"{spec.name}_body_normal.png"
    if combat_events:
        manifest["combat_events"] = f"{spec.name}_combat_events.json"
    return validate_manifest_dict(manifest)


def serialize_manifest(manifest_dict: Dict[str, Any]) -> bytes:
    """Deterministically serialize a validated manifest dictionary to UTF-8 JSON bytes."""
    return (json.dumps(manifest_dict, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def validate_manifest_dict(raw: Any) -> Dict[str, Any]:
    """Validate closed pixelsmith-layer-manifest/1 schema strictly (rejecting bool-as-int and '..')."""
    check_no_approval_keys(raw, err_cls=SpecError)
    obj = check_closed_keys(raw, _MANIFEST_TOP_REQ, _MANIFEST_TOP_OPT, "manifest.json", err_cls=SpecError)

    if obj["schema"] != MANIFEST_SCHEMA:
        raise SpecError(
            f"invalid-spec-field: manifest schema must be {MANIFEST_SCHEMA!r}",
            code="invalid-spec-field",
        )
    if obj["app"] != "pixelsmith":
        raise SpecError("invalid-spec-field: manifest app must be 'pixelsmith'", code="invalid-spec-field")
    if not isinstance(obj["version"], str) or not obj["version"].strip():
        raise SpecError("invalid-spec-field: manifest version must be a non-empty string", code="invalid-spec-field")
    if not isinstance(obj["name"], str) or not obj["name"].strip():
        raise SpecError("invalid-spec-field: manifest name must be a non-empty string", code="invalid-spec-field")

    size_obj = check_closed_keys(obj["size"], _MANIFEST_SIZE_REQ, set(), "manifest.size", err_cls=SpecError)
    w, h = size_obj["w"], size_obj["h"]
    if not is_int_strict(w) or not is_int_strict(h):
        raise SpecError("invalid-field-type: manifest.size.{w,h} must be integers", code="invalid-field-type")
    if w < 1 or h < 1:
        raise SpecError("invalid-spec-field: manifest.size dimensions must be >= 1", code="invalid-spec-field")

    if not is_int_strict(obj["ppu"]):
        raise SpecError("invalid-field-type: manifest.ppu must be an integer", code="invalid-field-type")
    if obj["ppu"] < 1:
        raise SpecError("invalid-spec-field: manifest.ppu must be >= 1", code="invalid-spec-field")

    if not isinstance(obj["loop"], bool):
        raise SpecError("invalid-field-type: manifest.loop must be boolean", code="invalid-field-type")

    pivot = obj["pivot"]
    if not isinstance(pivot, str):
        raise SpecError("invalid-field-type: manifest.pivot must be string", code="invalid-field-type")
    if pivot not in ("bottom", "center"):
        raise SpecError(f"invalid-spec-field: invalid manifest.pivot {pivot!r}", code="invalid-spec-field")

    if "pivot_norm_unity" in obj:
        pnorm = obj["pivot_norm_unity"]
        if not isinstance(pnorm, list) or len(pnorm) != 2 or not all(is_num_strict(v) for v in pnorm):
            raise SpecError(
                "invalid-field-type: manifest.pivot_norm_unity must be [float, float]",
                code="invalid-field-type",
            )
        expected_norm = [0.5, 0.0] if pivot == "bottom" else [0.5, 0.5]
        if [float(pnorm[0]), float(pnorm[1])] != expected_norm:
            raise SpecError(
                f"invalid-spec-field: pivot_norm_unity {pnorm!r} disagrees with pivot {pivot!r}",
                code="invalid-spec-field",
            )

    direction = obj["direction"]
    if not isinstance(direction, str):
        raise SpecError("invalid-field-type: manifest.direction must be string", code="invalid-field-type")
    if direction not in ("forward", "pingpong"):
        raise SpecError(f"invalid-spec-field: invalid manifest.direction {direction!r}", code="invalid-spec-field")

    palette = obj["palette"]
    if not isinstance(palette, list) or not palette:
        raise SpecError("invalid-spec-field: manifest.palette must be a non-empty list", code="invalid-spec-field")
    for idx_c, hex_c in enumerate(palette):
        if not isinstance(hex_c, str):
            raise SpecError(f"invalid-field-type: palette[{idx_c}] must be string", code="invalid-field-type")
        if not _HEX_COLOR_RE.fullmatch(hex_c):
            raise SpecError(f"invalid-spec-field: invalid palette hex {hex_c!r}", code="invalid-spec-field")

    raw_layers = obj["layers"]
    if not isinstance(raw_layers, list) or not raw_layers:
        raise SpecError("invalid-spec-field: manifest.layers must be a non-empty list", code="invalid-spec-field")
    seen_lids: Set[str] = set()
    seen_zs: Set[int] = set()
    prev_z: Optional[int] = None
    for idx_l, raw_l in enumerate(raw_layers):
        lobj = check_closed_keys(raw_l, _MANIFEST_LAYER_REQ, set(), f"manifest.layers[{idx_l}]", err_cls=SpecError)
        lid = lobj["id"]
        lname = lobj["name"]
        lz = lobj["z"]
        lvis = lobj["visible"]
        lopa = lobj["opacity"]
        if not isinstance(lid, str) or not lid or not isinstance(lname, str):
            raise SpecError(
                f"invalid-field-type: manifest.layers[{idx_l}].{{id,name}} must be strings",
                code="invalid-field-type",
            )
        segs_id = validate_rel_posix_syntax(lid, max_leading_up=0, err_cls=SpecError)
        if len(segs_id) != 1:
            raise SpecError(f"invalid-relative-path: layer id {lid!r} must be a single segment", code="invalid-relative-path")
        if lid in seen_lids:
            raise SpecError(f"duplicate-rule-id: duplicate layer id {lid!r}", code="duplicate-rule-id")
        if not is_int_strict(lz):
            raise SpecError(f"invalid-field-type: manifest.layers[{idx_l}].z must be integer", code="invalid-field-type")
        if lz in seen_zs:
            raise SpecError(f"duplicate-layer-z: duplicate z={lz} in manifest", code="duplicate-layer-z")
        if prev_z is not None and lz <= prev_z:
            raise SpecError(
                f"invalid-spec-field: manifest.layers must be ordered by strictly ascending z ({prev_z} -> {lz})",
                code="invalid-spec-field",
            )
        if not isinstance(lvis, bool):
            raise SpecError(f"invalid-field-type: manifest.layers[{idx_l}].visible must be bool", code="invalid-field-type")
        if not is_int_strict(lopa):
            raise SpecError(f"invalid-field-type: manifest.layers[{idx_l}].opacity must be int", code="invalid-field-type")
        if lopa != 255:
            raise SpecError(f"unsupported-layer-opacity: opacity={lopa} (must be 255)", code="unsupported-layer-opacity")
        seen_lids.add(lid)
        seen_zs.add(lz)
        prev_z = lz

    if "normal_sheet" in obj and obj["normal_sheet"] is not None:
        validate_rel_posix_syntax(obj["normal_sheet"], max_leading_up=0, err_cls=SpecError)

    if "split_vfx" in obj:
        sv_obj = check_closed_keys(
            obj["split_vfx"],
            _MANIFEST_SPLIT_VFX_REQ,
            set(),
            "manifest.split_vfx",
            err_cls=SpecError,
        )
        for sv_key in ("vfx_back", "body", "vfx_front"):
            validate_rel_posix_syntax(sv_obj[sv_key], max_leading_up=0, err_cls=SpecError)

    if "body_normal_sheet" in obj:
        validate_rel_posix_syntax(obj["body_normal_sheet"], max_leading_up=0, err_cls=SpecError)
        if "split_vfx" not in obj:
            raise SpecError(
                "invalid-spec-field: manifest.body_normal_sheet requires manifest.split_vfx",
                code="invalid-spec-field",
            )

    if "combat_events" in obj:
        validate_rel_posix_syntax(obj["combat_events"], max_leading_up=0, err_cls=SpecError)

    raw_frames = obj["frames"]
    if not isinstance(raw_frames, list) or not raw_frames:
        raise SpecError("invalid-spec-field: manifest.frames must be a non-empty list", code="invalid-spec-field")
    seen_fids: Set[str] = set()
    for idx_f, raw_f in enumerate(raw_frames):
        fobj = check_closed_keys(
            raw_f, _MANIFEST_FRAME_REQ, _MANIFEST_FRAME_OPT, f"manifest.frames[{idx_f}]", err_cls=SpecError
        )
        fidx = fobj["index"]
        fid = fobj["id"]
        fkind = fobj["kind"]
        fdur = fobj["duration_ms"]
        fevents = fobj["events"]
        flat_path = fobj["flattened_png"]
        layer_map = fobj["layer_pngs"]

        if not is_int_strict(fidx):
            raise SpecError(f"invalid-field-type: manifest.frames[{idx_f}].index must be integer", code="invalid-field-type")
        if fidx != idx_f:
            raise SpecError(
                f"invalid-spec-field: manifest.frames[{idx_f}].index={fidx} expected {idx_f}",
                code="invalid-spec-field",
            )
        if not isinstance(fid, str) or not fid:
            raise SpecError(f"invalid-field-type: manifest.frames[{idx_f}].id must be non-empty string", code="invalid-field-type")
        if fid in seen_fids:
            raise SpecError(f"invalid-spec-field: duplicate frame id {fid!r} in manifest", code="invalid-spec-field")
        seen_fids.add(fid)

        if not isinstance(fkind, str) or fkind not in ("key", "inbetween"):
            raise SpecError(f"invalid-spec-field: invalid frame kind {fkind!r}", code="invalid-spec-field")
        if idx_f == 0 and fkind != "key":
            raise SpecError("invalid-spec-field: manifest frame 0 must have kind='key'", code="invalid-spec-field")

        if not is_int_strict(fdur):
            raise SpecError(
                f"invalid-field-type: manifest.frames[{idx_f}].duration_ms must be integer",
                code="invalid-field-type",
            )
        if fdur < 1:
            raise SpecError("invalid-spec-field: duration_ms must be >= 1", code="invalid-spec-field")

        if not isinstance(fevents, list) or not all(isinstance(ev, str) for ev in fevents):
            raise SpecError(f"invalid-field-type: manifest.frames[{idx_f}].events must be list of str", code="invalid-field-type")

        validate_rel_posix_syntax(flat_path, max_leading_up=0, err_cls=SpecError)
        if not isinstance(layer_map, dict):
            raise SpecError(
                f"invalid-field-type: manifest.frames[{idx_f}].layer_pngs must be an object",
                code="invalid-field-type",
            )
        if set(layer_map.keys()) != seen_lids:
            raise SpecError(
                f"invalid-spec-field: manifest.frames[{idx_f}].layer_pngs keys {sorted(layer_map.keys())} != {sorted(seen_lids)}",
                code="invalid-spec-field",
            )
        for lid in seen_lids:
            validate_rel_posix_syntax(layer_map[lid], max_leading_up=0, err_cls=SpecError)
        if "normal_png" in fobj and fobj["normal_png"] is not None:
            validate_rel_posix_syntax(fobj["normal_png"], max_leading_up=0, err_cls=SpecError)

    return obj


# ---------------------------------------------------------------------------
# Exact RGBA Composite Equivalence Verifier (0px / 0-channel diff)
# ---------------------------------------------------------------------------


def verify_frame_rgba_equivalence(
    w: int,
    h: int,
    layers_meta: Sequence[Dict[str, Any]],
    flat_png_bytes: bytes,
    layer_png_bytes_by_id: Dict[str, bytes],
    *,
    frame_index: int = 0,
) -> None:
    """Verify exact 0-diff RGBA equivalence between composited layers and flattened PNG bytes."""
    with Image.open(io.BytesIO(flat_png_bytes)) as flat_im:
        if flat_im.size != (w, h):
            raise SpecError(
                f"grid-dimension-mismatch: flattened frame {frame_index} is {flat_im.size}, expected {(w, h)}",
                code="grid-dimension-mismatch",
            )
        flat_rgba = np.asarray(flat_im.convert("RGBA"), dtype=np.uint8)

    comp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for lobj in layers_meta:
        lid = lobj["id"]
        if lid not in layer_png_bytes_by_id:
            raise SpecError(f"missing-referenced-file: missing bytes for layer {lid!r}", code="missing-referenced-file")
        with Image.open(io.BytesIO(layer_png_bytes_by_id[lid])) as lim:
            if lim.size != (w, h):
                raise SpecError(
                    f"grid-dimension-mismatch: frame {frame_index} layer {lid!r} is {lim.size}, expected {(w, h)}",
                    code="grid-dimension-mismatch",
                )
            if lobj["visible"]:
                comp = Image.alpha_composite(comp, lim.convert("RGBA"))

    comp_rgba = np.asarray(comp, dtype=np.uint8)
    diff_mask = (comp_rgba != flat_rgba).any(axis=-1)
    if diff_mask.any():
        diff_px = int(diff_mask.sum())
        max_cdiff = int(np.abs(comp_rgba.astype(np.int16) - flat_rgba.astype(np.int16)).max())
        code = "composite-mismatch-f0" if frame_index == 0 else "invalid-spec-field"
        raise SpecError(
            f"{code}: frame {frame_index} RGBA composite mismatch ({diff_px} px, max channel diff {max_cdiff})",
            code=code,
        )


def _verify_manifest_and_images_with_reader(manifest_bytes: bytes, read_rel_bytes) -> Dict[str, Any]:
    try:
        raw = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SpecError(f"invalid-spec-field: invalid manifest.json ({exc})", code="invalid-spec-field") from exc
    m = validate_manifest_dict(raw)
    w, h = int(m["size"]["w"]), int(m["size"]["h"])
    layers_meta = m["layers"]
    flat_rgba_by_idx: List[np.ndarray] = []
    for fobj in m["frames"]:
        idx_f = int(fobj["index"])
        flat_bytes = read_rel_bytes(fobj["flattened_png"])
        layer_bytes = {lobj["id"]: read_rel_bytes(fobj["layer_pngs"][lobj["id"]]) for lobj in layers_meta}
        verify_frame_rgba_equivalence(w, h, layers_meta, flat_bytes, layer_bytes, frame_index=idx_f)
        with Image.open(io.BytesIO(flat_bytes)) as fim:
            d_rgba = np.array(fim.convert("RGBA"), dtype=np.uint8)
        flat_rgba_by_idx.append(d_rgba)
        if fobj.get("normal_png"):
            from .normal_map import verify_normal_map_parity

            norm_bytes = read_rel_bytes(fobj["normal_png"])
            with Image.open(io.BytesIO(norm_bytes)) as nim:
                n_rgba = np.array(nim.convert("RGBA"), dtype=np.uint8)
            par_findings = verify_normal_map_parity(d_rgba, n_rgba, label=f"frame {idx_f}")
            if par_findings:
                raise SpecError(
                    f"normal-map-parity-mismatch: frame {idx_f} {fobj['normal_png']!r}: {par_findings[0]['message']}",
                    code="normal-map-parity-mismatch",
                )
    if m.get("normal_sheet"):
        from .normal_map import TRANSPARENT_NORMAL_RGBA, verify_normal_map_parity

        ns_bytes = read_rel_bytes(m["normal_sheet"])
        try:
            with Image.open(io.BytesIO(ns_bytes)) as nsim:
                ns_rgba = np.array(nsim.convert("RGBA"), dtype=np.uint8)
        except Exception as exc:
            raise SpecError(
                f"normal-map-parity-mismatch: unreadable normal_sheet {m['normal_sheet']!r} ({exc})",
                code="normal-map-parity-mismatch",
            ) from exc
        ns_h, ns_w = ns_rgba.shape[:2]
        n_frames = len(flat_rgba_by_idx)
        if ns_h < h or ns_w < w or (ns_h % h) != 0 or (ns_w % w) != 0:
            raise SpecError(
                f"normal-map-parity-mismatch: normal_sheet {m['normal_sheet']!r} size {ns_w}x{ns_h} is not a multiple of frame size {w}x{h}",
                code="normal-map-parity-mismatch",
            )
        cols = ns_w // w
        rows = ns_h // h
        if cols * rows < n_frames:
            raise SpecError(
                f"normal-map-parity-mismatch: normal_sheet {m['normal_sheet']!r} grid {cols}x{rows} cannot hold {n_frames} frames",
                code="normal-map-parity-mismatch",
            )
        for idx_c, d_rgba in enumerate(flat_rgba_by_idx):
            r_c, c_c = idx_c // cols, idx_c % cols
            cell = ns_rgba[r_c * h : (r_c + 1) * h, c_c * w : (c_c + 1) * w]
            par_c = verify_normal_map_parity(d_rgba, cell, label=f"{m['normal_sheet']}[{idx_c}]")
            if par_c:
                raise SpecError(
                    f"normal-map-parity-mismatch: {par_c[0]['message']}",
                    code="normal-map-parity-mismatch",
                )
        expected_tr = np.array(TRANSPARENT_NORMAL_RGBA, dtype=np.uint8)
        for idx_pad in range(n_frames, cols * rows):
            r_c, c_c = idx_pad // cols, idx_pad % cols
            pad_cell = ns_rgba[r_c * h : (r_c + 1) * h, c_c * w : (c_c + 1) * w]
            if np.any(pad_cell != expected_tr):
                raise SpecError(
                    f"normal-map-parity-mismatch: unused padding cell {idx_pad} in {m['normal_sheet']!r} != {TRANSPARENT_NORMAL_RGBA}",
                    code="normal-map-parity-mismatch",
                )
    if "split_vfx" in m:
        sv = m["split_vfx"]
        canon_rel = f"{m['name']}.png"
        validate_rel_posix_syntax(canon_rel, max_leading_up=0, err_cls=SpecError)
        canon_bytes = read_rel_bytes(canon_rel)
        vb_bytes = read_rel_bytes(sv["vfx_back"])
        bd_bytes = read_rel_bytes(sv["body"])
        vf_bytes = read_rel_bytes(sv["vfx_front"])
        try:
            with (
                Image.open(io.BytesIO(canon_bytes)) as cim,
                Image.open(io.BytesIO(vb_bytes)) as vbim,
                Image.open(io.BytesIO(bd_bytes)) as bdim,
                Image.open(io.BytesIO(vf_bytes)) as vfim,
            ):
                canon_im = cim.convert("RGBA")
                vb_im = vbim.convert("RGBA")
                bd_im = bdim.convert("RGBA")
                vf_im = vfim.convert("RGBA")
        except Exception as exc:
            raise SpecError(
                f"split-vfx-composite-mismatch: unreadable split_vfx or canonical sheet PNG ({exc})",
                code="split-vfx-composite-mismatch",
            ) from exc
        sw, sh = canon_im.size
        for lbl, im_part in (("vfx_back", vb_im), ("body", bd_im), ("vfx_front", vf_im)):
            if im_part.size != (sw, sh):
                raise SpecError(
                    f"grid-dimension-mismatch: split_vfx.{lbl} size {im_part.size} != canonical {canon_rel!r} size {(sw, sh)}",
                    code="grid-dimension-mismatch",
                )
        n_frames = len(flat_rgba_by_idx)
        if sh < h or sw < w or (sh % h) != 0 or (sw % w) != 0:
            raise SpecError(
                f"grid-dimension-mismatch: canonical sheet {canon_rel!r} size {sw}x{sh} is not a multiple of frame size {w}x{h}",
                code="grid-dimension-mismatch",
            )
        cols = sw // w
        rows = sh // h
        if cols * rows < n_frames:
            raise SpecError(
                f"grid-dimension-mismatch: canonical sheet {canon_rel!r} grid {cols}x{rows} cannot hold {n_frames} frames",
                code="grid-dimension-mismatch",
            )
        canon_rgba = np.asarray(canon_im, dtype=np.uint8)
        bd_rgba = np.asarray(bd_im, dtype=np.uint8)
        for idx_c, d_rgba in enumerate(flat_rgba_by_idx):
            r_c, c_c = idx_c // cols, idx_c % cols
            cell = canon_rgba[r_c * h : (r_c + 1) * h, c_c * w : (c_c + 1) * w]
            if np.any(cell != d_rgba):
                raise SpecError(
                    f"split-vfx-composite-mismatch: canonical sheet {canon_rel!r} cell {idx_c} differs from flattened frame {idx_c}",
                    code="split-vfx-composite-mismatch",
                )
        for idx_pad in range(n_frames, cols * rows):
            r_c, c_c = idx_pad // cols, idx_pad % cols
            pad_cell = canon_rgba[r_c * h : (r_c + 1) * h, c_c * w : (c_c + 1) * w]
            if np.any(pad_cell != 0):
                raise SpecError(
                    f"split-vfx-composite-mismatch: unused padding cell {idx_pad} in {canon_rel!r} is non-transparent",
                    code="split-vfx-composite-mismatch",
                )
        comp_sv = Image.alpha_composite(Image.alpha_composite(vb_im, bd_im), vf_im)
        comp_sv_rgba = np.asarray(comp_sv, dtype=np.uint8)
        diff_sv = (comp_sv_rgba != canon_rgba).any(axis=-1)
        if diff_sv.any():
            diff_px = int(diff_sv.sum())
            max_cdiff = int(np.abs(comp_sv_rgba.astype(np.int16) - canon_rgba.astype(np.int16)).max())
            raise SpecError(
                f"split-vfx-composite-mismatch: vfx_back->body->vfx_front differs from {canon_rel!r} "
                f"by {diff_px} px (max channel diff {max_cdiff})",
                code="split-vfx-composite-mismatch",
            )
        if "body_normal_sheet" in m:
            from .normal_map import verify_normal_map_parity

            bn_rel = m["body_normal_sheet"]
            bn_bytes = read_rel_bytes(bn_rel)
            try:
                with Image.open(io.BytesIO(bn_bytes)) as bnim:
                    bn_rgba = np.array(bnim.convert("RGBA"), dtype=np.uint8)
            except Exception as exc:
                raise SpecError(
                    f"normal-map-parity-mismatch: unreadable body_normal_sheet {bn_rel!r} ({exc})",
                    code="normal-map-parity-mismatch",
                ) from exc
            par_bn = verify_normal_map_parity(bd_rgba, bn_rgba, label=bn_rel)
            if par_bn:
                raise SpecError(
                    f"normal-map-parity-mismatch: {par_bn[0]['message']}",
                    code="normal-map-parity-mismatch",
                )
    if "combat_events" in m:
        ce_rel = m["combat_events"]
        ce_bytes = read_rel_bytes(ce_rel)
        try:
            ce_obj = json.loads(ce_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SpecError(
                f"invalid-spec-field: invalid combat_events JSON {ce_rel!r} ({exc})",
                code="invalid-spec-field",
            ) from exc
        check_no_approval_keys(ce_obj, err_cls=SpecError)
        ce_norm = check_closed_keys(ce_obj, _COMBAT_EVENTS_TOP_REQ, set(), ce_rel, err_cls=SpecError)
        if ce_norm["schema"] != "pixelsmith-combat-events/1":
            raise SpecError(
                f"invalid-spec-field: {ce_rel!r} must have schema 'pixelsmith-combat-events/1'",
                code="invalid-spec-field",
            )
        if not isinstance(ce_norm["frames"], list) or len(ce_norm["frames"]) != len(m["frames"]):
            raise SpecError(
                f"invalid-spec-field: {ce_rel!r} frame count must match manifest ({len(m['frames'])})",
                code="invalid-spec-field",
            )
        for idx_ce, f_ce in enumerate(ce_norm["frames"]):
            check_closed_keys(f_ce, _COMBAT_EVENTS_FRAME_REQ, set(), f"{ce_rel}.frames[{idx_ce}]", err_cls=SpecError)
    return {
        "ok": True,
        "schema": m["schema"],
        "name": m["name"],
        "size": [w, h],
        "layers": len(layers_meta),
        "frames": len(m["frames"]),
        "rgba_diff_px": 0,
    }


# ---------------------------------------------------------------------------
# POSIX Pinned Directory-FD Isolated Export Session (MIN-03 & Amendment 2 Sec 3.2)
# ---------------------------------------------------------------------------


def _check_posix_dir_fd_capabilities() -> None:
    req = {os.open, os.mkdir, os.stat, os.unlink, os.rename}
    if not (
        req <= getattr(os, "supports_dir_fd", set())
        and hasattr(os, "O_DIRECTORY")
        and hasattr(os, "O_NOFOLLOW")
        and hasattr(os, "O_CLOEXEC")
    ):
        raise SpecError(
            "untrusted-workspace-root: platform lacks required POSIX dir_fd capabilities for os.rename",
            code="untrusted-workspace-root",
        )


def _posix_normalize_components(out_dir: Path | str) -> List[str]:
    raw_str = os.fspath(out_dir)
    if "\x00" in raw_str:
        raise SpecError("invalid-relative-path: NUL byte in output path", code="invalid-relative-path")
    out_abs = _abs_str(out_dir)
    if out_abs == "/" or not out_abs.startswith("/"):
        raise SpecError("untrusted-workspace-root: filesystem root '/' is forbidden", code="untrusted-workspace-root")
    comps = [c for c in out_abs.strip("/").split("/") if c]
    if not comps or any(c in (".", "..") or "/" in c or "\x00" in c for c in comps):
        raise SpecError(f"invalid-relative-path: invalid output components {comps!r}", code="invalid-relative-path")

    if sys.platform == "darwin" and comps[0] in ("tmp", "var"):
        c0 = comps[0]
        try:
            st_c0 = os.lstat(f"/{c0}")
        except OSError as exc:
            raise SpecError(f"path-escapes-trusted-root: cannot stat /{c0}: {exc}", code="path-escapes-trusted-root") from exc
        if stat.S_ISLNK(st_c0.st_mode):
            if len(comps) < 2:
                raise SpecError(
                    f"path-escapes-trusted-root: /{c0} cannot be used directly as output root",
                    code="path-escapes-trusted-root",
                )
            try:
                target = os.readlink(f"/{c0}")
            except OSError as exc:
                raise SpecError(f"path-escapes-trusted-root: readlink /{c0} failed", code="path-escapes-trusted-root") from exc
            if target not in (f"private/{c0}", f"/private/{c0}"):
                raise SpecError(
                    f"path-escapes-trusted-root: unexpected /{c0} symlink target {target!r}",
                    code="path-escapes-trusted-root",
                )
            for check_dir in ("/private", f"/private/{c0}"):
                try:
                    st_chk = os.lstat(check_dir)
                except OSError as exc:
                    raise SpecError(
                        f"path-escapes-trusted-root: missing {check_dir}",
                        code="path-escapes-trusted-root",
                    ) from exc
                if stat.S_ISLNK(st_chk.st_mode) or not stat.S_ISDIR(st_chk.st_mode):
                    raise SpecError(
                        f"path-escapes-trusted-root: {check_dir} is not a real directory",
                        code="path-escapes-trusted-root",
                    )
            comps = ["private", c0] + comps[1:]
    return comps


def _posix_walk_or_create_dir(comps: Sequence[str], *, create: bool) -> Tuple[int, Tuple[int, int], Tuple[int, int]]:
    o_ro_dir = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
    cur_fd = os.open("/", o_ro_dir)
    next_fd: Optional[int] = None
    try:
        st_root = os.fstat(cur_fd)
        root_id = (int(st_root.st_dev), int(st_root.st_ino))
        o_step = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        for comp in comps:
            try:
                next_fd = os.open(comp, o_step, dir_fd=cur_fd)
            except FileNotFoundError as exc:
                if not create:
                    raise SpecError(
                        f"path-escapes-trusted-root: missing ancestor directory {comp!r}",
                        code="path-escapes-trusted-root",
                    ) from exc
                try:
                    os.mkdir(comp, 0o755, dir_fd=cur_fd)
                except FileExistsError:
                    pass
                except OSError as mk_exc:
                    if mk_exc.errno in _POSIX_ESCAPE_ERRNOS or mk_exc.errno in (errno.EEXIST, errno.EISDIR):
                        raise SpecError(
                            f"path-escapes-trusted-root: cannot create directory {comp!r}: {mk_exc}",
                            code="path-escapes-trusted-root",
                        ) from mk_exc
                    raise
                try:
                    next_fd = os.open(comp, o_step, dir_fd=cur_fd)
                except OSError as op_exc:
                    if op_exc.errno in _POSIX_ESCAPE_ERRNOS:
                        raise SpecError(
                            f"path-escapes-trusted-root: symlink/non-dir at {comp!r}",
                            code="path-escapes-trusted-root",
                        ) from op_exc
                    raise
            except OSError as exc:
                if exc.errno in _POSIX_ESCAPE_ERRNOS:
                    raise SpecError(
                        f"path-escapes-trusted-root: symlink/non-dir encountered at {comp!r}",
                        code="path-escapes-trusted-root",
                    ) from exc
                raise

            st_next = os.fstat(next_fd)
            if not stat.S_ISDIR(st_next.st_mode):
                raise SpecError(f"path-escapes-trusted-root: {comp!r} is not a directory", code="path-escapes-trusted-root")
            os.close(cur_fd)
            cur_fd = next_fd
            next_fd = None

        st_exp = os.fstat(cur_fd)
        exp_id = (int(st_exp.st_dev), int(st_exp.st_ino))
        if exp_id == root_id:
            raise SpecError("untrusted-workspace-root: resolved export root equals '/'", code="untrusted-workspace-root")
        ret_fd = cur_fd
        cur_fd = -1
        return ret_fd, root_id, exp_id
    finally:
        if next_fd is not None:
            try:
                os.close(next_fd)
            except OSError:
                pass
        if cur_fd >= 0:
            try:
                os.close(cur_fd)
            except OSError:
                pass


class _PosixPinnedExportSession:
    """Shared pinned directory-FD writer and verifier on POSIX (Steps 1-8)."""

    def __init__(self, out_dir: Path | str) -> None:
        self._out_str = _abs_str(out_dir)
        self._dir_fds: Dict[Tuple[str, ...], int] = {}
        self._closed = False
        self._comps: List[str] = []
        self._exp_id: Tuple[int, int] = (0, 0)
        _check_posix_dir_fd_capabilities()
        self._comps = _posix_normalize_components(out_dir)
        exp_fd, _root_id, exp_id = _posix_walk_or_create_dir(self._comps, create=True)
        self._dir_fds[()] = exp_fd
        self._exp_id = exp_id

    @property
    def root_path(self) -> Path:
        return Path(self._out_str)

    def __enter__(self) -> "_PosixPinnedExportSession":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for key in sorted(self._dir_fds.keys(), key=len, reverse=True):
            fd = self._dir_fds.pop(key)
            try:
                os.close(fd)
            except OSError:
                pass

    def _ensure_dir_fd(self, rel_parts: Tuple[str, ...]) -> int:
        if rel_parts in self._dir_fds:
            return self._dir_fds[rel_parts]
        parent_fd = self._ensure_dir_fd(rel_parts[:-1])
        comp = rel_parts[-1]
        if not comp or comp in (".", "..") or "/" in comp or "\x00" in comp:
            raise SpecError(f"invalid-relative-path: bad directory component {comp!r}", code="invalid-relative-path")
        o_step = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            child_fd = os.open(comp, o_step, dir_fd=parent_fd)
        except FileNotFoundError:
            try:
                os.mkdir(comp, 0o755, dir_fd=parent_fd)
            except FileExistsError:
                pass
            except OSError as mk_exc:
                if mk_exc.errno in _POSIX_ESCAPE_ERRNOS:
                    raise SpecError(
                        f"path-escapes-trusted-root: cannot mkdir {comp!r}",
                        code="path-escapes-trusted-root",
                    ) from mk_exc
                raise
            try:
                child_fd = os.open(comp, o_step, dir_fd=parent_fd)
            except OSError as op_exc:
                if op_exc.errno in _POSIX_ESCAPE_ERRNOS:
                    raise SpecError(
                        f"path-escapes-trusted-root: symlink/non-dir at {comp!r}",
                        code="path-escapes-trusted-root",
                    ) from op_exc
                raise
        except OSError as exc:
            if exc.errno in _POSIX_ESCAPE_ERRNOS:
                raise SpecError(
                    f"path-escapes-trusted-root: symlink/non-dir at {comp!r}",
                    code="path-escapes-trusted-root",
                ) from exc
            raise

        try:
            st = os.fstat(child_fd)
            if not stat.S_ISDIR(st.st_mode):
                raise SpecError(f"path-escapes-trusted-root: {comp!r} is not a directory", code="path-escapes-trusted-root")
        except Exception:
            os.close(child_fd)
            raise
        self._dir_fds[rel_parts] = child_fd
        return child_fd

    def _assert_dst_safe_or_absent(self, dfd: int, dst_name: str) -> None:
        try:
            st = os.stat(dst_name, dir_fd=dfd, follow_symlinks=False)
        except FileNotFoundError:
            return
        if stat.S_ISLNK(st.st_mode) or stat.S_ISDIR(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise SpecError(
                f"path-escapes-trusted-root: unsafe destination {dst_name!r} (symlink or non-regular file)",
                code="path-escapes-trusted-root",
            )

    def write_atomic_bytes(self, rel_dir_parts: Sequence[str], dst_name: str, payload: bytes) -> str:
        if not dst_name or dst_name in (".", "..") or "/" in dst_name or "\\" in dst_name or "\x00" in dst_name:
            raise SpecError(f"invalid-relative-path: invalid file name {dst_name!r}", code="invalid-relative-path")
        dfd = self._ensure_dir_fd(tuple(rel_dir_parts))
        self._assert_dst_safe_or_absent(dfd, dst_name)

        tmp_name = f".ps_tmp_{os.getpid()}_{secrets.token_hex(6)}_{dst_name}"
        tfd = os.open(
            tmp_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o644,
            dir_fd=dfd,
        )
        temp_present = True
        try:
            try:
                view = memoryview(payload)
                offset = 0
                while offset < len(view):
                    written = os.write(tfd, view[offset:])
                    if written <= 0:
                        raise OSError(errno.EIO, "short write")
                    offset += written
                os.fsync(tfd)
            finally:
                os.close(tfd)

            if _TEST_HOOK_BEFORE_RECHECK is not None:
                _TEST_HOOK_BEFORE_RECHECK(dfd, dst_name)

            self._assert_dst_safe_or_absent(dfd, dst_name)

            if _TEST_HOOK_AFTER_RECHECK is not None:
                _TEST_HOOK_AFTER_RECHECK(dfd, dst_name)

            try:
                os.rename(tmp_name, dst_name, src_dir_fd=dfd, dst_dir_fd=dfd)
                temp_present = False
            except OSError as exc:
                if exc.errno in (errno.EISDIR, errno.ENOTDIR, errno.EEXIST, errno.ENOTEMPTY, *_POSIX_ESCAPE_ERRNOS):
                    raise SpecError(
                        f"path-escapes-trusted-root: rename failed for {dst_name!r}: {exc}",
                        code="path-escapes-trusted-root",
                    ) from exc
                raise
        finally:
            if temp_present:
                try:
                    os.unlink(tmp_name, dir_fd=dfd)
                except OSError:
                    pass

        return "/".join([*rel_dir_parts, dst_name]) if rel_dir_parts else dst_name

    def prune_stale_files(self, rel_dir_parts: Sequence[str], keep_names: Set[str], suffix: str = ".png") -> List[str]:
        """Remove stale regular files matching suffix inside an existing pinned subdirectory."""
        rel_key = tuple(rel_dir_parts)
        cur_fd = self._dir_fds[()]
        opened: List[int] = []
        removed: List[str] = []
        o_step = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            if rel_key in self._dir_fds:
                target_fd = self._dir_fds[rel_key]
            else:
                for comp in rel_key:
                    if not comp or comp in (".", "..") or "/" in comp or "\x00" in comp:
                        raise SpecError(f"invalid-relative-path: bad directory component {comp!r}", code="invalid-relative-path")
                    try:
                        nxt = os.open(comp, o_step, dir_fd=cur_fd)
                    except FileNotFoundError:
                        return []
                    except OSError as exc:
                        if exc.errno in _POSIX_ESCAPE_ERRNOS:
                            raise SpecError(f"path-escapes-trusted-root: symlink/non-dir at {comp!r}", code="path-escapes-trusted-root") from exc
                        raise
                    opened.append(nxt)
                    cur_fd = nxt
                target_fd = cur_fd
            if not hasattr(os, "listdir"):
                return []
            try:
                entries = os.listdir(target_fd)
            except (OSError, TypeError, NotImplementedError):
                return []
            for name in sorted(entries):
                if name in keep_names or (suffix and not name.endswith(suffix)):
                    continue
                try:
                    st = os.stat(name, dir_fd=target_fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(st.st_mode) and not stat.S_ISLNK(st.st_mode):
                    os.unlink(name, dir_fd=target_fd)
                    removed.append(name)
            return removed
        finally:
            for fd in reversed(opened):
                try:
                    os.close(fd)
                except OSError:
                    pass

    def remove_files(self, rel_dir_parts: Sequence[str], names: Sequence[str]) -> List[str]:
        """Remove specific stale regular files inside an existing pinned directory (never follows symlinks)."""
        if not names:
            return []
        rel_key = tuple(rel_dir_parts)
        cur_fd = self._dir_fds[()]
        opened: List[int] = []
        removed: List[str] = []
        o_step = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            if rel_key in self._dir_fds:
                target_fd = self._dir_fds[rel_key]
            else:
                for comp in rel_key:
                    if not comp or comp in (".", "..") or "/" in comp or "\\" in comp or "\x00" in comp:
                        raise SpecError(f"invalid-relative-path: bad directory component {comp!r}", code="invalid-relative-path")
                    try:
                        nxt = os.open(comp, o_step, dir_fd=cur_fd)
                    except FileNotFoundError:
                        return []
                    except OSError as exc:
                        if exc.errno in _POSIX_ESCAPE_ERRNOS:
                            raise SpecError(f"path-escapes-trusted-root: symlink/non-dir at {comp!r}", code="path-escapes-trusted-root") from exc
                        raise
                    opened.append(nxt)
                    cur_fd = nxt
                target_fd = cur_fd
            for name in sorted(set(names)):
                if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
                    raise SpecError(f"invalid-relative-path: bad filename {name!r}", code="invalid-relative-path")
                try:
                    st = os.stat(name, dir_fd=target_fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISLNK(st.st_mode):
                    raise SpecError(f"path-escapes-trusted-root: symlink target {name!r}", code="path-escapes-trusted-root")
                if stat.S_ISREG(st.st_mode):
                    os.unlink(name, dir_fd=target_fd)
                    removed.append(name)
            return removed
        finally:
            for fd in reversed(opened):
                try:
                    os.close(fd)
                except OSError:
                    pass

    def prune_export_scale_dirs(self, keep_name: Optional[str] = None) -> List[str]:
        """Remove stale `export_<K>x/` directories inside pinned root (safe against symlinks)."""
        root_fd = self._dir_fds[()]
        if not hasattr(os, "listdir"):
            return []
        try:
            entries = os.listdir(root_fd)
        except (OSError, TypeError, NotImplementedError):
            return []
        o_dir = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        removed: List[str] = []

        def _rmdir_tree_at(parent_fd: int, dname: str) -> None:
            try:
                dfd = os.open(dname, o_dir, dir_fd=parent_fd)
            except FileNotFoundError:
                return
            except OSError as exc:
                if exc.errno in _POSIX_ESCAPE_ERRNOS:
                    raise SpecError(
                        f"path-escapes-trusted-root: symlink/non-dir at {dname!r}",
                        code="path-escapes-trusted-root",
                    ) from exc
                raise
            try:
                for child in sorted(os.listdir(dfd)):
                    st_c = os.stat(child, dir_fd=dfd, follow_symlinks=False)
                    if stat.S_ISLNK(st_c.st_mode):
                        raise SpecError(
                            f"path-escapes-trusted-root: symlink inside {dname!r}",
                            code="path-escapes-trusted-root",
                        )
                    if stat.S_ISDIR(st_c.st_mode):
                        _rmdir_tree_at(dfd, child)
                    else:
                        os.unlink(child, dir_fd=dfd)
            finally:
                os.close(dfd)
            os.rmdir(dname, dir_fd=parent_fd)

        for name in sorted(entries):
            if not re.fullmatch(r"export_\d+x", name) or name == keep_name:
                continue
            try:
                st = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                continue
            _rmdir_tree_at(root_fd, name)
            removed.append(name)
        return removed

    def _read_rel_bytes(self, rel_posix: str) -> bytes:
        segs = validate_rel_posix_syntax(rel_posix, max_leading_up=0, err_cls=SpecError)
        cur_fd = self._dir_fds[()]
        opened_dirs: List[int] = []
        o_step = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        o_file = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            for seg in segs[:-1]:
                try:
                    nxt = os.open(seg, o_step, dir_fd=cur_fd)
                except FileNotFoundError as exc:
                    raise SpecError(f"missing-referenced-file: {rel_posix!r}", code="missing-referenced-file") from exc
                except OSError as exc:
                    if exc.errno in _POSIX_ESCAPE_ERRNOS:
                        raise SpecError(
                            f"path-escapes-trusted-root: symlink/non-dir in {rel_posix!r}",
                            code="path-escapes-trusted-root",
                        ) from exc
                    raise
                opened_dirs.append(nxt)
                cur_fd = nxt

            rfd = -1
            try:
                try:
                    rfd = os.open(segs[-1], o_file, dir_fd=cur_fd)
                except FileNotFoundError as exc:
                    raise SpecError(f"missing-referenced-file: {rel_posix!r}", code="missing-referenced-file") from exc
                except OSError as exc:
                    if exc.errno in _POSIX_ESCAPE_ERRNOS:
                        raise SpecError(
                            f"path-escapes-trusted-root: symlink/non-file at {rel_posix!r}",
                            code="path-escapes-trusted-root",
                        ) from exc
                    raise
                st = os.fstat(rfd)
                if not stat.S_ISREG(st.st_mode):
                    raise SpecError(
                        f"path-escapes-trusted-root: {rel_posix!r} is not a regular file",
                        code="path-escapes-trusted-root",
                    )
                chunks: List[bytes] = []
                while True:
                    chunk = os.read(rfd, 65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                return b"".join(chunks)
            finally:
                if rfd >= 0:
                    try:
                        os.close(rfd)
                    except OSError:
                        pass
        finally:
            for dfd in reversed(opened_dirs):
                try:
                    os.close(dfd)
                except OSError:
                    pass

    def verify_isolated_export(self) -> Dict[str, Any]:
        manifest_bytes = self._read_rel_bytes("manifest.json")
        result = _verify_manifest_and_images_with_reader(manifest_bytes, self._read_rel_bytes)
        # Step 8: verify terminal ancestor chain from '/' has matching (st_dev, st_ino)
        chk_fd, _root_id, chk_id = _posix_walk_or_create_dir(self._comps, create=False)
        try:
            if chk_id != self._exp_id:
                raise SpecError(
                    "path-escapes-trusted-root: export directory identity changed during build",
                    code="path-escapes-trusted-root",
                )
        finally:
            try:
                os.close(chk_fd)
            except OSError:
                pass
        return result


# ---------------------------------------------------------------------------
# Windows Validated Isolated Export Session (Static Symlink/Junction Guard)
# ---------------------------------------------------------------------------


def _windows_ancestor_chain(path_abs: Path) -> List[Path]:
    chain: List[Path] = []
    cur = path_abs
    while cur != cur.parent:
        chain.append(cur)
        cur = cur.parent
    chain.reverse()
    return chain


class _WindowsValidatedExportSession:
    """Isolated export-root writer/verifier for Windows backed by same-volume whole-package staging (ED-02).

    All package payloads are written and verified inside `<out_dir.parent>/.ps_stage_*` before
    publication. First-time publication uses `SINGLE_RENAME_FIRST_PUBLISH`; replacing an existing
    non-empty directory uses `BEST_EFFORT_ROLLBACK_SWAP` with `.ps_backup_*` recovery.
    """

    def __init__(self, out_dir: Path | str) -> None:
        raw_str = os.fspath(out_dir)
        if "\x00" in raw_str:
            raise SpecError("invalid-relative-path: NUL byte in output path", code="invalid-relative-path")
        out_abs = Path(os.path.abspath(raw_str))
        if out_abs == out_abs.parent or not out_abs.name:
            raise SpecError(
                f"untrusted-workspace-root: filesystem root {out_abs} is forbidden",
                code="untrusted-workspace-root",
            )
        self._publisher = StagedPackagePublisher(out_abs)
        self._target_abs = self._publisher.target_dir
        self._out_abs = self._publisher.stage_dir
        self._root = self._out_abs.resolve(strict=True)
        self.publication_mode: Optional[str] = None

    @property
    def root_path(self) -> Path:
        return self._target_abs

    @property
    def stage_path(self) -> Path:
        return self._out_abs

    def __enter__(self) -> "_WindowsValidatedExportSession":
        return self

    def commit(self) -> str:
        self.publication_mode = self._publisher.commit()
        return self.publication_mode

    def abort(self) -> None:
        self._publisher.abort()

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.abort()
        else:
            self.commit()

    def _ensure_dir(self, rel_dir_parts: Sequence[str]) -> Path:
        cur = self._out_abs
        for seg in rel_dir_parts:
            if not seg or seg in (".", "..") or "/" in seg or "\\" in seg or "\x00" in seg:
                raise SpecError(f"invalid-relative-path: bad subdir component {seg!r}", code="invalid-relative-path")
            cur = cur / seg
            if cur.exists():
                if is_symlink_or_junction(cur) or not cur.is_dir():
                    raise SpecError(
                        f"path-escapes-trusted-root: unsafe export subdir {cur}",
                        code="path-escapes-trusted-root",
                    )
            else:
                try:
                    os.mkdir(cur)
                except FileExistsError:
                    pass
                if is_symlink_or_junction(cur) or not cur.is_dir():
                    raise SpecError(
                        f"path-escapes-trusted-root: unsafe created subdir {cur}",
                        code="path-escapes-trusted-root",
                    )
            if not cur.resolve(strict=True).is_relative_to(self._root):
                raise SpecError(
                    f"path-escapes-trusted-root: {cur} escapes isolated_export_root",
                    code="path-escapes-trusted-root",
                )
        return cur

    def _assert_dst_safe_or_absent(self, target: Path) -> None:
        if is_symlink_or_junction(target):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction target {target}",
                code="path-escapes-trusted-root",
            )
        if target.exists():
            if not target.is_file():
                raise SpecError(
                    f"path-escapes-trusted-root: {target} is not a regular file",
                    code="path-escapes-trusted-root",
                )
            if not target.resolve(strict=True).is_relative_to(self._root):
                raise SpecError(
                    f"path-escapes-trusted-root: {target} escapes isolated_export_root",
                    code="path-escapes-trusted-root",
                )

    def write_atomic_bytes(self, rel_dir_parts: Sequence[str], dst_name: str, payload: bytes) -> str:
        if not dst_name or dst_name in (".", "..") or "/" in dst_name or "\\" in dst_name or "\x00" in dst_name:
            raise SpecError(f"invalid-relative-path: invalid file name {dst_name!r}", code="invalid-relative-path")
        parent = self._ensure_dir(rel_dir_parts)
        dst_path = parent / dst_name
        self._assert_dst_safe_or_absent(dst_path)

        tmp_name = f".ps_tmp_{os.getpid()}_{secrets.token_hex(6)}_{dst_name}"
        tmp_path = parent / tmp_name
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        tfd = os.open(str(tmp_path), flags, 0o644)
        temp_present = True
        try:
            try:
                view = memoryview(payload)
                offset = 0
                while offset < len(view):
                    written = os.write(tfd, view[offset:])
                    if written <= 0:
                        raise OSError(errno.EIO, "short write")
                    offset += written
                os.fsync(tfd)
            finally:
                os.close(tfd)

            for prefix in _windows_ancestor_chain(parent):
                if is_symlink_or_junction(prefix):
                    raise SpecError(
                        f"path-escapes-trusted-root: ancestor symlink/junction {prefix}",
                        code="path-escapes-trusted-root",
                    )
            self._assert_dst_safe_or_absent(dst_path)
            os.replace(str(tmp_path), str(dst_path))
            temp_present = False
        finally:
            if temp_present and tmp_path.exists():
                try:
                    os.unlink(str(tmp_path))
                except OSError:
                    pass

        return "/".join([*rel_dir_parts, dst_name]) if rel_dir_parts else dst_name

    def prune_stale_files(self, rel_dir_parts: Sequence[str], keep_names: Set[str], suffix: str = ".png") -> List[str]:
        """Remove stale regular files matching suffix inside an existing validated subdirectory."""
        cur = self._out_abs
        for seg in rel_dir_parts:
            if not seg or seg in (".", "..") or "/" in seg or "\\" in seg or "\x00" in seg:
                raise SpecError(f"invalid-relative-path: bad subdir component {seg!r}", code="invalid-relative-path")
            cur = cur / seg
            if is_symlink_or_junction(cur):
                raise SpecError(f"path-escapes-trusted-root: unsafe export subdir {cur}", code="path-escapes-trusted-root")
            if not cur.exists():
                return []
            if not cur.is_dir():
                raise SpecError(f"path-escapes-trusted-root: {cur} is not a directory", code="path-escapes-trusted-root")
            if not cur.resolve(strict=True).is_relative_to(self._root):
                raise SpecError(f"path-escapes-trusted-root: {cur} escapes isolated_export_root", code="path-escapes-trusted-root")
        removed: List[str] = []
        for entry in sorted(cur.iterdir()):
            name = entry.name
            if name in keep_names or (suffix and not name.endswith(suffix)):
                continue
            if is_symlink_or_junction(entry):
                raise SpecError(f"path-escapes-trusted-root: symlink/junction target {entry}", code="path-escapes-trusted-root")
            if entry.is_file() and entry.resolve(strict=True).is_relative_to(self._root):
                os.unlink(str(entry))
                removed.append(name)
        try:
            if not any(cur.iterdir()):
                cur.rmdir()
        except OSError:
            pass
        return removed

    def remove_files(self, rel_dir_parts: Sequence[str], names: Sequence[str]) -> List[str]:
        """Remove specific stale regular files inside an existing validated directory (never follows symlinks)."""
        if not names:
            return []
        cur = self._out_abs
        for seg in rel_dir_parts:
            if not seg or seg in (".", "..") or "/" in seg or "\\" in seg or "\x00" in seg:
                raise SpecError(f"invalid-relative-path: bad subdir component {seg!r}", code="invalid-relative-path")
            cur = cur / seg
            if is_symlink_or_junction(cur):
                raise SpecError(f"path-escapes-trusted-root: unsafe export subdir {cur}", code="path-escapes-trusted-root")
            if not cur.exists():
                return []
            if not cur.is_dir():
                raise SpecError(f"path-escapes-trusted-root: {cur} is not a directory", code="path-escapes-trusted-root")
            if not cur.resolve(strict=True).is_relative_to(self._root):
                raise SpecError(f"path-escapes-trusted-root: {cur} escapes isolated_export_root", code="path-escapes-trusted-root")
        removed: List[str] = []
        for name in sorted(set(names)):
            if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
                raise SpecError(f"invalid-relative-path: bad filename {name!r}", code="invalid-relative-path")
            target = cur / name
            if is_symlink_or_junction(target):
                raise SpecError(f"path-escapes-trusted-root: symlink/junction target {target}", code="path-escapes-trusted-root")
            if target.exists() and target.is_file() and target.resolve(strict=True).is_relative_to(self._root):
                os.unlink(str(target))
                removed.append(name)
        return removed

    def _read_rel_bytes(self, rel_posix: str) -> bytes:
        segs = validate_rel_posix_syntax(rel_posix, max_leading_up=0, err_cls=SpecError)
        cur = self._out_abs
        for seg in segs[:-1]:
            cur = cur / seg
            if is_symlink_or_junction(cur):
                raise SpecError(f"path-escapes-trusted-root: symlink/junction {cur}", code="path-escapes-trusted-root")
            if not cur.exists():
                raise SpecError(f"missing-referenced-file: {rel_posix!r}", code="missing-referenced-file")
            if not cur.resolve(strict=True).is_relative_to(self._root):
                raise SpecError(f"path-escapes-trusted-root: {cur} escapes root", code="path-escapes-trusted-root")
        target = cur / segs[-1]
        if is_symlink_or_junction(target):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {target}", code="path-escapes-trusted-root")
        if not target.exists():
            raise SpecError(f"missing-referenced-file: {rel_posix!r}", code="missing-referenced-file")
        if not target.is_file():
            raise SpecError(f"missing-referenced-file: {rel_posix!r} is not a file", code="missing-referenced-file")
        if not target.resolve(strict=True).is_relative_to(self._root):
            raise SpecError(f"path-escapes-trusted-root: {target} escapes root", code="path-escapes-trusted-root")
        return target.read_bytes()

    def verify_isolated_export(self) -> Dict[str, Any]:
        for prefix in _windows_ancestor_chain(self._out_abs):
            if is_symlink_or_junction(prefix):
                raise SpecError(f"path-escapes-trusted-root: ancestor symlink/junction {prefix}", code="path-escapes-trusted-root")
        if self._out_abs.resolve(strict=True) != self._root:
            raise SpecError("path-escapes-trusted-root: export root changed during build", code="path-escapes-trusted-root")
        manifest_bytes = self._read_rel_bytes("manifest.json")
        return _verify_manifest_and_images_with_reader(manifest_bytes, self._read_rel_bytes)


@contextmanager
def open_isolated_export_session(out_dir: Path | str) -> Iterator[Any]:
    """Open platform-appropriate isolated export-root session, committing on clean exit or aborting on error."""
    if _use_posix_dir_fd():
        sess = _PosixPinnedExportSession(out_dir)
    elif os.name == "nt":
        sess = _WindowsValidatedExportSession(out_dir)
    else:
        raise SpecError(
            "untrusted-workspace-root: unsupported platform without POSIX dir_fd support",
            code="untrusted-workspace-root",
        )
    failed = False
    try:
        yield sess
    except BaseException:
        failed = True
        if hasattr(sess, "abort"):
            sess.abort()
        raise
    finally:
        if not failed and hasattr(sess, "commit"):
            sess.commit()
        if hasattr(sess, "close"):
            sess.close()


# ---------------------------------------------------------------------------
# High-Level Layered Export & Standalone Manifest Verification
# ---------------------------------------------------------------------------


def write_layered_bundle_in_session(
    session: Any,
    spec: Any,
    frames: Sequence[Any],
    *,
    sheet_png_bytes: bytes,
    sheet_meta_bytes: bytes,
    gif_bytes: bytes,
    contact_bytes: bytes,
    diff_bytes: Optional[bytes] = None,
    normal_frame_bytes: Optional[Sequence[bytes]] = None,
    normal_sheet_bytes: Optional[bytes] = None,
    split_vfx_bytes: Optional[Dict[str, bytes]] = None,
    body_normal_sheet_bytes: Optional[bytes] = None,
    combat_events_bytes: Optional[bytes] = None,
) -> None:
    """Write flattened + layered PNGs, manifest, and sheet artifacts via an already-open session."""
    lspec = spec.layers_spec
    if lspec is None:
        raise SpecError("layers_spec is required for layered export", code="invalid-spec-field")

    has_normals = normal_frame_bytes is not None and normal_sheet_bytes is not None
    has_split_vfx = split_vfx_bytes is not None
    if has_split_vfx and split_vfx_bytes is not None:
        check_closed_keys(split_vfx_bytes, _MANIFEST_SPLIT_VFX_REQ, set(), "split_vfx_bytes", err_cls=SpecError)
    has_body_normal = has_split_vfx and body_normal_sheet_bytes is not None
    has_combat_events = combat_events_bytes is not None

    manifest_dict = build_manifest_dict(
        spec,
        frames,
        normal_maps=has_normals,
        split_vfx=has_split_vfx,
        body_normal_sheet=has_body_normal,
        combat_events=has_combat_events,
    )
    manifest_bytes = serialize_manifest(manifest_dict)

    for idx, fr in enumerate(frames):
        if fr.m2_state is None:
            raise SpecError(f"frame {fr.spec.id!r}: missing m2_state for layered export", code="invalid-spec-field")
        session.write_atomic_bytes(("frames",), f"{spec.name}_{idx:02d}.png", png_bytes(fr.grid.to_image(1)))
        if has_normals and normal_frame_bytes is not None:
            session.write_atomic_bytes(("frames",), f"{spec.name}_{idx:02d}_normal.png", normal_frame_bytes[idx])
        session.write_atomic_bytes(("frames",), f"{spec.name}_{idx:02d}.pgrid", fr.grid.to_text().encode("utf-8"))
        for ldef in lspec.layers:
            layer_grid = Grid(fr.m2_state.layer_colors[ldef.id], fr.grid.palette)
            session.write_atomic_bytes(("layers", ldef.id), f"frame_{idx:03d}.png", png_bytes(layer_grid.to_image(1)))

    session.write_atomic_bytes((), f"{spec.name}.png", sheet_png_bytes)
    if has_normals and normal_sheet_bytes is not None:
        session.write_atomic_bytes((), f"{spec.name}_normal.png", normal_sheet_bytes)
    if has_split_vfx and split_vfx_bytes is not None:
        session.write_atomic_bytes((), f"{spec.name}_vfx_back.png", split_vfx_bytes["vfx_back"])
        session.write_atomic_bytes((), f"{spec.name}_body.png", split_vfx_bytes["body"])
        session.write_atomic_bytes((), f"{spec.name}_vfx_front.png", split_vfx_bytes["vfx_front"])
    if has_body_normal and body_normal_sheet_bytes is not None:
        session.write_atomic_bytes((), f"{spec.name}_body_normal.png", body_normal_sheet_bytes)
    if has_combat_events and combat_events_bytes is not None:
        session.write_atomic_bytes((), f"{spec.name}_combat_events.json", combat_events_bytes)
    # Prune stale un-emitted optional sidecars on in-place (e.g., POSIX pinned dir_fd) rebuilds
    stale_root_files: List[str] = []
    if not has_normals:
        stale_root_files.append(f"{spec.name}_normal.png")
    if not has_split_vfx:
        stale_root_files.extend(
            [
                f"{spec.name}_vfx_back.png",
                f"{spec.name}_body.png",
                f"{spec.name}_vfx_front.png",
            ]
        )
    if not has_body_normal:
        stale_root_files.append(f"{spec.name}_body_normal.png")
    if not has_combat_events:
        stale_root_files.append(f"{spec.name}_combat_events.json")
    if stale_root_files and hasattr(session, "remove_files"):
        session.remove_files((), stale_root_files)
    if not has_normals and hasattr(session, "prune_stale_files"):
        session.prune_stale_files(("frames",), set(), suffix="_normal.png")
    session.write_atomic_bytes((), f"{spec.name}.json", sheet_meta_bytes)
    session.write_atomic_bytes((), f"{spec.name}.gif", gif_bytes)
    session.write_atomic_bytes((), f"{spec.name}_contact.png", contact_bytes)
    if diff_bytes is not None:
        session.write_atomic_bytes((), f"{spec.name}_diff.png", diff_bytes)
    # Write manifest.json LAST inside staging once all payloads are flushed
    session.write_atomic_bytes((), "manifest.json", manifest_bytes)


def write_failure_crops_in_session(
    session: Any,
    frames: Sequence[Any],
    findings: Sequence[Dict[str, Any]],
    out_dir: Path,
    scale: int = 6,
) -> List[Path]:
    """Render annotated anatomy failure crops atomically through the isolated export session."""
    sc = max(4, min(8, int(scale)))
    by_fid = {f.spec.id: f.grid for f in frames}
    written: List[Path] = []
    seen_files: Set[Tuple[str, str]] = set()
    for f in findings:
        if f.get("level") != "warn" or "frame" not in f:
            continue
        fid = str(f["frame"])
        code = str(f["code"])
        if fid not in by_fid or (fid, code) in seen_files:
            continue
        coords = f.get("coords")
        if not coords:
            continue
        seen_files.add((fid, code))
        g = by_fid[fid]
        xs = [int(p[0]) for p in coords]
        ys = [int(p[1]) for p in coords]
        x0 = max(0, min(xs) - 2)
        y0 = max(0, min(ys) - 2)
        x1 = min(g.width, max(xs) + 3)
        y1 = min(g.height, max(ys) + 3)
        crop = g.to_image(1).crop((x0, y0, x1, y1)).resize(
            ((x1 - x0) * sc, (y1 - y0) * sc), Image.Resampling.NEAREST
        )
        draw = ImageDraw.Draw(crop)
        for px, py in coords[:64]:
            rx, ry = (int(px) - x0) * sc, (int(py) - y0) * sc
            draw.rectangle([rx, ry, rx + sc - 1, ry + sc - 1], outline=(255, 40, 40, 255), width=1)
        fname = f"{fid}_{code}.png"
        session.write_atomic_bytes(("anatomy",), fname, png_bytes(crop))
        written.append(out_dir / "anatomy" / fname)
    if hasattr(session, "prune_stale_files"):
        session.prune_stale_files(("anatomy",), {p.name for p in written}, suffix=".png")
    return written


def export_layered_outputs(
    spec: Any,
    frames: Sequence[Any],
    out_dir: Path | str,
    *,
    sheet_png_bytes: bytes = b"",
    sheet_meta_bytes: bytes = b"{}",
    gif_bytes: bytes = b"",
    contact_bytes: bytes = b"",
    diff_bytes: Optional[bytes] = None,
) -> Dict[str, Any]:
    """Write M3-A layered PNGs, flattened PNGs, manifest.json, and verify RGBA composite equivalence."""
    with open_isolated_export_session(out_dir) as session:
        write_layered_bundle_in_session(
            session,
            spec,
            frames,
            sheet_png_bytes=sheet_png_bytes,
            sheet_meta_bytes=sheet_meta_bytes,
            gif_bytes=gif_bytes,
            contact_bytes=contact_bytes,
            diff_bytes=diff_bytes,
        )
        return session.verify_isolated_export()


def verify_standalone_manifest(
    manifest_path: Path | str,
    workspace_root: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Fail-closed standalone manifest.json + referenced PNG composite verification (R54-2)."""
    p = Path(manifest_path)
    w_root = establish_trusted_workspace_root(p, workspace_root=workspace_root, err_cls=SpecError)
    res_manifest, res_dir = verify_entry_contained(p, w_root, err_cls=SpecError)

    def _read_contained(rel_posix: str) -> bytes:
        target = resolve_contained_file(res_dir, rel_posix, res_dir, w_root, max_leading_up=0, err_cls=SpecError)
        return target.read_bytes()

    rep = _verify_manifest_and_images_with_reader(res_manifest.read_bytes(), _read_contained)
    rep["manifest"] = str(res_manifest)
    return rep


def validate_export_scale(export_scale: Any) -> int:
    """Validate integer nearest-neighbor upscale factor (>= 1) for additive export_{K}x/ sidecars."""
    if not is_int_strict(export_scale) or int(export_scale) < 1:
        raise SpecError(
            f"export_scale must be an integer >= 1, got {export_scale!r}",
            code="invalid-spec-field",
        )
    return int(export_scale)


def scale_png_bytes_nearest(raw_png_bytes: bytes, scale: int) -> bytes:
    """Return nearest-neighbor integer-upscaled PNG bytes preserving source mode."""
    k = validate_export_scale(scale)
    if k == 1:
        return raw_png_bytes
    with Image.open(io.BytesIO(raw_png_bytes)) as im:
        scaled = im.resize((im.width * k, im.height * k), Image.Resampling.NEAREST)
        return png_bytes(scaled)
