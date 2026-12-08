"""Wave 2 tests — Nine-Domain Visual Contract (`visual_plan.json`) & Master Acceptance Gate."""
from __future__ import annotations

import contextlib
import copy
import io
import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from conftest import ROOT
from pixelsmith.cli import main as cli_main
from pixelsmith.grid import Grid, load_grid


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
from pixelsmith.visual_plan import (
    VISUAL_PLAN_SCHEMA,
    VisualPlanError,
    active_and_skipped_domains,
    format_visual_plan,
    init_visual_plan_from_brief,
    load_visual_plan,
    new_visual_plan,
    save_visual_plan,
    validate_visual_plan,
    verify_master_acceptance,
    write_master_acceptance,
)

PILOT_DIR = ROOT / "evals" / "benchmark_v3" / "pilot_12"


@pytest.mark.parametrize("task_id", ["B01", "B03", "B08", "B13"])
def test_pilot_visual_plans_validate_via_cli(task_id: str):
    vp = PILOT_DIR / task_id / "visual_plan.json"
    assert vp.is_file()
    res = run_cli("plan", "check", str(vp), "--workspace-root", str(ROOT), "--json")
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["schema"] == VISUAL_PLAN_SCHEMA
    assert payload["valid"] is True

    show = run_cli("plan", "show", str(vp), "--workspace-root", str(ROOT))
    assert show.returncode == 0, show.stderr
    assert len(show.stdout.strip().splitlines()) <= 10


def test_simple_sprite_skips_irrelevant_domains():
    plan = load_visual_plan(PILOT_DIR / "B01" / "visual_plan.json", workspace_root=ROOT)
    active, skipped = active_and_skipped_domains(plan)
    assert "intent" in active
    assert "shape" in active
    assert "palette_light" in active
    assert "pixel_grammar" in active
    assert "anatomy" in skipped
    assert "motion" in skipped

    # Also validate explicit not_applicable + reason on all optional domains
    minimal = new_visual_plan(
        subject="16x16 coin",
        canvas=[16, 16],
        plane_mode="not_applicable",
        anatomy_mode="not_applicable",
        form_mode="not_applicable",
        motion_mode="not_applicable",
    )
    minimal["planes"]["reason"] = "flat icon"
    minimal["anatomy"]["reason"] = "single rigid shape"
    minimal["form"]["reason"] = "flat cel symbol"
    minimal["motion"]["reason"] = "static HUD coin"
    validated = validate_visual_plan(minimal)
    a2, s2 = active_and_skipped_domains(validated)
    assert a2 == ["intent", "shape", "palette_light", "pixel_grammar"]
    assert s2 == ["planes", "anatomy", "form", "materials", "motion"]


def test_visual_plan_rejects_unknown_keys_and_bool_ints():
    base = new_visual_plan(subject="hero", canvas=[32, 32])

    bad_top = copy.deepcopy(base)
    bad_top["extra_field"] = 123
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_top)

    bad_bool = copy.deepcopy(base)
    bad_bool["intent"]["canvas"] = [True, 32]
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_bool)

    bad_1px = copy.deepcopy(base)
    bad_1px["pixel_grammar"]["intentional_1px"] = [{"coords": [[True, 2]]}]
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_1px)


def test_visual_plan_rejects_off_palette_material_char():
    # Gameboy palette has 4 colors -> valid chars are 0, 1, 2, 3 only
    plan = new_visual_plan(
        subject="gb slime",
        palette_source="gameboy",
        materials={"body": {"palette_chars": ["0", "1", "9"], "surface_class": "matte"}},
    )
    with pytest.raises(VisualPlanError) as exc_info:
        validate_visual_plan(plan)
    assert exc_info.value.code == "off-palette-material-char"


def test_visual_plan_rejects_unknown_anatomy_part():
    plan = load_visual_plan(PILOT_DIR / "B08" / "visual_plan.json", workspace_root=ROOT)
    bad = copy.deepcopy(plan)
    bad["materials"]["bark"]["assigned_parts"].append("nonexistent_wing")
    with pytest.raises(VisualPlanError) as exc_info:
        validate_visual_plan(bad, plan_dir=PILOT_DIR / "B08", workspace_root=ROOT)
    assert exc_info.value.code == "unknown-part-in-visual-plan"


def test_visual_plan_rejects_embedded_approval_keys(tmp_path: Path):
    plan = new_visual_plan(subject="slime", canvas=[16, 16])
    plan["approved"] = True
    p = tmp_path / "visual_plan.json"
    p.write_text(json.dumps(plan), encoding="utf-8")
    res = run_cli("plan", "check", str(p))
    assert res.returncode == 2
    assert "approved" in res.stderr.lower() or "forbidden" in res.stderr.lower()


def test_plan_init_cli_from_brief_and_style(tmp_path: Path):
    r_init = run_cli("init", str(tmp_path), "--palette", "pico8", "--size", "24x24")
    assert r_init.returncode == 0, r_init.stderr
    brief_p = tmp_path / "brief.json"
    assert run_cli("brief", "init", "--file", str(brief_p)).returncode == 0
    assert run_cli(
        "brief", "set", "--file", str(brief_p),
        "description=forest goblin", "size=24x24", "palette=pico8", "animation=idle",
    ).returncode == 0

    out_vp = tmp_path / "visual_plan.json"
    r_vp = run_cli(
        "plan", "init",
        "--brief", str(brief_p),
        "--style", str(tmp_path / "style.json"),
        "--profile", "standard",
        "-o", str(out_vp),
    )
    assert r_vp.returncode == 0, r_vp.stderr
    loaded = load_visual_plan(out_vp)
    assert loaded["intent"]["subject"] == "forest goblin"
    assert loaded["intent"]["canvas"] == [24, 24]
    assert loaded["motion"]["mode"] == "animated"
    assert "visual_plan" in format_visual_plan(loaded)

    # Without --force, init refuses overwrite
    r_dup = run_cli("plan", "init", "--brief", str(brief_p), "-o", str(out_vp))
    assert r_dup.returncode == 2


def test_master_acceptance_gate_hash_invalidation(tmp_path: Path):
    master = tmp_path / "master.pgrid"
    src = load_grid(str(PILOT_DIR / "B01" / "master.pgrid"))
    src.save(str(master))

    vp_path = tmp_path / "visual_plan.json"
    save_visual_plan(new_visual_plan(subject="potion", canvas=[16, 16]), vp_path)

    # 1. Missing acceptance -> INDETERMINATE (exit 0 normally, exit 1 under --strict)
    r_missing = run_cli("plan", "verify-master-gate", str(master), "--json")
    assert r_missing.returncode == 0
    assert json.loads(r_missing.stdout)["state"] == "INDETERMINATE"
    assert run_cli("plan", "verify-master-gate", str(master), "--strict").returncode == 1

    # 2. Accepted -> PASS
    acc_path = tmp_path / "master_acceptance.json"
    write_master_acceptance(
        master, acc_path,
        reviewer="owner", date="2026-12-08", rating=5, verdict="accepted",
        reviewed_scales=["1x", "8x"], visual_plan_path=vp_path,
    )
    r_ok = run_cli("plan", "verify-master-gate", str(master), "--strict", "--json")
    assert r_ok.returncode == 0
    assert json.loads(r_ok.stdout)["state"] == "PASS"

    # 3. Edit 1 pixel in master.pgrid -> FAIL [master-hash-mismatch]
    edited = load_grid(str(master))
    edited.data[0, 0] = 0
    edited.save(str(master))
    r_drift = run_cli("plan", "verify-master-gate", str(master), "--json")
    assert r_drift.returncode == 1
    drift_obj = json.loads(r_drift.stdout)
    assert drift_obj["state"] == "FAIL"
    assert drift_obj["code"] == "master-hash-mismatch"

    # 4. Re-accept new master, then edit visual_plan.json -> FAIL [visual-plan-hash-mismatch]
    write_master_acceptance(
        master, acc_path,
        reviewer="owner", date="2026-12-08", rating=5, verdict="accepted",
        visual_plan_path=vp_path,
    )
    vp_data = json.loads(vp_path.read_text(encoding="utf-8"))
    vp_data["intent"]["subject"] = "tampered potion"
    vp_path.write_text(json.dumps(vp_data, indent=2), encoding="utf-8")
    r_vp_drift = verify_master_acceptance(master, acc_path, visual_plan_path=vp_path)
    assert r_vp_drift["state"] == "FAIL"
    assert r_vp_drift["code"] == "visual-plan-hash-mismatch"

    # 5. Rejected verdict -> FAIL [master-rejected]
    write_master_acceptance(
        master, acc_path,
        reviewer="owner", date="2026-12-08", rating=2, verdict="rejected",
    )
    r_rej = verify_master_acceptance(master, acc_path)
    assert r_rej["state"] == "FAIL"
    assert r_rej["code"] == "master-rejected"
