"""The animation linter must catch each failure mode and stay quiet on a good animation."""
import pytest

from conftest import SLIME, make_spec
from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.animlint import format_anim_report, lint_animation


def run(spec_path):
    spec = load_spec(str(spec_path))
    return lint_animation(spec, resolve_frames(spec))


def codes(report):
    return {f["code"] for f in report["findings"] if f["level"] == "warn"}


def test_good_example_has_no_warnings():
    r = run(SLIME / "anims" / "idle" / "spec.json")
    assert codes(r) == set(), format_anim_report(r)


def test_good_small_motion_passes(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [
        ("f0", "master", None),
        ("f1", "master", "move 5,9,6,2 by 0,-1\ncopy 5,11,6,1 to 5,10\n"),
        ("f2", "master", "move 5,9,6,1 by 0,1\n"),
    ])
    assert codes(run(p)) == set()


def test_baseline_moved(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "shift 0,-2\n")])
    assert "baseline-moved" in codes(run(p))


def test_baseline_check_can_be_disabled_for_jumps(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "shift 0,-2\n")], anchor="none")
    assert "baseline-moved" not in codes(run(p))


def test_sliding_detected_unless_root_motion(tmp_path, block_master):
    frames = [("f0", "master", None), ("f1", "f0", "shift 4,0\n")]
    assert "sliding" in codes(run(make_spec(tmp_path, block_master, frames)))
    p2 = make_spec(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, block_master, frames, root_motion=True)
    assert "sliding" not in codes(run(p2))


def test_redraw_suspected(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "replace 1 0\n")])
    assert "redraw-suspected" in codes(run(p))


def test_silhouette_drift(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "fill 0,8,16,7 1\n")])
    assert "silhouette-drift" in codes(run(p))


def test_flicker_isolated_pixel(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [
        ("f0", "master", None),
        ("f1", "f0", "set 1,1 1\n"),
        ("f2", "master", "set 12,2 1\n"),
    ])
    assert "flicker" in codes(run(p))


def test_duplicate_and_unfilled_frames(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "# todo\n")])
    c = codes(run(p))
    assert "unfilled-patch" in c and "duplicate-frame" in c


def test_noop_patch(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "set 5,9 0\n")])
    assert "no-op-patch" in codes(run(p))


def test_loop_seam_snaps(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [
        ("f0", "master", None),
        ("f1", "f0", "shift 1,0\n"),
        ("f2", "f1", "shift 1,0\n"),
        ("f3", "f2", "shift 1,0\n"),
    ], root_motion=True)
    assert "loop-seam" in codes(run(p))


def test_loop_duplicate_last_equals_first(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [
        ("f0", "master", None),
        ("f1", "f0", "set 7,10 0\n"),
        ("f2", "master", None),
    ])
    assert "loop-duplicate" in codes(run(p))


def test_non_looping_animation_skips_seam_checks(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [
        ("f0", "master", None),
        ("f1", "f0", "shift 1,0\n"),
        ("f2", "f1", "shift 1,0\n"),
        ("f3", "f2", "shift 1,0\n"),
    ], root_motion=True, loop=False)
    assert not ({"loop-seam", "loop-duplicate"} & codes(run(p)))


def test_threshold_override_in_spec(tmp_path, block_master):
    frames = [("f0", "master", None), ("f1", "f0", "shift 0,-2\n")]
    p = make_spec(tmp_path, block_master, frames, checks={"baseline_tolerance": 3})
    assert "baseline-moved" not in codes(run(p))


def test_report_is_compact_text():
    text = format_anim_report(run(SLIME / "anims" / "idle" / "spec.json"))
    assert len(text.splitlines()) <= 4


# ---- loose PNG frames (e.g. produced by an agent through Aseprite) --------------------
def _write_frames(tmp_path, grids):
    paths = []
    for i, g in enumerate(grids):
        p = tmp_path / f"frame_{i:02d}.png"
        g.to_image(1).save(p)
        paths.append(str(p))
    return paths


def test_png_frames_good_animation_passes(tmp_path):
    from pixelsmith.animlint import lint_png_frames

    spec = load_spec(str(SLIME / "anims" / "idle" / "spec.json"))
    paths = _write_frames(tmp_path, [f.grid for f in resolve_frames(spec)])
    rep = lint_png_frames(paths)
    assert codes(rep) == set()
    assert rep["metrics"]["colors_total"] == 5


def test_png_frames_detect_palette_drift_and_color_explosion(tmp_path):
    import numpy as np
    from pixelsmith.animlint import lint_png_frames
    from PIL import Image

    spec = load_spec(str(SLIME / "anims" / "idle" / "spec.json"))
    frames = [f.grid for f in resolve_frames(spec)]
    paths = _write_frames(tmp_path, frames)
    # Simulate an agent that re-colors frame 2 with slightly different greens.
    arr = np.asarray(Image.open(paths[2]).convert("RGBA")).copy()
    green = (arr[..., :3] == (56, 183, 100)).all(-1)
    arr[green, 1] = 190
    Image.fromarray(arr, "RGBA").save(paths[2])
    rep = lint_png_frames(paths)
    assert "palette-drift" in codes(rep)
    assert rep["metrics"]["colors_total"] == 6


def test_png_frames_size_mismatch_is_an_error(tmp_path):
    from pixelsmith.anim import SpecError
    from pixelsmith.animlint import lint_png_frames
    from PIL import Image

    Image.new("RGBA", (8, 8)).save(tmp_path / "a.png")
    Image.new("RGBA", (9, 8)).save(tmp_path / "b.png")
    with pytest.raises(SpecError, match="differs"):
        lint_png_frames([str(tmp_path / "a.png"), str(tmp_path / "b.png")])
