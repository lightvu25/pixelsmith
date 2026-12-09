"""Tests for declarative `pixelsmith-scene/1` engine over shared compositor & OD-F export."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from pixelsmith.anatomy import SpecError
from pixelsmith.grid import Grid
from pixelsmith.scene import SCENE_SCHEMA, build_scene_package, load_scene_spec, validate_scene_spec

_DEFAULT_ASEPRITE = Path(r"D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe")


def _find_aseprite_cli() -> Path | None:
    env = os.environ.get("ASEPRITE_CLI")
    if env and Path(env).is_file():
        return Path(env)
    return _DEFAULT_ASEPRITE if _DEFAULT_ASEPRITE.is_file() else None


def test_scene_multi_layer_animated_three_form_export_and_aseprite_parity(tmp_path: Path):
    """Build an atmospheric 6-layer animated scene and verify all 9 OD-F checks + Aseprite CLI."""
    ws = tmp_path / "scene_ws"
    ws.mkdir()

    # Create a crisp foreground pgrid silhouette (archway / glasshouse ribs)
    fg = np.full((48, 64), -1, dtype=np.int16)
    fg[40:48, :] = 0  # floor
    fg[4:40, 4:8] = 1  # left pillar
    fg[4:40, 56:60] = 1  # right pillar
    fg[4:8, 4:60] = 2  # roof beam
    fg[12:38, 24:40] = 3  # foliage clump
    fg[14:32, 26:38] = 4  # foliage highlight
    pal = [(26, 36, 32), (52, 68, 62), (82, 108, 96), (34, 92, 54), (72, 154, 88)]
    Grid(fg, pal).save(str(ws / "fg.pgrid"))

    scene_spec = {
        "schema": SCENE_SCHEMA,
        "name": "atrium_loop",
        "canvas": {"width": 64, "height": 48},
        "color_mode": "rgba",
        "frames": 4,
        "duration_ms": 120,
        "loop": True,
        "layers": [
            {
                "id": "sky_bg",
                "kind": "gradient",
                "z": 0,
                "direction": "vertical",
                "stops": [
                    {"pos": 0.0, "color": "#162638"},
                    {"pos": 0.6, "color": "#2c4c5c"},
                    {"pos": 1.0, "color": "#1c2c24"},
                ],
            },
            {
                "id": "architecture",
                "kind": "pgrid",
                "z": 1,
                "source": "fg.pgrid",
            },
            {
                "id": "ground_fog",
                "kind": "fog",
                "z": 2,
                "color": [196, 232, 224, 130],
                "band_y": 24,
                "band_height": 22,
                "density": 0.9,
                "opacity": 180,
                "blend_mode": "screen",
                "operators": [
                    {"kind": "wrap_drift", "dx_per_loop": 64, "dy_per_loop": 0},
                ],
            },
            {
                "id": "sun_shafts",
                "kind": "sunlight",
                "z": 3,
                "color": [255, 244, 190, 120],
                "blend_mode": "addition",
                "opacity": 210,
                "operators": [
                    {"kind": "opacity_pulse", "min_opacity": 150, "max_opacity": 235, "cycles_per_loop": 1},
                ],
            },
            {
                "id": "dust_motes",
                "kind": "particles",
                "z": 4,
                "count": 20,
                "seed": 9,
                "color": [255, 250, 210, 215],
                "drift_x": 16,
                "drift_y": -48,
                "twinkle_cycles": 1,
                "blend_mode": "addition",
            },
            {
                "id": "ambient_grade",
                "kind": "post_processing",
                "z": 5,
                "color": [14, 24, 38, 95],
                "vignette": 0.65,
                "blend_mode": "multiply",
                "separability": "independent_layer",
            },
        ],
    }
    scene_path = ws / "scene.json"
    scene_path.write_text(json.dumps(scene_spec, indent=2), encoding="utf-8")

    loaded, bdir = load_scene_spec(scene_path)
    assert loaded["asset_kind"] == "animated"
    assert bdir == ws.resolve()

    out_dir = tmp_path / "out_pkg"
    ase_cli = _find_aseprite_cli()
    res = build_scene_package(
        scene_path,
        out_dir,
        emit_sheet=True,
        emit_apng=True,
        verify=True,
        aseprite_cli=ase_cli,
    )
    ver = res["verification"]
    assert ver["passed"], f"scene package failed verification: {ver}"
    assert all(ver["checks"].values())
    assert (out_dir / "atrium_loop.png").is_file()
    assert (out_dir / "atrium_loop.gif").is_file()
    assert (out_dir / "atrium_loop.apng").is_file()
    assert (out_dir / "atrium_loop_sheet.png").is_file()
    assert (out_dir / "atrium_loop.aseprite").is_file()
    assert len(res["package"]["manifest"]["layers"]) == 6


def test_scene_rejects_path_escape_and_excessive_particles(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "escape.png"
    Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(outside)

    with pytest.raises(SpecError) as exc1:
        validate_scene_spec(
            {
                "schema": SCENE_SCHEMA,
                "name": "bad_path",
                "canvas": {"width": 8, "height": 8},
                "layers": [{"id": "bg", "kind": "image", "source": "../escape.png"}],
            },
            base_dir=ws,
        )
    assert exc1.value.code in ("invalid-relative-path", "path-outside-root")

    with pytest.raises(SpecError) as exc2:
        validate_scene_spec(
            {
                "schema": SCENE_SCHEMA,
                "name": "too_many_particles",
                "canvas": {"width": 16, "height": 16},
                "layers": [{"id": "p", "kind": "particles", "count": 300}],
            }
        )
    assert exc2.value.code == "invalid-spec-field"


def test_scene_temporal_qa_catches_loop_seam_and_unanchored_dither_shimmer():
    """R3 QA: catches non-periodic loop seam & unanchored dither crawl, passes clean anchored loops."""
    from pixelsmith.qa import evaluate_scene_qa
    from pixelsmith.scene import composite_scene_frames, render_scene_layers

    # 1. Broken loop seam (dx_per_loop=20 on width=48 snaps by 28px at frame 5 -> 0) + unanchored dither!
    bad_spec = validate_scene_spec(
        {
            "schema": SCENE_SCHEMA,
            "name": "broken_fog",
            "canvas": {"width": 48, "height": 32},
            "frames": 6,
            "duration_ms": 100,
            "loop": True,
            "layers": [
                {
                    "id": "mist",
                    "kind": "gradient",
                    "direction": "horizontal",
                    "stops": [{"pos": 0.0, "color": "#102030"}, {"pos": 1.0, "color": "#d0e8f0"}],
                    "dither": {"matrix": 4, "levels": 4, "strength": 1.0, "anchor_uv": False},
                    "operators": [{"kind": "wrap_drift", "dx_per_loop": 18, "dy_per_loop": 0}],
                }
            ],
        }
    )
    rend_bad = render_scene_layers(bad_spec)
    comp_bad, lf_bad = composite_scene_frames(bad_spec, rend_bad)
    qa_bad = evaluate_scene_qa(bad_spec, comp_bad, layer_frames=lf_bad, layer_meta=rend_bad["layer_meta"])
    codes_bad = {f["code"] for f in qa_bad["findings"]}
    assert "loop-seam-continuity" in codes_bad
    assert "dither-shimmer" in codes_bad
    assert qa_bad["tier3_heuristics"]["state"] == "WARNING"
    assert qa_bad["tier4_artistic"]["state"] == "PENDING_HUMAN_REVIEW"

    # 2. Fixed periodic wrap (dx_per_loop=48 == width) + anchored UVs -> 0 findings!
    good_spec = validate_scene_spec(
        {
            "schema": SCENE_SCHEMA,
            "name": "clean_fog",
            "canvas": {"width": 48, "height": 32},
            "frames": 6,
            "duration_ms": 100,
            "loop": True,
            "layers": [
                {
                    "id": "mist",
                    "kind": "fog",
                    "color": [200, 232, 224, 140],
                    "dither": {"matrix": 4, "levels": 5, "strength": 0.9, "anchor_uv": True},
                    "operators": [{"kind": "wrap_drift", "dx_per_loop": 48, "dy_per_loop": 0}],
                }
            ],
        }
    )
    rend_ok = render_scene_layers(good_spec)
    comp_ok, lf_ok = composite_scene_frames(good_spec, rend_ok)
    qa_ok = evaluate_scene_qa(good_spec, comp_ok, layer_frames=lf_ok, layer_meta=rend_ok["layer_meta"])
    assert qa_ok["findings"] == []
    assert qa_ok["tier3_heuristics"]["state"] == "PASS"


def test_greenhouse_demo_cli_three_form_and_aseprite_split_layers(tmp_path: Path, capsys):
    """End-to-end R3 showcase: `examples/greenhouse_demo` via CLI + OD-F + real Aseprite --split-layers."""
    import subprocess
    from pixelsmith.cli import main as cli_main

    demo_scene = Path(__file__).resolve().parent.parent / "examples" / "greenhouse_demo" / "scene.json"
    assert demo_scene.is_file()

    # 1. `pixelsmith scene check --strict --json` passes with 0 temporal QA warnings
    rc_chk = cli_main(["scene", "check", str(demo_scene), "--strict", "--json"])
    out_chk = json.loads(capsys.readouterr().out)
    assert rc_chk == 0, f"greenhouse_demo failed scene check: {out_chk}"
    assert out_chk["tier3_heuristics"]["state"] == "PASS"

    # 2. `pixelsmith scene build ... --apng --sheet --qa --json`
    out_dir = tmp_path / "greenhouse_out"
    ase_cli = _find_aseprite_cli()
    build_argv = [
        "scene",
        "build",
        str(demo_scene),
        "-o",
        str(out_dir),
        "--apng",
        "--sheet",
        "--qa",
        "--json",
    ]
    if ase_cli is not None:
        build_argv.extend(["--aseprite-cli", str(ase_cli)])
    rc_bld = cli_main(build_argv)
    out_bld = json.loads(capsys.readouterr().out)
    assert rc_bld == 0, f"greenhouse_demo build failed: {out_bld}"
    assert out_bld["verification"]["passed"] is True
    assert (out_dir / "greenhouse_demo.apng").is_file()
    assert (out_dir / "greenhouse_demo.aseprite").is_file()

    # 3. `pixelsmith package verify` CLI passes cleanly
    ver_argv = ["package", "verify", str(out_dir), "--json"]
    if ase_cli is not None:
        ver_argv.extend(["--aseprite-cli", str(ase_cli)])
    rc_ver = cli_main(ver_argv)
    out_ver = json.loads(capsys.readouterr().out)
    assert rc_ver == 0 and out_ver["passed"] is True
    assert out_ver["layers"] == 7 and out_ver["frames"] == 8

    # 4. Real Aseprite CLI `--split-layers` confirms every layer is independently editable!
    if ase_cli is not None:
        split_dir = tmp_path / "split"
        split_dir.mkdir()
        subprocess.run(
            [
                str(ase_cli),
                "-b",
                "--split-layers",
                str(out_dir / "greenhouse_demo.aseprite"),
                "--save-as",
                str(split_dir / "{layer}_{frame000}.png"),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        emitted = sorted(p.name for p in split_dir.glob("*.png"))
        assert len(emitted) == 7 * 8
        assert any(name.startswith("Volumetric Sunbeams_") for name in emitted)
        assert any(name.startswith("Morning Mist_") for name in emitted)

