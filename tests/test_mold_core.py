"""Task 1 TDD tests — pixelsmith-mold/1 closed schema, 3-segment Bezier spine, child-propagated squash, IK, and 3D prop projection."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import ROOT
from pixelsmith.anatomy import SpecError, load_anatomy
from pixelsmith.anim import load_spec
from pixelsmith.layers import load_layers
from pixelsmith.mold import (
    FRAME_ROLES,
    MOLD_MODES,
    MOLD_SCHEMA,
    MoldError,
    MoldFrameBlueprint,
    load_mold_spec,
    solve_mold_kinematics,
    validate_mold_spec,
)


def _sample_humanoid_mold() -> dict:
    return {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "bounds_policy": "clip",
        "interpolation": "ease_in_out",
        "defaults": {
            "max_depth_px": 8.0,
            "mls_alpha": 1.5,
            "micro_normal_strength": 0.35,
        },
        "notes": "Unit test mold rig",
        "rig": {
            "spine": {
                "pelvis_xy": [64.0, 113.0],
                "mid_xy": [64.0, 93.0],
                "chest_xy": [64.0, 73.0],
                "parts": ["torso"],
                "pelvis_z": 0.0,
                "chest_z": 0.0,
                "stiffness": 1.0,
                "layer": "body",
            },
            "bones": {
                "neck": {
                    "parent": "spine:chest",
                    "rest_xy": [64.0, 70.0],
                    "part": "neck",
                    "layer": "body",
                    "kind": "soft",
                },
                "head_skull": {
                    "parent": "neck",
                    "rest_xy": [64.0, 62.0],
                    "part": "head",
                    "layer": "body",
                    "kind": "rigid",
                },
                "front_arm": {
                    "parent": "spine:chest",
                    "rest_xy": [70.0, 75.0],
                    "tip_xy": [84.0, 75.0],
                    "part": "front_arm",
                    "layer": "fg_weapon_arm",
                    "kind": "ik_limb",
                    "upper_length": 10.0,
                    "lower_length": 9.0,
                    "bend_sign": 1,
                },
                "sword": {
                    "parent": "front_arm",
                    "rest_xy": [84.0, 75.0],
                    "part": "sword",
                    "layer": "fg_weapon_arm",
                    "kind": "rigid_prop",
                    "length_px": 24.0,
                },
            },
            "landmarks": {
                "crown": {"xy": [64.0, 55.0], "bone": "head_skull"},
                "sword_tip": {"xy": [108.0, 75.0], "bone": "sword"},
            },
            "layer_base_z": {
                "body": 20,
                "fg_weapon_arm": 30,
            },
            "torso_z_ref": 20,
        },
        "keyframes": {
            "f0": {
                "role": "neutral",
            },
            "f1": {
                "role": "anticipation",
                "spine": {
                    "pelvis_pitch_deg": -8.0,
                    "chest_pitch_deg": 14.0,
                    "torso_yaw_deg": -15.0,
                },
                "bones": {
                    "front_arm": {"ik_target_xy": [80.0, 72.0]},
                    "sword": {"yaw_deg": -55.0},
                },
            },
            "f2": {
                "role": "impact_squash",
                "squash": {
                    "axis_deg": 90.0,
                    "factor": 0.78,
                    "anchor_xy": [64.0, 113.0],
                },
                "spine": {
                    "pelvis_pitch_deg": -10.0,
                    "chest_pitch_deg": 25.0,
                },
                "bones": {
                    "sword": {"yaw_deg": 55.0},
                },
            },
        },
    }


def test_mold_schema_validates_and_rejects_unknown_keys_and_approval_keys():
    assert MOLD_SCHEMA == "pixelsmith-mold/1"
    assert MOLD_MODES == ("master_cage25d",)
    assert FRAME_ROLES == (
        "neutral",
        "anticipation",
        "breakdown_smear",
        "impact_squash",
        "overshoot",
        "follow_through",
        "recovery",
    )
    assert issubclass(MoldError, SpecError)

    raw = _sample_humanoid_mold()
    validated = validate_mold_spec(raw)
    assert validated["schema"] == MOLD_SCHEMA
    assert validated["mode"] == "master_cage25d"
    assert validated["rig"]["torso_z_ref"] == 20
    assert validated["keyframes"]["f0"]["role"] == "neutral"
    # Validation is idempotent on normalized output
    assert validate_mold_spec(validated) == validated

    # attach_xy alias normalizes cleanly to rest_xy
    alias_raw = copy.deepcopy(raw)
    del alias_raw["rig"]["bones"]["neck"]["rest_xy"]
    alias_raw["rig"]["bones"]["neck"]["attach_xy"] = [64.0, 70.0]
    alias_val = validate_mold_spec(alias_raw)
    assert alias_val["rig"]["bones"]["neck"]["rest_xy"] == [64.0, 70.0]

    # Non-dict root & missing required fields
    with pytest.raises(MoldError) as exc_nondict:
        validate_mold_spec(["not", "a", "dict"])
    assert exc_nondict.value.code == "invalid-field-type"

    for req_key in ("schema", "mode", "rig", "keyframes"):
        missing = copy.deepcopy(raw)
        del missing[req_key]
        with pytest.raises(MoldError) as exc_miss:
            validate_mold_spec(missing)
        assert exc_miss.value.code == "invalid-spec-field"

    # Unknown top-level and nested keys (check_closed_keys -> unknown-schema-field)
    bad_top = copy.deepcopy(raw)
    bad_top["extra_top_key"] = 42
    with pytest.raises(MoldError) as exc_unk:
        validate_mold_spec(bad_top)
    assert exc_unk.value.code == "unknown-schema-field"

    bad_kf = copy.deepcopy(raw)
    bad_kf["keyframes"]["f0"]["mystery_pose"] = 1
    with pytest.raises(MoldError) as exc_unk_kf:
        validate_mold_spec(bad_kf)
    assert exc_unk_kf.value.code == "unknown-schema-field"

    bad_bone = copy.deepcopy(raw)
    bad_bone["rig"]["bones"]["neck"]["mystery_bone_prop"] = "x"
    with pytest.raises(MoldError) as exc_unk_bone:
        validate_mold_spec(bad_bone)
    assert exc_unk_bone.value.code == "unknown-schema-field"

    # Forbidden approval keys at root and nested levels
    for appr_key in ("approved", "approval_status", "approvalGate"):
        bad_appr_top = copy.deepcopy(raw)
        bad_appr_top[appr_key] = True
        with pytest.raises(MoldError) as exc_appr:
            validate_mold_spec(bad_appr_top)
        assert exc_appr.value.code == "ai-approval-field-forbidden"

        bad_appr_nested = copy.deepcopy(raw)
        bad_appr_nested["keyframes"]["f1"][appr_key] = "ok"
        with pytest.raises(MoldError) as exc_appr_n:
            validate_mold_spec(bad_appr_nested)
        assert exc_appr_n.value.code == "ai-approval-field-forbidden"

    # Invalid mode / schema / bounds_policy / interpolation / role
    bad_mode = copy.deepcopy(raw)
    bad_mode["mode"] = "sdf_magic_99"
    with pytest.raises(MoldError) as exc_mode:
        validate_mold_spec(bad_mode)
    assert exc_mode.value.code == "invalid-spec-field"

    bad_schema = copy.deepcopy(raw)
    bad_schema["schema"] = "pixelsmith-mold/99"
    with pytest.raises(MoldError) as exc_schema:
        validate_mold_spec(bad_schema)
    assert exc_schema.value.code == "invalid-spec-field"

    bad_bp = copy.deepcopy(raw)
    bad_bp["bounds_policy"] = "wrap"
    with pytest.raises(MoldError) as exc_bp:
        validate_mold_spec(bad_bp)
    assert exc_bp.value.code == "invalid-spec-field"

    bad_interp = copy.deepcopy(raw)
    bad_interp["interpolation"] = "bezier_elastic"
    with pytest.raises(MoldError) as exc_interp:
        validate_mold_spec(bad_interp)
    assert exc_interp.value.code == "invalid-spec-field"

    bad_role = copy.deepcopy(raw)
    bad_role["keyframes"]["f0"]["role"] = "mega_boom"
    with pytest.raises(MoldError) as exc_role:
        validate_mold_spec(bad_role)
    assert exc_role.value.code == "invalid-spec-field"

    # Boolean-as-number rejected (is_num_strict / is_int_strict)
    bad_bool_squash = copy.deepcopy(raw)
    bad_bool_squash["keyframes"]["f2"]["squash"]["factor"] = True
    with pytest.raises(MoldError) as exc_b1:
        validate_mold_spec(bad_bool_squash)
    assert exc_b1.value.code == "invalid-field-type"

    bad_bool_z = copy.deepcopy(raw)
    bad_bool_z["rig"]["torso_z_ref"] = False
    with pytest.raises(MoldError) as exc_b2:
        validate_mold_spec(bad_bool_z)
    assert exc_b2.value.code == "invalid-field-type"

    bad_bool_len = copy.deepcopy(raw)
    bad_bool_len["rig"]["bones"]["sword"]["length_px"] = True
    with pytest.raises(MoldError) as exc_b3:
        validate_mold_spec(bad_bool_len)
    assert exc_b3.value.code == "invalid-field-type"

    # Non-positive squash factor & scale
    for bad_factor in (0.0, -0.5, float("nan"), float("inf")):
        bad_sq = copy.deepcopy(raw)
        bad_sq["keyframes"]["f2"]["squash"]["factor"] = bad_factor
        with pytest.raises(MoldError):
            validate_mold_spec(bad_sq)

    bad_scale = copy.deepcopy(raw)
    bad_scale["keyframes"]["f1"]["bones"]["neck"] = {"scale_x": 0.0}
    with pytest.raises(MoldError):
        validate_mold_spec(bad_scale)

    # Unknown bone parent & cyclic bone parent
    bad_parent = copy.deepcopy(raw)
    bad_parent["rig"]["bones"]["neck"]["parent"] = "ghost_bone"
    with pytest.raises(MoldError) as exc_unk_p:
        validate_mold_spec(bad_parent)
    assert exc_unk_p.value.code == "unknown-reference-id"

    bad_self_cycle = copy.deepcopy(raw)
    bad_self_cycle["rig"]["bones"]["neck"]["parent"] = "neck"
    with pytest.raises(MoldError):
        validate_mold_spec(bad_self_cycle)

    bad_2cycle = copy.deepcopy(raw)
    bad_2cycle["rig"]["bones"]["neck"]["parent"] = "head_skull"
    bad_2cycle["rig"]["bones"]["head_skull"]["parent"] = "neck"
    with pytest.raises(MoldError):
        validate_mold_spec(bad_2cycle)


def test_three_segment_bezier_spine_flexion_and_child_propagated_squash():
    raw = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "spine": {
                "pelvis_xy": [64.0, 113.0],
                "mid_xy": [64.0, 93.0],
                "chest_xy": [64.0, 73.0],
                "parts": ["torso"],
                "layer": "body",
            },
            "bones": {
                "neck": {
                    "parent": "spine:chest",
                    "rest_xy": [64.0, 70.0],
                    "part": "neck",
                    "layer": "body",
                    "kind": "soft",
                },
                "head_skull": {
                    "parent": "neck",
                    "rest_xy": [64.0, 62.0],
                    "tip_xy": [64.0, 50.0],
                    "part": "head",
                    "layer": "body",
                    "kind": "rigid",
                },
                "front_shoulder": {
                    "parent": "spine:chest",
                    "rest_xy": [72.0, 76.0],
                    "part": "front_shoulder",
                    "layer": "fg_arm",
                    "kind": "soft",
                },
            },
        },
        "keyframes": {
            "f0": {"role": "neutral"},
            "f1": {
                "role": "impact_squash",
                "squash": {
                    "axis_deg": 90.0,
                    "factor": 0.78,
                    "anchor_xy": [64.0, 113.0],
                },
                "spine": {
                    "chest_pitch_deg": 25.0,
                    "pelvis_pitch_deg": -10.0,
                },
            },
        },
    }
    spec = validate_mold_spec(raw)
    bps = solve_mold_kinematics(spec, ["f0", "f1"], canvas_size=(128, 128))
    assert len(bps) == 2
    bp0, bp1 = bps[0], bps[1]
    assert isinstance(bp1, MoldFrameBlueprint)
    assert bp1.role == "impact_squash"

    # 3-segment Bezier spine sampled cleanly + flexion >= 15 deg
    assert len(bp1.spine_curve_2d) == 9
    assert bp0.spine_flex_deg == pytest.approx(0.0, abs=1e-6)
    assert bp1.spine_flex_deg >= 15.0

    # Volume-preserving squash matrix: det(M) == 1.0 and scale_along * scale_perp == 1.0
    torso_xf = bp1.part_transforms["torso"]
    assert torso_xf["scale_along"] == pytest.approx(0.78, abs=1e-4)
    assert torso_xf["scale_perp"] == pytest.approx(1.0 / 0.78, abs=1e-4)
    assert torso_xf["scale_along"] * torso_xf["scale_perp"] == pytest.approx(1.0, abs=1e-4)
    det_m = float(np.linalg.det(np.asarray(torso_xf["squash_matrix"], dtype=np.float64)))
    assert det_m == pytest.approx(1.0, abs=1e-6)

    # Child sockets translate downward with squashed torso and stay attached <= 1.0px (0.0px exact)
    for child_id in ("neck", "head_skull", "front_shoulder"):
        assert bp1.landmarks_2d[child_id][1] > bp0.landmarks_2d[child_id][1] + 5.0
        pt_c = bp1.part_transforms[child_id]
        dist_attach = math.hypot(
            pt_c["socket_xy"][0] - pt_c["parent_attach_xy"][0],
            pt_c["socket_xy"][1] - pt_c["parent_attach_xy"][1],
        )
        assert dist_attach <= 1.0

    # Rigid head_skull preserves its tip length (12px) and rigid scale=1.0 while translating with neck
    head_tip_dist = math.hypot(
        bp1.landmarks_2d["head_skull:tip"][0] - bp1.landmarks_2d["head_skull"][0],
        bp1.landmarks_2d["head_skull:tip"][1] - bp1.landmarks_2d["head_skull"][1],
    )
    assert head_tip_dist == pytest.approx(12.0, abs=1e-5)
    assert bp1.part_transforms["head_skull"]["scale_along"] == pytest.approx(1.0)
    assert bp1.part_transforms["head_skull"]["scale_perp"] == pytest.approx(1.0)

    # Negative check: propagate_children=False leaves child sockets at un-squashed bent coordinates
    raw_no_prop = copy.deepcopy(raw)
    raw_no_prop["keyframes"]["f1"]["squash"]["propagate_children"] = False
    bps_np = solve_mold_kinematics(validate_mold_spec(raw_no_prop), ["f0", "f1"], canvas_size=(128, 128))
    assert bps_np[1].landmarks_2d["head_skull"][1] < bp1.landmarks_2d["head_skull"][1] - 5.0


def test_3d_rigid_weapon_projection_length_and_z_crossing():
    raw = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "layer_base_z": {"torso": 20, "weapon": 30},
            "torso_z_ref": 20,
            "bones": {
                "sword": {
                    "rest_xy": [64.0, 70.0],
                    "length_px": 24.0,
                    "part": "sword",
                    "layer": "weapon",
                    "kind": "rigid_prop",
                }
            },
        },
        "keyframes": {
            "f0": {"role": "neutral", "bones": {"sword": {"yaw_deg": 0.0}}},
            "f1": {"role": "anticipation", "bones": {"sword": {"yaw_deg": -55.0}}},
            "f2": {"role": "breakdown_smear", "bones": {"sword": {"yaw_deg": 55.0}}},
            "f3": {"role": "overshoot", "bones": {"sword": {"yaw_deg": 0.0, "roll_deg": 45.0}}},
        },
    }
    spec = validate_mold_spec(raw)
    bps = solve_mold_kinematics(spec, ["f0", "f1", "f2", "f3"], canvas_size=(128, 128))
    bp0, bp1, bp2, bp3 = bps

    def _span(bp: MoldFrameBlueprint) -> float:
        p = bp.landmarks_2d["sword"]
        t = bp.landmarks_2d["sword:tip"]
        return math.hypot(t[0] - p[0], t[1] - p[1])

    assert _span(bp0) == pytest.approx(24.0, abs=0.5)
    assert bp0.layer_z_override == {}

    expected_span_55 = 24.0 * math.cos(math.radians(55.0))
    assert _span(bp1) == pytest.approx(expected_span_55, abs=0.5)
    assert bp1.landmarks_3d["sword:tip"][2] < 0.0
    assert bp1.layer_z_override["weapon"] < 20

    assert _span(bp2) == pytest.approx(expected_span_55, abs=0.5)
    assert bp2.landmarks_3d["sword:tip"][2] > 0.0
    assert bp2.layer_z_override["weapon"] > 20

    # Pure in-plane roll keeps full 24px 2D length
    assert _span(bp3) == pytest.approx(24.0, abs=0.5)


def test_two_bone_ik_limb_integration():
    raw = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "spine": {
                "pelvis_xy": [64.0, 100.0],
                "mid_xy": [64.0, 86.0],
                "chest_xy": [64.0, 72.0],
                "parts": ["torso"],
            },
            "bones": {
                "arm_r": {
                    "parent": "spine:chest",
                    "rest_xy": [64.0, 72.0],
                    "tip_xy": [82.0, 72.0],
                    "kind": "ik_limb",
                    "upper_length": 12.0,
                    "lower_length": 10.0,
                    "bend_sign": 1,
                }
            },
        },
        "keyframes": {
            "f0": {"bones": {"arm_r": {"ik_target_xy": [78.0, 80.0]}}},
            "f1": {
                "squash": {"axis_deg": 90.0, "factor": 0.80, "anchor_xy": [64.0, 100.0]},
                "bones": {"arm_r": {"ik_target_xy": [78.0, 88.0]}},
            },
            "f2": {"bones": {"arm_r": {"ik_target_xy": [200.0, 200.0]}}},
        },
    }
    spec = validate_mold_spec(raw)
    bp0, bp1, bp2 = solve_mold_kinematics(spec, ["f0", "f1", "f2"], canvas_size=(128, 128))

    for bp in (bp0, bp1):
        sh = bp.landmarks_2d["arm_r"]
        el = bp.landmarks_2d["arm_r:elbow"]
        wr = bp.landmarks_2d["arm_r:tip"]
        assert math.hypot(el[0] - sh[0], el[1] - sh[1]) == pytest.approx(12.0, abs=1e-5)
        assert math.hypot(wr[0] - el[0], wr[1] - el[1]) == pytest.approx(10.0, abs=1e-5)

    assert bp0.landmarks_2d["arm_r:tip"] == pytest.approx((78.0, 80.0), abs=1e-5)
    assert bp1.landmarks_2d["arm_r"][1] > bp0.landmarks_2d["arm_r"][1]  # squashed shoulder lowered
    assert bp2.part_transforms["arm_r"]["ik_result"]["reachability_state"] == "BEYOND_MAX_REACH"


def test_part_velocities_2d_finite_difference():
    raw = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "spine": {
                "pelvis_xy": [32.0, 50.0],
                "mid_xy": [32.0, 40.0],
                "chest_xy": [32.0, 30.0],
                "parts": ["torso"],
            },
            "bones": {
                "head": {
                    "parent": "spine:chest",
                    "rest_xy": [32.0, 24.0],
                    "part": "head",
                    "kind": "rigid",
                },
                "sword": {
                    "rest_xy": [40.0, 34.0],
                    "length_px": 16.0,
                    "part": "sword",
                    "kind": "rigid_prop",
                },
            },
        },
        "keyframes": {
            "f0": {"role": "neutral"},
            "f1": {"bones": {"head": {"dx": 6.0, "dy": -4.0}, "sword": {"dx": 8.0, "dy": 2.0}}},
            "f2": {"bones": {"head": {"dx": 10.0, "dy": 0.0}, "sword": {"dx": 14.0, "dy": -4.0}}},
        },
    }
    bps = solve_mold_kinematics(validate_mold_spec(raw), ["f0", "f1", "f2"], canvas_size=(64, 64))
    assert bps[0].part_velocities_2d["head"] == (0.0, 0.0)
    assert bps[0].part_velocities_2d["sword"] == (0.0, 0.0)
    assert bps[0].smear_masks == {}
    assert bps[0].analytic_normals is None

    assert bps[1].part_velocities_2d["head"] == pytest.approx((6.0, -4.0), abs=1e-6)
    assert bps[2].part_velocities_2d["head"] == pytest.approx((4.0, 4.0), abs=1e-6)
    assert bps[1].part_velocities_2d["sword"] == pytest.approx((8.0, 2.0), abs=1e-6)
    assert bps[2].part_velocities_2d["sword"] == pytest.approx((6.0, -6.0), abs=1e-6)


def test_keyframe_interpolation_linear_ease_in_out_and_snap():
    base_raw = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "bones": {
                "head": {"rest_xy": [32.0, 32.0], "kind": "soft", "part": "head"},
            }
        },
        "keyframes": {
            "f1": {
                "squash": {"axis_deg": 90.0, "factor": 1.0, "anchor_xy": [32.0, 48.0]},
                "bones": {"head": {"dx": 0.0}},
            },
            "f5": {
                "squash": {"axis_deg": 90.0, "factor": 0.64, "anchor_xy": [32.0, 48.0]},
                "bones": {"head": {"dx": 20.0}},
            },
        },
    }
    fids = ["f0", "f1", "f2", "f3", "f4", "f5", "f6"]

    raw_lin = copy.deepcopy(base_raw)
    raw_lin["interpolation"] = "linear"
    bps_lin = solve_mold_kinematics(validate_mold_spec(raw_lin), fids, canvas_size=(64, 64))

    raw_ease = copy.deepcopy(base_raw)
    raw_ease["interpolation"] = "ease_in_out"
    bps_ease = solve_mold_kinematics(validate_mold_spec(raw_ease), fids, canvas_size=(64, 64))

    raw_snap = copy.deepcopy(base_raw)
    raw_snap["interpolation"] = "snap"
    bps_snap = solve_mold_kinematics(validate_mold_spec(raw_snap), fids, canvas_size=(64, 64))

    # f0 holds first keyframe (f1), f6 holds last keyframe (f5)
    assert bps_lin[0].landmarks_2d["head"][0] == pytest.approx(32.0)
    assert bps_lin[6].landmarks_2d["head"][0] == pytest.approx(52.0)

    # Quarter step f2 (t = 0.25)
    assert bps_lin[2].landmarks_2d["head"][0] == pytest.approx(37.0)  # 32 + 5
    assert bps_ease[2].landmarks_2d["head"][0] == pytest.approx(32.0 + 20.0 * 0.15625)  # smoothstep(0.25)
    assert bps_snap[2].landmarks_2d["head"][0] == pytest.approx(32.0)  # snapped to f1 until f5

    # Half step f3 (t = 0.5): log-space squash sqrt(1.0 * 0.64) == 0.80
    assert bps_lin[3].landmarks_2d["head"][0] == pytest.approx(42.0)
    assert bps_ease[3].landmarks_2d["head"][0] == pytest.approx(42.0)
    assert bps_snap[3].landmarks_2d["head"][0] == pytest.approx(32.0)
    assert bps_lin[3].part_transforms["head"]["scale_along"] == pytest.approx(0.80, abs=1e-5)

    # Target keyframe f5 exact across all modes
    assert bps_snap[5].landmarks_2d["head"][0] == pytest.approx(52.0)


def test_load_mold_spec_file_and_cross_validation(tmp_path: Path):
    pr = ROOT / "examples" / "player_rigged"
    spec = load_spec(str(pr / "anims" / "sword_slash" / "spec.json"), workspace_root=str(ROOT))
    anat = load_anatomy(str(pr / "anatomy.json"), workspace_root=str(ROOT))
    layers = load_layers(str(pr / "layers.json"), workspace_root=str(ROOT), anatomy_spec=anat)

    # Simulate Task 4 FrameSpec.role inheritance on a lightweight mock frame
    mock_spec = SimpleNamespace(
        frames=[
            SimpleNamespace(id=fs.id, role="impact_squash" if idx == 1 else "neutral")
            for idx, fs in enumerate(spec.frames)
        ]
    )

    f0_id = spec.frames[0].id
    f1_id = spec.frames[1].id
    valid_mold = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "spine": {
                "pelvis_xy": [32.0, 44.0],
                "mid_xy": [32.0, 34.0],
                "chest_xy": [32.0, 24.0],
                "parts": ["torso"],
                "layer": "body",
            },
            "bones": {
                "sword": {
                    "parent": "spine:chest",
                    "rest_xy": [38.0, 28.0],
                    "part": "sword",
                    "layer": "fg_weapon_arm",
                    "kind": "rigid_prop",
                    "length_px": 18.0,
                }
            },
        },
        "keyframes": {
            f0_id: {"role": "neutral"},
            f1_id: {"bones": {"sword": {"yaw_deg": 35.0}}},
        },
    }
    mold_path = tmp_path / "mold.json"
    mold_path.write_text(json.dumps(valid_mold), encoding="utf-8")

    loaded = load_mold_spec(mold_path, spec=mock_spec, anatomy_spec=anat, layers_spec=layers)
    assert loaded["rig"]["layer_base_z"] == {"bg_scarf_arm": 10, "body": 20, "fg_weapon_arm": 30}
    assert loaded["rig"]["torso_z_ref"] == 20
    assert loaded["keyframes"][f1_id]["role"] == "impact_squash"

    # Missing file & malformed JSON
    with pytest.raises(MoldError) as exc_missing:
        load_mold_spec(tmp_path / "does_not_exist.json")
    assert exc_missing.value.code == "missing-referenced-file"

    bad_json_p = tmp_path / "bad.json"
    bad_json_p.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(MoldError) as exc_json:
        load_mold_spec(bad_json_p)
    assert exc_json.value.code == "invalid-spec-field"

    # Cross-validation failures against anatomy_spec, layers_spec, and spec.frames
    bad_part = copy.deepcopy(valid_mold)
    bad_part["rig"]["bones"]["sword"]["part"] = "nonexistent_part"
    with pytest.raises(MoldError) as exc_p:
        validate_mold_spec(bad_part, anatomy_spec=anat)
    assert exc_p.value.code == "unknown-reference-id"

    bad_layer = copy.deepcopy(valid_mold)
    bad_layer["rig"]["bones"]["sword"]["layer"] = "nonexistent_layer"
    with pytest.raises(MoldError) as exc_l:
        validate_mold_spec(bad_layer, layers_spec=layers)
    assert exc_l.value.code == "unknown-reference-id"

    bad_frame = copy.deepcopy(valid_mold)
    bad_frame["keyframes"]["f999"] = {"role": "neutral"}
    with pytest.raises(MoldError) as exc_f:
        validate_mold_spec(bad_frame, spec=spec)
    assert exc_f.value.code == "unknown-reference-id"


def test_ik_limb_non_horizontal_rest_delta_rotation_for_child_prop():
    raw = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "bones": {
                "arm_r": {
                    "rest_xy": [64.0, 72.0],
                    "tip_xy": [64.0, 92.0],  # hanging downward (+90 deg)
                    "kind": "ik_limb",
                    "upper_length": 12.0,
                    "lower_length": 8.0,
                    "bend_sign": 1,
                },
                "sword": {
                    "parent": "arm_r",
                    "rest_xy": [64.0, 92.0],
                    "kind": "rigid_prop",
                    "length_px": 20.0,
                },
            }
        },
        "keyframes": {
            "f0": {"role": "neutral"},
            # Exact rest pose with explicit ik_target_xy: must produce 0 deg delta on child sword
            "f1": {"bones": {"arm_r": {"ik_target_xy": [64.0, 92.0]}}},
            # Swing arm forward horizontally (+X, 0 deg world = -90 deg delta from +90 deg rest)
            "f2": {"bones": {"arm_r": {"ik_target_xy": [84.0, 72.0]}}},
        },
    }
    bp0, bp1, bp2 = solve_mold_kinematics(validate_mold_spec(raw), ["f0", "f1", "f2"], canvas_size=(128, 128))

    # f0 (no ik_target_xy) and f1 (ik_target_xy at exact rest pose) must match cleanly
    assert bp0.landmarks_2d["sword"] == pytest.approx((64.0, 92.0), abs=1e-5)
    assert bp0.landmarks_2d["sword:tip"] == pytest.approx((84.0, 92.0), abs=1e-5)
    assert bp1.landmarks_2d["sword"] == pytest.approx((64.0, 92.0), abs=1e-5)
    assert bp1.landmarks_2d["sword:tip"] == pytest.approx((84.0, 92.0), abs=1e-5)
    assert bp1.part_transforms["sword"]["rot_deg"] == pytest.approx(0.0, abs=1e-5)

    # f2 swings -90 deg in screen coords (+X -> -Y)
    assert bp2.landmarks_2d["sword"] == pytest.approx((84.0, 72.0), abs=1e-5)
    assert bp2.landmarks_2d["sword:tip"] == pytest.approx((84.0, 52.0), abs=1e-5)
    assert bp2.part_transforms["sword"]["rot_deg"] == pytest.approx(-90.0, abs=1e-5)


def test_ik_limb_omitted_tip_xy_uses_total_reach_asymmetric_src_pts_and_tip_anchor():
    raw = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "bones": {
                "arm_no_tip": {
                    "rest_xy": [64.0, 72.0],
                    "kind": "ik_limb",
                    "upper_length": 12.0,
                    "lower_length": 8.0,
                    "bend_sign": 1,
                },
                "shield": {
                    "parent": "arm_no_tip",
                    "rest_xy": [84.0, 72.0],  # 64 + (12 + 8) -> attached at implicit rest tip
                    "kind": "rigid_prop",
                    "length_px": 10.0,
                },
                "arm_asym_tip": {
                    "rest_xy": [64.0, 72.0],
                    "tip_xy": [82.0, 72.0],
                    "kind": "ik_limb",
                    "upper_length": 12.0,
                    "lower_length": 10.0,
                    "bend_sign": 1,
                },
            }
        },
        "keyframes": {
            "f0": {
                "bones": {
                    "arm_no_tip": {"ik_target_xy": [64.0, 92.0]},
                    "arm_asym_tip": {"ik_target_xy": [78.0, 80.0]},
                }
            }
        },
    }
    [bp0] = solve_mold_kinematics(validate_mold_spec(raw), ["f0"], canvas_size=(128, 128))

    # Omitted tip_xy defaults rest_tip to (64 + 12 + 8, 72) = (84, 72) and elbow frac l1/(l1+l2)=0.6 -> (76, 72)
    src_no_tip = bp0.part_transforms["arm_no_tip"]["src_pts"]
    assert src_no_tip[0] == pytest.approx([64.0, 72.0], abs=1e-5)
    assert src_no_tip[1] == pytest.approx([76.0, 72.0], abs=1e-5)
    assert src_no_tip[2] == pytest.approx([84.0, 72.0], abs=1e-5)

    # Child attached at implicit total-reach tip follows solved wrist + +90 deg delta
    assert bp0.part_transforms["shield"]["parent_attach_xy"] == pytest.approx([64.0, 92.0], abs=1e-5)
    assert bp0.landmarks_2d["shield"] == pytest.approx((64.0, 92.0), abs=1e-5)
    assert bp0.landmarks_2d["shield:tip"] == pytest.approx((64.0, 102.0), abs=1e-5)

    # Explicit asymmetric tip_xy=[82, 72] uses l1/(l1+l2)=12/22, not midpoint 0.5
    src_asym = bp0.part_transforms["arm_asym_tip"]["src_pts"]
    expected_elbow_x = 64.0 + (12.0 / 22.0) * (82.0 - 64.0)
    assert src_asym[1] == pytest.approx([expected_elbow_x, 72.0], abs=1e-5)
    assert src_asym[2] == pytest.approx([82.0, 72.0], abs=1e-5)


def test_named_landmarks_on_ik_limb_track_solved_elbow_tip_and_forearm_rotation():
    """Issue #8: @landmark targets on ik_limb forearm/tip track solved IK final_tip_xy & tip_rot_deg."""
    raw = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "bones": {
                "arm_r": {
                    "rest_xy": [64.0, 72.0],
                    "tip_xy": [84.0, 72.0],
                    "kind": "ik_limb",
                    "upper_length": 12.0,
                    "lower_length": 8.0,
                    "bend_sign": 1,
                }
            },
            "landmarks": {
                "shoulder_pt": {"xy": [64.0, 72.0], "bone": "arm_r"},
                "bicep_mid": {"xy": [70.0, 72.0], "bone": "arm_r"},
                "elbow_pt": {"xy": [76.0, 72.0], "bone": "arm_r"},
                "forearm_mid": {"xy": [80.0, 72.0], "bone": "arm_r"},
                "wrist_pt": {"xy": [84.0, 72.0], "bone": "arm_r"},
            },
        },
        "keyframes": {
            "f0": {"role": "neutral"},
            "f1": {"bones": {"arm_r": {"ik_target_xy": [74.0, 82.0]}}},
        },
    }
    _bp0, bp1 = solve_mold_kinematics(validate_mold_spec(raw), ["f0", "f1"], canvas_size=(128, 128))
    sh = bp1.landmarks_2d["arm_r"]
    el = bp1.landmarks_2d["arm_r:elbow"]
    wr = bp1.landmarks_2d["arm_r:tip"]
    assert bp1.landmarks_2d["shoulder_pt"] == pytest.approx(sh, abs=1e-5)
    assert bp1.landmarks_2d["bicep_mid"] == pytest.approx((0.5 * (sh[0] + el[0]), 0.5 * (sh[1] + el[1])), abs=1e-5)
    assert bp1.landmarks_2d["elbow_pt"] == pytest.approx(el, abs=1e-5)
    assert bp1.landmarks_2d["forearm_mid"] == pytest.approx((0.5 * (el[0] + wr[0]), 0.5 * (el[1] + wr[1])), abs=1e-5)
    assert bp1.landmarks_2d["wrist_pt"] == pytest.approx(wr, abs=1e-5)


def test_validate_bones_rejects_spine_id_and_resolve_z_avoids_explicit_override_collision():
    """Minor #7: bone id 'spine' is rejected and _resolve_layer_z_overrides seeds explicit_z_overrides."""
    from pixelsmith.mold import _resolve_layer_z_overrides

    raw_spine_bone = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "rig": {
            "bones": {
                "spine": {"rest_xy": [32.0, 32.0], "kind": "soft"},
            }
        },
        "keyframes": {"f0": {"role": "neutral"}},
    }
    with pytest.raises(MoldError) as exc_sp:
        validate_mold_spec(raw_spine_bone)
    assert exc_sp.value.code == "invalid-spec-field"

    # weapon crosses behind torso_z_ref=20 while explicit_z_overrides puts cape at z=10
    resolved_z = _resolve_layer_z_overrides(
        layer_z_candidates={"weapon": [(-15.0, 0.0)]},
        explicit_z_overrides={"cape": 10},
        layer_base_z={"body": 20, "weapon": 30, "cape": 5},
        torso_z_ref=20,
    )
    assert resolved_z["cape"] == 10
    assert resolved_z["weapon"] < 20 and resolved_z["weapon"] != 10
