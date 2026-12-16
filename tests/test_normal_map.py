"""Tests for pixelsmith.normal_map (Task 1): tangent-space encoding, 2D synthesis, sheet packing, parity, and CLI."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from pixelsmith.cli import main
from pixelsmith.grid import Grid
from pixelsmith.normal_map import (
    FLAT_NORMAL_RGBA,
    NORMAL_Y_CONVENTIONS,
    TRANSPARENT_NORMAL_RGBA,
    encode_normal_rgba,
    pack_normal_sheet,
    synthesize_normal_map_2d,
    verify_normal_map_parity,
)
from pixelsmith.palette import load_palette


def test_encode_normal_rgba_opengl_vs_directx_and_alpha_lock():
    assert NORMAL_Y_CONVENTIONS == ("opengl", "directx")
    normals = np.zeros((2, 3, 3), dtype=np.float32)
    normals[0, 0] = (0.0, 0.0, 1.0)   # flat forward
    normals[0, 1] = (1.0, 0.0, 0.0)   # +X right
    normals[0, 2] = (0.0, 1.0, 0.0)   # +Y up
    normals[1, 0] = (0.0, -1.0, 0.0)  # -Y down
    normals[1, 1] = (0.0, 0.0, -0.5)  # invalid negative Z must be clamped >= 0 -> B >= 128
    normals[1, 2] = (0.5, 0.5, 0.5)   # transparent pixel must become exact TRANSPARENT_NORMAL_RGBA
    alpha = np.array([[True, True, True], [True, True, False]], dtype=bool)

    gl = encode_normal_rgba(normals, alpha, y_convention="opengl")
    dx = encode_normal_rgba(normals, alpha, y_convention="directx")

    assert tuple(gl[0, 0].tolist()) == FLAT_NORMAL_RGBA
    assert tuple(gl[0, 1].tolist()) == (255, 128, 128, 255)
    assert tuple(gl[0, 2].tolist()) == (128, 255, 128, 255)
    assert tuple(dx[0, 2].tolist()) == (128, 0, 128, 255)
    assert tuple(gl[1, 0].tolist()) == (128, 0, 128, 255)
    assert tuple(dx[1, 0].tolist()) == (128, 255, 128, 255)
    assert int(gl[1, 1, 2]) >= 128 and int(gl[1, 1, 3]) == 255
    assert tuple(gl[1, 2].tolist()) == TRANSPARENT_NORMAL_RGBA
    assert tuple(dx[1, 2].tolist()) == TRANSPARENT_NORMAL_RGBA

    with pytest.raises(ValueError, match="y_convention"):
        encode_normal_rgba(normals, alpha, y_convention="vulkan_invalid")


def test_synthesize_2d_dome_orientation_part_isolation_no_cross_part_bleed_and_vfx_flat():
    pal = load_palette("sweetie16")
    # Build two touching 12x12 blocks side-by-side: part 0 (left) bright, part 1 (right) dark, plus a VFX strip
    h, w = 20, 32
    data = np.full((h, w), -1, dtype=np.int16)
    part_grid = np.full((h, w), -1, dtype=np.int16)
    vfx_mask = np.zeros((h, w), dtype=bool)

    # Part 0: x in [2..13], y in [4..15] — very bright color (index 12 = white in sweetie16)
    bright_idx = int(np.argmax([0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in pal]))
    dark_idx = int(np.argmin([0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in pal]))
    data[4:16, 2:14] = bright_idx
    part_grid[4:16, 2:14] = 0

    # Part 1: x in [14..25], y in [4..15] — uniform dark color touching part 0 along x=13|14
    data[4:16, 14:26] = dark_idx
    part_grid[4:16, 14:26] = 1

    # VFX streak: x in [26..30], y in [8..11]
    data[8:12, 26:31] = bright_idx
    vfx_mask[8:12, 26:31] = True

    g = Grid(data, pal)
    n_both = synthesize_normal_map_2d(g, part_grid=part_grid, vfx_mask=vfx_mask, micro_strength=0.45)

    # Compare part 1 normals when part 0 is bright vs when part 0 is dark (Review Focus #4: zero cross-part luminance bleed!)
    data_alt = data.copy()
    data_alt[4:16, 2:14] = dark_idx
    n_alt = synthesize_normal_map_2d(Grid(data_alt, pal), part_grid=part_grid, vfx_mask=vfx_mask, micro_strength=0.45)
    assert np.array_equal(n_both[4:16, 14:26], n_alt[4:16, 14:26]), "luminance bled across part boundary into part 1!"

    # Macro dome orientation in OpenGL (+Y up): top edge of part 0 has G > 128, bottom has G < 128, left R < 128, right R > 128
    assert int(n_both[4, 8, 1]) > 140
    assert int(n_both[15, 8, 1]) < 116
    assert int(n_both[10, 2, 0]) < 116
    assert int(n_both[10, 13, 0]) > 140

    # VFX pixels must encode exact flat viewer-facing (128, 128, 255, 255)
    vfx_px = n_both[vfx_mask]
    assert np.all(vfx_px == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))

    # Alpha parity and quantization check
    diffuse_rgba = np.asarray(g.to_image(1), dtype=np.uint8)
    assert verify_normal_map_parity(diffuse_rgba, n_both) == []

    n_quant = synthesize_normal_map_2d(g, part_grid=part_grid, vfx_mask=vfx_mask, quantize_steps=4)
    assert verify_normal_map_parity(diffuse_rgba, n_quant) == []


def test_pack_normal_sheet_and_verify_parity_positive_and_negative():
    pal = load_palette("sweetie16")
    frames_g = []
    frames_n = []
    for k in range(3):
        arr = np.full((12, 12), -1, dtype=np.int16)
        arr[2 + k : 9 + k, 3:9] = 4
        g = Grid(arr, pal)
        frames_g.append(g)
        frames_n.append(synthesize_normal_map_2d(g))

    sheet_bytes, (sw, sh, cols) = pack_normal_sheet(frames_n, columns=2)
    assert (sw, sh, cols) == (24, 24, 2)
    im = Image.open(io.BytesIO(sheet_bytes))
    assert im.size == (24, 24) and im.mode == "RGBA"

    # Negative parity checks
    diff0 = np.asarray(frames_g[0].to_image(1), dtype=np.uint8)
    norm0 = frames_n[0].copy()
    assert verify_normal_map_parity(diff0, norm0) == []

    # 1. Alpha mismatch
    bad_alpha = norm0.copy()
    bad_alpha[0, 0, 3] = 255
    errs = verify_normal_map_parity(diff0, bad_alpha)
    assert any(e["code"] == "normal-map-parity-mismatch" for e in errs)

    # 2. Invalid B < 128 on opaque pixel
    bad_z = norm0.copy()
    bad_z[4, 5, 2] = 60
    errs_z = verify_normal_map_parity(diff0, bad_z)
    assert any(e["code"] == "normal-map-parity-mismatch" for e in errs_z)

    # 3. Dirty transparent pixel (not exact 128,128,255,0)
    bad_tr = norm0.copy()
    bad_tr[0, 0] = (0, 0, 0, 0)
    errs_tr = verify_normal_map_parity(diff0, bad_tr)
    assert any(e["code"] == "normal-map-parity-mismatch" for e in errs_tr)


def test_cli_normal_map_roundtrip_and_invalid_convention(tmp_path: Path, capsys):
    pal = load_palette("sweetie16")
    arr = np.full((16, 16), -1, dtype=np.int16)
    arr[3:13, 4:12] = 5
    arr[5:11, 6:10] = 10
    pgrid_p = tmp_path / "hero.pgrid"
    Grid(arr, pal).save(str(pgrid_p))

    out_p = tmp_path / "hero_normal.png"
    rc = main(["normal-map", str(pgrid_p), "-o", str(out_p)])
    assert rc == 0
    assert out_p.is_file()
    out_txt = capsys.readouterr().out
    assert "normal-map:" in out_txt

    diff_rgba = np.asarray(Grid(arr, pal).to_image(1), dtype=np.uint8)
    norm_rgba = np.asarray(Image.open(out_p).convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(diff_rgba, norm_rgba) == []

    # Invalid y-convention fails cleanly
    with pytest.raises(SystemExit):
        main(["normal-map", str(pgrid_p), "-o", str(tmp_path / "bad.png"), "--y-convention", "bad_conv"])


def test_generate_normal_map_file_with_layers_and_png_quantize_and_containment(tmp_path: Path):
    import json
    from pixelsmith.anatomy import SpecError, save_parts_grid
    from pixelsmith.layers import save_segments_grid
    from pixelsmith.normal_map import generate_normal_map_file

    ws = tmp_path / "ws_nm_layers"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")

    # 24x24 M2 sprite with a body part (non-ephemeral) + an ephemeral_vfx segment on a separate layer
    c = np.full((24, 24), -1, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    c[4:20, 4:14] = 3
    c[6:18, 6:12] = 5
    p[4:20, 4:14] = 0
    s[4:20, 4:14] = 0
    # Segment seg_smear shares part "body" OR is marked ephemeral_vfx: true on segment!
    c[6:18, 15:21] = 12
    p[6:18, 15:21] = 0
    s[6:18, 15:21] = 1

    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["body"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_body", "seg_smear"])
    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {"body": {"parent": None, "topology": {"mode": "multi", "max_components": 2}, "connectivity": 8}},
        "joints": {},
    }), encoding="utf-8")
    (ws / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body_l", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "vfx_l", "name": "VFX", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_body": {"part": "body", "layer": "body_l", "mirror_segment": None},
            "seg_smear": {"part": "body", "layer": "vfx_l", "mirror_segment": None, "ephemeral_vfx": True},
        },
    }), encoding="utf-8")

    # 1. Critical #1: --layers MUST NOT crash with AttributeError, and seg_smear pixels MUST encode flat (128,128,255,255)!
    out_l = ws / "master_normal.png"
    res = generate_normal_map_file(
        ws / "master.pgrid",
        out_l,
        layers_path=ws / "layers.json",
        workspace_root=ws,
    )
    assert out_l.is_file() and res["convention"] == "opengl_yup"
    n_arr = np.asarray(Image.open(out_l).convert("RGBA"), dtype=np.uint8)
    smear_px = n_arr[6:18, 15:21]
    assert np.all(smear_px == np.array([128, 128, 255, 255], dtype=np.uint8)), "segment-level ephemeral_vfx must encode flat (128,128,255,255)"

    # 2. Important #6a: .png input honors quantize_steps (and layers/anatomy if matching size)
    png_in = ws / "sprite.png"
    Grid(c, pal).to_image(1).save(png_in, format="PNG")
    out_q0 = ws / "png_q0.png"
    out_q3 = ws / "png_q3.png"
    generate_normal_map_file(png_in, out_q0, layers_path=ws / "layers.json", quantize_steps=0, workspace_root=ws)
    generate_normal_map_file(png_in, out_q3, layers_path=ws / "layers.json", quantize_steps=3, workspace_root=ws)
    nq0 = np.asarray(Image.open(out_q0).convert("RGBA"), dtype=np.uint8)
    nq3 = np.asarray(Image.open(out_q3).convert("RGBA"), dtype=np.uint8)
    assert np.all(nq0[6:18, 15:21] == np.array([128, 128, 255, 255], dtype=np.uint8))
    assert len(np.unique(nq3[4:20, 4:14, 0])) <= len(np.unique(nq0[4:20, 4:14, 0]))
    assert not np.array_equal(nq0[4:20, 4:14], nq3[4:20, 4:14]), "PNG input must honor --quantize"

    # 3. Critical #2: output escaping workspace_root MUST raise path-escapes-trusted-root!
    outside = tmp_path / "outside_dir"
    outside.mkdir()
    with pytest.raises(SpecError) as ei:
        generate_normal_map_file(
            ws / "master.pgrid",
            outside / "evil_normal.png",
            workspace_root=ws,
        )
    assert ei.value.code == "path-escapes-trusted-root"
    assert not (outside / "evil_normal.png").exists()
