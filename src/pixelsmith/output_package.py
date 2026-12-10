"""Working Three-Form Output Package Exporter & 9-Point OD-F Output-Integrity Verifier (R2a / R3).

Implements Pixelsmith's engine-agnostic three-form output contract (`OD-F`):
  - Form A: Composite output (`<name>.png`, lossless `composite_frames/NNN.png` for animated,
            `<name>.gif` preview with explicit alpha/timing warnings, optional `<name>.apng` in R3,
            optional `<name>_sheet.png` + `<name>_sheet.json`).
  - Form B: Independent editable component/layer PNG package (`layers/<nn>_<id>/layer.json` +
            `image.png` for static components or `frames/NNN.png` for animated components) and
            portable `manifest.json` (`pixelsmith-asset-manifest/2`) written LAST inside
            same-volume staging (`StagedPackagePublisher`, `ED-02`).
  - Form C: ONE editable multi-layer / multi-frame native `.aseprite` project preserving layer
            names, z-order, opacity, blend modes, alpha, and frame timings.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .anatomy import SpecError, resolve_contained_file
from .aseprite_io import (
    AsepriteTagInfo,
    encode_aseprite_indexed256_bytes,
    encode_aseprite_rgba_bytes,
    read_aseprite_rgba,
)
from .compositor import (
    BLEND_ID_TO_NAME,
    CompositeLayerInput,
    composite_rgba_stack,
    normalize_blend_mode,
)
from .palette import (
    MAX_INDEXED_COLORS,
    RGB,
    encode_indexed_png_bytes,
    encode_rgba_png_bytes,
    indexed_to_rgba,
    nearest_indices,
    to_hex,
)
from .safety import (
    BACKUP_PREFIX,
    STAGE_PREFIX,
    StagedPackagePublisher,
    sanitize_layer_filename,
    validate_canvas_bounds,
)

ASSET_MANIFEST_SCHEMA = "pixelsmith-asset-manifest/2"
SEPARABILITY_MODES = ("independent_layer", "delta_overlay", "baked_stage")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class PackageLayerSpec:
    """Declarative layer definition & frame buffers for three-form package export."""

    id: str
    frames_rgba: Sequence[np.ndarray]  # 1 frame if static else N frames; full canvas (H,W,4) or cropped
    z: int = 0
    name: Optional[str] = None
    role: str = "layer"
    visible: bool = True
    opacity: int = 255
    blend_mode: str = "normal"
    static: bool = False
    cropped: bool = False
    offset: Tuple[int, int] = (0, 0)
    separability: str = "independent_layer"
    frames_indexed: Optional[Sequence[np.ndarray]] = None
    cel_opacities: Optional[Sequence[int]] = None
    sub_details: Optional[List[Dict[str, Any]]] = None
    promoted_from_layer: Optional[str] = None
    detail_meta: Optional[Dict[str, Any]] = None


def _expand_to_canvas_rgba(
    arr: np.ndarray,
    width: int,
    height: int,
    offset: Tuple[int, int],
) -> np.ndarray:
    """Place a full-canvas or cropped `(ch, cw, 4)` array onto a `(height, width, 4)` RGBA canvas."""
    a = np.asarray(arr, dtype=np.uint8)
    ox, oy = int(offset[0]), int(offset[1])
    if ox == 0 and oy == 0 and a.shape == (height, width, 4):
        return a
    out = np.zeros((height, width, 4), dtype=np.uint8)
    sh, sw = a.shape[:2]
    sx0, sy0 = max(0, -ox), max(0, -oy)
    dx0, dy0 = max(0, ox), max(0, oy)
    cw = min(sw - sx0, width - dx0)
    ch = min(sh - sy0, height - dy0)
    if cw > 0 and ch > 0:
        out[dy0 : dy0 + ch, dx0 : dx0 + cw] = a[sy0 : sy0 + ch, sx0 : sx0 + cw]
    return out


def _encode_gif_preview_bytes(
    composite_frames: Sequence[np.ndarray],
    durations_ms: Sequence[int],
    *,
    loop: bool = True,
    direction: str = "forward",
    scale: int = 1,
    has_translucent_layers: bool = False,
) -> Tuple[bytes, List[str]]:
    """Build non-authoritative GIF preview with honest centisecond/partial-alpha warnings."""
    warnings: List[str] = []
    has_partial_alpha = bool(has_translucent_layers) or any(
        bool(((f[..., 3] > 0) & (f[..., 3] < 255)).any()) for f in composite_frames
    )
    if has_partial_alpha:
        warnings.append(
            "gif-alpha-lossy: GIF89a supports 1-bit transparency only; partial alpha (1..254) or translucent layers are preview-only in GIF; use composite_frames/, layers/, .apng, or .aseprite as authoritative."
        )
    if any(int(d) % 10 != 0 for d in durations_ms):
        warnings.append(
            "gif-centisecond-rounding: GIF frame delays round to 10ms centiseconds; exact ms timings live in manifest.json and .aseprite."
        )

    order = list(range(len(composite_frames)))
    if direction == "reverse":
        order = list(reversed(order))
    elif direction == "pingpong" and len(order) > 2:
        order = order + list(range(len(order) - 2, 0, -1))

    pil_frames: List[Image.Image] = []
    out_durs: List[int] = []
    sc = max(1, int(scale))
    for idx in order:
        arr = composite_frames[idx]
        im = Image.fromarray(arr, mode="RGBA")
        if sc > 1:
            im = im.resize((im.width * sc, im.height * sc), Image.Resampling.NEAREST)
        # Quantize to <=255 colors + transparent index 255 for preview
        rgb_q = im.convert("RGB").quantize(colors=255, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        q_arr = np.asarray(rgb_q).copy()
        a_arr = np.asarray(im)[..., 3]
        q_arr[a_arr < 128] = 255
        pal_raw = list(rgb_q.getpalette() or [])[: 255 * 3]
        if len(pal_raw) < 255 * 3:
            pal_raw.extend([0] * (255 * 3 - len(pal_raw)))
        pal_raw.extend([0, 0, 0])
        pf = Image.fromarray(q_arr, mode="P")
        pf.putpalette(pal_raw)
        pil_frames.append(pf)
        out_durs.append(max(20, int(round(int(durations_ms[idx]) / 10.0) * 10)))

    buf = io.BytesIO()
    pil_frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=pil_frames[1:],
        duration=out_durs,
        loop=0 if loop else 1,
        disposal=2,
        transparency=255,
        optimize=False,
    )
    return buf.getvalue(), warnings


def encode_apng_bytes(
    composite_frames: Sequence[np.ndarray],
    durations_ms: Sequence[int],
    *,
    loop: bool = True,
    direction: str = "forward",
    scale: int = 1,
) -> bytes:
    """Encode lossless full-alpha animated PNG (`.apng`, R3 user-facing preview)."""
    if not composite_frames:
        raise SpecError("cannot encode empty APNG", code="invalid-spec-field")
    order = list(range(len(composite_frames)))
    if direction == "reverse":
        order = list(reversed(order))
    elif direction == "pingpong" and len(order) > 2:
        order = order + list(range(len(order) - 2, 0, -1))
    sc = max(1, int(scale))
    imgs: List[Image.Image] = []
    durs: List[int] = []
    for idx in order:
        im = Image.fromarray(np.asarray(composite_frames[idx], dtype=np.uint8), mode="RGBA")
        if sc > 1:
            im = im.resize((im.width * sc, im.height * sc), Image.Resampling.NEAREST)
        imgs.append(im)
        durs.append(max(1, int(durations_ms[idx])))
    buf = io.BytesIO()
    imgs[0].save(
        buf,
        format="PNG",
        save_all=True,
        append_images=imgs[1:],
        duration=durs,
        loop=0 if loop else 1,
        disposal=1,
        blend=0,
    )
    return buf.getvalue()


def export_three_form_package(
    *,
    name: str,
    out_dir: str | Path,
    width: int,
    height: int,
    layers: Sequence[PackageLayerSpec],
    asset_kind: str = "static",
    color_mode: str = "rgba",
    palette: Optional[Sequence[RGB]] = None,
    frame_durations_ms: Sequence[int] = (100,),
    frame_events: Optional[Sequence[Sequence[str]]] = None,
    pivot_norm: Tuple[float, float] = (0.5, 0.0),
    pivot_origin: str = "bottom_left",
    loop: bool = True,
    direction: str = "forward",
    emit_sheet: bool = False,
    emit_apng: bool = False,
    preview_scale: int = 1,
    extra_warnings: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Export a complete verified three-form package (`OD-F`) via same-volume staged publication (`ED-02`)."""
    if asset_kind not in ("static", "animated"):
        raise SpecError(f"asset_kind must be 'static' or 'animated' (got {asset_kind!r})", code="invalid-spec-field")
    if color_mode not in ("indexed", "rgba"):
        raise SpecError(f"color_mode must be 'indexed' or 'rgba' (got {color_mode!r})", code="invalid-spec-field")
    if not layers:
        raise SpecError("three-form package requires at least one layer", code="invalid-spec-field")

    n_frames = len(frame_durations_ms)
    validate_canvas_bounds(int(width), int(height), frames=n_frames, label=name)
    if asset_kind == "static" and n_frames != 1:
        raise SpecError(f"static asset must have exactly 1 frame (got {n_frames})", code="invalid-spec-field")
    if asset_kind == "animated" and n_frames < 1:
        raise SpecError("animated asset must have >= 1 frame", code="invalid-spec-field")

    if color_mode == "indexed":
        if not palette:
            raise SpecError("indexed color_mode requires an explicit palette", code="invalid-spec-field")
        if len(palette) > MAX_INDEXED_COLORS:
            raise SpecError(
                f"indexed color_mode supports at most {MAX_INDEXED_COLORS} opaque colors (got {len(palette)})",
                code="palette-exceeds-255",
            )

    safe_pkg_name = sanitize_layer_filename(name, fallback="asset")
    ordered_layers = sorted(layers, key=lambda l: l.z)
    seen_ids: set[str] = set()
    used_dir_slugs: set[str] = set()
    layer_slugs: List[str] = []
    for ord_i, ld in enumerate(ordered_layers):
        if ld.id in seen_ids:
            raise SpecError(f"duplicate layer id {ld.id!r}", code="invalid-spec-field")
        seen_ids.add(ld.id)
        normalize_blend_mode(ld.blend_mode)
        if not (0 <= int(ld.opacity) <= 255):
            raise SpecError(f"layer {ld.id!r}: opacity must be 0..255", code="invalid-spec-field")
        if ld.separability not in SEPARABILITY_MODES:
            raise SpecError(f"layer {ld.id!r}: invalid separability {ld.separability!r}", code="invalid-spec-field")
        expected_len = 1 if (asset_kind == "static" or ld.static) else n_frames
        if len(ld.frames_rgba) != expected_len:
            raise SpecError(
                f"layer {ld.id!r}: expected {expected_len} frame(s) (static={ld.static}), got {len(ld.frames_rgba)}",
                code="invalid-spec-field",
            )
        if ld.frames_indexed is not None and len(ld.frames_indexed) != expected_len:
            raise SpecError(
                f"layer {ld.id!r}: expected {expected_len} indexed frame(s) (static={ld.static}), got {len(ld.frames_indexed)}",
                code="invalid-spec-field",
            )
        if (asset_kind == "static" or ld.static) and ld.cel_opacities is not None:
            if any(int(c) != 255 for c in ld.cel_opacities):
                raise SpecError(
                    f"layer {ld.id!r}: static layer cannot carry non-255 cel_opacities {list(ld.cel_opacities)!r}; fold into layer opacity or set static=False",
                    code="invalid-spec-field",
                )
        if color_mode == "indexed":
            for fa in ld.frames_rgba:
                a_ch = np.asarray(fa, dtype=np.uint8)[..., 3]
                if bool(((a_ch > 0) & (a_ch < 255)).any()):
                    raise SpecError(
                        f"layer {ld.id!r}: partial alpha (1..254) cannot be silently quantized in 'indexed' mode; use color_mode='rgba'",
                        code="alpha-loss-in-indexed-mode",
                    )
        slug_base = sanitize_layer_filename(ld.id, used=used_dir_slugs, fallback=f"layer_{ord_i}")
        layer_slugs.append(f"{ord_i:02d}_{slug_base}")

    # Precompute full-canvas RGBA frames per layer + exact composite frames
    per_layer_full_rgba: List[List[np.ndarray]] = []
    for ld in ordered_layers:
        is_stat = asset_kind == "static" or ld.static
        if is_stat:
            full0 = _expand_to_canvas_rgba(ld.frames_rgba[0], width, height, ld.offset)
            per_layer_full_rgba.append([full0] * n_frames)
        else:
            per_layer_full_rgba.append(
                [_expand_to_canvas_rgba(ld.frames_rgba[fi], width, height, ld.offset) for fi in range(n_frames)]
            )

    composite_frames: List[np.ndarray] = []
    for fi in range(n_frames):
        stack = []
        for li, ld in enumerate(ordered_layers):
            cop = int(ld.cel_opacities[fi]) if (ld.cel_opacities is not None and fi < len(ld.cel_opacities)) else 255
            stack.append(
                CompositeLayerInput(
                    id=ld.id,
                    rgba=per_layer_full_rgba[li][fi],
                    z=ld.z,
                    visible=ld.visible,
                    opacity=int(ld.opacity),
                    cel_opacity=cop,
                    blend_mode=ld.blend_mode,
                )
            )
        composite_frames.append(composite_rgba_stack(width, height, stack))

    # Build Form C (.aseprite) bytes
    ase_layer_specs = [
        {
            "name": ld.name or ld.id,
            "visible": bool(ld.visible),
            "opacity": int(ld.opacity),
            "blend_mode": ld.blend_mode,
        }
        for ld in ordered_layers
    ]
    ase_tags = (
        [
            AsepriteTagInfo(
                name=safe_pkg_name,
                from_frame=0,
                to_frame=n_frames - 1,
                direction=direction,
                repeat=0 if loop else 1,
            )
        ]
        if asset_kind == "animated"
        else None
    )
    cel_op_matrix: List[List[int]] = []
    for fi in range(n_frames):
        row_ops: List[int] = []
        for ld in ordered_layers:
            cop = int(ld.cel_opacities[fi]) if (ld.cel_opacities is not None and fi < len(ld.cel_opacities)) else 255
            row_ops.append(cop)
        cel_op_matrix.append(row_ops)

    if color_mode == "indexed" and all(ld.frames_indexed is not None for ld in ordered_layers):
        idx_matrix: List[List[np.ndarray]] = []
        for fi in range(n_frames):
            row_idx: List[np.ndarray] = []
            for ld in ordered_layers:
                assert ld.frames_indexed is not None
                src_i = ld.frames_indexed[0] if (asset_kind == "static" or ld.static) else ld.frames_indexed[fi]
                # Expand cropped index frame if offset != (0,0)
                if ld.offset == (0, 0) and src_i.shape == (height, width):
                    row_idx.append(np.asarray(src_i, dtype=np.int16))
                else:
                    full_i = np.full((height, width), -1, dtype=np.int16)
                    sh, sw = src_i.shape
                    ox, oy = int(ld.offset[0]), int(ld.offset[1])
                    sx0, sy0 = max(0, -ox), max(0, -oy)
                    dx0, dy0 = max(0, ox), max(0, oy)
                    cw, ch = min(sw - sx0, width - dx0), min(sh - sy0, height - dy0)
                    if cw > 0 and ch > 0:
                        full_i[dy0 : dy0 + ch, dx0 : dx0 + cw] = src_i[sy0 : sy0 + ch, sx0 : sx0 + cw]
                    row_idx.append(full_i)
            idx_matrix.append(row_idx)
        ase_bytes = encode_aseprite_indexed256_bytes(
            width=width,
            height=height,
            palette=palette or [],
            layer_specs=ase_layer_specs,
            layer_frame_arrays=idx_matrix,
            frame_durations_ms=frame_durations_ms,
            tags=ase_tags,
            cel_opacities=cel_op_matrix,
        )
    else:
        rgba_matrix = [[per_layer_full_rgba[li][fi] for li in range(len(ordered_layers))] for fi in range(n_frames)]
        ase_bytes = encode_aseprite_rgba_bytes(
            width=width,
            height=height,
            layer_specs=ase_layer_specs,
            layer_frame_rgba=rgba_matrix,
            frame_durations_ms=frame_durations_ms,
            tags=ase_tags,
            palette=palette,
            cel_opacities=cel_op_matrix,
        )

    warnings: List[str] = list(extra_warnings) if extra_warnings else []
    deliverables: Dict[str, Dict[str, Any]] = {}
    layers_manifest: List[Dict[str, Any]] = []
    frames_manifest: List[Dict[str, Any]] = []

    def _encode_png_for_mode(rgba_arr: np.ndarray, idx_arr: Optional[np.ndarray]) -> bytes:
        if color_mode == "indexed" and palette is not None and idx_arr is not None:
            return encode_indexed_png_bytes(idx_arr, palette)
        return encode_rgba_png_bytes(rgba_arr)

    # Publish all three forms via ED-02 same-volume staged publisher; write manifest.json LAST!
    with StagedPackagePublisher(out_dir) as pub:
        # Form A: Composite PNG (+ composite_frames, GIF preview, optional APNG/sheet for animated)
        comp0_idx = None
        if color_mode == "indexed" and palette is not None:
            if (
                len(ordered_layers) == 1
                and ordered_layers[0].frames_indexed is not None
                and ordered_layers[0].offset == (0, 0)
                and ordered_layers[0].frames_indexed[0].shape == (height, width)
                and bool(ordered_layers[0].visible)
                and int(ordered_layers[0].opacity) == 255
                and (ordered_layers[0].cel_opacities is None or int(ordered_layers[0].cel_opacities[0]) == 255)
            ):
                comp0_idx = ordered_layers[0].frames_indexed[0]
            else:
                # Re-encode full-canvas composite_frames[0] safely into indexed slots (-1 -> 0, opaque -> 0..N-1 -> 1..N)
                c0 = composite_frames[0]
                a0 = c0[..., 3]
                if not bool(((a0 > 0) & (a0 < 255)).any()):
                    ci = np.full((height, width), -1, dtype=np.int16)
                    op0 = a0 == 255
                    if op0.any():
                        ci[op0] = nearest_indices(c0[..., :3][op0], palette)
                    comp0_idx = ci
        comp0_bytes = _encode_png_for_mode(composite_frames[0], comp0_idx)
        comp0_rel = f"{safe_pkg_name}.png"
        pub.write_bytes((), comp0_rel, comp0_bytes)
        deliverables["composite_png"] = {
            "path": comp0_rel,
            "role": "static_composite" if asset_kind == "static" else "poster_frame_0",
            "sha256": _sha256_bytes(comp0_bytes),
        }

        comp_frame_rels: List[str] = []
        if asset_kind == "animated":
            for fi, cf in enumerate(composite_frames):
                cf_bytes = encode_rgba_png_bytes(cf)
                rel = f"composite_frames/{fi:03d}.png"
                pub.write_bytes(("composite_frames",), f"{fi:03d}.png", cf_bytes)
                comp_frame_rels.append(rel)
                deliverables[f"composite_frame_{fi:03d}"] = {"path": rel, "sha256": _sha256_bytes(cf_bytes)}

            has_translucent_layers = any(
                ld.visible
                and (
                    (0 < int(ld.opacity) < 255)
                    or any(
                        bool(((np.asarray(fa, dtype=np.uint8)[..., 3] > 0) & (np.asarray(fa, dtype=np.uint8)[..., 3] < 255)).any())
                        for fa in ld.frames_rgba
                    )
                )
                for ld in ordered_layers
            )
            gif_bytes, gif_warns = _encode_gif_preview_bytes(
                composite_frames,
                frame_durations_ms,
                loop=loop,
                direction=direction,
                scale=preview_scale,
                has_translucent_layers=has_translucent_layers,
            )
            warnings.extend(gif_warns)
            gif_rel = f"{safe_pkg_name}.gif"
            pub.write_bytes((), gif_rel, gif_bytes)
            deliverables["preview_gif"] = {"path": gif_rel, "role": "preview_only", "sha256": _sha256_bytes(gif_bytes)}

            if emit_apng:
                apng_bytes = encode_apng_bytes(
                    composite_frames, frame_durations_ms, loop=loop, direction=direction, scale=preview_scale
                )
                apng_rel = f"{safe_pkg_name}.apng"
                pub.write_bytes((), apng_rel, apng_bytes)
                deliverables["preview_apng"] = {"path": apng_rel, "role": "lossless_alpha_preview", "sha256": _sha256_bytes(apng_bytes)}

            if emit_sheet:
                cols = min(n_frames, max(1, int(math.ceil(math.sqrt(n_frames)))))
                rows = int(math.ceil(n_frames / cols))
                sheet_arr = np.zeros((rows * height, cols * width, 4), dtype=np.uint8)
                sheet_frames_meta: Dict[str, Any] = {}
                for fi, cf in enumerate(composite_frames):
                    r, c = divmod(fi, cols)
                    sheet_arr[r * height : (r + 1) * height, c * width : (c + 1) * width] = cf
                    sheet_frames_meta[f"{safe_pkg_name}_{fi:03d}"] = {
                        "frame": {"x": c * width, "y": r * height, "w": width, "h": height},
                        "duration": int(frame_durations_ms[fi]),
                    }
                sh_bytes = encode_rgba_png_bytes(sheet_arr)
                sh_rel = f"{safe_pkg_name}_sheet.png"
                pub.write_bytes((), sh_rel, sh_bytes)
                deliverables["sprite_sheet_png"] = {"path": sh_rel, "sha256": _sha256_bytes(sh_bytes)}
                sh_json = {
                    "frames": sheet_frames_meta,
                    "meta": {
                        "app": "pixelsmith",
                        "image": sh_rel,
                        "size": {"w": cols * width, "h": rows * height},
                        "frame_count": n_frames,
                        "loop": bool(loop),
                        "direction": direction,
                    },
                }
                sh_j_bytes = (json.dumps(sh_json, indent=2) + "\n").encode("utf-8")
                sh_j_rel = f"{safe_pkg_name}_sheet.json"
                pub.write_bytes((), sh_j_rel, sh_j_bytes)
                deliverables["sprite_sheet_json"] = {"path": sh_j_rel, "sha256": _sha256_bytes(sh_j_bytes)}

        # Form C: Native editable multi-layer/multi-frame .aseprite project
        ase_rel = f"{safe_pkg_name}.aseprite"
        pub.write_bytes((), ase_rel, ase_bytes)
        deliverables["aseprite"] = {"path": ase_rel, "sha256": _sha256_bytes(ase_bytes)}

        # Form B: Independent editable components (`layers/<nn>_<id>/`)
        layer_frame_refs: Dict[str, List[str]] = {}
        for li, (ld, lslug) in enumerate(zip(ordered_layers, layer_slugs)):
            is_stat = asset_kind == "static" or ld.static
            l_entry: Dict[str, Any] = {
                "id": ld.id,
                "name": ld.name or ld.id,
                "dir": f"layers/{lslug}",
                "role": ld.role,
                "z": int(ld.z),
                "visible": bool(ld.visible),
                "opacity": int(ld.opacity),
                "blend_mode": normalize_blend_mode(ld.blend_mode)[0],
                "static": bool(is_stat),
                "cropped": bool(ld.cropped),
                "offset": [int(ld.offset[0]), int(ld.offset[1])],
                "canvas_size": [int(width), int(height)],
                "separability": ld.separability,
            }
            if ld.sub_details is not None:
                l_entry["sub_details"] = [dict(sd) for sd in ld.sub_details]
            if ld.promoted_from_layer is not None:
                l_entry["promoted_from_layer"] = str(ld.promoted_from_layer)
            if ld.detail_meta is not None:
                l_entry["detail_meta"] = dict(ld.detail_meta)
            if is_stat:
                raw_arr = np.asarray(ld.frames_rgba[0], dtype=np.uint8)
                idx_arr = ld.frames_indexed[0] if ld.frames_indexed is not None else None
                img_bytes = _encode_png_for_mode(raw_arr, idx_arr)
                img_rel = f"layers/{lslug}/image.png"
                pub.write_bytes(("layers", lslug), "image.png", img_bytes)
                l_entry["image"] = img_rel
                l_entry["image_sha256"] = _sha256_bytes(img_bytes)
                l_entry["cropped_size"] = [int(raw_arr.shape[1]), int(raw_arr.shape[0])]
                layer_frame_refs[ld.id] = [img_rel] * n_frames
            else:
                f_list: List[Dict[str, Any]] = []
                refs_for_layer: List[str] = []
                for fi in range(n_frames):
                    raw_arr = np.asarray(ld.frames_rgba[fi], dtype=np.uint8)
                    idx_arr = ld.frames_indexed[fi] if ld.frames_indexed is not None else None
                    fb = _encode_png_for_mode(raw_arr, idx_arr)
                    frel = f"layers/{lslug}/frames/{fi:03d}.png"
                    pub.write_bytes(("layers", lslug, "frames"), f"{fi:03d}.png", fb)
                    f_list.append(
                        {
                            "frame": fi,
                            "path": frel,
                            "sha256": _sha256_bytes(fb),
                            "cel_opacity": int(ld.cel_opacities[fi]) if (ld.cel_opacities and fi < len(ld.cel_opacities)) else 255,
                        }
                    )
                    refs_for_layer.append(frel)
                l_entry["frames"] = f_list
                l_entry["cropped_size"] = [int(ld.frames_rgba[0].shape[1]), int(ld.frames_rgba[0].shape[0])]
                layer_frame_refs[ld.id] = refs_for_layer

            lj_bytes = (json.dumps(l_entry, indent=2) + "\n").encode("utf-8")
            lj_rel = f"layers/{lslug}/layer.json"
            pub.write_bytes(("layers", lslug), "layer.json", lj_bytes)
            l_entry["layer_json"] = lj_rel
            l_entry["layer_json_sha256"] = _sha256_bytes(lj_bytes)
            layers_manifest.append(l_entry)

        for fi in range(n_frames):
            f_ev = list(frame_events[fi]) if (frame_events is not None and fi < len(frame_events)) else []
            c_path = comp_frame_rels[fi] if asset_kind == "animated" else comp0_rel
            c_sha = deliverables[f"composite_frame_{fi:03d}"]["sha256"] if asset_kind == "animated" else deliverables["composite_png"]["sha256"]
            frames_manifest.append(
                {
                    "index": fi,
                    "duration_ms": int(frame_durations_ms[fi]),
                    "events": f_ev,
                    "composite_png": c_path,
                    "composite_sha256": c_sha,
                    "layer_refs": {ld.id: layer_frame_refs[ld.id][fi] for ld in ordered_layers},
                }
            )

        manifest = {
            "schema": ASSET_MANIFEST_SCHEMA,
            "app": "pixelsmith",
            "name": safe_pkg_name,
            "asset_kind": asset_kind,
            "color_mode": color_mode,
            "canvas_size": [int(width), int(height)],
            "pivot_norm": [float(pivot_norm[0]), float(pivot_norm[1])],
            "pivot_origin": pivot_origin,
            "loop": bool(loop) if asset_kind == "animated" else False,
            "direction": direction if asset_kind == "animated" else None,
            "palette": [to_hex(c) for c in palette] if palette else None,
            "deliverables": deliverables,
            "layers": layers_manifest,
            "frames": frames_manifest,
            "warnings": list(dict.fromkeys(str(w) for w in warnings)),
        }
        # Write manifest.json LAST before commit (ED-02)
        manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
        pub.write_bytes((), "manifest.json", manifest_bytes)

    return {
        "out_dir": str(Path(out_dir).resolve()),
        "publication_mode": pub.publication_mode,
        "manifest_path": str(Path(out_dir).resolve() / "manifest.json"),
        "manifest": manifest,
    }


# ---------------------------------------------------------------------------
# Mandatory 9-Point OD-F §E Output-Integrity Verification Suite
# ---------------------------------------------------------------------------


def _rgba_max_diff(a: np.ndarray, b: np.ndarray) -> Tuple[int, int]:
    """Return `(diff_px, max_channel_diff)` ignoring hidden RGB where both alpha == 0."""
    if a.shape != b.shape:
        return int(max(a.size, b.size)), 255
    vis = (a[..., 3] > 0) | (b[..., 3] > 0)
    diff = np.abs(a.astype(np.int32) - b.astype(np.int32))
    diff[~vis] = 0
    max_ch = int(diff.max()) if diff.size else 0
    diff_px = int((diff.max(axis=-1) > 0).sum()) if diff.size else 0
    return diff_px, max_ch


def verify_output_package(
    out_dir: str | Path,
    *,
    aseprite_exe: Optional[str | Path] = None,
    max_channel_tol: int = 0,
) -> Dict[str, Any]:
    """Execute all 9 mandatory OD-F §E output-integrity checks on a published three-form package."""
    root = Path(out_dir).resolve()
    checks: Dict[str, bool] = {
        "1_component_completeness": True,
        "2_recomposition_equivalence": True,
        "3_frame_mapping_completeness": True,
        "4_timeline_duration_agreement": True,
        "5_non_flattened_aseprite": True,
        "6_aseprite_composite_reconstruction": True,
        "7_alpha_preservation": True,
        "8_manifest_integrity": True,
        "9_static_vs_animated_contract": True,
    }
    findings: List[Dict[str, Any]] = []

    def _fail(check_key: str, code: str, message: str) -> None:
        checks[check_key] = False
        findings.append({"check": check_key, "code": code, "message": message})

    # Reject staging/backup directories masquerading as published outputs
    if root.name.startswith((STAGE_PREFIX, BACKUP_PREFIX)):
        _fail("8_manifest_integrity", "unpublished-staging-dir", f"{root.name} is an incomplete staging/backup dir")
        return {"passed": False, "checks": checks, "findings": findings}

    mpath = root / "manifest.json"
    if not mpath.is_file():
        _fail("8_manifest_integrity", "missing-manifest", f"missing manifest.json at {mpath}")
        return {"passed": False, "checks": checks, "findings": findings}
    try:
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _fail("8_manifest_integrity", "corrupt-manifest", f"invalid manifest JSON: {exc}")
        return {"passed": False, "checks": checks, "findings": findings}

    if manifest.get("schema") != ASSET_MANIFEST_SCHEMA:
        _fail("8_manifest_integrity", "invalid-schema", f"expected {ASSET_MANIFEST_SCHEMA}, got {manifest.get('schema')!r}")
        return {"passed": False, "checks": checks, "findings": findings}

    w, h = int(manifest["canvas_size"][0]), int(manifest["canvas_size"][1])
    asset_kind = str(manifest["asset_kind"])
    color_mode = str(manifest["color_mode"])
    layers = list(manifest.get("layers") or [])
    frames = list(manifest.get("frames") or [])
    deliverables = dict(manifest.get("deliverables") or {})
    n_frames = len(frames)

    def _safe_read(rel_path: str, expected_sha: Optional[str] = None) -> Optional[bytes]:
        try:
            resolved = resolve_contained_file(root, rel_path, root, root, max_leading_up=0, err_cls=SpecError)
        except SpecError as exc:
            _fail("8_manifest_integrity", "path-escape-or-missing", f"{rel_path}: {exc}")
            return None
        raw = resolved.read_bytes()
        if expected_sha is not None and _sha256_bytes(raw) != expected_sha:
            _fail("8_manifest_integrity", "sha256-mismatch", f"{rel_path}: SHA-256 mismatch")
        return raw

    # Check 8: Verify all deliverables hashes & z-order
    for dkey, dinfo in deliverables.items():
        if isinstance(dinfo, dict) and "path" in dinfo:
            _safe_read(str(dinfo["path"]), dinfo.get("sha256"))
    zs = [int(l["z"]) for l in layers]
    if zs != sorted(zs):
        _fail("8_manifest_integrity", "layer-z-order-invalid", f"layers not in ascending z-order: {zs}")

    # Check 9: Static vs Animated contract honesty
    if asset_kind == "static":
        if n_frames != 1:
            _fail("9_static_vs_animated_contract", "static-multi-frame", f"static asset has {n_frames} frames")
        if (root / "composite_frames").exists():
            _fail("9_static_vs_animated_contract", "static-fabricated-composite-frames", "static package must not contain composite_frames/")
        if list(root.glob("*.gif")) or "preview_gif" in deliverables:
            _fail("9_static_vs_animated_contract", "static-fabricated-gif", "static package must not contain .gif")
    elif asset_kind == "animated":
        if not (root / "composite_frames").is_dir():
            _fail("9_static_vs_animated_contract", "animated-missing-composite-frames", "animated package missing composite_frames/")
        if "preview_gif" not in deliverables and "preview_apng" not in deliverables:
            _fail("9_static_vs_animated_contract", "animated-missing-preview", "animated package missing preview deliverable")
    else:
        _fail("9_static_vs_animated_contract", "invalid-asset-kind", f"invalid asset_kind {asset_kind!r}")

    # Check 1 & 3: Component completeness + Frame mapping completeness + load layer images
    loaded_layers: Dict[str, List[np.ndarray]] = {}
    layer_id_set = {str(l["id"]) for l in layers}
    any_partial_alpha_in_layers = False
    for l in layers:
        lid = str(l["id"])
        if "sub_details" in l and l["sub_details"] is not None:
            if not isinstance(l["sub_details"], list):
                _fail("8_manifest_integrity", "invalid-sub-details-schema", f"layer {lid!r}: sub_details must be a list")
            else:
                for sd_i, sd in enumerate(l["sub_details"]):
                    if not isinstance(sd, dict) or not sd.get("id") or not sd.get("parent_id"):
                        _fail(
                            "8_manifest_integrity",
                            "invalid-sub-details-schema",
                            f"layer {lid!r}: sub_details[{sd_i}] missing required id/parent_id",
                        )
                        continue
                    ed = sd.get("editability")
                    if ed not in ("composited_in_parent_cels", "independent_layer"):
                        _fail(
                            "8_manifest_integrity",
                            "invalid-sub-details-schema",
                            f"layer {lid!r}: sub_details[{sd_i}] invalid editability {ed!r}",
                        )
                    prom_id = sd.get("promoted_layer_id")
                    if ed == "independent_layer" and (not prom_id or str(prom_id) not in layer_id_set):
                        _fail(
                            "8_manifest_integrity",
                            "missing-promoted-layer-ref",
                            f"layer {lid!r}: sub_details[{sd_i}] references missing promoted_layer_id {prom_id!r}",
                        )
                    elif prom_id is not None and str(prom_id) not in layer_id_set:
                        _fail(
                            "8_manifest_integrity",
                            "missing-promoted-layer-ref",
                            f"layer {lid!r}: sub_details[{sd_i}] references unknown promoted_layer_id {prom_id!r}",
                        )
        if l.get("promoted_from_layer") is not None and str(l["promoted_from_layer"]) not in layer_id_set:
            _fail(
                "8_manifest_integrity",
                "missing-promoted-from-layer",
                f"layer {lid!r}: promoted_from_layer {l['promoted_from_layer']!r} not in manifest layers",
            )
        if "layer_json" in l:
            _safe_read(str(l["layer_json"]), l.get("layer_json_sha256"))
        off = (int(l["offset"][0]), int(l["offset"][1]))
        if l.get("static"):
            raw = _safe_read(str(l["image"]), l.get("image_sha256"))
            if raw is None:
                _fail("1_component_completeness", "missing-layer-image", f"layer {lid!r} missing image")
                continue
            with Image.open(io.BytesIO(raw)) as im:
                if color_mode == "indexed" and im.mode != "P":
                    _fail("8_manifest_integrity", "indexed-png-not-palettized", f"layer {lid!r} expected P-mode PNG, got {im.mode}")
                rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
            if bool(((rgba[..., 3] > 0) & (rgba[..., 3] < 255)).any()):
                any_partial_alpha_in_layers = True
            full_rgba = _expand_to_canvas_rgba(rgba, w, h, off)
            loaded_layers[lid] = [full_rgba] * n_frames
            # Ensure frame mappings point to the single static image across 0..N-1
            for fi, fr in enumerate(frames):
                if fr.get("layer_refs", {}).get(lid) != l["image"]:
                    _fail("3_frame_mapping_completeness", "static-layer-ref-mismatch", f"frame {fi} layer {lid!r} ref mismatch")
        else:
            f_entries = list(l.get("frames") or [])
            if len(f_entries) != n_frames:
                _fail("3_frame_mapping_completeness", "layer-frame-count-mismatch", f"layer {lid!r} has {len(f_entries)} frames != {n_frames}")
                continue
            arrs: List[np.ndarray] = []
            for fi, fe in enumerate(f_entries):
                raw = _safe_read(str(fe["path"]), fe.get("sha256"))
                if raw is None:
                    _fail("1_component_completeness", "missing-layer-frame", f"layer {lid!r} frame {fi} missing")
                    break
                with Image.open(io.BytesIO(raw)) as im:
                    if color_mode == "indexed" and im.mode != "P":
                        _fail("8_manifest_integrity", "indexed-png-not-palettized", f"layer {lid!r} frame {fi} expected P-mode PNG, got {im.mode}")
                    rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
                if bool(((rgba[..., 3] > 0) & (rgba[..., 3] < 255)).any()):
                    any_partial_alpha_in_layers = True
                arrs.append(_expand_to_canvas_rgba(rgba, w, h, off))
                if frames[fi].get("layer_refs", {}).get(lid) != fe["path"]:
                    _fail("3_frame_mapping_completeness", "anim-layer-ref-mismatch", f"frame {fi} layer {lid!r} ref mismatch")
            if len(arrs) == n_frames:
                loaded_layers[lid] = arrs

    # Check 2: Recomposition equivalence against composite_frames/ (or <name>.png)
    composite_arrays: List[np.ndarray] = []
    for fi, fr in enumerate(frames):
        comp_raw = _safe_read(str(fr["composite_png"]), fr.get("composite_sha256"))
        if comp_raw is None:
            _fail("2_recomposition_equivalence", "missing-composite-frame", f"frame {fi} composite missing")
            continue
        with Image.open(io.BytesIO(comp_raw)) as cim:
            comp_arr = np.asarray(cim.convert("RGBA"), dtype=np.uint8)
        composite_arrays.append(comp_arr)
        if comp_arr.shape[:2] != (h, w):
            _fail("8_manifest_integrity", "composite-dim-mismatch", f"frame {fi} size {comp_arr.shape[1]}x{comp_arr.shape[0]} != {w}x{h}")
            continue

        if all(str(l["id"]) in loaded_layers for l in layers):
            stack = []
            for l in layers:
                lid = str(l["id"])
                cop = 255
                if not l.get("static"):
                    cop = int(l["frames"][fi].get("cel_opacity", 255))
                stack.append(
                    CompositeLayerInput(
                        id=lid,
                        rgba=loaded_layers[lid][fi],
                        z=int(l["z"]),
                        visible=bool(l.get("visible", True)),
                        opacity=int(l.get("opacity", 255)),
                        cel_opacity=cop,
                        blend_mode=str(l.get("blend_mode", "normal")),
                    )
                )
            recomp = composite_rgba_stack(w, h, stack)
            dpx, max_ch = _rgba_max_diff(comp_arr, recomp)
            if max_ch > max_channel_tol:
                _fail(
                    "2_recomposition_equivalence",
                    "recomposition-mismatch",
                    f"frame {fi}: recomposited layers differ from composite ({dpx}px, max_ch_err={max_ch} > {max_channel_tol})",
                )

    # Check 4, 5, 6, 7: Aseprite structure, timeline, composite reconstruction & alpha preservation
    ase_entry = deliverables.get("aseprite")
    if not isinstance(ase_entry, dict) or "path" not in ase_entry:
        _fail("5_non_flattened_aseprite", "missing-aseprite", "deliverables missing native .aseprite project")
    else:
        ase_path = resolve_contained_file(root, str(ase_entry["path"]), root, root, max_leading_up=0, err_cls=SpecError)
        doc = read_aseprite_rgba(ase_path)

        # Check 4: Timeline & duration agreement
        expected_durs = [int(fr["duration_ms"]) for fr in frames]
        if doc.frame_durations_ms != expected_durs:
            _fail(
                "4_timeline_duration_agreement",
                "aseprite-duration-mismatch",
                f".aseprite durations {doc.frame_durations_ms} != manifest {expected_durs}",
            )
        if asset_kind == "static" and doc.tags:
            _fail("9_static_vs_animated_contract", "static-aseprite-has-tags", "static .aseprite must not contain animation tags")

        # Check 5: Non-flattened Aseprite structure & exact z-ordered layer names
        expected_names = [str(l.get("name") or l["id"]) for l in layers]
        actual_names = [l.name for l in doc.layers]
        if len(layers) >= 2 and len(doc.layers) < len(layers):
            _fail(
                "5_non_flattened_aseprite",
                "aseprite-flattened",
                f"multi-layer asset ({len(layers)} layers) exported as flattened {len(doc.layers)}-layer .aseprite",
            )
        elif actual_names != expected_names:
            _fail(
                "5_non_flattened_aseprite",
                "aseprite-layer-order-mismatch",
                f".aseprite layers {actual_names} != manifest {expected_names}",
            )

        # Check 6: Pure-Python Aseprite composite reconstruction
        for fi, comp_arr in enumerate(composite_arrays):
            if fi < len(doc.composite_rgba):
                dpx, max_ch = _rgba_max_diff(comp_arr, doc.composite_rgba[fi])
                if max_ch > max_channel_tol:
                    _fail(
                        "6_aseprite_composite_reconstruction",
                        "aseprite-composite-mismatch",
                        f"frame {fi}: .aseprite composite differs from composite PNG ({dpx}px, max_ch_err={max_ch})",
                    )

        # Check 7: Alpha preservation in .aseprite cels (and APNG if emitted)
        if any_partial_alpha_in_layers:
            if doc.color_depth != 32:
                _fail("7_alpha_preservation", "aseprite-not-32bit-for-partial-alpha", f"partial alpha requires 32-bit RGBA .aseprite, got {doc.color_depth}bpp")
            else:
                ase_has_partial = any(
                    bool(((arr[..., 3] > 0) & (arr[..., 3] < 255)).any())
                    for frames_l in doc.layer_rgba.values()
                    for arr in frames_l
                )
                if not ase_has_partial:
                    _fail("7_alpha_preservation", "aseprite-alpha-lost", "partial alpha (1..254) lost in .aseprite cels")

        # Optional real Aseprite CLI verification (EXTERNAL_TOOL_VERIFIED)
        if aseprite_exe is not None and Path(aseprite_exe).is_file():
            with tempfile.TemporaryDirectory(prefix="ps_ase_verify_") as tmpd:
                td = Path(tmpd)
                pat = td / ("f_{frame000}.png" if n_frames > 1 else "f_000.png")
                subprocess.run(
                    [str(aseprite_exe), "-b", str(ase_path), "--save-as", str(pat)],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                for fi, comp_arr in enumerate(composite_arrays):
                    fp = td / f"f_{fi:03d}.png"
                    if not fp.is_file():
                        _fail("6_aseprite_composite_reconstruction", "aseprite-cli-missing-frame", f"Aseprite CLI did not emit {fp.name}")
                        break
                    with Image.open(fp) as aim:
                        ase_arr = np.asarray(aim.convert("RGBA"), dtype=np.uint8)
                    dpx, max_ch = _rgba_max_diff(comp_arr, ase_arr)
                    if max_ch > max_channel_tol:
                        _fail(
                            "6_aseprite_composite_reconstruction",
                            "aseprite-cli-composite-mismatch",
                            f"frame {fi}: real Aseprite CLI composite differs ({dpx}px, max_ch_err={max_ch})",
                        )

    return {
        "passed": all(checks.values()),
        "checks": checks,
        "findings": findings,
        "asset_kind": asset_kind,
        "color_mode": color_mode,
        "layers": len(layers),
        "frames": n_frames,
    }
