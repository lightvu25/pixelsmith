"""Deterministic palette-locked pixel-art pivot rotation for flat, M1, and M2 rigs."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .grid import TRANSPARENT

_SUBPIXEL_OFFSETS: Tuple[Tuple[float, float], ...] = tuple(
    (oy, ox) for oy in (-1.0 / 3.0, 0.0, 1.0 / 3.0) for ox in (-1.0 / 3.0, 0.0, 1.0 / 3.0)
)
# Center sample first (index 4), then 4-neighbors, then diagonals
_SAMPLE_PICK_ORDER: Tuple[int, ...] = (4, 1, 3, 5, 7, 0, 2, 6, 8)
_RIGHT_ANGLE_TOL = 1e-9
_AROUND_PAIR_RE = re.compile(r"^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$")
ROTATE_METHODS: Tuple[str, ...] = ("supersample", "rotsprite")


def _cos_sin(theta_rad: float) -> Tuple[float, float]:
    from .scene import _exact_cos_sin

    return _exact_cos_sin(theta_rad)


def rotate_point(
    x: float,
    y: float,
    angle_deg: float,
    pivot_xy: Tuple[float, float],
) -> Tuple[float, float]:
    """Rotate continuous point `(x, y)` CW around `pivot_xy` in screen coords (`+x` right, `+y` down)."""
    px, py = float(pivot_xy[0]), float(pivot_xy[1])
    c, s = _cos_sin(math.radians(float(angle_deg)))
    dx, dy = float(x) - px, float(y) - py
    return (px + c * dx - s * dy, py + s * dx + c * dy)


def _shift_arr_2d(arr: np.ndarray, dx: int, dy: int, fill_val: Any) -> np.ndarray:
    h, w = arr.shape[:2]
    out = np.full_like(arr, fill_val)
    ys, xs = np.nonzero(np.ones((h, w), dtype=bool))
    nys, nxs = ys + dy, xs + dx
    ok = (nys >= 0) & (nys < h) & (nxs >= 0) & (nxs < w)
    out[nys[ok], nxs[ok]] = arr[ys[ok], xs[ok]]
    return out


@dataclass
class RotationRecord:
    """Cumulative Frame-0-anchored rotation state for a part or segment."""

    theta_deg: float
    pivot_xy: Tuple[float, float]
    base_colors: np.ndarray
    base_mask: np.ndarray
    canonical_base_dirty: bool = False
    base_theta_deg: float = 0.0
    base_segments: Optional[np.ndarray] = None
    base_root_origins: Optional[np.ndarray] = None
    layer_bases: Optional[Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, Optional[np.ndarray]]]] = None

    def copy(self) -> "RotationRecord":
        lb_copy = None
        if self.layer_bases is not None:
            lb_copy = {
                lid: (
                    c.copy(),
                    m.copy(),
                    s.copy(),
                    ro.copy() if ro is not None else None,
                )
                for lid, (c, m, s, ro) in self.layer_bases.items()
            }
        return RotationRecord(
            theta_deg=float(self.theta_deg),
            pivot_xy=(float(self.pivot_xy[0]), float(self.pivot_xy[1])),
            base_colors=self.base_colors.copy(),
            base_mask=self.base_mask.copy(),
            canonical_base_dirty=bool(self.canonical_base_dirty),
            base_theta_deg=float(self.base_theta_deg),
            base_segments=self.base_segments.copy() if self.base_segments is not None else None,
            base_root_origins=self.base_root_origins.copy() if self.base_root_origins is not None else None,
            layer_bases=lb_copy,
        )

    def translate(self, dx: int, dy: int) -> "RotationRecord":
        """Return a translated copy when a rotated part/frame shifts rigidly by `(dx, dy)`."""
        rec = self.copy()
        if dx == 0 and dy == 0:
            return rec
        rec.pivot_xy = (rec.pivot_xy[0] + dx, rec.pivot_xy[1] + dy)
        rec.base_colors = _shift_arr_2d(rec.base_colors, dx, dy, TRANSPARENT)
        rec.base_mask = _shift_arr_2d(rec.base_mask, dx, dy, False)
        if rec.base_segments is not None:
            rec.base_segments = _shift_arr_2d(rec.base_segments, dx, dy, -1)
        if rec.base_root_origins is not None:
            rec.base_root_origins = _shift_arr_2d(rec.base_root_origins, dx, dy, -1)
        if rec.layer_bases is not None:
            rec.layer_bases = {
                lid: (
                    _shift_arr_2d(c, dx, dy, TRANSPARENT),
                    _shift_arr_2d(m, dx, dy, False),
                    _shift_arr_2d(s, dx, dy, -1),
                    _shift_arr_2d(ro, dx, dy, -1) if ro is not None else None,
                )
                for lid, (c, m, s, ro) in rec.layer_bases.items()
            }
        return rec

    def flip_x(self, width: int, seg_lut: Optional[np.ndarray] = None) -> "RotationRecord":
        """Return an X-mirrored copy when the whole canvas flips horizontally."""
        rec = self.copy()
        rec.theta_deg = -rec.theta_deg
        rec.base_theta_deg = -rec.base_theta_deg
        rec.pivot_xy = (float(width - 1) - rec.pivot_xy[0], rec.pivot_xy[1])
        rec.base_colors = rec.base_colors[:, ::-1].copy()
        rec.base_mask = rec.base_mask[:, ::-1].copy()
        if rec.base_segments is not None:
            ms = rec.base_segments[:, ::-1].copy()
            if seg_lut is not None:
                ms = np.where(ms >= 0, seg_lut[np.maximum(0, ms)], ms).astype(np.int16)
            rec.base_segments = ms
        if rec.base_root_origins is not None:
            rec.base_root_origins = rec.base_root_origins[:, ::-1, :].copy()
        if rec.layer_bases is not None:
            new_lb = {}
            for lid, (c, m, s, ro) in rec.layer_bases.items():
                ms = s[:, ::-1].copy()
                if seg_lut is not None:
                    ms = np.where(ms >= 0, seg_lut[np.maximum(0, ms)], ms).astype(np.int16)
                new_lb[lid] = (
                    c[:, ::-1].copy(),
                    m[:, ::-1].copy(),
                    ms,
                    ro[:, ::-1, :].copy() if ro is not None else None,
                )
            rec.layer_bases = new_lb
        return rec


def _seam_centroid(child_mask: np.ndarray, parent_mask: np.ndarray, conn: int) -> Optional[Tuple[float, float]]:
    h, w = child_mask.shape
    nbrs = ((0, -1), (-1, 0), (1, 0), (0, 1)) if conn == 4 else (
        (-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)
    )
    ys, xs = np.nonzero(child_mask)
    mids: List[Tuple[float, float]] = []
    for cy, cx in zip(ys.tolist(), xs.tolist()):
        for dx, dy in nbrs:
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < w and 0 <= ny < h and bool(parent_mask[ny, nx]):
                mids.append((0.5 * (cx + nx), 0.5 * (cy + ny)))
    if not mids:
        return None
    return (sum(p[0] for p in mids) / len(mids), sum(p[1] for p in mids) / len(mids))


def _part_mask_in_state(state: Any, part_idx: int) -> Optional[np.ndarray]:
    if hasattr(state, "layer_parts"):
        m: Optional[np.ndarray] = None
        for arr in state.layer_parts.values():
            pm = arr == part_idx
            m = pm if m is None else (m | pm)
        return m
    if hasattr(state, "part_grid"):
        return state.part_grid == part_idx
    return None


def resolve_joint_pivot(anat: Any, joint_id: str, state: Optional[Any] = None) -> Tuple[float, float]:
    """Derive pivot `(px, py)` from `JointDef.anchor_box`, `pin_policy.anchor_region`, or Frame-0 seam centroid."""
    if joint_id not in anat.joints:
        from .anatomy import AnatomyError

        raise AnatomyError(f"unknown joint {joint_id!r}", code="unknown-reference-id")
    jdef = anat.joints[joint_id]
    child_canon = jdef.child
    parent_canon = anat.parts[child_canon].parent

    used_world_pin = False
    if jdef.anchor_box is not None:
        ax, ay, aw, ah = jdef.anchor_box
        px0, py0 = (ax + aw / 2.0 - 0.5, ay + ah / 2.0 - 0.5)
    elif jdef.pin_policy.anchor_region is not None:
        ax, ay, aw, ah = jdef.pin_policy.anchor_region
        px0, py0 = (ax + aw / 2.0 - 0.5, ay + ah / 2.0 - 0.5)
        used_world_pin = jdef.pin_policy.coordinate_space == "world_master"
    else:
        c_idx = anat.part_to_idx[child_canon]
        p_idx = anat.part_to_idx[parent_canon] if parent_canon is not None else -1
        mc = anat.parts_grid == c_idx
        mp = (anat.parts_grid == p_idx) if p_idx >= 0 else np.zeros_like(mc)
        seam = _seam_centroid(mc, mp, jdef.connectivity) or _seam_centroid(mc, mp, 8)
        if seam is not None:
            px0, py0 = seam
        elif mc.any():
            ys, xs = np.nonzero(mc)
            px0, py0 = float(xs.mean()), float(ys.mean())
        else:
            px0, py0 = anat.width / 2.0 - 0.5, anat.height / 2.0 - 0.5

    if state is None:
        return (float(px0), float(py0))

    if used_world_pin:
        px = (float(anat.width - 1) - float(px0)) if getattr(state, "s_canvas", 1) == -1 else float(px0)
        return (px, float(py0))

    parent_cur = (
        state.inv_sigma(parent_canon)
        if (parent_canon is not None and hasattr(state, "inv_sigma"))
        else parent_canon
    )
    child_cur = state.inv_sigma(child_canon) if hasattr(state, "inv_sigma") else child_canon

    # Live non-rotated deformed parent without anchor_box/pin_region: inspect live seam if intact
    if (
        jdef.anchor_box is None
        and jdef.pin_policy.anchor_region is None
        and parent_cur is not None
        and not getattr(state, "rigid", {}).get(parent_cur, True)
        and parent_cur not in getattr(state, "rotations", {})
    ):
        mc_live = _part_mask_in_state(state, anat.part_to_idx[child_cur])
        mp_live = _part_mask_in_state(state, anat.part_to_idx[parent_cur])
        if mc_live is not None and mp_live is not None:
            live_seam = _seam_centroid(mc_live, mp_live, jdef.connectivity) or _seam_centroid(mc_live, mp_live, 8)
            if live_seam is not None:
                return (float(live_seam[0]), float(live_seam[1]))

    px, py = float(px0), float(py0)
    transforms = getattr(state, "transforms", {})
    if parent_cur is not None and parent_cur in transforms:
        aff = transforms[parent_cur]
        px = float(aff.sx) * px + float(aff.tx)
        py = py + float(aff.ty)
    rotations = getattr(state, "rotations", {})
    if parent_cur is not None and parent_cur in rotations:
        prec = rotations[parent_cur]
        px, py = rotate_point(px, py, prec.theta_deg - prec.base_theta_deg, prec.pivot_xy)
    return (float(px), float(py))


def _rotated_bbox(
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    theta_rad: float,
    pivot_xy: Tuple[float, float],
) -> Tuple[int, int, int, int]:
    px, py = float(pivot_xy[0]), float(pivot_xy[1])
    c_f, s_f = _cos_sin(theta_rad)
    corners = []
    for cx_c in (x0 - 0.5, x1 + 0.5):
        for cy_c in (y0 - 0.5, y1 + 0.5):
            dx_c, dy_c = cx_c - px, cy_c - py
            corners.append((px + c_f * dx_c - s_f * dy_c, py + s_f * dx_c + c_f * dy_c))
    dx0 = int(math.floor(min(p[0] for p in corners))) - 2
    dx1 = int(math.ceil(max(p[0] for p in corners))) + 2
    dy0 = int(math.floor(min(p[1] for p in corners))) - 2
    dy1 = int(math.ceil(max(p[1] for p in corners))) + 2
    return dx0, dy0, dx1, dy1


def _sample_subpixel_box(
    src_colors: np.ndarray,
    dx0: int,
    dy0: int,
    dx1: int,
    dy1: int,
    theta_rad: float,
    pivot_xy: Tuple[float, float],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    h, w = src_colors.shape
    px, py = float(pivot_xy[0]), float(pivot_xy[1])
    c_inv, s_inv = _cos_sin(-theta_rad)
    dy_grid, dx_grid = np.mgrid[dy0 : dy1 + 1, dx0 : dx1 + 1]
    bh, bw = dy_grid.shape
    rx_base = dx_grid.astype(np.float64) - px
    ry_base = dy_grid.astype(np.float64) - py

    samples = np.full((9, bh, bw), TRANSPARENT, dtype=np.int16)
    sx_arr = np.full((9, bh, bw), -1, dtype=np.int16)
    sy_arr = np.full((9, bh, bw), -1, dtype=np.int16)

    for k, (oy, ox) in enumerate(_SUBPIXEL_OFFSETS):
        rx = rx_base + ox
        ry = ry_base + oy
        sx_f = px + c_inv * rx - s_inv * ry
        sy_f = py + s_inv * rx + c_inv * ry
        sx_i = np.floor(sx_f + 0.5 + 1e-9).astype(np.int64)
        sy_i = np.floor(sy_f + 0.5 + 1e-9).astype(np.int64)
        valid = (sx_i >= 0) & (sx_i < w) & (sy_i >= 0) & (sy_i < h)
        if valid.any():
            sv = np.full((bh, bw), TRANSPARENT, dtype=np.int16)
            sv[valid] = src_colors[sy_i[valid], sx_i[valid]]
            op_v = sv >= 0
            samples[k] = sv
            sx_arr[k][op_v] = sx_i[op_v].astype(np.int16)
            sy_arr[k][op_v] = sy_i[op_v].astype(np.int16)
    return samples, sx_arr, sy_arr


def _scale3x_with_coords(
    src_colors: np.ndarray,
    src_mask: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, int, int]:
    """Deterministic AdvMAME3x (Scale3x) 3x indexed pre-upscale tracking valid source `(sx, sy)`."""
    ys_s, xs_s = np.nonzero(src_mask)
    sy0, sy1 = int(ys_s.min()), int(ys_s.max())
    sx0, sx1 = int(xs_s.min()), int(xs_s.max())
    ox, oy = sx0 - 1, sy0 - 1
    bh, bw = sy1 - sy0 + 1, sx1 - sx0 + 1
    ch, cw = bh + 2, bw + 2

    p_val = np.full((ch + 2, cw + 2), TRANSPARENT, dtype=np.int16)
    p_sx = np.full((ch + 2, cw + 2), -1, dtype=np.int16)
    p_sy = np.full((ch + 2, cw + 2), -1, dtype=np.int16)

    sub_m = src_mask[sy0 : sy1 + 1, sx0 : sx1 + 1]
    sub_c = np.where(sub_m, src_colors[sy0 : sy1 + 1, sx0 : sx1 + 1], TRANSPARENT).astype(np.int16)
    p_val[2 : bh + 2, 2 : bw + 2] = sub_c
    gy, gx = np.mgrid[sy0 : sy1 + 1, sx0 : sx1 + 1]
    p_sx[2 : bh + 2, 2 : bw + 2] = np.where(sub_m, gx, -1).astype(np.int16)
    p_sy[2 : bh + 2, 2 : bw + 2] = np.where(sub_m, gy, -1).astype(np.int16)

    A = p_val[0:ch, 0:cw]
    B = p_val[0:ch, 1 : cw + 1]
    C = p_val[0:ch, 2 : cw + 2]
    D = p_val[1 : ch + 1, 0:cw]
    E = p_val[1 : ch + 1, 1 : cw + 1]
    F = p_val[1 : ch + 1, 2 : cw + 2]
    G = p_val[2 : ch + 2, 0:cw]
    H = p_val[2 : ch + 2, 1 : cw + 1]
    I = p_val[2 : ch + 2, 2 : cw + 2]

    Bx, By = p_sx[0:ch, 1 : cw + 1], p_sy[0:ch, 1 : cw + 1]
    Dx, Dy = p_sx[1 : ch + 1, 0:cw], p_sy[1 : ch + 1, 0:cw]
    Ex, Ey = p_sx[1 : ch + 1, 1 : cw + 1], p_sy[1 : ch + 1, 1 : cw + 1]
    Fx, Fy = p_sx[1 : ch + 1, 2 : cw + 2], p_sy[1 : ch + 1, 2 : cw + 2]
    Hx, Hy = p_sx[2 : ch + 2, 1 : cw + 1], p_sy[2 : ch + 2, 1 : cw + 1]

    cond = (B != H) & (D != F)
    eq_db = D == B
    eq_bf = B == F
    eq_dh = D == H
    eq_hf = H == F

    m0 = cond & eq_db
    m1 = cond & ((eq_db & (E != C)) | (eq_bf & (E != A)))
    m2 = cond & eq_bf
    m3 = cond & ((eq_db & (E != G)) | (eq_dh & (E != A)))
    m5 = cond & ((eq_bf & (E != I)) | (eq_hf & (E != C)))
    m6 = cond & eq_dh
    m7 = cond & ((eq_dh & (E != I)) | (eq_hf & (E != G)))
    m8 = cond & eq_hf

    up_c = np.empty((3 * ch, 3 * cw), dtype=np.int16)
    up_sx = np.empty((3 * ch, 3 * cw), dtype=np.int16)
    up_sy = np.empty((3 * ch, 3 * cw), dtype=np.int16)

    def _assign(ry: int, rx: int, sel: Optional[np.ndarray], av: np.ndarray, ax: np.ndarray, ay: np.ndarray) -> None:
        if sel is None:
            up_c[ry::3, rx::3] = E
            up_sx[ry::3, rx::3] = Ex
            up_sy[ry::3, rx::3] = Ey
        else:
            up_c[ry::3, rx::3] = np.where(sel, av, E)
            up_sx[ry::3, rx::3] = np.where(sel, ax, Ex)
            up_sy[ry::3, rx::3] = np.where(sel, ay, Ey)

    _assign(0, 0, m0, D, Dx, Dy)
    _assign(0, 1, m1, B, Bx, By)
    _assign(0, 2, m2, F, Fx, Fy)
    _assign(1, 0, m3, D, Dx, Dy)
    _assign(1, 1, None, E, Ex, Ey)
    _assign(1, 2, m5, F, Fx, Fy)
    _assign(2, 0, m6, D, Dx, Dy)
    _assign(2, 1, m7, H, Hx, Hy)
    _assign(2, 2, m8, F, Fx, Fy)
    return up_c, up_sx, up_sy, ox, oy


def count_rotated_clipped_pixels(
    mask: np.ndarray,
    angle_deg: float,
    pivot_xy: Tuple[float, float],
    *,
    method: str = "supersample",
) -> Tuple[int, Optional[Tuple[int, int]]]:
    """Count destination pixels rasterized outside `[0, w) x [0, h)` and return first out-of-bounds coord."""
    if method not in ROTATE_METHODS:
        raise ValueError(f"unsupported rotate method {method!r}; expected one of {ROTATE_METHODS}")
    m = np.asarray(mask, dtype=bool)
    if not m.any():
        return 0, None
    theta_rad = math.radians(float(angle_deg))
    if abs(math.remainder(theta_rad, 2.0 * math.pi)) <= _RIGHT_ANGLE_TOL:
        return 0, None
    h, w = m.shape
    ys_s, xs_s = np.nonzero(m)
    raw_dx0, raw_dy0, raw_dx1, raw_dy1 = _rotated_bbox(
        int(xs_s.min()), int(ys_s.min()), int(xs_s.max()), int(ys_s.max()), theta_rad, pivot_xy
    )
    if raw_dx0 >= 0 and raw_dx1 < w and raw_dy0 >= 0 and raw_dy1 < h:
        return 0, None

    src_colors = np.where(m, 0, TRANSPARENT).astype(np.int16)
    dy_grid, dx_grid = np.mgrid[raw_dy0 : raw_dy1 + 1, raw_dx0 : raw_dx1 + 1]
    if method == "rotsprite":
        up_c, _up_sx, _up_sy, ox, oy = _scale3x_with_coords(src_colors, m)
        uh, uw = up_c.shape
        px, py = float(pivot_xy[0]), float(pivot_xy[1])
        c_inv, s_inv = _cos_sin(-theta_rad)
        rx = dx_grid.astype(np.float64) - px
        ry = dy_grid.astype(np.float64) - py
        sx_f = px + c_inv * rx - s_inv * ry
        sy_f = py + s_inv * rx + c_inv * ry
        ux_i = np.floor((sx_f - float(ox)) * 3.0 + 1.5 + 1e-9).astype(np.int64)
        uy_i = np.floor((sy_f - float(oy)) * 3.0 + 1.5 + 1e-9).astype(np.int64)
        valid = (ux_i >= 0) & (ux_i < uw) & (uy_i >= 0) & (uy_i < uh)
        keep = np.zeros(dx_grid.shape, dtype=bool)
        if valid.any():
            keep[valid] = up_c[uy_i[valid], ux_i[valid]] >= 0
    else:
        samples, _, _ = _sample_subpixel_box(src_colors, raw_dx0, raw_dy0, raw_dx1, raw_dy1, theta_rad, pivot_xy)
        keep = (samples >= 0).sum(axis=0) >= 5
    oob = keep & ((dx_grid < 0) | (dx_grid >= w) | (dy_grid < 0) | (dy_grid >= h))
    if not oob.any():
        return 0, None
    oy_i, ox_i = np.nonzero(oob)
    first_xy = (int(dx_grid[oy_i[0], ox_i[0]]), int(dy_grid[oy_i[0], ox_i[0]]))
    return int(oob.sum()), first_xy


def _orphan_mask_8conn_local(arr: np.ndarray) -> np.ndarray:
    op = arr >= 0
    if not op.any():
        return np.zeros_like(op)
    h, w = arr.shape
    pad = np.pad(arr, 1, constant_values=-999)
    same = np.zeros_like(op)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            same |= pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w] == arr
    return op & (~same)


def _has_1px_pinhole(mask: np.ndarray) -> bool:
    if mask.shape[0] < 3 or mask.shape[1] < 3:
        return False
    op = np.asarray(mask, dtype=bool)
    inner_empty = ~op[1:-1, 1:-1]
    surr4 = op[:-2, 1:-1] & op[2:, 1:-1] & op[1:-1, :-2] & op[1:-1, 2:]
    return bool((inner_empty & surr4).any())


def _fill_rotsprite_1px_pinholes(
    picked_c: np.ndarray,
    picked_sx: np.ndarray,
    picked_sy: np.ndarray,
    src_mask: np.ndarray,
) -> None:
    """Close newly pinched 1px enclosed transparent pinholes when the source mask had none."""
    if _has_1px_pinhole(src_mask):
        return
    bh, bw = picked_c.shape
    if bh < 3 or bw < 3:
        return
    op = picked_c >= 0
    pinholes = (~op[1:-1, 1:-1]) & op[:-2, 1:-1] & op[2:, 1:-1] & op[1:-1, :-2] & op[1:-1, 2:]
    if not pinholes.any():
        return
    pys, pxs = np.nonzero(pinholes)
    for py, px in zip((pys + 1).tolist(), (pxs + 1).tolist()):
        pool = [
            (int(picked_c[py - 1, px]), int(picked_sx[py - 1, px]), int(picked_sy[py - 1, px])),
            (int(picked_c[py + 1, px]), int(picked_sx[py + 1, px]), int(picked_sy[py + 1, px])),
            (int(picked_c[py, px - 1]), int(picked_sx[py, px - 1]), int(picked_sy[py, px - 1])),
            (int(picked_c[py, px + 1]), int(picked_sx[py, px + 1]), int(picked_sy[py, px + 1])),
        ]
        counts: Dict[int, int] = {}
        for cv, _, _ in pool:
            counts[cv] = counts.get(cv, 0) + 1
        best_c = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
        for cv, nsx, nsy in pool:
            if cv == best_c:
                picked_c[py, px] = cv
                picked_sx[py, px] = nsx
                picked_sy[py, px] = nsy
                break


def _despeckle_rotsprite_orphans(
    picked_c: np.ndarray,
    picked_sx: np.ndarray,
    picked_sy: np.ndarray,
    src_colors: np.ndarray,
) -> None:
    """Clean newly-aliased 1px color speckles from Scale3x RotSprite without removing intentional 1px source glints."""
    src_orph = _orphan_mask_8conn_local(src_colors)
    sh, sw = src_colors.shape
    bh, bw = picked_c.shape
    for _ in range(3):
        cur_orph = _orphan_mask_8conn_local(picked_c)
        if not cur_orph.any():
            break
        oys, oxs = np.nonzero(cur_orph)
        changed = False
        for ly, lx in zip(oys.tolist(), oxs.tolist()):
            sx0, sy0 = int(picked_sx[ly, lx]), int(picked_sy[ly, lx])
            if 0 <= sx0 < sw and 0 <= sy0 < sh and bool(src_orph[sy0, sx0]):
                continue
            pool: List[Tuple[int, int, int]] = []
            for ddy, ddx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ny, nx = ly + ddy, lx + ddx
                if 0 <= ny < bh and 0 <= nx < bw and int(picked_c[ny, nx]) >= 0:
                    pool.append((int(picked_c[ny, nx]), int(picked_sx[ny, nx]), int(picked_sy[ny, nx])))
            if not pool:
                for ddy in (-1, 0, 1):
                    for ddx in (-1, 0, 1):
                        if ddy == 0 and ddx == 0:
                            continue
                        ny, nx = ly + ddy, lx + ddx
                        if 0 <= ny < bh and 0 <= nx < bw and int(picked_c[ny, nx]) >= 0:
                            pool.append((int(picked_c[ny, nx]), int(picked_sx[ny, nx]), int(picked_sy[ny, nx])))
            if not pool:
                continue
            counts: Dict[int, int] = {}
            for cv, _, _ in pool:
                counts[cv] = counts.get(cv, 0) + 1
            best_c = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
            for cv, nsx, nsy in pool:
                if cv == best_c:
                    picked_c[ly, lx] = cv
                    picked_sx[ly, lx] = nsx
                    picked_sy[ly, lx] = nsy
                    changed = True
                    break
        if not changed:
            break


def rotate_indexed_mask_with_map(
    colors: np.ndarray,
    mask: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    angle_deg: float,
    pivot_xy: Tuple[float, float],
    *,
    method: str = "supersample",
) -> Tuple[np.ndarray, np.ndarray, Dict[Tuple[int, int], Tuple[int, int]]]:
    """Deterministic indexed rotation: 3x3 majority-vote (`supersample`) or Scale3x RotSprite (`rotsprite`)."""
    if method not in ROTATE_METHODS:
        raise ValueError(f"unsupported rotate method {method!r}; expected one of {ROTATE_METHODS}")
    h, w = colors.shape
    src_mask = np.asarray(mask, dtype=bool) & (colors >= 0)
    out_colors = np.full((h, w), TRANSPARENT, dtype=np.int16)
    out_mask = np.zeros((h, w), dtype=bool)
    if not src_mask.any():
        return out_colors, out_mask, {}

    theta_rad = math.radians(float(angle_deg))
    theta_norm = math.remainder(theta_rad, 2.0 * math.pi)
    if abs(theta_norm) <= _RIGHT_ANGLE_TOL:
        out_colors = np.where(src_mask, colors, TRANSPARENT).astype(np.int16)
        out_mask = src_mask.copy()
        ys, xs = np.nonzero(out_mask)
        dst_to_src = {(int(x), int(y)): (int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())}
        return out_colors, out_mask, dst_to_src

    src_colors = np.where(src_mask, colors, TRANSPARENT).astype(np.int16)
    ys_s, xs_s = np.nonzero(src_mask)
    raw_dx0, raw_dy0, raw_dx1, raw_dy1 = _rotated_bbox(
        int(xs_s.min()), int(ys_s.min()), int(xs_s.max()), int(ys_s.max()), theta_rad, pivot_xy
    )
    dx0, dx1 = max(0, raw_dx0), min(w - 1, raw_dx1)
    dy0, dy1 = max(0, raw_dy0), min(h - 1, raw_dy1)
    if dx1 < dx0 or dy1 < dy0:
        return out_colors, out_mask, {}

    if method == "rotsprite":
        up_c, up_sx, up_sy, ox, oy = _scale3x_with_coords(src_colors, src_mask)
        uh, uw = up_c.shape
        px, py = float(pivot_xy[0]), float(pivot_xy[1])
        c_inv, s_inv = _cos_sin(-theta_rad)
        dy_grid, dx_grid = np.mgrid[dy0 : dy1 + 1, dx0 : dx1 + 1]
        rx = dx_grid.astype(np.float64) - px
        ry = dy_grid.astype(np.float64) - py
        sx_f = px + c_inv * rx - s_inv * ry
        sy_f = py + s_inv * rx + c_inv * ry
        ux_i = np.floor((sx_f - float(ox)) * 3.0 + 1.5 + 1e-9).astype(np.int64)
        uy_i = np.floor((sy_f - float(oy)) * 3.0 + 1.5 + 1e-9).astype(np.int64)
        valid = (ux_i >= 0) & (ux_i < uw) & (uy_i >= 0) & (uy_i < uh)
        if not valid.any():
            return out_colors, out_mask, {}
        bh_b, bw_b = dy_grid.shape
        picked_c = np.full((bh_b, bw_b), TRANSPARENT, dtype=np.int16)
        picked_sx = np.full((bh_b, bw_b), -1, dtype=np.int16)
        picked_sy = np.full((bh_b, bw_b), -1, dtype=np.int16)
        picked_c[valid] = up_c[uy_i[valid], ux_i[valid]]
        picked_sx[valid] = up_sx[uy_i[valid], ux_i[valid]]
        picked_sy[valid] = up_sy[uy_i[valid], ux_i[valid]]
        keep = picked_c >= 0
        if not keep.any():
            return out_colors, out_mask, {}
        _fill_rotsprite_1px_pinholes(picked_c, picked_sx, picked_sy, src_mask)
        keep = picked_c >= 0
        _despeckle_rotsprite_orphans(picked_c, picked_sx, picked_sy, src_colors)
        out_colors[dy0 : dy1 + 1, dx0 : dx1 + 1][keep] = picked_c[keep]
        out_mask[dy0 : dy1 + 1, dx0 : dx1 + 1] = keep
        kys, kxs = np.nonzero(keep)
        dst_to_src: Dict[Tuple[int, int], Tuple[int, int]] = {}
        for ly, lx in zip(kys.tolist(), kxs.tolist()):
            sx_pick = int(picked_sx[ly, lx])
            sy_pick = int(picked_sy[ly, lx])
            if sx_pick >= 0 and sy_pick >= 0:
                dst_to_src[(dx0 + int(lx), dy0 + int(ly))] = (sx_pick, sy_pick)
        return out_colors, out_mask, dst_to_src

    samples, sx_arr, sy_arr = _sample_subpixel_box(src_colors, dx0, dy0, dx1, dy1, theta_rad, pivot_xy)
    bh, bw = samples.shape[1], samples.shape[2]

    opaque_votes = (samples >= 0).sum(axis=0)
    keep = opaque_votes >= 5
    if not keep.any():
        return out_colors, out_mask, {}

    def _lum(idx: int) -> float:
        if 0 <= idx < len(palette):
            r, g, b = palette[idx]
            return 0.2126 * float(r) + 0.7152 * float(g) + 0.0722 * float(b)
        return 1e9

    u_cols = [int(v) for v in np.unique(src_colors[src_mask]).tolist() if int(v) >= 0]
    # Iterate highest luminance first -> lowest luminance overwrites ties last
    cols_desc = sorted(u_cols, key=lambda idx: (_lum(idx), idx), reverse=True)
    best_col = np.full((bh, bw), TRANSPARENT, dtype=np.int16)
    best_votes = np.ones((bh, bw), dtype=np.int16)
    for col in cols_desc:
        votes = (samples == col).sum(axis=0, dtype=np.int16)
        take = votes >= best_votes
        best_col[take] = col
        best_votes[take] = votes[take]

    out_colors[dy0 : dy1 + 1, dx0 : dx1 + 1][keep] = best_col[keep]
    out_mask[dy0 : dy1 + 1, dx0 : dx1 + 1] = keep

    dst_to_src = {}
    kys, kxs = np.nonzero(keep)
    for ly, lx in zip(kys.tolist(), kxs.tolist()):
        win_col = int(best_col[ly, lx])
        sx_pick, sy_pick = -1, -1
        for k_ord in _SAMPLE_PICK_ORDER:
            if int(samples[k_ord, ly, lx]) == win_col:
                sx_pick = int(sx_arr[k_ord, ly, lx])
                sy_pick = int(sy_arr[k_ord, ly, lx])
                break
        if sx_pick < 0:
            for k_ord in _SAMPLE_PICK_ORDER:
                if int(samples[k_ord, ly, lx]) >= 0:
                    sx_pick = int(sx_arr[k_ord, ly, lx])
                    sy_pick = int(sy_arr[k_ord, ly, lx])
                    break
        if sx_pick >= 0:
            dst_to_src[(dx0 + int(lx), dy0 + int(ly))] = (sx_pick, sy_pick)

    return out_colors, out_mask, dst_to_src


def rotate_indexed_mask(
    colors: np.ndarray,
    mask: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    angle_deg: float,
    pivot_xy: Tuple[float, float],
    *,
    method: str = "supersample",
) -> Tuple[np.ndarray, np.ndarray]:
    """Rotate indexed sprite `colors[mask]` deterministically on-palette."""
    out_colors, out_mask, _ = rotate_indexed_mask_with_map(
        colors, mask, palette, angle_deg, pivot_xy, method=method
    )
    return out_colors, out_mask


def pick_seam_fill_color(
    colors: np.ndarray,
    mask: np.ndarray,
    pivot_xy: Tuple[float, float],
) -> int:
    """Choose child fill/shadow palette color closest to `pivot_xy` (fallback to mode color)."""
    ys, xs = np.nonzero(mask & (colors >= 0))
    if not len(ys):
        return TRANSPARENT
    px, py = float(pivot_xy[0]), float(pivot_xy[1])
    near_cols: List[int] = []
    all_cols: List[int] = []
    for cy, cx in zip(ys.tolist(), xs.tolist()):
        cv = int(colors[cy, cx])
        if cv >= 0:
            all_cols.append(cv)
            if math.hypot(cx - px, cy - py) <= 2.5:
                near_cols.append(cv)
    pool = near_cols if near_cols else all_cols
    counts: Dict[int, int] = {}
    for cv in pool:
        counts[cv] = counts.get(cv, 0) + 1
    return max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]


def weld_rotated_joint_seam(
    colors: np.ndarray,
    mask: np.ndarray,
    pivot_xy: Tuple[float, float],
    parent_mask: np.ndarray,
    fill_color: int,
) -> int:
    """Bridge a <=1px diagonal/corner seam gap adjacent to `pivot_xy`, leaving >1px breaks untouched."""
    if int(fill_color) < 0 or not np.any(mask) or not np.any(parent_mask):
        return 0
    h, w = colors.shape
    m = np.asarray(mask, dtype=bool)
    pm = np.asarray(parent_mask, dtype=bool)

    has_4 = (
        bool((m[:, :-1] & pm[:, 1:]).any())
        or bool((pm[:, :-1] & m[:, 1:]).any())
        or bool((m[:-1, :] & pm[1:, :]).any())
        or bool((pm[:-1, :] & m[1:, :]).any())
    )
    if has_4:
        return 0

    px, py = float(pivot_xy[0]), float(pivot_xy[1])
    x_lo = max(0, int(math.floor(px)) - 2)
    x_hi = min(w - 1, int(math.ceil(px)) + 2)
    y_lo = max(0, int(math.floor(py)) - 2)
    y_hi = min(h - 1, int(math.ceil(py)) + 2)

    nbr4 = ((-1, 0), (1, 0), (0, -1), (0, 1))
    nbr8 = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))
    best_key: Optional[Tuple[int, float, int, int, int]] = None
    best_xy: Optional[Tuple[int, int]] = None

    for by in range(y_lo, y_hi + 1):
        for bx in range(x_lo, x_hi + 1):
            if int(colors[by, bx]) >= 0 or bool(m[by, bx]) or bool(pm[by, bx]):
                continue
            dist = math.hypot(bx - px, by - py)
            if dist > 2.0 + 1e-9:
                continue
            p4 = sum(1 for dx, dy in nbr4 if 0 <= bx + dx < w and 0 <= by + dy < h and bool(pm[by + dy, bx + dx]))
            m4 = sum(1 for dx, dy in nbr4 if 0 <= bx + dx < w and 0 <= by + dy < h and bool(m[by + dy, bx + dx]))
            if p4 > 0 and m4 > 0:
                tier = 0
                n_cnt = p4 + m4
            else:
                p8 = sum(1 for dx, dy in nbr8 if 0 <= bx + dx < w and 0 <= by + dy < h and bool(pm[by + dy, bx + dx]))
                m8 = sum(1 for dx, dy in nbr8 if 0 <= bx + dx < w and 0 <= by + dy < h and bool(m[by + dy, bx + dx]))
                if not (p8 > 0 and m8 > 0):
                    continue
                tier = 1
                n_cnt = p8 + m8
            cand_key = (tier, round(dist, 6), -n_cnt, by, bx)
            if best_key is None or cand_key < best_key:
                best_key = cand_key
                best_xy = (bx, by)

    if best_xy is None:
        return 0
    wx, wy = best_xy
    colors[wy, wx] = int(fill_color)
    mask[wy, wx] = True
    return 1


def parse_rotate_cmd_suffix(
    rest: str,
    lineno: int,
    *,
    allow_children_flags: bool,
    include_method: bool = False,
) -> Tuple[Any, ...]:
    """Parse `[around <px>,<py> | pivot <joint_id>] [method supersample|rotsprite] [--with-children | --self-only] [--over | --under]`."""
    from .anatomy import PatchError

    toks = rest.strip().split() if rest.strip() else []
    around_xy: Optional[Tuple[float, float]] = None
    pivot_joint: Optional[str] = None
    has_wc = False
    has_so = False
    over = False
    under = False
    rot_method: Optional[str] = None

    idx = 0
    while idx < len(toks):
        tok = toks[idx]
        if tok == "around":
            if around_xy is not None or pivot_joint is not None:
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: duplicate or conflicting 'around'/'pivot' clause",
                    code="invalid-patch-syntax",
                )
            if idx + 1 >= len(toks):
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: 'around' requires <px>,<py>",
                    code="invalid-patch-syntax",
                )
            arg = toks[idx + 1]
            if arg.endswith(",") and idx + 2 < len(toks):
                arg = arg + toks[idx + 2]
                step = 3
            elif idx + 2 < len(toks) and toks[idx + 2].startswith(","):
                arg = arg + toks[idx + 2]
                step = 3
            else:
                step = 2
            m = _AROUND_PAIR_RE.match(arg)
            if not m:
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: invalid 'around' coordinates {arg!r}",
                    code="invalid-patch-syntax",
                )
            around_xy = (float(m.group(1)), float(m.group(2)))
            idx += step
        elif tok == "pivot":
            if around_xy is not None or pivot_joint is not None:
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: duplicate or conflicting 'around'/'pivot' clause",
                    code="invalid-patch-syntax",
                )
            if idx + 1 >= len(toks):
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: 'pivot' requires <joint_id>",
                    code="invalid-patch-syntax",
                )
            pivot_joint = toks[idx + 1]
            idx += 2
        elif tok == "method":
            if rot_method is not None:
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: duplicate 'method' clause",
                    code="invalid-patch-syntax",
                )
            if idx + 1 >= len(toks):
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: 'method' requires one of {ROTATE_METHODS}",
                    code="invalid-patch-syntax",
                )
            cand_m = toks[idx + 1].strip().lower()
            if cand_m not in ROTATE_METHODS:
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: unsupported rotate method {toks[idx + 1]!r} (expected one of {ROTATE_METHODS})",
                    code="invalid-patch-syntax",
                )
            rot_method = cand_m
            idx += 2
        elif tok == "--with-children":
            if not allow_children_flags:
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: '--with-children' is not supported here",
                    code="invalid-patch-syntax",
                )
            has_wc = True
            idx += 1
        elif tok == "--self-only":
            if not allow_children_flags:
                raise PatchError(
                    f"line {lineno} [invalid-patch-syntax]: '--self-only' is not supported here",
                    code="invalid-patch-syntax",
                )
            has_so = True
            idx += 1
        elif tok == "--over":
            over = True
            idx += 1
        elif tok == "--under":
            under = True
            idx += 1
        else:
            raise PatchError(
                f"line {lineno} [invalid-patch-syntax]: unexpected token {tok!r} on rotate command",
                code="invalid-patch-syntax",
            )

    if has_wc and has_so:
        raise PatchError(
            f"line {lineno} [invalid-patch-syntax]: '--with-children' and '--self-only' are mutually exclusive",
            code="invalid-patch-syntax",
        )
    if over and under:
        raise PatchError(
            f"line {lineno} [invalid-patch-syntax]: '--over' and '--under' are mutually exclusive",
            code="invalid-patch-syntax",
        )
    with_children: Optional[bool] = True if has_wc else (False if has_so else None)
    eff_method = rot_method if rot_method is not None else "supersample"
    if include_method:
        return around_xy, pivot_joint, with_children, over, under, eff_method
    return around_xy, pivot_joint, with_children, over, under
