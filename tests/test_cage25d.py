"""Task 2 TDD tests — Mode M vectorized MLS soft warp, EDT inflation, 3D prop rasterizer, smear hull, and mold normals."""
from __future__ import annotations

import json
import math
import statistics
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pytest

from pixelsmith.anatomy import PART_NONE, PROV_BASE_STATIONARY, PROV_EMPTY, connected_components_mask, load_anatomy, save_parts_grid
from pixelsmith.cage25d import (
    _fast_bounded_edt_2d,
    compute_swept_smear_mask,
    evaluate_mode_m_frame,
    inflate_layer_heightmap,
    rasterize_rigid_prop_3d,
    synthesize_mold_normals,
    warp_m2_layer_mls,
)
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.layers import SEG_NONE, init_m2_frame0, load_layers, save_segments_grid
from pixelsmith.mold import MOLD_SCHEMA, MoldError, MoldFrameBlueprint, solve_mold_kinematics, validate_mold_spec
from pixelsmith.normal_map import _bounded_edt_2d, encode_normal_rgba, verify_normal_map_parity
from pixelsmith.provenance import (
    LINEAGE_LOCAL_DEFORM,
    LINEAGE_MASTER_DISPLACED,
    LINEAGE_MASTER_RIGID,
    BuildOpTable,
)

PALETTE: List[Tuple[int, int, int]] = [
    (16, 16, 26),    # 0: dark outline (lowest luminance)
    (100, 68, 56),   # 1: mid shadow / ribs
    (195, 138, 98),  # 2: main bright fill
    (242, 224, 130), # 3: highlight / chest stripe
    (165, 200, 230), # 4: steel blade fill
]


def _enclosed_hole_count(mask: np.ndarray) -> int:
    """Count transparent pixels enclosed inside `mask` (cannot reach canvas border via 4-neighbors)."""
    h, w = mask.shape
    inv = ~np.asarray(mask, dtype=bool)
    if not inv.any():
        return 0
    seen = np.zeros((h, w), dtype=bool)
    stack: List[Tuple[int, int]] = []
    for x in range(w):
        if inv[0, x]:
            seen[0, x] = True
            stack.append((x, 0))
        if inv[h - 1, x] and not seen[h - 1, x]:
            seen[h - 1, x] = True
            stack.append((x, h - 1))
    for y in range(h):
        if inv[y, 0] and not seen[y, 0]:
            seen[y, 0] = True
            stack.append((0, y))
        if inv[y, w - 1] and not seen[y, w - 1]:
            seen[y, w - 1] = True
            stack.append((w - 1, y))
    while stack:
        cx, cy = stack.pop()
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < w and 0 <= ny < h and inv[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True
                stack.append((nx, ny))
    return int((inv & (~seen)).sum())


def _make_torso_arrays(h: int = 64, w: int = 64, x0: int = 18, x1: int = 46, y0: int = 12, y1: int = 52):
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), PART_NONE, dtype=np.int16)
    s = np.full((h, w), SEG_NONE, dtype=np.int16)
    orig = np.full((h, w, 2), -1, dtype=np.int32)

    c[y0:y1, x0:x1] = 2
    # 1px dark outline
    c[y0, x0:x1] = 0
    c[y1 - 1, x0:x1] = 0
    c[y0:y1, x0] = 0
    c[y0:y1, x1 - 1] = 0
    # Interior shaded ribs + center chest stripe
    for ry in range(y0 + 5, y1 - 5, 6):
        c[ry, x0 + 4 : x1 - 4] = 1
    cx = (x0 + x1) // 2
    c[y0 + 3 : y1 - 3, cx - 1 : cx + 1] = 3

    mask = c >= 0
    p[mask] = 0
    s[mask] = 0
    ys, xs = np.nonzero(mask)
    orig[ys, xs, 0] = xs.astype(np.int32)
    orig[ys, xs, 1] = ys.astype(np.int32)
    return c, p, s, orig, mask


def _bend_handles_20deg() -> Tuple[np.ndarray, np.ndarray]:
    # 3-point spine + perpendicular flank handles (like _build_spine_control_handles)
    r0 = (32.0, 50.0)
    r1 = (32.0, 32.0)
    r2 = (32.0, 14.0)
    src = [
        [r0[0], r0[1]], [r1[0], r1[1]], [r2[0], r2[1]],
        [r0[0] - 8.0, r0[1]], [r0[0] + 8.0, r0[1]],
        [r1[0] - 8.0, r1[1]], [r1[0] + 8.0, r1[1]],
        [r2[0] - 8.0, r2[1]], [r2[0] + 8.0, r2[1]],
    ]
    ang = math.radians(20.0)
    ca, sa = math.cos(ang), math.sin(ang)
    p2 = (r1[0] + sa * 18.0, r1[1] - ca * 18.0)
    ang_mid = math.radians(10.0)
    cm, sm = math.cos(ang_mid), math.sin(ang_mid)
    dst = [
        [r0[0], r0[1]], [r1[0] + 1.5, r1[1]], [p2[0], p2[1]],
        [r0[0] - 8.0, r0[1]], [r0[0] + 8.0, r0[1]],
        [r1[0] + 1.5 - 8.0 * cm, r1[1] - 8.0 * sm], [r1[0] + 1.5 + 8.0 * cm, r1[1] + 8.0 * sm],
        [p2[0] - 8.0 * ca, p2[1] - 8.0 * sa], [p2[0] + 8.0 * ca, p2[1] + 8.0 * sa],
    ]
    return np.asarray(src, dtype=np.float64), np.asarray(dst, dtype=np.float64)


def test_mls_warp_bends_torso_preserves_palette_no_holes_and_regularizes_collinear_handles():
    c, p, s, orig, mask = _make_torso_arrays()
    src_pts, dst_pts = _bend_handles_20deg()

    res = warp_m2_layer_mls(
        c, p, s, orig, PALETTE,
        src_pts=src_pts, dst_pts=dst_pts, part_mask=mask, alpha=1.5, bounds_policy="clip",
    )
    assert set(res.keys()) >= {"colors", "parts", "segments", "origins", "mask", "oob_pixels"}
    c_out = res["colors"]
    p_out = res["parts"]
    s_out = res["segments"]
    orig_out = res["origins"]
    m_out = res["mask"]

    assert c_out.shape == (64, 64) and c_out.dtype == np.int16
    assert m_out.dtype == bool and bool((m_out == (c_out >= 0)).all())
    assert int(res["oob_pixels"]) == 0
    assert int(m_out.sum()) > 500
    assert not np.array_equal(m_out, mask)  # actually deformed

    # 0 off-palette pixels
    used = {int(v) for v in np.unique(c_out[m_out]).tolist()}
    assert used <= {0, 1, 2, 3}

    # 0 enclosed interior pinholes
    assert _enclosed_hole_count(m_out) == 0

    # Exact root_origin_xy tracking back to Frame-0 source cells
    oys, oxs = np.nonzero(m_out)
    rox = orig_out[oys, oxs, 0]
    roy = orig_out[oys, oxs, 1]
    assert bool(((rox >= 0) & (rox < 64) & (roy >= 0) & (roy < 64)).all())
    assert bool((c[roy, rox] == c_out[oys, oxs]).all())
    assert bool((p[roy, rox] == p_out[oys, oxs]).all())
    assert bool((s[roy, rox] == s_out[oys, oxs]).all())

    # Strong vertical squash compression (0.65x) still preserves 1px dark outline (color 0)
    sq_src = np.array([[22.0, 50.0], [42.0, 50.0], [22.0, 14.0], [42.0, 14.0]], dtype=np.float64)
    sq_dst = np.array([[18.0, 50.0], [46.0, 50.0], [18.0, 50.0 - 0.65 * 36.0], [46.0, 50.0 - 0.65 * 36.0]], dtype=np.float64)
    res_sq = warp_m2_layer_mls(c, p, s, orig, PALETTE, src_pts=sq_src, dst_pts=sq_dst, part_mask=mask, bounds_policy="clip")
    assert _enclosed_hole_count(res_sq["mask"]) == 0
    assert int((res_sq["colors"] == 0).sum()) >= 50
    top_y = int(np.nonzero(res_sq["mask"])[0].min())
    bot_y = int(np.nonzero(res_sq["mask"])[0].max())
    assert int((res_sq["colors"][top_y] == 0).sum()) >= 10
    assert int((res_sq["colors"][bot_y] == 0).sum()) >= 10

    # Degenerate & collinear handle regularization (Review Focus #1: zero NaN/Inf, zero axis collapse)
    # 0-handle -> identity
    res_0 = warp_m2_layer_mls(
        c, p, s, orig, PALETTE,
        src_pts=np.zeros((0, 2)), dst_pts=np.zeros((0, 2)), part_mask=mask,
    )
    assert np.array_equal(res_0["colors"], c)

    # 1-handle -> pure translation
    res_1 = warp_m2_layer_mls(
        c, p, s, orig, PALETTE,
        src_pts=np.array([[32.0, 32.0]]), dst_pts=np.array([[36.0, 30.0]]), part_mask=mask,
    )
    assert int(res_1["mask"].sum()) == int(mask.sum())
    assert bool(res_1["mask"][10:50, 22:50].all())

    # 2-handle -> similarity/rigid 90 deg rotation
    res_2 = warp_m2_layer_mls(
        c, p, s, orig, PALETTE,
        src_pts=np.array([[32.0, 20.0], [32.0, 44.0]]),
        dst_pts=np.array([[44.0, 32.0], [20.0, 32.0]]),
        part_mask=mask,
    )
    assert int(res_2["mask"].sum()) > 500
    assert _enclosed_hole_count(res_2["mask"]) == 0

    # >= 3 strictly collinear handles (identity, rotated, AND fully coincident)
    col_src = np.array([[20.0, 32.0], [32.0, 32.0], [44.0, 32.0]], dtype=np.float64)
    col_rot = np.array([[32.0, 20.0], [32.0, 32.0], [32.0, 44.0]], dtype=np.float64)
    col_same = np.array([[32.0, 32.0], [32.0, 32.0], [32.0, 32.0]], dtype=np.float64)
    for d_pts in (col_src, col_rot, col_same):
        rc_res = warp_m2_layer_mls(c, p, s, orig, PALETTE, src_pts=col_src, dst_pts=d_pts, part_mask=mask)
        assert int(rc_res["mask"].sum()) > 500
        assert _enclosed_hole_count(rc_res["mask"]) == 0

    # Bounds policy enforcement: pushing off canvas raises MoldError("mold-out-of-bounds") on error, clips on clip
    oob_src = np.array([[32.0, 32.0]])
    oob_dst = np.array([[62.0, 32.0]])
    with pytest.raises(MoldError) as exc_oob:
        warp_m2_layer_mls(c, p, s, orig, PALETTE, src_pts=oob_src, dst_pts=oob_dst, part_mask=mask, bounds_policy="error")
    assert exc_oob.value.code == "mold-out-of-bounds"

    res_clip = warp_m2_layer_mls(c, p, s, orig, PALETTE, src_pts=oob_src, dst_pts=oob_dst, part_mask=mask, bounds_policy="clip")
    assert int(res_clip["oob_pixels"]) > 0
    assert res_clip["mask"].any()


def test_cylinder_yaw_uv_shift_slides_interior_landmarks_without_erasing_outline():
    rng = np.random.default_rng(42)
    rand_mask = rng.random((33, 37)) > 0.3
    assert np.array_equal(_fast_bounded_edt_2d(rand_mask, 8), _bounded_edt_2d(rand_mask, 8))

    c, p, s, orig, mask = _make_torso_arrays(h=64, w=64, x0=20, x1=44, y0=14, y1=50)
    hmap = inflate_layer_heightmap(mask, max_depth_px=8.0)
    assert hmap.shape == (64, 64) and hmap.dtype == np.float32
    assert bool((hmap[~mask] == 0.0).all())
    assert bool((hmap[mask] > 0.0).all())
    assert float(hmap.max()) == pytest.approx(8.0, abs=0.1)

    ident = np.array([[24.0, 20.0], [40.0, 20.0], [24.0, 44.0], [40.0, 44.0]], dtype=np.float64)
    res_0 = warp_m2_layer_mls(c, p, s, orig, PALETTE, src_pts=ident, dst_pts=ident, part_mask=mask, yaw_deg=0.0, heightmap=hmap)
    res_pos = warp_m2_layer_mls(c, p, s, orig, PALETTE, src_pts=ident, dst_pts=ident, part_mask=mask, yaw_deg=25.0, heightmap=hmap)
    res_neg = warp_m2_layer_mls(c, p, s, orig, PALETTE, src_pts=ident, dst_pts=ident, part_mask=mask, yaw_deg=-25.0, heightmap=hmap)

    def _stripe_mean_x(colors: np.ndarray) -> float:
        ys, xs = np.nonzero(colors == 3)
        assert len(xs) >= 10
        return float(xs.mean())

    x_0 = _stripe_mean_x(res_0["colors"])
    x_pos = _stripe_mean_x(res_pos["colors"])
    x_neg = _stripe_mean_x(res_neg["colors"])

    # +yaw (mold.py R_y convention: front +Z rotates toward -X) shifts stripe left by >= 2px; -yaw shifts right by >= 2px
    assert x_pos <= x_0 - 2.0
    assert x_neg >= x_0 + 2.0

    # Silhouette stays 1 connected component and outer 1px dark outline stays intact
    for res_y in (res_pos, res_neg):
        assert len(connected_components_mask(res_y["mask"], 8)) == 1
        assert _enclosed_hole_count(res_y["mask"]) == 0
        # Top, bottom, left, right border rows/cols retain dark outline color 0
        assert bool((res_y["colors"][14, 20:44] == 0).all())
        assert bool((res_y["colors"][49, 20:44] == 0).all())
        assert bool((res_y["colors"][14:50, 20] == 0).all())
        assert bool((res_y["colors"][14:50, 43] == 0).all())


def test_rigid_prop_3d_preserves_length_on_roll_and_foreshortens_on_yaw():
    h, w = 64, 64
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), PART_NONE, dtype=np.int16)
    s = np.full((h, w), SEG_NONE, dtype=np.int16)
    orig = np.full((h, w, 2), -1, dtype=np.int32)

    # 20px horizontal sword: x in [20..39], y in [30..33]
    c[30:34, 20:40] = 4
    c[30, 20:40] = 0
    c[33, 20:40] = 0
    c[30:34, 20] = 0
    c[30:34, 39] = 0
    mask = c >= 0
    p[mask] = 1
    s[mask] = 2
    ys, xs = np.nonzero(mask)
    orig[ys, xs, 0] = xs.astype(np.int32)
    orig[ys, xs, 1] = ys.astype(np.int32)
    pivot_xy = (20.0, 31.5)

    # Pure 45 deg in-plane roll preserves 20px length within +/- 1.5px (< 8%)
    res_roll = rasterize_rigid_prop_3d(
        c, p, s, orig, PALETTE,
        part_mask=mask, pivot_xy=pivot_xy,
        yaw_deg=0.0, pitch_deg=0.0, roll_deg=45.0, translate_xy=(0.0, 0.0),
    )
    rys, rxs = np.nonzero(res_roll["mask"])
    assert len(rys) > 30
    ang = math.radians(45.0)
    proj = (rxs - pivot_xy[0]) * math.cos(ang) + (rys - pivot_xy[1]) * math.sin(ang)
    roll_len = float(proj.max() - proj.min()) + 1.0
    assert abs(roll_len - 20.0) <= 1.5
    assert {int(v) for v in np.unique(res_roll["colors"][res_roll["mask"]]).tolist()} <= {0, 4}
    assert bool((c[res_roll["origins"][rys, rxs, 1], res_roll["origins"][rys, rxs, 0]] == res_roll["colors"][rys, rxs]).all())

    # 60 deg yaw foreshortens 20px sword to ~10px (+/- 1.5px) and translates cleanly
    res_yaw = rasterize_rigid_prop_3d(
        c, p, s, orig, PALETTE,
        part_mask=mask, pivot_xy=pivot_xy,
        yaw_deg=60.0, pitch_deg=0.0, roll_deg=0.0, translate_xy=(4.0, -3.0),
    )
    yys, yxs = np.nonzero(res_yaw["mask"])
    yaw_len = float(yxs.max() - yxs.min()) + 1.0
    assert abs(yaw_len - 10.0) <= 1.5
    assert int((res_yaw["colors"] == 0).sum()) >= 12  # dark outline survives 0.5x foreshortening
    assert {int(v) for v in np.unique(res_yaw["colors"][res_yaw["mask"]]).tolist()} <= {0, 4}
    assert float(yxs.min()) == pytest.approx(24.0, abs=1.0)
    assert float(yys.mean()) == pytest.approx(28.5, abs=1.0)

    # Pitch 60 deg on a 20px vertical staff foreshortens Y span to ~10px (+/- 1.5px)
    cv = np.full((h, w), TRANSPARENT, dtype=np.int16)
    pv = np.full((h, w), PART_NONE, dtype=np.int16)
    sv = np.full((h, w), SEG_NONE, dtype=np.int16)
    ov = np.full((h, w, 2), -1, dtype=np.int32)
    cv[20:40, 30:34] = 4
    cv[20, 30:34] = 0
    cv[39, 30:34] = 0
    cv[20:40, 30] = 0
    cv[20:40, 33] = 0
    mv = cv >= 0
    pv[mv] = 1
    sv[mv] = 2
    vys, vxs = np.nonzero(mv)
    ov[vys, vxs, 0] = vxs.astype(np.int32)
    ov[vys, vxs, 1] = vys.astype(np.int32)
    res_pitch = rasterize_rigid_prop_3d(
        cv, pv, sv, ov, PALETTE,
        part_mask=mv, pivot_xy=(31.5, 20.0),
        yaw_deg=0.0, pitch_deg=60.0, roll_deg=0.0, translate_xy=(0.0, 0.0),
    )
    pys, _pxs = np.nonzero(res_pitch["mask"])
    pitch_len = float(pys.max() - pys.min()) + 1.0
    assert abs(pitch_len - 10.0) <= 1.5

    # bounds_policy="error" vs "clip"
    with pytest.raises(MoldError) as exc_oob:
        rasterize_rigid_prop_3d(
            c, p, s, orig, PALETTE,
            part_mask=mask, pivot_xy=pivot_xy,
            yaw_deg=60.0, pitch_deg=0.0, roll_deg=0.0, translate_xy=(40.0, 0.0),
            bounds_policy="error",
        )
    assert exc_oob.value.code == "mold-out-of-bounds"
    res_yclip = rasterize_rigid_prop_3d(
        c, p, s, orig, PALETTE,
        part_mask=mask, pivot_xy=pivot_xy,
        yaw_deg=60.0, pitch_deg=0.0, roll_deg=0.0, translate_xy=(40.0, 0.0),
        bounds_policy="clip",
    )
    assert int(res_yclip["oob_pixels"]) > 0


def test_swept_smear_mask_bridges_fast_limb_gap_and_is_empty_when_static():
    h, w = 64, 64
    prev_m = np.zeros((h, w), dtype=bool)
    curr_m = np.zeros((h, w), dtype=bool)
    prev_m[20:36, 14:16] = True
    curr_m[20:36, 28:30] = True  # 14px centroid jump with 12px empty gap

    swept = compute_swept_smear_mask(prev_m, curr_m, (14.0, 0.0), steps=8)
    assert swept.shape == (h, w) and swept.dtype == bool
    assert bool((swept & prev_m).sum() == prev_m.sum())
    assert bool((swept & curr_m).sum() == curr_m.sum())
    assert bool(swept[24:32, 16:28].all())  # bridges intermediate gap continuously
    assert len(connected_components_mask(swept, 8)) == 1

    # Static / sub-2px velocity produces empty mask
    near_m = np.zeros((h, w), dtype=bool)
    near_m[20:36, 15:17] = True
    static_smear = compute_swept_smear_mask(prev_m, near_m, (1.0, 0.0))
    assert not static_smear.any()
    assert not compute_swept_smear_mask(np.zeros((h, w), dtype=bool), curr_m, (10.0, 0.0)).any()


def _build_128_rig_fixture(tmp_path: Path):
    h, w = 128, 128
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), PART_NONE, dtype=np.int16)
    s = np.full((h, w), SEG_NONE, dtype=np.int16)

    # Parts: 0=torso, 1=head, 2=front_arm, 3=sword
    # Torso: x in [50..78], y in [58..104] (28x46 = 1288px)
    c[58:104, 50:78] = 2
    c[58, 50:78] = 0
    c[103, 50:78] = 0
    c[58:104, 50] = 0
    c[58:104, 77] = 0
    c[66:96, 63:65] = 3
    p[58:104, 50:78] = 0
    s[58:104, 50:78] = 0

    # Head: x in [55..73], y in [40..58] (rigged rigid on spine:chest)
    c[40:58, 55:73] = 2
    c[40, 55:73] = 0
    c[57, 55:73] = 0
    c[40:58, 55] = 0
    c[40:58, 72] = 0
    p[40:58, 55:73] = 1
    s[40:58, 55:73] = 1

    # Stationary anchor block: x in [56..72], y in [108..116] (not in rig.bones -> stays stationary)
    c[108:116, 56:72] = 1
    c[108, 56:72] = 0
    c[115, 56:72] = 0
    p[108:116, 56:72] = 4
    s[108:116, 56:72] = 4

    # Front arm: x in [74..92], y in [64..70]
    c[64:70, 74:92] = 1
    p[64:70, 74:92] = 2
    s[64:70, 74:92] = 2

    # Sword (22px long): x in [90..112], y in [62..66] on fg_weapon layer
    c_fg = np.full((h, w), TRANSPARENT, dtype=np.int16)
    c_fg[62:66, 90:112] = 4
    c_fg[62, 90:112] = 0
    c_fg[65, 90:112] = 0
    c_fg[62:66, 90] = 0
    c_fg[62:66, 111] = 0

    # Combined master has fg_weapon painted over body
    c_master = c.copy()
    p_master = p.copy()
    s_master = s.copy()
    fg_m = c_fg >= 0
    c_master[fg_m] = c_fg[fg_m]
    p_master[fg_m] = 3
    s_master[fg_m] = 3

    Grid(c_master, PALETTE).save(str(tmp_path / "master.pgrid"))
    part_names = ["torso", "head", "front_arm", "sword", "anchor_base"]
    save_parts_grid(str(tmp_path / "master.parts"), p_master, part_names)
    seg_names = ["seg_torso", "seg_head", "seg_front_arm", "seg_sword", "seg_anchor"]
    save_segments_grid(str(tmp_path / "master.segments"), s_master, seg_names)

    anat_json = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "groups": {},
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.35},
            "head": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.3},
            "front_arm": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.4},
            "sword": {"parent": "front_arm", "topology": "single", "connectivity": 8, "area_tolerance": 0.4},
            "anchor_base": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
        },
        "joints": {
            "j_neck": {"child": "head", "connectivity": 4, "min_contact_edges": 4},
            "j_shld": {"child": "front_arm", "connectivity": 4, "min_contact_edges": 3},
            "j_grip": {"child": "sword", "connectivity": 4, "min_contact_edges": 3},
        },
        "overlaps": [],
        "separations": [],
        "occlusions": [],
        "cavities": [],
    }
    (tmp_path / "anatomy.json").write_text(json.dumps(anat_json), encoding="utf-8")

    layers_json = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
            {"id": "fg_weapon", "name": "Weapon", "z": 30, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_head": {"part": "head", "layer": "body", "mirror_segment": None},
            "seg_front_arm": {"part": "front_arm", "layer": "body", "mirror_segment": None},
            "seg_sword": {"part": "sword", "layer": "fg_weapon", "mirror_segment": None},
            "seg_anchor": {"part": "anchor_base", "layer": "body", "mirror_segment": None},
        },
        "underpaint_contracts": [],
    }
    (tmp_path / "layers.json").write_text(json.dumps(layers_json), encoding="utf-8")

    anat = load_anatomy(str(tmp_path / "anatomy.json"), workspace_root=tmp_path)
    lspec = load_layers(str(tmp_path / "layers.json"), workspace_root=tmp_path, anatomy_spec=anat)

    mold_raw = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "bounds_policy": "clip",
        "rig": {
            "spine": {
                "pelvis_xy": [64.0, 102.0],
                "mid_xy": [64.0, 81.0],
                "chest_xy": [64.0, 60.0],
                "parts": ["torso"],
                "layer": "body",
            },
            "bones": {
                "head": {
                    "parent": "spine:chest",
                    "rest_xy": [64.0, 50.0],
                    "part": "head",
                    "layer": "body",
                    "kind": "rigid",
                },
                "front_arm": {
                    "parent": "spine:chest",
                    "rest_xy": [74.0, 67.0],
                    "tip_xy": [90.0, 67.0],
                    "part": "front_arm",
                    "layer": "body",
                    "kind": "ik_limb",
                    "upper_length": 9.0,
                    "lower_length": 8.0,
                    "bend_sign": 1,
                },
                "sword": {
                    "parent": "front_arm",
                    "rest_xy": [90.0, 64.0],
                    "length_px": 22.0,
                    "part": "sword",
                    "layer": "fg_weapon",
                    "kind": "rigid_prop",
                },
            },
            "layer_base_z": {"body": 20, "fg_weapon": 30},
            "torso_z_ref": 20,
        },
        "keyframes": {
            "f0": {"role": "neutral"},
            "f3": {
                "role": "anticipation",
                "spine": {"pelvis_pitch_deg": -8.0, "chest_pitch_deg": -12.0, "torso_yaw_deg": -20.0},
                "bones": {
                    "front_arm": {"ik_target_xy": [82.0, 56.0]},
                    "sword": {"yaw_deg": -50.0, "roll_deg": -20.0},
                },
            },
            "f6": {
                "role": "breakdown_smear",
                "squash": {"axis_deg": 90.0, "factor": 0.84, "anchor_xy": [64.0, 102.0]},
                "spine": {"pelvis_pitch_deg": -8.0, "chest_pitch_deg": 20.0, "torso_yaw_deg": 20.0},
                "bones": {
                    "front_arm": {"ik_target_xy": [94.0, 74.0]},
                    "sword": {"yaw_deg": 50.0, "roll_deg": 25.0},
                },
            },
            "f11": {"role": "recovery"},
        },
    }
    mold_spec = validate_mold_spec(mold_raw, anatomy_spec=anat, layers_spec=lspec)
    frame_ids = [f"f{k}" for k in range(12)]
    bps = solve_mold_kinematics(mold_spec, frame_ids, canvas_size=(128, 128))
    return lspec, mold_spec, bps


def test_mode_m_128x128_12frame_performance_under_100ms_per_frame(tmp_path: Path):
    lspec, mold_spec, bps = _build_128_rig_fixture(tmp_path)
    op_table = BuildOpTable("perf_128")
    st0 = init_m2_frame0(lspec, op_table=op_table)

    # Warmup once on f0, then time all 12 frames end-to-end (warp + smear + analytic normals + lineage)
    _ = evaluate_mode_m_frame(st0, None, lspec, bps[0], mold_spec, op_table=op_table)
    op_table = BuildOpTable("perf_128_timed")
    st0 = init_m2_frame0(lspec, op_table=op_table)

    frame_times_ms: List[float] = []
    states = []
    prev_st = None
    for bp in bps:
        t0 = time.perf_counter()
        cur_st = evaluate_mode_m_frame(st0, prev_st, lspec, bp, mold_spec, op_table=op_table)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        frame_times_ms.append(dt_ms)
        states.append(cur_st)
        prev_st = cur_st

    median_ms = statistics.median(frame_times_ms)
    print(f"\n[perf_128x128] median={median_ms:.2f}ms/frame max={max(frame_times_ms):.2f}ms min={min(frame_times_ms):.2f}ms")
    assert median_ms < 100.0, f"Mode M 128x128 median {median_ms:.2f}ms >= 100ms ({frame_times_ms})"

    # Verify analytic normals (+Z hemisphere unit vectors on opaque, 0 on transparent, parity clean, tilt on yaw)
    for st, bp in zip(states, bps):
        nrm = bp.analytic_normals
        assert nrm is not None and nrm.shape == (128, 128, 3) and nrm.dtype == np.float32
        op = st.grid.data >= 0
        norms = np.linalg.norm(nrm[op], axis=-1)
        assert np.allclose(norms, 1.0, atol=1e-4)
        assert bool((nrm[op, 2] > 0.0).all())
        assert bool((nrm[~op] == 0.0).all())
        diff_rgba = np.asarray(st.grid.to_image(1), dtype=np.uint8)
        norm_rgba = encode_normal_rgba(nrm, op, y_convention="opengl")
        assert verify_normal_map_parity(diff_rgba, norm_rgba) == []

    # Yawed/bent frame f6 torso normals visibly tilt vs neutral f0
    torso_m0 = states[0].layer_parts["body"] == 0
    torso_m6 = states[6].layer_parts["body"] == 0
    assert abs(float(bps[6].analytic_normals[torso_m6, 0].mean()) - float(bps[0].analytic_normals[torso_m0, 0].mean())) > 0.05

    # Fast swing smear masks populated when velocity >= 2px and empty at neutral f0
    assert not bps[0].smear_masks.get("sword", np.zeros((1, 1), dtype=bool)).any()
    assert any("sword" in bp.smear_masks and bp.smear_masks["sword"].any() for bp in bps[1:])

    # Provenance & lineage verification: zero unknown, exact root_origin_xy, stationary unrigged head untouched
    assert any(op.op_kind == "mold:mode_m_warp" for op in op_table.ops)
    assert any(op.op_kind == "mold:rigid_prop_3d" for op in op_table.ops)
    for st in (states[3], states[6]):
        assert st.lineage is not None
        assert st.lineage.unknown_opaque_count(st.grid.data >= 0) == 0
        # Torso pixels carry LINEAGE_LOCAL_DEFORM and valid Frame-0 root_origin_xy
        lin_body = st.layer_lineage["body"]
        tm = st.layer_parts["body"] == 0
        assert bool((lin_body.lineage_class[tm] == LINEAGE_LOCAL_DEFORM).all())
        rox, roy = lin_body.root_origin_xy[tm, 0], lin_body.root_origin_xy[tm, 1]
        assert bool((st0.layer_parts["body"][roy, rox] == 0).all())
        # anchor_base was not in rig.bones -> remains stationary & MASTER_RIGID
        am = st.layer_parts["body"] == 4
        assert np.array_equal(am, st0.layer_parts["body"] == 4)
        assert bool((lin_body.lineage_class[am] == LINEAGE_MASTER_RIGID).all())
        # Head was rigged kind="rigid" -> carries LINEAGE_MASTER_DISPLACED
        hm = st.layer_parts["body"] == 1
        assert hm.any()
        assert bool((lin_body.lineage_class[hm] == LINEAGE_MASTER_DISPLACED).all())
        # Sword carries LINEAGE_MASTER_DISPLACED and valid Frame-0 root_origin_xy
        lin_fg = st.layer_lineage["fg_weapon"]
        sm = st.layer_parts["fg_weapon"] == 3
        assert sm.any()
        assert bool((lin_fg.lineage_class[sm] == LINEAGE_MASTER_DISPLACED).all())
        srox, sroy = lin_fg.root_origin_xy[sm, 0], lin_fg.root_origin_xy[sm, 1]
        assert bool((st0.layer_parts["fg_weapon"][sroy, srox] == 3).all())

    # hide_layers leaves hidden layer completely empty for --hide-layer replay parity
    st_hidden = evaluate_mode_m_frame(st0, None, lspec, bps[6], mold_spec, hide_layers=("fg_weapon",))
    assert bool((st_hidden.layer_colors["fg_weapon"] == TRANSPARENT).all())
    assert bool((st_hidden.layer_parts["fg_weapon"] == PART_NONE).all())
    assert bool((st_hidden.layer_segments["fg_weapon"] == SEG_NONE).all())
    assert bool((st_hidden.layer_prov["fg_weapon"] == PROV_EMPTY).all())
    assert bool((st_hidden.layer_origin["fg_weapon"] == -1).all())


def test_multilayer_rigid_prop_translation_does_not_compound_affine_per_layer(tmp_path: Path):
    """Issue #6: a rigid_prop spanning 2 layers translated by (3, -2) yields tx==3, ty==-2 (not 6, -4)."""
    h, w = 24, 24
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), PART_NONE, dtype=np.int16)
    s = np.full((h, w), SEG_NONE, dtype=np.int16)

    # Layer 0 (bg_hilt): hilt pixels of sword (part 1) at (6..8, 10..12)
    # Layer 1 (fg_blade): blade pixels of sword (part 1) at (9..14, 10..12)
    # Master combines both (plus torso part 0 at (2..5, 8..16))
    c[8:16, 2:6] = 2
    p[8:16, 2:6] = 0
    s[8:16, 2:6] = 0
    c[10:13, 6:9] = 1
    p[10:13, 6:9] = 1
    s[10:13, 6:9] = 1
    c[10:13, 9:15] = 4
    p[10:13, 9:15] = 1
    s[10:13, 9:15] = 2

    ws = tmp_path / "ws_multilayer_prop"
    ws.mkdir(parents=True)
    (ws / ".git").mkdir()
    Grid(c, PALETTE).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "sword"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_hilt", "seg_blade"])
    (ws / "anatomy.json").write_text(
        json.dumps({
            "schema": "pixelsmith-anatomy/1",
            "master": "master.pgrid",
            "parts_grid": "master.parts",
            "handedness": "character",
            "parts": {
                "torso": {"parent": None, "topology": "single", "connectivity": 8},
                "sword": {"parent": "torso", "topology": "single", "connectivity": 8},
            },
            "joints": {"j_sw": {"child": "sword", "connectivity": 4, "min_contact_edges": 1}},
        }),
        encoding="utf-8",
    )
    (ws / "layers.json").write_text(
        json.dumps({
            "schema": "pixelsmith-layers/1",
            "anatomy": "anatomy.json",
            "flip_x_policy": "forbidden",
            "segments_grid": "master.segments",
            "layers": [
                {"id": "bg_hilt", "name": "Hilt", "z": 10, "visible": True, "opacity": 255},
                {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
                {"id": "fg_blade", "name": "Blade", "z": 30, "visible": True, "opacity": 255},
            ],
            "segments": {
                "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
                "seg_hilt": {"part": "sword", "layer": "bg_hilt", "mirror_segment": None},
                "seg_blade": {"part": "sword", "layer": "fg_blade", "mirror_segment": None},
            },
        }),
        encoding="utf-8",
    )
    anat = load_anatomy(str(ws / "anatomy.json"), workspace_root=ws)
    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws, anatomy_spec=anat)
    mold_spec = validate_mold_spec(
        {
            "schema": MOLD_SCHEMA,
            "mode": "master_cage25d",
            "rig": {
                "bones": {
                    "sword": {
                        "rest_xy": [6.0, 11.0],
                        "length_px": 9.0,
                        "part": "sword",
                        "layer": "fg_blade",
                        "kind": "rigid_prop",
                    }
                }
            },
            "keyframes": {
                "f0": {"role": "neutral"},
                "f1": {"bones": {"sword": {"dx": 3.0, "dy": -2.0}}},
            },
        },
        anatomy_spec=anat,
        layers_spec=lspec,
    )
    bps = solve_mold_kinematics(mold_spec, ["f0", "f1"], canvas_size=(24, 24))
    st0 = init_m2_frame0(lspec)
    st1 = evaluate_mode_m_frame(st0, st0, lspec, bps[1], mold_spec)
    assert st1.transforms["sword"].tx == 3
    assert st1.transforms["sword"].ty == -2
    assert st1.rigid["sword"] is True


def test_synthesize_mold_normals_excludes_vfx_segments_from_part_dome_mask(tmp_path: Path):
    """Minor #5: ephemeral VFX segment pixels on a non-VFX part layer do not distort part dome normals."""
    h, w = 24, 24
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), PART_NONE, dtype=np.int16)
    s = np.full((h, w), SEG_NONE, dtype=np.int16)
    c[8:16, 8:16] = 2
    p[8:16, 8:16] = 0
    s[8:16, 8:16] = 0
    c[20, 20] = 3
    p[20, 20] = 1
    s[20, 20] = 1

    ws = tmp_path / "ws_vfx_norm"
    ws.mkdir(parents=True)
    (ws / ".git").mkdir()
    Grid(c, PALETTE).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "vfx"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_vfx"])
    (ws / "anatomy.json").write_text(
        json.dumps({
            "schema": "pixelsmith-anatomy/1",
            "master": "master.pgrid",
            "parts_grid": "master.parts",
            "handedness": "character",
            "parts": {
                "torso": {"parent": None, "topology": "single", "connectivity": 8},
                "vfx": {"parent": None, "topology": "single", "connectivity": 8, "ephemeral_vfx": True},
            },
            "joints": {},
        }),
        encoding="utf-8",
    )
    (ws / "layers.json").write_text(
        json.dumps({
            "schema": "pixelsmith-layers/1",
            "anatomy": "anatomy.json",
            "flip_x_policy": "forbidden",
            "segments_grid": "master.segments",
            "layers": [
                {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
                {"id": "vfx_fx", "name": "VFX", "z": 30, "visible": True, "opacity": 255},
            ],
            "segments": {
                "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
                "seg_vfx": {"part": "vfx", "layer": "vfx_fx", "mirror_segment": None, "ephemeral_vfx": True},
            },
        }),
        encoding="utf-8",
    )
    anat = load_anatomy(str(ws / "anatomy.json"), workspace_root=ws)
    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws, anatomy_spec=anat)
    st = init_m2_frame0(lspec)
    # Stamp an ephemeral VFX segment smear onto layer 'body' tagged to part 0 adjacent to torso
    st.layer_colors["body"][8:16, 16:20] = 3
    st.layer_parts["body"][8:16, 16:20] = 0
    st.layer_segments["body"][8:16, 16:20] = lspec.segments["seg_vfx"].index
    st.recompute_composite(lspec)
    bp = MoldFrameBlueprint(
        frame_id="f0",
        role="neutral",
        landmarks_2d={},
        landmarks_3d={},
        spine_curve_2d=[],
        spine_flex_deg=0.0,
        layer_z_override={},
        part_transforms={},
        part_velocities_2d={},
        smear_masks={},
        analytic_normals=None,
    )
    n_with_vfx = synthesize_mold_normals(st, lspec, bp)
    # Remove VFX pixels and synthesize again; non-VFX torso normals must match identically
    st_clean = init_m2_frame0(lspec)
    st_clean.layer_colors["body"][8:16, 16:20] = TRANSPARENT
    st_clean.layer_parts["body"][8:16, 16:20] = PART_NONE
    st_clean.layer_segments["body"][8:16, 16:20] = SEG_NONE
    st_clean.recompute_composite(lspec)
    n_clean = synthesize_mold_normals(st_clean, lspec, bp)
    np.testing.assert_allclose(n_with_vfx[8:16, 8:16], n_clean[8:16, 8:16], atol=1e-5)
    assert bool((n_with_vfx[8:16, 16:20] == (0.0, 0.0, 1.0)).all())
