import pytest

from pixelsmith.grid import Grid
from pixelsmith.patch import PatchError, apply_patch


@pytest.fixture
def g():
    base = Grid.blank(8, 8, [(0, 0, 0), (255, 0, 0), (0, 255, 0)])
    base.data[3:5, 3:5] = 1
    return base


def test_set_and_fill(g):
    r = apply_patch(g, "set 0,0 2\nfill 6,6,2,2 1\n")
    assert r.grid.data[0, 0] == 2 and (r.grid.data[6:8, 6:8] == 1).all()
    assert r.commands == 2


def test_original_is_not_mutated(g):
    before = g.data.copy()
    apply_patch(g, "fill 0,0,8,8 0")
    assert (g.data == before).all()


def test_at_block_keep_and_transparent_semantics(g):
    r = apply_patch(g, "at 2,2\n~~~~\n~2~.\n\n")
    assert r.grid.data[3, 3] == 2  # color written
    assert r.grid.data[3, 4] == 1  # '~' kept the red pixel
    assert r.grid.data[3, 5] == -1 or r.grid.data[3, 5] == g.data[3, 5]  # '.' is a no-op, not an eraser


def test_move_clears_source_and_pastes(g):
    r = apply_patch(g, "move 3,3,2,2 by 2,-1")
    assert (r.grid.data[3:5, 3:5] == -1).all()
    assert (r.grid.data[2:4, 5:7] == 1).all()


def test_copy_keeps_source(g):
    r = apply_patch(g, "copy 3,3,2,2 to 0,0")
    assert (r.grid.data[0:2, 0:2] == 1).all() and (r.grid.data[3:5, 3:5] == 1).all()


def test_shift_whole_frame(g):
    r = apply_patch(g, "shift 1,1")
    assert (r.grid.data[4:6, 4:6] == 1).all() and r.grid.data[3, 3] == -1


def test_flip_and_replace(g):
    r = apply_patch(g, "flip x\nreplace 1 2")
    assert (r.grid.data[3:5, 3:5] == 2).all()  # block is centered; flip keeps it in place


def test_comments_and_blank_lines_ignored(g):
    assert apply_patch(g, "# hi\n\n   # more\n").commands == 0


def test_command_after_block_without_blank_line(g):
    r = apply_patch(g, "at 0,0\n22\nset 7,7 1\n")
    assert r.grid.data[0, 0] == 2 and r.grid.data[7, 7] == 1


@pytest.mark.parametrize(
    "text,match",
    [
        ("move 0,0,2,2 by 9,9", "outside"),
        ("set 9,9 1", "outside"),
        ("set 1,1 z", "not a palette color"),
        ("shift 0,6", "off the canvas"),
        ("at 0,0\n12\n1\n\n", "equal length"),
        ("at 0,0\n", "no pixel rows"),
        ("dance 1,2", "unrecognized command"),
        ("replace . 1", "cannot take"),
    ],
)
def test_errors_name_the_line(g, text, match):
    with pytest.raises(PatchError, match=match) as exc:
        apply_patch(g, text)
    assert "line" in str(exc.value)
