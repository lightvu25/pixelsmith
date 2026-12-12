"""Wave 1 tests — Spring RK4, Fixed-Lattice Hysteresis, Ping-Pong, Post-Transform Geometry, and Lineage Consumers."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from conftest import ROOT
from pixelsmith.anim import build_with_resolved, load_spec, resolve_frames, resolve_frames_with_motion_context, resolve_frames_with_trace
from pixelsmith.grid import Grid
from pixelsmith.layers import verify_isolated_layer_replay
from pixelsmith.motion_ops import (
    apply_anchored_shear_to_grid,
    extract_driver_trajectory,
    solve_spring_cyclic_rk4,
    solve_spring_oneshot_rk4,
    solve_spring_pingpong_rk4,
    validate_post_transform_mask,
)
from pixelsmith.motion_plan import MOTION_PLAN_SCHEMA, MotionPlanError
from pixelsmith.palette import load_palette
from pixelsmith.provenance import LINEAGE_LOCAL_DEFORM, LINEAGE_UNDERPAINT_REVEAL, query_trace, write_mc_diff_sheet
from pixelsmith.qa import evaluate_anim_qa
from pixelsmith.repair import capture_snapshot, verify_repair_scope
from pixelsmith.review_pack import compute_build_input_hashes


def _subdivide(pk, dm, fac):
    np_, nd_ = [pk[0]], []
    for k in range(len(pk) - 1):
        for j in range(1, fac + 1):
            np_.append(pk[k] + (pk[k + 1] - pk[k]) * (j / fac))
            nd_.append(dm[k] / fac)
    nd_.append(dm[-1])
    return np_, nd_


# ---------------------------------------------------------------------------
# 1. Five-Case Comparative Damping + RK4 Timestep Invariance + Two-Cadence
# ---------------------------------------------------------------------------


def test_five_case_damping_models_comparison():
    # Case 1: Parent fixed in place (A == B == C because p'=0 and zeta_eff=0.38)
    for zr, zd in ((0.38, 0.0), (0.0, 0.38), (0.20, 0.18)):
        r = solve_spring_oneshot_rk4([0] * 8, [100] * 8, 12.0, zr, zd, 1.0, 10, y0=2.0)
        assert r["q"] == [2, 1, 0, 0, 0, 0, 0, 0]

    # Case 2: Constant velocity v=+20 px/s -> Model A decays to 0, Model B trails -1/-2, Model C tunable trail
    p_const = [2 * k for k in range(8)]
    ra = solve_spring_oneshot_rk4(p_const, [100] * 8, 12.0, 0.38, 0.0, 1.0, 10)
    rb = solve_spring_oneshot_rk4(p_const, [100] * 8, 12.0, 0.0, 0.38, 1.0, 10)
    rc = solve_spring_oneshot_rk4(p_const, [100] * 8, 12.0, 0.20, 0.18, 1.0, 10)
    assert ra["q"] == [0, -1, -1, 0, 0, 0, 0, 0]
    assert rb["q"] == [0, -1, -2, -2, -1, -1, -1, -1]
    assert rc["q"] == [0, -1, -1, -1, -1, -1, -1, -1]

    # Case 3: Abrupt accel & decel
    p_step = [0, 0, 4, 4, 4, 4, 4, 4]
    assert solve_spring_oneshot_rk4(p_step, [100] * 8, 12.0, 0.38, 0.0, 1.0, 10)["q"] == [0, 0, -2, 1, 1, 1, 0, 0]
    assert solve_spring_oneshot_rk4(p_step, [100] * 8, 12.0, 0.0, 0.38, 1.0, 10)["q"] == [0, 0, -3, -1, 1, 1, 0, 0]
    assert solve_spring_oneshot_rk4(p_step, [100] * 8, 12.0, 0.20, 0.18, 1.0, 10)["q"] == [0, 0, -2, 0, 1, 1, 0, 0]

    # Case 4: Moving then returning to rest (forward overshoot on stop)
    p_stop = [0, 2, 4, 6, 8, 8, 8, 8, 8, 8]
    r4c = solve_spring_oneshot_rk4(p_stop, [100] * 10, 12.0, 0.20, 0.18, 1.0, 10)
    assert r4c["q"] == [0, -1, -1, -1, -1, 1, 1, 0, 0, 0]

    # Case 5: External impulse with parent fixed (A == B == C)
    r5 = solve_spring_oneshot_rk4([0] * 8, [100] * 8, 12.0, 0.20, 0.18, 1.0, 10, events=[(0.10, 260.0, 0.10)])
    assert r5["q"] == [0, 0, 0, 1, 1, 0, 0, 0]


def test_rk4_timestep_invariance_and_two_cadence_comparison():
    pk = [0, -1, -1, 1, 1, 1]
    dm = [100, 80, 130, 140, 110, 100]

    # Internal substep refinement (dt_max=5ms vs 1ms) + 2x/5x subdivisions for boundary and mid-frame events
    for evs in ([(0.31, 260.0, 0.10)], [(0.237, 260.0, 0.10)]):
        r1 = solve_spring_oneshot_rk4(pk, dm, 12.0, 0.18, 0.20, 1.8, 4, events=evs, dt_max=0.005, dt_q=0.005)
        r_fine = solve_spring_oneshot_rk4(pk, dm, 12.0, 0.18, 0.20, 1.8, 4, events=evs, dt_max=0.001, dt_q=0.005)
        assert max(abs(a - b) for a, b in zip(r1["rel"], r_fine["rel"])) < 1e-5
        assert r1["q"] == r_fine["q"]

        for fac in (2, 5):
            sp, sd = _subdivide(pk, dm, fac)
            rf = solve_spring_oneshot_rk4(sp, sd, 12.0, 0.18, 0.20, 1.8, 4, events=evs, dt_max=0.005, dt_q=0.005)
            max_rel_diff = max(abs(r1["rel"][k] - rf["rel"][k * fac]) for k in range(len(pk)))
            assert max_rel_diff <= 1e-3
            # Two-cadence fixed-lattice shared-timestamp check -> 0px diff!
            assert [rf["q"][k * fac] for k in range(len(pk))] == r1["q"]

    # Contrast against output-frame-driven hysteresis (dt_q=None): cape f3 drifts 1px (-3 vs -2) across 1x vs 2x
    of1 = solve_spring_oneshot_rk4(pk, dm, 12.0, 0.18, 0.20, 1.8, 4, events=[(0.31, 260.0, 0.10)], dt_q=None)
    sp2, sd2 = _subdivide(pk, dm, 2)
    of2 = solve_spring_oneshot_rk4(sp2, sd2, 12.0, 0.18, 0.20, 1.8, 4, events=[(0.31, 260.0, 0.10)], dt_q=None)
    assert of1["q"][3] == -3 and of2["q"][6] == -2


def test_cyclic_convergence_periodic_wrap_odd_loop_and_non_convergent():
    ib_p, ib_d = [0, 0, -1, -1, 0, 0], [180, 130, 220, 130, 220, 140]
    c_ib = solve_spring_cyclic_rk4(ib_p, ib_d, 12.0, 0.18, 0.17, 1.8, 2)
    assert c_ib["converged"] is True and c_ib["periods"] == 3 and c_ib["delta"] < 1e-3
    assert c_ib["q"] == [0, 0, 1, 0, -1, 0]

    # Periodic event near loop end (t=0.88s, tau=0.25s) wrapping across 1.02s seam
    c_pe = solve_spring_cyclic_rk4(ib_p, ib_d, 12.0, 0.18, 0.17, 1.8, 2, periodic_events=[(0.88, -180.0, 0.25)])
    assert c_pe["converged"] is True and c_pe["q"] == [-1, -2, 0, 0, -1, 0]

    # Non-multiple-of-5ms loop period (T_loop = 309ms): 1x vs 2x exact shared-timestamp parity
    c_o1 = solve_spring_cyclic_rk4([0, -1, 1], [103, 103, 103], 14.0, 0.20, 0.20, 1.5, 3)
    c_o2 = solve_spring_cyclic_rk4([0, -0.5, -1, 0, 1, 0.5], [51.5] * 6, 14.0, 0.20, 0.20, 1.5, 3)
    assert c_o1["converged"] and c_o2["converged"]
    assert c_o1["q"] == [c_o2["q"][2 * k] for k in range(3)] == [1, 1, -2]

    # Deterministic non-convergence negative test
    nc = solve_spring_cyclic_rk4(ib_p, ib_d, 6.16, 0.005, 0.005, 1.8, 4, p_max=20)
    assert nc["converged"] is False and nc["error_code"] == "spring-non-convergent" and nc["periods"] == 20


def test_pingpong_explicit_events_and_asymmetry_detection():
    # Symmetric motion p=[0, -1, -2] expanded to [0, -1, -2, -1], durs=[120,120,120,120]
    pp_both = solve_spring_pingpong_rk4(
        [0, -1, -2], [120, 120, 120], 12.0, 0.18, 0.18, 1.5, 3,
        frame_events=[(1, 0.0, 200.0, 0.10, "both_passes")],
    )
    assert pp_both["converged"] is True
    assert pp_both["max_asym_px"] >= 0.5
    assert 1 in pp_both["asym_frames"]

    # Forward-only event on interior frame creates stronger asymmetry between fwd & rev pass
    pp_fwd = solve_spring_pingpong_rk4(
        [0, -1, -2], [120, 120, 120], 12.0, 0.18, 0.18, 1.5, 3,
        frame_events=[(1, 0.0, 260.0, 0.10, "forward_only")],
    )
    assert pp_fwd["converged"] is True and pp_fwd["max_asym_px"] >= 0.5


# ---------------------------------------------------------------------------
# 2. All 7 Deterministic Post-Transform Adversarial Geometry Tests
# ---------------------------------------------------------------------------


def _pal_and_grid(w: int, h: int, pixels: dict):
    pal = load_palette("sweetie16")
    data = np.full((h, w), -1, dtype=np.int16)
    for (x, y), c in pixels.items():
        data[y, x] = c
    return Grid(data, pal)


def _mock_anat4(grid: Grid, pre_mask: np.ndarray):
    from pixelsmith.anatomy import PartDef, AnatomySpec
    part = PartDef(
        name="strand", index=0, parent=None, mirror_of=None, is_attachment_unit=False,
        topology_mode="single", max_components=1, connectivity=4, area_tolerance=None,
        forbidden_contacts=(), allowed_contacts=(),
    )
    return AnatomySpec(
        path=Path("a.json"), workspace_root=Path("."), master_path=Path("m.pgrid"),
        parts_grid_path=Path("m.parts"), master_grid=grid,
        parts_grid=np.where(pre_mask, 0, -1).astype(np.int16),
        part_names=("strand",), part_to_idx={"strand": 0}, handedness="character",
        groups={}, parts={"strand": part}, children_by_part={}, joints={}, joint_by_child={},
        overlaps=(), separations=(), occlusions=(), cavities=(),
    )


def test_adversarial_geometry_1px_2px_diagonal_concave_neck():
    # 1. 1px-wide vertical strand: slope clamp keeps |Δs|<=1, 8-conn stays intact, but 4-conn splits (caught!)
    g1 = _pal_and_grid(12, 10, {(5, y): 2 for y in range(1, 9)})
    res1 = apply_anchored_shear_to_grid(g1, q=2, axis="x", anchor_edge="top", anchor_lock_lines=2)
    anat4 = _mock_anat4(g1, res1["pre_mask"])
    f_1px_4 = validate_post_transform_mask(
        frame_id="f1", op_id="op1", part_name="strand",
        pre_mask=res1["pre_mask"], post_mask=res1["post_mask"],
        pre_colors=res1["pre_colors"], post_colors=res1["post_colors"], anat=anat4,
    )
    assert any(f["code"] == "deform-connectivity-broken" for f in f_1px_4)

    # 2a. Axis-aligned 2px-wide vertical strand under ±2px shear -> retains cc4=1!
    g2a = _pal_and_grid(12, 10, {(x, y): 2 for y in range(1, 9) for x in (5, 6)})
    res2a = apply_anchored_shear_to_grid(g2a, q=2, axis="x", anchor_edge="top", anchor_lock_lines=2)
    f_2px_ax = validate_post_transform_mask(
        frame_id="f1", op_id="op2a", part_name="strand",
        pre_mask=res2a["pre_mask"], post_mask=res2a["post_mask"],
        pre_colors=res2a["pre_colors"], post_colors=res2a["post_colors"], anat=anat4,
    )
    assert not any(f["code"] == "deform-connectivity-broken" for f in f_2px_ax)

    # 2b. 2px-wide diagonal stair-stepped band -> shatters cc4=1 -> cc4=3 even at |Δs|=1!
    diag2_pts = {(4, 1): 2, (5, 1): 2, (5, 2): 2, (6, 2): 2, (6, 3): 2, (7, 3): 2}
    g2b = _pal_and_grid(14, 10, diag2_pts)
    res2b = apply_anchored_shear_to_grid(g2b, q=2, axis="x", anchor_edge="top", anchor_lock_lines=1)
    anat4_b = _mock_anat4(g2b, res2b["pre_mask"])
    f_2px_diag = validate_post_transform_mask(
        frame_id="f1", op_id="op2b", part_name="strand",
        pre_mask=res2b["pre_mask"], post_mask=res2b["post_mask"],
        pre_colors=res2b["pre_colors"], post_colors=res2b["post_colors"], anat=anat4_b,
    )
    assert any(f["code"] == "deform-connectivity-broken" for f in f_2px_diag)

    # 3. Diagonal 45-degree 1px strand
    g3 = _pal_and_grid(12, 10, {(3 + i, 1 + i): 2 for i in range(6)})
    res3 = apply_anchored_shear_to_grid(g3, q=2, axis="x", anchor_edge="top", anchor_lock_lines=1)
    assert int(res3["post_mask"].sum()) == 6

    # 4. Concave C-shape: no false deform-hole-created
    c_pts = {(4, 2): 2, (5, 2): 2, (6, 2): 2, (4, 3): 2, (4, 4): 2, (4, 5): 2, (5, 5): 2, (6, 5): 2}
    g4 = _pal_and_grid(12, 10, c_pts)
    res4 = apply_anchored_shear_to_grid(g4, q=1, axis="x", anchor_edge="top", anchor_lock_lines=2)
    f4 = validate_post_transform_mask(
        frame_id="f1", op_id="op4", part_name=None,
        pre_mask=res4["pre_mask"], post_mask=res4["post_mask"],
        pre_colors=res4["pre_colors"], post_colors=res4["post_colors"],
    )
    assert not any(f["code"] == "deform-hole-created" for f in f4)

    # 5. Narrow neck separating broad bulb (under slope=1 shear stays connected 8-conn; 4-conn neck breaks!)
    neck_pts = {
        **{(x, y): 2 for y in (1, 2) for x in (4, 5, 6)},
        (5, 3): 2, (5, 4): 2,
        **{(x, y): 2 for y in (5, 6) for x in (4, 5, 6)},
    }
    g5 = _pal_and_grid(12, 10, neck_pts)
    res5 = apply_anchored_shear_to_grid(g5, q=2, axis="x", anchor_edge="top", anchor_lock_lines=2)
    f5 = validate_post_transform_mask(
        frame_id="f1", op_id="op5", part_name="strand",
        pre_mask=res5["pre_mask"], post_mask=res5["post_mask"],
        pre_colors=res5["pre_colors"], post_colors=res5["post_colors"], anat=anat4,
    )
    assert any(f["code"] == "deform-connectivity-broken" for f in f5)


def test_adversarial_geometry_6_real_scarf_q_sweep(tmp_path: Path):
    """Adversarial Test 6: Real player_rigged scarf: q in {-1,+1,+2} clean vs q=-2 real color-'1' orphan split."""
    pr = ROOT / "examples" / "player_rigged"
    ws = tmp_path / "ws"
    shutil.copytree(pr, ws / "player_rigged")
    sp_dir = ws / "player_rigged" / "anims" / "test_shear"
    sp_dir.mkdir(parents=True)

    for q_val, expect_orphan in [(-1, False), (1, False), (2, False), (-2, True)]:
        (sp_dir / "spec.json").write_text(json.dumps({
            "name": "test_shear",
            "master": "../../master.pgrid",
            "anatomy": "../../anatomy.json",
            "layers": "../../layers.json",
            "motion_plan": "motion_plan.json",
            "loop": False,
            "frames": [
                {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
                {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key"},
            ],
        }), encoding="utf-8")
        (sp_dir / "motion_plan.json").write_text(json.dumps({
            "schema": MOTION_PLAN_SCHEMA,
            "execution_profile": "character_action",
            "operators": [{
                "id": "shear_scarf",
                "kind": "anchored_shear",
                "part": "scarf",
                "target_layer": "bg_scarf_arm",
                "axis": "y",
                "anchor_edge": "right",
                "anchor_lock_lines": 3,
                "curve": "quadratic",
                "frame_q": {"f1": q_val},
                "layer_collision": "forbid",
            }],
        }), encoding="utf-8")
        sp = load_spec(str(sp_dir / "spec.json"), workspace_root=str(ws))
        frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True)
        assert not any(f["code"] == "deform-hole-created" for f in mctx.post_validation_findings)
        assert not any(f["code"] == "deform-connectivity-broken" for f in mctx.post_validation_findings)
        orph_f = [f for f in mctx.post_validation_findings if f["code"] == "part-local-orphan"]
        if expect_orphan:
            assert len(orph_f) == 1 and set(map(tuple, orph_f[0]["coords"])) == {(9, 24), (10, 26)}
        else:
            assert orph_f == []


def test_adversarial_geometry_7_same_layer_collision_and_hide_layer(tmp_path: Path):
    """Adversarial Test 7: seg_scarf vs seg_back_arm collision when anchor_lock_lines=1 + --hide-layer clean."""
    pr = ROOT / "examples" / "player_rigged"
    ws = tmp_path / "ws"
    shutil.copytree(pr, ws / "player_rigged")
    sp_dir = ws / "player_rigged" / "anims" / "test_col"
    sp_dir.mkdir(parents=True)
    (sp_dir / "spec.json").write_text(json.dumps({
        "name": "test_col",
        "master": "../../master.pgrid",
        "anatomy": "../../anatomy.json",
        "layers": "../../layers.json",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 100, "kind": "key"},
        ],
    }), encoding="utf-8")
    # Locking only 1 col leaves x=19..20 unlocked above back_arm (19..21, 28) -> +2 downward collides!
    (sp_dir / "motion_plan.json").write_text(json.dumps({
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [{
            "id": "shear_scarf",
            "kind": "anchored_shear",
            "part": "scarf",
            "target_layer": "bg_scarf_arm",
            "axis": "y",
            "anchor_edge": "right",
            "anchor_lock_lines": 1,
            "curve": "linear",
            "frame_q": {"f1": 4},
            "layer_collision": "forbid",
        }],
    }), encoding="utf-8")
    sp = load_spec(str(sp_dir / "spec.json"), workspace_root=str(ws))
    with pytest.raises(MotionPlanError) as exc:
        resolve_frames(sp)
    assert exc.value.code == "motion-layer-collision"

    # Now fix anchor_lock_lines=3 (clears back_arm!) and test --hide-layer fg_weapon_arm replay cleanly
    (sp_dir / "motion_plan.json").write_text(json.dumps({
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [{
            "id": "shear_scarf",
            "kind": "anchored_shear",
            "part": "scarf",
            "target_layer": "bg_scarf_arm",
            "axis": "y",
            "anchor_edge": "right",
            "anchor_lock_lines": 3,
            "frame_q": {"f1": -1},
            "layer_collision": "forbid",
        }],
    }), encoding="utf-8")
    sp_ok = load_spec(str(sp_dir / "spec.json"), workspace_root=str(ws))
    full_frames = resolve_frames(sp_ok)
    _iso, replay_f = verify_isolated_layer_replay(sp_ok, full_frames, ["fg_weapon_arm"])
    assert replay_f == []


# ---------------------------------------------------------------------------
# 3. Trajectory Extraction & All 8 LINEAGE_LOCAL_DEFORM Consumers
# ---------------------------------------------------------------------------


def test_trajectory_extractor_tier_guards():
    pr = ROOT / "examples" / "player_rigged"
    sp = load_spec(str(pr / "anims" / "sword_slash" / "spec.json"), workspace_root=str(ROOT))
    frames = resolve_frames(sp)
    states = [rf.m2_state for rf in frames]

    # Tier 1 rigid transforms on torso f0/f1 & tier2_transform_fallback on f2..f5 -> exact py=[0,0,1,1,1,1]
    px, py, tiers = extract_driver_trajectory(states, sp, "torso")
    assert py == [0, 0, 1, 1, 1, 1]
    assert tiers[:2] == ["tier1_rigid_transform", "tier1_rigid_transform"]
    assert all(t in ("tier1_rigid_transform", "tier2_transform_fallback") for t in tiers)

    # front_arm is redrawn on f3/f4 -> uses Tier 2 joint socket automatically, NOT raw silhouette centroid!
    _fx, _fy, ft = extract_driver_trajectory(states, sp, "front_arm")
    assert "tier2_joint_socket" in ft

    # Force a non-rigid part with no rigid transform fallback -> rejected unless opt-in
    states[3].rigid["head"] = False
    states[3].transforms.pop("head", None)
    states[3].layer_parts["body"][states[3].layer_parts["body"] == sp.anatomy_spec.part_to_idx["torso"]] = -1
    with pytest.raises(MotionPlanError):
        extract_driver_trajectory(states, sp, "head", trajectory_source="auto")


def test_all_8_lineage_consumers_and_repair_scope_and_hashes(tmp_path: Path):
    pr = ROOT / "examples" / "player_rigged"
    ws = tmp_path / "ws"
    shutil.copytree(pr, ws / "player_rigged")
    ss_dir = ws / "player_rigged" / "anims" / "sword_slash"

    # Strip baseline move_part scarf lines from f1..f5 so Pass 2 spring+shear drives scarf cleanly
    for i in range(1, 6):
        pfile = ss_dir / f"f{i}.patch"
        kept = [ln for ln in pfile.read_text(encoding="utf-8").splitlines() if "move_part scarf" not in ln]
        pfile.write_text("\n".join(kept) + "\n", encoding="utf-8")

    # Add isolated Pass 3 override on f4
    ov_dir = ss_dir / "overrides"
    ov_dir.mkdir()
    (ov_dir / "f4_override.patch").write_text(
        "layer bg_scarf_arm\nown scarf\nset 9,25 2\n", encoding="utf-8"
    )
    sp_raw = json.loads((ss_dir / "spec.json").read_text(encoding="utf-8"))
    sp_raw["motion_plan"] = "motion_plan.json"
    sp_raw["frames"][4]["override_patch"] = "overrides/f4_override.patch"
    (ss_dir / "spec.json").write_text(json.dumps(sp_raw, indent=2) + "\n", encoding="utf-8")

    mp_raw = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "motion_layers": ["secondary_follow_through"],
        "part_compliance": {"torso": {"class": "rigid_skeleton"}, "scarf": {"class": "flexible_drape", "anchor_part": "torso"}},
        "operators": [
            {
                "id": "op_scarf_spring",
                "kind": "spring_follow",
                "part": "scarf",
                "driver_part": "torso",
                "axis": "y",
                "omega0": 15.0,
                "zeta_rel": 0.18,
                "zeta_drag": 0.20,
                "gain": 1.6,
                "max_disp_px": 2,
                "events": [{"trigger_event": "hit", "amp": -340.0, "tau_s": 0.09, "recurrence": "one_shot"}],
            },
            {
                "id": "op_scarf_shear",
                "kind": "anchored_shear",
                "part": "scarf",
                "target_layer": "bg_scarf_arm",
                "axis": "y",
                "anchor_edge": "right",
                "anchor_lock_lines": 3,
                "source_spring_id": "op_scarf_spring",
                "layer_collision": "forbid",
            },
        ],
    }
    (ss_dir / "motion_plan.json").write_text(json.dumps(mp_raw, indent=2) + "\n", encoding="utf-8")

    # Build with trace + review pack hash check
    out_dir = tmp_path / "build_out"
    summary, spec, frames, _ = build_with_resolved(
        str(ss_dir / "spec.json"), out_dir=str(out_dir), workspace_root=str(ws), trace_enabled=True, require_lock=True
    )
    assert (out_dir / "trace" / "motion_state.json").is_file()
    op_table = None
    spec_loaded = load_spec(str(ss_dir / "spec.json"), workspace_root=str(ws))
    frames_t, op_table = resolve_frames_with_trace(spec_loaded)

    # 1-5: LOCAL_DEFORM class in frame summary + mc-diff + query_trace
    q_f4 = query_trace(spec_loaded, frames_t, op_table, "f4")
    assert q_f4["class_counts"].get("LOCAL_DEFORM", 0) > 0
    assert q_f4["class_counts"].get("UNDERPAINT_REVEAL", 0) > 0
    mc_p = out_dir / "sword_slash_mcdiff.png"
    assert mc_p.is_file()

    # 6: qa.py catches ownership swap even on LOCAL_DEFORM pixel!
    bad_frames, _ = resolve_frames_with_motion_context(spec_loaded, trace_enabled=True, op_table=op_table)
    # Force an ownership swap on a LOCAL_DEFORM pixel on f4
    lin4 = bad_frames[4].lineage
    dys, dxs = np.nonzero(lin4.lineage_class == LINEAGE_LOCAL_DEFORM)
    sy, sx = int(dys[0]), int(dxs[0])
    bad_frames[4].m2_state.stack.comp_part[sy, sx] = spec_loaded.anatomy_spec.part_to_idx["torso"]
    qa_bad = evaluate_anim_qa(spec_loaded, bad_frames, op_table=op_table, visual_plan=json.loads((ws / "player_rigged" / "visual_plan.json").read_text(encoding="utf-8")))
    assert any(f["code"] == "ownership-swap-anomaly" for f in qa_bad["findings"])

    # 7a: ReviewPack hashes include motion_plan.json & override_patch
    hashes = compute_build_input_hashes(spec_loaded)
    assert "motion_plan.json" in hashes and "override_patch:overrides/f4_override.patch" in hashes

    # 7b: repair_scope: Pass 3 override edit is 100% isolated (`isolated_only=True` passes!)
    snap_before = capture_snapshot(spec_loaded, frames_t)
    (ov_dir / "f4_override.patch").write_text("layer bg_scarf_arm\nown scarf\nset 9,25 1\n", encoding="utf-8")
    sp_after_ov = load_spec(str(ss_dir / "spec.json"), workspace_root=str(ws))
    frames_after_ov, ot_ov = resolve_frames_with_trace(sp_after_ov)
    rep_ov = verify_repair_scope(
        snap_before, frames_after_ov, sp_after_ov,
        {"schema": "pixelsmith-repair-scope/1", "reason": "polish scarf pixel", "target_frames": ["f4"], "target_layers": ["bg_scarf_arm"], "isolated_only": True},
        op_table=ot_ov,
    )
    assert rep_ov["state"] == "PASS" and rep_ov["findings"] == []

    # 7c: repair_scope: Pass 1 fs.patch edit propagates along temporal_dag -> isolated_only fails!
    (ss_dir / "f2.patch").write_text("move_part torso by -1,2 --with-children --under\n", encoding="utf-8")
    sp_after_p1 = load_spec(str(ss_dir / "spec.json"), workspace_root=str(ws))
    frames_after_p1, ot_p1 = resolve_frames_with_trace(sp_after_p1)
    assert "f2" in ot_p1.temporal_dag and "f4" in ot_p1.temporal_dag["f2"]
    rep_p1 = verify_repair_scope(
        snap_before, frames_after_p1, sp_after_p1,
        {"schema": "pixelsmith-repair-scope/1", "reason": "test temporal leak", "target_frames": ["f2"], "isolated_only": True},
        op_table=ot_p1,
    )
    assert rep_p1["state"] == "FAIL" and len(rep_p1["findings"]) > 0


def test_w1_spatial_field_sampler_phase_propagation_and_legacy_parity():
    import math
    from pixelsmith.motion_ops import (
        sample_continuous_field_accel,
        sample_field_at,
        sample_field_vector_at,
        solve_scene_field_spring_series,
        solve_spring_pingpong_rk4,
    )

    # 1. Legacy non-spatial parity: without wavelength_px, sample_field_at matches scalar sampler identically
    legacy_fields = [{"id": "w0", "kind": "wind", "axis": "x", "strength": 5.0, "gust_amp": 20.0, "cycles_per_loop": 1, "phase_rad": 0.3}]
    for t in (0.0, 0.25, 0.75, 1.5, 3.0):
        assert sample_field_at(legacy_fields, t, x=123.0, y=456.0, t_loop=3.0) == pytest.approx(
            sample_continuous_field_accel(legacy_fields, t, t_loop=3.0), abs=1e-12
        )

    # 2. Travelling wave along +x: 3 points separated by lambda/4 peak at exact T/4 offsets
    wl = 200.0
    t_loop = 2.0
    spatial_fields = [
        {
            "id": "breeze",
            "kind": "wind",
            "axis": "x",
            "strength": 0.0,
            "gust_amp": 10.0,
            "cycles_per_loop": 1,
            "wavelength_px": wl,
            "direction_deg": 0.0,
            "origin_xy": [0.0, 0.0],
            "phase_rad": 0.0,
        }
    ]
    # At x=0, sin peaks at t = T/4 = 0.5; at x=50 (lambda/4), sin peaks at t = T/2 = 1.0; at x=100, t = 1.5
    assert sample_field_at(spatial_fields, 0.5, x=0.0, y=0.0, t_loop=t_loop) == pytest.approx(10.0, abs=1e-9)
    assert sample_field_at(spatial_fields, 1.0, x=50.0, y=0.0, t_loop=t_loop) == pytest.approx(10.0, abs=1e-9)
    assert sample_field_at(spatial_fields, 1.5, x=100.0, y=0.0, t_loop=t_loop) == pytest.approx(10.0, abs=1e-9)
    # Loop closure: t=0 matches t=t_loop to 1e-12
    assert sample_field_at(spatial_fields, 0.0, x=73.5, y=19.0, t_loop=t_loop) == pytest.approx(
        sample_field_at(spatial_fields, t_loop, x=73.5, y=19.0, t_loop=t_loop), abs=1e-12
    )

    # 3. Vector projection along 60 deg
    angled = [dict(spatial_fields[0], direction_deg=60.0)]
    vx, vy = sample_field_vector_at(angled, 0.5, x=0.0, y=0.0, t_loop=t_loop)
    assert vx == pytest.approx(10.0 * math.cos(math.radians(60.0)), abs=1e-9)
    assert vy == pytest.approx(10.0 * math.sin(math.radians(60.0)), abs=1e-9)

    # 4. Scene cyclic spring wrapper reuses solve_spring_cyclic_rk4 and proves spatial lag + convergence
    durs = [125.0] * 24
    s0 = solve_scene_field_spring_series(
        spatial_fields, durs, x=0.0, y=0.0, axis="x", loop=True,
        omega0=10.0, zeta_rel=0.25, zeta_drag=0.15, gain=25.0, max_disp_px=3, hysteresis_px=0.25,
    )
    s1 = solve_scene_field_spring_series(
        spatial_fields, durs, x=75.0, y=0.0, axis="x", loop=True,
        omega0=10.0, zeta_rel=0.25, zeta_drag=0.15, gain=25.0, max_disp_px=3, hysteresis_px=0.25,
    )
    assert s0["converged"] is True and s1["converged"] is True
    assert s0["q"] != s1["q"]  # distinct spatial phase!
    assert s0["seam_closed"] is True and s1["seam_closed"] is True

    # 5. Negative: non-positive wavelength rejected
    with pytest.raises(Exception):
        sample_field_at([dict(spatial_fields[0], wavelength_px=-10.0)], 0.5, x=0.0, y=0.0, t_loop=t_loop)

    # 6. Regression fix: pingpong with n=2 forwards fields instead of dropping them
    pp_zero = solve_spring_pingpong_rk4([0.0, 0.0], [100.0, 100.0], 10.0, 0.2, 0.2, 1.0, 5, fields=())
    pp_wind = solve_spring_pingpong_rk4(
        [0.0, 0.0], [100.0, 100.0], 10.0, 0.2, 0.2, 1.0, 5,
        fields=[{"id": "w", "kind": "wind", "strength": 250.0, "gust_amp": 0.0}],
    )
    assert pp_wind["converged"] is True
    assert pp_wind["y"][0] != pytest.approx(pp_zero["y"][0], abs=0.1)
