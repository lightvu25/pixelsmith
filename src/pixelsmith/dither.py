"""Pure-NumPy ordered Bayer dithering (object/plane/screen anchored UVs) and ramp-bound ambient operators.

Bayer matrices are indexed by anchored pixel coordinates `(x - dx) % N, (y - dy) % N`
supporting explicit `"object"`, `"plane"`, and `"screen"` anchor spaces alongside
backward-compatible `anchor_uv` (`True` -> `"object"`, `False` -> `"screen"`).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .anatomy import SpecError
from .palette import RGB, nearest_indices

DITHER_ANCHOR_SPACES = frozenset({"object", "plane", "screen"})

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


def resolve_dither_anchor(
    cfg: Optional[Dict[str, Any]],
    *,
    label: str = "dither",
) -> Tuple[str, Tuple[int, int], bool]:
    """Resolve and validate `(anchor_space, plane_offset, legacy_local_screen)`.

    Supports explicit `anchor_space` in `{"object", "plane", "screen"}` and optional
    `plane_offset: [px, py]`, while staying 100% backward-compatible with legacy
    `anchor_uv: bool`. Contradictory combinations raise `SpecError(code="invalid-spec-field")`.
    """
    if cfg is None:
        return ("object", (0, 0), False)
    has_space = "anchor_space" in cfg and cfg.get("anchor_space") is not None
    has_uv = "anchor_uv" in cfg and cfg.get("anchor_uv") is not None

    if has_uv and not isinstance(cfg["anchor_uv"], bool):
        raise SpecError(f"{label}.anchor_uv must be a boolean", code="invalid-field-type")

    if has_space:
        raw_space = cfg["anchor_space"]
        if not isinstance(raw_space, str) or raw_space not in DITHER_ANCHOR_SPACES:
            raise SpecError(
                f"{label}.anchor_space must be one of {sorted(DITHER_ANCHOR_SPACES)} (got {raw_space!r})",
                code="invalid-spec-field",
            )
        space = raw_space
        if has_uv:
            auv = bool(cfg["anchor_uv"])
            if (not auv and space == "object") or (auv and space == "screen"):
                raise SpecError(
                    f"{label}: conflicting anchor_uv={auv!r} and anchor_space={space!r}",
                    code="invalid-spec-field",
                )
        legacy_local_screen = False
    elif has_uv:
        auv = bool(cfg["anchor_uv"])
        space = "object" if auv else "screen"
        legacy_local_screen = not auv
    else:
        space = "object"
        legacy_local_screen = False

    plane_offset = (0, 0)
    if "plane_offset" in cfg and cfg.get("plane_offset") is not None:
        po = cfg["plane_offset"]
        if (
            not isinstance(po, (list, tuple))
            or len(po) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in po)
        ):
            raise SpecError(
                f"{label}.plane_offset must be [int, int] (got {po!r})",
                code="invalid-spec-field",
            )
        plane_offset = (int(po[0]), int(po[1]))

    return (space, plane_offset, legacy_local_screen)


def compute_dither_uv_offset(
    anchor_space: str,
    *,
    object_shift: Tuple[int, int] = (0, 0),
    layer_offset: Tuple[int, int] = (0, 0),
    plane_offset: Tuple[int, int] = (0, 0),
    legacy_local_screen: bool = False,
) -> Tuple[int, int]:
    """Compute effective Bayer `uv_offset` `(dx, dy)` for `_anchored_threshold_grid`.

    - `"object"`: locks pattern to the moving object (`(x - obj_dx, y - obj_dy) % N`).
    - `"plane"`: locks pattern to a shared world plane (`(x + layer_ox - plane_ox, ...) % N`),
      so sibling layers at different `layer_offset` align seamlessly at every scene pixel.
    - `"screen"`: locks pattern to canvas/screen coords (`(x + layer_ox, y + layer_oy) % N`,
      or legacy local `(0, 0)` when triggered solely by `anchor_uv=False`).
    """
    if anchor_space not in DITHER_ANCHOR_SPACES:
        raise SpecError(
            f"anchor_space must be one of {sorted(DITHER_ANCHOR_SPACES)} (got {anchor_space!r})",
            code="invalid-spec-field",
        )
    if anchor_space == "object":
        return (int(object_shift[0]), int(object_shift[1]))
    if anchor_space == "plane":
        return (int(plane_offset[0]) - int(layer_offset[0]), int(plane_offset[1]) - int(layer_offset[1]))
    if legacy_local_screen:
        return (0, 0)
    return (-int(layer_offset[0]), -int(layer_offset[1]))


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
    anchor_space: Optional[str] = None,
    layer_offset: Tuple[int, int] = (0, 0),
    plane_offset: Tuple[int, int] = (0, 0),
) -> np.ndarray:
    """Apply deterministic ordered Bayer dithering to an `(H, W, 4)` RGBA layer.

    When `anchor_space` is omitted, `uv_offset=(dx, dy)` is used directly (exact legacy
    behavior). When `anchor_space` is specified (`"object"`, `"plane"`, or `"screen"`),
    the effective Bayer coordinate phase is resolved via `compute_dither_uv_offset`.
    """
    arr = np.asarray(rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 4:
        raise SpecError(f"expected (H, W, 4) RGBA array, got {arr.shape}", code="invalid-spec-field")
    h, w = arr.shape[:2]
    eff_uv = (
        uv_offset
        if anchor_space is None
        else compute_dither_uv_offset(
            anchor_space,
            object_shift=uv_offset,
            layer_offset=layer_offset,
            plane_offset=plane_offset,
        )
    )
    thresh = _anchored_threshold_grid(h, w, matrix_size, uv_offset=eff_uv)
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
    layer_offset: Tuple[int, int] = (0, 0),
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
        space, plane_off, legacy_local_screen = resolve_dither_anchor(op, label="dither_pulse")
        pal = _parse_ramp_rgb(op["palette"], label="dither_pulse.palette") if op.get("palette") else None
        out: List[np.ndarray] = []
        for fi, fa in enumerate(frames_rgba):
            u = float(fi) / float(max(1, n_frames))
            b_val = bias_amp * math.sin(2.0 * math.pi * cyc * u + ph)
            obj_uv = shifts[fi] if fi < len(shifts) else (0, 0)
            uv = compute_dither_uv_offset(
                space,
                object_shift=obj_uv,
                layer_offset=layer_offset,
                plane_offset=plane_off,
                legacy_local_screen=legacy_local_screen,
            )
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
