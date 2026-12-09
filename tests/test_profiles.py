"""Wave 2 tests — Unified Workflow Routing & Four Execution Profiles (Quick/Standard/Advanced/Export)."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from conftest import ROOT
from pixelsmith.cli import main as cli_main
from pixelsmith.profiles import PROFILES, WORKFLOWS, get_profile, route_task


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
from pixelsmith.visual_plan import new_visual_plan, save_visual_plan, write_master_acceptance

SLIME_IDLE = ROOT / "examples" / "slime" / "anims" / "idle" / "spec.json"
TREE_LAYERED = ROOT / "examples" / "tree_enemy" / "anims" / "claw_reach_layered" / "spec.json"
PILOT_B01 = ROOT / "evals" / "benchmark_v3" / "pilot_12" / "B01" / "master.pgrid"


@pytest.mark.parametrize("workflow", WORKFLOWS)
@pytest.mark.parametrize("profile", PROFILES)
def test_workflow_x_profile_matrix_runs_cleanly(workflow: str, profile: str):
    d = route_task(
        canvas=(32, 32),
        explicit_workflow=workflow,
        explicit_profile=profile,
    )
    assert d.workflow == workflow
    assert d.effective_profile in PROFILES
    assert d.stages and len(d.stages) == 6
    assert d.config.tier1_blocking is True  # Tier-1 invariants are NEVER disabled


def test_size_heuristics_are_overridable_not_hard_walls():
    # 32x32 rigged sprite escalates beyond Quick despite small canvas
    d_small_rig = route_task(canvas=(32, 32), has_anatomy=True, has_layers=True, has_choreography=True)
    assert d_small_rig.workflow == "animation"
    assert d_small_rig.effective_profile == "advanced"

    # 64x64 simple sprite defaults to reference_assisted heuristically,
    # but explicit_workflow="direct_pixel" overrides the size heuristic cleanly
    d_default_64 = route_task(canvas=(64, 64))
    assert d_default_64.workflow == "reference_assisted"
    assert any("overridable" in n for n in d_default_64.heuristic_notes)

    d_override_64 = route_task(canvas=(64, 64), explicit_workflow="direct_pixel", explicit_profile="standard")
    assert d_override_64.workflow == "direct_pixel"
    assert d_override_64.effective_profile == "standard"


def test_deterministic_profile_escalations():
    # quick + layers -> standard
    d1 = route_task(canvas=(32, 32), has_layers=True, explicit_profile="quick")
    assert d1.requested_profile == "quick"
    assert d1.effective_profile == "standard"
    assert any("quick -> standard" in e for e in d1.escalations)

    # quick + anatomy + repair_scope -> quick -> standard -> advanced
    d2 = route_task(canvas=(32, 32), has_anatomy=True, has_repair_scope=True, explicit_profile="quick")
    assert d2.effective_profile == "advanced"
    assert len(d2.escalations) == 2

    # standard + choreography -> advanced
    d3 = route_task(canvas=(64, 64), has_choreography=True, explicit_profile="standard")
    assert d3.effective_profile == "advanced"
    assert any("choreography" in e for e in d3.escalations)

    # standard + prior QA failure -> advanced
    d4 = route_task(canvas=(32, 32), prior_qa_failed=True, explicit_profile="standard")
    assert d4.effective_profile == "advanced"

    # export never downgrades
    d5 = route_task(canvas=(16, 16), explicit_profile="export")
    assert d5.effective_profile == "export"
    assert d5.config.require_lock is True
    assert d5.config.verify_deterministic_digest is True


def test_plan_route_cli_json():
    res = run_cli(
        "plan", "route",
        "--spec", str(TREE_LAYERED),
        "--profile", "quick",
        "--json",
    )
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert data["workflow"] == "animation"
    assert data["requested_profile"] == "quick"
    assert data["effective_profile"] == "standard"
    assert data["escalations"]
    assert "planes" in data["active_domains"]
    assert "anatomy" in data["active_domains"]
    assert "motion" in data["active_domains"]


def test_lint_profile_behavioral_differences(tmp_path: Path):
    grid_copy = tmp_path / "potion.pgrid"
    shutil.copy2(PILOT_B01, grid_copy)

    # Quick & Standard work without visual_plan.json
    r_q = run_cli("lint", str(grid_copy), "--profile", "quick", "--json")
    assert r_q.returncode == 0, r_q.stderr
    assert json.loads(r_q.stdout)["profile"] == "quick"

    # Advanced profile REQUIRES visual_plan.json
    r_adv_missing = run_cli("lint", str(grid_copy), "--profile", "advanced")
    assert r_adv_missing.returncode == 2
    assert "missing-visual-plan" in r_adv_missing.stderr

    # Provide valid visual_plan.json -> Advanced passes
    vp_p = tmp_path / "visual_plan.json"
    save_visual_plan(new_visual_plan(subject="potion", canvas=[16, 16]), vp_p)
    r_adv_ok = run_cli("lint", str(grid_copy), "--profile", "advanced", "--visual-plan", str(vp_p), "--json")
    assert r_adv_ok.returncode == 0, r_adv_ok.stderr
    assert json.loads(r_adv_ok.stdout)["profile"] == "advanced"


def test_anim_build_profiles_and_export_digest_and_lock(tmp_path: Path):
    # Copy slime idle into tmp_path so we can test all profiles & master acceptance cleanly
    work = tmp_path / "slime"
    shutil.copytree(ROOT / "examples" / "slime", work)
    spec_p = work / "anims" / "idle" / "spec.json"

    # 1. Quick profile builds cleanly
    out_q = tmp_path / "out_quick"
    rq = run_cli("anim", "build", str(spec_p), "-o", str(out_q), "--profile", "quick")
    assert rq.returncode == 0, rq.stderr
    assert "profile: quick" in rq.stdout

    # 2. Advanced profile requires visual_plan.json
    out_a = tmp_path / "out_adv"
    ra_fail = run_cli("anim", "build", str(spec_p), "-o", str(out_a), "--profile", "advanced")
    assert ra_fail.returncode == 2
    assert "missing-visual-plan" in ra_fail.stderr

    # Add visual_plan.json -> Advanced succeeds
    vp_p = work / "visual_plan.json"
    save_visual_plan(new_visual_plan(subject="slime", canvas=[16, 16], motion_mode="animated"), vp_p)
    ra_ok = run_cli("anim", "build", str(spec_p), "-o", str(out_a), "--profile", "advanced")
    assert ra_ok.returncode == 0, ra_ok.stderr
    assert "profile: advanced" in ra_ok.stdout

    # 3. Export profile on flat slime (no anatomy -> lock check is no-op) emits reproducible SHA-256 digest
    # and reports INDETERMINATE when master_acceptance.json is absent
    out_e1 = tmp_path / "out_exp1"
    out_e2 = tmp_path / "out_exp2"
    re1 = run_cli("anim", "build", str(spec_p), "-o", str(out_e1), "--profile", "export")
    re2 = run_cli("anim", "build", str(spec_p), "-o", str(out_e2), "--profile", "export")
    assert re1.returncode == 0, re1.stderr
    assert re2.returncode == 0, re2.stderr
    assert "INDETERMINATE [missing-master-acceptance]" in re1.stdout
    d1 = [ln for ln in re1.stdout.splitlines() if "digest: sha256:" in ln]
    d2 = [ln for ln in re2.stdout.splitlines() if "digest: sha256:" in ln]
    assert d1 and d1 == d2  # deterministic reproducible export digest

    # 4. --require-master-acceptance fails until human acceptance record is written
    re_gate_fail = run_cli(
        "anim", "build", str(spec_p), "-o", str(tmp_path / "out_e3"),
        "--profile", "export", "--require-master-acceptance",
    )
    assert re_gate_fail.returncode == 2
    assert "missing-master-acceptance" in re_gate_fail.stderr

    write_master_acceptance(
        work / "master.pgrid",
        work / "master_acceptance.json",
        reviewer="owner", date="2026-12-08", rating=5, verdict="accepted",
        visual_plan_path=vp_p,
    )
    re_gate_ok = run_cli(
        "anim", "build", str(spec_p), "-o", str(tmp_path / "out_e4"),
        "--profile", "export", "--require-master-acceptance",
    )
    assert re_gate_ok.returncode == 0, re_gate_ok.stderr
    assert "INDETERMINATE" not in re_gate_ok.stdout


def test_export_profile_blocks_drifted_anatomy_lock(tmp_path: Path):
    # Copy pilot B17 (M2 layered rig) into tmp_path, lock it, tamper master.pgrid, verify --profile export exits 2
    work = tmp_path / "rig"
    shutil.copytree(ROOT / "evals" / "benchmark_v3" / "pilot_12" / "B17", work)
    rl = run_cli("anatomy", "lock", str(work / "anatomy.json"), "--layers", str(work / "layers.json"), "--workspace-root", str(work))
    assert rl.returncode == 0, rl.stderr

    # Tamper 1 byte in master.pgrid
    mp = work / "master.pgrid"
    mp.write_text(mp.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    res = run_cli(
        "anim", "build", str(work / "spec.json"), "-o", str(tmp_path / "out_tampered"),
        "--profile", "export", "--workspace-root", str(work),
    )
    assert res.returncode == 2
    assert "lock" in res.stderr.lower() or "hash" in res.stderr.lower()


def test_r04_three_tier_aliases_digest_gif_aseprite_and_cli_wiring(tmp_path: Path):
    """R0.4: iterate/review/deliver aliases work, digest hashes .gif/.aseprite, anim lint enforces --repair-scope, and cmd_qa wires motion/choreo."""
    from pixelsmith.profiles import EXECUTION_TIERS, canonical_tier, compute_export_bundle_digest

    # 1. Three canonical tiers and legacy alias mappings
    assert EXECUTION_TIERS == ("iterate", "review", "deliver")
    assert get_profile("iterate").tier == "iterate"
    assert get_profile("review").tier == "review"
    assert get_profile("deliver").tier == "deliver"
    assert canonical_tier("quick") == "iterate"
    assert canonical_tier("standard") == "iterate"
    assert canonical_tier("advanced") == "review"
    assert canonical_tier("export") == "deliver"

    # 2. Bundle digest includes .gif and .aseprite (1-byte flip changes SHA-256!)
    work = tmp_path / "slime_r04"
    shutil.copytree(ROOT / "examples" / "slime", work)
    spec_p = work / "anims" / "idle" / "spec.json"
    out_d = tmp_path / "out_deliver"
    rb = run_cli("anim", "build", str(spec_p), "-o", str(out_d), "--profile", "deliver", "--aseprite")
    assert rb.returncode == 0, rb.stderr
    assert "digest: sha256:" in rb.stdout
    files_map = {
        "sheet": str(out_d / "slime_idle.png"),
        "json": str(out_d / "slime_idle.json"),
        "gif": str(out_d / "slime_idle.gif"),
        "aseprite": str(out_d / "slime_idle.aseprite"),
    }
    d_orig = compute_export_bundle_digest(out_d, files_map)
    ase_p = out_d / "slime_idle.aseprite"
    ase_bytes = ase_p.read_bytes()
    ase_p.write_bytes(ase_bytes[:-1] + bytes([ase_bytes[-1] ^ 0xFF]))
    d_ase_flip = compute_export_bundle_digest(out_d, files_map)
    assert d_ase_flip != d_orig
    ase_p.write_bytes(ase_bytes)
    gif_p = out_d / "slime_idle.gif"
    gif_bytes = gif_p.read_bytes()
    gif_p.write_bytes(gif_bytes[:-1] + bytes([gif_bytes[-1] ^ 0xFF]))
    assert compute_export_bundle_digest(out_d, files_map) != d_orig

    # 3. anim lint --repair-scope actually detects out-of-scope edits (no longer a no-op!)
    snap_p = tmp_path / "before.npz"
    rs = run_cli("repair", "snapshot", str(spec_p), "-o", str(snap_p), "--workspace-root", str(work))
    assert rs.returncode == 0, rs.stderr
    # Mutate f1.patch outside target_frames=["f2"]
    f1_p = work / "anims" / "idle" / "f1.patch"
    f1_p.write_text(f1_p.read_text(encoding="utf-8") + "\nset 0,0 1\n", encoding="utf-8")
    scope_p = tmp_path / "scope.json"
    scope_p.write_text(
        json.dumps({"schema": "pixelsmith-repair-scope/1", "reason": "f2 only", "target_frames": ["f2"]}),
        encoding="utf-8",
    )
    rl = run_cli(
        "anim", "lint", str(spec_p),
        "--repair-scope", str(scope_p),
        "--before", str(snap_p),
        "--workspace-root", str(work),
        "--json",
    )
    assert rl.returncode == 1
    l_obj = json.loads(rl.stdout)
    assert l_obj["repair_scope"]["state"] == "FAIL"
    assert any(f["code"] == "repair-scope-violation" for f in l_obj["findings"])

    # 4. cmd_qa auto-wires choreography.json + motion_ctx (not INDETERMINATE on secondary-lag/grip when present)
    slash_spec = ROOT / "examples" / "player_rigged" / "anims" / "sword_slash" / "spec.json"
    rqa = run_cli("qa", str(slash_spec), "--workspace-root", str(ROOT), "--json")
    assert rqa.returncode == 0, rqa.stderr
    q_obj = json.loads(rqa.stdout)
    # With auto-wired visual_plan + choreography grip_contacts, Tier-2 contracts resolve to PASS!
    assert q_obj["tier2_contracts"]["state"] == "PASS"

