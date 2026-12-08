"""Wave 3 tests — Multi-Hop Pixel Provenance, Compact Sidecars, MC-Diff & Byte-Identical Parity."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from conftest import ROOT, make_spec
from pixelsmith.anim import build, load_spec, resolve_frames_with_trace
from pixelsmith.cli import main as cli_main
from pixelsmith.grid import Grid, load_grid
from pixelsmith.palette import load_palette
from pixelsmith.provenance import (
    LINEAGE_MASTER_DISPLACED,
    LINEAGE_MASTER_RIGID,
    LINEAGE_PATCH_PAINT,
    LINEAGE_PATCH_RECOLOR,
    LINEAGE_UNDERPAINT_REVEAL,
    LINEAGE_UNKNOWN,
    load_trace_frame,
    query_trace,
)

TREE_LAYERED = ROOT / "examples" / "tree_enemy" / "anims" / "claw_reach_layered" / "spec.json"
TREE_M1 = ROOT / "examples" / "tree_enemy" / "anims" / "claw_reach" / "spec.json"
SLIME_IDLE = ROOT / "examples" / "slime" / "anims" / "idle" / "spec.json"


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


def test_zero_unknown_provenance_on_real_specs():
    for sp in (TREE_LAYERED, TREE_M1, SLIME_IDLE):
        spec = load_spec(str(sp))
        frames, ops = resolve_frames_with_trace(spec)
        assert len(ops.ops) >= 1
        for rf in frames:
            assert rf.lineage is not None
            assert rf.lineage.unknown_opaque_count(rf.grid.data >= 0) == 0


def test_claw_reach_layered_45_71_exact_trace_and_cli():
    res = run_cli(
        "trace", str(TREE_LAYERED),
        "--frame", "f3", "--at", "45,71", "--json",
    )
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    cell = data["cell"]
    assert cell["coord"] == [45, 71]
    assert cell["visible_layer"] == "body"
    assert cell["owner_part"] == "trunk"
    assert cell["lineage_class"] == "MASTER_RIGID"
    assert cell["neighbor_underpaint_reveals"]
    nbr = cell["neighbor_underpaint_reveals"][0]
    assert nbr["coord"] == [44, 71]
    assert "underpaint/body.pgrid" in nbr["src_op"]
    assert "f3.patch:2" in (nbr["revealed_by"] or "")

    # Also test compact text CLI output on (44, 71)
    r_txt = run_cli("trace", str(TREE_LAYERED), "--frame", "f3", "--at", "44,71")
    assert r_txt.returncode == 0, r_txt.stderr
    assert "UNDERPAINT_REVEAL" in r_txt.stdout
    assert "underpaint/body.pgrid:0" in r_txt.stdout
    assert "f3.patch:2" in r_txt.stdout


def test_multi_hop_base_chain_and_flip_x_lineage(tmp_path: Path):
    pal = load_palette("sweetie16")
    g = Grid.blank(16, 16, pal)
    g.data[6:10, 4:8] = 2
    mp = tmp_path / "master.pgrid"
    g.save(str(mp))

    spec_p = make_spec(
        tmp_path,
        mp,
        [
            ("f0", "master", None),
            ("f1", "f0", "shift 2,0\n"),
            ("f2", "f1", "flip x\n"),
            ("f3", "f2", "set 2,2 4\nset 9,7 3\n"),
        ],
    )
    spec = load_spec(str(spec_p))
    frames, ops = resolve_frames_with_trace(spec)
    assert [rf.spec.id for rf in frames] == ["f0", "f1", "f2", "f3"]

    # Pixel originally at (4, 6):
    # f1: shift +2,0 -> (6, 6), root=(4,6), hop=1
    lin1 = frames[1].lineage
    assert lin1.lineage_class[6, 6] == LINEAGE_MASTER_DISPLACED
    assert tuple(lin1.root_origin_xy[6, 6].tolist()) == (4, 6)
    assert int(lin1.hop_count[6, 6]) == 1

    # f2: flip x (w=16) -> x' = 15 - 6 = 9, so (9, 6) has root=(4, 6), hop=2!
    lin2 = frames[2].lineage
    assert lin2.lineage_class[6, 9] == LINEAGE_MASTER_DISPLACED
    assert tuple(lin2.root_origin_xy[6, 9].tolist()) == (4, 6)
    assert int(lin2.hop_count[6, 9]) == 2

    # f3: (2, 2) newly painted -> PATCH_PAINT; (9, 7) in-place recolored -> PATCH_RECOLOR preserving root (4, 7)!
    lin3 = frames[3].lineage
    assert lin3.lineage_class[2, 2] == LINEAGE_PATCH_PAINT
    assert tuple(lin3.root_origin_xy[2, 2].tolist()) == (-1, -1)
    assert lin3.lineage_class[7, 9] == LINEAGE_PATCH_RECOLOR
    assert tuple(lin3.root_origin_xy[7, 9].tolist()) == (4, 7)
    assert lin3.unknown_opaque_count(frames[3].grid.data >= 0) == 0


def test_trace_sidecars_size_budget_and_mcdiff_and_byte_parity(tmp_path: Path):
    # 1. Default build (trace_enabled=False) twice -> byte-identical outputs, NO trace folder
    out_def1 = tmp_path / "def1"
    out_def2 = tmp_path / "def2"
    build(str(TREE_LAYERED), out_dir=str(out_def1), trace_enabled=False)
    build(str(TREE_LAYERED), out_dir=str(out_def2), trace_enabled=False)
    assert not (out_def1 / "trace").exists()
    for rel in ("claw_reach_layered.png", "claw_reach_layered.json", "manifest.json", "frames/claw_reach_layered_03.png"):
        h1 = hashlib.sha256((out_def1 / rel).read_bytes()).hexdigest()
        h2 = hashlib.sha256((out_def2 / rel).read_bytes()).hexdigest()
        assert h1 == h2

    # 2. Traced build (trace_enabled=True) -> <25KB per .ptrace.npz on 128x128 4-layer rig, MC-diff present, PNGs identical!
    out_tr = tmp_path / "traced"
    summary = build(str(TREE_LAYERED), out_dir=str(out_tr), trace_enabled=True)
    assert Path(summary["files"]["trace_ops"]).is_file()
    assert Path(summary["files"]["mc_diff"]).is_file()
    assert len(summary["files"]["trace_frames"]) == 6
    for fp in summary["files"]["trace_frames"]:
        sz = Path(fp).stat().st_size
        assert sz < 25 * 1024, f"{fp} exceeded 25KB budget ({sz} bytes)"
        loaded = load_trace_frame(fp)
        assert loaded.width == 128 and loaded.height == 128

    # Pixel output parity between trace_enabled=False and trace_enabled=True
    for rel in ("claw_reach_layered.png", "frames/claw_reach_layered_03.png"):
        assert (out_def1 / rel).read_bytes() == (out_tr / rel).read_bytes()

    # Flat traced build adds comment-safe `# trace-ref:` ignored by Grid.from_text
    out_slime = tmp_path / "slime_tr"
    build(str(SLIME_IDLE), out_dir=str(out_slime), trace_enabled=True)
    pgrid_path = out_slime / "frames" / "slime_idle_00.pgrid"
    assert "# trace-ref: trace/slime_idle_00.ptrace.npz" in pgrid_path.read_text(encoding="utf-8")
    g_loaded = load_grid(str(pgrid_path))
    assert g_loaded.width == 16 and g_loaded.height == 16
