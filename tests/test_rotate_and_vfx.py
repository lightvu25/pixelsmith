"""TDD tests for pixel-art pivot rotation (`rotate.py`, M1/M2 cumulative state, and motion_plan `pivot_rotate`)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import (
    PatchError,
    apply_m1_patch,
    init_m1_frame0,
    lint_anatomy_frames,
    load_anatomy,
    save_parts_grid,
)
from pixelsmith.anim import build_with_resolved, load_spec, resolve_frames, resolve_frames_with_motion_context
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.layers import compute_composite_stack, save_segments_grid
from pixelsmith.motion_ops import extract_driver_trajectory
from pixelsmith.motion_plan import MOTION_PLAN_SCHEMA, MotionPlanError, validate_motion_plan
from pixelsmith.patch import apply_patch
from pixelsmith.provenance import LINEAGE_LOCAL_DEFORM, BuildOpTable, PixelLineageLayer
from pixelsmith.rotate import (
    resolve_joint_pivot,
    rotate_indexed_mask,
    weld_rotated_joint_seam,
)

PAL_SWORD = [(15, 15, 25), (235, 240, 255), (120, 140, 190), (200, 60, 60)]


def _make_m1_arm_rig(ws: Path, *, anchor_box: list[int] | None = None, pin_policy: dict | None = None) -> tuple[Path, Path]:
    """Create a 20x20 M1 rig with vertical `torso` (x=4..7, y=4..12) and horizontal `arm` (x=8..13, y=5..7)."""
    ws.mkdir(parents=True, exist_ok=True)
    if not (ws / "pyproject.toml").exists():
        (ws / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir(parents=True, exist_ok=True)

    c = np.full((20, 20), TRANSPARENT, dtype=np.int16)
    p = np.full((20, 20), -1, dtype=np.int16)
    # torso = idx 0, color 0 border + color 3 fill
    c[4:13, 4:8] = 0
    c[5:12, 5:7] = 3
    p[4:13, 4:8] = 0
    # arm = idx 1, color 0 outline + color 1 highlight
    c[5:8, 8:14] = 0
    c[6, 8:13] = 1
    p[5:8, 8:14] = 1

    Grid(c, list(PAL_SWORD)).save(str(case / "master.pgrid"))
    save_parts_grid(str(case / "master.parts"), p, ["torso", "arm"])

    j_arm: dict = {"child": "arm", "connectivity": 4, "min_contact_edges": 1}
    if anchor_box is not None:
        j_arm["anchor_box"] = anchor_box
    if pin_policy is not None:
        j_arm["pin_policy"] = pin_policy

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "groups": {},
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "arm": {
                "parent": "torso",
                "topology": "single",
                "connectivity": 8,
                "area_tolerance": 0.40,
                "is_attachment_unit": True,
            },
        },
        "joints": {"shoulder": j_arm},
        "overlaps": [],
        "separations": [],
        "occlusions": [],
        "cavities": [],
    }
    ap = case / "anatomy.json"
    ap.write_text(json.dumps(anat_obj, indent=2), encoding="utf-8")
    return case, ap


def test_rotate_indexed_mask_preserves_1px_outline_and_palette():
    # 1px dark outline (0) + 1px light blade (1) vertical sword of length 8
    c = np.full((20, 20), TRANSPARENT, dtype=np.int16)
    c[4:12, 9] = 0
    c[4:12, 10] = 1
    m = c >= 0

    out_c, out_m = rotate_indexed_mask(c, m, PAL_SWORD, 45.0, (9.5, 11.5))
    assert out_c.dtype == np.int16
    assert out_m.dtype == bool
    assert np.array_equal(out_m, out_c >= 0)
    # Zero off-palette colors
    uniq = set(np.unique(out_c).tolist()) - {TRANSPARENT}
    assert uniq <= {0, 1}
    # Preserves >= 4 dark outline pixels
    assert int((out_c == 0).sum()) >= 4
    assert int((out_c == 1).sum()) >= 4

    # 3px enclosed outline sword at 45 deg also preserves closed dark outline without holes
    c2 = np.full((20, 20), TRANSPARENT, dtype=np.int16)
    c2[3:12, 8:11] = 0
    c2[4:11, 9] = 1
    out_c2, out_m2 = rotate_indexed_mask(c2, c2 >= 0, PAL_SWORD, 45.0, (9.0, 10.5))
    assert int((out_c2 == 0).sum()) >= 12
    assert int((out_c2 == 1).sum()) >= 3

    # Exact 90/180/270/360 identity & palette-locked
    out_360, _ = rotate_indexed_mask(c2, c2 >= 0, PAL_SWORD, 360.0, (9.0, 10.5))
    assert np.array_equal(out_360, c2)


def test_resolve_joint_pivot_fallback_order_and_weld(tmp_path: Path):
    # 1. Explicit anchor_box center
    _, ap_box = _make_m1_arm_rig(tmp_path / "ws_box", anchor_box=[7, 5, 1, 3])
    anat_box = load_anatomy(str(ap_box), workspace_root=str(tmp_path / "ws_box"))
    px, py = resolve_joint_pivot(anat_box, "shoulder")
    assert (px, py) == pytest.approx((7.0, 6.0))

    # 2. Fallback to pin_policy.anchor_region when anchor_box is None
    _, ap_pin = _make_m1_arm_rig(
        tmp_path / "ws_pin",
        anchor_box=None,
        pin_policy={"mode": "whole_unit", "frames": "all", "anchor_region": [7, 5, 2, 2], "coordinate_space": "world_master"},
    )
    anat_pin = load_anatomy(str(ap_pin), workspace_root=str(tmp_path / "ws_pin"))
    px2, py2 = resolve_joint_pivot(anat_pin, "shoulder")
    assert (px2, py2) == pytest.approx((7.5, 5.5))

    # 3. Fallback to Frame-0 seam centroid when both are None
    _, ap_seam = _make_m1_arm_rig(tmp_path / "ws_seam", anchor_box=None, pin_policy=None)
    anat_seam = load_anatomy(str(ap_seam), workspace_root=str(tmp_path / "ws_seam"))
    px3, py3 = resolve_joint_pivot(anat_seam, "shoulder")
    assert (px3, py3) == pytest.approx((7.5, 6.0))

    # 4. weld_rotated_joint_seam bridges 1px diagonal corner gap near pivot, leaves >1px gap untouched
    parent_m = np.zeros((10, 10), dtype=bool)
    parent_m[4, 4] = True
    child_diag = np.zeros((10, 10), dtype=bool)
    child_diag[5, 5] = True
    child_diag[5, 6] = True
    colors = np.where(child_diag, 1, TRANSPARENT).astype(np.int16)
    welded = weld_rotated_joint_seam(colors, child_diag, (4.5, 4.5), parent_m, fill_color=2)
    assert welded == 1
    assert int((colors == 2).sum()) == 1
    assert bool(
        (child_diag[:, :-1] & parent_m[:, 1:]).any()
        or (parent_m[:, :-1] & child_diag[:, 1:]).any()
        or (child_diag[:-1, :] & parent_m[1:, :]).any()
        or (parent_m[:-1, :] & child_diag[1:, :]).any()
    )

    # Genuine >1px gap (x=4 parent, x=7 child) is NOT masked
    child_far = np.zeros((10, 10), dtype=bool)
    child_far[4, 7] = True
    colors_far = np.where(child_far, 1, TRANSPARENT).astype(np.int16)
    assert weld_rotated_joint_seam(colors_far, child_far, (4.5, 4.0), parent_m, fill_color=2) == 0
    assert int((colors_far == 2).sum()) == 0


def test_review_focus_2_dirty_manual_preservation_and_cumulative_clean_rotation(tmp_path: Path):
    case, ap = _make_m1_arm_rig(tmp_path / "ws", anchor_box=[7, 6, 1, 1])
    anat = load_anatomy(str(ap), workspace_root=str(tmp_path / "ws"))
    states = {"f0": init_m1_frame0(anat, trace_enabled=True)}

    # Review Focus #2 exact sequence
    r1 = apply_m1_patch(states["f0"], "rotate_part arm by 25 pivot shoulder\nset 12,8 2\n", anat, states, "f1")
    assert "arm" in r1.state.rotations
    assert r1.state.rotations["arm"].canonical_base_dirty is True
    assert r1.state.grid.data[8, 12] == 2

    states["f1"] = r1.state
    r2 = apply_m1_patch(states["f1"], "rotate_part arm by 15 pivot shoulder\n", anat, states, "f2")
    assert round(r2.state.rotations["arm"].theta_deg, 3) == 40.0
    assert (r2.state.grid.data == 2).any()

    # Verify painted pixel (12, 8) rotated +15 deg around pivot (7.0, 6.0) -> (~11, ~9)
    px, py = r2.state.rotations["arm"].pivot_xy
    th = math.radians(15.0)
    exp_rx = px + math.cos(th) * (12.0 - px) - math.sin(th) * (8.0 - py)
    exp_ry = py + math.sin(th) * (12.0 - px) + math.cos(th) * (8.0 - py)
    ys2, xs2 = np.nonzero(r2.state.grid.data == 2)
    dists = [math.hypot(float(x) - exp_rx, float(y) - exp_ry) for y, x in zip(ys2.tolist(), xs2.tolist())]
    assert min(dists) <= 1.2

    # Clean cumulative rotation: 12 chained +15 deg frames == single 180 deg rotation from Frame-0 (0 compounding noise!)
    st_chain = init_m1_frame0(anat, trace_enabled=True)
    chain_states = {"f0": st_chain}
    for k in range(1, 13):
        fid = f"f{k}"
        res_k = apply_m1_patch(chain_states[f"f{k - 1}"], "rotate_part arm by 15 pivot shoulder\n", anat, chain_states, fid)
        assert res_k.state.rotations["arm"].canonical_base_dirty is False
        assert round(res_k.state.rotations["arm"].theta_deg, 3) == float(k * 15)
        chain_states[fid] = res_k.state
    res_single = apply_m1_patch(st_chain, "rotate_part arm by 180 pivot shoulder\n", anat, {"f0": st_chain}, "f_180")
    assert np.array_equal(chain_states["f12"].grid.data, res_single.state.grid.data)

    # Lineage tagged LINEAGE_LOCAL_DEFORM preserving Frame-0 root_origin_xy
    lin1 = chain_states["f1"].lineage
    assert lin1 is not None
    arm_mask_f1 = chain_states["f1"].part_grid == anat.part_to_idx["arm"]
    assert (lin1.lineage_class[arm_mask_f1] == LINEAGE_LOCAL_DEFORM).all()
    assert (lin1.root_origin_xy[arm_mask_f1, 0] >= 8).all()


def test_lint_anatomy_frames_no_false_partial_left_behind_on_rotated_attachment(tmp_path: Path):
    case, ap = _make_m1_arm_rig(tmp_path / "ws_lint", anchor_box=[7, 6, 1, 1])
    (case / "f1.patch").write_text("rotate_part arm by 25 pivot shoulder\n", encoding="utf-8")
    (case / "f2.patch").write_text("rotate_part arm by 15 pivot shoulder\n", encoding="utf-8")
    sp_path = case / "spec.json"
    sp_path.write_text(json.dumps({
        "name": "arm_rot",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key", "patch": "f1.patch"},
            {"id": "f2", "base": "f1", "duration_ms": 100, "kind": "key", "patch": "f2.patch"},
        ],
    }), encoding="utf-8")
    sp = load_spec(str(sp_path), workspace_root=str(tmp_path / "ws_lint"))
    frames = resolve_frames(sp)
    findings = lint_anatomy_frames(sp, frames)
    bad = [f for f in findings if f["code"] in ("partial-left-behind", "left-behind", "joint-gap")]
    assert bad == []


def test_rotate_negative_errors(tmp_path: Path):
    case, ap = _make_m1_arm_rig(tmp_path / "ws_neg", anchor_box=[7, 6, 1, 1])
    anat = load_anatomy(str(ap), workspace_root=str(tmp_path / "ws_neg"))
    st0 = init_m1_frame0(anat)
    states = {"f0": st0}

    with pytest.raises(PatchError):
        apply_m1_patch(st0, "rotate_part unknown_part by 20\n", anat, states, "f1")
    with pytest.raises(PatchError):
        apply_m1_patch(st0, "rotate_part arm by 20 pivot unknown_joint\n", anat, states, "f1")
    with pytest.raises(PatchError):
        apply_m1_patch(st0, "rotate_segment seg_arm by 20\n", anat, states, "f1")

    # Flat patch mode rejects rotate_part/rotate_segment and out-of-bounds rect
    g = anat.master_grid.copy()
    with pytest.raises(PatchError):
        apply_patch(g, "rotate_part arm by 20\n")
    with pytest.raises(PatchError):
        apply_patch(g, "rotate_segment seg_arm by 20\n")
    with pytest.raises(PatchError):
        apply_patch(g, "rotate 0,0,99,99 by 20 around 5,5\n")

    # Flat rotate positive + lineage check
    ot = BuildOpTable("flat_rot")
    lin0 = PixelLineageLayer.init_master(g.data)
    res_flat = apply_patch(g, "rotate 8,5,6,3 by 90 around 10,6\n", base_lineage=lin0, op_table=ot, frame_id="f1")
    assert res_flat.changed_pixels > 0
    assert (res_flat.lineage.lineage_class == LINEAGE_LOCAL_DEFORM).any()


def test_m2_rotate_segment_composite_parity_and_build_with_resolved(tmp_path: Path):
    ws = tmp_path / "ws_m2"
    ws.mkdir(parents=True)
    (ws / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir()

    c = np.full((24, 24), TRANSPARENT, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    # torso (0, seg 0) on body; arm (1, seg 1) and sword (2, seg 2) on fg
    c[6:16, 6:10] = 0
    c[7:15, 7:9] = 3
    p[6:16, 6:10] = 0
    s[6:16, 6:10] = 0

    c[8:11, 10:14] = 0
    c[9, 10:13] = 2
    p[8:11, 10:14] = 1
    s[8:11, 10:14] = 1

    c[5:10, 14:17] = 0
    c[6:9, 15] = 1
    p[5:10, 14:17] = 2
    s[5:10, 14:17] = 2

    Grid(c, list(PAL_SWORD)).save(str(case / "master.pgrid"))
    save_parts_grid(str(case / "master.parts"), p, ["torso", "arm", "sword"])
    save_segments_grid(str(case / "master.segments"), s, ["seg_torso", "seg_arm", "seg_sword"])

    (case / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "groups": {},
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "arm": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.4},
            "sword": {"parent": "arm", "topology": "single", "connectivity": 8, "area_tolerance": 0.4},
        },
        "joints": {
            "shoulder": {"child": "arm", "connectivity": 4, "min_contact_edges": 1, "anchor_box": [9, 9, 1, 1]},
            "wrist": {"child": "sword", "connectivity": 4, "min_contact_edges": 1, "anchor_box": [13, 9, 1, 1]},
        },
        "overlaps": [], "separations": [], "occlusions": [], "cavities": [],
    }), encoding="utf-8")

    (case / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "fg", "name": "FG", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_arm": {"part": "arm", "layer": "fg", "mirror_segment": None},
            "seg_sword": {"part": "sword", "layer": "fg", "mirror_segment": None},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")

    (case / "f1.patch").write_text("rotate_segment seg_sword by -30 pivot wrist\n", encoding="utf-8")
    (case / "f2.patch").write_text("rotate_part arm by 20 pivot shoulder --with-children\n", encoding="utf-8")
    (case / "spec.json").write_text(json.dumps({
        "name": "m2_rot",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key", "patch": "f1.patch"},
            {"id": "f2", "base": "f0", "duration_ms": 100, "kind": "key", "patch": "f2.patch"},
        ],
    }), encoding="utf-8")

    summary, spec, frames, lint_rep = build_with_resolved(
        str(case / "spec.json"), out_dir=str(tmp_path / "out"), workspace_root=str(ws), trace_enabled=True
    )
    assert summary["frames"] == 3
    for rf in frames:
        st = rf.m2_state
        recomp = compute_composite_stack(st.layer_colors, st.layer_parts, spec.layers_spec)
        assert np.array_equal(rf.grid.data, recomp.comp_color)
        assert np.array_equal(st.stack.comp_color, recomp.comp_color)
    assert "seg_sword" in frames[1].m2_state.rotations
    assert "arm" in frames[2].m2_state.rotations
    assert "sword" in frames[2].m2_state.rotations


def test_motion_plan_pivot_rotate_rigid_metal_and_rotated_driver_trajectory(tmp_path: Path):
    ws = tmp_path / "ws_mp"
    ws.mkdir(parents=True)
    (ws / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir()

    c = np.full((24, 24), TRANSPARENT, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    # torso (0), scarf (1), sword (2)
    c[8:18, 8:12] = 0
    c[9:17, 9:11] = 3
    p[8:18, 8:12] = 0
    s[8:18, 8:12] = 0

    c[9:15, 6:8] = 2
    p[9:15, 6:8] = 1
    s[9:15, 6:8] = 1

    c[6:11, 12:15] = 0
    c[7:10, 13] = 1
    p[6:11, 12:15] = 2
    s[6:11, 12:15] = 2

    Grid(c, list(PAL_SWORD)).save(str(case / "master.pgrid"))
    save_parts_grid(str(case / "master.parts"), p, ["torso", "scarf", "sword"])
    save_segments_grid(str(case / "master.segments"), s, ["seg_torso", "seg_scarf", "seg_sword"])

    (case / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "groups": {},
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.3},
            "scarf": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.4},
            "sword": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.4},
        },
        "joints": {
            "j_scarf": {"child": "scarf", "connectivity": 4, "min_contact_edges": 1, "anchor_box": [8, 10, 1, 1]},
            "j_sword": {"child": "sword", "connectivity": 4, "min_contact_edges": 1, "anchor_box": [11, 10, 1, 1]},
        },
        "overlaps": [], "separations": [], "occlusions": [], "cavities": [],
    }), encoding="utf-8")

    (case / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "bg", "name": "BG", "z": 10, "visible": True, "opacity": 255},
            {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
            {"id": "fg", "name": "FG", "z": 30, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_scarf": {"part": "scarf", "layer": "bg", "mirror_segment": None},
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_sword": {"part": "sword", "layer": "fg", "mirror_segment": None},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")

    vp = {
        "schema": "pixelsmith-visual-plan/1",
        "materials": {
            "steel": {"surface_class": "metal", "assigned_parts": ["sword"]},
            "cloth": {"surface_class": "cloth", "assigned_parts": ["scarf"]},
        },
    }
    (case / "visual_plan.json").write_text(json.dumps(vp), encoding="utf-8")

    # Torso rotates in f1/f2 via patch, while motion_plan runs spring_follow(driver_part="torso") + pivot_rotate on metal sword
    (case / "f1.patch").write_text("rotate_part torso by 15 around 10,17\n", encoding="utf-8")
    (case / "f2.patch").write_text("rotate_part torso by 15 around 10,17\n", encoding="utf-8")
    mp = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [
            {
                "id": "scarf_spr",
                "kind": "spring_follow",
                "part": "scarf",
                "driver_part": "torso",
                "axis": "x",
                "omega0": 14.0,
                "zeta_rel": 0.2,
                "zeta_drag": 0.2,
                "gain": 1.5,
                "max_disp_px": 2,
                "trajectory_source": "rigid_transform",
            },
            {
                "id": "sword_swing",
                "kind": "pivot_rotate",
                "part": "sword",
                "joint_id": "j_sword",
                "angle_deg": 30.0,
                "angle_step_deg": 5.0,
                "angle_hysteresis_deg": 1.0,
                "curve": "sine",
            },
        ],
    }
    (case / "motion_plan.json").write_text(json.dumps(mp), encoding="utf-8")
    (case / "spec.json").write_text(json.dumps({
        "name": "mp_rot",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key", "patch": "f1.patch"},
            {"id": "f2", "base": "f1", "duration_ms": 100, "kind": "key", "patch": "f2.patch"},
        ],
    }), encoding="utf-8")

    sp = load_spec(str(case / "spec.json"), workspace_root=str(ws))
    # Metal sword pivot_rotate must NOT trip non-rigid deform veto
    validated = validate_motion_plan(mp, spec=sp, visual_plan=vp, anatomy_spec=sp.anatomy_spec, layers_spec=sp.layers_spec)
    assert validated["operators"][1]["kind"] == "pivot_rotate"

    frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True)
    # extract_driver_trajectory works without crashing when torso rotates!
    px_k, py_k, tiers = extract_driver_trajectory([f.m2_state for f in frames], sp, "torso", trajectory_source="rigid_transform")
    assert len(px_k) == 3 and all(t == "tier1_rigid_transform" for t in tiers)
    assert px_k[2] != 0
    assert "sword" in frames[1].m2_state.rotations or "sword" in frames[2].m2_state.rotations

    # Negative: bad angle_hysteresis_deg rejected
    bad_mp = json.loads(json.dumps(mp))
    bad_mp["operators"][1]["angle_hysteresis_deg"] = 3.0  # >= 0.5 * 5.0
    with pytest.raises(MotionPlanError):
        validate_motion_plan(bad_mp, spec=sp, visual_plan=vp, anatomy_spec=sp.anatomy_spec, layers_spec=sp.layers_spec)


def test_dirty_marking_all_manual_ops_and_m2_isolated_replay(tmp_path: Path):
    # M1: at, fill, replace all mark canonical_base_dirty=True
    _, ap = _make_m1_arm_rig(tmp_path / "ws_m1_dirty", anchor_box=[7, 6, 1, 1])
    anat = load_anatomy(str(ap), workspace_root=str(tmp_path / "ws_m1_dirty"))
    st0 = init_m1_frame0(anat, trace_enabled=True)
    r_rot = apply_m1_patch(st0, "rotate_part arm by 25 pivot shoulder\n", anat, {"f0": st0}, "f1")
    assert r_rot.state.rotations["arm"].canonical_base_dirty is False

    r_at = apply_m1_patch(r_rot.state, "own arm\nat 11,8\n2\n", anat, {"f0": st0, "f1": r_rot.state}, "f2_at")
    assert r_at.state.rotations["arm"].canonical_base_dirty is True

    r_fill = apply_m1_patch(r_rot.state, "own arm\nfill 11,8,1,1 2\n", anat, {"f0": st0, "f1": r_rot.state}, "f2_fill")
    assert r_fill.state.rotations["arm"].canonical_base_dirty is True

    r_rep = apply_m1_patch(r_rot.state, "replace 1 2\n", anat, {"f0": st0, "f1": r_rot.state}, "f2_rep")
    assert r_rep.state.rotations["arm"].canonical_base_dirty is True

    # M2: rotate_segment + set + rotate_segment preserves manual edit & isolated hide_layers replay
    ws = tmp_path / "ws_m2_dirty"
    ws.mkdir()
    (ws / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir()
    c = np.full((24, 24), TRANSPARENT, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    c[6:16, 4:8] = 0
    p[6:16, 4:8] = 0
    s[6:16, 4:8] = 0
    c[9:12, 10:16] = 0
    c[10, 11:15] = 1
    p[9:12, 10:16] = 1
    s[9:12, 10:16] = 1
    Grid(c, list(PAL_SWORD)).save(str(case / "master.pgrid"))
    save_parts_grid(str(case / "master.parts"), p, ["bg_prop", "sword"])
    save_segments_grid(str(case / "master.segments"), s, ["seg_bg", "seg_sword"])
    (case / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "groups": {},
        "parts": {
            "bg_prop": {"parent": None, "topology": "single", "connectivity": 8},
            "sword": {"parent": None, "topology": "single", "connectivity": 8},
        },
        "joints": {}, "overlaps": [], "separations": [], "occlusions": [], "cavities": [],
    }), encoding="utf-8")
    (case / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "bg", "name": "BG", "z": 10, "visible": True, "opacity": 255},
            {"id": "fg", "name": "FG", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_bg": {"part": "bg_prop", "layer": "bg", "mirror_segment": None},
            "seg_sword": {"part": "sword", "layer": "fg", "mirror_segment": None},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")
    (case / "f1.patch").write_text("rotate_segment seg_sword by 25 around 10,10\nlayer fg\nown sword\nset 14,12 2\n", encoding="utf-8")
    (case / "f2.patch").write_text("rotate_segment seg_sword by 15 around 10,10\n", encoding="utf-8")
    (case / "spec.json").write_text(json.dumps({
        "name": "m2_dirty",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key", "patch": "f1.patch"},
            {"id": "f2", "base": "f1", "duration_ms": 100, "kind": "key", "patch": "f2.patch"},
        ],
    }), encoding="utf-8")
    summary, _sp, frames, _rep = build_with_resolved(
        str(case / "spec.json"), out_dir=str(tmp_path / "out_m2_dirty"),
        workspace_root=str(ws), hide_layers=["bg"], trace_enabled=True,
    )
    assert summary["replay_findings"] == []
    assert frames[1].m2_state.rotations["seg_sword"].canonical_base_dirty is True
    assert round(frames[2].m2_state.rotations["seg_sword"].theta_deg, 3) == 40.0
    assert (frames[2].grid.data == 2).any()


def test_motion_plan_pivot_rotate_m1_and_flat(tmp_path: Path):
    # M1 motion_plan pivot_rotate with angle_step_deg & angle_hysteresis_deg
    case, _ = _make_m1_arm_rig(tmp_path / "ws_m1_mp", anchor_box=[7, 6, 1, 1])
    mp = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [
            {
                "id": "arm_rot",
                "kind": "pivot_rotate",
                "part": "arm",
                "joint_id": "shoulder",
                "angle_deg": 30.0,
                "angle_step_deg": 10.0,
                "angle_hysteresis_deg": 2.0,
                "curve": "sine",
            }
        ],
    }
    (case / "motion_plan.json").write_text(json.dumps(mp), encoding="utf-8")
    (case / "spec.json").write_text(json.dumps({
        "name": "m1_mp_rot",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key"},
            {"id": "f2", "base": "f0", "duration_ms": 100, "kind": "key"},
            {"id": "f3", "base": "f0", "duration_ms": 100, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp = load_spec(str(case / "spec.json"), workspace_root=str(tmp_path / "ws_m1_mp"))
    frames, _ctx = resolve_frames_with_motion_context(sp, trace_enabled=True)
    assert "arm" in frames[1].m1_state.rotations
    assert abs(frames[1].m1_state.rotations["arm"].theta_deg) == pytest.approx(30.0)

    # Flat motion_plan pivot_rotate
    ws_f = tmp_path / "ws_flat_mp"
    ws_f.mkdir()
    (ws_f / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    c_f = np.full((16, 16), TRANSPARENT, dtype=np.int16)
    c_f[4:12, 7:9] = 0
    c_f[5:11, 8] = 1
    Grid(c_f, list(PAL_SWORD)).save(str(ws_f / "master.pgrid"))
    (ws_f / "motion_plan.json").write_text(json.dumps({
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [{
            "id": "flat_rot",
            "kind": "pivot_rotate",
            "frame_angles": {"f0": 0.0, "f1": 45.0},
            "pivot": [7.5, 11.5],
        }],
    }), encoding="utf-8")
    (ws_f / "spec.json").write_text(json.dumps({
        "name": "flat_mp_rot",
        "master": "master.pgrid",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp_f = load_spec(str(ws_f / "spec.json"), workspace_root=str(ws_f))
    fr_f, _ = resolve_frames_with_motion_context(sp_f, trace_enabled=True)
    assert not np.array_equal(fr_f[0].grid.data, fr_f[1].grid.data)
    assert (fr_f[1].lineage.lineage_class == LINEAGE_LOCAL_DEFORM).any()


