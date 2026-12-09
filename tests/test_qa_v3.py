"""Wave 3 tests — Four-Tier Epistemic QA, INDETERMINATE Discipline, Overrides & New Detectors."""
from __future__ import annotations

import contextlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from conftest import ROOT, make_spec
from pixelsmith.anatomy import load_anatomy
from pixelsmith.anim import load_spec, resolve_frames_with_trace
from pixelsmith.cli import main as cli_main
from pixelsmith.grid import Grid
from pixelsmith.palette import load_palette
from pixelsmith.qa import (
    QA_REPORT_SCHEMA,
    check_cluster_and_silhouette,
    check_shading_and_pillow,
    evaluate_anim_qa,
    evaluate_static_qa,
    format_qa_report,
)
from pixelsmith.visual_plan import load_visual_plan, new_visual_plan

TREE_MASTER = ROOT / "examples" / "tree_enemy" / "master.pgrid"
TREE_ANAT = ROOT / "examples" / "tree_enemy" / "anatomy.json"
TREE_LAYERED = ROOT / "examples" / "tree_enemy" / "anims" / "claw_reach_layered" / "spec.json"
PLAYER_IDLE = ROOT / "examples" / "player" / "anims" / "idle" / "spec.json"
B08_PLAN = ROOT / "evals" / "benchmark_v3" / "pilot_12" / "B08" / "visual_plan.json"


@dataclass
class _CLIRes:
    returncode: int
    stdout: str
    stderr: str


def run_cli(*args: str) -> _CLIRes:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = int(cli_main(list(args)) or 0)
        except SystemExit as exc:
            rc = int(exc.code) if isinstance(exc.code, int) else 2
    return _CLIRes(rc, out.getvalue(), err.getvalue())


def test_tree_enemy_master_catches_15_bark_pixels_and_6_specks_preserving_eye_glints():
    vp = load_visual_plan(B08_PLAN, workspace_root=ROOT)
    anat = load_anatomy(str(TREE_ANAT), workspace_root=ROOT)
    rep = evaluate_static_qa(anat.master_grid, grid_path=TREE_MASTER, visual_plan=vp, anatomy_spec=anat)
    assert rep["schema"] == QA_REPORT_SCHEMA
    assert rep["tier1_invariants"]["state"] == "PASS"
    assert rep["tier2_contracts"]["state"] == "FAIL"
    assert rep["tier3_heuristics"]["state"] == "WARNING"
    assert rep["tier4_artistic"]["state"] == "PENDING_HUMAN_REVIEW"

    # Exactly 15 cool blue/teal pixels contaminating warm bark parts
    mat_findings = [f for f in rep["findings"] if f["code"] == "material-color-violation"]
    assert sum(f["count"] for f in mat_findings) == 15
    assert {f["part"] for f in mat_findings} == {"trunk", "right_forearm", "root_right"}

    # Exactly 6 accidental yellow trunk specks; 4 declared head_face eye glints are exempt!
    orph_findings = [f for f in rep["findings"] if f["code"] == "part-local-orphan"]
    assert sum(f["count"] for f in orph_findings) == 6
    assert [f["part"] for f in orph_findings] == ["trunk"]
    assert set(orph_findings[0]["coords"]) == {(52, 66), (61, 81), (64, 85), (66, 87), (76, 94), (74, 97)}


def test_claw_reach_layered_catches_45_71_underpaint_boundary_orphan():
    vp = load_visual_plan(B08_PLAN, workspace_root=ROOT)
    spec = load_spec(str(TREE_LAYERED))
    frames, ops = resolve_frames_with_trace(spec)
    rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=vp)
    up_f = [f for f in rep["findings"] if f["code"] == "underpaint-boundary-orphan"]
    assert len(up_f) == 5  # f1..f5
    for f in up_f:
        assert (45, 71) in f["coords"]
        assert any("underpaint/body.pgrid" in (d.get("underpaint_source") or "") for d in f["details"])


def test_player_idle_override_audit_and_cyan_conservation():
    spec = load_spec(str(PLAYER_IDLE))
    frames, ops = resolve_frames_with_trace(spec)
    rep = evaluate_anim_qa(spec, frames, op_table=ops)

    # Audit surfaces relaxed spec checks
    ov_keys = {o["key"]: o["value"] for o in rep["overridden_checks"]}
    assert ov_keys["ease_check"] == 0.0
    assert ov_keys["max_changed_ratio"] == 0.72
    txt = format_qa_report(rep)
    assert "AUDIT: overridden checks:" in txt

    # Material-color conservation catches f1 cyan glow drop 17px -> 0px
    mc = [f for f in rep["findings"] if f["code"] == "material-color-conservation"]
    assert any(f["frame"] == "f1" and f["color_char"] == "b" and f["f0_count"] == 17 and f["frame_count"] == 0 for f in mc)


def test_epistemic_indeterminate_when_contracts_missing():
    pal = load_palette("sweetie16")
    g = Grid.blank(16, 16, pal)
    # Organic rounded sprite (fill_ratio ~ 75%, clean silhouette)
    g.data[5:11, 4:12] = 2
    g.data[4:12, 5:11] = 2
    rep = evaluate_static_qa(g, visual_plan=None)
    assert rep["tier1_invariants"]["state"] == "PASS"
    assert rep["tier2_contracts"]["state"] == "INDETERMINATE"
    assert rep["tier3_heuristics"]["state"] == "INDETERMINATE"
    assert rep["tier4_artistic"]["state"] == "PENDING_HUMAN_REVIEW"
    ind_checks = {x["check"] for x in rep["indeterminate_checks"]}
    assert "material-color-violation" in ind_checks
    assert "shading-direction" in ind_checks


def test_shading_direction_pillow_and_checkerboard_dither_policy():
    # Build grayscale-ordered palette: 0=darkest, 1=mid, 2=bright, 3=brightest
    pal = [(20, 20, 20), (80, 80, 80), (160, 160, 160), (240, 240, 240)]

    # 1. Correctly top-left lit sphere -> 0 shading warnings
    g_ok = Grid.blank(20, 20, pal)
    for y in range(2, 18):
        for x in range(2, 18):
            g_ok.data[y, x] = 3 if (x + y < 16) else (2 if (x + y < 22) else 1)
    vp_tl = new_visual_plan(subject="orb", light_dir="top-left")
    f_ok, ind_ok = check_shading_and_pillow(g_ok, vp_tl)
    assert f_ok == [] and ind_ok == []

    # 2. Inverted lighting (bright bottom-right, dark top-left under light_dir=top-left) -> shading-direction warn
    g_inv = Grid.blank(20, 20, pal)
    for y in range(2, 18):
        for x in range(2, 18):
            g_inv.data[y, x] = 1 if (x + y < 18) else 3
    f_inv, _ = check_shading_and_pillow(g_inv, vp_tl)
    assert any(f["code"] == "shading-direction" for f in f_inv)

    # 3. Concentric radial pillow-shading under directional light -> pillow-shading warn
    g_pil = Grid.blank(20, 20, pal)
    for y in range(2, 18):
        for x in range(2, 18):
            r = max(abs(x - 9.5), abs(y - 9.5))
            g_pil.data[y, x] = 3 if r < 3 else (2 if r < 5.5 else 0)
    f_pil, _ = check_shading_and_pillow(g_pil, vp_tl)
    assert any(f["code"] == "pillow-shading" for f in f_pil)

    # 4. Checkerboard under dither_policy='none' warns, but under 'ordered' passes!
    g_chk = Grid.blank(16, 16, pal)
    for y in range(2, 14):
        for x in range(2, 14):
            g_chk.data[y, x] = 1 if (x + y) % 2 == 0 else 2
    vp_nodith = new_visual_plan(subject="dith", light_dir="none")
    vp_nodith["pixel_grammar"]["dither_policy"] = "none"
    f_nd, _ = check_cluster_and_silhouette(g_chk, vp_nodith)
    assert any(f["code"] == "cluster-anomaly" for f in f_nd)

    vp_ord = new_visual_plan(subject="dith", light_dir="none")
    vp_ord["pixel_grammar"]["dither_policy"] = "ordered"
    vp_ord["pixel_grammar"]["max_lone_px_ratio"] = 0.5
    f_ord, _ = check_cluster_and_silhouette(g_chk, vp_ord)
    assert not any(f["code"] == "cluster-anomaly" for f in f_ord)


def test_qa_cli_static_and_animation():
    r_stat = run_cli(
        "qa", str(TREE_MASTER),
        "--visual-plan", str(B08_PLAN),
        "--anatomy", str(TREE_ANAT),
        "--workspace-root", str(ROOT),
        "--json",
    )
    assert r_stat.returncode == 1  # Tier-2 FAIL (15 bark pixels)
    obj = json.loads(r_stat.stdout)
    assert obj["tier2_contracts"]["state"] == "FAIL"
    assert obj["tier4_artistic"]["state"] == "PENDING_HUMAN_REVIEW"

    r_anim = run_cli("qa", str(PLAYER_IDLE), "--json")
    assert r_anim.returncode == 0  # Tier-1 PASS, Tier-2 INDETERMINATE, Tier-3 WARNING (non-strict)
    aobj = json.loads(r_anim.stdout)
    assert aobj["overridden_checks"]
    assert aobj["tier3_heuristics"]["state"] == "WARNING"


def test_qa_r01_empty_t1_ignore_filtering_acceptance_hash_and_large_conservation(tmp_path: Path):
    import shutil
    from pixelsmith.anatomy import SpecError
    from pixelsmith.review_pack import write_acceptance

    pal = load_palette("sweetie16")

    # 1. Invalid grid raises SpecError
    with pytest.raises(SpecError):
        evaluate_static_qa("not-a-grid")  # type: ignore[arg-type]

    # 2. Empty sprite is Tier-1 FAIL (not Tier-3 warning), and --ignore CANNOT suppress Tier-1!
    g_empty = Grid.blank(16, 16, pal)
    rep_empty = evaluate_static_qa(g_empty, ignored_codes=["empty"])
    assert rep_empty["tier1_invariants"]["state"] == "FAIL"
    assert any(f["code"] == "empty" and f["tier"] == "tier1_invariants" for f in rep_empty["findings"])

    # 3. --ignore filters Tier-3 heuristic findings while keeping audit record
    g_block = Grid.blank(16, 16, pal)
    g_block.data[:, :] = 2  # triggers silhouette-readability-1x (Tier-3)
    rep_w = evaluate_static_qa(g_block)
    assert any(f["code"] == "silhouette-readability-1x" for f in rep_w["findings"])
    rep_ign = evaluate_static_qa(g_block, ignored_codes=["silhouette-readability-1x"])
    assert not any(f["code"] == "silhouette-readability-1x" for f in rep_ign["findings"])
    assert any(o["key"] == "silhouette-readability-1x" for o in rep_ign["overridden_checks"])

    # 4. qa.py verifies acceptance.json hashes (tampering flips Tier-4 to FAIL)
    work = tmp_path / "rig_acc"
    shutil.copytree(ROOT / "examples" / "player_rigged", work)
    spec_p = work / "anims" / "idle_breathe" / "spec.json"
    choreo_p = work / "anims" / "idle_breathe" / "choreography.json"
    spec = load_spec(str(spec_p), workspace_root=str(work))
    acc_p = work / "anims" / "idle_breathe" / "acceptance.json"
    write_acceptance(
        spec, acc_p,
        reviewer="owner", reviewed_at="2026-12-09T10:00:00Z",
        visual_rating=5, motion_rating=4, defect_ticks=[],
        verdict="accepted", choreo_path=choreo_p,
    )
    frames, ops = resolve_frames_with_trace(spec)
    rep_ok = evaluate_anim_qa(spec, frames, op_table=ops, acceptance_path=acc_p)
    assert rep_ok["tier4_artistic"]["state"] == "PASS"
    assert rep_ok["tier4_artistic"]["visual_rating"] == 5
    assert rep_ok["tier4_artistic"]["motion_rating"] == 4

    # Modify f1.patch -> qa.py MUST catch hash drift as FAIL!
    f1_p = work / "anims" / "idle_breathe" / "f1.patch"
    f1_p.write_text(f1_p.read_text(encoding="utf-8") + "# tampered\n", encoding="utf-8")
    rep_tampered = evaluate_anim_qa(spec, frames, op_table=ops, acceptance_path=acc_p)
    assert rep_tampered["tier4_artistic"]["state"] == "FAIL"
    assert rep_tampered["tier4_artistic"]["code"] == "acceptance-hash-mismatch"

    # 5. Conservation catches >6px stray paint (e.g. 10px painted blob on rigged frame)
    f1_p.write_text(
        f1_p.read_text(encoding="utf-8") + "layer body\nown torso\nfill 1,1,5,2 1\n",
        encoding="utf-8",
    )
    spec2 = load_spec(str(spec_p), workspace_root=str(work))
    frames2, ops2 = resolve_frames_with_trace(spec2)
    rep_big = evaluate_anim_qa(spec2, frames2, op_table=ops2)
    assert any(
        f["code"] == "pixel-conservation-anomaly" and f.get("subcode") == "isolated-patch-paint" and f["count"] >= 10
        for f in rep_big["findings"]
    )

