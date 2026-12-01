import pytest
from PIL import Image

from pixelsmith.palette import (
    PRESETS, delta_e, extract_palette, load_palette, nearest_indices, parse_hex, to_hex,
)


def test_parse_hex_forms():
    assert parse_hex("#ff0000") == (255, 0, 0)
    assert parse_hex("0f0") == (0, 255, 0)
    with pytest.raises(ValueError):
        parse_hex("#12")


@pytest.mark.parametrize("name", list(PRESETS))
def test_presets_load(name):
    pal = load_palette(name)
    assert 2 <= len(pal) <= 62
    assert len(set(pal)) == len(pal)


def test_load_palette_inline_and_file(tmp_path):
    assert load_palette("#000000,#ffffff") == [(0, 0, 0), (255, 255, 255)]
    f = tmp_path / "p.hex"
    f.write_text("1a1c2c\n5d275d\n")
    assert load_palette(str(f)) == [(26, 28, 44), (93, 39, 93)]
    with pytest.raises(ValueError, match="unknown palette"):
        load_palette("no-such-palette")


def test_nearest_picks_perceptual_neighbor():
    import numpy as np

    pal = [(0, 0, 0), (255, 255, 255), (255, 0, 0)]
    px = np.array([[10, 10, 10], [250, 240, 245], [230, 20, 20]], dtype=np.uint8)
    assert nearest_indices(px, pal).tolist() == [0, 1, 2]


def test_delta_e_orders_sensibly():
    assert delta_e((0, 0, 0), (0, 0, 0)) == 0
    assert delta_e((0, 0, 0), (255, 255, 255)) > delta_e((0, 0, 0), (30, 30, 30))


def test_extract_palette_on_flat_colors():
    img = Image.new("RGBA", (30, 10), (200, 30, 30, 255))
    for x in range(10, 20):
        for y in range(10):
            img.putpixel((x, y), (30, 30, 200, 255))
    for x in range(20, 30):
        for y in range(10):
            img.putpixel((x, y), (240, 240, 40, 255))
    got = extract_palette(img, 3)
    assert len(got) == 3
    assert (30, 30, 200) in got and (200, 30, 30) in got and (240, 240, 40) in got
