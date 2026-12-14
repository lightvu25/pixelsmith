"""TDD tests for pixel-art pivot rotation (`rotate.py`, M1/M2 cumulative state, and motion_plan `pivot_rotate`)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import (
    PROV_BASE_STATIONARY,
    PROV_DISPLACED,
    PatchError,
    apply_m1_patch,
    init_m1_frame0,
    lint_anatomy_frames,
    load_anatomy,
    save_parts_grid,
)
from pixelsmith.anim import (
    build_with_resolved,
    load_spec,
    resolve_frames,
    resolve_frames_with_motion_context,
    resolve_frames_with_trace,
)
from pixelsmith.export_layers import verify_standalone_manifest
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.layers import (
    LayerError,
    apply_m2_patch,
    compute_composite_stack,
    init_m2_frame0,
    lint_m2_frames,
    load_layers,
    save_segments_grid,
)
from pixelsmith.motion_ops import extract_driver_trajectory
from pixelsmith.motion_plan import MOTION_PLAN_SCHEMA, MotionPlanError, validate_motion_plan
from pixelsmith.patch import apply_patch
from pixelsmith.provenance import (
    LINEAGE_LOCAL_DEFORM,
    LINEAGE_VFX_SMEAR,
    BuildOpTable,
    PixelLineageLayer,
)
from pixelsmith.qa import evaluate_anim_qa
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
                "layer_collision": "under",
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


def _make_m2_two_part_rig(ws: Path, *, with_second_arm_seg: bool = False) -> tuple[Path, list[int]]:
    """Build a 24x24 M2 rig with `torso` (`body`) and attachment unit `arm` (`body` + optional `fg`)."""
    ws.mkdir(parents=True, exist_ok=True)
    if not (ws / "pyproject.toml").exists():
        (ws / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir(parents=True, exist_ok=True)

    c = np.full((24, 24), TRANSPARENT, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    # torso = part 0, seg 0 (`seg_torso`) at x=5..8, y=5..15 on `body`
    c[5:16, 5:9] = 0
    c[6:15, 6:8] = 3
    p[5:16, 5:9] = 0
    s[5:16, 5:9] = 0
    # arm = part 1, seg 1 (`seg_arm` / `seg_arm_a`) at x=9..15, y=6..8 on `body`
    c[6:9, 9:16] = 0
    c[7, 9:15] = 1
    p[6:9, 9:16] = 1
    s[6:9, 9:16] = 1
    if with_second_arm_seg:
        # Add cuff `seg_arm_b` on `fg` at x=12..14, y=6..8 belonging to `arm`
        p[6:9, 12:15] = 1
        s[6:9, 12:15] = 2

    Grid(c, list(PAL_SWORD)).save(str(case / "master.pgrid"))
    save_parts_grid(str(case / "master.parts"), p, ["torso", "arm"])
    seg_names = ["seg_torso", "seg_arm", "seg_arm_b"] if with_second_arm_seg else ["seg_torso", "seg_arm"]
    save_segments_grid(str(case / "master.segments"), s, seg_names)

    (case / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "groups": {},
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.35},
            "arm": {
                "parent": "torso",
                "topology": "single",
                "connectivity": 8,
                "area_tolerance": 0.45,
                "is_attachment_unit": True,
            },
        },
        "joints": {"shoulder": {"child": "arm", "anchor_box": [8, 7, 1, 1], "connectivity": 4, "min_contact_edges": 1}},
        "overlaps": [], "separations": [], "occlusions": [], "cavities": [],
    }), encoding="utf-8")

    segs_obj = {
        "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
        "seg_arm": {"part": "arm", "layer": "body", "mirror_segment": None},
    }
    layers_obj = [{"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255}]
    if with_second_arm_seg:
        segs_obj["seg_arm_b"] = {"part": "arm", "layer": "fg", "mirror_segment": None}
        layers_obj.append({"id": "fg", "name": "FG", "z": 20, "visible": True, "opacity": 255})

    (case / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": layers_obj,
        "segments": segs_obj,
        "underpaint_contracts": [],
    }), encoding="utf-8")
    return case, [8, 7]


def test_m2_lint_chained_rotate_segment_attachment_and_genuine_remnant(tmp_path: Path):
    # Case 1: chained rotate_segment on is_attachment_unit=True passes lint_m2_frames without false partial-left-behind
    case_ok, piv = _make_m2_two_part_rig(tmp_path / "ws_m2_seg_ok")
    (case_ok / "f1.patch").write_text(
        f"move_part torso by -1,0 --self-only\nmove_segment seg_arm by -1,0\nrotate_segment seg_arm by 20 around {piv[0] - 1},{piv[1]}\n",
        encoding="utf-8",
    )
    (case_ok / "f2.patch").write_text(
        f"move_part torso by -1,0 --self-only\nmove_segment seg_arm by -1,0\nrotate_segment seg_arm by 15 around {piv[0] - 2},{piv[1]}\n",
        encoding="utf-8",
    )
    (case_ok / "spec.json").write_text(json.dumps({
        "name": "m2_seg_ok",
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
    sp_ok = load_spec(str(case_ok / "spec.json"), workspace_root=str(tmp_path / "ws_m2_seg_ok"))
    fr_ok = resolve_frames(sp_ok, trace_enabled=True)
    assert "seg_arm" in fr_ok[2].m2_state.rotations
    findings_ok = lint_m2_frames(sp_ok, fr_ok)
    remnant_errs = [f for f in findings_ok if f["code"] in ("left-behind", "partial-left-behind")]
    assert remnant_errs == []

    # Case 1b: chained rotate_segment around pixel inside seg_arm while torso rotates socket away (phi_x == px & oy == py at pivot)
    case_piv, _ = _make_m2_two_part_rig(tmp_path / "ws_m2_seg_piv")
    (case_piv / "f1.patch").write_text(
        "rotate_segment seg_torso by -25 around 6,13\nrotate_segment seg_arm by 20 around 9,7\n",
        encoding="utf-8",
    )
    (case_piv / "f2.patch").write_text(
        "rotate_segment seg_torso by -20 around 6,13\nrotate_segment seg_arm by 15 around 9,7\n",
        encoding="utf-8",
    )
    (case_piv / "spec.json").write_text(json.dumps({
        "name": "m2_seg_piv",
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
    sp_piv = load_spec(str(case_piv / "spec.json"), workspace_root=str(tmp_path / "ws_m2_seg_piv"))
    fr_piv = resolve_frames(sp_piv, trace_enabled=True)
    findings_piv = lint_m2_frames(sp_piv, fr_piv)
    assert [f for f in findings_piv if f["code"] in ("left-behind", "partial-left-behind")] == []

    # Case 2: u rotated via rotate_segment in f1, then parent moves in f2 WITHOUT moving/rotating u -> emits left-behind/partial-left-behind
    case_rem, piv2 = _make_m2_two_part_rig(tmp_path / "ws_m2_seg_rem")
    (case_rem / "f1.patch").write_text(f"rotate_segment seg_arm by 20 around {piv2[0]},{piv2[1]}\n", encoding="utf-8")
    (case_rem / "f2.patch").write_text("move_part torso by -2,0 --self-only\n", encoding="utf-8")
    (case_rem / "spec.json").write_text(json.dumps({
        "name": "m2_seg_rem",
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
    sp_rem = load_spec(str(case_rem / "spec.json"), workspace_root=str(tmp_path / "ws_m2_seg_rem"))
    fr_rem = resolve_frames(sp_rem, trace_enabled=True)
    findings_rem = lint_m2_frames(sp_rem, fr_rem)
    assert any(f["code"] in ("left-behind", "partial-left-behind") and f["frame"] == "f2" for f in findings_rem)


def test_m2_alternating_rotate_segment_part_and_over_dirty_invalidation(tmp_path: Path):
    # Alternating rotate_segment -> rotate_part -> rotate_segment preserves intervening rotation
    case, piv = _make_m2_two_part_rig(tmp_path / "ws_m2_alt", with_second_arm_seg=True)
    lspec = load_layers(str(case / "layers.json"), workspace_root=str(tmp_path / "ws_m2_alt"))
    st0 = init_m2_frame0(lspec)
    r1 = apply_m2_patch(st0, f"rotate_segment seg_arm_b by 20 around {piv[0]},{piv[1]}\n", lspec, "f1", f0_state=st0)
    assert "seg_arm_b" in r1.state.rotations

    r2 = apply_m2_patch(r1.state, f"rotate_part arm by 25 around {piv[0]},{piv[1]}\n", lspec, "f2", f0_state=st0)
    assert r2.state.rotations["seg_arm_b"].canonical_base_dirty is True
    assert "arm" in r2.state.rotations

    r3 = apply_m2_patch(r2.state, f"rotate_segment seg_arm_b by 15 around {piv[0]},{piv[1]}\n", lspec, "f3", f0_state=st0)
    assert r3.state.rotations["arm"].canonical_base_dirty is True
    assert round(r3.state.rotations["seg_arm_b"].theta_deg, 3) == 35.0
    # Verify f3 rotated seg_arm_b strictly further down than BOTH f1 (20 deg) and f2 (20+25=45 deg), not back to f0's 35 deg
    ys_f2, _ = np.nonzero(r2.state.layer_segments["fg"] == lspec.segments["seg_arm_b"].index)
    ys_f3, _ = np.nonzero(r3.state.layer_segments["fg"] == lspec.segments["seg_arm_b"].index)
    assert ys_f3.mean() > ys_f2.mean()

    # Overwriting rotated pixels via --over marks the displaced part/segment dirty in both M1 and M2
    # M2 --over overwrite (rotate seg_torso, then rotate seg_arm 90deg onto torso with --over)
    m2_rot_t = apply_m2_patch(st0, "rotate_segment seg_torso by 10 around 7,10\n", lspec, "f1_t", f0_state=st0)
    assert m2_rot_t.state.rotations["seg_torso"].canonical_base_dirty is False
    m2_over = apply_m2_patch(
        m2_rot_t.state, "rotate_segment seg_arm by 160 around 8,7 --over\n", lspec, "f2_over", f0_state=st0
    )
    assert m2_over.state.rotations["seg_torso"].canonical_base_dirty is True

    # M1 --over overwrite
    _, ap_m1 = _make_m1_arm_rig(tmp_path / "ws_m1_over", anchor_box=[7, 6, 1, 1])
    anat_m1 = load_anatomy(str(ap_m1), workspace_root=str(tmp_path / "ws_m1_over"))
    st0_m1 = init_m1_frame0(anat_m1, trace_enabled=True)
    m1_t = apply_m1_patch(st0_m1, "rotate_part torso by 10 around 6,8\n", anat_m1, {"f0": st0_m1}, "f1_t")
    assert m1_t.state.rotations["torso"].canonical_base_dirty is False
    m1_over = apply_m1_patch(
        m1_t.state, "rotate_part arm by 160 around 7,6 --over\n", anat_m1, {"f0": st0_m1, "f1_t": m1_t.state}, "f2_over"
    )
    assert m1_over.state.rotations["torso"].canonical_base_dirty is True


def test_pivot_rotate_bounds_collision_stats_layer_guard_and_zero_deg_hygiene(tmp_path: Path):
    # 1. bounds_policy="error" raises on OOB rotation, while bounds_policy="clip" succeeds and populates clipped_px
    ws_oob = tmp_path / "ws_oob"
    ws_oob.mkdir()
    (ws_oob / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    c_oob = np.full((12, 12), TRANSPARENT, dtype=np.int16)
    c_oob[0:4, 9:12] = 1
    Grid(c_oob, list(PAL_SWORD)).save(str(ws_oob / "master.pgrid"))
    (ws_oob / "spec.json").write_text(json.dumps({
        "name": "oob_rot",
        "master": "master.pgrid",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"}, {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key"}],
    }), encoding="utf-8")
    mp_err = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [{"id": "edge_rot", "kind": "pivot_rotate", "frame_angles": {"f0": 0.0, "f1": -45.0}, "pivot": [9.0, 2.0], "bounds_policy": "error"}],
    }
    (ws_oob / "motion_plan.json").write_text(json.dumps(mp_err), encoding="utf-8")
    sp_err = load_spec(str(ws_oob / "spec.json"), workspace_root=str(ws_oob))
    with pytest.raises(MotionPlanError, match="motion-out-of-bounds"):
        resolve_frames_with_motion_context(sp_err, trace_enabled=True)

    mp_clip = json.loads(json.dumps(mp_err))
    mp_clip["operators"][0]["bounds_policy"] = "clip"
    (ws_oob / "motion_plan.json").write_text(json.dumps(mp_clip), encoding="utf-8")
    sp_clip = load_spec(str(ws_oob / "spec.json"), workspace_root=str(ws_oob))
    _, mctx_clip = resolve_frames_with_motion_context(sp_clip, trace_enabled=True)
    assert mctx_clip.deform_stats["edge_rot"]["clipped_px"] > 0

    # 2. layer_collision="forbid" default raises on M1 collision; "under" counts occluded_px
    case_col, _ = _make_m1_arm_rig(tmp_path / "ws_m1_col", anchor_box=[7, 6, 1, 1])
    mp_forbid = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [{"id": "arm_c", "kind": "pivot_rotate", "part": "arm", "joint_id": "shoulder", "frame_angles": {"f0": 0.0, "f1": 160.0}}],
    }
    (case_col / "motion_plan.json").write_text(json.dumps(mp_forbid), encoding="utf-8")
    (case_col / "spec.json").write_text(json.dumps({
        "name": "m1_col",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"}, {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key"}],
    }), encoding="utf-8")
    sp_forbid = load_spec(str(case_col / "spec.json"), workspace_root=str(tmp_path / "ws_m1_col"))
    with pytest.raises(MotionPlanError, match="motion-layer-collision"):
        resolve_frames_with_motion_context(sp_forbid, trace_enabled=True)

    mp_under = json.loads(json.dumps(mp_forbid))
    mp_under["operators"][0]["layer_collision"] = "under"
    (case_col / "motion_plan.json").write_text(json.dumps(mp_under), encoding="utf-8")
    sp_under = load_spec(str(case_col / "spec.json"), workspace_root=str(tmp_path / "ws_m1_col"))
    _, mctx_under = resolve_frames_with_motion_context(sp_under, trace_enabled=True)
    assert mctx_under.deform_stats["arm_c"]["occluded_px"] > 0

    # 3. M2 target_layer guard: multi-segment layer without part/segment raises MotionPlanError rather than 'rotate_part None'
    case_m2g, _ = _make_m2_two_part_rig(tmp_path / "ws_m2_guard")
    (case_m2g / "motion_plan.json").write_text(json.dumps({
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [{"id": "layer_only", "kind": "pivot_rotate", "target_layer": "body", "frame_angles": {"f0": 0.0, "f1": 15.0}, "pivot": [8.0, 8.0]}],
    }), encoding="utf-8")
    (case_m2g / "spec.json").write_text(json.dumps({
        "name": "m2_guard",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"}, {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key"}],
    }), encoding="utf-8")
    sp_m2g = load_spec(str(case_m2g / "spec.json"), workspace_root=str(tmp_path / "ws_m2_guard"))
    with pytest.raises(MotionPlanError, match="requires 'part' or 'segment'"):
        resolve_frames_with_motion_context(sp_m2g, trace_enabled=True)

    # 4. Hygiene: `by 0` true no-op does NOT overwrite PROV_BASE_STATIONARY -> PROV_DISPLACED
    _, ap_z = _make_m1_arm_rig(tmp_path / "ws_zero", anchor_box=[7, 6, 1, 1])
    anat_z = load_anatomy(str(ap_z), workspace_root=str(tmp_path / "ws_zero"))
    st0_z = init_m1_frame0(anat_z, trace_enabled=True)
    r_zero_m1 = apply_m1_patch(st0_z, "rotate_part arm by 0 pivot shoulder\n", anat_z, {"f0": st0_z}, "f1_z")
    assert not (r_zero_m1.state.prov == PROV_DISPLACED).any()
    assert "arm" not in r_zero_m1.state.rotations

    lspec_z = load_layers(str(case_m2g / "layers.json"), workspace_root=str(tmp_path / "ws_m2_guard"))
    st0_m2z = init_m2_frame0(lspec_z)
    r_zero_m2 = apply_m2_patch(st0_m2z, "rotate_segment seg_arm by 0 around 8,7\n", lspec_z, "f1_z", f0_state=st0_m2z)
    assert not (r_zero_m2.state.layer_prov["body"] == PROV_DISPLACED).any()
    assert "seg_arm" not in r_zero_m2.state.rotations

    # Inherited non-zero state + `by 0` also preserves PROV_BASE_STATIONARY, while `by -30` rotates back cleanly to theta=0
    r_m1_30 = apply_m1_patch(st0_z, "rotate_part arm by 30 pivot shoulder\n", anat_z, {"f0": st0_z}, "f1_30")
    r_m1_30_0 = apply_m1_patch(r_m1_30.state, "rotate_part arm by 0 pivot shoulder\n", anat_z, {"f0": st0_z, "f1_30": r_m1_30.state}, "f2_0")
    assert not (r_m1_30_0.state.prov == PROV_DISPLACED).any()
    r_m1_back = apply_m1_patch(r_m1_30.state, "rotate_part arm by -30 pivot shoulder\n", anat_z, {"f0": st0_z, "f1_30": r_m1_30.state}, "f2_b")
    assert abs(r_m1_back.state.rotations["arm"].theta_deg) <= 1e-9
    assert np.array_equal(r_m1_back.state.grid.data, st0_z.grid.data)


def test_flat_pivot_rotate_collision_policies_and_m2_shared_part_segment_id(tmp_path: Path):
    # 1. Flat-mode motion_plan pivot_rotate with layer_collision="under" and "over" succeeds (no col_flag syntax error)
    for col_mode in ("under", "over"):
        ws_fl = tmp_path / f"ws_flat_{col_mode}"
        ws_fl.mkdir()
        (ws_fl / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
        c_fl = np.full((16, 16), TRANSPARENT, dtype=np.int16)
        c_fl[4:12, 7:9] = 0
        c_fl[5:11, 8] = 1
        Grid(c_fl, list(PAL_SWORD)).save(str(ws_fl / "master.pgrid"))
        (ws_fl / "motion_plan.json").write_text(json.dumps({
            "schema": MOTION_PLAN_SCHEMA,
            "execution_profile": "character_action",
            "operators": [{
                "id": "flat_rot",
                "kind": "pivot_rotate",
                "frame_angles": {"f0": 0.0, "f1": 45.0},
                "pivot": [7.5, 11.5],
                "layer_collision": col_mode,
            }],
        }), encoding="utf-8")
        (ws_fl / "spec.json").write_text(json.dumps({
            "name": f"flat_{col_mode}",
            "master": "master.pgrid",
            "motion_plan": "motion_plan.json",
            "loop": False,
            "frames": [
                {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
                {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key"},
            ],
        }), encoding="utf-8")
        sp_fl = load_spec(str(ws_fl / "spec.json"), workspace_root=str(ws_fl))
        fr_fl, mctx_fl = resolve_frames_with_motion_context(sp_fl, trace_enabled=True)
        assert not np.array_equal(fr_fl[0].grid.data, fr_fl[1].grid.data)
        assert mctx_fl.deform_stats["flat_rot"]["kind"] == "pivot_rotate"

    # Sub-box flat rotate collision branches in apply_patch ("forbid", "under", "over")
    g_sub = np.full((16, 16), TRANSPARENT, dtype=np.int16)
    g_sub[4:12, 4:7] = 3  # stationary obstacle
    g_sub[6:9, 8:13] = 1  # rotated sub-box
    base_g = Grid(g_sub.copy(), list(PAL_SWORD))
    with pytest.raises(MotionPlanError, match="motion-layer-collision"):
        apply_patch(base_g, "rotate 8,6,5,3 by 160 around 7,7", rotate_collision_policy="forbid")
    stats_u: dict[str, int] = {}
    res_u = apply_patch(base_g, "rotate 8,6,5,3 by 160 around 7,7", rotate_collision_policy="under", rotate_stats_out=stats_u)
    assert stats_u["occluded_px"] > 0
    assert (res_u.grid.data[6:9, 4:7] == 3).all()
    res_o = apply_patch(base_g, "rotate 8,6,5,3 by 160 around 7,7", rotate_collision_policy="over")
    assert (res_o.grid.data[6:9, 4:7] == 1).any()

    # 2. M2 segment sharing a part's ID (`arm` segment for `arm` part): no double-translate or self-dirtying
    ws_sh = tmp_path / "ws_shared_id"
    ws_sh.mkdir()
    (ws_sh / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    c_sh = np.full((24, 24), TRANSPARENT, dtype=np.int16)
    p_sh = np.full((24, 24), -1, dtype=np.int16)
    s_sh = np.full((24, 24), -1, dtype=np.int16)
    c_sh[6:15, 5:9] = 0
    p_sh[6:15, 5:9] = 0
    s_sh[6:15, 5:9] = 0
    c_sh[7:10, 9:15] = 1
    p_sh[7:10, 9:15] = 1
    s_sh[7:10, 9:15] = 1
    Grid(c_sh, list(PAL_SWORD)).save(str(ws_sh / "master.pgrid"))
    save_parts_grid(str(ws_sh / "master.parts"), p_sh, ["torso", "arm"])
    save_segments_grid(str(ws_sh / "master.segments"), s_sh, ["torso", "arm"])
    (ws_sh / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "groups": {},
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "arm": {"parent": "torso", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
        },
        "joints": {"shoulder": {"child": "arm", "anchor_box": [8, 8, 1, 1], "connectivity": 4, "min_contact_edges": 1}},
        "overlaps": [], "separations": [], "occlusions": [], "cavities": [],
    }), encoding="utf-8")
    (ws_sh / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [{"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255}],
        "segments": {
            "torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "arm": {"part": "arm", "layer": "body", "mirror_segment": None},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")
    lspec_sh = load_layers(str(ws_sh / "layers.json"), workspace_root=str(ws_sh))
    st0_sh = init_m2_frame0(lspec_sh)
    r_rp = apply_m2_patch(st0_sh, "rotate_part arm by 20 around 8,8\n", lspec_sh, "f1", f0_state=st0_sh)
    assert "arm" in r_rp.state.rotations
    assert r_rp.state.rotations["arm"].canonical_base_dirty is False
    r_mv = apply_m2_patch(r_rp.state, "move_part arm by 1,0 --self-only\n", lspec_sh, "f2", f0_state=st0_sh)
    assert r_mv.state.rotations["arm"].pivot_xy == pytest.approx((9.0, 8.0))
    r_rs = apply_m2_patch(r_mv.state, "rotate_segment arm by 10 around 9,8\n", lspec_sh, "f3", f0_state=st0_sh)
    assert r_rs.state.rotations["arm"].canonical_base_dirty is True
    assert "segment:arm" in r_rs.state.rotations


# ---------------------------------------------------------------------------
# Task 5: Procedural Attack & Motion VFX Primitives (`vfx_ops.py`)
# ---------------------------------------------------------------------------


def test_vfx_primitives_palette_locked_and_deterministic():
    from pixelsmith.vfx_ops import (
        render_dust_puff,
        render_impact_burst,
        render_smear_arc,
        render_swoosh,
    )

    arc = render_smear_arc(
        24, 24, center=(10.0, 12.0), radius=6.0, angle0_deg=-45.0, angle1_deg=90.0, thickness=3, colors=[1, 2]
    )
    assert arc.shape == (24, 24) and arc.dtype == np.int16
    assert (arc >= 0).sum() >= 12
    assert set(np.unique(arc).tolist()) - {TRANSPARENT} <= {1, 2}

    arc1 = render_smear_arc(
        24, 24, center=(10.0, 12.0), radius=6.0, angle0_deg=-45.0, angle1_deg=90.0, thickness=1, colors=[1]
    )
    assert (arc1 >= 0).sum() >= 8
    assert set(np.unique(arc1).tolist()) - {TRANSPARENT} == {1}

    swoosh = render_swoosh(24, 24, p0=(4.0, 16.0), p1=(19.0, 6.0), ctrl=(10.0, 4.0), width_px=3, colors=[1, 2])
    assert swoosh.shape == (24, 24) and swoosh.dtype == np.int16
    assert (swoosh >= 0).sum() >= 12
    assert set(np.unique(swoosh).tolist()) - {TRANSPARENT} <= {1, 2}

    swoosh_lin = render_swoosh(24, 24, p0=(3.0, 12.0), p1=(18.0, 12.0), ctrl=None, width_px=2, colors=[2])
    assert (swoosh_lin >= 0).sum() >= 10
    assert set(np.unique(swoosh_lin).tolist()) - {TRANSPARENT} == {2}

    impact = render_impact_burst(24, 24, center=(12.0, 12.0), radius=5.0, rays=6, colors=[1, 2])
    assert impact.shape == (24, 24) and impact.dtype == np.int16
    assert (impact >= 0).sum() >= 12
    assert set(np.unique(impact).tolist()) - {TRANSPARENT} <= {1, 2}

    dust_a = render_dust_puff(24, 24, center=(12.0, 16.0), radius=4.0, direction="left", colors=[1, 2], seed=7)
    dust_b = render_dust_puff(24, 24, center=(12.0, 16.0), radius=4.0, direction="left", colors=[1, 2], seed=7)
    assert dust_a.shape == (24, 24) and dust_a.dtype == np.int16
    assert np.array_equal(dust_a, dust_b)
    assert (dust_a >= 0).sum() >= 10
    assert set(np.unique(dust_a).tolist()) - {TRANSPARENT} <= {1, 2}

    with pytest.raises(ValueError):
        render_smear_arc(16, 16, center=(8.0, 8.0), radius=4.0, angle0_deg=0.0, angle1_deg=90.0, colors=[])
    with pytest.raises(ValueError):
        render_dust_puff(16, 16, center=(8.0, 8.0), radius=3.0, direction="diagonal", colors=[1])


def test_vfx_m2_strike_followthrough_recovery_lifecycle_and_qa_parity(tmp_path: Path):
    ws = tmp_path / "ws_vfx_m2"
    ws.mkdir()
    (ws / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir()

    # 24x24 M2 rig: torso (body), arm + sword (fg), empty vfx layer/segment (`ephemeral_vfx: true`)
    c = np.full((24, 24), TRANSPARENT, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    # torso at x=6..9, y=8..17
    c[8:18, 6:10] = 0
    c[9:17, 7:9] = 3
    p[8:18, 6:10] = 0
    s[8:18, 6:10] = 0
    # arm at x=10..12, y=10..12
    c[10:13, 10:13] = 0
    c[11, 10:12] = 2
    p[10:13, 10:13] = 1
    s[10:13, 10:13] = 1
    # sword at x=13..15, y=7..12 (touching arm at x=12, y=10..12)
    c[7:13, 13:16] = 0
    c[8:12, 14] = 1
    p[7:13, 13:16] = 2
    s[7:13, 13:16] = 2

    Grid(c, list(PAL_SWORD)).save(str(case / "master.pgrid"))
    save_parts_grid(str(case / "master.parts"), p, ["torso", "arm", "sword", "vfx"])
    save_segments_grid(str(case / "master.segments"), s, ["seg_torso", "seg_arm", "seg_sword", "seg_vfx"])

    (case / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "groups": {},
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "arm": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.4, "is_attachment_unit": True},
            "sword": {"parent": "arm", "topology": "single", "connectivity": 8, "area_tolerance": 0.4, "is_attachment_unit": True},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 32}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {
            "shoulder": {"child": "arm", "connectivity": 4, "min_contact_edges": 1, "anchor_box": [9, 10, 1, 3]},
            "wrist": {"child": "sword", "connectivity": 4, "min_contact_edges": 1, "anchor_box": [12, 10, 1, 3]},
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
            {"id": "vfx", "name": "VFX", "z": 30, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_arm": {"part": "arm", "layer": "fg", "mirror_segment": None},
            "seg_sword": {"part": "sword", "layer": "fg", "mirror_segment": None},
            "seg_vfx": {"part": "vfx", "layer": "vfx", "mirror_segment": None, "ephemeral_vfx": True},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")

    # f1: strike overlaps sword & torso visually via upper vfx layer + impact flash
    (case / "f1.patch").write_text(
        "rotate_part arm by 25 pivot shoulder --with-children\n"
        "vfx_smear_arc 10,11 r 7 from -75 to 45 thickness 3 colors 1,2 layer vfx\n"
        "vfx_impact 17,11 r 4 rays 6 colors 1,2 layer vfx\n",
        encoding="utf-8",
    )
    # f2: follow-through clears f1 VFX and draws swoosh + dust puff crossing torso silhouette
    (case / "f2.patch").write_text(
        "rotate_part arm by 15 pivot shoulder --with-children\n"
        "vfx_clear layer vfx\n"
        "vfx_swoosh 6,16 to 18,6 via 12,4 width 2 colors 1,2 layer vfx\n",
        encoding="utf-8",
    )
    # f3: recovery clears VFX completely and returns arm toward rest
    (case / "f3.patch").write_text(
        "rotate_part arm by -40 pivot shoulder --with-children\n"
        "vfx_clear\n",
        encoding="utf-8",
    )

    (case / "spec.json").write_text(json.dumps({
        "name": "m2_vfx_strike",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 80, "kind": "key", "patch": "f1.patch"},
            {"id": "f2", "base": "f1", "duration_ms": 90, "kind": "key", "patch": "f2.patch"},
            {"id": "f3", "base": "f2", "duration_ms": 110, "kind": "key", "patch": "f3.patch"},
        ],
    }), encoding="utf-8")

    spec = load_spec(str(case / "spec.json"), workspace_root=str(ws))
    frames, op_table = resolve_frames_with_trace(spec)
    assert int((frames[1].lineage.lineage_class == LINEAGE_VFX_SMEAR).sum()) >= 10
    assert int((frames[2].lineage.lineage_class == LINEAGE_VFX_SMEAR).sum()) >= 8
    assert int((frames[3].m2_state.layer_colors["vfx"] >= 0).sum()) == 0
    # Underlying torso/body layer never modified by vfx layer
    assert np.array_equal(frames[3].m2_state.layer_colors["body"], frames[0].m2_state.layer_colors["body"])

    vp = {
        "schema": "pixelsmith-visual-plan/1",
        "materials": {
            "armor": {"surface_class": "cloth", "palette_chars": ["0", "3"], "assigned_parts": ["torso"]},
            "glove": {"surface_class": "cloth", "palette_chars": ["0", "2"], "assigned_parts": ["arm"]},
            "steel": {"surface_class": "metal", "palette_chars": ["0", "1"], "assigned_parts": ["sword"]},
            "slash": {"surface_class": "vfx", "palette_chars": ["1", "2"], "assigned_parts": ["vfx"]},
        },
    }
    grips = [{"hand_part": "arm", "prop_part": "sword", "min_contact_edges": 1}]
    qa = evaluate_anim_qa(spec, frames, op_table=op_table, visual_plan=vp, grip_contracts=grips)
    assert qa["tier1_invariants"]["state"] == "PASS", qa["findings"]
    assert qa["tier2_contracts"]["state"] == "PASS", qa["findings"]
    bad_codes = {
        "stationary-erase",
        "isolated-patch-paint",
        "stray-fragments",
        "detached-part",
        "silhouette-drift",
        "sliding",
        "part-area-drift",
        "topology-change",
        "part-split",
    }
    hit = [
        f for f in qa["findings"]
        if f.get("code") in bad_codes or f.get("subcode") in bad_codes
    ]
    assert hit == [], f"unexpected QA warnings on VFX lifecycle: {hit}"

    summary, _, _, _ = build_with_resolved(
        str(case / "spec.json"), out_dir=str(tmp_path / "out_m2_vfx"), workspace_root=str(ws), trace_enabled=True
    )
    m_rep = verify_standalone_manifest(summary["files"]["manifest"], workspace_root=str(tmp_path / "out_m2_vfx"))
    assert m_rep["rgba_diff_px"] == 0


def test_vfx_m1_protection_and_flat_mode(tmp_path: Path):
    # M1 rig with non-ephemeral `body` and `ephemeral_vfx` `vfx`
    ws = tmp_path / "ws_m1_vfx"
    ws.mkdir()
    (ws / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir()

    c = np.full((16, 16), TRANSPARENT, dtype=np.int16)
    p = np.full((16, 16), -1, dtype=np.int16)
    c[4:12, 5:11] = 0
    c[5:11, 6:10] = 3
    p[4:12, 5:11] = 0
    Grid(c, list(PAL_SWORD)).save(str(case / "master.pgrid"))
    save_parts_grid(str(case / "master.parts"), p, ["body", "vfx"])
    (case / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "body": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 16}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {},
    }), encoding="utf-8")

    anat = load_anatomy(str(case / "anatomy.json"), workspace_root=str(ws))
    st0 = init_m1_frame0(anat, trace_enabled=True)
    body_mask = st0.part_grid == anat.part_to_idx["body"]

    # Without --over: smear overlapping body leaves body pixels 100% intact, paints empty cells as vfx
    ot = BuildOpTable("m1_vfx")
    res_prot = apply_m1_patch(
        st0, "vfx_smear_arc 8,8 r 4 from -90 to 90 thickness 2 colors 1,2\n",
        anat, {"f0": st0}, "f1", op_table=ot,
    )
    assert np.array_equal(res_prot.state.grid.data[body_mask], st0.grid.data[body_mask])
    assert np.array_equal(res_prot.state.part_grid[body_mask], st0.part_grid[body_mask])
    vfx_mask = res_prot.state.part_grid == anat.part_to_idx["vfx"]
    assert vfx_mask.any()
    assert (res_prot.state.lineage.lineage_class[vfx_mask] == LINEAGE_VFX_SMEAR).all()

    # With --over: smear overwrites overlapping body pixels
    res_over = apply_m1_patch(
        st0, "vfx_smear_arc 8,8 r 4 from -90 to 90 thickness 2 colors 1,2 --over\n",
        anat, {"f0": st0}, "f1_over", op_table=BuildOpTable("m1_vfx_over"),
    )
    assert not np.array_equal(res_over.state.grid.data[body_mask], st0.grid.data[body_mask])
    assert (res_over.state.part_grid[body_mask] == anat.part_to_idx["vfx"]).any()

    # vfx_clear clears VFX pixels and leaves body intact; QA sees zero stationary-erase
    (case / "f1.patch").write_text("vfx_smear_arc 8,8 r 5 from -60 to 60 thickness 2 colors 1,2\n", encoding="utf-8")
    (case / "f2.patch").write_text("vfx_dust 12,11 r 3 dir right colors 1,2\nvfx_clear\n", encoding="utf-8")
    (case / "spec.json").write_text(json.dumps({
        "name": "m1_vfx_seq",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key", "patch": "f1.patch"},
            {"id": "f2", "base": "f1", "duration_ms": 100, "kind": "key", "patch": "f2.patch"},
        ],
    }), encoding="utf-8")
    sp = load_spec(str(case / "spec.json"), workspace_root=str(ws))
    fr, ot_seq = resolve_frames_with_trace(sp)
    assert np.array_equal(fr[2].grid.data, fr[0].grid.data)
    qa = evaluate_anim_qa(sp, fr, op_table=ot_seq)
    assert not any(f.get("subcode") == "stationary-erase" for f in qa["findings"])

    # Flat mode dispatch + protection unless --over + LINEAGE_VFX_SMEAR + vfx_clear
    g0 = Grid(c.copy(), list(PAL_SWORD))
    lin0 = PixelLineageLayer.init_master(g0.data)
    ot_fl = BuildOpTable("flat_vfx")
    res_fl = apply_patch(
        g0, "vfx_smear_arc 8,8 r 5 from -60 to 60 colors 1,2\n",
        base_lineage=lin0, op_table=ot_fl, frame_id="f1",
    )
    assert np.array_equal(res_fl.grid.data[c >= 0], g0.data[c >= 0])
    assert (res_fl.lineage.lineage_class == LINEAGE_VFX_SMEAR).any()
    res_fl_clr = apply_patch(
        res_fl.grid, "vfx_clear\n",
        base_lineage=res_fl.lineage, op_table=ot_fl, frame_id="f2",
    )
    assert np.array_equal(res_fl_clr.grid.data, g0.data)


def test_vfx_negative_missing_or_non_ephemeral_target(tmp_path: Path):
    # 1. M1 rig with NO ephemeral_vfx part fails all vfx_* directives with PatchError naming "ephemeral_vfx"
    _, ap_m1 = _make_m1_arm_rig(tmp_path / "ws_no_vfx_m1", anchor_box=[7, 6, 1, 1])
    anat_m1 = load_anatomy(str(ap_m1), workspace_root=str(tmp_path / "ws_no_vfx_m1"))
    st0_m1 = init_m1_frame0(anat_m1)
    for cmd in (
        "vfx_smear_arc 10,6 r 4 from -45 to 45 colors 1,2\n",
        "vfx_swoosh 8,6 to 14,10 colors 1,2\n",
        "vfx_impact 10,6 r 3 colors 1,2\n",
        "vfx_dust 10,12 r 3 dir up colors 1,2\n",
        "vfx_clear\n",
    ):
        with pytest.raises(PatchError, match="ephemeral_vfx"):
            apply_m1_patch(st0_m1, cmd, anat_m1, {"f0": st0_m1}, "f1")

    # 2. M2 rig with NO ephemeral_vfx segment/part fails all vfx_* directives with PatchError naming "ephemeral_vfx"
    case_m2, _ = _make_m2_two_part_rig(tmp_path / "ws_no_vfx_m2")
    lspec_m2 = load_layers(str(case_m2 / "layers.json"), workspace_root=str(tmp_path / "ws_no_vfx_m2"))
    st0_m2 = init_m2_frame0(lspec_m2)
    for cmd in (
        "vfx_smear_arc 10,8 r 4 from -45 to 45 colors 1,2\n",
        "vfx_swoosh 8,6 to 14,10 colors 1,2\n",
        "vfx_impact 10,8 r 3 colors 1,2\n",
        "vfx_dust 10,12 r 3 dir radial colors 1,2\n",
        "vfx_clear\n",
    ):
        with pytest.raises(PatchError, match="ephemeral_vfx"):
            apply_m2_patch(st0_m2, cmd, lspec_m2, "f1", f0_state=st0_m2)

    # 3. Explicitly targeting a non-ephemeral part/layer on an M2 rig that DOES have vfx fails naming "ephemeral_vfx"
    ws_mix = tmp_path / "ws_explicit_non_eph"
    ws_mix.mkdir()
    (ws_mix / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    cm = np.full((16, 16), TRANSPARENT, dtype=np.int16)
    pm = np.full((16, 16), -1, dtype=np.int16)
    sm = np.full((16, 16), -1, dtype=np.int16)
    cm[4:10, 4:10] = 0
    pm[4:10, 4:10] = 0
    sm[4:10, 4:10] = 0
    Grid(cm, list(PAL_SWORD)).save(str(ws_mix / "master.pgrid"))
    save_parts_grid(str(ws_mix / "master.parts"), pm, ["torso", "vfx"])
    save_segments_grid(str(ws_mix / "master.segments"), sm, ["seg_torso", "seg_vfx"])
    (ws_mix / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 8}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {},
    }), encoding="utf-8")
    (ws_mix / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "fx", "name": "FX", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_vfx": {"part": "vfx", "layer": "fx", "mirror_segment": None, "ephemeral_vfx": True},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")
    ls_mix = load_layers(str(ws_mix / "layers.json"), workspace_root=str(ws_mix))
    st_mix = init_m2_frame0(ls_mix)
    with pytest.raises(PatchError, match="ephemeral_vfx"):
        apply_m2_patch(st_mix, "vfx_smear_arc 8,8 r 4 from 0 to 90 colors 1,2 layer body\n", ls_mix, "f1", f0_state=st_mix)
    with pytest.raises(PatchError, match="ephemeral_vfx"):
        apply_m2_patch(st_mix, "vfx_impact 8,8 r 3 colors 1,2 part torso\n", ls_mix, "f1", f0_state=st_mix)


def test_vfx_parked_task0_m2_mirror_and_mixed_hole_baseline(tmp_path: Path):
    # 1. M2 mirror_segment with mismatched ephemeral_vfx flags fails load_layers
    ws_mir = tmp_path / "ws_mir_eph"
    ws_mir.mkdir()
    (ws_mir / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    c = np.full((12, 12), TRANSPARENT, dtype=np.int16)
    p = np.full((12, 12), -1, dtype=np.int16)
    s = np.full((12, 12), -1, dtype=np.int16)
    c[4:8, 2:4] = 0
    p[4:8, 2:4] = 0
    s[4:8, 2:4] = 0
    c[4:8, 8:10] = 0
    p[4:8, 8:10] = 1
    s[4:8, 8:10] = 1
    Grid(c, list(PAL_SWORD)).save(str(ws_mir / "master.pgrid"))
    save_parts_grid(str(ws_mir / "master.parts"), p, ["vfx_l", "vfx_r"])
    save_segments_grid(str(ws_mir / "master.segments"), s, ["seg_vfx_l", "seg_vfx_r"])
    (ws_mir / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "vfx_l": {"parent": None, "mirror_of": "vfx_r", "topology": {"mode": "multi", "max_components": 8}, "connectivity": 8, "ephemeral_vfx": True},
            "vfx_r": {"parent": None, "mirror_of": "vfx_l", "topology": {"mode": "multi", "max_components": 8}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {},
    }), encoding="utf-8")
    (ws_mir / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "in_place_same_layer",
        "segments_grid": "master.segments",
        "layers": [{"id": "fx", "name": "FX", "z": 10, "visible": True, "opacity": 255}],
        "segments": {
            "seg_vfx_l": {"part": "vfx_l", "layer": "fx", "mirror_segment": "seg_vfx_r", "ephemeral_vfx": True},
            "seg_vfx_r": {"part": "vfx_r", "layer": "fx", "mirror_segment": "seg_vfx_l", "ephemeral_vfx": False},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")
    with pytest.raises(LayerError, match="asymmetric-mirror-contract|ephemeral_vfx"):
        load_layers(str(ws_mir / "layers.json"), workspace_root=str(ws_mir))

    # 2. Non-ephemeral part (`torso`) mixing a non-ephemeral segment (`seg_torso` with a 2x2 ring hole)
    #    and an ephemeral segment (`seg_torso_fx` that plugs that hole on Frame 0 and clears on f1):
    #    h0_by_canon MUST exclude `seg_torso_fx` so clearing it on f1 produces 0 `new-part-hole` warnings!
    ws_hole = tmp_path / "ws_mixed_hole"
    ws_hole.mkdir()
    (ws_hole / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    ch = np.full((12, 12), TRANSPARENT, dtype=np.int16)
    ph = np.full((12, 12), -1, dtype=np.int16)
    sh = np.full((12, 12), -1, dtype=np.int16)
    # Ring of torso (`seg_torso` = 0) at x=3..8, y=3..8 with 2x2 center hole at x=5..6, y=5..6
    ch[3:9, 3:9] = 0
    ph[3:9, 3:9] = 0
    sh[3:9, 3:9] = 0
    # Center 2x2 hole plugged on F0 by ephemeral segment `seg_torso_fx` (= 1)
    ch[5:7, 5:7] = 1
    sh[5:7, 5:7] = 1
    Grid(ch, list(PAL_SWORD)).save(str(ws_hole / "master.pgrid"))
    save_parts_grid(str(ws_hole / "master.parts"), ph, ["torso"])
    save_segments_grid(str(ws_hole / "master.segments"), sh, ["seg_torso", "seg_torso_fx"])
    (ws_hole / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
        },
        "joints": {},
    }), encoding="utf-8")
    (ws_hole / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "fx", "name": "FX", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_torso_fx": {"part": "torso", "layer": "fx", "mirror_segment": None, "ephemeral_vfx": True},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")
    (ws_hole / "f1.patch").write_text("vfx_clear layer fx\n", encoding="utf-8")
    (ws_hole / "spec.json").write_text(json.dumps({
        "name": "mixed_hole",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key", "patch": "f1.patch"},
        ],
    }), encoding="utf-8")
    sp_hole = load_spec(str(ws_hole / "spec.json"), workspace_root=str(ws_hole))
    fr_hole = resolve_frames(sp_hole)
    hole_warns = [f for f in lint_m2_frames(sp_hole, fr_hole) if f["code"] == "new-part-hole"]
    assert hole_warns == [], f"ephemeral segment on F0 polluted h0_by_canon: {hole_warns}"


def test_vfx_motion_plan_pass2d_operator_and_veto(tmp_path: Path):
    ws = tmp_path / "ws_mp_vfx"
    ws.mkdir()
    (ws / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir()

    c = np.full((24, 24), TRANSPARENT, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    c[8:16, 6:10] = 0
    c[9:15, 7:9] = 3
    p[8:16, 6:10] = 0
    s[8:16, 6:10] = 0
    c[7:12, 10:13] = 0
    c[8:11, 11] = 1
    p[7:12, 10:13] = 1
    s[7:12, 10:13] = 1

    Grid(c, list(PAL_SWORD)).save(str(case / "master.pgrid"))
    save_parts_grid(str(case / "master.parts"), p, ["torso", "sword", "vfx"])
    save_segments_grid(str(case / "master.segments"), s, ["seg_torso", "seg_sword", "seg_vfx"])
    (case / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "sword": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.35, "is_attachment_unit": True},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 32}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {"wrist": {"child": "sword", "connectivity": 4, "min_contact_edges": 1, "anchor_box": [9, 9, 1, 3]}},
        "overlaps": [], "separations": [], "occlusions": [], "cavities": [],
    }), encoding="utf-8")
    (case / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "fg", "name": "FG", "z": 15, "visible": True, "opacity": 255},
            {"id": "vfx", "name": "VFX", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_sword": {"part": "sword", "layer": "fg", "mirror_segment": None},
            "seg_vfx": {"part": "vfx", "layer": "vfx", "mirror_segment": None, "ephemeral_vfx": True},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")
    vp = {
        "schema": "pixelsmith-visual-plan/1",
        "materials": {
            "armor": {"surface_class": "cloth", "palette_chars": ["0", "3"], "assigned_parts": ["torso"]},
            "steel": {"surface_class": "metal", "palette_chars": ["0", "1"], "assigned_parts": ["sword"]},
            "slash": {"surface_class": "vfx", "palette_chars": ["1", "2"], "assigned_parts": ["vfx"]},
        },
    }
    (case / "visual_plan.json").write_text(json.dumps(vp), encoding="utf-8")

    mp = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [
            {
                "id": "sword_swing",
                "kind": "pivot_rotate",
                "part": "sword",
                "joint_id": "wrist",
                "frame_angles": {"f0": 0.0, "f1": 35.0, "f2": 10.0, "f3": 0.0},
            },
            {
                "id": "slash_arc",
                "kind": "vfx_emit",
                "target_layer": "vfx",
                "part": "vfx",
                "primitive": "smear_arc",
                "colors": ["1", "2"],
                "thickness": 2,
                "frame_params": {
                    "f1": {"center": [10.0, 10.0], "radius": 6.0, "angle0_deg": -60.0, "angle1_deg": 45.0},
                    "f2": {"primitive": "impact", "center": [15.0, 11.0], "radius": 4.0, "rays": 6},
                },
            },
        ],
    }
    (case / "motion_plan.json").write_text(json.dumps(mp), encoding="utf-8")
    (case / "spec.json").write_text(json.dumps({
        "name": "mp_vfx",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 80, "kind": "key"},
            {"id": "f2", "base": "f1", "duration_ms": 90, "kind": "key"},
            {"id": "f3", "base": "f2", "duration_ms": 110, "kind": "key"},
        ],
    }), encoding="utf-8")

    sp = load_spec(str(case / "spec.json"), workspace_root=str(ws))
    ot = BuildOpTable(sp.name, base_dag={fs.id: fs.base for fs in sp.frames})
    frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True, op_table=ot, visual_plan=vp)
    assert mctx is not None
    assert "slash_arc" in mctx.deform_stats
    assert (frames[0].m2_state.layer_colors["vfx"] >= 0).sum() == 0
    assert (frames[1].lineage.lineage_class == LINEAGE_VFX_SMEAR).sum() >= 8
    assert (frames[2].lineage.lineage_class == LINEAGE_VFX_SMEAR).sum() >= 6
    assert (frames[3].m2_state.layer_colors["vfx"] >= 0).sum() == 0

    qa = evaluate_anim_qa(
        sp, frames, op_table=ot, motion_ctx=mctx, motion_plan=sp.motion_plan_spec,
        visual_plan=vp, grip_contracts=[{"hand_part": "torso", "prop_part": "sword", "min_contact_edges": 1}],
    )
    assert qa["tier1_invariants"]["state"] == "PASS", qa["findings"]
    assert qa["tier2_contracts"]["state"] == "PASS", qa["findings"]
    assert not any(f.get("code") in ("part-area-drift", "topology-change", "material-deform-violation") for f in qa["findings"])

    # Negative: targeting a non-ephemeral part (`sword`) in motion_plan vfx_emit fails validation naming ephemeral_vfx
    bad_mp = json.loads(json.dumps(mp))
    bad_mp["operators"][1]["part"] = "sword"
    bad_mp["operators"][1]["target_layer"] = "fg"
    with pytest.raises(MotionPlanError, match="ephemeral_vfx"):
        validate_motion_plan(bad_mp, spec=sp, visual_plan=vp, anatomy_spec=sp.anatomy_spec, layers_spec=sp.layers_spec)

    # M1 motion_plan vfx_emit positive check
    ws_m1_mp = tmp_path / "ws_m1_mp_vfx"
    ws_m1_mp.mkdir()
    (ws_m1_mp / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    cm1 = np.full((16, 16), TRANSPARENT, dtype=np.int16)
    pm1 = np.full((16, 16), -1, dtype=np.int16)
    cm1[4:12, 5:10] = 0
    pm1[4:12, 5:10] = 0
    Grid(cm1, list(PAL_SWORD)).save(str(ws_m1_mp / "master.pgrid"))
    save_parts_grid(str(ws_m1_mp / "master.parts"), pm1, ["body", "vfx"])
    (ws_m1_mp / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "body": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 16}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {},
    }), encoding="utf-8")
    (ws_m1_mp / "motion_plan.json").write_text(json.dumps({
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [{
            "id": "dust_puff",
            "kind": "vfx_emit",
            "part": "vfx",
            "primitive": "dust",
            "colors": ["1", "2"],
            "center": [12.0, 11.0],
            "radius": 3.0,
            "direction": "right",
            "seed": 3,
            "frames": ["f1"],
        }],
    }), encoding="utf-8")
    (ws_m1_mp / "spec.json").write_text(json.dumps({
        "name": "m1_mp_vfx",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp_m1 = load_spec(str(ws_m1_mp / "spec.json"), workspace_root=str(ws_m1_mp))
    ot_m1 = BuildOpTable(sp_m1.name, base_dag={fs.id: fs.base for fs in sp_m1.frames})
    fr_m1, mctx_m1 = resolve_frames_with_motion_context(sp_m1, trace_enabled=True, op_table=ot_m1)
    assert mctx_m1 is not None and mctx_m1.deform_stats["dust_puff"]["affected_px"] >= 6
    assert (fr_m1[1].lineage.lineage_class == LINEAGE_VFX_SMEAR).sum() >= 6
    assert np.array_equal(fr_m1[1].grid.data[cm1 >= 0], cm1[cm1 >= 0])
