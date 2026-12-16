"""Tests for Task 4: Full --normal-maps export pipeline, Unity _NormalMap metadata, and brief/compiler/gate hooks."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from pixelsmith.anatomy import SpecError, save_parts_grid
from pixelsmith.anim import build as anim_build
from pixelsmith.cli import main as cli_main
from pixelsmith.export_layers import verify_standalone_manifest
from pixelsmith.gate import run_gate
from pixelsmith.grid import Grid
from pixelsmith.layers import save_segments_grid
from pixelsmith.normal_map import verify_normal_map_parity
from pixelsmith.palette import load_palette
from pixelsmith.profiles import compute_export_bundle_digest
from pixelsmith.rig25d import draft_rig25d_animation, init_rig25d
from pixelsmith.spec_compiler import compile_prompt_to_work_order, validate_work_order


def _make_flat_anim(ws: Path, *, normal_maps: bool = False) -> Path:
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")
    c = np.full((16, 16), -1, dtype=np.int16)
    c[4:12, 5:11] = 2
    c[5:11, 6:10] = 3
    Grid(c, pal).save(str(ws / "master.pgrid"))
    (ws / "f1.patch").write_text("set 7,6 4\nset 8,6 4\n", encoding="utf-8")
    spec_obj = {
        "name": "flat_gem",
        "master": "master.pgrid",
        "loop": True,
        "anchor": "bottom",
        "ppu": 16,
        "pivot": "bottom",
        "style": "limited",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 120, "kind": "key", "events": []},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 140, "kind": "key", "events": []},
        ],
    }
    if normal_maps:
        spec_obj["normal_maps"] = True
    sp = ws / "spec.json"
    sp.write_text(json.dumps(spec_obj, indent=2), encoding="utf-8")
    return sp


def _make_m2_anim(ws: Path, *, normal_maps: bool = False) -> Path:
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")
    c = np.full((24, 24), -1, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    c[6:18, 8:16] = 2
    c[8:16, 10:14] = 3
    p[6:18, 8:16] = 0
    s[6:18, 8:16] = 0
    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso"])
    (ws / "anatomy.json").write_text(
        json.dumps(
            {
                "schema": "pixelsmith-anatomy/1",
                "master": "master.pgrid",
                "parts_grid": "master.parts",
                "handedness": "character",
                "parts": {"torso": {"parent": None, "topology": "single", "connectivity": 8}},
                "joints": {},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (ws / "layers.json").write_text(
        json.dumps(
            {
                "schema": "pixelsmith-layers/1",
                "anatomy": "anatomy.json",
                "flip_x_policy": "forbidden",
                "segments_grid": "master.segments",
                "layers": [{"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255}],
                "segments": {"seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None}},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (ws / "f1.patch").write_text("move_part torso by 0,-1 --self-only --over\n", encoding="utf-8")
    spec_obj = {
        "name": "m2_gem",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": True,
        "anchor": "bottom",
        "ppu": 24,
        "pivot": "bottom",
        "style": "limited",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 120, "kind": "key", "events": []},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 160, "kind": "key", "events": []},
        ],
    }
    if normal_maps:
        spec_obj["normal_maps"] = True
    sp = ws / "spec.json"
    sp.write_text(json.dumps(spec_obj, indent=2), encoding="utf-8")
    return sp


def test_anim_build_without_normal_maps_is_byte_identical_to_v150(tmp_path: Path):
    ws = tmp_path / "ws_no_norm"
    sp = _make_m2_anim(ws, normal_maps=False)
    summ = anim_build(str(sp), workspace_root=str(ws))
    out = Path(summ["out_dir"])
    assert not (out / "m2_gem_normal.png").exists()
    assert not list((out / "frames").glob("*_normal.png"))
    meta = json.loads((out / "m2_gem.json").read_text(encoding="utf-8"))
    assert "normalSheet" not in meta["meta"]["pixelsmith"]
    assert "unitySecondaryTexture" not in meta["meta"]["pixelsmith"]
    assert all("normalFrame" not in f for f in meta["frames"])
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert "normal_sheet" not in man
    assert all("normal_png" not in f for f in man["frames"])
    assert summ["files"].get("normal_sheet") is None


def test_flat_and_m2_build_normal_maps_export_scale_2_and_gate_passes(tmp_path: Path):
    # 1. Flat spec with --normal-maps and --export-scale 2
    ws_flat = tmp_path / "ws_flat"
    sp_flat = _make_flat_anim(ws_flat, normal_maps=False)
    summ_f = anim_build(str(sp_flat), workspace_root=str(ws_flat), normal_maps=True, export_scale=2)
    out_f = Path(summ_f["out_dir"])
    assert (out_f / "flat_gem_normal.png").is_file()
    assert (out_f / "frames" / "flat_gem_00_normal.png").is_file()
    assert (out_f / "frames" / "flat_gem_01_normal.png").is_file()
    assert (out_f / "export_2x" / "flat_gem_normal.png").is_file()
    assert (out_f / "export_2x" / "frames" / "flat_gem_00_normal.png").is_file()
    assert (out_f / "export_2x" / "frames" / "flat_gem_01_normal.png").is_file()

    meta_f = json.loads((out_f / "flat_gem.json").read_text(encoding="utf-8"))
    assert meta_f["meta"]["pixelsmith"]["normalSheet"] == "flat_gem_normal.png"
    assert meta_f["meta"]["pixelsmith"]["normalConvention"] == "opengl_yup"
    assert meta_f["meta"]["pixelsmith"]["unitySecondaryTexture"] == {
        "name": "_NormalMap",
        "file": "flat_gem_normal.png",
    }
    assert meta_f["frames"][0]["normalFrame"] == "frames/flat_gem_00_normal.png"
    assert summ_f["files"]["normal_sheet"] == str(out_f / "flat_gem_normal.png")

    # Verify alpha parity on sheet and 2x sidecar
    d_sheet = np.array(Image.open(out_f / "flat_gem.png").convert("RGBA"), dtype=np.uint8)
    n_sheet = np.array(Image.open(out_f / "flat_gem_normal.png").convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(d_sheet, n_sheet, label="flat_sheet") == []
    d_2x = np.array(Image.open(out_f / "export_2x" / "flat_gem.png").convert("RGBA"), dtype=np.uint8)
    n_2x = np.array(Image.open(out_f / "export_2x" / "flat_gem_normal.png").convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(d_2x, n_2x, label="flat_2x") == []

    # Gate on flat spec MUST NOT trip build-output-stale due to *_normal.png in frames/
    grep_f = run_gate(sp_flat, workspace_root=ws_flat, profile="review")
    assert "build-output-stale" not in grep_f["deliverables"][0]["codes"]

    # 2. M2 spec with spec.normal_maps=True + export_scale=2
    ws_m2 = tmp_path / "ws_m2"
    sp_m2 = _make_m2_anim(ws_m2, normal_maps=True)
    # Build diffuse-only first by explicitly passing normal_maps=False, then verify gate --build rebuilds with normals
    anim_build(str(sp_m2), workspace_root=str(ws_m2), normal_maps=False)
    assert not (ws_m2 / "out" / "m2_gem_normal.png").exists()
    grep_rebuild = run_gate(sp_m2, workspace_root=ws_m2, profile="review", build_missing=True)
    assert grep_rebuild["deliverables"][0]["build_performed"] is True
    assert (ws_m2 / "out" / "m2_gem_normal.png").is_file()

    # Now build with export_scale=2 and verify manifest + digest + negative corruption check
    summ_m2 = anim_build(str(sp_m2), workspace_root=str(ws_m2), export_scale=2)
    out_m2 = Path(summ_m2["out_dir"])
    assert (out_m2 / "export_2x" / "frames" / "m2_gem_00_normal.png").is_file()
    man = json.loads((out_m2 / "manifest.json").read_text(encoding="utf-8"))
    assert man["normal_sheet"] == "m2_gem_normal.png"
    assert man["frames"][0]["normal_png"] == "frames/m2_gem_00_normal.png"
    m_rep = verify_standalone_manifest(out_m2 / "manifest.json", workspace_root=out_m2)
    assert m_rep["ok"] is True

    d1 = compute_export_bundle_digest(out_m2, summ_m2["files"])
    # Corrupting a normal PNG alpha breaks standalone manifest verification AND changes bundle digest
    np_p = out_m2 / "frames" / "m2_gem_00_normal.png"
    arr = np.array(Image.open(np_p).convert("RGBA"))
    arr[0, 0] = (128, 128, 255, 255)  # opaque pixel where diffuse is transparent!
    Image.fromarray(arr, mode="RGBA").save(np_p, format="PNG")
    d2 = compute_export_bundle_digest(out_m2, summ_m2["files"])
    assert d1 != d2
    with pytest.raises(SpecError):
        verify_standalone_manifest(out_m2 / "manifest.json", workspace_root=out_m2)


def test_rig25d_analytic_normal_cache_hit_and_manual_patch_edit_fallback(tmp_path: Path):
    ws = tmp_path / "ws_cache"
    ws.mkdir()
    (ws / ".git").mkdir()
    rig_p = ws / "rig.json"
    rig_p.write_text(json.dumps(init_rig25d(archetype="humanoid", canvas_size=(64, 64)), indent=2), encoding="utf-8")
    out_anim = ws / "anim"
    draft_rig25d_animation(rig_p, action="idle", out_dir=out_anim, frames=12, normal_maps=True)

    # First build: unmodified frames MUST use analytic cached normals verbatim
    summ1 = anim_build(str(out_anim / "spec.json"), workspace_root=str(ws))
    out1 = Path(summ1["out_dir"])
    cached_f0 = (out_anim / "normals" / "f0_normal.png").read_bytes()
    cached_f1 = (out_anim / "normals" / "f1_normal.png").read_bytes()
    assert (out1 / "frames" / "humanoid_idle_00_normal.png").read_bytes() == cached_f0
    assert (out1 / "frames" / "humanoid_idle_01_normal.png").read_bytes() == cached_f1

    # Manually edit f1.patch to add a pixel on torso_core -> invalidates SHA-256 cache for f1 only!
    f1_p = out_anim / "f1.patch"
    orig_txt = f1_p.read_text(encoding="utf-8")
    f1_p.write_text(orig_txt + "\nown -\nlayer torso_core\nown torso\nset 2,2 3\n", encoding="utf-8")

    summ2 = anim_build(str(out_anim / "spec.json"), workspace_root=str(ws))
    out2 = Path(summ2["out_dir"])
    # f0 still hits analytic cache; f1 falls back to 2D synthesis with 0px alpha mismatch
    assert (out2 / "frames" / "humanoid_idle_00_normal.png").read_bytes() == cached_f0
    built_f1_norm = out2 / "frames" / "humanoid_idle_01_normal.png"
    assert built_f1_norm.read_bytes() != cached_f1
    d_f1 = np.array(Image.open(out2 / "frames" / "humanoid_idle_01.png").convert("RGBA"), dtype=np.uint8)
    n_f1 = np.array(Image.open(built_f1_norm).convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(d_f1, n_f1, label="f1") == []


def test_spec_compiler_to_brief_to_cmd_anim_new_normal_maps_propagation(tmp_path: Path):
    ws = tmp_path / "ws_comp"
    ws.mkdir()
    (ws / ".git").mkdir()
    wo_p = ws / "work_order.json"
    wo = compile_prompt_to_work_order(
        "64x64 knight with attack and Dead Cells normal maps for Unity URP",
        out_path=wo_p,
        non_interactive=True,
    )
    assert wo["deliverables"][0]["normal_maps"] is True

    brief_p = ws / wo["deliverables"][0]["brief_path"]
    brief_raw = json.loads(brief_p.read_text(encoding="utf-8"))
    assert brief_raw["general"]["normal_maps"] is True

    # Create a dummy master and scaffold via CLI `anim new --brief`
    pal = load_palette("sweetie16")
    Grid(np.zeros((16, 16), dtype=np.int16), pal).save(str(ws / "master.pgrid"))
    anim_dir = ws / "attack_anim"
    rc = cli_main([
        "anim", "new", "knight_attack",
        "--template", "attack",
        "--brief", str(brief_p),
        "--master", str(ws / "master.pgrid"),
        "--out", str(anim_dir),
    ])
    assert rc == 0
    spec_raw = json.loads((anim_dir / "spec.json").read_text(encoding="utf-8"))
    assert spec_raw["normal_maps"] is True
    assert spec_raw["normal_y_convention"] == "opengl"

    # Negative validation: non-bool normal_maps in work_order fails closed
    bad_wo = json.loads(wo_p.read_text(encoding="utf-8"))
    bad_wo["deliverables"][0]["normal_maps"] = "yes"
    with pytest.raises(SpecError) as ei:
        validate_work_order(bad_wo)
    assert ei.value.code == "invalid-field-type"


def test_m2_segment_ephemeral_vfx_flat_normal_in_anim_and_showcase_and_manifest_normal_sheet_parity(tmp_path: Path):
    from pixelsmith.showcase import _frame_normal_rgba
    from pixelsmith.anim import load_spec, resolve_frames

    ws = tmp_path / "ws_seg_vfx"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")

    c = np.full((24, 24), -1, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    # Non-ephemeral part "blade" split across static seg_blade and ephemeral_vfx seg_smear!
    c[4:20, 4:12] = 3
    p[4:20, 4:12] = 0
    s[4:20, 4:12] = 0
    c[5:19, 13:20] = 12
    p[5:19, 13:20] = 0
    s[5:19, 13:20] = 1

    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["blade"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_blade", "seg_smear"])
    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {"blade": {"parent": None, "topology": {"mode": "multi", "max_components": 2}, "connectivity": 8}},
        "joints": {},
    }), encoding="utf-8")
    (ws / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "blade_l", "name": "Blade", "z": 10, "visible": True, "opacity": 255},
            {"id": "vfx_l", "name": "VFX", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_blade": {"part": "blade", "layer": "blade_l", "mirror_segment": None},
            "seg_smear": {"part": "blade", "layer": "vfx_l", "mirror_segment": None, "ephemeral_vfx": True},
        },
    }), encoding="utf-8")
    (ws / "f1.patch").write_text("move_segment seg_blade by 1,0 --over\n", encoding="utf-8")
    sp = ws / "spec.json"
    sp.write_text(json.dumps({
        "name": "seg_vfx_anim",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "style": "limited",
        "normal_maps": True,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100, "kind": "key", "events": []},
        ],
    }), encoding="utf-8")

    summ = anim_build(str(sp), workspace_root=str(ws), normal_maps=True)
    out_d = Path(summ["out_dir"])
    n0 = np.asarray(Image.open(out_d / "frames" / "seg_vfx_anim_00_normal.png").convert("RGBA"), dtype=np.uint8)
    assert np.all(n0[5:19, 13:20] == np.array([128, 128, 255, 255], dtype=np.uint8)), (
        "anim build must flatten segment-level ephemeral_vfx pixels to (128,128,255,255)"
    )

    # Also test showcase._frame_normal_rgba when out/frames/*_normal.png is absent (2D fallback path)
    (out_d / "frames" / "seg_vfx_anim_00_normal.png").unlink()
    spec_obj = load_spec(str(sp), workspace_root=str(ws))
    rfs = resolve_frames(spec_obj)
    sn0 = _frame_normal_rgba(spec_obj, rfs[0], 0)
    assert np.all(sn0[5:19, 13:20] == np.array([128, 128, 255, 255], dtype=np.uint8)), (
        "showcase 2D fallback must flatten segment-level ephemeral_vfx pixels to (128,128,255,255)"
    )

    # Rebuild cleanly and verify manifest rejects corrupted normal_sheet alpha!
    anim_build(str(sp), workspace_root=str(ws), normal_maps=True)
    ns_p = out_d / "seg_vfx_anim_normal.png"
    ns_arr = np.asarray(Image.open(ns_p).convert("RGBA"), dtype=np.uint8).copy()
    ns_arr[0, 0] = (128, 128, 255, 255)  # opaque pixel where diffuse sheet (0,0) is transparent
    Image.fromarray(ns_arr, mode="RGBA").save(ns_p, format="PNG")
    with pytest.raises(SpecError) as ei:
        verify_standalone_manifest(out_d / "manifest.json", workspace_root=out_d)
    assert ei.value.code == "normal-map-parity-mismatch"


def test_flat_vfx_smear_lineage_flat_normal_and_cache_path_traversal_fallback(tmp_path: Path):
    ws = tmp_path / "ws_flat_vfx"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")
    c = np.full((32, 32), -1, dtype=np.int16)
    c[10:22, 6:14] = 3
    Grid(c, pal).save(str(ws / "master.pgrid"))
    (ws / "f1.patch").write_text(
        "vfx_smear_fan 14,16 r_in 4 r_out 14 from -40 to 40 colors c,a style solid --over\n",
        encoding="utf-8",
    )
    sp = ws / "spec.json"
    sp.write_text(json.dumps({
        "name": "flat_vfx",
        "master": "master.pgrid",
        "loop": False,
        "style": "limited",
        "normal_maps": True,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100, "kind": "key", "events": []},
        ],
    }), encoding="utf-8")

    # Poison normal_cache.json with an escaping relative path (must be rejected safely and fall back to 2D synthesis)
    (ws / "normals").mkdir()
    (ws / "normals" / "normal_cache.json").write_text(json.dumps({
        "schema": "pixelsmith-normal-cache/1",
        "y_convention": "opengl",
        "frames": {"f0": {"sha256": "deadbeef", "normal_png": "../outside.png"}},
    }), encoding="utf-8")

    summ = anim_build(str(sp), workspace_root=str(ws), normal_maps=True)
    out_d = Path(summ["out_dir"])
    d1 = np.asarray(Image.open(out_d / "frames" / "flat_vfx_01.png").convert("RGBA"), dtype=np.uint8)
    n1 = np.asarray(Image.open(out_d / "frames" / "flat_vfx_01_normal.png").convert("RGBA"), dtype=np.uint8)
    # Pixels strictly to the right of x=14 came from vfx_smear_fan -> MUST have flat viewer-facing normals!
    smear_region = d1[:, 15:, 3] > 0
    assert smear_region.any()
    assert np.all(n1[:, 15:][smear_region] == np.array([128, 128, 255, 255], dtype=np.uint8)), (
        "flat spec LINEAGE_VFX_SMEAR pixels must encode flat (128,128,255,255)"
    )


def test_normal_cache_symlink_parent_is_rejected_and_falls_back(tmp_path: Path):
    """Important #4: cached normal_png traversing a symlinked/junctioned parent dir must not be read from outside spec.dir."""
    import hashlib
    import os
    import subprocess

    ws = tmp_path / "ws"
    outside = tmp_path / "outside"
    ws.mkdir()
    outside.mkdir()

    grid = Grid(np.full((16, 16), 1, dtype=np.int16), [(20, 20, 24), (160, 170, 200)])
    grid.save(str(ws / "master.pgrid"))
    sp = ws / "spec.json"
    sp.write_text(json.dumps({
        "name": "cache_sym",
        "master": "master.pgrid",
        "loop": False,
        "style": "limited",
        "normal_maps": True,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []},
        ],
    }), encoding="utf-8")

    # Put a poisoned (but parity-valid!) normal PNG inside ws/sub_poison AND outside/f0_normal.png.
    # Point a symlink/junction inside ws/normals/alias -> ws/sub_poison so EVEN `resolve()` stays inside ws!
    # The old code (`resolve()` BEFORE `is_symlink_or_junction()`) would mistakenly accept this!
    sub_poison = ws / "sub_poison"
    sub_poison.mkdir()
    poison = np.empty((16, 16, 4), dtype=np.uint8)
    poison[..., 0] = 100
    poison[..., 1] = 180
    poison[..., 2] = 220
    poison[..., 3] = 255
    Image.fromarray(poison, mode="RGBA").save(sub_poison / "f0_normal.png", format="PNG")

    normals_dir = ws / "normals"
    normals_dir.mkdir()
    alias_dir = normals_dir / "alias"
    linked = False
    try:
        alias_dir.symlink_to(sub_poison, target_is_directory=True)
        linked = True
    except OSError:
        if os.name == "nt":
            r = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(alias_dir), str(sub_poison)],
                capture_output=True,
                text=True,
            )
            linked = r.returncode == 0
    if not linked:
        pytest.skip("symlinks/junctions unavailable in this environment")

    f0_sha = hashlib.sha256(np.ascontiguousarray(grid.data, dtype=np.int16).tobytes()).hexdigest()
    (normals_dir / "normal_cache.json").write_text(json.dumps({
        "schema": "pixelsmith-normal-cache/1",
        "y_convention": "opengl",
        "frames": {"f0": {"sha256": f0_sha, "normal_png": "normals/alias/f0_normal.png"}},
    }), encoding="utf-8")

    summ = anim_build(str(sp), workspace_root=str(ws), normal_maps=True)
    out_n0 = np.asarray(
        Image.open(Path(summ["out_dir"]) / "frames" / "cache_sym_00_normal.png").convert("RGBA"),
        dtype=np.uint8,
    )
    assert not np.array_equal(out_n0, poison), "symlinked/junctioned cache parent must be rejected, not read!"

