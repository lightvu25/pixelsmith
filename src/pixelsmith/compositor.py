"""Shared Multi-Layer RGBA / Indexed Compositor Core (OD-C, OD-F, ED-01).

Implements Aseprite 1.3.x exact 8-bit integer blend math (`rgba_blender_normal`,
`rgba_blender_merge`, and `RGBA_BLENDER_N` from the MIT-licensed Aseprite Document Library)
in pure NumPy so Python composite renders achieve bit-exact 0px RGBA parity with native
Aseprite v1.3.16.1 CLI across all 7 supported blend modes:
  - normal (0)
  - multiply (1)
  - screen (2)
  - overlay (3)
  - darken (4)
  - lighten (5)
  - addition (16)

Note (empirical fix vs REV2.1 draft): In Aseprite's `.ase` format (`doc/blend_mode.h`),
`ADDITION` is blend_mode ID `16` (ID `14` is `HSL_COLOR`).

Used identically by three-form output packages (`output_package.py`), `.aseprite` decoding
(`aseprite_io.py`), and declarative scenes (`scene.py`), without duplicating compositing logic.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Sequence, Tuple

import numpy as np

from .anatomy import SpecError

# Enumerated Aseprite 1.3.x blend-mode IDs (`doc/blend_mode.h`)
BLEND_NAME_TO_ID: Dict[str, int] = {
    "normal": 0,
    "multiply": 1,
    "screen": 2,
    "overlay": 3,
    "darken": 4,
    "lighten": 5,
    "addition": 16,
}
BLEND_ID_TO_NAME: Dict[int, str] = {v: k for k, v in BLEND_NAME_TO_ID.items()}
SUPPORTED_BLEND_MODES = tuple(BLEND_NAME_TO_ID.keys())


def normalize_blend_mode(blend_mode: str | int) -> Tuple[str, int]:
    """Validate and normalize a blend mode name or Aseprite integer ID."""
    if isinstance(blend_mode, int) and not isinstance(blend_mode, bool):
        if blend_mode not in BLEND_ID_TO_NAME:
            raise SpecError(
                f"unsupported-blend-mode: blend_mode id={blend_mode} not in {sorted(BLEND_ID_TO_NAME)}",
                code="unsupported-blend-mode",
            )
        return BLEND_ID_TO_NAME[blend_mode], int(blend_mode)
    key = str(blend_mode).strip().lower()
    if key not in BLEND_NAME_TO_ID:
        raise SpecError(
            f"unsupported-blend-mode: {blend_mode!r} not in {SUPPORTED_BLEND_MODES}",
            code="unsupported-blend-mode",
        )
    return key, BLEND_NAME_TO_ID[key]


def _mul_un8(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Exact Aseprite `MUL_UN8(a, b)`: `t = a * b + 0x80; ((t >> 8) + t) >> 8` on int32."""
    t = a.astype(np.int32) * b.astype(np.int32) + 0x80
    return ((t >> 8) + t) >> 8


def _c_div_trunc(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    """Exact C/C++ integer division truncating toward zero (`sign(num) * (abs(num) // den)` for den > 0)."""
    safe_den = np.where(den > 0, den, 1)
    q = np.abs(num) // safe_den
    return np.where(num < 0, -q, q)


def _rgba_blender_normal(backdrop: np.ndarray, src: np.ndarray, opacity: np.ndarray | int) -> np.ndarray:
    """Exact Aseprite `rgba_blender_normal(backdrop, src, opacity)` on `(..., 4)` int32 arrays."""
    ba = backdrop[..., 3]
    sa_raw = src[..., 3]
    sa = _mul_un8(sa_raw, np.asarray(opacity, dtype=np.int32))
    ra = ba + sa - _mul_un8(ba, sa)

    b_rgb = backdrop[..., :3]
    s_rgb = src[..., :3]
    ra_safe = np.where(ra > 0, ra, 1)[..., None]
    out_rgb = b_rgb + _c_div_trunc((s_rgb - b_rgb) * sa[..., None], ra_safe)

    res = np.empty_like(backdrop)
    no_bg = ba == 0
    no_src = sa_raw == 0
    res[..., :3] = np.where(no_bg[..., None], s_rgb, np.where(no_src[..., None], b_rgb, out_rgb))
    res[..., 3] = np.where(no_bg, sa, np.where(no_src, ba, ra))
    return res


def _rgba_blender_merge(backdrop: np.ndarray, src: np.ndarray, opacity: np.ndarray | int) -> np.ndarray:
    """Exact Aseprite `rgba_blender_merge(backdrop, src, opacity)` on `(..., 4)` int32 arrays."""
    ba = backdrop[..., 3]
    sa = src[..., 3]
    op = np.asarray(opacity, dtype=np.int32)
    op3 = op[..., None] if op.ndim == ba.ndim else op

    b_rgb = backdrop[..., :3]
    s_rgb = src[..., :3]
    merged_rgb = b_rgb + _mul_un8(s_rgb - b_rgb, op3)

    res_rgb = np.where(ba[..., None] == 0, s_rgb, np.where(sa[..., None] == 0, b_rgb, merged_rgb))
    res_a = ba + _mul_un8(sa - ba, op)
    res_rgb = np.where(res_a[..., None] == 0, 0, res_rgb)

    res = np.empty_like(backdrop)
    res[..., :3] = res_rgb
    res[..., 3] = res_a
    return res


def _blend_rgb_channel(backdrop: np.ndarray, src: np.ndarray, mode: str) -> np.ndarray:
    """Compute Aseprite base blend function B(Cb, Cs) on 0..255 int32 RGB arrays."""
    if mode == "normal":
        return src
    if mode == "multiply":
        return _mul_un8(backdrop, src)
    if mode == "screen":
        return backdrop + src - _mul_un8(backdrop, src)
    if mode == "overlay":
        low = _mul_un8(src, backdrop << 1)
        high_b = (backdrop << 1) - 255
        high = src + high_b - _mul_un8(src, high_b)
        return np.where(backdrop < 128, low, high)
    if mode == "darken":
        return np.minimum(backdrop, src)
    if mode == "lighten":
        return np.maximum(backdrop, src)
    if mode == "addition":
        return np.minimum(backdrop + src, 255)
    raise SpecError(f"unsupported-blend-mode: {mode!r}", code="unsupported-blend-mode")


def blend_rgba_onto(
    backdrop: np.ndarray,
    src: np.ndarray,
    *,
    blend_mode: str | int = "normal",
    opacity: int = 255,
    offset: Tuple[int, int] = (0, 0),
) -> np.ndarray:
    """Composite `(sh, sw, 4)` uint8 `src` onto `(H, W, 4)` uint8 `backdrop` in-place (returns `backdrop`).

    Matches Aseprite 1.3.x `rgba_blender_normal` and `RGBA_BLENDER_N` bit-for-bit.
    """
    mode_name, _ = normalize_blend_mode(blend_mode)
    op_int = int(opacity)
    if not (0 <= op_int <= 255):
        raise SpecError(f"opacity must be in 0..255 (got {opacity})", code="invalid-spec-field")
    if op_int == 0:
        return backdrop

    bh, bw = backdrop.shape[:2]
    sh, sw = src.shape[:2]
    ox, oy = int(offset[0]), int(offset[1])

    sx0 = max(0, -ox)
    sy0 = max(0, -oy)
    dx0 = max(0, ox)
    dy0 = max(0, oy)
    cw = min(sw - sx0, bw - dx0)
    ch = min(sh - sy0, bh - dy0)
    if cw <= 0 or ch <= 0:
        return backdrop

    b_sub = backdrop[dy0 : dy0 + ch, dx0 : dx0 + cw].astype(np.int32)
    s_sub = src[sy0 : sy0 + ch, sx0 : sx0 + cw].astype(np.int32)

    normal_res = _rgba_blender_normal(b_sub, s_sub, op_int)
    if mode_name == "normal":
        res = normal_res
    else:
        # Base blended src: (B(Cb, Cs), src_a) -> normal over backdrop
        b_src = s_sub.copy()
        b_src[..., :3] = _blend_rgb_channel(b_sub[..., :3], s_sub[..., :3], mode_name)
        blend_res = _rgba_blender_normal(b_sub, b_src, op_int)

        # Aseprite 1.3.x `RGBA_BLENDER_N` macro:
        ba = b_sub[..., 3]
        normal_to_blend = _rgba_blender_merge(normal_res, blend_res, ba)
        src_total_alpha = _mul_un8(s_sub[..., 3], np.int32(op_int))
        comp_alpha = _mul_un8(ba, src_total_alpha)
        merged_n = _rgba_blender_merge(normal_to_blend, blend_res, comp_alpha)
        res = np.where((ba > 0)[..., None], merged_n, normal_res)

    # Canonicalize fully transparent pixels to (0, 0, 0, 0)
    res = np.where((res[..., 3] == 0)[..., None], 0, np.clip(res, 0, 255))
    backdrop[dy0 : dy0 + ch, dx0 : dx0 + cw] = res.astype(np.uint8)
    return backdrop


@dataclass
class CompositeLayerInput:
    """Single layer input for `composite_rgba_stack`."""

    id: str
    rgba: np.ndarray  # (H, W, 4) uint8 (full canvas or cropped with offset)
    z: int = 0
    visible: bool = True
    opacity: int = 255
    cel_opacity: int = 255
    blend_mode: str = "normal"
    offset: Tuple[int, int] = (0, 0)


def composite_rgba_stack(
    width: int,
    height: int,
    layers: Sequence[CompositeLayerInput],
) -> np.ndarray:
    """Composite layers in ascending `z` order into a `(height, width, 4)` uint8 RGBA canvas."""
    canvas = np.zeros((int(height), int(width), 4), dtype=np.uint8)
    ordered = sorted(layers, key=lambda item: item.z)
    for item in ordered:
        if not item.visible:
            continue
        eff_op = int(_mul_un8(np.int32(item.opacity), np.int32(item.cel_opacity)))
        if eff_op <= 0:
            continue
        blend_rgba_onto(
            canvas,
            item.rgba,
            blend_mode=item.blend_mode,
            opacity=eff_op,
            offset=item.offset,
        )
    return canvas
