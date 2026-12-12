"""Wave 2 tests for cycle-checked scene dependency DAG, depth occlusion,
moving cast shadows, source-linked planar reflections, and OD-F Form A/B/C parity.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import SpecError
from pixelsmith.grid import Grid
from pixelsmith.output_package import verify_output_package
from pixelsmith.palette import parse_hex
from pixelsmith.scene import (
    build_scene_package,
    composite_scene_frames,
    render_scene_layers,
    validate_scene_spec,
)


def _save_rect_pgrid(path: Path, w: int, h: int, rect: tuple[int, int, int, int], color: str) -> str:
    g = Grid.blank(w, h, [parse_hex(color)])
    x0, y0, rw, rh = rect
    g.data[y0 : y0 + rh, x0 : x0 + rw] = 0
    g.save(str(path))
    return path.name


def test_w2_sunlight_occlusion_zero_bleed_and_rim_preserve(tmp_path: Path):
    """Declared opaque occluder eliminates 100% of interior sunlight bleed; rim_preserve_px=1 keeps 1px backlit rim."""
    cat_src = _save_rect_pgrid(tmp_path / "cat.pgrid", 48, 48, (18, 18, 12, 12), "#cc8844")
    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "sun_occlusion",
        "canvas": {"width": 48, "height": 48},
        "frames": 4,
        "duration_ms": 125,
        "loop": True,
        "layers": [
            {"id": "bg", "kind": "solid", "z": 0, "color": "#223344"},
            {
                "id": "cat",
                "kind": "pgrid",
                "z": 1,
                "source": cat_src,
                "operators": [{"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0, "cycles_per_loop": 1}],
            },
            {
                "id": "sun_strict",
                "kind": "sunlight",
                "z": 2,
                "color": [255, 240, 180, 160],
                "shafts": [{"x_top": 20, "width_top": 24, "x_bottom": 26, "width_bottom": 28}],
                "occlude_by_layers": ["cat"],
                "rim_preserve_px": 0,
            },
            {
                "id": "sun_rim",
                "kind": "sunlight",
                "z": 3,
                "color": [255, 240, 180, 160],
                "shafts": [{"x_top": 20, "width_top": 24, "x_bottom": 26, "width_bottom": 28}],
                "occlude_by_layers": ["cat"],
                "rim_preserve_px": 1,
            },
        ],
    }
    sp = validate_scene_spec(raw, base_dir=tmp_path)
    rend = render_scene_layers(sp, base_dir=tmp_path)
    _, lf = composite_scene_frames(sp, rend)

    for fi in range(4):
        cat_m = lf["cat"][fi][..., 3] > 0
        strict_m = lf["sun_strict"][fi][..., 3] > 0
        rim_m = lf["sun_rim"][fi][..., 3] > 0
        # Zero sunlight pixels inside opaque occluder on EVERY moving frame!
        assert int((strict_m & cat_m).sum()) == 0
        # rim_preserve_px=1 keeps rim overlap > 0 while interior stays 0
        assert int((rim_m & cat_m).sum()) > 0
        # Interior (eroded by 1) has zero bleed even with rim_preserve_px=1
        ys, xs = np.nonzero(cat_m)
        x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
        assert int(rim_m[y0 + 1 : y1, x0 + 1 : x1].sum()) == 0


def test_w2_forward_z_cast_shadow_tracks_moving_canopy_and_preserves_visual_z(tmp_path: Path):
    """cast_shadow at lower z=1 depending on higher z=5 moving canopy tracks motion & emits in visual z order."""
    canopy_src = _save_rect_pgrid(tmp_path / "canopy.pgrid", 64, 64, (20, 8, 20, 16), "#338844")
    static_post = _save_rect_pgrid(tmp_path / "post.pgrid", 64, 64, (8, 12, 4, 24), "#444455")

    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "forward_shadow_dag",
        "canvas": {"width": 64, "height": 64},
        "frames": 8,
        "duration_ms": 125,
        "loop": True,
        "layers": [
            {"id": "ground", "kind": "solid", "z": 0, "color": "#2f5f3a"},
            {
                "id": "canopy_shadow",
                "kind": "cast_shadow",
                "z": 1,  # LOWER visual z than source canopy (z=5)!
                "source_layers": ["canopy"],
                "color": [15, 32, 22, 160],
                "shadow_offset": [6.0, 20.0],
                "shadow_scale_y": 0.5,
                "shadow_skew_x": 0.3,
                "receiver_mask": {"kind": "rect", "x": 0, "y": 32, "w": 64, "h": 32},
            },
            {
                "id": "post_shadow",
                "kind": "cast_shadow",
                "z": 2,
                "source_layers": ["lamp_post"],
                "color": [15, 32, 22, 160],
                "shadow_offset": [4.0, 10.0],
                "shadow_scale_y": 0.5,
            },
            {"id": "lamp_post", "kind": "pgrid", "z": 4, "source": static_post, "static": True},
            {
                "id": "canopy",
                "kind": "pgrid",
                "z": 5,
                "source": canopy_src,
                "operators": [{"kind": "oscillate", "amp_x": 4.0, "amp_y": 0.0, "cycles_per_loop": 1}],
            },
        ],
    }
    sp = validate_scene_spec(raw, base_dir=tmp_path)
    rend = render_scene_layers(sp, base_dir=tmp_path)

    # Visual z-order strictly preserved despite forward DAG dependencies!
    emitted_ids = [pl.id for pl in rend["layers"]]
    assert emitted_ids == ["ground", "canopy_shadow", "post_shadow", "lamp_post", "canopy"]

    # Moving canopy produces a moving shadow strictly clipped to receiver_mask (y >= 32)
    c_sh = next(pl for pl in rend["layers"] if pl.id == "canopy_shadow")
    assert c_sh.static is False
    assert any(not np.array_equal(c_sh.frames_rgba[fi], c_sh.frames_rgba[0]) for fi in range(1, 8))
    for fr in c_sh.frames_rgba:
        assert int((fr[:32, :, 3] > 0).sum()) == 0
        assert int((fr[32:, :, 3] > 0).sum()) > 0

    # Static source produces a 100% static shadow (never fake motion!)
    p_sh = next(pl for pl in rend["layers"] if pl.id == "post_shadow")
    assert p_sh.static is True


def test_w2_planar_reflection_and_multilevel_derived_dag(tmp_path: Path):
    """Planar reflection tracks moving source + field ripple inside puddle mask; derived-on-derived chain works."""
    banner_src = _save_rect_pgrid(tmp_path / "banner.pgrid", 64, 64, (24, 12, 12, 16), "#ee5544")
    stone_src = _save_rect_pgrid(tmp_path / "stone.pgrid", 64, 64, (26, 40, 8, 8), "#778899")
    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "refl_and_multilevel_dag",
        "canvas": {"width": 64, "height": 64},
        "frames": 6,
        "duration_ms": 125,
        "loop": True,
        "fields": [
            {"id": "water_wave", "kind": "water_current", "direction_deg": 90.0, "wavelength_px": 12.0, "cycles_per_loop": 1, "strength": 0.0, "gust_amp": 1.0}
        ],
        "layers": [
            {"id": "sky", "kind": "solid", "z": 0, "color": "#4466aa"},
            {
                "id": "puddle_refl",
                "kind": "planar_reflection",
                "z": 1,
                "source_layers": ["sky", "banner"],
                "mirror_y": 34.0,
                "ripple_field_id": "water_wave",
                "ripple_amp_px": 2.0,
                "tint_color": "#224466",
                "tint_strength": 0.25,
                "mask": {"kind": "ellipse", "cx": 32, "cy": 46, "rx": 18, "ry": 10},
                "occlude_by_layers": ["stone"],
            },
            # Level-2 derived layer depending on derived layer `puddle_refl`!
            {
                "id": "refl_glint_shadow",
                "kind": "cast_shadow",
                "z": 2,
                "source_layers": ["puddle_refl"],
                "color": [255, 255, 255, 40],
                "shadow_offset": [0.0, 1.0],
            },
            {"id": "stone", "kind": "pgrid", "z": 3, "source": stone_src, "static": True},
            {
                "id": "banner",
                "kind": "pgrid",
                "z": 4,
                "source": banner_src,
                "operators": [{"kind": "oscillate", "amp_x": 3.0, "amp_y": 0.0, "cycles_per_loop": 1}],
            },
        ],
    }
    sp = validate_scene_spec(raw, base_dir=tmp_path)
    rend = render_scene_layers(sp, base_dir=tmp_path)
    _, lf = composite_scene_frames(sp, rend)

    assert [pl.id for pl in rend["layers"]] == ["sky", "puddle_refl", "refl_glint_shadow", "stone", "banner"]
    # Reflection clipped inside ellipse (top half empty) and occluded by stone!
    for fi in range(6):
        rf = lf["puddle_refl"][fi]
        assert int((rf[:35, :, 3] > 0).sum()) == 0
        assert int((rf[36:, :, 3] > 0).sum()) > 0
        assert int(((rf[..., 3] > 0) & (lf["stone"][fi][..., 3] > 0)).sum()) == 0
    # Level-2 derived layer produced pixels from level-1 derived reflection
    assert int((lf["refl_glint_shadow"][0][..., 3] > 0).sum()) > 0


def test_w2_dag_cycle_detection_and_missing_refs_rejected(tmp_path: Path):
    """Self-cycles, 2-cycles, 3-cycles raise scene-layer-cycle listing participating IDs; unknown IDs rejected."""
    base = {
        "schema": "pixelsmith-scene/1",
        "name": "cycles",
        "canvas": {"width": 16, "height": 16},
        "frames": 2,
        "duration_ms": 100,
    }
    # 1. Self cycle
    s_self = {**base, "layers": [{"id": "a", "kind": "solid", "color": "#112233", "occlude_by_layers": ["a"]}]}
    with pytest.raises(SpecError) as e1:
        validate_scene_spec(s_self, base_dir=tmp_path)
    assert e1.value.code == "scene-layer-cycle" and "a -> a" in str(e1.value)

    # 2. 2-node cycle (A occludes by B, B casts shadow from A)
    s_2 = {
        **base,
        "layers": [
            {"id": "a", "kind": "solid", "z": 0, "color": "#112233", "occlude_by_layers": ["b"]},
            {"id": "b", "kind": "cast_shadow", "z": 1, "source_layers": ["a"]},
        ],
    }
    with pytest.raises(SpecError) as e2:
        validate_scene_spec(s_2, base_dir=tmp_path)
    assert e2.value.code == "scene-layer-cycle" and "a" in str(e2.value) and "b" in str(e2.value)

    # 3. 3-node cycle
    s_3 = {
        **base,
        "layers": [
            {"id": "x", "kind": "cast_shadow", "z": 0, "source_layers": ["y"]},
            {"id": "y", "kind": "planar_reflection", "z": 1, "source_layers": ["z"]},
            {"id": "z", "kind": "sunlight", "z": 2, "occlude_by_layers": ["x"]},
        ],
    }
    with pytest.raises(SpecError) as e3:
        validate_scene_spec(s_3, base_dir=tmp_path)
    assert e3.value.code == "scene-layer-cycle" and all(k in str(e3.value) for k in ("x", "y", "z"))

    # 4. Unknown dependency id
    s_u = {**base, "layers": [{"id": "a", "kind": "cast_shadow", "z": 0, "source_layers": ["ghost"]}]}
    with pytest.raises(SpecError) as e4:
        validate_scene_spec(s_u, base_dir=tmp_path)
    assert e4.value.code == "unknown-reference-id"


def test_w2_odf_package_parity_rgba_and_strict_indexed_mode(tmp_path: Path):
    """Derived DAG buffers (shadow + reflection + occlusion) pass full 9/9 OD-F Form A/B/C verification in BOTH rgba and strict indexed mode."""
    pal = ["#142028", "#2d5a3c", "#5ea450", "#8ec4e8", "#f6d88b", "#cc5544"]
    tree_src = _save_rect_pgrid(tmp_path / "tree.pgrid", 32, 32, (12, 4, 10, 12), "#5ea450")

    for cmode in ("rgba", "indexed"):
        raw = {
            "schema": "pixelsmith-scene/1",
            "name": f"dag_odf_{cmode}",
            "canvas": {"width": 32, "height": 32},
            "frames": 4,
            "duration_ms": 125,
            "loop": True,
            "color_mode": cmode,
            "palette": pal,
            "layers": [
                {"id": "sky", "kind": "solid", "z": 0, "color": "#8ec4e8"},
                {
                    "id": "shadow",
                    "kind": "cast_shadow",
                    "z": 1,
                    "source_layers": ["tree"],
                    "color": "#142028",
                    "shadow_offset": [2.0, 12.0],
                    "shadow_scale_y": 0.5,
                    "receiver_mask": {"kind": "rect", "x": 0, "y": 16, "w": 32, "h": 16},
                },
                {
                    "id": "puddle",
                    "kind": "planar_reflection",
                    "z": 2,
                    "source_layers": ["sky", "tree"],
                    "mirror_y": 18.0,
                    "mask": {"kind": "rect", "x": 4, "y": 20, "w": 24, "h": 10},
                },
                {
                    "id": "tree",
                    "kind": "pgrid",
                    "z": 3,
                    "source": tree_src,
                    "operators": [{"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0, "cycles_per_loop": 1}],
                },
                {
                    "id": "sun",
                    "kind": "sunlight",
                    "z": 4,
                    "blend_mode": "normal",
                    "color": "#f6d88b",
                    "shafts": [{"x_top": 8, "width_top": 12, "x_bottom": 16, "width_bottom": 14}],
                    "dither": {"matrix": 4, "levels": 2, "dither_alpha": True, "anchor_space": "plane"},
                    "occlude_by_layers": ["tree"],
                },
            ],
        }
        s_path = tmp_path / f"scene_{cmode}.json"
        import json
        s_path.write_text(json.dumps(raw), encoding="utf-8")
        out_pkg = tmp_path / f"pkg_{cmode}"
        build_scene_package(s_path, out_pkg, emit_apng=True, verify=True)
        ver = verify_output_package(out_pkg)
        assert ver["passed"] is True
        assert ver["color_mode"] == cmode
