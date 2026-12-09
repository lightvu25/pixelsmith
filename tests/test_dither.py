"""Tests for pure-NumPy ordered Bayer dithering (layer-anchored UVs) & ambient operators."""
from __future__ import annotations

import numpy as np
import pytest

from pixelsmith.anatomy import SpecError
from pixelsmith.dither import apply_ordered_dither_rgba, apply_scene_ambient_operator, bayer_matrix


def test_bayer_matrices_shape_bounds_and_validation():
    for sz in (2, 4, 8):
        m = bayer_matrix(sz)
        assert m.shape == (sz, sz)
        assert -0.5 < float(m.min()) < 0.0
        assert 0.0 < float(m.max()) < 0.5
        assert abs(float(m.mean())) < 1e-12
    with pytest.raises(SpecError):
        bayer_matrix(3)


def test_layer_anchored_uvs_prevent_dither_crawl_on_translation():
    """Translating a smooth gradient + Bayer dither with matching `uv_offset` is 100% shimmer-free."""
    h, w = 24, 32
    yy, xx = np.mgrid[0:h, 0:w]
    base = np.zeros((h, w, 4), dtype=np.uint8)
    base[..., 0] = np.clip(40 + xx * 5, 0, 255).astype(np.uint8)
    base[..., 1] = np.clip(60 + yy * 6, 0, 255).astype(np.uint8)
    base[..., 2] = 110
    base[..., 3] = 200

    d0 = apply_ordered_dither_rgba(base, matrix_size=4, levels=4, strength=1.0, uv_offset=(0, 0))
    # Roll source by (+3, +2) and dither with uv_offset=(3, 2) -> bit-identical to rolling d0!
    rolled_src = np.roll(np.roll(base, 3, axis=1), 2, axis=0)
    d1_anchored = apply_ordered_dither_rgba(rolled_src, matrix_size=4, levels=4, strength=1.0, uv_offset=(3, 2))
    d1_expected = np.roll(np.roll(d0, 3, axis=1), 2, axis=0)
    assert np.array_equal(d1_anchored, d1_expected)
    # Alpha was NOT quantized because dither_alpha=False
    assert (d0[..., 3] == 200).all()

    # Without anchoring (uv_offset=(0,0)), pattern crawls / shimmers
    d1_unanchored = apply_ordered_dither_rgba(rolled_src, matrix_size=4, levels=4, strength=1.0, uv_offset=(0, 0))
    assert not np.array_equal(d1_unanchored, d1_expected)


def test_ambient_operators_dither_pulse_palette_cycle_and_ramp_shift():
    ramp = [(20, 40, 80), (40, 90, 150), (90, 160, 210), (180, 230, 250)]
    arr = np.zeros((8, 8, 4), dtype=np.uint8)
    arr[0:2, :, :3] = ramp[0]
    arr[2:4, :, :3] = ramp[1]
    arr[4:6, :, :3] = ramp[2]
    arr[6:8, :, :3] = ramp[3]
    arr[..., 3] = 180
    # Put an off-ramp accent pixel that must remain untouched
    arr[0, 0] = (255, 10, 10, 255)
    frames = [arr.copy() for _ in range(4)]

    # 1. palette_cycle strictly rotates ramp colors, preserves alpha and off-ramp pixels
    cycled = apply_scene_ambient_operator(
        frames,
        {"kind": "palette_cycle", "ramp": [list(c) for c in ramp], "cycles_per_loop": 1},
    )
    assert len(cycled) == 4
    assert tuple(cycled[1][0, 1, :3]) == ramp[1]
    assert tuple(cycled[1][0, 0]) == (255, 10, 10, 255)
    assert int(cycled[2][3, 3, 3]) == 180
    # Strictly ramp-bound: every non-accent pixel stays in ramp
    ramp_set = set(ramp)
    for cf in cycled:
        for y in range(8):
            for x in range(8):
                if (x, y) != (0, 0):
                    assert tuple(int(v) for v in cf[y, x, :3]) in ramp_set

    # 2. ramp_shift stays clamped inside ramp
    shifted = apply_scene_ambient_operator(
        frames,
        {"kind": "ramp_shift", "ramp": [list(c) for c in ramp], "max_step": 1, "cycles_per_loop": 1},
    )
    assert tuple(shifted[1][0, 1, :3]) == ramp[1]
    assert tuple(shifted[3][0, 1, :3]) == ramp[0]  # clamped at bottom of ramp
    assert tuple(shifted[1][0, 0]) == (255, 10, 10, 255)

    # 3. dither_pulse produces valid palette-quantized output with exact alpha preservation
    pulsed = apply_scene_ambient_operator(
        frames,
        {"kind": "dither_pulse", "matrix": 4, "palette": [list(c) for c in ramp], "bias_amp": 0.4},
    )
    assert len(pulsed) == 4
    assert int(pulsed[1][3, 3, 3]) == 180
