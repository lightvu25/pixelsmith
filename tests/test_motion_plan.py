"""Wave 0 tests — `pixelsmith-motion-plan/1` schema, MotionEvalContext, and ReferenceBrief."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import ROOT
from pixelsmith.anatomy import load_anatomy
from pixelsmith.anim import load_spec
from pixelsmith.motion_plan import (
    MOTION_PLAN_SCHEMA,
    MotionEvalContext,
    MotionPlanError,
    check_rigid_material_vetoes,
    load_motion_plan,
    save_motion_plan,
    validate_motion_plan,
)
from pixelsmith.ref_intel import build_reference_brief


def _sample_scarf_plan(*, omega0: float = 15.0, zeta_rel: float = 0.18, zeta_drag: float = 0.20, recurrence: str = "one_shot") -> dict:
    return {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "motion_layers": ["primary", "secondary_follow_through"],
        "part_compliance": {
            "torso": {"class": "rigid_skeleton", "layer": "body"},
            "scarf": {"class": "flexible_drape", "anchor_part": "torso", "layer": "bg_scarf_arm"},
        },
        "operators": [
            {
                "id": "op_scarf_spring",
                "kind": "spring_follow",
                "layer": "secondary_follow_through",
                "part": "scarf",
                "driver_part": "torso",
                "axis": "y",
                "omega0": omega0,
                "zeta_rel": zeta_rel,
                "zeta_drag": zeta_drag,
                "gain": 1.6,
                "max_disp_px": 2,
                "hysteresis_px": 0.25,
                "dt_q_ms": 5.0,
                "dt_max_ms": 5.0,
                "events": [
                    {
                        "trigger_event": "hit",
                        "amp": -340.0,
                        "tau_s": 0.09,
                        "recurrence": recurrence,
                    }
                ],
            },
            {
                "id": "op_scarf_shear",
                "kind": "anchored_shear",
                "layer": "secondary_follow_through",
                "part": "scarf",
                "target_layer": "bg_scarf_arm",
                "axis": "y",
                "anchor_edge": "right",
                "anchor_lock_lines": 3,
                "curve": "quadratic",
                "source_spring_id": "op_scarf_spring",
                "layer_collision": "forbid",
            },
        ],
    }


def test_wave0_valid_player_rigged_scarf_plan(tmp_path: Path):
    pr = ROOT / "examples" / "player_rigged"
    spec = load_spec(str(pr / "anims" / "sword_slash" / "spec.json"), workspace_root=str(ROOT))
    vp = json.loads((pr / "visual_plan.json").read_text(encoding="utf-8"))
    raw = _sample_scarf_plan(recurrence="one_shot")
    out_p = save_motion_plan(raw, tmp_path / "motion_plan.json")
    loaded = load_motion_plan(
        out_p,
        spec=spec,
        visual_plan=vp,
        anatomy_spec=spec.anatomy_spec,
        layers_spec=spec.layers_spec,
    )
    assert loaded["schema"] == MOTION_PLAN_SCHEMA
    assert loaded["operators"][1]["axis"] == "y"
    assert loaded["operators"][1]["anchor_edge"] == "right"
    assert loaded["operators"][1]["anchor_lock_lines"] == 3


def test_wave0_closed_keys_and_approval_keys_rejected():
    bad_extra = _sample_scarf_plan()
    bad_extra["unknown_key"] = 123
    with pytest.raises(MotionPlanError, match="unknown-schema-field"):
        validate_motion_plan(bad_extra)

    bad_appr = _sample_scarf_plan()
    bad_appr["approved"] = True
    with pytest.raises(MotionPlanError):
        validate_motion_plan(bad_appr)


def test_wave0_rigid_material_veto_and_override():
    pr = ROOT / "examples" / "player_rigged"
    vp = json.loads((pr / "visual_plan.json").read_text(encoding="utf-8"))
    anat = load_anatomy(str(pr / "anatomy.json"), workspace_root=str(ROOT))

    # `sword` is surface_class="metal" in player_rigged/visual_plan.json
    bad = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [
            {
                "id": "bend_sword",
                "kind": "anchored_shear",
                "part": "sword",
                "axis": "y",
                "anchor_edge": "left",
                "anchor_lock_lines": 2,
                "frame_q": {"f0": 0},
            }
        ],
    }
    findings, indet = check_rigid_material_vetoes(bad, vp)
    assert len(findings) == 1 and findings[0]["code"] == "material-deform-violation" and indet == []
    with pytest.raises(MotionPlanError) as exc:
        validate_motion_plan(bad, visual_plan=vp, anatomy_spec=anat, strict_rigid_veto=True)
    assert exc.value.code == "material-deform-violation"

    # With explicit override + reason -> allowed
    ok = json.loads(json.dumps(bad))
    ok["operators"][0]["allow_rigid_override"] = True
    ok["operators"][0]["reason"] = "stylized smear bend"
    validate_motion_plan(ok, visual_plan=vp, anatomy_spec=anat, strict_rigid_veto=True)

    # Missing visual_plan -> INDETERMINATE, never silent PASS
    f2, ind2 = check_rigid_material_vetoes(bad, None)
    assert f2 == [] and len(ind2) == 1 and ind2[0]["check"] == "material-deform-violation"


def test_wave0_event_recurrence_guards():
    pr = ROOT / "examples" / "player_rigged"
    cyclic_spec = load_spec(str(pr / "anims" / "idle_breathe" / "spec.json"), workspace_root=str(ROOT))
    oneshot_spec = load_spec(str(pr / "anims" / "sword_slash" / "spec.json"), workspace_root=str(ROOT))

    # One-shot event on cyclic spec -> forbidden
    plan_bad_cyc = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_cyclic",
        "operators": [
            {
                "id": "s1",
                "kind": "spring_follow",
                "part": "scarf",
                "driver_part": "torso",
                "axis": "y",
                "omega0": 12.0,
                "zeta_rel": 0.18,
                "zeta_drag": 0.17,
                "gain": 1.5,
                "max_disp_px": 2,
                "events": [{"time_ms": 100.0, "amp": 100.0, "tau_s": 0.1, "recurrence": "one_shot"}],
            }
        ],
    }
    with pytest.raises(MotionPlanError) as exc1:
        validate_motion_plan(plan_bad_cyc, spec=cyclic_spec)
    assert exc1.value.code == "oneshot-event-in-cyclic-spec"

    # Periodic event on non-looping one-shot spec -> forbidden
    plan_bad_os = _sample_scarf_plan(recurrence="periodic")
    with pytest.raises(MotionPlanError) as exc2:
        validate_motion_plan(plan_bad_os, spec=oneshot_spec)
    assert exc2.value.code == "periodic-event-in-oneshot-spec"


def test_wave0_motion_eval_context_serialization():
    ctx = MotionEvalContext(
        plan_path="motion_plan.json",
        plan_sha256="abc123",
        execution_profile="character_action",
        spring_states={"op_scarf_spring": {"q": [0, 0, -1, 0, -1, -1]}},
        temporal_dag={"f1": ["f1", "f2", "f3", "f4", "f5"]},
    )
    d = ctx.to_dict()
    assert d["schema"] == "pixelsmith-motion-state/1"
    assert d["spring_states"]["op_scarf_spring"]["q"] == [0, 0, -1, 0, -1, -1]
    assert d["temporal_dag"]["f1"] == ["f1", "f2", "f3", "f4", "f5"]


def test_wave0_reference_brief_index_empty_and_populated(tmp_path: Path):
    pr = ROOT / "examples" / "player_rigged"
    vp = json.loads((pr / "visual_plan.json").read_text(encoding="utf-8"))
    anat = load_anatomy(str(pr / "anatomy.json"), workspace_root=str(ROOT))

    # Synthetic empty visual-index.md with 0 catalog rows -> must stay INDEX_EMPTY with 0 fabricated L2 entries
    empty_idx = tmp_path / "empty-visual-index.md"
    empty_idx.write_text(
        "# Visual Index\n\n## Catalog\n\n"
        "| ID | Image | Category | Visual lessons | Applicable tasks | Cautions | Source / Creator | License | Redistribution | Permission Evidence |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n",
        encoding="utf-8",
    )
    brief_empty = build_reference_brief("cloth scarf slash animation", index_path=empty_idx, visual_plan=vp, anatomy=anat)
    assert brief_empty["schema"] == "pixelsmith-reference-brief/1"
    assert brief_empty["index_status"] == "INDEX_EMPTY"
    assert brief_empty["L2_curated_observations"] == []
    assert len(brief_empty["L1_documented_rules"]) >= 2
    assert any(h["review_required"] is True for h in brief_empty["L3_motion_hypotheses"])

    # Live repo visual-index.md returns curated owner-original entries (<=3) + L4 confirmed precedents
    brief_live = build_reference_brief("attack run jump 3d depth", visual_plan=vp, anatomy=anat)
    assert brief_live["index_status"] == "OK"
    assert 1 <= len(brief_live["L2_curated_observations"]) <= 3
    assert all(str(obs["id"]).startswith("VR-") for obs in brief_live["L2_curated_observations"])
    assert len(brief_live["L4_approved_precedents"]) == len(brief_live["L2_curated_observations"])

    # Populated catalog returns <=3 curated entries + L4 confirmed precedents
    idx = tmp_path / "visual-index.md"
    idx.write_text(
        "# Visual Index\n\n## Catalog\n\n"
        "| ID | Image | Category | Visual lessons | Applicable tasks | Cautions | Source / Creator | License | Redistribution | Permission Evidence |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
        "| VR-001 | `visual/Animation Principles/a.gif` | Animation Principles | Scarf lag arcs | scarf cloth slash | Keep root locked | owner | CC0 | Explicitly confirmed | owner-original: test |\n",
        encoding="utf-8",
    )
    brief_ok = build_reference_brief("cloth scarf slash animation", index_path=idx, visual_plan=vp)
    assert brief_ok["index_status"] == "OK"
    assert len(brief_ok["L2_curated_observations"]) == 1
    assert brief_ok["L2_curated_observations"][0]["id"] == "VR-001"
    assert len(brief_ok["L4_approved_precedents"]) == 1


def test_wave0_baselines_archived():
    b_root = ROOT / "evals" / "mds_benchmarks" / "baselines"
    for cid in ("mb01_idle_breathe", "mb02_sword_slash"):
        s_file = b_root / cid / "summary.json"
        assert s_file.is_file(), f"missing archived baseline {s_file}"
        data = json.loads(s_file.read_text(encoding="utf-8"))
        assert data["frames"] == 6
        assert data["qa_summary"]["tier1_invariants"]["state"] == "PASS"
        assert (b_root / cid / "review_pack" / "index.html").is_file()


def test_w1_shared_field_validator_spatial_descriptors_positive_and_negative():
    from pixelsmith.motion_plan import validate_field_definition, validate_fields_list

    # Positive: spatial wind with direction_deg, origin_xy, wavelength_px
    flds = validate_fields_list(
        [
            {
                "id": "breeze",
                "kind": "wind",
                "strength": 4.0,
                "gust_amp": 12.0,
                "cycles_per_loop": 1,
                "wavelength_px": 240.0,
                "direction_deg": 25.0,
                "origin_xy": [100.0, 50.0],
                "phase_rad": 0.5,
            }
        ]
    )
    assert len(flds) == 1
    assert flds[0]["direction_deg"] == 25.0
    assert flds[0]["origin_xy"] == [100.0, 50.0]
    assert flds[0]["wavelength_px"] == 240.0

    # Negative: duplicate field ids rejected
    with pytest.raises(MotionPlanError, match="duplicate field id"):
        validate_fields_list([{"id": "w1", "kind": "wind"}, {"id": "w1", "kind": "gravity"}])

    # Negative: wavelength_px <= 0 rejected
    with pytest.raises(MotionPlanError, match="wavelength_px"):
        validate_field_definition({"id": "w_bad", "kind": "wind", "wavelength_px": 0.0}, 0)

    # Negative: malformed origin_xy rejected
    with pytest.raises(MotionPlanError, match="origin_xy"):
        validate_field_definition({"id": "w_bad2", "kind": "wind", "origin_xy": [10.0]}, 0)

    # Negative: bool/non-numeric direction_deg rejected
    with pytest.raises(MotionPlanError, match="direction_deg"):
        validate_field_definition({"id": "w_bad3", "kind": "wind", "direction_deg": True}, 0)

    # Negative: unknown key still fails closed
    with pytest.raises(MotionPlanError, match="unknown-schema-field"):
        validate_field_definition({"id": "w_bad4", "kind": "wind", "bogus": 1}, 0)
