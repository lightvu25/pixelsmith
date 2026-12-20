"""2-Stage Body Lock: collision-free Pass-2 overlay z-allocation & Tier-1 SHA-256 guard.

Locks Pass-1 body layers with per-(frame, layer) SHA-256 digests in `spec.json["body_lock"]`,
ensures Pass-2 overlay layers (`vfx_back`, `detail_overlay`, `vfx_front`) exist with distinct
`ephemeral_vfx: true` anatomy parts and collision-free `z`-ordering, synchronizes
`visual_plan.json["planes"]["depth_order"]`, `motion_plan.json["part_compliance"]`, and
Policy B `anatomy.lock.json`, and enforces Tier-1 invariant `locked-body-layer-mutated`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .anatomy import (
    SpecError,
    _longest_workspace_prefix,
    _walk_contained_dir,
    check_closed_keys,
    check_no_approval_keys,
    establish_trusted_workspace_root,
    is_int_strict,
    is_symlink_or_junction,
    resolve_contained_file,
    verify_entry_contained,
    write_anatomy_lock,
)
from .ground import is_detail_overlay_layer
from .palette import MAX_COLORS
from .visual_plan import validate_visual_plan

PASS2_OVERLAY_LAYERS: Tuple[str, ...] = ("vfx_back", "detail_overlay", "vfx_front")
_OVERLAY_LAYER_NAMES: Dict[str, str] = {
    "vfx_back": "VFX Back",
    "detail_overlay": "Detail Overlay",
    "vfx_front": "VFX Front",
}
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _default_is_vfx_layer(layer_id: str) -> bool:
    if is_detail_overlay_layer(layer_id):
        return False
    low = str(layer_id).lower()
    return ("vfx" in low) or ("smear" in low)


def _is_ephemeral_layer(layer_id: str, lspec: Any) -> bool:
    """Return True if `layer_id` is a Pass-2 overlay layer or strictly ephemeral VFX layer."""
    if layer_id in PASS2_OVERLAY_LAYERS:
        return True
    anat = lspec.anatomy_spec
    segs = [s for s in lspec.segments.values() if s.layer == layer_id]
    if segs and all(s.ephemeral_vfx or anat.parts[s.part].ephemeral_vfx for s in segs):
        return True
    low = str(layer_id).lower()
    return ("vfx" in low) or ("smear" in low)


def _guard_file_path(
    file_p: Path,
    w_root: Optional[Path],
    bound_root: Optional[Path] = None,
) -> Path:
    """Reject symlinks/junctions and verify workspace & bound containment before read/write."""
    file_abs = Path(os.path.abspath(file_p))
    if is_symlink_or_junction(file_p) or is_symlink_or_junction(file_abs):
        raise SpecError(
            f"path-escapes-trusted-root: symlink/junction target {file_p}",
            code="path-escapes-trusted-root",
        )
    parent_abs = file_abs.parent
    if is_symlink_or_junction(file_p.parent) or is_symlink_or_junction(parent_abs):
        raise SpecError(
            f"path-escapes-trusted-root: symlink/junction parent {file_p.parent}",
            code="path-escapes-trusted-root",
        )
    if w_root is not None:
        eff_bound = bound_root if bound_root is not None else w_root
        p0 = _longest_workspace_prefix(parent_abs, w_root, SpecError)
        res_dir = _walk_contained_dir(parent_abs, p0, eff_bound, w_root, SpecError)
        if file_abs.exists():
            res_entry, _ = verify_entry_contained(file_abs, w_root, err_cls=SpecError)
            if not res_entry.is_relative_to(eff_bound):
                raise SpecError(
                    f"path-escapes-trusted-root: {res_entry} escapes bound root {eff_bound}",
                    code="path-escapes-trusted-root",
                )
            return res_entry
        cand_res = (res_dir / file_abs.name).resolve(strict=False)
        if not cand_res.is_relative_to(eff_bound) or not cand_res.is_relative_to(w_root):
            raise SpecError(
                f"path-escapes-trusted-root: {file_p} escapes trusted root",
                code="path-escapes-trusted-root",
            )
        return res_dir / file_abs.name
    return file_abs


def _write_guarded_text(
    file_p: Path,
    text: str,
    w_root: Optional[Path],
    bound_root: Optional[Path] = None,
) -> Path:
    """Atomically write UTF-8 text after verifying zero symlinks/junctions and strict containment."""
    dst = _guard_file_path(file_p, w_root, bound_root=bound_root)
    res_parent = dst.parent.resolve(strict=True)
    if w_root is not None and not res_parent.is_relative_to(w_root):
        raise SpecError(
            f"path-escapes-trusted-root: parent {res_parent} escapes workspace_root {w_root}",
            code="path-escapes-trusted-root",
        )
    if bound_root is not None and not res_parent.is_relative_to(bound_root):
        raise SpecError(
            f"path-escapes-trusted-root: parent {res_parent} escapes bound_root {bound_root}",
            code="path-escapes-trusted-root",
        )
    payload = text.encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(dir=str(res_parent), prefix=f".{dst.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        if is_symlink_or_junction(file_p) or is_symlink_or_junction(dst):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction target {file_p}",
                code="path-escapes-trusted-root",
            )
        os.replace(tmp_path, dst)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return dst


def validate_body_lock_dict(raw: Any, *, ctx: str = "body_lock") -> Dict[str, Any]:
    """Validate closed `spec.json["body_lock"]` schema and hex SHA-256 digests."""
    if not isinstance(raw, dict):
        raise SpecError(f"{ctx}: body_lock must be an object", code="invalid-field-type")
    check_no_approval_keys(raw, err_cls=SpecError)
    check_closed_keys(
        raw,
        {"locked_layers", "frame_digests"},
        set(),
        ctx,
        err_cls=SpecError,
    )

    ll = raw["locked_layers"]
    if not isinstance(ll, list):
        raise SpecError(f"{ctx}.locked_layers must be a list of layer IDs", code="invalid-field-type")
    if not ll:
        raise SpecError(f"{ctx}.locked_layers must be non-empty", code="invalid-spec-field")
    if any(not isinstance(x, str) or not x.strip() for x in ll):
        raise SpecError(f"{ctx}.locked_layers must contain non-empty strings", code="invalid-field-type")
    if len(set(ll)) != len(ll):
        raise SpecError(f"{ctx}.locked_layers contains duplicate layer IDs", code="invalid-spec-field")

    fd = raw["frame_digests"]
    if not isinstance(fd, dict):
        raise SpecError(f"{ctx}.frame_digests must be an object", code="invalid-field-type")
    norm_fd: Dict[str, Dict[str, str]] = {}
    for fk, l_map in fd.items():
        if not isinstance(fk, str) or not fk.strip() or not isinstance(l_map, dict):
            raise SpecError(f"{ctx}.frame_digests[{fk!r}] must be an object", code="invalid-field-type")
        norm_lmap: Dict[str, str] = {}
        for lk, dg in l_map.items():
            if not isinstance(lk, str) or not lk.strip() or not isinstance(dg, str):
                raise SpecError(
                    f"{ctx}.frame_digests[{fk!r}][{lk!r}] must be a hex sha256 string",
                    code="invalid-field-type",
                )
            if not _SHA256_HEX_RE.fullmatch(dg):
                raise SpecError(
                    f"{ctx}.frame_digests[{fk!r}][{lk!r}] must be a 64-char hex sha256 digest (got {dg!r})",
                    code="invalid-spec-field",
                )
            norm_lmap[lk] = dg.lower()
        norm_fd[fk] = norm_lmap

    return {
        "locked_layers": list(ll),
        "frame_digests": norm_fd,
    }


def _layer_color_sha256(layer_colors_arr: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(layer_colors_arr, dtype=np.int16).tobytes()).hexdigest()


def compute_body_layer_digests(
    spec: Any,
    frames: Sequence[Any],
    *,
    locked_layers: Sequence[str],
) -> Dict[str, Dict[str, str]]:
    """Compute `{frame_id: {layer_id: sha256_hex}}` over M2 `layer_colors` arrays."""
    lspec = getattr(spec, "layers_spec", None)
    if lspec is None:
        raise SpecError("body-lock requires an M2 multi-layer spec (layers.json)", code="invalid-spec-field")
    ll = list(locked_layers)
    if not ll:
        raise SpecError("locked_layers must be non-empty", code="invalid-spec-field")
    for lid in ll:
        if lid not in lspec.layers_by_id:
            raise SpecError(
                f"unknown locked layer {lid!r} not in layers.json",
                code="unknown-reference-id",
            )

    digests: Dict[str, Dict[str, str]] = {}
    for rf in frames:
        fid = str(rf.spec.id)
        m2 = getattr(rf, "m2_state", None)
        if m2 is None:
            raise SpecError(f"frame {fid!r} lacks M2 layer state", code="invalid-spec-field")
        fmap: Dict[str, str] = {}
        for lid in ll:
            if lid not in m2.layer_colors:
                raise SpecError(
                    f"frame {fid!r} missing locked layer {lid!r}",
                    code="unknown-reference-id",
                )
            fmap[lid] = _layer_color_sha256(m2.layer_colors[lid])
        digests[fid] = fmap
    return digests


def allocate_overlay_z_values(
    existing_layers: Sequence[Mapping[str, Any]],
    *,
    is_vfx_fn: Callable[[str], bool] = _default_is_vfx_layer,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Allocate collision-free `z` values for `vfx_back`, `detail_overlay`, and `vfx_front`.

    Returns `(updated_layers_sorted_asc, {"vfx_back": z, "detail_overlay": z, "vfx_front": z})`.
    If all three overlay layers already exist, returns existing layers unchanged with zero mutations.
    """
    layers: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, raw_l in enumerate(existing_layers):
        lobj = dict(raw_l)
        lid = str(lobj.get("id", ""))
        lz = lobj.get("z")
        if not lid or not is_int_strict(lz):
            raise SpecError(f"layers[{idx}] must have string 'id' and int 'z'", code="invalid-field-type")
        if lid in seen_ids:
            raise SpecError(f"duplicate layer id {lid!r}", code="duplicate-rule-id")
        seen_ids.add(lid)
        lobj["z"] = int(lz)
        layers.append(lobj)

    layers.sort(key=lambda item: int(item["z"]))
    by_id = {str(l["id"]): l for l in layers}

    if all(ov in by_id for ov in PASS2_OVERLAY_LAYERS):
        return layers, {ov: int(by_id[ov]["z"]) for ov in PASS2_OVERLAY_LAYERS}

    body_layers = [
        l for l in layers
        if str(l["id"]) not in PASS2_OVERLAY_LAYERS and not bool(is_vfx_fn(str(l["id"])))
    ]
    if body_layers:
        max_body_z = max(int(l["z"]) for l in body_layers)
    elif layers:
        max_body_z = max(int(l["z"]) for l in layers)
    else:
        max_body_z = 20

    front_vfx_layers = [
        l for l in layers
        if str(l["id"]) not in ("vfx_back", "detail_overlay")
        and (str(l["id"]) == "vfx_front" or bool(is_vfx_fn(str(l["id"]))))
        and int(l["z"]) > max_body_z
    ]

    # 1. detail_overlay strictly between max_body_z and any existing front VFX
    if "detail_overlay" not in by_id:
        if front_vfx_layers:
            min_front_vfx_z = min(int(l["z"]) for l in front_vfx_layers)
            if min_front_vfx_z - max_body_z < 2:
                for lobj in layers:
                    if int(lobj["z"]) >= min_front_vfx_z:
                        lobj["z"] = int(lobj["z"]) + 10
                detail_z = max_body_z + 5
            else:
                detail_z = (max_body_z + min_front_vfx_z) // 2
                used_zs = {int(l["z"]) for l in layers}
                if detail_z in used_zs:
                    free_zs = [z for z in range(max_body_z + 1, min_front_vfx_z) if z not in used_zs]
                    if free_zs:
                        detail_z = free_zs[len(free_zs) // 2]
                    else:
                        for lobj in layers:
                            if int(lobj["z"]) >= min_front_vfx_z:
                                lobj["z"] = int(lobj["z"]) + 10
                        detail_z = max_body_z + 5
        else:
            used_zs = {int(l["z"]) for l in layers}
            detail_z = max_body_z + 10
            while detail_z in used_zs:
                detail_z += 1
        det_entry = {
            "id": "detail_overlay",
            "name": _OVERLAY_LAYER_NAMES["detail_overlay"],
            "z": int(detail_z),
            "visible": True,
            "opacity": 255,
        }
        layers.append(det_entry)
        by_id["detail_overlay"] = det_entry

    # 2. vfx_back strictly behind every existing layer
    if "vfx_back" not in by_id:
        min_all_z = min(int(l["z"]) for l in layers) if layers else 10
        vb_entry = {
            "id": "vfx_back",
            "name": _OVERLAY_LAYER_NAMES["vfx_back"],
            "z": int(min_all_z - 5),
            "visible": True,
            "opacity": 255,
        }
        layers.append(vb_entry)
        by_id["vfx_back"] = vb_entry

    # 3. vfx_front strictly in front of every existing layer (including detail_overlay & existing vfx)
    if "vfx_front" not in by_id:
        max_all_z = max(int(l["z"]) for l in layers) if layers else 40
        vf_entry = {
            "id": "vfx_front",
            "name": _OVERLAY_LAYER_NAMES["vfx_front"],
            "z": int(max_all_z + 10),
            "visible": True,
            "opacity": 255,
        }
        layers.append(vf_entry)
        by_id["vfx_front"] = vf_entry

    layers.sort(key=lambda item: int(item["z"]))
    zs_final = [int(l["z"]) for l in layers]
    if len(zs_final) != len(set(zs_final)):
        raise SpecError(f"duplicate-layer-z: collision in allocated z values {zs_final}", code="duplicate-layer-z")
    return layers, {ov: int(by_id[ov]["z"]) for ov in PASS2_OVERLAY_LAYERS}


def _choose_overlay_segment_id(ov_name: str, existing_segments: Mapping[str, Any]) -> str:
    for cand in (f"seg_{ov_name}", ov_name, f"seg_pass2_{ov_name}"):
        if cand not in existing_segments:
            return cand
    k = 1
    while f"seg_pass2_{ov_name}_{k}" in existing_segments:
        k += 1
    return f"seg_pass2_{ov_name}_{k}"


def lock_body_layers(
    spec_path: str | Path,
    *,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Lock Pass-1 non-VFX body layers and ensure collision-free Pass-2 overlay layers exist."""
    from .anim import load_spec, resolve_frames

    sp = Path(spec_path)
    if sp.is_dir():
        sp = sp / "spec.json"
    w_arg = str(workspace_root) if workspace_root is not None else None
    spec = load_spec(str(sp), workspace_root=w_arg)

    if spec.layers_spec is None or spec.anatomy_spec is None:
        raise SpecError(
            f"{spec.path}: lock-body requires an M2 multi-layer spec with 'anatomy' and 'layers'",
            code="invalid-spec-field",
        )

    w_root = spec.workspace_root
    sprite_root = spec.sprite_root
    assert w_root is not None and sprite_root is not None
    lspec = spec.layers_spec
    anat = spec.anatomy_spec

    spec_file = _guard_file_path(spec.path, w_root)
    anat_file = _guard_file_path(anat.path, w_root, bound_root=sprite_root)
    layers_file = _guard_file_path(lspec.path, w_root, bound_root=sprite_root)

    locked_layers = [ld.id for ld in lspec.layers if not _is_ephemeral_layer(ld.id, lspec)]
    if not locked_layers:
        raise SpecError(
            f"{spec.path}: no non-VFX body layers found to lock in {layers_file}",
            code="invalid-spec-field",
        )

    anat_raw = json.loads(anat_file.read_text(encoding="utf-8"))
    layers_raw = json.loads(layers_file.read_text(encoding="utf-8"))
    check_no_approval_keys(anat_raw, err_cls=SpecError)
    check_no_approval_keys(layers_raw, err_cls=SpecError)

    existing_layer_ids = {str(l["id"]) for l in layers_raw["layers"]}
    missing_overlays = [ov for ov in PASS2_OVERLAY_LAYERS if ov not in existing_layer_ids]
    anatomy_lock_resigned = False

    if missing_overlays:
        def _is_vfx_for_z(lid: str) -> bool:
            if is_detail_overlay_layer(lid):
                return False
            return _is_ephemeral_layer(lid, lspec)

        updated_layers, _overlay_z = allocate_overlay_z_values(
            layers_raw["layers"],
            is_vfx_fn=_is_vfx_for_z,
        )

        # Condition C2b: distinct ephemeral_vfx=true parts in anatomy.json
        anat_parts = anat_raw["parts"]
        for ov_name in missing_overlays:
            if ov_name in anat_parts:
                if not bool(anat_parts[ov_name].get("ephemeral_vfx", False)):
                    raise SpecError(
                        f"{anat_file}: existing part {ov_name!r} is not ephemeral_vfx=true",
                        code="invalid-spec-field",
                    )
            else:
                anat_parts[ov_name] = {
                    "parent": None,
                    "mirror_of": None,
                    "is_attachment_unit": False,
                    "topology": {"mode": "multi", "max_components": 32},
                    "connectivity": 8,
                    "ephemeral_vfx": True,
                }
        if len(anat_parts) > MAX_COLORS:
            raise SpecError(
                f"legend-capacity-exceeded: adding overlay parts exceeds {MAX_COLORS} parts",
                code="legend-capacity-exceeded",
            )

        # Update layers.json (sorted by ascending z) + matching ephemeral_vfx=true segments
        layers_raw["layers"] = updated_layers
        segs_map = layers_raw["segments"]
        for ov_name in missing_overlays:
            has_seg = any(
                isinstance(sdef, dict) and sdef.get("part") == ov_name and sdef.get("layer") == ov_name
                for sdef in segs_map.values()
            )
            if not has_seg:
                seg_id = _choose_overlay_segment_id(ov_name, segs_map)
                segs_map[seg_id] = {
                    "part": ov_name,
                    "layer": ov_name,
                    "mirror_segment": None,
                    "ephemeral_vfx": True,
                }
        if len(segs_map) > MAX_COLORS:
            raise SpecError(
                f"legend-capacity-exceeded: adding overlay segments exceeds {MAX_COLORS} segments",
                code="legend-capacity-exceeded",
            )

        # Pre-validate and prepare sibling visual_plan.json files (spec dir & anatomy dir)
        new_depth_order = [str(l["id"]) for l in updated_layers]
        vp_updates: List[Tuple[Path, Dict[str, Any]]] = []
        seen_vp: set[Path] = set()
        for vp_cand in (spec.dir / "visual_plan.json", anat_file.parent / "visual_plan.json"):
            if is_symlink_or_junction(vp_cand):
                raise SpecError(
                    f"path-escapes-trusted-root: symlink/junction {vp_cand}",
                    code="path-escapes-trusted-root",
                )
            if not vp_cand.exists():
                continue
            vp_res = _guard_file_path(vp_cand, w_root)
            if vp_res in seen_vp:
                continue
            seen_vp.add(vp_res)
            try:
                vp_raw = json.loads(vp_res.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise SpecError(f"{vp_res}: invalid JSON ({exc})", code="invalid-spec-field") from exc
            check_no_approval_keys(vp_raw, err_cls=SpecError)
            if isinstance(vp_raw, dict) and isinstance(vp_raw.get("planes"), dict):
                vp_raw["planes"]["depth_order"] = list(new_depth_order)
                validate_visual_plan(
                    vp_raw,
                    plan_dir=vp_res.parent,
                    anatomy_parts=list(anat_parts.keys()),
                    workspace_root=w_root,
                )
                vp_updates.append((vp_res, vp_raw))

        # Pre-validate optional motion_plan.json part_compliance sync
        mp_update: Optional[Tuple[Path, Dict[str, Any]]] = None
        if spec.motion_plan is not None:
            mp_res = resolve_contained_file(
                spec.dir, spec.motion_plan, sprite_root, w_root, max_leading_up=2, err_cls=SpecError
            )
            mp_res = _guard_file_path(mp_res, w_root, bound_root=sprite_root)
            try:
                mp_raw = json.loads(mp_res.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise SpecError(f"{mp_res}: invalid JSON ({exc})", code="invalid-spec-field") from exc
            check_no_approval_keys(mp_raw, err_cls=SpecError)
            if isinstance(mp_raw, dict) and isinstance(mp_raw.get("part_compliance"), dict):
                pc = mp_raw["part_compliance"]
                changed_mp = False
                for ov_name in missing_overlays:
                    if ov_name not in pc:
                        pc[ov_name] = {"class": "vfx_emissive", "layer": ov_name}
                        changed_mp = True
                if changed_mp:
                    mp_update = (mp_res, mp_raw)

        # Pre-guard anatomy.lock.json before writing anything
        lock_cand = anat_file.parent / "anatomy.lock.json"
        if is_symlink_or_junction(lock_cand):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction {lock_cand}",
                code="path-escapes-trusted-root",
            )
        has_lock = lock_cand.exists()
        if has_lock:
            _guard_file_path(lock_cand, w_root, bound_root=sprite_root)

        # Commit guarded writes
        _write_guarded_text(anat_file, json.dumps(anat_raw, indent=2) + "\n", w_root, bound_root=sprite_root)
        _write_guarded_text(layers_file, json.dumps(layers_raw, indent=2) + "\n", w_root, bound_root=sprite_root)
        for vp_p, vp_obj in vp_updates:
            _write_guarded_text(vp_p, json.dumps(vp_obj, indent=2) + "\n", w_root)
        if mp_update is not None:
            mp_p, mp_obj = mp_update
            _write_guarded_text(mp_p, json.dumps(mp_obj, indent=2) + "\n", w_root, bound_root=sprite_root)

        if has_lock:
            write_anatomy_lock(
                str(anat_file),
                workspace_root=w_root,
                layers_path=str(layers_file),
            )
            anatomy_lock_resigned = True

    # Reload spec, resolve frames, compute SHA-256 digests over locked non-VFX body layers
    spec_reloaded = load_spec(str(spec_file), workspace_root=str(w_root))
    assert spec_reloaded.layers_spec is not None
    frames = resolve_frames(spec_reloaded)
    digests = compute_body_layer_digests(spec_reloaded, frames, locked_layers=locked_layers)
    body_lock_obj = validate_body_lock_dict(
        {"locked_layers": list(locked_layers), "frame_digests": digests},
        ctx=f"{spec_file}: body_lock",
    )

    spec_raw = json.loads(spec_file.read_text(encoding="utf-8"))
    check_no_approval_keys(spec_raw, err_cls=SpecError)
    spec_raw["body_lock"] = body_lock_obj
    _write_guarded_text(spec_file, json.dumps(spec_raw, indent=2) + "\n", w_root)

    return {
        "spec": str(spec_file),
        "locked_layers": list(locked_layers),
        "overlay_layers_added": list(missing_overlays),
        "layer_z_order": [{"id": ld.id, "z": int(ld.z)} for ld in spec_reloaded.layers_spec.layers],
        "frames_locked": len(frames),
        "anatomy_lock_resigned": anatomy_lock_resigned,
    }


def unlock_body_layers(
    spec_path: str | Path,
    *,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Remove `body_lock` from `spec.json` cleanly while enforcing containment/symlink guards."""
    from .anim import load_spec

    sp = Path(spec_path)
    if sp.is_dir():
        sp = sp / "spec.json"
    w_arg = str(workspace_root) if workspace_root is not None else None
    spec = load_spec(str(sp), workspace_root=w_arg)

    w_root = spec.workspace_root
    if w_root is None and workspace_root is not None:
        w_root = establish_trusted_workspace_root(sp, workspace_root=workspace_root, err_cls=SpecError)

    spec_file = _guard_file_path(spec.path, w_root)
    raw = json.loads(spec_file.read_text(encoding="utf-8"))
    check_no_approval_keys(raw, err_cls=SpecError)
    prev_bl = raw.pop("body_lock", None)
    had_lock = prev_bl is not None
    prev_layers = list(prev_bl.get("locked_layers", [])) if isinstance(prev_bl, dict) else []
    if had_lock:
        _write_guarded_text(spec_file, json.dumps(raw, indent=2) + "\n", w_root)

    return {
        "spec": str(spec_file),
        "unlocked": True,
        "had_body_lock": had_lock,
        "removed_locked_layers": prev_layers,
    }


def verify_body_lock(spec: Any, frames: Sequence[Any]) -> List[Dict[str, Any]]:
    """Verify Pass-1 locked body layers are bit-exact across all frames (Tier-1 invariant)."""
    raw_bl = getattr(spec, "body_lock", None)
    if raw_bl is None:
        return []
    bl = validate_body_lock_dict(raw_bl, ctx="spec.body_lock")
    locked_layers: List[str] = bl["locked_layers"]
    frame_digests: Dict[str, Dict[str, str]] = bl["frame_digests"]

    findings: List[Dict[str, Any]] = []
    frames_by_id = {str(rf.spec.id): rf for rf in frames}

    # 1. Flag any locked frame missing from resolved frames
    for fid, lmap in frame_digests.items():
        if fid not in frames_by_id:
            for lid in locked_layers:
                expected = lmap.get(lid)
                findings.append({
                    "level": "fail",
                    "tier": "tier1_invariants",
                    "code": "locked-body-layer-mutated",
                    "frame": fid,
                    "layer": lid,
                    "expected_sha256": expected,
                    "actual_sha256": None,
                    "message": (
                        f"frame ({fid}) locked body layer {lid!r} is missing from resolved frames "
                        f"(expected {expected[:12] if expected else 'digest'})."
                    ),
                })

    # 2. Verify every resolved frame and every locked layer digest
    for rf in frames:
        fid = str(rf.spec.id)
        m2 = getattr(rf, "m2_state", None)
        lmap = frame_digests.get(fid)
        for lid in locked_layers:
            expected = lmap.get(lid) if isinstance(lmap, dict) else None
            actual: Optional[str] = None
            if m2 is not None and lid in m2.layer_colors:
                actual = _layer_color_sha256(m2.layer_colors[lid])

            if lmap is None:
                findings.append({
                    "level": "fail",
                    "tier": "tier1_invariants",
                    "code": "locked-body-layer-mutated",
                    "frame": fid,
                    "layer": lid,
                    "expected_sha256": None,
                    "actual_sha256": actual,
                    "message": (
                        f"frame ({fid}) is absent from spec.body_lock.frame_digests "
                        f"for locked body layer {lid!r}."
                    ),
                })
                continue

            if expected is None:
                findings.append({
                    "level": "fail",
                    "tier": "tier1_invariants",
                    "code": "locked-body-layer-mutated",
                    "frame": fid,
                    "layer": lid,
                    "expected_sha256": None,
                    "actual_sha256": actual,
                    "message": (
                        f"frame ({fid}) is missing expected digest for locked body layer {lid!r}."
                    ),
                })
                continue

            if actual is None:
                findings.append({
                    "level": "fail",
                    "tier": "tier1_invariants",
                    "code": "locked-body-layer-mutated",
                    "frame": fid,
                    "layer": lid,
                    "expected_sha256": expected,
                    "actual_sha256": None,
                    "message": (
                        f"frame ({fid}) is missing locked body layer {lid!r} in M2 layer state "
                        f"(expected {expected[:12]})."
                    ),
                })
                continue

            if actual != expected:
                findings.append({
                    "level": "fail",
                    "tier": "tier1_invariants",
                    "code": "locked-body-layer-mutated",
                    "frame": fid,
                    "layer": lid,
                    "expected_sha256": expected,
                    "actual_sha256": actual,
                    "message": (
                        f"frame ({fid}) locked body layer {lid!r} was mutated after Pass-1 body lock "
                        f"(expected {expected[:12]}, got {actual[:12]}); paint Pass-2 overlays only on "
                        "vfx_back / detail_overlay / vfx_front."
                    ),
                })

    return findings
