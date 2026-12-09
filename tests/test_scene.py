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
