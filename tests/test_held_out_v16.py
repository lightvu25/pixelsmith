"""Task 7 verification suite for pre-frozen unseen validation corpus `evals/corpus/held_out_v16/` (n=6)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Set

import numpy as np

from conftest import ROOT
from pixelsmith.anatomy import check_no_approval_keys, verify_anatomy_lock
from pixelsmith.anchors import ANCHORS_SCHEMA, load_anchors
from pixelsmith.anim import load_spec, resolve_frames, resolve_frames_with_trace
from pixelsmith.animlint import lint_animation
from pixelsmith.body_lock import verify_body_lock
from pixelsmith.choreo import evaluate_choreo_qa, load_choreography
from pixelsmith.gate import run_gate
from pixelsmith.ground import evaluate_ground_plane
from pixelsmith.qa import evaluate_anim_qa
from pixelsmith.visual_plan import load_visual_plan

CORPUS_ROOT = ROOT / "evals" / "corpus"
HELD_OUT_V16 = CORPUS_ROOT / "held_out_v16"


def _load_expected() -> List[Dict]:
    exp_p = HELD_OUT_V16 / "expected.json"
    assert exp_p.is_file(), f"missing {exp_p}"
    entries = json.loads(exp_p.read_text(encoding="utf-8"))
    check_no_approval_keys(entries)
    return entries


def test_held_out_v16_hygiene_and_legacy_corpora_untouched():
    assert (HELD_OUT_V16 / "README.md").is_file()
    entries = _load_expected()
    assert len(entries) == 6
    assert sum(1 for e in entries if e["variant"] == "clean") == 3
    assert sum(1 for e in entries if e["variant"] == "defect") == 3

    # Zero generated out/ directories and zero forbidden approval keys anywhere in held_out_v16/
    out_dirs = [p for p in HELD_OUT_V16.rglob("out") if p.is_dir()]
    assert out_dirs == [], f"frozen corpus must not contain generated out/ dirs: {out_dirs}"
    for jp in HELD_OUT_V16.rglob("*.json"):
        check_no_approval_keys(json.loads(jp.read_text(encoding="utf-8")))

    # Legacy held_out (n=12) and held_out_v15 (n=8) remain intact and completely untouched
    ho_legacy = json.loads((CORPUS_ROOT / "held_out" / "expected.json").read_text(encoding="utf-8"))
    hv15_legacy = json.loads((CORPUS_ROOT / "held_out_v15" / "expected.json").read_text(encoding="utf-8"))
    assert len(ho_legacy) == 12
    assert len(hv15_legacy) == 8

    if (ROOT / ".git").exists():
        diff = subprocess.run(
            ["git", "diff", "--", "evals/corpus/held_out", "evals/corpus/held_out_v15"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        assert diff.stdout == "", f"legacy frozen corpora were modified:\n{diff.stdout}"


def test_held_out_v16_single_clip_qa_precision_recall_with_and_without_op_table():
    entries = _load_expected()
    single_clips = [e for e in entries if e["kind"] == "animation"]
    assert len(single_clips) == 4

    for item in single_clips:
        cid = item["id"]
        cdir = HELD_OUT_V16 / cid
        spec_p = cdir / "spec.json"
        assert spec_p.is_file(), cid

        verify_anatomy_lock(str(spec_p), workspace_root=str(ROOT))
        spec = load_spec(str(spec_p), workspace_root=str(ROOT))
        vp = load_visual_plan(cdir / "visual_plan.json", workspace_root=str(ROOT))
        choreo = load_choreography(
            cdir / "choreography.json",
            anatomy_spec=spec.anatomy_spec,
            valid_frame_ids={f.id for f in spec.frames},
        )
        grips = choreo["motion_contract"].get("grip_contacts")

        frames_tr, ops = resolve_frames_with_trace(spec)
        frames_plain = resolve_frames(spec)

        # Verify BOTH op_table=ops AND op_table=None (on both traced & plain resolved frames)
        for mode_lbl, fr_arg, op_arg in (
            ("op_table=ops", frames_tr, ops),
            ("op_table=None(traced)", frames_tr, None),
            ("op_table=None(plain)", frames_plain, None),
        ):
            qa = evaluate_anim_qa(
                spec,
                fr_arg,
                op_table=op_arg,
                visual_plan=vp,
                choreo=choreo,
                grip_contracts=grips,
                ignored_codes=item["expect_codes"],  # Tier-1/2 failures must NEVER be suppressible!
            )
            t1 = qa["tier1_invariants"]["state"]
            t2 = qa["tier2_contracts"]["state"]
            t12_codes: Set[str] = {
                f["code"]
                for f in qa["findings"]
                if f["tier"] in ("tier1_invariants", "tier2_contracts")
            }
            assert t1 == item["expect_tier1"], (cid, mode_lbl, t1, qa["findings"])
            assert t2 == item["expect_tier2"], (cid, mode_lbl, t2, qa["findings"])

            if not item["expect_fail"]:
                assert t1 == "PASS" and t2 == "PASS", (cid, mode_lbl, qa["findings"])
                assert t12_codes == set(), (cid, mode_lbl, t12_codes)
            else:
                req = set(item["expect_codes"])
                assert req, f"defect fixture {cid} must declare >= 1 expected code"
                assert req.issubset(t12_codes), (cid, mode_lbl, req, t12_codes)
                # Surgical single-defect verification: no unexpected Tier-1/2 noise
                assert t12_codes == req, (cid, mode_lbl, req, t12_codes)

        ch_rep = evaluate_choreo_qa(choreo, spec, frames_tr, op_table=ops)
        assert ch_rep["tier2_state"] == "PASS", (cid, ch_rep["findings"])


def test_held_out_v16_gate_exact_6_of_6_precision_and_recall(tmp_path: Path):
    entries = _load_expected()
    assert len(entries) == 6

    exact_matches = 0
    clean_total = 0
    clean_passed = 0
    clean_fp = 0
    defect_total = 0
    defect_recalled = 0

    for item in entries:
        cid = item["id"]
        cdir = HELD_OUT_V16 / cid
        assert cdir.is_dir(), cid

        # 1. Read-only run_gate on frozen corpus directory MUST NOT mutate any files
        before_tree = sorted(str(p.relative_to(cdir)) for p in cdir.rglob("*"))
        rep_ro = run_gate(cdir, profile="review", build_missing=False, workspace_root=str(ROOT))
        after_tree = sorted(str(p.relative_to(cdir)) for p in cdir.rglob("*"))
        assert before_tree == after_tree, f"read-only gate mutated frozen fixture {cid}"

        d0_ro = rep_ro["deliverables"][0]
        assert d0_ro["tier1_state"] == item["expect_tier1"], (cid, d0_ro)
        assert d0_ro["tier2_state"] == item["expect_tier2"], (cid, d0_ro)
        for req_code in item["expect_codes"]:
            assert req_code in d0_ro["codes"], (cid, req_code, d0_ro["codes"])
        if cid == "hv16_03_suite_ground_parity_clean":
            assert "suite-ground-plane-mismatch" not in d0_ro["codes"]
            assert "ground-plane-penetration" not in d0_ro["codes"]

        # 2. Full built gate verification on an isolated temporary copy (both review & deliver profiles)
        ws_tmp = tmp_path / f"ws_{cid}"
        ws_tmp.mkdir()
        (ws_tmp / ".git").mkdir()
        copy_dir = ws_tmp / cid
        shutil.copytree(cdir, copy_dir)

        rep_rev = run_gate(copy_dir, profile="review", build_missing=True, workspace_root=str(ws_tmp))
        rep_del = run_gate(copy_dir, profile="deliver", build_missing=False, workspace_root=str(ws_tmp))

        for prof_lbl, rep in (("review", rep_rev), ("deliver", rep_del)):
            d0 = rep["deliverables"][0]
            assert d0["tier1_state"] == item["expect_tier1"], (cid, prof_lbl, d0)
            assert d0["tier2_state"] == item["expect_tier2"], (cid, prof_lbl, d0)
            if not item["expect_fail"]:
                assert rep["overall_passed"] is True, (cid, prof_lbl, d0)
                assert rep["exit_code"] == 0, (cid, prof_lbl, d0)
                assert d0["codes"] == [], (cid, prof_lbl, d0["codes"])
                assert d0["manifest_verified"] is True, (cid, prof_lbl, d0)
            else:
                assert rep["overall_passed"] is False, (cid, prof_lbl, d0)
                assert rep["exit_code"] == 1, (cid, prof_lbl, d0)
                assert set(item["expect_codes"]).issubset(set(d0["codes"])), (cid, prof_lbl, item["expect_codes"], d0["codes"])

        # Score exact 6/6 precision & recall from deliver verdict
        d_del = rep_del["deliverables"][0]
        if not item["expect_fail"]:
            clean_total += 1
            if rep_del["overall_passed"] and d_del["tier1_state"] == "PASS" and d_del["tier2_state"] == "PASS":
                clean_passed += 1
                exact_matches += 1
            else:
                clean_fp += 1
        else:
            defect_total += 1
            if (not rep_del["overall_passed"]) and set(item["expect_codes"]).issubset(set(d_del["codes"])):
                defect_recalled += 1
                exact_matches += 1

    assert (clean_total, clean_passed, clean_fp) == (3, 3, 0)
    assert (defect_total, defect_recalled) == (3, 3)
    assert exact_matches == 6


def test_held_out_v16_fixture_specific_v16_contracts():
    # hv16_01: Mode-1 pure_2d 48x48 12f grounded slash with 4-beat eroded 2D VFX & floor-clamped shockwave
    d1 = HELD_OUT_V16 / "hv16_01_pure2d_slash_clean"
    sp1 = load_spec(str(d1 / "spec.json"), workspace_root=str(ROOT))
    assert sp1.pipeline_mode == "pure_2d"
    assert sp1.ground_policy == "fixed_floor"
    assert sp1.ground_y == 42
    assert len(sp1.frames) == 12
    frs1 = resolve_frames(sp1)
    assert (frs1[0].grid.width, frs1[0].grid.height) == (48, 48)
    assert evaluate_ground_plane(sp1, frs1) == (42, [])
    patch_blob1 = "\n".join((d1 / f"f{i}.patch").read_text(encoding="utf-8") for i in range(1, 12))
    for token in ("vfx_smear_fan", "erode", "vfx_impact_flash", "vfx_sparks", "vfx_shockwave"):
        assert token in patch_blob1, f"hv16_01 missing {token}"
    # Floor-clamped shockwave on f5 paints at ground_y=42 and 0px below y=42
    vfx_f5 = frs1[5].m2_state.layer_colors["vfx"]
    assert (vfx_f5[42, :] >= 0).any()
    assert not (vfx_f5[43:, :] >= 0).any()

    # hv16_02: Mode-2 hybrid_3d_2d 64x64 12f locked body + anchors + upward jump lift + Pass-2 overlays
    d2 = HELD_OUT_V16 / "hv16_02_hybrid_locked_vfx_clean"
    sp2 = load_spec(str(d2 / "spec.json"), workspace_root=str(ROOT))
    assert sp2.pipeline_mode == "hybrid_3d_2d"
    assert sp2.ground_policy == "fixed_floor"
    assert sp2.ground_y == 56
    assert sp2.body_lock is not None
    assert len(sp2.frames) == 12
    anc2 = load_anchors(d2 / "anchors.json")
    assert anc2["schema"] == ANCHORS_SCHEMA
    assert anc2["ground_y"] == 56
    frs2 = resolve_frames(sp2)
    assert (frs2[0].grid.width, frs2[0].grid.height) == (64, 64)
    assert verify_body_lock(sp2, frs2) == []
    assert evaluate_ground_plane(sp2, frs2) == (56, [])
    # Legitimate upward jump lift (y < ground_y allowed)
    min_bottom_y = min(int(np.nonzero((rf.m2_state.layer_colors["fg_limbs"] >= 0).any(axis=1))[0].max()) for rf in frs2)
    assert min_bottom_y < 56, f"expected upward jump lift (< 56), got min_bottom_y={min_bottom_y}"
    # Non-empty Pass-2 vfx_back / detail_overlay / vfx_front overlays + floor-clamped shockwave
    assert sum(int((rf.m2_state.layer_colors["vfx_back"] >= 0).sum()) for rf in frs2) > 0
    assert sum(int((rf.m2_state.layer_colors["detail_overlay"] >= 0).sum()) for rf in frs2) > 0
    assert sum(int((rf.m2_state.layer_colors["vfx_front"] >= 0).sum()) for rf in frs2) > 0
    assert not (frs2[7].m2_state.layer_colors["vfx_front"][57:, :] >= 0).any()
    patch_blob2 = "\n".join((d2 / f"f{i}.patch").read_text(encoding="utf-8") for i in range(1, 12))
    for token in ("vfx_trail @weapon_tip", "rim_flare", "detail_overlay", "vfx_shockwave"):
        assert token in patch_blob2, f"hv16_02 missing {token}"

    # hv16_03: 2-clip character suite sharing identical ground_y
    d3 = HELD_OUT_V16 / "hv16_03_suite_ground_parity_clean"
    sp3_idle = load_spec(str(d3 / "anims" / "idle" / "spec.json"), workspace_root=str(ROOT))
    sp3_atk = load_spec(str(d3 / "anims" / "attack" / "spec.json"), workspace_root=str(ROOT))
    assert sp3_idle.ground_y == sp3_atk.ground_y == 56

    # hv16_04: ground_policy=fixed_floor + anchor=none + 12f sinking 2px below ground_y
    d4 = HELD_OUT_V16 / "hv16_04_defect_ground_penetration"
    sp4 = load_spec(str(d4 / "spec.json"), workspace_root=str(ROOT))
    assert sp4.ground_policy == "fixed_floor"
    assert sp4.anchor == "none"
    assert len(sp4.frames) == 12
    frs4 = resolve_frames(sp4)
    gy4, gp4 = evaluate_ground_plane(sp4, frs4)
    assert gy4 == 40
    assert len(gp4) == 1
    assert gp4[0]["code"] == "ground-plane-penetration"
    assert gp4[0]["penetration_px"] == 2
    lint4 = lint_animation(sp4, frs4)
    assert any(f["code"] == "ground-plane-penetration" for f in lint4["findings"])

    # hv16_05: 2-clip suite with idle=56 and attack=59 (3px mismatch), each clip individually clean
    d5 = HELD_OUT_V16 / "hv16_05_defect_suite_ground_mismatch"
    sp5_idle = load_spec(str(d5 / "anims" / "idle" / "spec.json"), workspace_root=str(ROOT))
    sp5_atk = load_spec(str(d5 / "anims" / "attack" / "spec.json"), workspace_root=str(ROOT))
    assert sp5_idle.ground_y == 56
    assert sp5_atk.ground_y == 59
    assert abs(sp5_atk.ground_y - sp5_idle.ground_y) == 3
    for sp5 in (sp5_idle, sp5_atk):
        fr5, op5 = resolve_frames_with_trace(sp5)
        vp5 = load_visual_plan(sp5.dir / "visual_plan.json", workspace_root=str(ROOT))
        ch5 = load_choreography(sp5.dir / "choreography.json", anatomy_spec=sp5.anatomy_spec, valid_frame_ids={f.id for f in sp5.frames})
        qa5 = evaluate_anim_qa(sp5, fr5, op_table=op5, visual_plan=vp5, choreo=ch5, grip_contracts=ch5["motion_contract"].get("grip_contacts"))
        assert qa5["tier1_invariants"]["state"] == "PASS"
        assert qa5["tier2_contracts"]["state"] == "PASS"

    # hv16_06: Mode-2 locked clip where Pass-2 mutates 4px on SHA-256 locked body layer
    d6 = HELD_OUT_V16 / "hv16_06_defect_body_lock_mutated"
    sp6 = load_spec(str(d6 / "spec.json"), workspace_root=str(ROOT))
    assert sp6.pipeline_mode == "hybrid_3d_2d"
    assert sp6.body_lock is not None
    frs6 = resolve_frames(sp6)
    bl6 = verify_body_lock(sp6, frs6)
    assert len(bl6) == 1
    assert bl6[0]["code"] == "locked-body-layer-mutated"
    assert bl6[0]["tier"] == "tier1_invariants"
    assert bl6[0]["layer"] == "body"
    assert bl6[0]["expected_sha256"] != bl6[0]["actual_sha256"]
    f5_set_lines = [ln for ln in (d6 / "f5.patch").read_text(encoding="utf-8").splitlines() if ln.strip().startswith("set ")]
    assert len(f5_set_lines) == 4
