"""Wave 1 Foundation, Forensics & Pilot Benchmark regression tests."""
from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from conftest import ROOT
from pixelsmith import anatomy as anat_mod
from pixelsmith import anim as anim_mod
from pixelsmith import animlint, cli
from pixelsmith import layers as layers_mod
from pixelsmith.grid import Grid, load_grid
from pixelsmith.lint import components, orphan_pixels
from pixelsmith.palette import CHARSET


def _load_bench_runner():
    spec = importlib.util.spec_from_file_location("bench_runner", ROOT / "evals/benchmark_v3/runner.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bench_runner = _load_bench_runner()


def test_w1_anim_build_resolves_frames_once(tmp_path, monkeypatch):
    """Single-pass build: `pixelsmith anim build` must resolve frames once, not twice."""
    calls = []
    orig_resolve = anim_mod.resolve_frames

    def _counting_resolve(spec):
        calls.append(spec.name)
        return orig_resolve(spec)

    monkeypatch.setattr(anim_mod, "resolve_frames", _counting_resolve)
    monkeypatch.setattr(cli, "resolve_frames", _counting_resolve)

    rc = cli.main(["anim", "build", str(ROOT / "examples/slime/anims/idle/spec.json"), "-o", str(tmp_path / "out"), "--strict"])
    assert rc == 0
    assert len(calls) == 1, f"expected single resolve_frames pass, got {len(calls)}"


def test_w1_stale_anatomy_crops_pruned_on_clean_rebuild(tmp_path):
    """Stale out/anatomy/*.png crops from prior failing builds must be removed on a clean rebuild."""
    # Positive + negative test on M2 layered build (isolated export session)
    out_dir = tmp_path / "m2_out"
    stale_dir = out_dir / "anatomy"
    stale_dir.mkdir(parents=True)
    stale_crop = stale_dir / "f3_new-part-hole.png"
    stale_crop.write_bytes(b"\x89PNG\r\n\x1a\nstale")
    assert stale_crop.exists()

    rc = cli.main([
        "anim", "build",
        str(ROOT / "examples/tree_enemy/anims/claw_reach_layered/spec.json"),
        "-o", str(out_dir),
        "--workspace-root", str(ROOT),
        "--strict",
        "--require-lock",
    ])
    assert rc == 0
    assert not stale_crop.exists(), "stale M2 anatomy failure crop must be pruned on clean rebuild"

    # Also verify M1 flat render_failure_crops prunes stale PNGs
    out_m1 = tmp_path / "m1_out"
    stale_m1_dir = out_m1 / "anatomy"
    stale_m1_dir.mkdir(parents=True)
    stale_m1 = stale_m1_dir / "f2_joint-gap.png"
    stale_m1.write_bytes(b"\x89PNG\r\n\x1a\nstale")
    rc1 = cli.main([
        "anim", "build",
        str(ROOT / "examples/tree_enemy/anims/claw_reach/spec.json"),
        "-o", str(out_m1),
        "--workspace-root", str(ROOT),
        "--strict",
    ])
    assert rc1 == 0
    assert not stale_m1.exists(), "stale M1 anatomy failure crop must be pruned on clean rebuild"


def test_w1_plain_int_coords_in_anatomy_warnings_and_m2_int16_dtype(tmp_path):
    """Warning messages must never leak `np.int64(...)`, and M2 composite Grid must be int16."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / ".git").mkdir()
    tree_dir = ROOT / "examples/tree_enemy"
    for fn in ("master.pgrid", "anatomy.json"):
        (ws / fn).write_bytes((tree_dir / fn).read_bytes())
    anat_loaded = anat_mod.load_anatomy(str(tree_dir / "anatomy.json"), workspace_root=str(ROOT))
    bad_pg = anat_loaded.parts_grid.copy()
    bad_pg[92, 50] = anat_loaded.part_to_idx["right_claw_inner"]
    anat_mod.save_parts_grid(str(ws / "master.parts"), bad_pg, anat_loaded.part_names)
    rep = anat_mod.check_anatomy_f0(str(ws / "anatomy.json"), workspace_root=ws)
    assert rep["ok"] is False
    for f in rep["findings"]:
        assert "np.int" not in str(f["message"]), f"leaked numpy scalar repr: {f['message']}"

    # M2 Grid dtype must match Grid int16 contract
    sp = anim_mod.load_spec(str(tree_dir / "anims/claw_reach_layered/spec.json"), workspace_root=str(ROOT))
    frames = anim_mod.resolve_frames(sp)
    for fr in frames:
        assert fr.grid.data.dtype == np.int16


def test_w1_forensic_reproductions_on_actual_repo_assets():
    """Verify every confirmed Wave 1 forensic finding directly against actual repository data."""
    # 1. tree_enemy master: 15 cool blue/teal bark contamination pixels + 10 orphans (6 trunk + 4 head_face)
    anat = anat_mod.load_anatomy(str(ROOT / "examples/tree_enemy/anatomy.json"), workspace_root=str(ROOT))
    mg = anat.master_grid
    cool_indices = {CHARSET.index("7"), CHARSET.index("8"), CHARSET.index("f")}
    cool_hits = []
    for pname in ("trunk", "right_forearm", "root_right"):
        pidx = anat.part_to_idx[pname]
        ys, xs = np.nonzero((anat.parts_grid == pidx) & np.isin(mg.data, list(cool_indices)))
        cool_hits.extend((pname, int(x), int(y)) for y, x in zip(ys, xs))
    assert len(cool_hits) == 15
    assert ("trunk", 46, 77) in cool_hits and ("trunk", 46, 78) in cool_hits

    orphs = set(orphan_pixels(mg.data))
    assert len(orphs) == 10
    trunk_orphs = {pt for pt in orphs if int(anat.parts_grid[pt[1], pt[0]]) == anat.part_to_idx["trunk"]}
    face_orphs = {pt for pt in orphs if int(anat.parts_grid[pt[1], pt[0]]) == anat.part_to_idx["head_face"]}
    assert len(trunk_orphs) == 6 and len(face_orphs) == 4

    # 2. claw_reach_layered: (45,71) new orphan on f1..f5 + near-static IoU(f0,f3)=0.9573 while lint passes
    sp_crl = anim_mod.load_spec(str(ROOT / "examples/tree_enemy/anims/claw_reach_layered/spec.json"), workspace_root=str(ROOT))
    fr_crl = anim_mod.resolve_frames(sp_crl)
    assert [f for f in animlint.lint_animation(sp_crl, fr_crl)["findings"] if f["level"] == "warn"] == []
    for k in range(1, 6):
        new_o = set(orphan_pixels(fr_crl[k].grid.data)) - orphs
        assert (45, 71) in new_o
    m0 = fr_crl[0].grid.data >= 0
    m3 = fr_crl[3].grid.data >= 0
    iou_03 = float((m0 & m3).sum()) / float((m0 | m3).sum())
    assert iou_03 > 0.95

    # 3. player/anims/idle: f1 drops cyan glow 'b' to 0px while ease_check=0 & max_changed_ratio=0.72
    sp_pi = anim_mod.load_spec(str(ROOT / "examples/player/anims/idle/spec.json"))
    fr_pi = anim_mod.resolve_frames(sp_pi)
    b_idx = CHARSET.index("b")
    assert int((fr_pi[0].grid.data == b_idx).sum()) == 17
    assert int((fr_pi[2].grid.data == b_idx).sum()) == 0
    assert sp_pi.checks.get("ease_check") == 0.0 and sp_pi.checks.get("max_changed_ratio") == 0.72

    # 4. out/chill_rpg_test/player_64/anims/attack: f3 5px detached fragment
    pa_spec = ROOT / "out/chill_rpg_test/player_64/anims/attack/spec.json"
    if pa_spec.is_file():
        fr_pa = anim_mod.resolve_frames(anim_mod.load_spec(str(pa_spec)))
        sizes = sorted(len(c) for c in components(fr_pa[3].grid.data))
        assert sizes[0] == 5 and len(sizes) == 2


def test_w1_benchmark_30_and_pilot_12_subset_and_freeze(tmp_path):
    """Verify 30-task master, 12-task pilot subset (P <= M), 10/10/10 split, and tamper-proof freeze manifest."""
    reg_info = bench_runner.verify_master_and_pilot_registry()
    assert reg_info["master_count"] == 30
    assert reg_info["pilot_count"] == 12
    assert reg_info["splits"] == {"dev": 10, "val": 10, "held_out": 10}

    freeze_info = bench_runner.verify_pilot_held_out_freeze()
    assert freeze_info["ok"] is True
    assert freeze_info["held_out_pilot_tasks"] == 3
    assert freeze_info["frozen_files"] >= 15

    # Negative tamper test on copied benchmark dir
    bench_copy = tmp_path / "bench"
    shutil.copytree(ROOT / "evals/benchmark_v3", bench_copy)
    tampered = bench_copy / "pilot_12/B05/task.json"
    tampered.write_text(tampered.read_text(encoding="utf-8") + "\n# tamper\n", encoding="utf-8")
    with pytest.raises((ValueError, json.JSONDecodeError)):
        bench_runner.verify_pilot_held_out_freeze(bench_copy)
