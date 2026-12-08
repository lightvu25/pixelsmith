"""Wave 4 tests — Gate Q Remediated Rigs & All 3 Target Animations End-to-End Verification."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import ROOT
from pixelsmith.anatomy import check_anatomy_f0, load_anatomy
from pixelsmith.anim import build_with_resolved, resolve_frames_with_trace
from pixelsmith.choreo import evaluate_choreo_qa, load_choreography
from pixelsmith.export_layers import verify_standalone_manifest
from pixelsmith.layers import check_layers_f0
from pixelsmith.qa import evaluate_anim_qa, evaluate_static_qa
from pixelsmith.visual_plan import load_visual_plan

TREE_REM = ROOT / "examples" / "tree_enemy_remediated"
PLAYER_RIG = ROOT / "examples" / "player_rigged"


def test_remediated_masters_pass_tier1_tier2_and_anatomy_layers():
    # 1. tree_enemy_remediated master: 0 blue bark leaks, 0 yellow trunk specks, 0 f0 warnings
    assert [f for f in check_anatomy_f0(str(TREE_REM / "anatomy.json"), workspace_root=str(ROOT))["findings"] if f["level"] == "warn"] == []
    assert [f for f in check_layers_f0(str(TREE_REM / "layers.json"), workspace_root=str(ROOT))["findings"] if f["level"] == "warn"] == []
    anat_t = load_anatomy(str(TREE_REM / "anatomy.json"), workspace_root=str(ROOT))
    vp_t = load_visual_plan(TREE_REM / "visual_plan.json", workspace_root=str(ROOT))
    qa_t = evaluate_static_qa(anat_t.master_grid, grid_path=TREE_REM / "master.pgrid", visual_plan=vp_t, anatomy_spec=anat_t)
    assert qa_t["tier1_invariants"]["state"] == "PASS"
    assert not any(f["code"] == "material-color-violation" for f in qa_t["findings"])
    assert not any(f["code"] == "part-local-orphan" for f in qa_t["findings"])

    # 2. player_rigged master: 0 f0 warnings, solid sword grip, 0 unexempted orphans
    assert [f for f in check_anatomy_f0(str(PLAYER_RIG / "anatomy.json"), workspace_root=str(ROOT))["findings"] if f["level"] == "warn"] == []
    assert [f for f in check_layers_f0(str(PLAYER_RIG / "layers.json"), workspace_root=str(ROOT))["findings"] if f["level"] == "warn"] == []
    anat_p = load_anatomy(str(PLAYER_RIG / "anatomy.json"), workspace_root=str(ROOT))
    vp_p = load_visual_plan(PLAYER_RIG / "visual_plan.json", workspace_root=str(ROOT))
    qa_p = evaluate_static_qa(
        anat_p.master_grid, grid_path=PLAYER_RIG / "master.pgrid", visual_plan=vp_p, anatomy_spec=anat_p,
        grip_contracts=[{"hand_part": "front_arm", "prop_part": "sword", "min_contact_edges": 3}],
    )
    assert qa_p["tier1_invariants"]["state"] == "PASS"
    assert qa_p["tier2_contracts"]["state"] == "PASS"
    assert not any(f["code"] == "part-local-orphan" for f in qa_p["findings"])


@pytest.mark.parametrize(
    "rig_dir,anim_name,hide_layer,check_cyan",
    [
        (TREE_REM, "claw_strike_vslice", "front_arms", False),
        (PLAYER_RIG, "sword_slash", "fg_weapon_arm", False),
        (PLAYER_RIG, "idle_breathe", "fg_weapon_arm", True),
    ],
)
def test_gate_q_animations_build_locked_traced_hidden_replay_and_choreo(
    tmp_path: Path, rig_dir: Path, anim_name: str, hide_layer: str, check_cyan: bool
):
    anim_dir = rig_dir / "anims" / anim_name
    spec_p = anim_dir / "spec.json"
    out_dir = tmp_path / anim_name
    summary, spec, frames, _ = build_with_resolved(
        str(spec_p),
        out_dir=str(out_dir),
        workspace_root=str(ROOT),
        require_lock=True,
        hide_layers=[hide_layer],
        trace_enabled=True,
    )
    assert summary["replay_findings"] == [] or all(f["level"] != "warn" for f in summary["replay_findings"])
    assert Path(summary["files"]["manifest"]).is_file()
    assert Path(summary["files"]["trace_ops"]).is_file()
    assert Path(summary["files"]["mc_diff"]).is_file()

    # Exact 0px RGBA composite equivalence via standalone manifest verifier
    m_rep = verify_standalone_manifest(summary["files"]["manifest"], workspace_root=str(out_dir))
    assert m_rep["rgba_diff_px"] == 0

    # Zero UNKNOWN provenance & zero underpaint-boundary-orphan
    frames_tr, ops_tr = resolve_frames_with_trace(spec)
    for rf in frames_tr:
        assert rf.lineage.unknown_opaque_count(rf.grid.data >= 0) == 0

    vp = load_visual_plan(rig_dir / "visual_plan.json", workspace_root=str(ROOT))
    choreo = load_choreography(anim_dir / "choreography.json", anatomy_spec=spec.anatomy_spec, valid_frame_ids={rf.spec.id for rf in frames_tr})
    grips = choreo["motion_contract"].get("grip_contacts")
    qa_rep = evaluate_anim_qa(spec, frames_tr, op_table=ops_tr, visual_plan=vp, grip_contracts=grips)
    assert qa_rep["tier1_invariants"]["state"] == "PASS"
    assert qa_rep["tier2_contracts"]["state"] in ("PASS", "INDETERMINATE")
    assert not any(f["code"] == "underpaint-boundary-orphan" for f in qa_rep["findings"])
    assert not any(f["code"] == "material-color-violation" for f in qa_rep["findings"])
    assert qa_rep["tier4_artistic"]["state"] == "PENDING_HUMAN_REVIEW"

    ch_rep = evaluate_choreo_qa(choreo, spec, frames_tr)
    assert ch_rep["tier2_state"] == "PASS"
    assert ch_rep["tier3_state"] == "PASS"

    if check_cyan:
        assert [int((rf.grid.data == 11).sum()) for rf in frames_tr] == [17] * len(frames_tr)

    # Confirm archived HTML review pack exists for live owner playback review
    pack_html = ROOT / "docs" / "plans" / "product-improvement" / "evidence" / "gate-q" / anim_name / "review_pack" / "index.html"
    assert pack_html.is_file()
