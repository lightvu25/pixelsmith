"""Tests for pixelsmith.rig25d (Task 9a): schema, 4 archetypes, keyframe poses, non-clamping IK, CLI."""
from __future__ import annotations

import copy
import json

import pytest

from pixelsmith.cli import main
from pixelsmith.palette import load_palette, to_hex
from pixelsmith.rig25d import (
    ARCHETYPES,
    RIG25D_SCHEMA,
    Rig25DError,
    init_rig25d,
    interpolate_pose,
    sample_action_poses,
    validate_rig25d,
)


# ---------------------------------------------------------------------------
# (a) 4 archetypes & default palette & closed-key starter pose tables
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("archetype", ARCHETYPES)
def test_init_all_four_archetypes_valid_and_default_sweetie16(archetype: str):
    assert set(ARCHETYPES) == {"humanoid", "heavy_boss", "quadruped", "slime_blob"}
    rig = init_rig25d(archetype=archetype)
    assert rig["schema"] == RIG25D_SCHEMA
    assert rig["archetype"] == archetype
    assert rig["canvas_size"] == [64, 64]

    expected_sweetie16 = [to_hex(c) for c in load_palette("sweetie16")]
    assert rig["palette"] == expected_sweetie16

    assert len(rig["actions"]) >= 4
    for action_name, keyframes in rig["actions"].items():
        assert 4 <= len(keyframes) <= 8, f"{archetype}.{action_name} must have 4-8 keyframes"
        for kf in keyframes:
            assert "torso_yaw_deg" in kf
            assert "torso_lean_deg" in kf
            assert "ik_targets" in kf
            assert isinstance(kf["ik_targets"], dict) and len(kf["ik_targets"]) >= 1

    rep = validate_rig25d(rig)
    assert rep["schema"] == RIG25D_SCHEMA
    assert rep["archetype"] == archetype
    assert rep["ik_ok"] is True
    assert rep["unreachable_count"] == 0
    assert len(rep["ik_diagnostics"]) >= 4
    assert all(d["constraints_status"] == "SATISFIED" for d in rep["ik_diagnostics"])


def test_init_custom_size_and_palette_scales_cleanly():
    custom_pal = [(10, 20, 30), (240, 240, 240)]
    rig = init_rig25d(archetype="humanoid", canvas_size=(32, 32), palette=custom_pal)
    assert rig["canvas_size"] == [32, 32]
    assert rig["palette"] == ["#0a141e", "#f0f0f0"]
    rep = validate_rig25d(rig)
    assert rep["ik_ok"] is True
    assert rep["unreachable_count"] == 0


# ---------------------------------------------------------------------------
# (b) Exact solve_two_bone_2d keys & zero silent IK clamping
# ---------------------------------------------------------------------------


def test_unreachable_hand_r_reports_beyond_max_reach_and_raw_residual():
    rig = init_rig25d(archetype="humanoid")
    rig["actions"]["idle"][0]["ik_targets"]["hand_r"] = [500.0, 500.0]

    rep = validate_rig25d(rig)
    assert rep["ik_ok"] is False
    assert rep["unreachable_count"] >= 1

    matches = [
        u
        for u in rep["ik_diagnostics"]
        if u["action"] == "idle" and u["frame_index"] == 0 and u["chain"] == "hand_r"
    ]
    assert len(matches) == 1
    u = matches[0]
    assert u["reachability_state"] == "BEYOND_MAX_REACH"
    assert u["constraints_status"] == "VIOLATED"
    assert u["raw_residual_px"] > 10.0
    assert tuple(u["requested_target"]) == (500.0, 500.0)


# ---------------------------------------------------------------------------
# (c) Negative fail-closed validation
# ---------------------------------------------------------------------------


def test_init_rejects_unknown_archetype_and_bad_inputs():
    with pytest.raises(Rig25DError):
        init_rig25d(archetype="mech_dragon")
    with pytest.raises(Rig25DError):
        init_rig25d(archetype="humanoid", canvas_size=(0, 64))
    with pytest.raises(Rig25DError):
        init_rig25d(archetype="humanoid", palette=[])


def test_validate_rejects_unknown_archetype():
    rig = init_rig25d(archetype="humanoid")
    rig["archetype"] = "centaur"
    with pytest.raises(Rig25DError):
        validate_rig25d(rig)


def test_validate_rejects_unknown_schema_keys():
    rig = init_rig25d(archetype="humanoid")
    bad_top = copy.deepcopy(rig)
    bad_top["unexpected_key"] = 123
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_top)

    bad_pose = copy.deepcopy(rig)
    bad_pose["actions"]["idle"][0]["extra_pose_field"] = True
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_pose)

    bad_chain = copy.deepcopy(rig)
    bad_chain["actions"]["idle"][0]["ik_targets"]["tail_tip"] = [0.0, 0.0]
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_chain)


@pytest.mark.parametrize("bad_key", ["approved", "approval_status", "approvalGate"])
def test_validate_rejects_approval_keys_anywhere(bad_key: str):
    rig = init_rig25d(archetype="humanoid")
    rig_top = copy.deepcopy(rig)
    rig_top[bad_key] = True
    with pytest.raises(Rig25DError):
        validate_rig25d(rig_top)

    rig_nested = copy.deepcopy(rig)
    rig_nested["actions"]["idle"][0][bad_key] = "yes"
    with pytest.raises(Rig25DError):
        validate_rig25d(rig_nested)


def test_validate_rejects_bad_schema_and_non_monotonic_timestamps():
    rig = init_rig25d(archetype="humanoid")
    bad_schema = copy.deepcopy(rig)
    bad_schema["schema"] = "pixelsmith-rig25d/99"
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_schema)

    bad_t = copy.deepcopy(rig)
    bad_t["actions"]["idle"][1]["t"] = 0.9
    bad_t["actions"]["idle"][2]["t"] = 0.2
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_t)


# ---------------------------------------------------------------------------
# (d) Pose interpolation helpers (ready for Part B)
# ---------------------------------------------------------------------------


def test_interpolate_and_sample_poses():
    rig = init_rig25d(archetype="humanoid")
    p0 = interpolate_pose(rig, "walk", 0.0)
    p_mid = interpolate_pose(rig, "walk", 0.5)
    assert "torso_yaw_deg" in p0 and "torso_lean_deg" in p0 and "ik_targets" in p0
    assert set(p_mid["ik_targets"].keys()) == set(rig["actions"]["walk"][0]["ik_targets"].keys())

    sampled = sample_action_poses(rig, "attack", 6)
    assert len(sampled) == 6

    with pytest.raises(Rig25DError):
        interpolate_pose(rig, "nonexistent_action", 0.5)


# ---------------------------------------------------------------------------
# (e) CLI: pixelsmith rig init + pixelsmith rig check
# ---------------------------------------------------------------------------


def test_cli_rig_init_and_check_roundtrip_and_rejections(tmp_path, capsys):
    rig_path = tmp_path / "hero_rig.json"
    rc = main(["rig", "init", str(rig_path), "--archetype", "heavy_boss", "--size", "48x48", "--palette", "pico8"])
    assert rc == 0
    assert rig_path.is_file()
    out = capsys.readouterr().out
    assert "pixelsmith-rig25d/1" in out

    # Valid rig check exits 0 and emits valid --json report
    assert main(["rig", "check", str(rig_path), "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["archetype"] == "heavy_boss"
    assert rep["ik_ok"] is True

    # Unreachable IK target exits non-zero (1) and surfaces BEYOND_MAX_REACH
    data = json.loads(rig_path.read_text(encoding="utf-8"))
    data["actions"]["idle"][0]["ik_targets"]["hand_r"] = [500.0, 500.0]
    bad_ik_path = tmp_path / "bad_ik.json"
    bad_ik_path.write_text(json.dumps(data), encoding="utf-8")
    rc_bad_ik = main(["rig", "check", str(bad_ik_path)])
    assert rc_bad_ik != 0
    assert "BEYOND_MAX_REACH" in capsys.readouterr().out

    # Schema-invalid / approval-key rig exits non-zero (2)
    data["approved"] = True
    bad_schema_path = tmp_path / "bad_schema.json"
    bad_schema_path.write_text(json.dumps(data), encoding="utf-8")
    rc_bad_schema = main(["rig", "check", str(bad_schema_path)])
    assert rc_bad_schema != 0
    assert "error:" in capsys.readouterr().err
