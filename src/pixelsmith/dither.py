"""Pure-NumPy ordered Bayer dithering (layer-anchored UVs) and ramp-bound ambient operators.

Bayer matrices are indexed by layer-anchored pixel coordinates `(x - dx) % N, (y - dy) % N`
so translating layers never exhibit pixel-crawl shimmer.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .anatomy import SpecError
from .palette import RGB, nearest_indices

_BAYER_2 = np.array(
    [
        [0, 2],
        [3, 1],
    ],
    dtype=np.float64,
)

_BAYER_4 = np.array(
    [
        [0, 8, 2, 10],
        [12, 4, 14, 6],
        [3, 11, 1, 9],
        [15, 7, 13, 5],
    ],
    dtype=np.float64,
)


def _expand_bayer(m: np.ndarray) -> np.ndarray:
    return np.block(
        [
            [4.0 * m + 0.0, 4.0 * m + 2.0],
            [4.0 * m + 3.0, 4.0 * m + 1.0],
        ]
    )


_BAYER_8 = _expand_bayer(_BAYER_4)

_BAYER_TABLES: Dict[int, np.ndarray] = {
    2: (_BAYER_2 + 0.5) / 4.0 - 0.5,
    4: (_BAYER_4 + 0.5) / 16.0 - 0.5,
    8: (_BAYER_8 + 0.5) / 64.0 - 0.5,
}


def bayer_matrix(size: int = 4) -> np.ndarray:
    """Return a zero-centered normalized Bayer threshold matrix in `[-0.5, +0.5)`."""
    n = int(size)
    if n not in _BAYER_TABLES:
        raise SpecError(f"Bayer matrix size must be 2, 4, or 8 (got {size!r})", code="invalid-spec-field")
    return _BAYER_TABLES[n].copy()


def _anchored_threshold_grid(
    height: int,
    width: int,
    matrix_size: int,
    uv_offset: Tuple[int, int] = (0, 0),
) -> np.ndarray:
    """Tile a Bayer matrix over `(height, width)` anchored to `(x - dx, y - dy)`."""
    mat = bayer_matrix(matrix_size)
    n = mat.shape[0]
    dx, dy = int(uv_offset[0]), int(uv_offset[1])
    ys = (np.arange(height, dtype=np.int64) - dy) % n
    xs = (np.arange(width, dtype=np.int64) - dx) % n
    return mat[ys[:, None], xs[None, :]]


def apply_ordered_dither_rgba(
    rgba: np.ndarray,
    *,
    matrix_size: int = 4,
    levels: int = 6,
    strength: float = 1.0,
    bias: float = 0.0,
    palette: Optional[Sequence[RGB]] = None,
    dither_alpha: bool = False,
    uv_offset: Tuple[int, int] = (0, 0),
) -> np.ndarray:
    """Apply deterministic ordered Bayer dithering to an `(H, W, 4)` RGBA layer.

    When `uv_offset=(dx, dy)` matches the layer's integer translation on a frame,
    the Bayer pattern stays locked to the layer's local pixels (zero shimmer).
    """
    arr = np.asarray(rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 4:
        raise SpecError(f"expected (H, W, 4) RGBA array, got {arr.shape}", code="invalid-spec-field")
    h, w = arr.shape[:2]
    thresh = _anchored_threshold_grid(h, w, matrix_size, uv_offset=uv_offset)
    st = max(0.0, float(strength))
    out = arr.copy()
    alpha = arr[..., 3]
    non_empty = alpha > 0

    if palette is not None and len(palette) >= 2:
        # Spread scales with typical inter-color step in RGB space
        spread = 255.0 / float(max(2, int(round(len(palette) ** (1.0 / 3.0))) + 1))
        rgb_f = arr[..., :3].astype(np.float64)
        shifted = np.clip(rgb_f + (thresh * st + float(bias))[..., None] * spread, 0.0, 255.0)
        pal_arr = np.asarray(palette, dtype=np.uint8)
        if non_empty.any():
            idxs = nearest_indices(shifted[non_empty].astype(np.uint8), palette)
            out[..., :3][non_empty] = pal_arr[idxs]
    else:
        lv = max(2, min(64, int(levels)))
        step = 255.0 / float(lv - 1)
        rgb_f = arr[..., :3].astype(np.float64)
        q_rgb = np.rint((rgb_f + (thresh * st + float(bias))[..., None] * step) / step) * step
        q_rgb = np.clip(q_rgb, 0.0, 255.0).astype(np.uint8)
        out[..., :3] = np.where(non_empty[..., None], q_rgb, 0)

    if dither_alpha:
        lv_a = max(2, min(16, int(levels)))
        step_a = 255.0 / float(lv_a - 1)
        a_f = alpha.astype(np.float64)
        q_a = np.rint((a_f + (thresh * st + float(bias)) * step_a) / step_a) * step_a
        out[..., 3] = np.where(non_empty, np.clip(q_a, 0.0, 255.0).astype(np.uint8), 0)

    return out


def _parse_ramp_rgb(ramp_raw: Any, *, label: str) -> List[RGB]:
    from .scene import parse_rgba

    if not isinstance(ramp_raw, list) or len(ramp_raw) < 2:
        raise SpecError(f"{label} requires a 'ramp' list of >= 2 colors", code="invalid-spec-field")
    out: List[RGB] = []
    for idx, c in enumerate(ramp_raw):
        r, g, b, _ = parse_rgba(c, label=f"{label}.ramp[{idx}]")
        out.append((r, g, b))
    return out


def apply_scene_ambient_operator(
    frames_rgba: Sequence[np.ndarray],
    op: Dict[str, Any],
    *,
    uv_shifts: Optional[Sequence[Tuple[int, int]]] = None,
) -> List[np.ndarray]:
    """Execute R3 ambient operators (`dither_pulse`, `palette_cycle`, `ramp_shift`) across frames."""
    kind = str(op.get("kind", ""))
    n_frames = len(frames_rgba)
    if n_frames == 0:
        return []
    shifts = list(uv_shifts) if uv_shifts is not None else [(0, 0)] * n_frames

    if kind == "dither_pulse":
        mat = int(op.get("matrix", 4))
        levels = int(op.get("levels", 4))
        strength = float(op.get("strength", 1.0))
        bias_amp = float(op.get("bias_amp", 0.25))
        cyc = max(1, int(op.get("cycles_per_loop", 1)))
        ph = float(op.get("phase_rad", 0.0))
        dither_alpha = bool(op.get("dither_alpha", False))
        anchor_uv = bool(op.get("anchor_uv", True))
        pal = _parse_ramp_rgb(op["palette"], label="dither_pulse.palette") if op.get("palette") else None
        out: List[np.ndarray] = []
        for fi, fa in enumerate(frames_rgba):
            u = float(fi) / float(max(1, n_frames))
            b_val = bias_amp * math.sin(2.0 * math.pi * cyc * u + ph)
            uv = shifts[fi] if (anchor_uv and fi < len(shifts)) else (0, 0)
            out.append(
                apply_ordered_dither_rgba(
                    fa,
                    matrix_size=mat,
                    levels=levels,
                    strength=strength,
                    bias=b_val,
                    palette=pal,
                    dither_alpha=dither_alpha,
                    uv_offset=uv,
                )
            )
        return out

    if kind == "palette_cycle":
        ramp = _parse_ramp_rgb(op.get("ramp"), label="palette_cycle")
        rlen = len(ramp)
        cyc = max(1, int(op.get("cycles_per_loop", 1)))
        direction = -1 if int(op.get("direction", 1)) < 0 else 1
        tol = max(0, int(op.get("tolerance", 0)))
        ramp_arr = np.asarray(ramp, dtype=np.int16)
        out = []
        for fi, fa in enumerate(frames_rgba):
            arr = np.asarray(fa, dtype=np.uint8).copy()
            u = float(fi) / float(max(1, n_frames))
            step = direction * int(round(u * cyc * rlen)) % rlen
            if step == 0:
                out.append(arr)
                continue
            rgb = arr[..., :3].astype(np.int16)
            alpha = arr[..., 3]
            dst_rgb = arr[..., :3].copy()
            for ri in range(rlen):
                diff = np.abs(rgb - ramp_arr[ri][None, None, :]).max(axis=-1)
                m = (alpha > 0) & (diff <= tol)
                if m.any():
                    dst_rgb[m] = ramp[(ri + step) % rlen]
            arr[..., :3] = dst_rgb
            out.append(arr)
        return out

    if kind == "ramp_shift":
        ramp = _parse_ramp_rgb(op.get("ramp"), label="ramp_shift")
        rlen = len(ramp)
        max_step = max(1, min(rlen - 1, int(op.get("max_step", 1))))
        cyc = max(1, int(op.get("cycles_per_loop", 1)))
        ph = float(op.get("phase_rad", 0.0))
        tol = max(0, int(op.get("tolerance", 0)))
        ramp_arr = np.asarray(ramp, dtype=np.int16)
        out = []
        for fi, fa in enumerate(frames_rgba):
            arr = np.asarray(fa, dtype=np.uint8).copy()
            u = float(fi) / float(max(1, n_frames))
            delta = int(round(max_step * math.sin(2.0 * math.pi * cyc * u + ph)))
            if delta == 0:
                out.append(arr)
                continue
            rgb = arr[..., :3].astype(np.int16)
            alpha = arr[..., 3]
            dst_rgb = arr[..., :3].copy()
            for ri in range(rlen):
                diff = np.abs(rgb - ramp_arr[ri][None, None, :]).max(axis=-1)
                m = (alpha > 0) & (diff <= tol)
                if m.any():
                    ni = max(0, min(rlen - 1, ri + delta))
                    dst_rgb[m] = ramp[ni]
            arr[..., :3] = dst_rgb
            out.append(arr)
        return out

    raise SpecError(f"unsupported scene ambient operator {kind!r}", code="invalid-spec-field")
