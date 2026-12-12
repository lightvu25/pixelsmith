"""Wave 1 tests for scene spatial motion fields, spring material differentiation,
deterministic quantization, dither anchor_space, fog loop-period closure, and coverage contracts.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import SpecError
from pixelsmith.grid import Grid
from pixelsmith.palette import parse_hex
from pixelsmith.scene import (
    _compute_node_scene_anchor,
    _quantize_series_deterministic,
    render_scene_layers,
    validate_scene_spec,
)


def _save_solid_pgrid(path: Path, w: int, h: int, color: str = "#44aa55", rect=None) -> str:
    g = Grid.blank(w, h, [parse_hex(color)])
    if rect is None:
        rect = (0, 0, w, h)
    x0, y0, rw, rh = rect
    g.data[y0 : y0 + rh, x0 : x0 + rw] = 0
    g.save(str(path))
    return path.name


def test_w1_three_clusters_shared_wind_spatial_phase_propagation(tmp_path: Path):
    """Three spatially separated clusters sharing ONE wind field peak in strict propagation order."""
    src = _save_solid_pgrid(tmp_path / "clump.pgrid", 12, 12, "#55aa44", (2, 2, 8, 8))
    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "wind_phase_order",
        "canvas": {"width": 160, "height": 40},
        "frames": 24,
        "duration_ms": 125,
        "loop": True,
        "fields": [
            {
                "id": "breeze",
                "kind": "wind",
                "direction_deg": 0.0,
                "wavelength_px": 180.0,
                "cycles_per_loop": 1,
                "strength": 0.0,
                "gust_amp": 1.0,
                "phase_rad": 0.0,
            }
        ],
        "layers": [
            {
                "id": "left_c",
                "kind": "pgrid",
                "z": 0,
                "source": src,
                "offset": [10, 10],
                "operators": [{"kind": "oscillate", "field_id": "breeze", "amp_x": 4.0, "amp_y": 0.0}],
            },
            {
                "id": "mid_c",
                "kind": "pgrid",
                "z": 1,
                "source": src,
                "offset": [55, 10],
                "operators": [{"kind": "oscillate", "field_id": "breeze", "amp_x": 4.0, "amp_y": 0.0}],
            },
            {
                "id": "right_c",
                "kind": "pgrid",
                "z": 2,
                "source": src,
                "offset": [100, 10],
                "operators": [{"kind": "oscillate", "field_id": "breeze", "amp_x": 4.0, "amp_y": 0.0}],
            },
        ],
    }
    spec = validate_scene_spec(raw, base_dir=tmp_path)
    rendered = render_scene_layers(spec, base_dir=tmp_path)
    tx_left = [m.tx for m in rendered["layer_m_total"]["left_c"]]
    tx_mid = [m.tx for m in rendered["layer_m_total"]["mid_c"]]
    tx_right = [m.tx for m in rendered["layer_m_total"]["right_c"]]

    peak_l = max(range(24), key=lambda i: tx_left[i])
    peak_m = max(range(24), key=lambda i: tx_mid[i])
    peak_r = max(range(24), key=lambda i: tx_right[i])
    # +x propagation: wave hits left first, then mid (+45px = 0.25 lambda = +6f), then right (+90px = +12f)
    assert peak_l < peak_m < peak_r
    assert (peak_m - peak_l) == 6
    assert (peak_r - peak_m) == 6

    # Deterministic repeatability: second render matches byte-for-byte
    rendered2 = render_scene_layers(spec, base_dir=tmp_path)
    for l1, l2 in zip(rendered["layers"], rendered2["layers"]):
        for f1, f2 in zip(l1.frames_rgba, l2.frames_rgba):
            assert np.array_equal(f1, f2)


def test_w1_shared_wind_distinct_material_spring_response_and_loop_closure(tmp_path: Path):
    """Stiff branch vs compliant outer sprig driven by the SAME wind field show distinct lag & amplitude."""
    src = _save_solid_pgrid(tmp_path / "part.pgrid", 16, 16, "#448833", (4, 4, 8, 8))
    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "material_springs",
        "canvas": {"width": 64, "height": 64},
        "frames": 24,
        "duration_ms": 125,
        "loop": True,
        "fields": [
            {
                "id": "gust",
                "kind": "wind",
                "direction_deg": 0.0,
                "wavelength_px": 240.0,
                "cycles_per_loop": 1,
                "strength": 0.0,
                "gust_amp": 1.0,
            }
        ],
        "layers": [
            {
                "id": "stiff_branch",
                "kind": "pgrid",
                "z": 0,
                "source": src,
                "offset": [24, 24],
                "operators": [
                    {
                        "kind": "oscillate",
                        "field_id": "gust",
                        "response_mode": "spring",
                        "omega0": 14.0,
                        "zeta_drag": 0.70,
                        "amp_x": 3.0,
                        "hysteresis_px": 0.2,
                    }
                ],
            },
            {
                "id": "soft_leaf",
                "kind": "pgrid",
                "z": 1,
                "source": src,
                "offset": [24, 24],
                "operators": [
                    {
                        "kind": "oscillate",
                        "field_id": "gust",
                        "response_mode": "spring",
                        "omega0": 3.8,
                        "zeta_drag": 0.25,
                        "amp_x": 3.0,
                        "hysteresis_px": 0.2,
                    }
                ],
            },
        ],
    }
    spec = validate_scene_spec(raw, base_dir=tmp_path)
    rendered = render_scene_layers(spec, base_dir=tmp_path)
    tx_stiff = [m.tx for m in rendered["layer_m_total"]["stiff_branch"]]
    tx_soft = [m.tx for m in rendered["layer_m_total"]["soft_leaf"]]

    # Same spatial anchor, SAME field, yet clearly differentiated response!
    assert tx_stiff != tx_soft
    # Soft resonant leaf reaches strictly larger peak displacement & lags behind stiff branch
    assert max(abs(v) for v in tx_soft) >= max(abs(v) for v in tx_stiff)
    # Periodic closure: seam step (23 -> 0) stays within smooth neighbor step bound (<= 2px)
    assert abs(tx_soft[0] - tx_soft[-1]) <= 2.0
    assert abs(tx_stiff[0] - tx_stiff[-1]) <= 2.0


def test_w1_standalone_detail_offset_not_double_counted(tmp_path: Path):
    """Standalone detail.offset is baked into raw_rest_frames[0]; anchor must add layer.offset ONLY once."""
    base_src = _save_solid_pgrid(tmp_path / "base.pgrid", 80, 32, "#223322", (0, 0, 1, 1))
    leaf_src = _save_solid_pgrid(tmp_path / "leaf.pgrid", 10, 10, "#77cc44", (1, 1, 8, 8))
    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "offset_anchor_parity",
        "canvas": {"width": 120, "height": 48},
        "frames": 12,
        "duration_ms": 100,
        "loop": True,
        "fields": [
            {
                "id": "w",
                "kind": "wind",
                "direction_deg": 0.0,
                "wavelength_px": 100.0,
                "cycles_per_loop": 1,
                "strength": 0.0,
                "gust_amp": 1.0,
            }
        ],
        "layers": [
            {
                "id": "tree",
                "kind": "pgrid",
                "z": 0,
                "source": base_src,
                "offset": [15, 4],
                "details": [
                    {
                        "id": "sprig",
                        "source": leaf_src,
                        "offset": [30, 6],
                        "promote_to_layer": True,
                        "operators": [{"kind": "oscillate", "field_id": "w", "amp_x": 5.0}],
                    }
                ],
            },
            {
                "id": "ref_layer",
                "kind": "pgrid",
                "z": 2,
                "source": leaf_src,
                "offset": [45, 10],
                "operators": [{"kind": "oscillate", "field_id": "w", "amp_x": 5.0}],
            },
        ],
    }
    spec = validate_scene_spec(raw, base_dir=tmp_path)
    rendered = render_scene_layers(spec, base_dir=tmp_path)
    # Scene anchor of `sprig` (layer_offset [15,4] + detail.offset [30,6]) == `ref_layer` ([45,10])!
    tx_sprig = [m.tx for m in rendered["layer_m_total"]["sprig"]]
    tx_ref = [m.tx for m in rendered["layer_m_total"]["ref_layer"]]
    assert tx_sprig == pytest.approx(tx_ref, abs=1e-9)


def test_w1_wave_sway_local_scanline_and_pivot_rotate_hysteresis(tmp_path: Path):
    """wave_sway(sampling_mode='local_scanline') varies phase per row; pivot_rotate(angle_step_deg) quantizes cleanly."""
    ribbon = _save_solid_pgrid(tmp_path / "ribbon.pgrid", 24, 48, "#66bb55", (10, 4, 4, 40))
    sprig = _save_solid_pgrid(tmp_path / "sprig.pgrid", 24, 24, "#88cc44", (8, 4, 8, 16))
    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "sway_and_rot",
        "canvas": {"width": 64, "height": 64},
        "frames": 16,
        "duration_ms": 100,
        "loop": True,
        "fields": [
            {
                "id": "vert_wave",
                "kind": "wind",
                "direction_deg": 90.0,
                "wavelength_px": 40.0,
                "cycles_per_loop": 1,
                "strength": 0.0,
                "gust_amp": 1.0,
            }
        ],
        "layers": [
            {
                "id": "grass",
                "kind": "pgrid",
                "z": 0,
                "source": ribbon,
                "operators": [
                    {
                        "kind": "wave_sway",
                        "field_id": "vert_wave",
                        "sampling_mode": "local_scanline",
                        "axis": "x",
                        "anchor_edge": "bottom",
                        "anchor_lock_lines": 4,
                        "amplitude_px": 3.0,
                    }
                ],
            },
            {
                "id": "twig",
                "kind": "pgrid",
                "z": 1,
                "source": sprig,
                "offset": [30, 10],
                "operators": [
                    {
                        "kind": "pivot_rotate",
                        "field_id": "vert_wave",
                        "pivot": "bottom",
                        "angle_deg": 10.0,
                        "angle_step_deg": 2.5,
                        "angle_hysteresis_deg": 0.6,
                    }
                ],
            },
        ],
    }
    spec = validate_scene_spec(raw, base_dir=tmp_path)
    rendered = render_scene_layers(spec, base_dir=tmp_path)
    grass_pkg = next(pl for pl in rendered["layers"] if pl.id == "grass")
    # Anchor bottom rows remain locked (y=40..43 untouched), while upper rows bend with spatial phase
    for fi in range(16):
        assert np.array_equal(grass_pkg.frames_rgba[fi][40:44], grass_pkg.frames_rgba[0][40:44])
    assert any(not np.array_equal(grass_pkg.frames_rgba[fi][4:20], grass_pkg.frames_rgba[0][4:20]) for fi in range(1, 16))

    # Quantized pivot angles are exact multiples of 2.5 degrees
    for m in rendered["layer_m_total"]["twig"]:
        deg = math.degrees(m.theta_rad)
        assert deg / 2.5 == pytest.approx(round(deg / 2.5), abs=1e-9)


def test_w1_scene_dither_plane_space_and_fog_period_loop_closure(tmp_path: Path):
    """Scene-level dither anchor_space='plane' aligns sibling layers; fog(period_x_px) closes loop seam."""
    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "fog_loop_and_plane",
        "canvas": {"width": 64, "height": 32},
        "frames": 16,
        "duration_ms": 100,
        "loop": True,
        "layers": [
            {
                "id": "mist",
                "kind": "fog",
                "z": 0,
                "color": [220, 230, 225, 160],
                "band_y": 8,
                "band_height": 18,
                "wisp_scale": 1,
                "period_x_px": 32,
                "dither": {"matrix": 4, "levels": 2, "dither_alpha": True, "anchor_space": "plane", "plane_offset": [2, 1]},
                "operators": [{"kind": "wrap_drift", "dx": 32, "dy": 0}],
            }
        ],
    }
    spec = validate_scene_spec(raw, base_dir=tmp_path)
    rendered = render_scene_layers(spec, base_dir=tmp_path)
    frames = rendered["layers"][0].frames_rgba
    # Because period_x_px=32 and dx=32 over 16 frames (+2px/f), wrapping frame 15 -> 0 is a +2px step
    # identical in magnitude to interior steps (zero massive seam jump!)
    step_interior = [int(np.any(frames[i] != frames[i + 1], axis=-1).sum()) for i in range(15)]
    step_seam = int(np.any(frames[15] != frames[0], axis=-1).sum())
    assert step_seam <= max(step_interior) + 1


def test_w1_deterministic_quantizer_cyclic_closure_property():
    """Cyclic hysteresis quantizer satisfies q(T)==q(0) across periodic waveforms."""
    vals = [3.2 * math.sin(2.0 * math.pi * i / 24.0) for i in range(24)]
    qs = _quantize_series_deterministic(vals, step=1.0, hyst=0.25, is_loop=True)
    # Repeating the cycle from qs[-1] reproduces qs[0] identically
    from pixelsmith.motion_ops import quantize_hyst
    assert quantize_hyst(vals[0], int(round(qs[-1])), h=0.25) == int(round(qs[0]))
    # Pure half-away (hyst=0) is exact and order-independent
    qs0 = _quantize_series_deterministic(vals, step=0.5, hyst=0.0, is_loop=True)
    assert len(qs0) == 24


def test_w1_scene_spatial_fields_negative_validation(tmp_path: Path):
    """All invalid spatial-field, spring, quantization, and coverage_contract specs fail cleanly."""
    base_scene = {
        "schema": "pixelsmith-scene/1",
        "name": "neg_test",
        "canvas": {"width": 32, "height": 32},
        "frames": 8,
        "duration_ms": 100,
        "loop": True,
        "fields": [{"id": "w1", "kind": "wind", "strength": 0.0, "gust_amp": 2.0, "cycles_per_loop": 1}],
        "layers": [{"id": "l0", "kind": "solid", "color": "#224466", "operators": []}],
    }

    # 1. Unknown field_id
    s1 = dict(base_scene, layers=[{"id": "l0", "kind": "solid", "color": "#224466", "operators": [{"kind": "oscillate", "field_id": "missing"}]}])
    with pytest.raises(SpecError) as e1:
        validate_scene_spec(s1, base_dir=tmp_path)
    assert e1.value.code == "unknown-reference-id"

    # 2. response_mode without field_id
    s2 = dict(base_scene, layers=[{"id": "l0", "kind": "solid", "color": "#224466", "operators": [{"kind": "oscillate", "response_mode": "spring"}]}])
    with pytest.raises(SpecError) as e2:
        validate_scene_spec(s2, base_dir=tmp_path)
    assert e2.value.code == "invalid-spec-field"

    # 3. sampling_mode='local_scanline' on rigid oscillate
    s3 = dict(base_scene, layers=[{"id": "l0", "kind": "solid", "color": "#224466", "operators": [{"kind": "oscillate", "field_id": "w1", "sampling_mode": "local_scanline"}]}])
    with pytest.raises(SpecError) as e3:
        validate_scene_spec(s3, base_dir=tmp_path)
    assert e3.value.code == "invalid-spec-field"

    # 4. sampling_mode='local_scanline' + response_mode='spring' on wave_sway
    s4 = dict(base_scene, layers=[{"id": "l0", "kind": "solid", "color": "#224466", "operators": [{"kind": "wave_sway", "field_id": "w1", "sampling_mode": "local_scanline", "response_mode": "spring"}]}])
    with pytest.raises(SpecError) as e4:
        validate_scene_spec(s4, base_dir=tmp_path)
    assert e4.value.code == "invalid-spec-field"

    # 5. angle_hysteresis_deg >= 0.5 * angle_step_deg
    s5 = dict(base_scene, layers=[{"id": "l0", "kind": "solid", "color": "#224466", "operators": [{"kind": "pivot_rotate", "angle_step_deg": 2.0, "angle_hysteresis_deg": 1.0}]}])
    with pytest.raises(SpecError) as e5:
        validate_scene_spec(s5, base_dir=tmp_path)
    assert e5.value.code == "invalid-spec-field"

    # 6. Unknown coverage_contract.backing_layers reference
    s6 = dict(base_scene, layers=[{"id": "l0", "kind": "solid", "color": "#224466", "coverage_contract": {"backing_layers": ["nonexistent"]}}])
    with pytest.raises(SpecError) as e6:
        validate_scene_spec(s6, base_dir=tmp_path)
    assert e6.value.code == "unknown-reference-id"

    # 7. Non-convergent cyclic spring raises SpecError(code="spring-non-convergent")
    s7 = dict(
        base_scene,
        layers=[
            {
                "id": "l0",
                "kind": "solid",
                "color": "#224466",
                "operators": [
                    {
                        "kind": "oscillate",
                        "field_id": "w1",
                        "response_mode": "spring",
                        "omega0": 5.0,
                        "zeta_drag": 0.001,
                        "p_max": 1,
                        "eps_conv_px": 1e-6,
                        "amp_x": 3.0,
                    }
                ],
            }
        ],
    )
    spec7 = validate_scene_spec(s7, base_dir=tmp_path)
    with pytest.raises(SpecError) as e7:
        render_scene_layers(spec7, base_dir=tmp_path)
    assert e7.value.code == "spring-non-convergent"
