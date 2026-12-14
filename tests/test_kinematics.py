"""Wave 1A tests — Derived 2-bone solver (15-case matrix), 3-space foot plants, temporal contact & B20 negative case."""
from __future__ import annotations

import importlib.util
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from conftest import ROOT
from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.choreo import load_choreography
from pixelsmith.kinematics import (
    COORDINATE_CONVENTIONS,
    classify_transform,
    compose_transforms,
    create_landmark_registration,
    evaluate_foot_plant_interval,
    evaluate_temporal_contact_intervals,
    extract_part_motion_diagnostics,
    ground_to_canvas_transform,
    invert_transform,
    rigid_transform,
    similarity_or_reflection_transform,
    solve_two_bone_2d,
    transform_point,
    verify_landmark_registration,
)


# ---------------------------------------------------------------------------
# Rev 2.2.1 §6.2 / §13.1 — Complete 15-Case Two-Bone Solver Test Matrix
# ---------------------------------------------------------------------------


def test_solver_case_01_comfortably_inside_reachable_range():
    res = solve_two_bone_2d((0.0, 0.0), (5.0, 4.0), 4.0, 4.0, bend_sign=1)
    assert res["reachability_state"] == "REACHABLE"
    assert res["constraints_status"] == "SATISFIED"
    assert res["raw_residual_px"] < 1e-9
    assert res["normalized_residual"] < 1e-9
    assert math.isclose(math.hypot(res["elbow_xy"][0], res["elbow_xy"][1]), 4.0, rel_tol=1e-9)
    assert math.isclose(
        math.hypot(res["solved_target"][0] - res["elbow_xy"][0], res["solved_target"][1] - res["elbow_xy"][1]),
        4.0,
        rel_tol=1e-9,
    )


def test_solver_case_02_exact_max_reach():
    res = solve_two_bone_2d((1.0, 2.0), (9.0, 2.0), 5.0, 3.0)
    assert res["reachability_state"] == "EXACT_MAX_REACH"
    assert res["constraints_status"] == "SATISFIED"
    assert res["raw_residual_px"] < 1e-9
    assert pytest.approx(res["solved_target"]) == (9.0, 2.0)


def test_solver_case_03_beyond_max_reach_never_silently_satisfied():
    res = solve_two_bone_2d((0.0, 0.0), (12.0, 0.0), 5.0, 3.0)
    assert res["reachability_state"] == "BEYOND_MAX_REACH"
    assert res["constraints_status"] == "VIOLATED"
    assert res["requested_target"] == (12.0, 0.0)
    assert pytest.approx(res["solved_target"]) == (8.0, 0.0)
    assert pytest.approx(res["raw_residual_px"]) == 4.0
    assert pytest.approx(res["normalized_residual"]) == 0.5
    assert res["fallback"] == "ray_clamped_to_max_reach"


def test_solver_case_04_at_or_near_min_reach_including_folded():
    res_min = solve_two_bone_2d((0.0, 0.0), (2.0, 0.0), 5.0, 3.0)
    assert res_min["reachability_state"] == "NEAR_SINGULAR_FOLDED"
    assert res_min["constraints_status"] == "SATISFIED"
    assert res_min["raw_residual_px"] < 1e-9

    res_below = solve_two_bone_2d((0.0, 0.0), (1.0, 0.0), 5.0, 3.0)
    assert res_below["reachability_state"] == "BELOW_MIN_REACH"
    assert res_below["constraints_status"] == "VIOLATED"
    assert pytest.approx(res_below["raw_residual_px"]) == 1.0
    assert pytest.approx(res_below["solved_target"]) == (2.0, 0.0)


def test_solver_case_05_target_at_joint_origin():
    res_eq = solve_two_bone_2d((4.0, 5.0), (4.0, 5.0), 3.0, 3.0)
    assert res_eq["reachability_state"] == "AT_ORIGIN"
    assert res_eq["constraints_status"] == "SATISFIED"
    assert res_eq["raw_residual_px"] < 1e-9

    res_uneq = solve_two_bone_2d((4.0, 5.0), (4.0, 5.0), 5.0, 3.0)
    assert res_uneq["reachability_state"] == "AT_ORIGIN"
    assert res_uneq["constraints_status"] == "VIOLATED"
    assert pytest.approx(res_uneq["raw_residual_px"]) == 2.0


def test_solver_case_06_near_straight_and_near_folded_singular():
    r_straight = solve_two_bone_2d((0.0, 0.0), (7.9995, 0.0), 5.0, 3.0, near_singular_eps=1e-3)
    assert r_straight["reachability_state"] == "NEAR_SINGULAR_STRAIGHT"
    assert r_straight["raw_residual_px"] < 1e-8

    r_folded = solve_two_bone_2d((0.0, 0.0), (2.0004, 0.0), 5.0, 3.0, near_singular_eps=1e-3)
    assert r_folded["reachability_state"] == "NEAR_SINGULAR_FOLDED"
    assert r_folded["raw_residual_px"] < 1e-8


def test_solver_case_07_both_bend_sides_and_change_request():
    r_pos = solve_two_bone_2d((0.0, 0.0), (4.0, 0.0), 3.0, 3.0, bend_sign=1)
    r_neg = solve_two_bone_2d((0.0, 0.0), (4.0, 0.0), 3.0, 3.0, bend_sign=-1, prev_bend_sign=1)
    assert r_pos["selected_bend_sign"] == 1
    assert r_neg["selected_bend_sign"] == -1
    assert r_neg["bend_continuity"] == "FLIPPED"
    assert r_pos["elbow_xy"][1] < 0.0 < r_neg["elbow_xy"][1]


def test_solver_case_08_continuity_across_adjacent_key_poses():
    p1 = solve_two_bone_2d((0.0, 0.0), (4.0, 1.0), 4.0, 4.0, bend_sign=-1)
    p2 = solve_two_bone_2d(
        (0.0, 0.0), (4.5, 1.5), 4.0, 4.0,
        bend_sign=None, prev_bend_sign=p1["selected_bend_sign"],
    )
    assert p2["selected_bend_sign"] == -1
    assert p2["bend_continuity"] == "UNCHANGED"


def test_solver_case_09_root_movement_with_body_relative_target():
    r1 = solve_two_bone_2d((2.0, 10.0), (6.0, 8.0), 3.5, 3.5, target_space="root")
    # Body shifts (tx=10, ty=3) -> root-relative geometry stays identical
    r2 = solve_two_bone_2d((2.0, 10.0), (6.0, 8.0), 3.5, 3.5, target_space="root", t_ground_from_root=rigid_transform(10.0, 3.0))
    assert pytest.approx(r1["elbow_xy"]) == r2["elbow_xy"]
    assert pytest.approx(r1["solved_target"]) == r2["solved_target"]
    assert pytest.approx(r2["solved_ground"]) == (16.0, 11.0)


def test_solver_case_10_ground_target_with_ground_to_canvas_transform():
    t_gr = rigid_transform(tx=10.0, ty=5.0, theta_rad=0.0)
    t_cg = ground_to_canvas_transform(canvas_height=64.0, camera_tx=2.0, camera_ty=1.0)
    # Missing T_ground_from_root returns INDETERMINATE cleanly
    ind = solve_two_bone_2d((0.0, 6.0), (14.0, 7.0), 4.0, 4.0, target_space="ground", t_ground_from_root=None)
    assert ind["reachability_state"] == "INDETERMINATE"

    res = solve_two_bone_2d(
        (0.0, 6.0), (14.0, 7.0), 4.0, 4.0,
        target_space="ground", t_ground_from_root=t_gr, t_canvas_from_ground=t_cg,
    )
    assert res["reachability_state"] == "REACHABLE"
    assert pytest.approx(res["requested_target_root"]) == (4.0, 2.0)
    assert pytest.approx(res["solved_ground"]) == (14.0, 7.0)
    # Verify handedness flip (+y_up -> +y_down)
    assert pytest.approx(res["solved_canvas"]) == (12.0, 63.0 - 6.0)


def test_solver_case_11_mirrored_left_right_limbs():
    right = solve_two_bone_2d((2.0, 10.0), (6.0, 6.0), 4.0, 4.0, bend_sign=1)
    left = solve_two_bone_2d((-2.0, 10.0), (-6.0, 6.0), 4.0, 4.0, bend_sign=-1)
    assert pytest.approx(left["elbow_xy"][0]) == -right["elbow_xy"][0]
    assert pytest.approx(left["elbow_xy"][1]) == right["elbow_xy"][1]


def test_solver_case_12_degenerate_lengths_and_inputs():
    for bad_l1, bad_l2 in ((0.0, 4.0), (4.0, -1.0), (0.0, 0.0)):
        r = solve_two_bone_2d((0.0, 0.0), (2.0, 2.0), bad_l1, bad_l2)
        assert r["reachability_state"] == "DEGENERATE_LENGTHS"
        assert r["constraints_status"] == "VIOLATED"
    r_nan = solve_two_bone_2d((0.0, 0.0), (float("nan"), 1.0), 3.0, 3.0)
    assert r_nan["reachability_state"] == "DEGENERATE_INPUT"
    assert r_nan["constraints_status"] == "VIOLATED"


def test_solver_case_13_deterministic_identical_inputs():
    r1 = solve_two_bone_2d((1.25, 3.75), (6.125, 1.5), 4.5, 4.25, bend_sign=-1)
    r2 = solve_two_bone_2d((1.25, 3.75), (6.125, 1.5), 4.5, 4.25, bend_sign=-1)
    assert r1 == r2


def test_solver_case_14_fractional_coords_then_deterministic_quantization():
    r = solve_two_bone_2d((0.0, 0.0), (3.4, 2.6), 3.0, 3.0, quantize_mode="round_half_even")
    assert r["raw_residual_px"] < 1e-9
    assert r["quantized_root"]["end"] == (3, 3)
    assert all(isinstance(v, int) for v in r["quantized_root"]["elbow"])


def test_solver_case_15_one_px_root_shift_near_max_reach_stable_bend_no_pop():
    # World-locked target at (8.9, 0.0); shoulder moves horizontally by 1px breathing shift
    f_a = solve_two_bone_2d((0.0, 0.0), (8.9, 0.0), 4.5, 4.5, bend_sign=1)
    f_b = solve_two_bone_2d(
        (1.0, 0.0), (8.9, 0.0), 4.5, 4.5,
        bend_sign=None, prev_bend_sign=f_a["selected_bend_sign"],
    )
    assert f_a["selected_bend_sign"] == f_b["selected_bend_sign"] == 1
    assert f_b["bend_continuity"] == "UNCHANGED"
    assert f_a["elbow_xy"][1] < 0.0 and f_b["elbow_xy"][1] < 0.0
    # Smooth gradual elbow motion, zero sudden mirror flip across x-axis
    assert abs(f_a["quantized_root"]["elbow"][1] - f_b["quantized_root"]["elbow"][1]) <= 2


# ---------------------------------------------------------------------------
# Moonblade Vector Spot-Checks & Override Transparency
# ---------------------------------------------------------------------------


def test_moonblade_exact_spot_checks_and_override_transparency():
    # Reproduced Moonblade Wave 0A residuals: Sword Combo f2 (7.2625), f3 (6.4239),
    # Heavy Finisher f9 (5.3059), Sword Draw f11 (3.5156), Run f13 ankle (4.4273)
    # Moonblade arms: 6.2 + 5.9 = 12.1; legs: 8.9 + 8.7 = 17.6
    for arm_res in (7.2625, 6.4239, 5.3059, 3.5156):
        res = solve_two_bone_2d((0.0, 0.0), (12.1 + arm_res, 0.0), 6.2, 5.9)
        assert res["reachability_state"] == "BEYOND_MAX_REACH"
        assert res["constraints_status"] == "VIOLATED"
        assert res["raw_residual_px"] == pytest.approx(arm_res, abs=1e-4)

    ankle_res = solve_two_bone_2d((0.0, 0.0), (17.6 + 4.4273, 0.0), 8.9, 8.7)
    assert ankle_res["reachability_state"] == "BEYOND_MAX_REACH"
    assert ankle_res["raw_residual_px"] == pytest.approx(4.4273, abs=1e-4)

    # Override transparency: Sword two_hand override shifts effective target away from raw requested target
    ov = solve_two_bone_2d(
        (10.0, 20.0),
        (28.0, 20.0),
        6.2,
        5.9,
        effective_target_xy=(22.0, 20.0),
        override_reason="two_hand sword grip target",
    )
    assert ov["override_applied"] is True
    assert ov["override_reason"] == "two_hand sword grip target"
    assert ov["constraints_status"] == "RELAXED_OVERRIDE"
    assert ov["raw_residual_px"] < 1e-9
    assert ov["requested_residual_px"] == pytest.approx(6.0, abs=1e-9)


@pytest.mark.skipif(
    not (ROOT / "out" / "moonblade_sentinel" / "src" / "rig_renderer.py").is_file(),
    reason="local-only out/moonblade_sentinel prototype absent in clean checkout",
)
def test_moonblade_local_inventory_reproduction_via_solver(monkeypatch):
    import sys

    mb_src = ROOT / "out" / "moonblade_sentinel" / "src"
    sys.path.insert(0, str(mb_src))
    try:
        spec_r = importlib.util.spec_from_file_location("mb_rig_renderer", mb_src / "rig_renderer.py")
        mb_rr = importlib.util.module_from_spec(spec_r)
        sys.modules["mb_rig_renderer"] = mb_rr
        sys.modules["rig_renderer"] = mb_rr
        spec_r.loader.exec_module(mb_rr)
        spec_a = importlib.util.spec_from_file_location("mb_animations", mb_src / "animations.py")
        mb_anim = importlib.util.module_from_spec(spec_a)
        sys.modules["mb_animations"] = mb_anim
        spec_a.loader.exec_module(mb_anim)
    finally:
        if str(mb_src) in sys.path:
            sys.path.remove(str(mb_src))
        for k in ("mb_rig_renderer", "rig_renderer", "mb_animations"):
            sys.modules.pop(k, None)

    def _no_render(pose, chains=None):
        return None, mb_rr.solve_skeleton(pose)

    monkeypatch.setattr(mb_rr, "render_frame", _no_render)
    monkeypatch.setattr(mb_anim, "render_frame", _no_render)
    total = 0
    hand_eff_gt1 = 0
    hand_raw_gt1 = 0
    ankle_gt1 = 0
    for builder in mb_anim.ALL_BUILDERS:
        seq = builder()
        for rec in seq.frames:
            pose = rec.pose
            total += 1
            skel = mb_rr.solve_skeleton(pose)
            r_arm = solve_two_bone_2d(skel.r_shoulder, pose.r_hand, 6.2, 5.9, bend_sign=pose.r_elbow_bend)
            if pose.sword_mode == "two_hand":
                ux, uy = math.cos(skel.sword_angle_rad), math.sin(skel.sword_angle_rad)
                l_eff = (skel.r_hand[0] - ux * 2.3, skel.r_hand[1] - uy * 2.3)
                l_arm = solve_two_bone_2d(
                    skel.l_shoulder, pose.l_hand, 6.2, 5.9,
                    bend_sign=pose.l_elbow_bend,
                    effective_target_xy=l_eff,
                    override_reason="two_hand sword grip override",
                )
            else:
                l_arm = solve_two_bone_2d(skel.l_shoulder, pose.l_hand, 6.2, 5.9, bend_sign=pose.l_elbow_bend)

            if r_arm["raw_residual_px"] > 1.0 or l_arm["raw_residual_px"] > 1.0:
                hand_eff_gt1 += 1
            if r_arm["requested_residual_px"] > 1.0 or l_arm["requested_residual_px"] > 1.0:
                hand_raw_gt1 += 1

            near_ank = solve_two_bone_2d(
                skel.near_hip, (pose.near_foot[0], pose.near_foot[1] - 1.5), 8.9, 8.7, bend_sign=pose.near_knee_bend
            )
            far_ank = solve_two_bone_2d(
                skel.far_hip, (pose.far_foot[0], pose.far_foot[1] - 1.5), 8.9, 8.7, bend_sign=pose.far_knee_bend
            )
            if near_ank["raw_residual_px"] > 1.0 or far_ank["raw_residual_px"] > 1.0:
                ankle_gt1 += 1

    assert total == 154
    assert hand_eff_gt1 == 53
    assert hand_raw_gt1 == 64
    assert ankle_gt1 == 6


# ---------------------------------------------------------------------------
# Landmark Registration & Staleness Detection
# ---------------------------------------------------------------------------


def test_landmark_registration_staleness_on_source_edit(tmp_path: Path):
    rig = tmp_path / "rig"
    shutil.copytree(ROOT / "examples" / "player_rigged", rig)
    reg = create_landmark_registration(
        "player_rigged",
        ["master.pgrid", "anatomy.json", "master.parts", "layers.json"],
        {"shoulder": {"xy": [32.0, 24.0], "space": "root", "part": "front_arm"}},
        base_dir=rig,
        author="test",
        rationale="diagnostic landmark pin",
    )
    assert reg["coordinate_conventions"]["angle_unit"] == COORDINATE_CONVENTIONS["angle_unit"]
    assert verify_landmark_registration(reg, base_dir=rig)["state"] == "VALID"

    # Mutate master.pgrid -> STALE without silently shifting registered coords
    mp = rig / "master.pgrid"
    mp.write_text(mp.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    stale = verify_landmark_registration(reg, base_dir=rig)
    assert stale["state"] == "STALE"
    assert "master.pgrid" in stale["drifted_assets"]


# ---------------------------------------------------------------------------
# Three-Space Foot-Plant & Half-Open [start_frame, end_frame) Intervals
# ---------------------------------------------------------------------------


def test_three_space_foot_plant_root_treadmill_wraps_and_guards():
    fids = ["f0", "f1", "f2", "f3"]

    # 1. Root-motion locomotion: torso translates +2px/frame right, foot stays planted at (10, 0) in ground space
    t_gr_root = {fid: rigid_transform(tx=2.0 * i, ty=0.0) for i, fid in enumerate(fids)}
    roots_ok = {fid: transform_point(invert_transform(t_gr_root[fid]), (10.0, 0.0)) for fid in fids}
    ok = evaluate_foot_plant_interval(
        fids, "f0", "f3", roots_ok, t_gr_root, (10.0, 0.0), eps_px=0.1, locomotion_mode="root_motion"
    )
    assert ok["state"] == "PASS"
    assert ok["evaluated_frames"] == ["f0", "f1", "f2"]  # f3 excluded by half-open [f0, f3)
    assert ok["max_error_px"] < 1e-12

    # Foot slide negative test (bad root coordinate on f2)
    roots_bad = dict(roots_ok)
    roots_bad["f2"] = (roots_ok["f2"][0] + 1.5, 0.0)
    bad = evaluate_foot_plant_interval(
        fids, "f0", "f3", roots_bad, t_gr_root, (10.0, 0.0), eps_px=0.5, locomotion_mode="root_motion"
    )
    assert bad["state"] == "FAIL"
    assert pytest.approx(bad["max_error_px"]) == 1.5

    # 2. Treadmill in-place locomotion with declared ground scroll: canvas moves while ground stays invariant!
    t_cg = {fid: ground_to_canvas_transform(32.0, camera_tx=3.0 * i, camera_ty=0.0) for i, fid in enumerate(fids)}
    t_gr_tm = {fid: rigid_transform(tx=3.0 * i, ty=0.0) for i, fid in enumerate(fids)}
    roots_tm = {fid: (10.0 - 3.0 * i, 0.0) for i, fid in enumerate(fids)}
    tm_ok = evaluate_foot_plant_interval(
        fids, "f0", None, roots_tm, t_gr_tm, (10.0, 0.0),
        eps_px=0.1, t_canvas_from_ground_by_frame=t_cg, locomotion_mode="treadmill",
    )
    assert tm_ok["state"] == "PASS"
    # Canvas X shifts across frames even while ground error is 0.0 px!
    assert tm_ok["per_frame"][0]["p_canvas"][0] != tm_ok["per_frame"][1]["p_canvas"][0]

    # Constant canvas point on scrolling treadmill -> FAILS ground invariance!
    roots_const_canvas = {fid: (10.0, 0.0) for fid in fids}
    tm_fail = evaluate_foot_plant_interval(
        fids, "f0", None, roots_const_canvas, t_gr_tm, (10.0, 0.0),
        eps_px=0.1, t_canvas_from_ground_by_frame=t_cg, locomotion_mode="treadmill",
    )
    assert tm_fail["state"] == "FAIL"
    assert tm_fail["max_error_px"] > 5.0

    # 3. Missing transform in treadmill mode -> INDETERMINATE (never infer from centroids)
    ind_missing = evaluate_foot_plant_interval(
        fids, "f0", None, roots_const_canvas, None, (10.0, 0.0), eps_px=0.5, locomotion_mode="treadmill"
    )
    assert ind_missing["state"] == "INDETERMINATE"

    # 4. Non-uniform scale and undeclared reflection -> INDETERMINATE
    non_uniform = np.diag([2.0, 1.0, 1.0])
    assert not classify_transform(non_uniform)["admissible"]
    ind_nu = evaluate_foot_plant_interval(
        fids, "f0", "f2", roots_ok, {"f0": np.eye(3), "f1": non_uniform}, (10.0, 0.0), eps_px=0.5
    )
    assert ind_nu["state"] == "INDETERMINATE"

    refl = similarity_or_reflection_transform(reflect_x=True)
    assert not classify_transform(refl, declared_reflection=False)["admissible"]
    assert classify_transform(refl, declared_reflection=True)["admissible"]
    assert classify_transform(similarity_or_reflection_transform(scale=2.0), declared_uniform_scale=2.0)["admissible"]

    # 5. Forward-traveling loop wrap across boundary [f2, f1) with per-cycle ground displacement
    t_wrap = {"f0": rigid_transform(8.0, 0.0), "f2": rigid_transform(4.0, 0.0), "f3": rigid_transform(6.0, 0.0)}
    roots_wrap = {"f2": (6.0, 0.0), "f3": (4.0, 0.0), "f0": (10.0, 0.0)}  # 8 + 10 = 18 = 10 + 8
    wrap_ok = evaluate_foot_plant_interval(
        fids, "f2", "f1", roots_wrap, t_wrap, (10.0, 0.0),
        eps_px=0.1, allow_wrap=True, wrap_displacement_ground=(8.0, 0.0),
    )
    assert wrap_ok["state"] == "PASS"
    assert wrap_ok["did_wrap"] is True
    assert wrap_ok["evaluated_frames"] == ["f2", "f3", "f0"]

    # 6. Compose helper roundtrip check
    t_cr = compose_transforms(t_cg["f1"], t_gr_tm["f1"])
    assert transform_point(t_cr, roots_tm["f1"]) == pytest.approx(tm_ok["per_frame"][1]["p_canvas"])


# ---------------------------------------------------------------------------
# Temporal Contact Sequences (Sword Draw & Potion Throw) + B20 Negative Case
# ---------------------------------------------------------------------------


def test_temporal_contact_sword_draw_and_potion_throw():
    fids = ["f0", "f1", "f2", "f3", "f4"]
    # Sword draw: f0-f1 approach (0 edges), f2-f4 grip established (>= 3 edges)
    draw_edges = {"f0": 0, "f1": 0, "f2": 4, "f3": 5, "f4": 4}
    draw_ok = evaluate_temporal_contact_intervals(
        fids,
        draw_edges,
        [
            {"start_frame": "f0", "end_frame": "f2", "state": "approach"},
            {"start_frame": "f2", "end_frame": None, "state": "grip", "min_contact_edges": 3},
        ],
    )
    assert draw_ok["state"] == "PASS"

    draw_broken = dict(draw_edges, f3=1)
    draw_fail = evaluate_temporal_contact_intervals(
        fids,
        draw_broken,
        [
            {"start_frame": "f0", "end_frame": "f2", "state": "approach"},
            {"start_frame": "f2", "end_frame": None, "state": "grip", "min_contact_edges": 3},
        ],
    )
    assert draw_fail["state"] == "FAIL" and draw_fail["findings"][0]["frame"] == "f3"

    # Potion throw: f0-f2 attached (>=2), f2->f3 release boundary, f3-f4 detached (0 required!)
    potion_edges = {"f0": 4, "f1": 4, "f2": 3, "f3": 0, "f4": 0}
    potion_ivs = [
        {"start_frame": "f0", "end_frame": "f3", "state": "attached", "min_contact_edges": 2},
        {"start_frame": "f3", "end_frame": None, "state": "detached", "require_detached": True},
    ]
    assert evaluate_temporal_contact_intervals(fids, potion_edges, potion_ivs)["state"] == "PASS"
    potion_stuck = dict(potion_edges, f3=3)
    assert evaluate_temporal_contact_intervals(fids, potion_stuck, potion_ivs)["state"] == "FAIL"


def test_b20_sword_orientation_change_negative_case_for_mask_length_metrics():
    spec = load_spec(str(ROOT / "examples" / "player_rigged" / "anims" / "sword_slash" / "spec.json"), workspace_root=str(ROOT))
    frames = resolve_frames(spec)
    choreo = load_choreography(spec.dir / spec.choreography, anatomy_spec=spec.anatomy_spec, valid_frame_ids={rf.spec.id for rf in frames})
    grips = choreo["motion_contract"]["grip_contacts"]
    diag = extract_part_motion_diagnostics(spec, frames, grip_contracts=grips)

    assert diag["mask_extent_warning"] == "diagnostic_only_not_anatomy_truth"
    f0_sw = diag["frames"][0]["parts"]["sword"]
    f3_sw = diag["frames"][3]["parts"]["sword"]
    # B20 sword principal axis shrinks (~29%) when horizontal/foreshortened at f3,
    # yet area (82 -> 78) and grip contact remain intact -> NOT an anatomy defect!
    assert f0_sw["area_px"] == 82 and f3_sw["area_px"] == 78
    assert f3_sw["principal_axis_extent_px"] < f0_sw["principal_axis_extent_px"] * 0.75
    assert all(fr["grip_failures"] == [] for fr in diag["frames"])
