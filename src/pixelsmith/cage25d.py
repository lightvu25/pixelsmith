"""Mode M 2D-Master Soft Mold Rasterizer: vectorized MLS warp, EDT inflation, 3D prop rasterizer, smear hull, and normals."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .anatomy import PART_NONE, PROV_BASE_STATIONARY, PROV_DISPLACED, PROV_EMPTY
from .grid import TRANSPARENT, Grid
from .layers import SEG_NONE, LayersSpec, M2FrameState, compute_composite_stack
from .mold import MoldError, MoldFrameBlueprint, _rotate_vec_2d, _rotate_vec_3d
from .provenance import (
    LINEAGE_EMPTY,
    LINEAGE_LOCAL_DEFORM,
    LINEAGE_MASTER_DISPLACED,
    PixelLineageLayer,
    compute_m2_composite_lineage,
)
from .rotate import _rotated_bbox, rotate_indexed_mask_with_map

_SOFT_KINDS = frozenset({"spine", "soft", "ik_limb"})
_RIGID_KINDS = frozenset({"rigid", "rigid_prop"})


def _palette_luminance(palette: Sequence[Tuple[int, int, int]]) -> np.ndarray:
    if not palette:
        return np.zeros((0,), dtype=np.float32)
    return np.array(
        [(0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0 for r, g, b in palette],
        dtype=np.float32,
    )


def _colors_luminance(c_arr: np.ndarray, pal_lum: np.ndarray) -> np.ndarray:
    lum = np.zeros(c_arr.shape, dtype=np.float32)
    if pal_lum.size == 0:
        return lum
    valid = (c_arr >= 0) & (c_arr < pal_lum.size)
    if valid.any():
        lum[valid] = pal_lum[c_arr[valid]]
    return lum


def _fast_bounded_edt_2d(mask: np.ndarray, max_radius: int) -> np.ndarray:
    """Exact separable pure-NumPy Euclidean distance to `~mask` up to `max_radius`."""
    m = np.asarray(mask, dtype=bool)
    bh, bw = m.shape
    r = max(1, int(max_radius))
    if not m.any():
        return np.zeros((bh, bw), dtype=np.float32)

    # Pass 1: exact vertical 1D distance to nearest ~m in each column (clamped at r + 1)
    v = np.where(m, float(r + 1), 0.0).astype(np.float32)
    outside_v = ~np.pad(m, ((r, r), (0, 0)), mode="constant", constant_values=False)
    for d in range(r, 0, -1):
        hit_d = outside_v[r - d : r - d + bh] | outside_v[r + d : r + d + bh]
        v[hit_d] = float(d)
    v[~m] = 0.0

    # Pass 2: exact horizontal 1D min-convolution over [-r, +r]
    v2 = np.pad(v * v, ((0, 0), (r, r)), mode="constant", constant_values=0.0)
    min_d2 = v2[:, r : r + bw].copy()
    for dx in range(1, r + 1):
        dx2 = float(dx * dx)
        cand = np.minimum(v2[:, r - dx : r - dx + bw], v2[:, r + dx : r + dx + bw]) + dx2
        min_d2 = np.minimum(min_d2, cand)
    min_d2 = np.minimum(min_d2, float(r * r + 1))
    return np.where(m, np.sqrt(min_d2), 0.0).astype(np.float32)


def _bounded_edt_cropped(mask: np.ndarray, max_radius: int) -> np.ndarray:
    """Run exact separable bounded EDT strictly inside `mask`'s tight bounding box."""
    m = np.asarray(mask, dtype=bool)
    out = np.zeros(m.shape, dtype=np.float32)
    if not m.any():
        return out
    ys, xs = np.nonzero(m)
    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())
    sub_m = m[y0 : y1 + 1, x0 : x1 + 1]
    out[y0 : y1 + 1, x0 : x1 + 1] = _fast_bounded_edt_2d(sub_m, max_radius)
    return out


def inflate_layer_heightmap(mask: np.ndarray, *, max_depth_px: float = 8.0) -> np.ndarray:
    """Compute a smooth sqrt-shaped bounded EDT heightfield `(H, W)` float32 (0 outside `mask`)."""
    m = np.asarray(mask, dtype=bool)
    out = np.zeros(m.shape, dtype=np.float32)
    depth = float(max_depth_px)
    if not m.any() or depth <= 0.0:
        return out
    edt = _bounded_edt_cropped(m, int(math.ceil(depth)) + 1)
    h_vals = depth * np.sqrt(np.clip(edt / depth, 0.0, 1.0))
    return np.where(m, h_vals, 0.0).astype(np.float32)


def _span_2d_ok(pts: np.ndarray) -> bool:
    """Return True iff `pts` `(K, 2)` contains `K >= 3` non-collinear 2D handles."""
    if pts.shape[0] < 3:
        return False
    centered = pts - pts.mean(axis=0, keepdims=True)
    cov = centered.T @ centered
    tr = float(cov[0, 0] + cov[1, 1])
    if tr <= 1e-10:
        return False
    det = float(cov[0, 0] * cov[1, 1] - cov[0, 1] * cov[1, 0])
    return det > 1e-4 * tr * tr


def _eval_mls_points(
    query_xy: np.ndarray,
    ctrl_p: np.ndarray,
    ctrl_q: np.ndarray,
    alpha: float,
) -> np.ndarray:
    """Vectorized Schaefer (2006) MLS mapping `ctrl_p -> ctrl_q` over `(N, 2)` query coords.

    Handles 0-handle (identity), 1-handle (pure translation), 2-handle / collinear
    (similarity MLS), and >=3 non-collinear handles (regularized 2x2 affine MLS with
    per-point similarity fallback). Never produces NaN or Inf.
    """
    n = query_xy.shape[0]
    k = ctrl_p.shape[0]
    if n == 0 or k == 0:
        return query_xy.copy()
    if k == 1:
        return query_xy + (ctrl_q[0] - ctrl_p[0])[None, :]

    p_centered = ctrl_p - ctrl_p.mean(axis=0, keepdims=True)
    q_centered = ctrl_q - ctrl_q.mean(axis=0, keepdims=True)
    if float(np.sum(p_centered * p_centered)) <= 1e-10 or float(np.sum(q_centered * q_centered)) <= 1e-10:
        return query_xy + (ctrl_q.mean(axis=0) - ctrl_p.mean(axis=0))[None, :]

    diff = query_xy[:, None, :] - ctrl_p[None, :, :]
    d2 = np.sum(diff * diff, axis=-1)
    d2_min = np.min(d2, axis=1, keepdims=True)
    exact = d2_min[:, 0] <= 1e-12

    safe_d2 = np.maximum(d2, 1e-12)
    safe_min = np.maximum(d2_min, 1e-12)
    w = np.power(safe_min / safe_d2, float(alpha))
    if exact.any():
        w[exact] = np.where(d2[exact] <= 1e-12, 1.0, 0.0)

    w_sum = np.maximum(np.sum(w, axis=1, keepdims=True), 1e-12)
    p_star = (w @ ctrl_p) / w_sum
    q_star = (w @ ctrl_q) / w_sum

    p_hat = ctrl_p[None, :, :] - p_star[:, None, :]
    q_hat = ctrl_q[None, :, :] - q_star[:, None, :]
    vp = query_xy - p_star

    px, py = p_hat[..., 0], p_hat[..., 1]
    qx, qy = q_hat[..., 0], q_hat[..., 1]

    mu_s = np.sum(w * (px * px + py * py), axis=1)
    mu_s_reg = mu_s + 1e-6
    a_sim = np.sum(w * (px * qx + py * qy), axis=1) / mu_s_reg
    b_sim = np.sum(w * (px * qy - py * qx), axis=1) / mu_s_reg
    sim_out = np.stack(
        [
            vp[:, 0] * a_sim - vp[:, 1] * b_sim + q_star[:, 0],
            vp[:, 0] * b_sim + vp[:, 1] * a_sim + q_star[:, 1],
        ],
        axis=-1,
    )
    tiny_s = mu_s <= 1e-10
    if tiny_s.any():
        sim_out[tiny_s] = vp[tiny_s] + q_star[tiny_s]

    if not (_span_2d_ok(ctrl_p) and _span_2d_ok(ctrl_q)):
        return sim_out

    wp_x = w * px
    wp_y = w * py
    m00 = np.sum(wp_x * px, axis=1)
    m01 = np.sum(wp_x * py, axis=1)
    m11 = np.sum(wp_y * py, axis=1)
    tr_m = m00 + m11
    det_raw = m00 * m11 - m01 * m01

    m00_r = m00 + 1e-6
    m11_r = m11 + 1e-6
    det_r = m00_r * m11_r - m01 * m01
    inv_det = 1.0 / np.where(np.abs(det_r) > 1e-12, det_r, 1.0)

    b00 = np.sum(wp_x * qx, axis=1)
    b01 = np.sum(wp_x * qy, axis=1)
    b10 = np.sum(wp_y * qx, axis=1)
    b11 = np.sum(wp_y * qy, axis=1)

    a00 = (m11_r * b00 - m01 * b10) * inv_det
    a01 = (m11_r * b01 - m01 * b11) * inv_det
    a10 = (-m01 * b00 + m00_r * b10) * inv_det
    a11 = (-m01 * b01 + m00_r * b11) * inv_det

    aff_out = np.stack(
        [
            vp[:, 0] * a00 + vp[:, 1] * a10 + q_star[:, 0],
            vp[:, 0] * a01 + vp[:, 1] * a11 + q_star[:, 1],
        ],
        axis=-1,
    )
    bad_aff = (det_raw <= 1e-5 * tr_m * tr_m) | (np.abs(det_r) <= 1e-12)
    if bad_aff.any():
        aff_out[bad_aff] = sim_out[bad_aff]
    return aff_out


def _blank_warp_result(h: int, w: int, oob_pixels: int = 0) -> Dict[str, Any]:
    return {
        "colors": np.full((h, w), TRANSPARENT, dtype=np.int16),
        "parts": np.full((h, w), PART_NONE, dtype=np.int16),
        "segments": np.full((h, w), SEG_NONE, dtype=np.int16),
        "origins": np.full((h, w, 2), -1, dtype=np.int32),
        "mask": np.zeros((h, w), dtype=bool),
        "oob_pixels": int(oob_pixels),
    }


def _copy_masked_result(
    c_arr: np.ndarray,
    p_arr: np.ndarray,
    s_arr: np.ndarray,
    orig_arr: np.ndarray,
    src_mask: np.ndarray,
) -> Dict[str, Any]:
    h, w = c_arr.shape
    out = _blank_warp_result(h, w, oob_pixels=0)
    out["colors"][src_mask] = c_arr[src_mask]
    out["parts"][src_mask] = p_arr[src_mask]
    out["segments"][src_mask] = s_arr[src_mask]
    out["origins"][src_mask] = orig_arr[src_mask]
    out["mask"][src_mask] = True
    return out


def _apply_forward_dark_outline_priority(
    hit: np.ndarray,
    sx_pick: np.ndarray,
    sy_pick: np.ndarray,
    *,
    dx0: int,
    dy0: int,
    fx_m: np.ndarray,
    fy_m: np.ndarray,
    sx_m: np.ndarray,
    sy_m: np.ndarray,
    lum_m: np.ndarray,
    src_lum_full: np.ndarray,
) -> None:
    """Resolve compression collisions in-place so lowest-luminance 1px outlines win."""
    bh, bw = hit.shape
    tx_m = np.floor(fx_m + 0.5 + 1e-9).astype(np.int64)
    ty_m = np.floor(fy_m + 0.5 + 1e-9).astype(np.int64)
    in_box = (tx_m >= dx0) & (tx_m < dx0 + bw) & (ty_m >= dy0) & (ty_m < dy0 + bh)
    if not in_box.any():
        return

    bx_m = tx_m[in_box] - dx0
    by_m = ty_m[in_box] - dy0
    fsx_m = sx_m[in_box]
    fsy_m = sy_m[in_box]
    flum_m = lum_m[in_box]
    fdist2_m = (fx_m[in_box] - tx_m[in_box]) ** 2 + (fy_m[in_box] - ty_m[in_box]) ** 2

    # Lowest luminance (then smallest pre-image distance) writes last and wins
    order = np.lexsort((-fsx_m, -fsy_m, -fdist2_m, -flum_m))
    fwd_has = np.zeros((bh, bw), dtype=bool)
    fwd_sx = np.full((bh, bw), -1, dtype=np.int64)
    fwd_sy = np.full((bh, bw), -1, dtype=np.int64)
    fwd_lum = np.full((bh, bw), 1e9, dtype=np.float32)

    oy_o = by_m[order]
    ox_o = bx_m[order]
    fwd_has[oy_o, ox_o] = True
    fwd_sx[oy_o, ox_o] = fsx_m[order]
    fwd_sy[oy_o, ox_o] = fsy_m[order]
    fwd_lum[oy_o, ox_o] = flum_m[order]

    inv_lum = np.full((bh, bw), 1e9, dtype=np.float32)
    if hit.any():
        inv_lum[hit] = src_lum_full[sy_pick[hit], sx_pick[hit]]

    take_fwd = fwd_has & ((~hit) | (fwd_lum < inv_lum - 1e-5))
    if take_fwd.any():
        sx_pick[take_fwd] = fwd_sx[take_fwd]
        sy_pick[take_fwd] = fwd_sy[take_fwd]
        hit |= take_fwd


def _materialize_box_result(
    c_arr: np.ndarray,
    p_arr: np.ndarray,
    s_arr: np.ndarray,
    orig_arr: np.ndarray,
    hit: np.ndarray,
    sx_pick: np.ndarray,
    sy_pick: np.ndarray,
    dx0: int,
    dy0: int,
    oob_pixels: int,
) -> Dict[str, Any]:
    h, w = c_arr.shape
    out = _blank_warp_result(h, w, oob_pixels=oob_pixels)
    if not hit.any():
        return out
    ys_b, xs_b = np.nonzero(hit)
    ys_d = ys_b + dy0
    xs_d = xs_b + dx0
    ys_s = sy_pick[ys_b, xs_b]
    xs_s = sx_pick[ys_b, xs_b]
    out["colors"][ys_d, xs_d] = c_arr[ys_s, xs_s]
    out["parts"][ys_d, xs_d] = p_arr[ys_s, xs_s]
    out["segments"][ys_d, xs_d] = s_arr[ys_s, xs_s]
    out["origins"][ys_d, xs_d] = orig_arr[ys_s, xs_s]
    out["mask"][ys_d, xs_d] = True
    return out


def _validate_pts_pair(src_pts: np.ndarray, dst_pts: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    s_arr = np.asarray(src_pts, dtype=np.float64)
    d_arr = np.asarray(dst_pts, dtype=np.float64)
    if s_arr.size == 0 and d_arr.size == 0:
        return np.zeros((0, 2), dtype=np.float64), np.zeros((0, 2), dtype=np.float64)
    if s_arr.ndim != 2 or s_arr.shape[1] != 2 or d_arr.shape != s_arr.shape:
        raise MoldError(
            f"invalid-spec-field: MLS handles must have matching (K, 2) shapes, got {s_arr.shape} vs {d_arr.shape}",
            code="invalid-spec-field",
        )
    if not np.isfinite(s_arr).all() or not np.isfinite(d_arr).all():
        raise MoldError("invalid-spec-field: MLS handles must be finite", code="invalid-spec-field")
    return s_arr, d_arr


def _check_bounds_policy(bounds_policy: str) -> str:
    bp = str(bounds_policy).strip().lower()
    if bp not in ("clip", "error"):
        raise MoldError(f"invalid-spec-field: bounds_policy must be 'clip' or 'error', got {bounds_policy!r}", code="invalid-spec-field")
    return bp


def warp_m2_layer_mls(
    c_arr: np.ndarray,
    p_arr: np.ndarray,
    s_arr: np.ndarray,
    orig_arr: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    *,
    src_pts: np.ndarray,
    dst_pts: np.ndarray,
    part_mask: np.ndarray,
    alpha: float = 1.5,
    yaw_deg: float = 0.0,
    heightmap: Optional[np.ndarray] = None,
    bounds_policy: str = "clip",
) -> Dict[str, Any]:
    """Vectorized inverse-MLS soft warp with cylinder-yaw UV shift and dark-outline priority."""
    policy = _check_bounds_policy(bounds_policy)
    s_pts, d_pts = _validate_pts_pair(src_pts, dst_pts)
    h, w = c_arr.shape
    src_mask = np.asarray(part_mask, dtype=bool) & (c_arr >= 0)
    if not src_mask.any():
        return _blank_warp_result(h, w, oob_pixels=0)

    has_yaw = abs(float(yaw_deg)) > 1e-3
    is_ident = (
        s_pts.shape[0] == 0
        or bool(np.allclose(s_pts, d_pts, atol=1e-6))
    ) and not has_yaw
    if is_ident:
        return _copy_masked_result(c_arr, p_arr, s_arr, orig_arr, src_mask)

    sy_m, sx_m = np.nonzero(src_mask)
    pal_lum = _palette_luminance(palette)
    src_lum_full = _colors_luminance(c_arr, pal_lum)
    lum_m = src_lum_full[sy_m, sx_m]

    dx_uv_map: Optional[np.ndarray] = None
    if has_yaw:
        sin_yaw = math.sin(math.radians(float(yaw_deg)))
        if heightmap is not None:
            hmap = np.asarray(heightmap, dtype=np.float32)
            max_h = float(hmap[src_mask].max()) if hmap[src_mask].size else 0.0
            rad_edt = max(3, int(math.ceil(max(2.0, max_h) * abs(sin_yaw))) + 3)
            edt = _bounded_edt_cropped(src_mask, rad_edt)
        else:
            depth = 8.0
            rad_edt = max(int(math.ceil(depth)) + 1, int(math.ceil(depth * abs(sin_yaw))) + 3)
            edt = _bounded_edt_cropped(src_mask, rad_edt)
            hmap = np.where(src_mask, depth * np.sqrt(np.clip(edt / depth, 0.0, 1.0)), 0.0).astype(np.float32)
        gate = np.clip((edt - 1.5) / 1.5, 0.0, 1.0)
        raw_shift = gate * hmap * sin_yaw
        # 1-Lipschitz EDT bound guarantees interior pixels stay at edt >= 2.0 and never pull 1px outline inward
        max_safe = np.maximum(0.0, edt - 2.0)
        dx_uv_map = (np.sign(raw_shift) * np.minimum(np.abs(raw_shift), max_safe)).astype(np.float64)

    sx_q = sx_m.astype(np.float64)
    if dx_uv_map is not None:
        sx_q = sx_q - dx_uv_map[sy_m, sx_m]
    fwd_query = np.column_stack([sx_q, sy_m.astype(np.float64)])
    fwd_xy = _eval_mls_points(fwd_query, s_pts, d_pts, alpha)
    fx_m, fy_m = fwd_xy[:, 0], fwd_xy[:, 1]

    tx_m_all = np.floor(fx_m + 0.5 + 1e-9).astype(np.int64)
    ty_m_all = np.floor(fy_m + 0.5 + 1e-9).astype(np.int64)
    oob_pixels = int(((tx_m_all < 0) | (tx_m_all >= w) | (ty_m_all < 0) | (ty_m_all >= h)).sum())
    if oob_pixels > 0 and policy == "error":
        raise MoldError(
            f"mold-out-of-bounds: warp_m2_layer_mls pushed {oob_pixels} pixel(s) outside {w}x{h}",
            code="mold-out-of-bounds",
        )

    dx0 = max(0, int(math.floor(float(fx_m.min()))) - 2)
    dx1 = min(w - 1, int(math.ceil(float(fx_m.max()))) + 2)
    dy0 = max(0, int(math.floor(float(fy_m.min()))) - 2)
    dy1 = min(h - 1, int(math.ceil(float(fy_m.max()))) + 2)
    if dx1 < dx0 or dy1 < dy0:
        return _blank_warp_result(h, w, oob_pixels=oob_pixels)

    gy, gx = np.mgrid[dy0 : dy1 + 1, dx0 : dx1 + 1]
    bh, bw = gy.shape
    inv_query = np.column_stack([gx.ravel().astype(np.float64), gy.ravel().astype(np.float64)])
    inv_xy = _eval_mls_points(inv_query, d_pts, s_pts, alpha)
    fx_inv = inv_xy[:, 0].reshape(bh, bw)
    fy_inv = inv_xy[:, 1].reshape(bh, bw)

    sx_nn = np.floor(fx_inv + 0.5 + 1e-9).astype(np.int64)
    sy_nn = np.floor(fy_inv + 0.5 + 1e-9).astype(np.int64)
    valid = (sx_nn >= 0) & (sx_nn < w) & (sy_nn >= 0) & (sy_nn < h)
    hit = np.zeros((bh, bw), dtype=bool)
    hit[valid] = src_mask[sy_nn[valid], sx_nn[valid]]

    sx_pick = np.where(hit, sx_nn, -1)
    sy_pick = np.where(hit, sy_nn, -1)
    if dx_uv_map is not None and hit.any():
        shift_inv = dx_uv_map[sy_pick[hit], sx_pick[hit]]
        sx_uv = np.floor(fx_inv[hit] + shift_inv + 0.5 + 1e-9).astype(np.int64)
        sy_uv = sy_pick[hit]
        in_c = (sx_uv >= 0) & (sx_uv < w)
        uv_ok = np.zeros_like(in_c)
        if in_c.any():
            uv_ok[in_c] = src_mask[sy_uv[in_c], sx_uv[in_c]]
        sx_pick[hit] = np.where(uv_ok, sx_uv, sx_pick[hit])

    _apply_forward_dark_outline_priority(
        hit,
        sx_pick,
        sy_pick,
        dx0=dx0,
        dy0=dy0,
        fx_m=fx_m,
        fy_m=fy_m,
        sx_m=sx_m,
        sy_m=sy_m,
        lum_m=lum_m,
        src_lum_full=src_lum_full,
    )
    return _materialize_box_result(c_arr, p_arr, s_arr, orig_arr, hit, sx_pick, sy_pick, dx0, dy0, oob_pixels)


def _rasterize_pure_roll_2d(
    c_arr: np.ndarray,
    p_arr: np.ndarray,
    s_arr: np.ndarray,
    orig_arr: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    src_mask: np.ndarray,
    pivot_xy: Tuple[float, float],
    roll_deg: float,
    translate_xy: Tuple[float, float],
    bounds_policy: str,
) -> Dict[str, Any]:
    h, w = c_arr.shape
    tdx = int(round(float(translate_xy[0])))
    tdy = int(round(float(translate_xy[1])))
    if abs(float(roll_deg)) < 1e-6:
        sy_s, sx_s = np.nonzero(src_mask)
        dx_all = sx_s + tdx
        dy_all = sy_s + tdy
        in_b = (dx_all >= 0) & (dx_all < w) & (dy_all >= 0) & (dy_all < h)
        oob_pixels = int((~in_b).sum())
        if oob_pixels > 0 and bounds_policy == "error":
            raise MoldError(
                f"mold-out-of-bounds: rasterize_rigid_prop_3d pushed {oob_pixels} pixel(s) outside {w}x{h}",
                code="mold-out-of-bounds",
            )
        out = _blank_warp_result(h, w, oob_pixels=oob_pixels)
        if in_b.any():
            dx_v, dy_v = dx_all[in_b], dy_all[in_b]
            sx_v, sy_v = sx_s[in_b], sy_s[in_b]
            out["colors"][dy_v, dx_v] = c_arr[sy_v, sx_v]
            out["parts"][dy_v, dx_v] = p_arr[sy_v, sx_v]
            out["segments"][dy_v, dx_v] = s_arr[sy_v, sx_v]
            out["origins"][dy_v, dx_v] = orig_arr[sy_v, sx_v]
            out["mask"][dy_v, dx_v] = True
        return out

    c_part = np.where(src_mask, c_arr, TRANSPARENT).astype(np.int16)

    ys_s, xs_s = np.nonzero(src_mask)
    rx0, ry0, rx1, ry1 = _rotated_bbox(
        int(xs_s.min()), int(ys_s.min()), int(xs_s.max()), int(ys_s.max()),
        math.radians(float(roll_deg)), pivot_xy,
    )
    if rx0 >= 0 and rx1 < w and ry0 >= 0 and ry1 < h:
        rot_c, rot_m, dst_to_src = rotate_indexed_mask_with_map(
            c_part, src_mask, palette, float(roll_deg), pivot_xy, method="rotsprite",
        )
        pad_x0, pad_y0 = 0, 0
    else:
        pad_x0 = min(0, rx0) - 2
        pad_y0 = min(0, ry0) - 2
        pad_x1 = max(w - 1, rx1) + 2
        pad_y1 = max(h - 1, ry1) + 2
        tw, th = pad_x1 - pad_x0 + 1, pad_y1 - pad_y0 + 1
        tmp_c = np.full((th, tw), TRANSPARENT, dtype=np.int16)
        tmp_m = np.zeros((th, tw), dtype=bool)
        tmp_c[-pad_y0 : -pad_y0 + h, -pad_x0 : -pad_x0 + w] = c_part
        tmp_m[-pad_y0 : -pad_y0 + h, -pad_x0 : -pad_x0 + w] = src_mask
        rot_c, rot_m, dst_to_src = rotate_indexed_mask_with_map(
            tmp_c, tmp_m, palette, float(roll_deg),
            (float(pivot_xy[0]) - pad_x0, float(pivot_xy[1]) - pad_y0),
            method="rotsprite",
        )

    if not rot_m.any():
        return _blank_warp_result(h, w, oob_pixels=0)

    if dst_to_src:
        k_arr = np.array(list(dst_to_src.keys()), dtype=np.int64)
        v_arr = np.array(list(dst_to_src.values()), dtype=np.int64)
        dx_all = k_arr[:, 0] + pad_x0 + tdx
        dy_all = k_arr[:, 1] + pad_y0 + tdy
        sx_all = v_arr[:, 0] + pad_x0
        sy_all = v_arr[:, 1] + pad_y0
        cols_all = rot_c[k_arr[:, 1], k_arr[:, 0]]
    else:
        ry, rx = np.nonzero(rot_m)
        dx_all = rx + pad_x0 + tdx
        dy_all = ry + pad_y0 + tdy
        sx_all = np.clip(rx + pad_x0, 0, w - 1)
        sy_all = np.clip(ry + pad_y0, 0, h - 1)
        cols_all = rot_c[ry, rx]

    in_b = (dx_all >= 0) & (dx_all < w) & (dy_all >= 0) & (dy_all < h)
    oob_pixels = int((~in_b).sum())
    if oob_pixels > 0 and bounds_policy == "error":
        raise MoldError(
            f"mold-out-of-bounds: rasterize_rigid_prop_3d pushed {oob_pixels} pixel(s) outside {w}x{h}",
            code="mold-out-of-bounds",
        )

    out = _blank_warp_result(h, w, oob_pixels=oob_pixels)
    if in_b.any():
        dx_v, dy_v = dx_all[in_b], dy_all[in_b]
        sx_v, sy_v = sx_all[in_b], sy_all[in_b]
        out["colors"][dy_v, dx_v] = cols_all[in_b]
        out["parts"][dy_v, dx_v] = p_arr[sy_v, sx_v]
        out["segments"][dy_v, dx_v] = s_arr[sy_v, sx_v]
        out["origins"][dy_v, dx_v] = orig_arr[sy_v, sx_v]
        out["mask"][dy_v, dx_v] = True
    return out


def rasterize_rigid_prop_3d(
    c_arr: np.ndarray,
    p_arr: np.ndarray,
    s_arr: np.ndarray,
    orig_arr: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    *,
    part_mask: np.ndarray,
    pivot_xy: Tuple[float, float],
    yaw_deg: float,
    pitch_deg: float,
    roll_deg: float,
    translate_xy: Tuple[float, float],
    bounds_policy: str = "clip",
) -> Dict[str, Any]:
    """Crisp indexed 3D rigid weapon/prop rasterizer (Scale3x rotsprite for 2D roll; R_z@R_x@R_y projection in 3D)."""
    policy = _check_bounds_policy(bounds_policy)
    h, w = c_arr.shape
    src_mask = np.asarray(part_mask, dtype=bool) & (c_arr >= 0)
    if not src_mask.any():
        return _blank_warp_result(h, w, oob_pixels=0)

    yaw = float(yaw_deg)
    pitch = float(pitch_deg)
    roll = float(roll_deg)
    tdx, tdy = float(translate_xy[0]), float(translate_xy[1])
    px, py = float(pivot_xy[0]), float(pivot_xy[1])

    if abs(yaw) < 1e-3 and abs(pitch) < 1e-3:
        if abs(roll) < 1e-3 and abs(tdx) < 1e-3 and abs(tdy) < 1e-3:
            return _copy_masked_result(c_arr, p_arr, s_arr, orig_arr, src_mask)
        return _rasterize_pure_roll_2d(
            c_arr, p_arr, s_arr, orig_arr, palette, src_mask,
            (px, py), roll, (tdx, tdy), policy,
        )

    e1 = _rotate_vec_3d((1.0, 0.0, 0.0), yaw_deg=yaw, pitch_deg=pitch, roll_deg=roll)
    e2 = _rotate_vec_3d((0.0, 1.0, 0.0), yaw_deg=yaw, pitch_deg=pitch, roll_deg=roll)
    mat_a = np.array([[e1[0], e2[0]], [e1[1], e2[1]]], dtype=np.float64)

    sy_m, sx_m = np.nonzero(src_mask)
    pal_lum = _palette_luminance(palette)
    src_lum_full = _colors_luminance(c_arr, pal_lum)
    lum_m = src_lum_full[sy_m, sx_m]

    piv_dst_x, piv_dst_y = px + tdx, py + tdy
    dx_rel = sx_m.astype(np.float64) - px
    dy_rel = sy_m.astype(np.float64) - py
    fx_m = piv_dst_x + mat_a[0, 0] * dx_rel + mat_a[0, 1] * dy_rel
    fy_m = piv_dst_y + mat_a[1, 0] * dx_rel + mat_a[1, 1] * dy_rel

    tx_m_all = np.floor(fx_m + 0.5 + 1e-9).astype(np.int64)
    ty_m_all = np.floor(fy_m + 0.5 + 1e-9).astype(np.int64)
    oob_pixels = int(((tx_m_all < 0) | (tx_m_all >= w) | (ty_m_all < 0) | (ty_m_all >= h)).sum())
    if oob_pixels > 0 and policy == "error":
        raise MoldError(
            f"mold-out-of-bounds: rasterize_rigid_prop_3d pushed {oob_pixels} pixel(s) outside {w}x{h}",
            code="mold-out-of-bounds",
        )

    dx0 = max(0, int(math.floor(float(fx_m.min()))) - 1)
    dx1 = min(w - 1, int(math.ceil(float(fx_m.max()))) + 1)
    dy0 = max(0, int(math.floor(float(fy_m.min()))) - 1)
    dy1 = min(h - 1, int(math.ceil(float(fy_m.max()))) + 1)
    if dx1 < dx0 or dy1 < dy0:
        return _blank_warp_result(h, w, oob_pixels=oob_pixels)

    bh = dy1 - dy0 + 1
    bw = dx1 - dx0 + 1
    det_a = float(mat_a[0, 0] * mat_a[1, 1] - mat_a[0, 1] * mat_a[1, 0])
    if abs(det_a) >= 1e-3:
        inv_a = np.linalg.inv(mat_a)
        gy, gx = np.mgrid[dy0 : dy1 + 1, dx0 : dx1 + 1]
        rx = gx.astype(np.float64) - piv_dst_x
        ry = gy.astype(np.float64) - piv_dst_y
        fx_inv = px + inv_a[0, 0] * rx + inv_a[0, 1] * ry
        fy_inv = py + inv_a[1, 0] * rx + inv_a[1, 1] * ry
        sx_nn = np.floor(fx_inv + 0.5 + 1e-9).astype(np.int64)
        sy_nn = np.floor(fy_inv + 0.5 + 1e-9).astype(np.int64)
        valid = (sx_nn >= 0) & (sx_nn < w) & (sy_nn >= 0) & (sy_nn < h)
        hit = np.zeros((bh, bw), dtype=bool)
        hit[valid] = src_mask[sy_nn[valid], sx_nn[valid]]
        sx_pick = np.where(hit, sx_nn, -1)
        sy_pick = np.where(hit, sy_nn, -1)
    else:
        hit = np.zeros((bh, bw), dtype=bool)
        sx_pick = np.full((bh, bw), -1, dtype=np.int64)
        sy_pick = np.full((bh, bw), -1, dtype=np.int64)

    _apply_forward_dark_outline_priority(
        hit,
        sx_pick,
        sy_pick,
        dx0=dx0,
        dy0=dy0,
        fx_m=fx_m,
        fy_m=fy_m,
        sx_m=sx_m,
        sy_m=sy_m,
        lum_m=lum_m,
        src_lum_full=src_lum_full,
    )
    return _materialize_box_result(c_arr, p_arr, s_arr, orig_arr, hit, sx_pick, sy_pick, dx0, dy0, oob_pixels)


def compute_swept_smear_mask(
    prev_mask: np.ndarray,
    curr_mask: np.ndarray,
    vel_xy: Tuple[float, float],
    *,
    steps: int = 8,
) -> np.ndarray:
    """Compute a connected swept-volume smear bool mask bridging `prev_mask` and `curr_mask`."""
    pm = np.asarray(prev_mask, dtype=bool)
    cm = np.asarray(curr_mask, dtype=bool)
    if pm.shape != cm.shape:
        raise ValueError(f"prev_mask shape {pm.shape} != curr_mask shape {cm.shape}")
    h, w = pm.shape
    if not pm.any() or not cm.any():
        return np.zeros((h, w), dtype=bool)

    pys, pxs = np.nonzero(pm)
    cys, cxs = np.nonzero(cm)
    cdx = float(cxs.mean()) - float(pxs.mean())
    cdy = float(cys.mean()) - float(pys.mean())
    c_dist = math.hypot(cdx, cdy)
    v_dist = math.hypot(float(vel_xy[0]), float(vel_xy[1]))
    if v_dist < 2.0 and c_dist < 2.0:
        return np.zeros((h, w), dtype=bool)

    sdx, sdy = (cdx, cdy) if c_dist >= 2.0 else (float(vel_xy[0]), float(vel_xy[1]))
    n_steps = max(int(steps), int(math.ceil(max(abs(sdx), abs(sdy)))) + 1, 2)

    out = pm | cm
    py0, py1 = int(pys.min()), int(pys.max())
    px0, px1 = int(pxs.min()), int(pxs.max())
    sub_p = pm[py0 : py1 + 1, px0 : px1 + 1]
    cy0, cy1 = int(cys.min()), int(cys.max())
    cx0, cx1 = int(cxs.min()), int(cxs.max())
    sub_c = cm[cy0 : cy1 + 1, cx0 : cx1 + 1]

    def _stamp_shifted(sub: np.ndarray, bx0: int, by0: int, bx1: int, by1: int, dx_i: int, dy_i: int) -> None:
        nx0, nx1 = bx0 + dx_i, bx1 + dx_i
        ny0, ny1 = by0 + dy_i, by1 + dy_i
        cx_lo, cx_hi = max(0, nx0), min(w - 1, nx1)
        cy_lo, cy_hi = max(0, ny0), min(h - 1, ny1)
        if cx_hi < cx_lo or cy_hi < cy_lo:
            return
        out[cy_lo : cy_hi + 1, cx_lo : cx_hi + 1] |= sub[
            cy_lo - ny0 : cy_hi - ny0 + 1,
            cx_lo - nx0 : cx_hi - nx0 + 1,
        ]

    seen_shifts: Set[Tuple[int, int]] = set()
    for i in range(n_steps + 1):
        t = i / float(n_steps)
        dx_f = int(round(t * sdx))
        dy_f = int(round(t * sdy))
        if (dx_f, dy_f) not in seen_shifts:
            seen_shifts.add((dx_f, dy_f))
            _stamp_shifted(sub_p, px0, py0, px1, py1, dx_f, dy_f)
            _stamp_shifted(sub_c, cx0, cy0, cx1, cy1, dx_f - int(round(sdx)), dy_f - int(round(sdy)))

    # 1-step 4-connected morphological closing seals single-pixel rotational notches without bloating hull
    oy, ox = np.nonzero(out)
    by0, by1 = max(0, int(oy.min()) - 1), min(h - 1, int(oy.max()) + 1)
    bx0, bx1 = max(0, int(ox.min()) - 1), min(w - 1, int(ox.max()) + 1)
    sub = out[by0 : by1 + 1, bx0 : bx1 + 1]
    sp = np.pad(sub, 1, mode="constant", constant_values=False)
    dil = sp[1:-1, 1:-1] | sp[:-2, 1:-1] | sp[2:, 1:-1] | sp[1:-1, :-2] | sp[1:-1, 2:]
    dp = np.pad(dil, 1, mode="constant", constant_values=False)
    closed = dp[1:-1, 1:-1] & dp[:-2, 1:-1] & dp[2:, 1:-1] & dp[1:-1, :-2] & dp[1:-1, 2:]
    out[by0 : by1 + 1, bx0 : bx1 + 1] |= closed
    return out


def _tilt_normals_3d(
    nx: np.ndarray,
    ny_gl: np.ndarray,
    nz: np.ndarray,
    *,
    yaw_deg: float,
    pitch_deg: float,
    roll_deg: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rotate OpenGL +Y normals by `R_z(roll) @ R_x(pitch) @ R_y(yaw) @ R_z(-roll)` without double-rolling 2D edges."""
    if abs(yaw_deg) <= 1e-4 and abs(pitch_deg) <= 1e-4:
        return nx, ny_gl, nz

    # Work in screen coords (+y down) matching mold._rotate_vec_3d, then negate y back to OpenGL +y up
    ex = np.eye(3, dtype=np.float64)
    cols: List[Tuple[float, float, float]] = []
    for k in range(3):
        vx, vy, vz = float(ex[k, 0]), float(ex[k, 1]), float(ex[k, 2])
        if abs(roll_deg) > 1e-4:
            vx, vy, _ = _rotate_vec_3d((vx, vy, vz), yaw_deg=0.0, pitch_deg=0.0, roll_deg=-roll_deg)
        cols.append(_rotate_vec_3d((vx, vy, vz), yaw_deg=yaw_deg, pitch_deg=pitch_deg, roll_deg=roll_deg))

    # Flip Y signs for OpenGL (+Y up) <-> screen (+Y down)
    r_mat = np.array(
        [
            [cols[0][0], -cols[1][0], cols[2][0]],
            [-cols[0][1], cols[1][1], -cols[2][1]],
            [cols[0][2], -cols[1][2], cols[2][2]],
        ],
        dtype=np.float64,
    )
    nx_f = nx.astype(np.float64)
    ny_f = ny_gl.astype(np.float64)
    nz_f = nz.astype(np.float64)
    rx = r_mat[0, 0] * nx_f + r_mat[0, 1] * ny_f + r_mat[0, 2] * nz_f
    ry = r_mat[1, 0] * nx_f + r_mat[1, 1] * ny_f + r_mat[1, 2] * nz_f
    rz = np.maximum(0.05, r_mat[2, 0] * nx_f + r_mat[2, 1] * ny_f + r_mat[2, 2] * nz_f)
    mag = np.sqrt(rx * rx + ry * ry + rz * rz)
    safe = np.where(mag > 1e-12, mag, 1.0)
    return (rx / safe).astype(np.float32), (ry / safe).astype(np.float32), (rz / safe).astype(np.float32)


def _synthesize_part_dome_normals(
    sub_pm: np.ndarray,
    sub_lum: np.ndarray,
    *,
    micro_strength: float,
    max_depth_px: float = 8.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute vectorized EDT dome + intra-part Sobel micro normals (OpenGL +Y up) on a tight part bbox."""
    bh, bw = sub_pm.shape
    r_bevel = max(2.5, min(float(max_depth_px), 0.22 * float(min(bw, bh))))
    dist = _fast_bounded_edt_2d(sub_pm, int(math.ceil(r_bevel)) + 1)
    u = np.clip(dist / r_bevel, 0.0, 1.0)
    h_dome = np.sqrt(np.maximum(0.0, 2.0 * u - u * u)).astype(np.float32)

    hp = np.pad(h_dome, 1, mode="constant", constant_values=0.0)
    dh_dx = 0.5 * (hp[1:-1, 2:] - hp[1:-1, :-2])
    dh_dy = 0.5 * (hp[2:, 1:-1] - hp[:-2, 1:-1])

    nx = -1.65 * dh_dx
    ny = 1.65 * dh_dy

    ms = float(micro_strength)
    if ms > 0.0:
        lp = np.pad(sub_lum, 1, mode="edge")
        mp = np.pad(sub_pm, 1, mode="constant", constant_values=False)

        def _nbr(dy: int, dx: int) -> np.ndarray:
            nm = mp[1 + dy : 1 + dy + bh, 1 + dx : 1 + dx + bw]
            nl = lp[1 + dy : 1 + dy + bh, 1 + dx : 1 + dx + bw]
            return np.where(nm, nl, sub_lum)

        gx = (
            (_nbr(-1, 1) + 2.0 * _nbr(0, 1) + _nbr(1, 1))
            - (_nbr(-1, -1) + 2.0 * _nbr(0, -1) + _nbr(1, -1))
        ) * 0.25
        gy = (
            (_nbr(1, -1) + 2.0 * _nbr(1, 0) + _nbr(1, 1))
            - (_nbr(-1, -1) + 2.0 * _nbr(-1, 0) + _nbr(-1, 1))
        ) * 0.25
        nx = nx - (ms * 1.4) * gx
        ny = ny + (ms * 1.4) * gy

    xy2 = nx * nx + ny * ny
    max_xy = 0.94
    over = xy2 > (max_xy * max_xy)
    if over.any():
        scale_xy = max_xy / np.sqrt(np.where(over, xy2, 1.0))
        nx = np.where(over, nx * scale_xy, nx)
        ny = np.where(over, ny * scale_xy, ny)
        xy2 = nx * nx + ny * ny

    nz = np.sqrt(np.maximum(0.08, 1.0 - xy2)).astype(np.float32)
    return nx.astype(np.float32), ny.astype(np.float32), nz


def synthesize_mold_normals(
    st: M2FrameState,
    lspec: LayersSpec,
    bp: MoldFrameBlueprint,
    *,
    micro_strength: float = 0.35,
) -> np.ndarray:
    """Synthesize `(H, W, 3)` float32 unit normals (+Z hemisphere, OpenGL +Y up, 0 on transparent)."""
    h, w = lspec.height, lspec.width
    anat = lspec.anatomy_spec
    pal_lum = _palette_luminance(anat.master_grid.palette)
    out = np.zeros((h, w, 3), dtype=np.float32)
    top_idx = st.stack.top_layer_idx
    if not (top_idx >= 0).any():
        return out

    eph_seg_idxs = [
        s.index
        for s in lspec.segments.values()
        if s.ephemeral_vfx or anat.parts[s.part].ephemeral_vfx
    ]
    eph_part_idxs = [
        anat.part_to_idx[pn]
        for pn, pd in anat.parts.items()
        if pd.ephemeral_vfx
    ]

    for ldef in lspec.vis_layers_desc:
        lid = ldef.id
        vis_m = top_idx == ldef.index
        if not vis_m.any():
            continue
        c_arr = st.layer_colors[lid]
        p_arr = st.layer_parts[lid]
        s_arr = st.layer_segments[lid]
        lum_arr = _colors_luminance(c_arr, pal_lum)
        vfx_mask = np.zeros((h, w), dtype=bool)
        if eph_seg_idxs:
            vfx_mask |= np.isin(s_arr, eph_seg_idxs)
        if eph_part_idxs:
            vfx_mask |= np.isin(p_arr, eph_part_idxs)

        for pidx in np.unique(p_arr[vis_m]).tolist():
            part_vis = vis_m & (p_arr == pidx)
            if not part_vis.any():
                continue

            pname = anat.part_names[pidx] if 0 <= pidx < len(anat.part_names) else None
            if pname is not None and anat.parts[pname].ephemeral_vfx:
                out[part_vis] = (0.0, 0.0, 1.0)
                continue

            if vfx_mask.any():
                vfx_s = part_vis & vfx_mask
                if vfx_s.any():
                    out[vfx_s] = (0.0, 0.0, 1.0)
                    part_vis = part_vis & (~vfx_s)
                    if not part_vis.any():
                        continue

            pm = ((p_arr == pidx) & (c_arr >= 0) & (~vfx_mask)) if pidx >= 0 else ((c_arr >= 0) & (~vfx_mask))
            if not pm.any():
                pm = part_vis
            ys, xs = np.nonzero(pm)
            y0, y1 = int(ys.min()), int(ys.max())
            x0, x1 = int(xs.min()), int(xs.max())
            sub_pm = pm[y0 : y1 + 1, x0 : x1 + 1]
            sub_lum = lum_arr[y0 : y1 + 1, x0 : x1 + 1]

            xf = _lookup_part_transform(bp.part_transforms, pname) if pname else None
            max_depth = float(xf.get("max_depth_px", 8.0)) if xf is not None else 8.0
            nx, ny, nz = _synthesize_part_dome_normals(
                sub_pm, sub_lum, micro_strength=micro_strength, max_depth_px=max_depth,
            )

            if xf is not None:
                kind = str(xf.get("kind", "soft"))
                yaw = float(xf.get("yaw_deg", 0.0))
                pitch = 0.0 if kind == "spine" else float(xf.get("pitch_deg", 0.0))
                roll = float(xf.get("rot_deg", xf.get("roll_deg", 0.0)))
                nx, ny, nz = _tilt_normals_3d(nx, ny, nz, yaw_deg=yaw, pitch_deg=pitch, roll_deg=roll)

            sub_vis = part_vis[y0 : y1 + 1, x0 : x1 + 1]
            out[y0 : y1 + 1, x0 : x1 + 1, 0][sub_vis] = nx[sub_vis]
            out[y0 : y1 + 1, x0 : x1 + 1, 1][sub_vis] = ny[sub_vis]
            out[y0 : y1 + 1, x0 : x1 + 1, 2][sub_vis] = nz[sub_vis]

    return out


def _lookup_part_transform(part_transforms: Dict[str, Dict[str, Any]], pname: Optional[str]) -> Optional[Dict[str, Any]]:
    if pname is None:
        return None
    if pname in part_transforms:
        return part_transforms[pname]
    for xf in part_transforms.values():
        if xf.get("part") == pname:
            return xf
    return None


def _is_identity_transform(xf: Dict[str, Any]) -> bool:
    s_pts = xf.get("src_pts") or []
    d_pts = xf.get("dst_pts") or []
    pts_same = len(s_pts) == len(d_pts) and (
        len(s_pts) == 0 or bool(np.allclose(np.asarray(s_pts, dtype=np.float64), np.asarray(d_pts, dtype=np.float64), atol=1e-6))
    )
    if not pts_same:
        return False
    tr = xf.get("translate_xy", (0.0, 0.0))
    if abs(float(tr[0])) > 1e-6 or abs(float(tr[1])) > 1e-6:
        return False
    for key in ("yaw_deg", "pitch_deg", "roll_deg", "rot_deg"):
        if abs(float(xf.get(key, 0.0))) > 1e-6:
            return False
    if abs(float(xf.get("scale_x", 1.0)) - 1.0) > 1e-6 or abs(float(xf.get("scale_y", 1.0)) - 1.0) > 1e-6:
        return False
    sq_m = xf.get("squash_matrix")
    if sq_m is not None and not bool(np.allclose(np.asarray(sq_m, dtype=np.float64), np.eye(2), atol=1e-6)):
        return False
    return True


def _expand_single_or_pair_soft_handles(xf: Dict[str, Any], src_mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Synthesize orthogonal flank handles for 1- or 2-handle soft bones carrying rotation or squash."""
    s_pts = np.asarray(xf.get("src_pts") or [], dtype=np.float64)
    d_pts = np.asarray(xf.get("dst_pts") or [], dtype=np.float64)
    if s_pts.ndim != 2 or s_pts.shape[0] >= 3 or s_pts.shape[0] == 0:
        return s_pts, d_pts

    rot_deg = float(xf.get("rot_deg", xf.get("roll_deg", 0.0)))
    sx = float(xf.get("scale_x", 1.0))
    sy = float(xf.get("scale_y", 1.0))
    sq_raw = xf.get("squash_matrix")
    sq_mat = np.asarray(sq_raw, dtype=np.float64) if sq_raw is not None else np.eye(2, dtype=np.float64)
    has_non_trans = (
        abs(rot_deg) > 1e-6
        or abs(sx - 1.0) > 1e-6
        or abs(sy - 1.0) > 1e-6
        or not bool(np.allclose(sq_mat, np.eye(2), atol=1e-6))
    )
    if not has_non_trans:
        return s_pts, d_pts

    ys, xs = np.nonzero(src_mask)
    flank = max(4.0, 0.25 * max(float(xs.max() - xs.min() + 1), float(ys.max() - ys.min() + 1)))
    r0 = (float(s_pts[0, 0]), float(s_pts[0, 1]))
    d0 = (float(d_pts[0, 0]), float(d_pts[0, 1]))

    def _map_offset(ox: float, oy: float) -> List[float]:
        rx, ry = _rotate_vec_2d((ox * sx, oy * sy), rot_deg)
        fx = float(sq_mat[0, 0]) * rx + float(sq_mat[0, 1]) * ry
        fy = float(sq_mat[1, 0]) * rx + float(sq_mat[1, 1]) * ry
        return [d0[0] + fx, d0[1] + fy]

    if s_pts.shape[0] == 1:
        s_out = np.array([[r0[0], r0[1]], [r0[0] + flank, r0[1]], [r0[0], r0[1] + flank]], dtype=np.float64)
        d_out = np.array([list(d0), _map_offset(flank, 0.0), _map_offset(0.0, flank)], dtype=np.float64)
        return s_out, d_out

    # 2-point soft bone with anisotropic squash: add perpendicular flank handle
    r1 = (float(s_pts[1, 0]), float(s_pts[1, 1]))
    vx, vy = r1[0] - r0[0], r1[1] - r0[1]
    vlen = math.hypot(vx, vy)
    nx, ny = (-vy / vlen, vx / vlen) if vlen > 1e-6 else (0.0, 1.0)
    ox, oy = flank * nx, flank * ny
    s_out = np.vstack([s_pts, [[r0[0] + ox, r0[1] + oy]]])
    d_out = np.vstack([d_pts, [_map_offset(ox, oy)]])
    return s_out, d_out


def _topo_part_order(anat: Any, present_pidxs: Sequence[int]) -> List[int]:
    """Order part indices parent-before-child so child seams sit cleanly over parent edges."""
    p_set = set(present_pidxs)
    visited: Set[int] = set()
    order: List[int] = []

    def _visit(pidx: int) -> None:
        if pidx in visited or pidx not in p_set:
            return
        if 0 <= pidx < len(anat.part_names):
            par = anat.parts[anat.part_names[pidx]].parent
            if par is not None and par in anat.part_to_idx:
                _visit(anat.part_to_idx[par])
        visited.add(pidx)
        order.append(pidx)

    for pidx in sorted(present_pidxs):
        _visit(pidx)
    return order


def _part_union_mask(st: M2FrameState, pidx: int, hidden_set: Set[str]) -> np.ndarray:
    h, w = st.height, st.width
    out = np.zeros((h, w), dtype=bool)
    for lid, p_arr in st.layer_parts.items():
        if lid in hidden_set:
            continue
        out |= (p_arr == pidx) & (st.layer_colors[lid] >= 0)
    return out


def _clear_layer_lineage_mask(
    llin: PixelLineageLayer,
    src_mask: np.ndarray,
    oid: int,
) -> None:
    """Clear vacated source cells on `llin` before stamping warped destinations."""
    llin.op_id_grid[src_mask] = np.uint32(oid)
    llin.lineage_class[src_mask] = np.uint8(LINEAGE_EMPTY)
    llin.root_origin_xy[src_mask] = (-1, -1)
    llin.root_origin_part[src_mask] = -1
    llin.root_origin_layer[src_mask] = -1
    llin.hop_count[src_mask] = 0
    llin.revealed_by_op_id[src_mask] = 0


def _write_layer_lineage_warp(
    llin: PixelLineageLayer,
    src_lin: PixelLineageLayer,
    dst_mask: np.ndarray,
    dst_origins: np.ndarray,
    oid: int,
    lineage_code: int,
) -> None:
    """Vectorized PixelLineageLayer destination write preserving Frame-0 `root_origin_xy`/`part`/`layer`."""
    if not dst_mask.any():
        return
    oid_u32 = np.uint32(oid)
    dys, dxs = np.nonzero(dst_mask)
    oxs = dst_origins[dys, dxs, 0]
    oys = dst_origins[dys, dxs, 1]
    valid_o = (oxs >= 0) & (oxs < src_lin.width) & (oys >= 0) & (oys < src_lin.height)

    llin.op_id_grid[dys, dxs] = oid_u32
    llin.lineage_class[dys, dxs] = np.uint8(lineage_code)
    llin.revealed_by_op_id[dys, dxs] = 0
    if valid_o.any():
        v_dy, v_dx = dys[valid_o], dxs[valid_o]
        v_oy, v_ox = oys[valid_o], oxs[valid_o]
        llin.root_origin_xy[v_dy, v_dx] = src_lin.root_origin_xy[v_oy, v_ox]
        llin.root_origin_part[v_dy, v_dx] = src_lin.root_origin_part[v_oy, v_ox]
        llin.root_origin_layer[v_dy, v_dx] = src_lin.root_origin_layer[v_oy, v_ox]
        llin.hop_count[v_dy, v_dx] = src_lin.hop_count[v_oy, v_ox]
    if (~valid_o).any():
        inv_dy, inv_dx = dys[~valid_o], dxs[~valid_o]
        llin.root_origin_xy[inv_dy, inv_dx] = (-1, -1)
        llin.root_origin_part[inv_dy, inv_dx] = -1
        llin.root_origin_layer[inv_dy, inv_dx] = -1
        llin.hop_count[inv_dy, inv_dx] = 0


def evaluate_mode_m_frame(
    st0: M2FrameState,
    prev_st: Optional[M2FrameState],
    lspec: LayersSpec,
    bp: MoldFrameBlueprint,
    mold_spec: Dict[str, Any],
    *,
    op_table: Optional[Any] = None,
    hide_layers: Sequence[str] = (),
) -> M2FrameState:
    """Evaluate one Mode M frame directly from Frame-0 master `st0` with smear masks & 3D normals."""
    h, w = lspec.height, lspec.width
    anat = lspec.anatomy_spec
    palette = anat.master_grid.palette
    hidden_set = set(hide_layers)

    bounds_policy = str(mold_spec.get("bounds_policy", "clip"))
    defaults = mold_spec.get("defaults", {})
    default_alpha = float(defaults.get("mls_alpha", 1.5))
    micro_strength = float(defaults.get("micro_normal_strength", 0.35))

    new_lc: Dict[str, np.ndarray] = {}
    new_lp: Dict[str, np.ndarray] = {}
    new_ls: Dict[str, np.ndarray] = {}
    new_lprov: Dict[str, np.ndarray] = {}
    new_lorig: Dict[str, np.ndarray] = {}

    need_lineage = (op_table is not None) or (st0.layer_lineage is not None)
    new_lin: Optional[Dict[str, PixelLineageLayer]] = {} if need_lineage else None
    new_rigid = dict(st0.rigid)
    new_transforms = dict(st0.transforms)
    updated_rigid_parts: Set[str] = set()

    for l_idx, ldef in enumerate(lspec.layers):
        lid = ldef.id
        if lid in hidden_set:
            new_lc[lid] = np.full((h, w), TRANSPARENT, dtype=np.int16)
            new_lp[lid] = np.full((h, w), PART_NONE, dtype=np.int16)
            new_ls[lid] = np.full((h, w), SEG_NONE, dtype=np.int16)
            new_lprov[lid] = np.full((h, w), PROV_EMPTY, dtype=np.uint8)
            new_lorig[lid] = np.full((h, w, 2), -1, dtype=np.int32)
            if new_lin is not None:
                new_lin[lid] = PixelLineageLayer.blank(h, w)
            continue

        c0 = st0.layer_colors[lid]
        p0 = st0.layer_parts[lid]
        s0 = st0.layer_segments[lid]
        o0 = st0.layer_origin[lid]

        lc = c0.copy()
        lp = p0.copy()
        ls = s0.copy()
        lprov = st0.layer_prov[lid].copy()
        lorig = o0.copy()

        if new_lin is not None:
            src_ll = (
                st0.layer_lineage[lid]
                if (st0.layer_lineage is not None and lid in st0.layer_lineage)
                else PixelLineageLayer.init_master(c0, part_grid=p0, layer_idx=l_idx)
            )
            ll = src_ll.copy()
        else:
            src_ll = None
            ll = None

        present_pidxs = [int(v) for v in np.unique(p0[c0 >= 0]).tolist() if int(v) >= 0]
        warped_jobs: List[Tuple[int, str, Dict[str, Any], np.ndarray, Dict[str, Any], str, int]] = []

        for pidx in _topo_part_order(anat, present_pidxs):
            pname = anat.part_names[pidx]
            xf = _lookup_part_transform(bp.part_transforms, pname)
            if xf is None or _is_identity_transform(xf):
                continue

            src_mask = (p0 == pidx) & (c0 >= 0)
            if not src_mask.any():
                continue

            kind = str(xf.get("kind", "soft"))
            if kind in _RIGID_KINDS:
                piv = xf.get("rest_pivot_xy") or xf.get("pivot_xy") or (0.0, 0.0)
                tr = xf.get("translate_xy", (0.0, 0.0))
                res = rasterize_rigid_prop_3d(
                    c0, p0, s0, o0, palette,
                    part_mask=src_mask,
                    pivot_xy=(float(piv[0]), float(piv[1])),
                    yaw_deg=float(xf.get("yaw_deg", 0.0)),
                    pitch_deg=float(xf.get("pitch_deg", 0.0)),
                    roll_deg=float(xf.get("rot_deg", xf.get("roll_deg", 0.0))),
                    translate_xy=(float(tr[0]), float(tr[1])),
                    bounds_policy=bounds_policy,
                )
                op_kind = "mold:rigid_prop_3d"
                lin_code = LINEAGE_MASTER_DISPLACED
                if any(abs(float(xf.get(k, 0.0))) > 1e-3 for k in ("yaw_deg", "pitch_deg", "roll_deg", "rot_deg")):
                    new_rigid[pname] = False
                else:
                    if pname not in updated_rigid_parts:
                        dx_i, dy_i = int(round(float(tr[0]))), int(round(float(tr[1])))
                        new_transforms[pname] = new_transforms[pname].translate(dx_i, dy_i)
                        updated_rigid_parts.add(pname)
                    if res["oob_pixels"] > 0:
                        new_rigid[pname] = False
            else:
                if kind == "soft":
                    s_pts, d_pts = _expand_single_or_pair_soft_handles(xf, src_mask)
                else:
                    s_pts = np.asarray(xf.get("src_pts") or [], dtype=np.float64)
                    d_pts = np.asarray(xf.get("dst_pts") or [], dtype=np.float64)
                yaw_val = float(xf.get("yaw_deg", 0.0))
                max_depth = float(xf.get("max_depth_px", defaults.get("max_depth_px", 8.0)))
                hmap = inflate_layer_heightmap(src_mask, max_depth_px=max_depth) if abs(yaw_val) > 1e-3 else None
                res = warp_m2_layer_mls(
                    c0, p0, s0, o0, palette,
                    src_pts=s_pts,
                    dst_pts=d_pts,
                    part_mask=src_mask,
                    alpha=float(xf.get("mls_alpha", default_alpha)),
                    yaw_deg=yaw_val,
                    heightmap=hmap,
                    bounds_policy=bounds_policy,
                )
                op_kind = "mold:mode_m_warp"
                lin_code = LINEAGE_LOCAL_DEFORM
                new_rigid[pname] = False

            warped_jobs.append((pidx, pname, xf, src_mask, res, op_kind, lin_code))

        # Lift all warped parts first so overlapping warped parts never erase stationary or each other
        job_oids: List[int] = []
        for _pidx, pname, xf, src_mask, res, op_kind, _lcode in warped_jobs:
            lc[src_mask] = TRANSPARENT
            lp[src_mask] = PART_NONE
            ls[src_mask] = SEG_NONE
            lprov[src_mask] = PROV_EMPTY
            lorig[src_mask] = (-1, -1)
            oid = 0
            if op_table is not None:
                oid = op_table.record(
                    frame_id=bp.frame_id,
                    source_file="mold.json",
                    line_no=0,
                    op_kind=op_kind,
                    canonical_cmd=f"{op_kind} {pname} role={bp.role}",
                    layer=lid,
                    part=pname,
                    affected_px=int(res["mask"].sum()),
                    params={
                        "kind": str(xf.get("kind", "soft")),
                        "yaw_deg": float(xf.get("yaw_deg", 0.0)),
                        "oob_pixels": int(res["oob_pixels"]),
                    },
                )
            job_oids.append(oid)
            if ll is not None:
                _clear_layer_lineage_mask(ll, src_mask, oid)

        for (_pidx, _pname, _xf, _src_mask, res, _op_kind, lin_code), oid in zip(warped_jobs, job_oids):
            dst_m = res["mask"]
            if dst_m.any():
                lc[dst_m] = res["colors"][dst_m]
                lp[dst_m] = res["parts"][dst_m]
                ls[dst_m] = res["segments"][dst_m]
                lprov[dst_m] = PROV_DISPLACED
                lorig[dst_m] = res["origins"][dst_m]
            if ll is not None and src_ll is not None:
                _write_layer_lineage_warp(ll, src_ll, dst_m, res["origins"], oid, lin_code)

        new_lc[lid] = lc
        new_lp[lid] = lp
        new_ls[lid] = ls
        new_lprov[lid] = lprov
        new_lorig[lid] = lorig
        if new_lin is not None and ll is not None:
            new_lin[lid] = ll

    out_z = dict(bp.layer_z_override) if bp.layer_z_override else None
    stack = compute_composite_stack(new_lc, new_lp, lspec, z_override=out_z)
    grid = Grid(stack.comp_color.astype(np.int16), list(palette))
    comp_lin = (
        compute_m2_composite_lineage(
            new_lin,
            stack,
            lspec,
            f0_stack=st0.stack,
            z_override=out_z,
            ref_z_override=st0.layer_z_override,
        )
        if new_lin is not None
        else None
    )

    out_state = M2FrameState(
        layer_colors=new_lc,
        layer_parts=new_lp,
        layer_segments=new_ls,
        layer_prov=new_lprov,
        layer_origin=new_lorig,
        transforms=new_transforms,
        sigma=dict(st0.sigma),
        rigid=new_rigid,
        s_canvas=st0.s_canvas,
        grid=grid,
        stack=stack,
        base_id=st0.base_id,
        layer_lineage=new_lin,
        lineage=comp_lin,
        rotations={},
        layer_z_override=out_z,
    )

    smear_masks: Dict[str, np.ndarray] = {}
    if prev_st is not None:
        for pname, vel in bp.part_velocities_2d.items():
            if pname not in anat.part_to_idx:
                continue
            if math.hypot(float(vel[0]), float(vel[1])) < 2.0:
                continue
            pidx = anat.part_to_idx[pname]
            pm = _part_union_mask(prev_st, pidx, hidden_set)
            cm = _part_union_mask(out_state, pidx, hidden_set)
            smear = compute_swept_smear_mask(pm, cm, vel)
            if smear.any():
                smear_masks[pname] = smear
    bp.smear_masks = smear_masks
    bp.analytic_normals = synthesize_mold_normals(out_state, lspec, bp, micro_strength=micro_strength)
    return out_state
