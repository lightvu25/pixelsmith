"""Tests for Task 3A: Scale3x contour-preserving method='rotsprite' rotation and patch syntax."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import PatchError, apply_m1_patch, init_m1_frame0, load_anatomy, save_parts_grid
from pixelsmith.grid import Grid
from pixelsmith.layers import apply_m2_patch, init_m2_frame0, load_layers, save_segments_grid
from pixelsmith.palette import load_palette
from pixelsmith.rotate import (
    ROTATE_METHODS,
    parse_rotate_cmd_suffix,
    rotate_indexed_mask_with_map,
)


def _count_8conn_components(mask: np.ndarray) -> int:
    h, w = mask.shape
    vis = np.zeros_like(mask, dtype=bool)
    n_cc = 0
    for r0, c0 in zip(*np.nonzero(mask)):
        if vis[r0, c0]:
            continue
        n_cc += 1
        st = [(int(r0), int(c0))]
        vis[r0, c0] = True
        while st:
            cr, cc = st.pop()
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    nr, nc = cr + dr, cc + dc
                    if 0 <= nr < h and 0 <= nc < w and mask[nr, nc] and not vis[nr, nc]:
                        vis[nr, nc] = True
                        st.append((nr, nc))
    return n_cc


def test_rotsprite_preserves_diagonal_contour_and_returns_valid_dst_to_src():
    assert ROTATE_METHODS == ("supersample", "rotsprite")
    pal = load_palette("sweetie16")
    # Build a crisp 1px-outlined diagonal blade (16x16 canvas)
    h, w = 24, 24
    c = np.full((h, w), -1, dtype=np.int16)
    dark = 0
    bright = 12
    # 3px-wide blade with 1px dark outline and 1px bright core along horizontal axis
    c[10:13, 6:19] = dark
    c[11, 7:18] = bright
    m = c >= 0

    out_c, out_m, dst_to_src = rotate_indexed_mask_with_map(
        c, m, pal, angle_deg=33.0, pivot_xy=(6.0, 11.0), method="rotsprite"
    )
    assert out_m.any()
    assert _count_8conn_components(out_m) == 1, "rotated blade fragmented into disconnected pieces!"
    assert int((out_c == bright).sum()) >= 6, "bright inner blade core disappeared under rotsprite!"
    assert len(dst_to_src) == int(out_m.sum())
    for (dx, dy), (sx, sy) in dst_to_src.items():
        assert bool(out_m[dy, dx])
        assert bool(m[sy, sx])

    with pytest.raises(ValueError, match="method"):
        rotate_indexed_mask_with_map(c, m, pal, angle_deg=15.0, pivot_xy=(6.0, 11.0), method="bilinear")


def test_rotate_cmd_suffix_method_positive_negative_and_5tuple_compat(tmp_path: Path):
    # Backward-compatible 5-tuple return by default
    res5 = parse_rotate_cmd_suffix("around 8,8 --over", lineno=1, allow_children_flags=True)
    assert len(res5) == 5

    # include_method=True returns 6-tuple with default "supersample" or explicit "rotsprite"
    res6_def = parse_rotate_cmd_suffix("around 8,8", lineno=1, allow_children_flags=True, include_method=True)
    assert len(res6_def) == 6 and res6_def[5] == "supersample"

    res6_rs = parse_rotate_cmd_suffix(
        "around 8,8 method rotsprite --over", lineno=2, allow_children_flags=True, include_method=True
    )
    assert res6_rs[5] == "rotsprite" and res6_rs[3] is True

    # Invalid method or duplicate method fails closed with PatchError
    with pytest.raises(PatchError) as ei:
        parse_rotate_cmd_suffix("method bilinear", lineno=3, allow_children_flags=True, include_method=True)
    assert ei.value.code == "invalid-patch-syntax"

    with pytest.raises(PatchError) as ei2:
        parse_rotate_cmd_suffix("method rotsprite method supersample", lineno=4, allow_children_flags=True, include_method=True)
    assert ei2.value.code == "invalid-patch-syntax"

    # End-to-end M1 & M2 patch execution with `method rotsprite`
    ws = tmp_path / "ws_rs"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")
    c = np.full((24, 24), -1, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    c[8:16, 4:10] = 2
    p[8:16, 4:10] = 0
    s[8:16, 4:10] = 0
    c[10:13, 10:19] = 0
    c[11, 11:18] = 12
    p[10:13, 10:19] = 1
    s[10:13, 10:19] = 1
    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "arm"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_arm"])
    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "arm": {"parent": "torso", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
        },
        "joints": {"j_arm": {"child": "arm", "connectivity": 8, "min_contact_edges": 1}},
    }), encoding="utf-8")
    (ws / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_arm": {"part": "arm", "layer": "body", "mirror_segment": None},
        },
    }), encoding="utf-8")

    anat = load_anatomy(str(ws / "anatomy.json"), workspace_root=ws)
    st0_m1 = init_m1_frame0(anat)
    m1_res = apply_m1_patch(
        st0_m1,
        "rotate_part arm by -35 around 10,11 method rotsprite --over\n",
        anat,
        {"f0": st0_m1},
        "f1",
    )
    assert (m1_res.state.part_grid == 1).any()
    assert int((m1_res.state.grid.data == 12).sum()) >= 5

    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws)
    st0_m2 = init_m2_frame0(lspec)
    m2_res = apply_m2_patch(
        st0_m2,
        "rotate_part arm by -35 around 10,11 method rotsprite --over\n",
        lspec,
        "f1",
        f0_state=st0_m2,
    )
    assert (m2_res.state.layer_parts["body"] == 1).any()
    assert int((m2_res.state.layer_colors["body"] == 12).sum()) >= 5

    m2_seg = apply_m2_patch(
        st0_m2,
        "rotate_segment seg_arm by 35 around 10,11 method rotsprite --over\n",
        lspec,
        "f2",
        f0_state=st0_m2,
    )
    assert (m2_seg.state.layer_segments["body"] == 1).any()


def test_rotsprite_despeckles_newly_aliased_1px_orphans_while_preserving_source_1px_glint():
    from pixelsmith.qa import _orphan_mask_8conn

    pal = load_palette("sweetie16")
    # Curved multi-tone shaded disk with stepped bevel + 2x2 clusters (0 source 1px orphans!)
    yy, xx = np.mgrid[0:48, 0:48]
    r2 = (xx - 24.0) ** 2 + (yy - 24.0) ** 2
    c = np.full((48, 48), -1, dtype=np.int16)
    inside = r2 <= 13.0 ** 2
    ndotl = ((xx - 24.0) * -0.6 + (yy - 24.0) * -0.8) / 13.0
    c[inside] = np.where(ndotl[inside] > 0.45, 5, np.where(ndotl[inside] > 0.0, 4, np.where(ndotl[inside] > -0.45, 3, 2)))
    # Add diagonal stripe + 2x2 armor plates
    c[(inside) & (((xx + yy) // 3) % 3 == 0)] = 6
    # Clean any accidental 1px source orphans so source has strictly 0 orphans
    src_orph = _orphan_mask_8conn(c)
    c[src_orph] = 3
    assert int(_orphan_mask_8conn(c).sum()) == 0

    m = c >= 0
    for ang in (-3.5, 17.0, 29.0, -24.0):
        out_c, _, _ = rotate_indexed_mask_with_map(c, m, pal, ang, (24.0, 24.0), method="rotsprite")
        assert int(_orphan_mask_8conn(out_c).sum()) == 0, f"rotsprite at {ang} deg introduced 1px interior color orphans"

    # Intentional 1px eye glint (color 12) in source -> MUST survive rotation!
    c2 = c.copy()
    c2[24, 24] = 12
    assert bool(_orphan_mask_8conn(c2)[24, 24])
    out_c2, _, _ = rotate_indexed_mask_with_map(c2, c2 >= 0, pal, 17.0, (24.0, 24.0), method="rotsprite")
    assert int((out_c2 == 12).sum()) >= 1, "intentional 1px source glint must not be erased by rotsprite despeckle"


def test_rotsprite_closes_1px_pinhole_on_spiky_silhouette_while_preserving_intentional_source_hole():
    pal = load_palette("sweetie16")
    # Spiky notched crest with 0 interior holes in source (reproduces dorsal crest / horn V-notch!)
    c = np.full((36, 36), -1, dtype=np.int16)
    c[14:24, 10:26] = 3
    # Two sharp teeth separated by a 1px narrow concave V-notch open at the top (0 enclosed holes!)
    c[10:15, 13:16] = 4
    c[10:15, 17:20] = 4
    c[12:15, 16] = -1  # open notch
    c[13, 15] = 4
    c[13, 17] = 4
    # Add a third spiky barb
    c[10:15, 21:24] = 4

    def _count_1px_pinholes(arr: np.ndarray) -> int:
        op = arr >= 0
        if arr.shape[0] < 3 or arr.shape[1] < 3:
            return 0
        inner_empty = ~op[1:-1, 1:-1]
        surr4 = op[:-2, 1:-1] & op[2:, 1:-1] & op[1:-1, :-2] & op[1:-1, 2:]
        return int((inner_empty & surr4).sum())

    assert _count_1px_pinholes(c) == 0

    for ang in (13.0, 21.0, -17.0, -27.0, 35.0):
        out_c, _, _ = rotate_indexed_mask_with_map(c, c >= 0, pal, ang, (18.0, 18.0), method="rotsprite")
        assert _count_1px_pinholes(out_c) == 0, f"rotsprite at {ang} deg pinched notch into 1px enclosed pinhole"

    # Intentional 1px donut hole in source MUST remain open when rotating 0/90 deg!
    c_hole = np.full((24, 24), -1, dtype=np.int16)
    c_hole[8:16, 8:16] = 3
    c_hole[12, 12] = -1
    assert _count_1px_pinholes(c_hole) == 1
    out_h, _, _ = rotate_indexed_mask_with_map(c_hole, c_hole >= 0, pal, 90.0, (12.0, 12.0), method="rotsprite")
    assert _count_1px_pinholes(out_h) == 1, "intentional 1px source hole should not be filled"
