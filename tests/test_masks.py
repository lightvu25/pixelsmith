"""Tests for shared binary & soft alpha mask primitives (`pixelsmith.masks`)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from pixelsmith.anatomy import SpecError
from pixelsmith.grid import Grid
from pixelsmith.masks import (
    apply_mask_to_rgba,
    build_mask_from_spec,
    combine_masks,
    ellipse_mask,
    feather_mask,
    invert_mask,
    linear_gradient_mask,
    load_mask_pgrid,
    load_mask_png,
    polygon_mask,
    radial_gradient_mask,
    rect_mask,
    shaft_mask,
)


def test_mask_generators_and_combinators():
    rm = rect_mask(16, 16, 2, 3, 6, 5)
    assert rm.shape == (16, 16) and rm.dtype == np.uint8
    assert int(rm[3:8, 2:8].min()) == 255
    assert int(rm[0, 0]) == 0

    em = ellipse_mask(16, 16, 8, 8, 5, 4)
    assert int(em[8, 8]) == 255 and int(em[0, 0]) == 0

    pm = polygon_mask(16, 16, [(2, 2), (14, 2), (8, 14)])
    assert int(pm[5, 8]) == 255 and int(pm[15, 0]) == 0

    lg = linear_gradient_mask(16, 16, 0, 0, 0, 15, start=255, end=0)
    assert int(lg[0, 8]) > int(lg[8, 8]) > int(lg[15, 8])

    rg = radial_gradient_mask(16, 16, 8, 8, 2, 7, inner=255, outer=0)
    assert int(rg[8, 8]) == 255 and int(rg[0, 0]) == 0

    sh = shaft_mask(32, 32, x_top=8, width_top=6, x_bottom=20, width_bottom=12, top_alpha=240, bottom_alpha=40)
    assert int(sh[1, 8]) > int(sh[30, 20]) > 0
    assert int(sh[1, 30]) == 0

    fm = feather_mask(rm, 1)
    assert 0 < int(fm[2, 2]) < 255
    assert int(invert_mask(rm)[0, 0]) == 255

    assert np.array_equal(combine_masks(rm, em, "intersect"), np.minimum(rm, em))
    assert np.array_equal(combine_masks(rm, em, "union"), np.maximum(rm, em))
    assert int(combine_masks(rm, rm, "subtract").max()) == 0


def test_mask_loaders_spec_and_path_containment(tmp_path: Path):
    ws = tmp_path / "scene"
    ws.mkdir()
    outside = tmp_path / "secret.png"
    Image.new("RGBA", (8, 8), (255, 0, 0, 200)).save(outside)

    m_png = ws / "m.png"
    img = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    arr = np.zeros((8, 8, 4), dtype=np.uint8)
    arr[2:6, 2:6] = (255, 255, 255, 180)
    Image.fromarray(arr, "RGBA").save(m_png)
    loaded_a = load_mask_png(m_png, expected_size=(8, 8), channel="alpha")
    assert int(loaded_a[3, 3]) == 180 and int(loaded_a[0, 0]) == 0

    pg = ws / "m.pgrid"
    data = np.full((8, 8), -1, dtype=np.int16)
    data[1:5, 1:5] = 0
    Grid(data, [(255, 255, 255)]).save(str(pg))
    loaded_pg = load_mask_pgrid(pg, expected_size=(8, 8))
    assert int(loaded_pg[2, 2]) == 255 and int(loaded_pg[7, 7]) == 0

    comp = build_mask_from_spec(
        {
            "kind": "composite",
            "mode": "intersect",
            "items": [
                {"kind": "png", "path": "m.png"},
                {"kind": "pgrid", "path": "m.pgrid"},
            ],
        },
        8,
        8,
        base_dir=ws,
    )
    assert int(comp[3, 3]) == 180 and int(comp[5, 5]) == 0

    # Apply to RGBA preserves RGB and modulates alpha
    rgba = np.full((8, 8, 4), (100, 150, 200, 200), dtype=np.uint8)
    masked = apply_mask_to_rgba(rgba, comp)
    assert tuple(masked[3, 3, :3]) == (100, 150, 200)
    assert int(masked[3, 3, 3]) == round(200 * 180 / 255)
    assert int(masked[7, 7, 3]) == 0

    # Path traversal rejected
    with pytest.raises(SpecError) as exc:
        build_mask_from_spec({"kind": "png", "path": "../secret.png"}, 8, 8, base_dir=ws)
    assert exc.value.code in ("invalid-relative-path", "path-outside-root")
