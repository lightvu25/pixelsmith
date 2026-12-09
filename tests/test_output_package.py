"""R2a tests — Flexible Color Policy (OD-C), 32-bit RGBA/Indexed-256 Aseprite Codec & 3-Form Output Package (OD-F)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from pixelsmith.anatomy import SpecError
from pixelsmith.aseprite_io import (
    encode_aseprite_indexed256_bytes,
    encode_aseprite_rgba_bytes,
    read_aseprite_rgba,
)
from pixelsmith.compositor import SUPPORTED_BLEND_MODES, CompositeLayerInput, composite_rgba_stack
from pixelsmith.output_package import (
    ASSET_MANIFEST_SCHEMA,
    PackageLayerSpec,
    export_three_form_package,
    verify_output_package,
)
from pixelsmith.palette import MAX_INDEXED_COLORS, encode_indexed_png_bytes, load_palette


def _find_local_aseprite() -> Path | None:
    cand = Path(r"D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe")
    if cand.is_file():
        return cand
    found = shutil.which("aseprite")
    return Path(found) if found else None


def test_od_c_flexible_palette_indexed256_and_p_mode_png(tmp_path: Path):
    """OD-C / ED-01: Indexed mode supports up to 255 opaque colors + transparent index 0 as true P-mode PNG."""
    pal200 = [(i, (i * 5) % 256, (255 - i)) for i in range(200)]
    hex_file = tmp_path / "pal200.hex"
    hex_file.write_text("\n".join(f"#{r:02x}{g:02x}{b:02x}" for r, g, b in pal200) + "\n", encoding="utf-8")

    # Legacy .pgrid default still enforces <=62
    with pytest.raises(ValueError, match="maximum is 62"):
        load_palette(str(hex_file))
    # Indexed mode allows up to 255 opaque colors
    loaded = load_palette(str(hex_file), max_colors=MAX_INDEXED_COLORS)
    assert len(loaded) == 200

    idx_arr = np.full((16, 16), -1, dtype=np.int16)
    rgba_arr = np.zeros((16, 16, 4), dtype=np.uint8)
    for k in range(200):
        y, x = divmod(k, 16)
        idx_arr[y, x] = k
        rgba_arr[y, x] = (*pal200[k], 255)

    p_bytes = encode_indexed_png_bytes(idx_arr, pal200)
    p_path = tmp_path / "test_p.png"
    p_path.write_bytes(p_bytes)
    with Image.open(p_path) as im:
        assert im.mode == "P"
        assert im.info.get("transparency") == 0

    # Export static 2-layer 200-color indexed three-form package
    idx_fg = np.full((16, 16), -1, dtype=np.int16)
    rgba_fg = np.zeros((16, 16, 4), dtype=np.uint8)
    idx_fg[14:16, 0:4] = 199
    rgba_fg[14:16, 0:4] = (*pal200[199], 255)

    out_dir = tmp_path / "idx200_pkg"
    res = export_three_form_package(
        name="retro200",
        out_dir=out_dir,
        width=16,
        height=16,
        asset_kind="static",
        color_mode="indexed",
        palette=pal200,
        layers=[
            PackageLayerSpec(id="bg", role="background", z=0, static=True, frames_rgba=[rgba_arr], frames_indexed=[idx_arr]),
            PackageLayerSpec(id="fg", role="foreground", z=10, static=True, frames_rgba=[rgba_fg], frames_indexed=[idx_fg]),
        ],
    )
    assert res["publication_mode"] == "SINGLE_RENAME_FIRST_PUBLISH"
    ver = verify_output_package(out_dir, aseprite_exe=_find_local_aseprite())
    assert ver["passed"] is True, ver["findings"]
    assert all(ver["checks"].values())
    # Verify true P-mode PNG emitted for component layers
    with Image.open(out_dir / "layers" / "00_bg" / "image.png") as im_l:
        assert im_l.mode == "P"


def test_od_c_blocks_silent_partial_alpha_loss_in_indexed_mode(tmp_path: Path):
    """Partial alpha (1..254) must never be silently binarized in indexed mode."""
    semi = np.zeros((8, 8, 4), dtype=np.uint8)
    semi[2:6, 2:6] = (100, 150, 200, 128)
    with pytest.raises(SpecError) as exc:
        export_three_form_package(
            name="bad_idx_alpha",
            out_dir=tmp_path / "fail_alpha",
            width=8,
            height=8,
            asset_kind="static",
            color_mode="indexed",
            palette=[(100, 150, 200)],
            layers=[PackageLayerSpec(id="fog", static=True, frames_rgba=[semi])],
        )
    assert exc.value.code == "alpha-loss-in-indexed-mode"


def test_three_form_static_and_animated_rgba_packages_pass_all_9_checks(tmp_path: Path):
    """Static & animated 32-bit RGBA packages with >300 unique colors, partial alpha, opacity & blend modes pass all 9 checks."""
    w, h = 24, 18
    # Build >300 unique colors gradient background (proving ZERO 62 or 256 color cap!)
    bg = np.zeros((h, w, 4), dtype=np.uint8)
    for y in range(h):
        for x in range(w):
            bg[y, x] = (20 + x * 9, 30 + y * 11, 80 + ((x + y) * 4) % 160, 255)
    assert len(np.unique(bg[..., :3].reshape(-1, 3), axis=0)) > 300

    # Cropped foreground prop with integer offset (4, 6)
    fg_crop_0 = np.zeros((8, 10, 4), dtype=np.uint8)
    fg_crop_0[1:7, 2:8] = (45, 160, 95, 255)
    fg_crop_1 = np.roll(fg_crop_0, 1, axis=1)

    # Semi-transparent drifting fog (partial alpha 70..140, Normal blend, layer opacity 190)
    fog_0 = np.zeros((h, w, 4), dtype=np.uint8)
    fog_0[8:15, 2:20] = (210, 230, 240, 110)
    fog_1 = np.roll(fog_0, 2, axis=1)

    # Additive sunlight shaft (partial alpha 95, Addition blend, layer opacity 180)
    sun_0 = np.zeros((h, w, 4), dtype=np.uint8)
    sun_0[0:14, 10:18] = (255, 220, 130, 95)
    sun_1 = sun_0.copy()
    sun_1[0:14, 10:18, 3] = 135

    ase_exe = _find_local_aseprite()

    # 1. Static multi-layer RGBA package (zero composite_frames/, zero GIF, zero animation tags!)
    stat_dir = tmp_path / "static_scene"
    export_three_form_package(
        name="dusk_still",
        out_dir=stat_dir,
        width=w,
        height=h,
        asset_kind="static",
        color_mode="rgba",
        layers=[
            PackageLayerSpec(id="background", role="background", z=0, static=True, frames_rgba=[bg]),
            PackageLayerSpec(id="foreground", role="foreground", z=10, static=True, cropped=True, offset=(4, 6), frames_rgba=[fg_crop_0]),
            PackageLayerSpec(id="fog", role="fog", z=20, static=True, opacity=190, blend_mode="normal", frames_rgba=[fog_0]),
            PackageLayerSpec(id="sunlight", role="sunlight", z=30, static=True, opacity=180, blend_mode="addition", frames_rgba=[sun_0]),
        ],
    )
    assert not (stat_dir / "composite_frames").exists()
    assert not (stat_dir / "dusk_still.gif").exists()
    ver_stat = verify_output_package(stat_dir, aseprite_exe=ase_exe)
    assert ver_stat["passed"] is True, ver_stat["findings"]
    assert all(ver_stat["checks"].values())

    # 2. Animated multi-layer RGBA package (static bg -> single image.png; animated layers -> frames/NNN.png + APNG + sheet)
    anim_dir = tmp_path / "anim_scene"
    res_anim = export_three_form_package(
        name="greenhouse_clip",
        out_dir=anim_dir,
        width=w,
        height=h,
        asset_kind="animated",
        color_mode="rgba",
        frame_durations_ms=[125, 125],
        frame_events=[[], ["gust"]],
        emit_sheet=True,
        emit_apng=True,
        layers=[
            PackageLayerSpec(id="background", role="background", z=0, static=True, frames_rgba=[bg]),
            PackageLayerSpec(id="foreground", role="foreground", z=10, static=False, cropped=True, offset=(4, 6), frames_rgba=[fg_crop_0, fg_crop_1]),
            PackageLayerSpec(id="fog", role="fog", z=20, static=False, opacity=190, blend_mode="normal", frames_rgba=[fog_0, fog_1]),
            PackageLayerSpec(id="sunlight", role="sunlight", z=30, static=False, opacity=180, blend_mode="addition", frames_rgba=[sun_0, sun_1]),
        ],
    )
    assert res_anim["manifest"]["schema"] == ASSET_MANIFEST_SCHEMA
    # Static layer wrote ONE image.png (not duplicated frames/)
    assert (anim_dir / "layers" / "00_background" / "image.png").is_file()
    assert not (anim_dir / "layers" / "00_background" / "frames").exists()
    # GIF warnings honestly disclosed for partial alpha & non-10ms timing
    assert any("gif-alpha-lossy" in wmsg for wmsg in res_anim["manifest"]["warnings"])
    assert any("gif-centisecond-rounding" in wmsg for wmsg in res_anim["manifest"]["warnings"])
    # Lossless APNG emitted with full alpha intact
    apng_p = anim_dir / "greenhouse_clip.apng"
    assert apng_p.is_file()
    with Image.open(apng_p) as ap_im:
        assert getattr(ap_im, "is_animated", False) is True
        assert getattr(ap_im, "n_frames", 1) == 2

    ver_anim = verify_output_package(anim_dir, aseprite_exe=ase_exe)
    assert ver_anim["passed"] is True, ver_anim["findings"]
    assert all(ver_anim["checks"].values())


def test_output_integrity_verifier_catches_negative_defects(tmp_path: Path):
    """Negative tests: verifier catches flattened .aseprite, tampered composite pixel, SHA-256 mismatch, and fabricated static GIF."""
    bg = np.full((8, 8, 4), (40, 80, 120, 255), dtype=np.uint8)
    fog = np.full((8, 8, 4), (200, 220, 240, 120), dtype=np.uint8)
    pkg = tmp_path / "neg_pkg"
    export_three_form_package(
        name="neg_test",
        out_dir=pkg,
        width=8,
        height=8,
        asset_kind="static",
        color_mode="rgba",
        layers=[
            PackageLayerSpec(id="bg", z=0, static=True, frames_rgba=[bg]),
            PackageLayerSpec(id="fog", z=10, static=True, frames_rgba=[fog]),
        ],
    )

    # Defect 1: Fabricated GIF on static package fails Check 9
    gif_fake = pkg / "neg_test.gif"
    gif_fake.write_bytes(b"GIF89a")
    v1 = verify_output_package(pkg)
    assert v1["checks"]["9_static_vs_animated_contract"] is False
    gif_fake.unlink()

    # Defect 2: Replacing multi-layer .aseprite with flattened 1-layer .aseprite fails Check 5
    orig_ase = (pkg / "neg_test.aseprite").read_bytes()
    orig_man = (pkg / "manifest.json").read_text(encoding="utf-8")
    comp_arr = np.asarray(Image.open(pkg / "neg_test.png").convert("RGBA"), dtype=np.uint8)
    flat_ase = encode_aseprite_rgba_bytes(
        width=8, height=8,
        layer_specs=[{"name": "flattened", "visible": True, "opacity": 255, "blend_mode": "normal"}],
        layer_frame_rgba=[[comp_arr]],
        frame_durations_ms=[100],
    )
    (pkg / "neg_test.aseprite").write_bytes(flat_ase)
    man_obj = json.loads(orig_man)
    import hashlib
    man_obj["deliverables"]["aseprite"]["sha256"] = hashlib.sha256(flat_ase).hexdigest()
    (pkg / "manifest.json").write_text(json.dumps(man_obj, indent=2), encoding="utf-8")
    v2 = verify_output_package(pkg)
    assert v2["checks"]["5_non_flattened_aseprite"] is False

    # Restore valid .aseprite & manifest, then flip 1 pixel in composite PNG -> fails Check 2 & Check 8
    (pkg / "neg_test.aseprite").write_bytes(orig_ase)
    (pkg / "manifest.json").write_text(orig_man, encoding="utf-8")
    bad_comp = comp_arr.copy()
    bad_comp[0, 0, 0] ^= 15
    Image.fromarray(bad_comp, mode="RGBA").save(pkg / "neg_test.png", format="PNG")
    v3 = verify_output_package(pkg)
    assert v3["checks"]["2_recomposition_equivalence"] is False
    assert v3["checks"]["8_manifest_integrity"] is False


def test_aseprite_blend_parity_all_7_modes_exact_zero_diff(tmp_path: Path):
    """ED-01: Python compositor matches real Aseprite v1.3.16.1 CLI at 0px / 0-channel diff across all 7 blend modes."""
    ase_exe = _find_local_aseprite()
    if ase_exe is None:
        pytest.skip("local Aseprite binary not available on this runner")

    rng = np.random.default_rng(7)
    bg = rng.integers(0, 256, size=(12, 12, 4), dtype=np.uint8)
    bg[:3, :3, 3] = 0
    bg[3:6, :6, 3] = 128
    bg[6:, :, 3] = 255
    fg = rng.integers(0, 256, size=(12, 12, 4), dtype=np.uint8)
    fg[:, :3, 3] = 0
    fg[:, 3:7, 3] = 111
    fg[:, 7:, 3] = 255

    for mode in SUPPORTED_BLEND_MODES:
        for lop in (255, 160):
            raw = encode_aseprite_rgba_bytes(
                width=12, height=12,
                layer_specs=[
                    {"name": "bg", "visible": True, "opacity": 255, "blend_mode": "normal"},
                    {"name": "fg", "visible": True, "opacity": lop, "blend_mode": mode},
                ],
                layer_frame_rgba=[[bg, fg]],
                frame_durations_ms=[100],
            )
            ase_p = tmp_path / f"blend_{mode}_{lop}.aseprite"
            png_p = tmp_path / f"blend_{mode}_{lop}.png"
            ase_p.write_bytes(raw)
            subprocess.run([str(ase_exe), "-b", str(ase_p), "--save-as", str(png_p)], check=True, capture_output=True)
            im_ase = np.asarray(Image.open(png_p).convert("RGBA"), dtype=np.uint8)
            doc = read_aseprite_rgba(ase_p)
            py_comp = doc.composite_rgba[0]
            vis = (im_ase[..., 3] > 0) | (py_comp[..., 3] > 0)
            diff = np.abs(im_ase.astype(int) - py_comp.astype(int))
            diff[~vis] = 0
            assert int(diff.max()) == 0, f"mode={mode} op={lop} max_ch_err={int(diff.max())}"
