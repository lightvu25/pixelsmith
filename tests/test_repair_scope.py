"""Wave 3 tests — Two-Level Repair Scope Control & FrameSpec.base DAG Protection."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from conftest import ROOT, make_spec
from pixelsmith.anim import load_spec, resolve_frames_with_trace
from pixelsmith.cli import main as cli_main
from pixelsmith.grid import Grid
from pixelsmith.palette import load_palette
from pixelsmith.repair import (
    RepairScopeError,
    capture_snapshot,
    compute_downstream_frames,
    load_snapshot,
    save_snapshot,
    validate_repair_scope,
    verify_repair_scope,
)

PILOT_B17 = ROOT / "evals" / "benchmark_v3" / "pilot_12" / "B17"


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


def test_repair_scope_closed_schema_rejects_bad_keys_and_approvals():
    with pytest.raises(RepairScopeError):
        validate_repair_scope({"schema": "pixelsmith-repair-scope/1", "reason": "x", "bogus": 1})
    with pytest.raises(RepairScopeError):
        validate_repair_scope({"schema": "pixelsmith-repair-scope/1", "reason": "x", "approved": True})
    with pytest.raises(RepairScopeError):
        validate_repair_scope({"schema": "pixelsmith-repair-scope/1", "reason": "x", "target_regions": [[True, 0, 2, 2]]})


def test_level1_allows_valid_underpaint_reveal_and_blocks_1px_leak(tmp_path: Path):
    work = tmp_path / "b17"
    shutil.copytree(PILOT_B17, work)
    spec_p = work / "spec.json"

    # Snapshot BEFORE repair
    spec0 = load_spec(str(spec_p), workspace_root=str(work))
    fr0, _ = resolve_frames_with_trace(spec0)
    snap_path = save_snapshot(capture_snapshot(spec0, fr0), tmp_path / "before.npz")
    snap = load_snapshot(snap_path)

    # 1. Valid edit: move arm further (+2, 0) on layer 'front_l' -> reveals unchanged lower-layer underpaint on 'body_l'
    (work / "f1.patch").write_text("move_part arm by 2,0 --with-children\n", encoding="utf-8")
    scope = {
        "schema": "pixelsmith-repair-scope/1",
        "reason": "widen arm motion while locking body layer",
        "target_frames": ["f1"],
        "target_layers": ["front_l"],
        "target_parts": ["arm"],
        "allow_underpaint_reveal": True,
    }
    scope_p = tmp_path / "scope.json"
    scope_p.write_text(json.dumps(scope, indent=2), encoding="utf-8")

    # Verify via CLI -> PASS with valid_underpaint_reveals_px > 0!
    res_ok = run_cli(
        "repair", "check", str(spec_p),
        "--scope", str(scope_p), "--before", str(snap_path),
        "--workspace-root", str(work), "--json",
    )
    assert res_ok.returncode == 0, res_ok.stderr + res_ok.stdout
    rep_ok = json.loads(res_ok.stdout)
    assert rep_ok["state"] == "PASS"
    assert rep_ok["valid_underpaint_reveals_px"] > 0

    # 2. Illegal 1px edit on 'body_l' layer outside target_layers -> FAIL [repair-scope-violation]
    (work / "f1.patch").write_text(
        "move_part arm by -2,0 --with-children\nlayer body_l\nown body\nset 12,12 4\n",
        encoding="utf-8",
    )
    res_bad = run_cli(
        "repair", "check", str(spec_p),
        "--scope", str(scope_p), "--before", str(snap_path),
        "--workspace-root", str(work), "--json",
    )
    assert res_bad.returncode == 1
    rep_bad = json.loads(res_bad.stdout)
    assert rep_bad["state"] == "FAIL"
    assert any(f["code"] == "repair-scope-violation" and f["layer"] == "body_l" for f in rep_bad["findings"])


def test_level2_base_dag_chain_regression_vs_star_isolation(tmp_path: Path):
    pal = load_palette("sweetie16")
    g = Grid.blank(16, 16, pal)
    g.data[4:12, 4:12] = 2
    mp = tmp_path / "master.pgrid"
    g.save(str(mp))

    # Build chained DAG: f0 -> f1 -> f2
    spec_p = make_spec(
        tmp_path,
        mp,
        [
            ("f0", "master", None),
            ("f1", "f0", "set 6,6 3\n"),
            ("f2", "f1", "set 10,10 4\n"),
        ],
    )
    spec0 = load_spec(str(spec_p))
    fr0, _ = resolve_frames_with_trace(spec0)
    snap = capture_snapshot(spec0, fr0)

    desc, paths = compute_downstream_frames(spec0, ["f1"])
    assert desc == ["f2"]
    assert paths["f2"] == ["f1", "f2"]

    # Mutate f1 at (7,7) while isolated_only=True -> cascades into f2 -> FAIL [downstream-base-regression]
    (tmp_path / "f1.patch").write_text("set 6,6 3\nset 7,7 5\n", encoding="utf-8")
    spec1 = load_spec(str(spec_p))
    fr1, ops1 = resolve_frames_with_trace(spec1)
    scope_iso = {
        "schema": "pixelsmith-repair-scope/1",
        "reason": "isolated edit to f1 only",
        "target_frames": ["f1"],
        "target_regions": [[7, 7, 1, 1]],
        "isolated_only": True,
    }
    rep_leak = verify_repair_scope(snap, fr1, spec1, scope_iso, op_table=ops1)
    assert rep_leak["state"] == "FAIL"
    assert any(f["code"] == "downstream-base-regression" and f["frame"] == "f2" for f in rep_leak["findings"])

    # With isolated_only=False, propagated change inside allowed region passes cleanly!
    scope_prop = dict(scope_iso, isolated_only=False)
    rep_prop = verify_repair_scope(snap, fr1, spec1, scope_prop, op_table=ops1)
    assert rep_prop["state"] == "PASS"

    # Isolating f2 onto base="f0" (preserving f2's original pixels) passes even with isolated_only=True!
    spec_star = make_spec(
        tmp_path,
        mp,
        [
            ("f0", "master", None),
            ("f1", "f0", "set 6,6 3\nset 7,7 5\n"),
            ("f2", "f0", "set 6,6 3\nset 10,10 4\n"),
        ],
    )
    spec2 = load_spec(str(spec_star))
    fr2, ops2 = resolve_frames_with_trace(spec2)
    rep_star = verify_repair_scope(snap, fr2, spec2, scope_iso, op_table=ops2)
    assert rep_star["state"] == "PASS"
    assert rep_star["downstream_frames"] == []
