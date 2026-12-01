import pytest
from PIL import Image

from pixelsmith.grid import Grid, GridError, load_grid
from pixelsmith.palette import load_palette


def test_text_roundtrip(slime_master):
    again = Grid.from_text(slime_master.to_text())
    assert again.equals(slime_master)
    assert again.palette == slime_master.palette


def test_from_image_exact_colors(tmp_path):
    img = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    for x in range(4):
        img.putpixel((x, 1), (255, 0, 0, 255))
    img.putpixel((0, 2), (10, 200, 10, 255))
    g = Grid.from_image(img)
    assert len(g.palette) == 2
    assert (g.data >= 0).sum() == 5
    assert (g.data == -1).sum() == 11


def test_too_many_colors_is_a_helpful_error():
    img = Image.new("RGBA", (16, 16))
    for i in range(256):
        img.putpixel((i % 16, i // 16), (i, 255 - i, (i * 7) % 256, 255))
    with pytest.raises(GridError, match="clean"):
        Grid.from_image(img)


@pytest.mark.parametrize(
    "text,match",
    [
        ("nope\n", "first line"),
        ("pixelsmith-grid v1\nsize 2x1\npalette\n. transparent\n0 #000000\n---\n0z\n", "not in the palette"),
        ("pixelsmith-grid v1\nsize 2x2\npalette\n. transparent\n0 #000000\n---\n00\n0\n", "length"),
        ("pixelsmith-grid v1\nsize 3x1\npalette\n. transparent\n0 #000000\n---\n00\n", "header says"),
        ("pixelsmith-grid v1\nsize 1x1\npalette\n. transparent\n0 #000000\n", "separator"),
    ],
)
def test_malformed_grids_raise(text, match):
    with pytest.raises(GridError, match=match):
        Grid.from_text(text)


def test_region_text_has_rulers(slime_master):
    out = slime_master.region_text(0, 5, 16, 3)
    lines = out.split("\n")
    assert lines[1].strip().startswith("0123456789")
    assert lines[2].startswith(" 5 ")


def test_save_png_and_load(tmp_path, slime_master):
    slime_master.save(str(tmp_path / "s.png"))
    back = load_grid(str(tmp_path / "s.png"), slime_master.palette)
    assert back.equals(slime_master)


def test_to_image_scale(slime_master):
    assert slime_master.to_image(4).size == (64, 64)
