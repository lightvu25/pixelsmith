"""Wave 4 tests — Choreography V1 (`pixelsmith-choreography/1`), V1 Phase Guard & Action Contracts."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from conftest import ROOT
from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.choreo import (
    CHOREO_SCHEMA,
    ChoreoError,
    evaluate_choreo_qa,
    init_choreography,
    load_choreography,
    validate_choreography,
    write_silhouette_strip,
)

PILOT_B17 = ROOT / "evals" / "benchmark_v3" / "pilot_12" / "B17"
PILOT_B23 = ROOT / "evals" / "benchmark_v3" / "pilot_12" / "B23"
TREE_OLD_LAYERED = ROOT / "examples" / "tree_enemy" / "anims" / "claw_reach_layered" / "spec.json"


def _base_b17_choreo(action_class: str = "slash", trajectory_kind: str = "arc", **mc_extra) -> dict:
    mc = {"trajectory_kind": trajectory_kind}
    mc.update(mc_extra)
    return {
        "schema": CHOREO_SCHEMA,
        "spec": "spec.json",
        "anatomy": "anatomy.json",
        "action_class": action_class,
        "motion_mode": "hybrid_discrete",
        "motion_contract": mc,
        "part_roles": {"arm": "primary_driver", "body": "supporting", "head": "supporting"},
        "beats": [
            {"frame_id": "f0", "phase": "neutral"},
            {"frame_id": "f1", "phase": "strike"},
        ],
    }


@pytest.mark.parametrize("bad_phase", ["impact", "Impact", "IMPACT"])
def test_choreo_explicitly_rejects_impact_phase(bad_phase: str):
    c = _base_b17_choreo()
    c["beats"][1]["phase"] = bad_phase
    with pytest.raises(ChoreoError) as exc:
        validate_choreography(c)
    assert exc.value.code == "forbidden-impact-phase"


def test_choreo_explicitly_rejects_impact_field_and_auto_rotation():
    c_key = _base_b17_choreo()
    c_key["impact"] = {"frame": "f1"}
    with pytest.raises(ChoreoError) as exc:
        validate_choreography(c_key)
    assert exc.value.code == "forbidden-impact-phase"

    c_rot = _base_b17_choreo()
    c_rot["motion_mode"] = "auto_rotate"
    with pytest.raises(ChoreoError) as exc2:
        validate_choreography(c_rot)
    assert exc2.value.code == "forbidden-motion-mode"

    c_app = _base_b17_choreo()
    c_app["approved"] = True
    with pytest.raises(ChoreoError):
        validate_choreography(c_app)


def test_action_specific_contracts_slash_vs_stoic_cast_vs_linear_thrust():
    spec = load_spec(str(PILOT_B17 / "spec.json"), workspace_root=str(ROOT))
    frames = resolve_frames(spec)

    # 1. Frozen-torso slash (body/head stay 0px moved) FAILS body-participation!
    c_slash = _base_b17_choreo(action_class="slash", trajectory_kind="arc", body_participation_min=0.50)
    r_slash = evaluate_choreo_qa(c_slash, spec, frames)
    assert any(f["code"] == "body-participation" for f in r_slash["findings"])

    # 2. Stoic spell-caster (B24 archetype, body_participation_min=0.0) PASSES without torso lean!
    c_stoic = _base_b17_choreo(action_class="stoic_cast", trajectory_kind="minimal", body_participation_min=0.0)
    r_stoic = evaluate_choreo_qa(c_stoic, spec, frames)
    assert r_stoic["tier2_state"] == "PASS"
    assert r_stoic["tier3_state"] == "PASS"

    # 3. Linear spear thrust (B22 archetype, trajectory_kind="linear") PASSES without requiring a slash arc!
    c_thrust = _base_b17_choreo(action_class="thrust", trajectory_kind="linear", body_participation_min=0.0)
    r_thrust = evaluate_choreo_qa(c_thrust, spec, frames)
    assert r_thrust["tier2_state"] == "PASS"
    assert not any(f["code"] == "arc-continuity" for f in r_thrust["findings"])


def test_near_static_claw_reach_fails_pose_distinctness():
    spec = load_spec(str(TREE_OLD_LAYERED), workspace_root=str(ROOT))
    frames = resolve_frames(spec)
    c = init_choreography(spec=spec, anatomy_rel="../../anatomy.json", action_class="claw_swipe")
    c["motion_contract"]["expected_key_iou_max"] = 0.92
    rep = evaluate_choreo_qa(c, spec, frames)
    assert rep["metrics"]["min_active_iou_vs_f0"] > 0.95
    assert any(f["code"] == "pose-distinctness" for f in rep["findings"])


def test_pin_violation_and_off_action_budget_negative():
    spec = load_spec(str(PILOT_B17 / "spec.json"), workspace_root=str(ROOT))
    frames = resolve_frames(spec)
    # Mark moving 'arm' as pinned_anchor -> FAIL [choreo-pin-violation]
    c_pin = _base_b17_choreo()
    c_pin["part_roles"]["arm"] = "pinned_anchor"
    r_pin = evaluate_choreo_qa(c_pin, spec, frames)
    assert r_pin["tier2_state"] == "FAIL"
    assert any(f["code"] == "choreo-pin-violation" for f in r_pin["findings"])

    # Mark f1 as recovery with arm in off_action_quiet_parts (budget=0) -> FAIL [choreo-off-action-budget]
    c_q = _base_b17_choreo(off_action_quiet_parts=["arm"], off_action_max_px=0)
    c_q["beats"][1]["phase"] = "recovery"
    r_q = evaluate_choreo_qa(c_q, spec, frames)
    assert r_q["tier2_state"] == "FAIL"
    assert any(f["code"] == "choreo-off-action-budget" for f in r_q["findings"])


def test_held_out_quadruped_b23_cross_rig_generalization(tmp_path: Path):
    spec = load_spec(str(PILOT_B23 / "spec.json"), workspace_root=str(ROOT))
    frames = resolve_frames(spec)
    c = init_choreography(spec=spec, anatomy_rel="anatomy.json", action_class="walk")
    c["motion_contract"]["body_participation_min"] = 0.0
    rep = evaluate_choreo_qa(c, spec, frames)
    assert rep["tier2_state"] == "PASS"
    sil = write_silhouette_strip(frames, tmp_path / "b23_silhouettes.png", scale=3, choreo=c)
    assert sil.is_file() and sil.stat().st_size > 200


def test_b20_sword_foreshortening_passes_choreo_qa_without_length_false_positive():
    b20_dir = ROOT / "examples" / "player_rigged" / "anims" / "sword_slash"
    spec = load_spec(str(b20_dir / "spec.json"), workspace_root=str(ROOT))
    frames = resolve_frames(spec)
    choreo = load_choreography(b20_dir / "choreography.json", anatomy_spec=spec.anatomy_spec, valid_frame_ids={rf.spec.id for rf in frames})
    rep = evaluate_choreo_qa(choreo, spec, frames)
    assert rep["tier2_state"] == "PASS"
    assert rep["tier3_state"] == "PASS"
    assert rep["findings"] == []


def test_choreo_hold_emphasis_and_whole_sequence_grip_vs_interval_contrast(tmp_path: Path):
    import shutil
    from pixelsmith.kinematics import evaluate_temporal_contact_intervals
    from pixelsmith.qa import check_grip_contracts

    work = tmp_path / "rig_choreo"
    shutil.copytree(ROOT / "examples" / "player_rigged", work)
    ss_dir = work / "anims" / "sword_slash"
    # Intentional hold / approach scenario: in f1 (beat phase='neutral' / 'anticipation' approach), detach sword
    f1_p = ss_dir / "f1.patch"
    f1_p.write_text(
        f1_p.read_text(encoding="utf-8") + "\nlayer fg_weapon_arm\nmove_part sword by 6,-5 --self-only\n",
        encoding="utf-8",
    )
    spec = load_spec(str(ss_dir / "spec.json"), workspace_root=str(work))
    frames = resolve_frames(spec)
    choreo = load_choreography(ss_dir / "choreography.json", anatomy_spec=spec.anatomy_spec, valid_frame_ids={rf.spec.id for rf in frames})
    # Current closed V1 choreo evaluates grip_contacts across ALL frames -> flags f1!
    rep = evaluate_choreo_qa(choreo, spec, frames)
    assert rep["tier2_state"] == "FAIL"
    assert any(f["code"] == "grip-contact-insufficient" and f.get("frame") == "f1" for f in rep["findings"])

    # Meanwhile derived interval-scoped contact evaluation distinguishes approach [f0, f2) from maintained [f2, None)
    edges_by_frame = {}
    anat = spec.anatomy_spec
    for rf in frames:
        pgrid = rf.m2_state.stack.comp_part
        gf, metrics = check_grip_contracts(
            pgrid, anat.part_names, [{"hand_part": "front_arm", "prop_part": "sword", "min_contact_edges": 3}], frame_id=rf.spec.id
        )
        edges_by_frame[rf.spec.id] = 0 if gf else 3
    iv_rep = evaluate_temporal_contact_intervals(
        [rf.spec.id for rf in frames],
        edges_by_frame,
        [
            {"start_frame": "f0", "end_frame": "f2", "state": "approach"},
            {"start_frame": "f2", "end_frame": None, "state": "grip", "min_contact_edges": 3},
        ],
    )
    assert iv_rep["state"] == "PASS"
