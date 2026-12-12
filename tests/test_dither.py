"""Tests for pure-NumPy ordered Bayer dithering (layer-anchored UVs) & ambient operators."""
from __future__ import annotations

import numpy as np
import pytest

from pixelsmith.anatomy import SpecError
from pixelsmith.dither import (
    apply_ordered_dither_rgba,
    apply_scene_ambient_operator,
    bayer_matrix,
    compute_dither_uv_offset,
    resolve_dither_anchor,
)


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


def test_w1_dither_anchor_space_object_plane_screen_and_validation():
    """Wave 1 (W1-4): object/plane/screen anchoring semantics, cross-layer plane parity, and negative checks."""
    # Positive: two offset crops of the same scene gradient using anchor_space='plane'
    # with the same plane_offset must produce bit-identical Bayer output on their shared overlap!
    full = np.zeros((32, 32, 4), dtype=np.uint8)
    yy, xx = np.mgrid[0:32, 0:32]
    full[..., 0] = np.clip(30 + xx * 6, 0, 255).astype(np.uint8)
    full[..., 1] = np.clip(45 + yy * 5, 0, 255).astype(np.uint8)
    full[..., 2] = 120
    full[..., 3] = 220

    crop_a = full[0:24, 0:24].copy()     # layer_offset = (0, 0)
    crop_b = full[5:29, 7:31].copy()     # layer_offset = (7, 5)
    plane_off = (3, 1)

    da = apply_ordered_dither_rgba(
        crop_a, matrix_size=4, levels=4, anchor_space="plane", layer_offset=(0, 0), plane_offset=plane_off
    )
    db = apply_ordered_dither_rgba(
        crop_b, matrix_size=4, levels=4, anchor_space="plane", layer_offset=(7, 5), plane_offset=plane_off
    )
    # Overlap region in scene coords is x in [7..24), y in [5..24)
    assert np.array_equal(da[5:24, 7:24], db[0:19, 0:17])

    # Positive: anchor_space='screen' aligns offset crop identically to full canvas at (0,0)
    ds_full = apply_ordered_dither_rgba(full, matrix_size=4, levels=4, anchor_space="screen", layer_offset=(0, 0))
    ds_crop = apply_ordered_dither_rgba(crop_b, matrix_size=4, levels=4, anchor_space="screen", layer_offset=(7, 5))
    assert np.array_equal(ds_full[5:29, 7:31], ds_crop)

    # Positive: legacy omission matches explicit anchor_space='object' bit-exact
    d_legacy = apply_ordered_dither_rgba(crop_a, matrix_size=4, levels=4, uv_offset=(2, 1))
    d_object = apply_ordered_dither_rgba(crop_a, matrix_size=4, levels=4, uv_offset=(2, 1), anchor_space="object")
    assert np.array_equal(d_legacy, d_object)

    # Positive: resolver backward compatibility
    assert resolve_dither_anchor({"anchor_uv": True}) == ("object", (0, 0), False)
    assert resolve_dither_anchor({"anchor_uv": False}) == ("screen", (0, 0), True)
    assert resolve_dither_anchor({"anchor_space": "plane", "plane_offset": [4, -2]}) == ("plane", (4, -2), False)
    assert compute_dither_uv_offset("plane", layer_offset=(7, 5), plane_offset=(3, 1)) == (-4, -4)

    # Negative: invalid anchor_space
    with pytest.raises(SpecError) as exc1:
        resolve_dither_anchor({"anchor_space": "camera_3d"})
    assert exc1.value.code == "invalid-spec-field"

    # Negative: contradictory anchor_uv + anchor_space
    with pytest.raises(SpecError) as exc2:
        resolve_dither_anchor({"anchor_uv": False, "anchor_space": "object"})
    assert exc2.value.code == "invalid-spec-field"

    with pytest.raises(SpecError) as exc3:
        resolve_dither_anchor({"anchor_uv": True, "anchor_space": "screen"})
    assert exc3.value.code == "invalid-spec-field"

    # Negative: non-integer plane_offset
    with pytest.raises(SpecError) as exc4:
        resolve_dither_anchor({"anchor_space": "plane", "plane_offset": [1.5, 0]})
    assert exc4.value.code == "invalid-spec-field"

