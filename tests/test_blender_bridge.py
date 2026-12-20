"""Pure-Python (Blender-free) unit & contract tests for Task 4A (`blender_bridge.py`)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pytest
from PIL import Image

from pixelsmith.anatomy import SpecError, verify_anatomy_lock
from pixelsmith.anchors import ANCHORS_SCHEMA, load_anchors
from pixelsmith.anim import build_with_resolved, load_spec, resolve_frames
from pixelsmith.aseprite_io import read_aseprite
from pixelsmith.cli import main as cli_main
from pixelsmith.export_layers import verify_standalone_manifest
from pixelsmith.ground import evaluate_ground_plane
from pixelsmith.normal_map import TRANSPARENT_NORMAL_RGBA, verify_normal_map_parity
from pixelsmith.palette import indexed_to_rgba, load_palette, srgb_to_lab


def test_detect_blender_fallback_when_absent_and_parses_version_string(monkeypatch):
    import pixelsmith.blender_bridge as bb

    assert bb.MIN_BLENDER_VERSION == (4, 2)
    assert bb.parse_blender_version("Blender 5.3.1\n\tbuild date: 2026-02-01\n") == (5, 3, 1)
    assert bb.parse_blender_version("Blender 4.2.0") == (4, 2, 0)
    assert bb.parse_blender_version("Blender 3.6.5") == (3, 6, 5)
    assert bb.parse_blender_version("Blender 5.0") == (5, 0, 0)
    assert bb.parse_blender_version("not blender") is None
    assert bb.parse_blender_version("") is None

    # 1. Absent everywhere -> clean pure-Python fallback
    monkeypatch.delenv("BLENDER_CLI", raising=False)
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setattr(bb, "_iter_windows_registry_blender_paths", lambda: [])
    monkeypatch.setattr(bb, "_iter_standard_blender_paths", lambda: [])

    absent = bb.detect_blender()
    assert absent == {
        "available": False,
        "path": None,
        "version": None,
        "version_tuple": None,
        "supported": False,
        "recommended_backend": "python_25d",
        "source": "none",
    }

    # 2. Supported Blender 5.3.1 on PATH
    seen_calls: List[Tuple[List[str], Dict[str, object]]] = []

    def _fake_run_531(argv, **kwargs):
        seen_calls.append((list(argv), dict(kwargs)))
        return subprocess.CompletedProcess(
            argv, 0, stdout="Blender 5.3.1\n\tbuild commit date: 2026-01-15\n", stderr=""
        )

    monkeypatch.setattr(shutil, "which", lambda name: "/mock/bin/blender" if name == "blender" else None)
    monkeypatch.setattr(subprocess, "run", _fake_run_531)

    found = bb.detect_blender()
    assert found == {
        "available": True,
        "path": "/mock/bin/blender",
        "version": "5.3.1",
        "version_tuple": [5, 3, 1],
        "supported": True,
        "recommended_backend": "blender",
        "source": "path",
    }
    assert len(seen_calls) == 1
    assert seen_calls[0][0] == ["/mock/bin/blender", "--version"]
    assert seen_calls[0][1].get("shell") is False
    assert seen_calls[0][1].get("timeout") == 15

    # 3. Unsupported Blender 3.6.5 via BLENDER_CLI -> available=True, supported=False, python_25d
    monkeypatch.setenv("BLENDER_CLI", "/old/blender")
    monkeypatch.setattr(shutil, "which", lambda _name: None)

    def _fake_run_365(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, stdout="Blender 3.6.5\n", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run_365)
    old = bb.detect_blender()
    assert old == {
        "available": True,
        "path": "/old/blender",
        "version": "3.6.5",
        "version_tuple": [3, 6, 5],
        "supported": False,
        "recommended_backend": "python_25d",
        "source": "env:BLENDER_CLI",
    }

    # 4. Windows Registry candidate picked when PATH/BLENDER_CLI absent, and prefers supported over unsupported
    monkeypatch.delenv("BLENDER_CLI", raising=False)
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setattr(bb, "_iter_windows_registry_blender_paths", lambda: [Path("/reg/3.6/blender.exe"), Path("/reg/5.3/blender.exe")])
    monkeypatch.setattr(bb, "_iter_standard_blender_paths", lambda: [])

    def _fake_run_multi(argv, **kwargs):
        exe = argv[0].replace("\\", "/")
        if "3.6" in exe:
            return subprocess.CompletedProcess(argv, 0, stdout="Blender 3.6.5\n", stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="Blender 5.3.1\n", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run_multi)
    from_reg = bb.detect_blender()
    assert from_reg["available"] is True
    assert from_reg["supported"] is True
    assert from_reg["version"] == "5.3.1"
    assert from_reg["source"] == "windows_registry"
    assert from_reg["recommended_backend"] == "blender"

    # 5. Timeout / OSError on explicit path fails cleanly without crashing
    def _fake_timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, timeout=15)

    monkeypatch.setattr(subprocess, "run", _fake_timeout)
    timed_out = bb.detect_blender(explicit_path="/slow/blender")
    assert timed_out["available"] is False
    assert timed_out["supported"] is False
    assert timed_out["recommended_backend"] == "python_25d"


def test_build_blender_argv_enforces_factory_startup_and_disable_autoexec():
    from pixelsmith.blender_bridge import BlenderBridgeError, build_blender_argv

    argv = build_blender_argv(
        "/opt/blender/blender",
        "/pkg/pixelsmith/blender_scripts/render_pixel_rig.py",
        ["--mode", "rig", "--out", "/work/out"],
    )
    assert argv == [
        "/opt/blender/blender",
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "1",
        "--python",
        "/pkg/pixelsmith/blender_scripts/render_pixel_rig.py",
        "--",
        "--mode",
        "rig",
        "--out",
        "/work/out",
    ]
    assert argv.index("--factory-startup") < argv.index("--python")
    assert argv.index("--disable-autoexec") < argv.index("--python")
    assert argv.index("--") == argv.index("--python") + 2

    with pytest.raises(BlenderBridgeError) as ei:
        build_blender_argv("", "script.py", [])
    assert ei.value.code == "invalid-spec-field"

    with pytest.raises(BlenderBridgeError) as ei_nul:
        build_blender_argv("blender", "script.py", ["bad\x00arg"])
    assert ei_nul.value.code == "invalid-spec-field"


def test_normalize_blender_normal_fixes_zero_alpha_background_and_interior_outline_preserves_parity():
    from pixelsmith.blender_bridge import (
        BlenderBridgeError,
        apply_selective_pixel_outline,
        normalize_blender_normal_rgba,
    )

    h, w = 64, 64
    ground_y = 50
    pal = load_palette("sweetie16")

    # Build a 2-hue quantized silhouette sitting exactly on ground_y=50 (rows 20..50, cols 18..45)
    grid = np.full((h, w), -1, dtype=np.int16)
    grid[20:36, 18:46] = 6   # green upper half (#38b764)
    grid[36 : ground_y + 1, 18:46] = 2  # red lower half (#b13e53)
    opaque = grid >= 0
    diffuse_rgba = indexed_to_rgba(grid, pal)

    # Raw Blender normal RGBA: transparent background is (0, 0, 0, 0) (failing raw parity!),
    # plus an intentional negative-Z pixel (B=15) and partial-alpha pixel (A=180) on opaque body.
    raw_norm = np.zeros((h, w, 4), dtype=np.uint8)
    raw_norm[opaque] = (140, 180, 240, 255)
    raw_norm[25, 25] = (150, 190, 15, 255)   # negative-Z (B < 128)
    raw_norm[26, 26] = (130, 170, 230, 180)  # partial-alpha on opaque pixel

    # Confirm raw Blender output fails parity BEFORE normalization
    raw_findings = verify_normal_map_parity(diffuse_rgba, raw_norm, label="raw")
    assert raw_findings, "raw (0,0,0,0) Blender normal must fail parity before normalization"

    # 1. OpenGL normalization
    norm_gl = normalize_blender_normal_rgba(raw_norm, opaque, y_convention="opengl")
    assert verify_normal_map_parity(diffuse_rgba, norm_gl, label="opengl") == []
    assert int(((norm_gl[..., 3] > 0) & (norm_gl[..., 3] < 255)).sum()) == 0
    assert tuple(norm_gl[0, 0].tolist()) == TRANSPARENT_NORMAL_RGBA
    assert tuple(norm_gl[25, 25].tolist()) == (150, 190, 128, 255)  # B clamped to +Z >= 128
    assert tuple(norm_gl[26, 26].tolist()) == (130, 170, 230, 255)  # alpha snapped to 255

    # 2. DirectX Y-flip normalization
    norm_dx = normalize_blender_normal_rgba(raw_norm, opaque, y_convention="directx")
    assert verify_normal_map_parity(diffuse_rgba, norm_dx, label="directx") == []
    assert tuple(norm_dx[25, 25].tolist()) == (150, 255 - 190, 128, 255)
    assert tuple(norm_dx[0, 0].tolist()) == TRANSPARENT_NORMAL_RGBA

    # 3. Interior-only apply_selective_pixel_outline across all 3 modes
    pal_lab = srgb_to_lab(np.asarray(pal, dtype=np.uint8))
    darkest_idx = int(np.argmin(pal_lab[:, 0]))

    out_lineless = apply_selective_pixel_outline(grid, pal, mode="lineless")
    assert np.array_equal(out_lineless, grid)
    assert out_lineless is not grid

    out_single = apply_selective_pixel_outline(grid, pal, mode="single_color")
    assert np.array_equal(out_single >= 0, opaque), "single_color outline must NOT expand silhouette"
    assert int(np.nonzero((out_single >= 0).any(axis=1))[0].max()) == ground_y
    assert int(out_single[20, 30]) == darkest_idx  # top boundary
    assert int(out_single[ground_y, 30]) == darkest_idx  # bottom boundary
    assert int(out_single[28, 30]) == 6  # deep interior untouched
    assert int(out_single[42, 30]) == 2  # deep interior untouched
    assert verify_normal_map_parity(indexed_to_rgba(out_single, pal), norm_gl, label="single") == []

    out_sel = apply_selective_pixel_outline(grid, pal, mode="selective")
    assert np.array_equal(out_sel >= 0, opaque), "selective outline must NOT expand silhouette"
    assert int(np.nonzero((out_sel >= 0).any(axis=1))[0].max()) == ground_y
    top_green_edge = int(out_sel[20, 30])
    bot_red_edge = int(out_sel[ground_y, 30])
    assert pal_lab[top_green_edge, 0] < pal_lab[6, 0], "green edge must be strictly darker than green fill"
    assert pal_lab[bot_red_edge, 0] < pal_lab[2, 0], "red edge must be strictly darker than red fill"
    assert top_green_edge != bot_red_edge, "selective outline should adapt to distinct hue families"
    assert int(out_sel[28, 30]) == 6  # deep interior untouched
    assert int(out_sel[42, 30]) == 2  # deep interior untouched
    assert verify_normal_map_parity(indexed_to_rgba(out_sel, pal), norm_gl, label="selective") == []

    with pytest.raises(BlenderBridgeError) as ei_mode:
        apply_selective_pixel_outline(grid, pal, mode="thick_outer")
    assert ei_mode.value.code == "invalid-spec-field"


def _make_synthetic_frame_passes(
    h: int,
    w: int,
    boxes: List[Tuple[str, Tuple[int, int, int, int], Tuple[int, int, int], Tuple[int, int, int]]],
    *,
    raw_zero_bg_normal: bool = True,
    stray_partid_px: Tuple[int, int, Tuple[int, int, int]] | None = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Synthesize (diffuse_rgba, raw_normal_rgba, partid_rgba) for a list of (name, (x0,y0,x1,y1), diff_rgb, partid_rgb)."""
    diff = np.zeros((h, w, 4), dtype=np.uint8)
    norm = np.zeros((h, w, 4), dtype=np.uint8)
    if not raw_zero_bg_normal:
        norm[..., 0] = 128
        norm[..., 1] = 128
        norm[..., 2] = 255
    pid = np.zeros((h, w, 4), dtype=np.uint8)

    for _name, (x0, y0, x1, y1), d_rgb, p_rgb in boxes:
        diff[y0 : y1 + 1, x0 : x1 + 1] = (*d_rgb, 255)
        pid[y0 : y1 + 1, x0 : x1 + 1] = (*p_rgb, 255)
        # Smooth dome-like tangent-space normal across box
        cx = 0.5 * (x0 + x1)
        cy = 0.5 * (y0 + y1)
        rx = max(1.0, 0.5 * (x1 - x0 + 1))
        ry = max(1.0, 0.5 * (y1 - y0 + 1))
        for py in range(y0, y1 + 1):
            for px in range(x0, x1 + 1):
                nx = max(-0.8, min(0.8, (px - cx) / rx * 0.7))
                ny = max(-0.8, min(0.8, -(py - cy) / ry * 0.7))
                nz = max(0.2, float(np.sqrt(max(0.04, 1.0 - nx * nx - ny * ny))))
                norm[py, px] = (
                    int(round((nx * 0.5 + 0.5) * 255)),
                    int(round((ny * 0.5 + 0.5) * 255)),
                    int(round((nz * 0.5 + 0.5) * 255)),
                    255,
                )

    if stray_partid_px is not None:
        sx, sy, srgb = stray_partid_px
        pid[sy, sx] = (*srgb, 255)

    return diff, norm, pid


def test_quantize_blender_passes_single_mesh_and_multipart_emits_valid_m2_project(tmp_path: Path):
    from pixelsmith.blender_bridge import (
        BLENDER_LAYER_SPECS,
        quantize_blender_passes_to_m2_project,
    )

    assert [ld["id"] for ld in BLENDER_LAYER_SPECS] == ["vfx_back", "body", "detail_overlay", "vfx_front"]
    assert [ld["z"] for ld in BLENDER_LAYER_SPECS] == [10, 20, 30, 40]

    ws = tmp_path / "ws_blender"
    ws.mkdir()
    (ws / ".git").mkdir()

    # ------------------------------------------------------------------
    # Case A: Single-mesh ({"body": (255, 0, 0)}), 3 frames, 32x32, ground_y=26
    #   f0: (10..21, 10..26) neutral standing on floor (12x17)
    #   f1: (9..21, 13..28) crouch squash intentionally sinking 2px below ground_y=26 -> clamp dy=-2 & sync anchors!
    #   f2: (10..20, 8..24) upward jump lift -> MUST NOT be pushed down, dy=0!
    # ------------------------------------------------------------------
    s_diffs, s_norms, s_pids = [], [], []
    for x0, y0, x1, y1 in ((10, 10, 21, 26), (9, 13, 21, 28), (10, 8, 20, 24)):
        d, n, p = _make_synthetic_frame_passes(
            32,
            32,
            [("body", (x0, y0, x1, y1), (56, 183, 100), (255, 0, 0))],
        )
        s_diffs.append(d)
        s_norms.append(n)
        s_pids.append(p)

    single_raw_anchors = {
        "frames": {
            "f0": {"points": {"torso_center": {"x": 15.5, "y": 18.0}, "foot_r": {"x": 18.0, "y": 26.0}}},
            "f1": {"points": {"torso_center": {"x": 15.5, "y": 21.0}, "foot_r": {"x": 18.0, "y": 28.0}}},
            "f2": {"points": {"torso_center": {"x": 15.5, "y": 16.0}, "foot_r": {"x": 18.0, "y": 24.0}}},
        }
    }
    single_dir = ws / "single_mesh_jump"
    s_rep = quantize_blender_passes_to_m2_project(
        diffuse_frames=s_diffs,
        normal_frames=s_norms,
        partid_frames=s_pids,
        part_id_legend={"body": (255, 0, 0)},
        raw_anchors=single_raw_anchors,
        palette_spec="sweetie16",
        outline_mode="selective",
        form_mode="volumetric_2d",
        ground_y=26,
        action="jump",
        out_dir=single_dir,
        durations_ms=[120, 90, 110],
        normal_maps=True,
        normal_y_convention="opengl",
        workspace_root=ws,
        spec_name="slime_blender_jump",
        loop=False,
    )

    assert s_rep["ground_y"] == 26
    assert s_rep["ground_clamp_dy"] == [0, -2, 0]
    assert s_rep["layer_ids"] == ["vfx_back", "body", "detail_overlay", "vfx_front"]

    # Check layers.json & anatomy.json
    s_layers_raw = json.loads((single_dir / "layers.json").read_text(encoding="utf-8"))
    assert [l["id"] for l in s_layers_raw["layers"]] == ["vfx_back", "body", "detail_overlay", "vfx_front"]
    assert [l["z"] for l in s_layers_raw["layers"]] == [10, 20, 30, 40]
    s_anat_raw = json.loads((single_dir / "anatomy.json").read_text(encoding="utf-8"))
    assert "body" in s_anat_raw["parts"] and not s_anat_raw["parts"]["body"].get("ephemeral_vfx", False)
    for ov_part in ("vfx_back", "detail_overlay", "vfx_front"):
        assert s_anat_raw["parts"][ov_part]["ephemeral_vfx"] is True

    # Check anchors.json synced with dy=-2 on f1 and untouched on f2
    s_anc = load_anchors(single_dir / "anchors.json")
    assert s_anc["schema"] == ANCHORS_SCHEMA
    assert s_anc["source_backend"] == "blender"
    assert s_anc["ground_y"] == 26
    assert s_anc["frames"]["f0"]["points"]["foot_r"]["y"] == pytest.approx(26.0)
    assert s_anc["frames"]["f1"]["points"]["foot_r"]["y"] == pytest.approx(26.0)
    assert s_anc["frames"]["f1"]["points"]["torso_center"]["y"] == pytest.approx(19.0)
    assert s_anc["frames"]["f2"]["points"]["foot_r"]["y"] == pytest.approx(24.0)

    # Check normal_cache.json has BOTH sha256/normal_png AND body_sha256/body_normal_png
    s_cache = json.loads((single_dir / "normals" / "normal_cache.json").read_text(encoding="utf-8"))
    assert s_cache["schema"] == "pixelsmith-normal-cache/1"
    assert s_cache["y_convention"] == "opengl"

    # Load spec, resolve frames, check 0px ground penetration, 0px normal parity, lock validity
    verify_anatomy_lock(str(single_dir / "spec.json"), workspace_root=str(ws))
    s_spec = load_spec(str(single_dir / "spec.json"), workspace_root=str(ws))
    assert s_spec.pipeline_mode == "hybrid_3d_2d"
    assert s_spec.ground_policy == "fixed_floor"
    assert s_spec.ground_y == 26
    s_frames = resolve_frames(s_spec)
    assert len(s_frames) == 3
    s_gy, s_gp_findings = evaluate_ground_plane(s_spec, s_frames)
    assert s_gy == 26
    assert s_gp_findings == []

    for rf in s_frames:
        fid = rf.spec.id
        entry = s_cache["frames"][fid]
        assert "sha256" in entry and "normal_png" in entry
        assert "body_sha256" in entry and "body_normal_png" in entry
        assert (single_dir / entry["normal_png"]).is_file()
        assert (single_dir / entry["body_normal_png"]).is_file()
        d_rgba = np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
        n_rgba = np.asarray(Image.open(single_dir / entry["normal_png"]).convert("RGBA"), dtype=np.uint8)
        bn_rgba = np.asarray(Image.open(single_dir / entry["body_normal_png"]).convert("RGBA"), dtype=np.uint8)
        assert verify_normal_map_parity(d_rgba, n_rgba, label=f"single_{fid}") == []
        assert verify_normal_map_parity(d_rgba, bn_rgba, label=f"single_body_{fid}") == []

    # Build strictly via CLI with --aseprite --normal-maps and verify manifest + 0px .aseprite diff!
    s_out = single_dir / "out"
    rc = cli_main([
        "anim",
        "build",
        str(single_dir / "spec.json"),
        "-o",
        str(s_out),
        "--workspace-root",
        str(ws),
        "--strict",
        "--aseprite",
        "--normal-maps",
    ])
    assert rc == 0
    s_mrep = verify_standalone_manifest(s_out / "manifest.json", workspace_root=str(ws))
    assert s_mrep["ok"] is True
    assert s_mrep["rgba_diff_px"] == 0

    # Verify anim build hit our normal_cache.json verbatim (0px / 0-byte normal drift)
    for k in range(len(s_frames)):
        built_n = (s_out / "frames" / f"slime_blender_jump_{k:02d}_normal.png").read_bytes()
        cached_n = (single_dir / "normals" / f"f{k}_normal.png").read_bytes()
        assert built_n == cached_n, f"frame f{k} normal build missed normal_cache.json"

    s_ase = read_aseprite(s_out / "slime_blender_jump.aseprite")
    assert [l.name for l in s_ase.layers] == ["vfx_back", "body", "detail_overlay", "vfx_front"]
    assert len(s_ase.composite_grids) == len(s_frames)
    for k, rf in enumerate(s_frames):
        assert np.array_equal(s_ase.composite_grids[k].data, rf.grid.data)
        assert np.array_equal(s_ase.layer_grids["body"][k].data, rf.m2_state.layer_colors["body"])

    # ------------------------------------------------------------------
    # Case B: Multi-part (torso, head, weapon), 4 frames, 48x48, ground_y=40
    #   f1 sinks 2px below ground_y=40 -> clamp dy=-2 + anchor sync
    #   Also includes a stray blended pixel in partid to verify nearest-RGB fallback!
    # ------------------------------------------------------------------
    part_legend = {
        "torso": (255, 0, 0),
        "head": (0, 255, 0),
        "weapon": (0, 0, 255),
    }
    m_diffs, m_norms, m_pids = [], [], []
    # Small coherent movements (gentle breathing + weapon swing) so anim build --strict passes cleanly
    frame_configs = [
        # (torso_box, head_box, weapon_box)
        ((16, 22, 31, 40), (19, 12, 28, 21), (32, 20, 38, 30)),  # f0: bottom=40
        ((16, 24, 31, 42), (19, 14, 28, 23), (32, 21, 39, 31)),  # f1: bottom=42 -> clamp dy=-2!
        ((16, 21, 31, 39), (19, 11, 28, 20), (32, 18, 40, 28)),  # f2: lift bottom=39 (dy=0)
        ((16, 22, 31, 40), (19, 12, 28, 21), (32, 19, 39, 29)),  # f3: return bottom=40
    ]
    for idx, (tb, hb, wb) in enumerate(frame_configs):
        stray = (32, 24, (10, 20, 240)) if idx == 0 else None  # near-blue -> nearest RGB maps to "weapon"
        d, n, p = _make_synthetic_frame_passes(
            48,
            48,
            [
                ("torso", tb, (177, 62, 83), part_legend["torso"]),
                ("head", hb, (255, 205, 117), part_legend["head"]),
                ("weapon", wb, (148, 176, 194), part_legend["weapon"]),
            ],
            stray_partid_px=stray,
        )
        m_diffs.append(d)
        m_norms.append(n)
        m_pids.append(p)

    multi_raw_anchors = {
        "f0": {"torso_center": {"x": 23.5, "y": 31.0}, "head": {"x": 23.5, "y": 16.5}, "weapon_tip": {"x": 38.0, "y": 25.0}},
        "f1": {"torso_center": {"x": 23.5, "y": 33.0}, "head": {"x": 23.5, "y": 18.5}, "weapon_tip": {"x": 39.0, "y": 26.0}},
        "f2": {"torso_center": {"x": 23.5, "y": 30.0}, "head": {"x": 23.5, "y": 15.5}, "weapon_tip": {"x": 40.0, "y": 23.0}},
        "f3": {"torso_center": {"x": 23.5, "y": 31.0}, "head": {"x": 23.5, "y": 16.5}, "weapon_tip": {"x": 39.0, "y": 24.0}},
    }

    multi_dir = ws / "multipart_attack"
    m_rep = quantize_blender_passes_to_m2_project(
        diffuse_frames=m_diffs,
        normal_frames=m_norms,
        partid_frames=m_pids,
        part_id_legend=part_legend,
        raw_anchors=multi_raw_anchors,
        palette_spec="sweetie16",
        outline_mode="selective",
        form_mode="flat_cel",
        ground_y=40,
        action="attack",
        out_dir=multi_dir,
        durations_ms=[120, 80, 140, 100],
        normal_maps=True,
        normal_y_convention="opengl",
        workspace_root=ws,
        spec_name="knight_blender_attack",
        loop=False,
    )

    assert m_rep["ground_clamp_dy"] == [0, -2, 0, 0]
    m_anc = load_anchors(multi_dir / "anchors.json")
    assert m_anc["frames"]["f1"]["points"]["weapon_tip"]["y"] == pytest.approx(24.0)
    assert m_anc["frames"]["f1"]["points"]["head"]["y"] == pytest.approx(16.5)

    m_vp = json.loads((multi_dir / "visual_plan.json").read_text(encoding="utf-8"))
    assert m_vp["form"]["mode"] == "flat_cel"
    assert m_vp["planes"]["depth_order"] == ["vfx_back", "body", "detail_overlay", "vfx_front"]

    m_spec = load_spec(str(multi_dir / "spec.json"), workspace_root=str(ws))
    m_frames = resolve_frames(m_spec)
    assert len(m_frames) == 4
    # Stray near-blue pixel at (32, 24) on f0 MUST map to "weapon" part index
    weapon_idx = m_spec.anatomy_spec.part_to_idx["weapon"]
    assert int(m_frames[0].m2_state.layer_parts["body"][24, 32]) == weapon_idx
    # Floor check & normal parity
    m_gy, m_gp_findings = evaluate_ground_plane(m_spec, m_frames)
    assert m_gy == 40
    assert m_gp_findings == []

    m_out = multi_dir / "out"
    summary, _built_spec, built_frames, cached_lint = build_with_resolved(
        str(multi_dir / "spec.json"),
        out_dir=str(m_out),
        workspace_root=str(ws),
        require_lock=True,
        aseprite=True,
        normal_maps=True,
    )
    assert summary["normal_maps"] is True
    assert cached_lint is not None
    assert [f for f in cached_lint["findings"] if f["level"] == "warn"] == []

    m_mrep = verify_standalone_manifest(m_out / "manifest.json", workspace_root=str(ws))
    assert m_mrep["ok"] is True
    assert m_mrep["rgba_diff_px"] == 0

    m_ase = read_aseprite(m_out / "knight_blender_attack.aseprite")
    assert [l.name for l in m_ase.layers] == ["vfx_back", "body", "detail_overlay", "vfx_front"]
    for k, rf in enumerate(built_frames):
        assert np.array_equal(m_ase.composite_grids[k].data, rf.grid.data)


def test_quantize_blender_passes_rejects_invalid_inputs_and_path_escape(tmp_path: Path):
    from pixelsmith.blender_bridge import BlenderBridgeError, quantize_blender_passes_to_m2_project

    ws = tmp_path / "ws_neg"
    ws.mkdir()
    (ws / ".git").mkdir()

    d, n, p = _make_synthetic_frame_passes(
        16, 16, [("body", (4, 4, 11, 12), (56, 183, 100), (255, 0, 0))]
    )

    # Path escape outside workspace_root
    with pytest.raises(SpecError) as ei_esc:
        quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec="sweetie16",
            outline_mode="selective",
            form_mode="volumetric_2d",
            ground_y=12,
            action="idle",
            out_dir=tmp_path / "outside_ws",
            durations_ms=[100],
            workspace_root=ws,
        )
    assert ei_esc.value.code == "path-escapes-trusted-root"

    # Approval key rejected in raw_anchors
    with pytest.raises(BlenderBridgeError) as ei_app:
        quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={"approved": True},
            palette_spec="sweetie16",
            outline_mode="selective",
            form_mode="volumetric_2d",
            ground_y=12,
            action="idle",
            out_dir=ws / "bad_app",
            durations_ms=[100],
            workspace_root=ws,
        )
    assert ei_app.value.code == "ai-approval-field-forbidden"

    # Out-of-bounds ground_y
    with pytest.raises(BlenderBridgeError) as ei_gy:
        quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec="sweetie16",
            outline_mode="selective",
            form_mode="volumetric_2d",
            ground_y=16,
            action="idle",
            out_dir=ws / "bad_gy",
            durations_ms=[100],
            workspace_root=ws,
        )
    assert ei_gy.value.code == "invalid-spec-field"

    # Invalid form_mode
    with pytest.raises(BlenderBridgeError) as ei_fm:
        quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec="sweetie16",
            outline_mode="selective",
            form_mode="voxel_3d",
            ground_y=12,
            action="idle",
            out_dir=ws / "bad_fm",
            durations_ms=[100],
            workspace_root=ws,
        )
    assert ei_fm.value.code == "invalid-spec-field"

    # Unknown top-level key in raw_anchors rejected (closed schema)
    with pytest.raises(BlenderBridgeError) as ei_unk:
        quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={"unexpected_key": 123},
            palette_spec="sweetie16",
            outline_mode="selective",
            form_mode="volumetric_2d",
            ground_y=12,
            action="idle",
            out_dir=ws / "bad_unk",
            durations_ms=[100],
            workspace_root=ws,
        )
    assert ei_unk.value.code == "unknown-schema-field"

    # Boolean coordinate rejected strictly in raw_anchors
    with pytest.raises(BlenderBridgeError) as ei_bool:
        quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={"f0": {"foot_r": {"x": 8.0, "y": True}}},
            palette_spec="sweetie16",
            outline_mode="selective",
            form_mode="volumetric_2d",
            ground_y=12,
            action="idle",
            out_dir=ws / "bad_bool",
            durations_ms=[100],
            workspace_root=ws,
        )
    assert ei_bool.value.code == "invalid-field-type"


def test_palette_spec_enforces_workspace_containment_and_rejects_symlinks_dirs_and_non_strings(
    tmp_path: Path, monkeypatch
):
    import pixelsmith.blender_bridge as bb

    ws = tmp_path / "ws_pal"
    ws.mkdir()
    (ws / ".git").mkdir()

    d, n, p = _make_synthetic_frame_passes(
        16, 16, [("body", (4, 4, 11, 12), (56, 183, 100), (255, 0, 0))]
    )

    # 1. Valid in-workspace .hex palette file succeeds
    in_pal = ws / "in_ws.hex"
    in_pal.write_text("#1a1c2c\n#38b764\n#f4f4f4\n", encoding="utf-8")
    rep_in = bb.quantize_blender_passes_to_m2_project(
        diffuse_frames=[d],
        normal_frames=[n],
        partid_frames=[p],
        part_id_legend={"body": (255, 0, 0)},
        raw_anchors={},
        palette_spec=str(in_pal),
        ground_y=12,
        action="idle",
        out_dir=ws / "ok_file_pal",
        durations_ms=[100],
        workspace_root=ws,
    )
    assert Path(rep_in["spec"]).is_file()

    # 2. Valid inline hex list succeeds without touching filesystem
    rep_hex = bb.quantize_blender_passes_to_m2_project(
        diffuse_frames=[d],
        normal_frames=[n],
        partid_frames=[p],
        part_id_legend={"body": (255, 0, 0)},
        raw_anchors={},
        palette_spec="#1a1c2c,#38b764,#f4f4f4",
        ground_y=12,
        action="idle",
        out_dir=ws / "ok_inline_hex",
        durations_ms=[100],
        workspace_root=ws,
    )
    assert Path(rep_hex["spec"]).is_file()

    # 3. Out-of-workspace palette file MUST be rejected with path-escapes-trusted-root
    out_pal = tmp_path / "outside_secret.hex"
    out_pal.write_text("#000000\n#ffffff\n", encoding="utf-8")
    with pytest.raises(bb.BlenderBridgeError) as ei_out:
        bb.quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec=str(out_pal),
            ground_y=12,
            action="idle",
            out_dir=ws / "esc_pal_out",
            durations_ms=[100],
            workspace_root=ws,
        )
    assert ei_out.value.code == "path-escapes-trusted-root"
    assert not (ws / "esc_pal_out").exists()

    # 4. Symlinked palette file inside workspace (portable monkeypatch) MUST be rejected
    sym_pal = ws / "symlink_pal.hex"
    sym_pal.write_text("#000000\n#ffffff\n", encoding="utf-8")
    orig_is_sym = bb.is_symlink_or_junction

    def _mock_sym_pal(path_obj: Path) -> bool:
        if Path(path_obj).name == "symlink_pal.hex":
            return True
        return orig_is_sym(path_obj)

    monkeypatch.setattr(bb, "is_symlink_or_junction", _mock_sym_pal)
    for wr_arg in (ws, None):
        with pytest.raises(bb.BlenderBridgeError) as ei_sym:
            bb.quantize_blender_passes_to_m2_project(
                diffuse_frames=[d],
                normal_frames=[n],
                partid_frames=[p],
                part_id_legend={"body": (255, 0, 0)},
                raw_anchors={},
                palette_spec=str(sym_pal),
                ground_y=12,
                action="idle",
                out_dir=ws / f"sym_pal_out_{wr_arg is not None}",
                durations_ms=[100],
                workspace_root=wr_arg,
            )
        assert ei_sym.value.code == "path-escapes-trusted-root"
    monkeypatch.setattr(bb, "is_symlink_or_junction", orig_is_sym)

    # 5. Directory path passed as palette_spec MUST raise BlenderBridgeError (never PermissionError/IsADirectoryError)
    pal_dir = ws / "pal_subdir"
    pal_dir.mkdir()
    for bad_dir_spec, wr_arg in ((".", ws), (".", None), (str(pal_dir), ws), (str(pal_dir), None)):
        with pytest.raises(bb.BlenderBridgeError):
            bb.quantize_blender_passes_to_m2_project(
                diffuse_frames=[d],
                normal_frames=[n],
                partid_frames=[p],
                part_id_legend={"body": (255, 0, 0)},
                raw_anchors={},
                palette_spec=bad_dir_spec,
                ground_y=12,
                action="idle",
                out_dir=ws / "dir_pal_out",
                durations_ms=[100],
                workspace_root=wr_arg,
            )

    # 6. Non-string & NUL-byte palette_spec MUST raise BlenderBridgeError (never AttributeError)
    for bad_val in (123, None, Path("sweetie16"), ""):
        with pytest.raises(bb.BlenderBridgeError) as ei_type:
            bb.quantize_blender_passes_to_m2_project(
                diffuse_frames=[d],
                normal_frames=[n],
                partid_frames=[p],
                part_id_legend={"body": (255, 0, 0)},
                raw_anchors={},
                palette_spec=bad_val,  # type: ignore[arg-type]
                ground_y=12,
                action="idle",
                out_dir=ws / "non_str_pal_out",
                durations_ms=[100],
                workspace_root=ws,
            )
        assert ei_type.value.code == "invalid-field-type"

    with pytest.raises(bb.BlenderBridgeError) as ei_nul:
        bb.quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec="sweetie16\x00evil",
            ground_y=12,
            action="idle",
            out_dir=ws / "nul_pal_out",
            durations_ms=[100],
            workspace_root=ws,
        )
    assert ei_nul.value.code == "invalid-relative-path"


def test_preexisting_symlink_children_inside_out_dir_fail_before_any_write(
    tmp_path: Path, monkeypatch
):
    import pixelsmith.blender_bridge as bb

    ws = tmp_path / "ws_sym_out"
    ws.mkdir()
    (ws / ".git").mkdir()

    d, n, p = _make_synthetic_frame_passes(
        16, 16, [("body", (4, 4, 11, 12), (56, 183, 100), (255, 0, 0))]
    )
    orig_is_sym = bb.is_symlink_or_junction

    # 1. Symlinked child file `out_dir/spec.json` -> MUST fail BEFORE any file is written
    out_spec_sym = ws / "out_spec_sym"
    out_spec_sym.mkdir()
    monkeypatch.setattr(
        bb,
        "is_symlink_or_junction",
        lambda path_obj: (Path(path_obj).name == "spec.json") or orig_is_sym(path_obj),
    )
    with pytest.raises(bb.BlenderBridgeError) as ei_sp:
        bb.quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec="sweetie16",
            ground_y=12,
            action="idle",
            out_dir=out_spec_sym,
            durations_ms=[100],
            normal_maps=True,
            workspace_root=ws,
        )
    assert ei_sp.value.code == "path-escapes-trusted-root"
    assert list(out_spec_sym.iterdir()) == [], "must fail BEFORE writing any files into out_dir"

    # 2. Symlinked child directory `out_dir/normals` -> MUST fail BEFORE any file is written
    out_norm_sym = ws / "out_norm_sym"
    out_norm_sym.mkdir()
    monkeypatch.setattr(
        bb,
        "is_symlink_or_junction",
        lambda path_obj: (Path(path_obj).name == "normals") or orig_is_sym(path_obj),
    )
    with pytest.raises(bb.BlenderBridgeError) as ei_nm:
        bb.quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec="sweetie16",
            ground_y=12,
            action="idle",
            out_dir=out_norm_sym,
            durations_ms=[100],
            normal_maps=True,
            workspace_root=ws,
        )
    assert ei_nm.value.code == "path-escapes-trusted-root"
    assert list(out_norm_sym.iterdir()) == [], "must fail BEFORE writing any files when normals/ is a symlink"

    # 3. Symlinked file inside `out_dir/normals/f0_normal.png` -> MUST fail BEFORE any file is written
    out_nfile_sym = ws / "out_nfile_sym"
    (out_nfile_sym / "normals").mkdir(parents=True)
    monkeypatch.setattr(
        bb,
        "is_symlink_or_junction",
        lambda path_obj: (Path(path_obj).name == "f0_normal.png") or orig_is_sym(path_obj),
    )
    with pytest.raises(bb.BlenderBridgeError) as ei_nf:
        bb.quantize_blender_passes_to_m2_project(
            diffuse_frames=[d],
            normal_frames=[n],
            partid_frames=[p],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec="sweetie16",
            ground_y=12,
            action="idle",
            out_dir=out_nfile_sym,
            durations_ms=[100],
            normal_maps=True,
            workspace_root=ws,
        )
    assert ei_nf.value.code == "path-escapes-trusted-root"
    assert sorted(x.name for x in out_nfile_sym.iterdir()) == ["normals"]
    assert list((out_nfile_sym / "normals").iterdir()) == []


def test_symlinked_ancestor_above_workspace_root_allowed_for_macos_var_folders(
    tmp_path: Path, monkeypatch
):
    import pixelsmith.anatomy as anat_mod
    import pixelsmith.blender_bridge as bb

    # Simulate macOS `/var -> /private/var` ancestor above workspace_root
    fake_var = tmp_path / "var"
    ws = fake_var / "folders" / "ab" / "ws"
    ws.mkdir(parents=True)
    (ws / ".git").mkdir()

    pal_file = ws / "local.hex"
    pal_file.write_text("#1a1c2c\n#38b764\n#f4f4f4\n", encoding="utf-8")

    orig_anat_sym = anat_mod.is_symlink_or_junction
    fake_var_abs = fake_var.resolve(strict=True)

    def _macos_var_symlink(path_obj: Path) -> bool:
        try:
            if Path(path_obj).resolve(strict=False) == fake_var_abs:
                return True
        except OSError:
            pass
        return orig_anat_sym(path_obj)

    monkeypatch.setattr(anat_mod, "is_symlink_or_junction", _macos_var_symlink)
    monkeypatch.setattr(bb, "is_symlink_or_junction", _macos_var_symlink)

    d, n, p = _make_synthetic_frame_passes(
        16, 16, [("body", (4, 4, 11, 12), (56, 183, 100), (255, 0, 0))]
    )

    # 1. Explicit workspace_root under symlinked ancestor `/var` MUST succeed
    out_dir = ws / "proj_under_var"
    rep = bb.quantize_blender_passes_to_m2_project(
        diffuse_frames=[d],
        normal_frames=[n],
        partid_frames=[p],
        part_id_legend={"body": (255, 0, 0)},
        raw_anchors={},
        palette_spec=str(pal_file),
        ground_y=12,
        action="idle",
        out_dir=out_dir,
        durations_ms=[100],
        normal_maps=True,
        workspace_root=ws,
    )
    assert Path(rep["spec"]).is_file()
    assert Path(rep["normal_cache"]).is_file()

    # 2. Standalone (workspace_root=None) under symlinked ancestor `/var` MUST also succeed
    standalone_parent = fake_var / "folders" / "standalone_tmp"
    standalone_parent.mkdir(parents=True)
    standalone_pal = fake_var / "direct.hex"
    standalone_pal.write_text("#1a1c2c\n#38b764\n#f4f4f4\n", encoding="utf-8")
    rep_standalone = bb.quantize_blender_passes_to_m2_project(
        diffuse_frames=[d],
        normal_frames=[n],
        partid_frames=[p],
        part_id_legend={"body": (255, 0, 0)},
        raw_anchors={},
        palette_spec=str(standalone_pal),
        ground_y=12,
        action="idle",
        out_dir=standalone_parent / "proj_standalone",
        durations_ms=[100],
        normal_maps=True,
        workspace_root=None,
    )
    assert Path(rep_standalone["spec"]).is_file()
    assert Path(rep_standalone["normal_cache"]).is_file()
