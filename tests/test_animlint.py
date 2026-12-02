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


# ---- smoothness: styles, easing, frame count, timing ----------------------------------
BOB = [
    ("f0", "master", None),
    ("f1", "master", "shift 0,-1\n"),
    ("f2", "master", "shift 0,-2\n"),
    ("f3", "master", "shift 0,-1\n"),
]
ISOLATE = {"min_frames": 0, "uniform_check": 0}  # leave only the ease check active


def bob_spec(tmp_path, master, durations=(100, 100, 100, 100), **extra):
    frames = [(fid, base, patch, d) for (fid, base, patch), d in zip(BOB, durations)]
    kw = dict(style="smooth", anchor="none", checks=ISOLATE)
    kw.update(extra)
    return make_spec(tmp_path, master, frames, **kw)


def test_no_ease_when_motion_reverses_at_constant_timing(tmp_path, block_master):
    r = run(bob_spec(tmp_path, block_master))
    assert "no-ease" in codes(r)
    assert r["metrics"]["reversals"] == [0, 2]  # the bottom and top of the bob


def test_holding_the_extremes_satisfies_the_ease_check(tmp_path, block_master):
    r = run(bob_spec(tmp_path, block_master, durations=(200, 100, 200, 100)))
    assert "no-ease" not in codes(r)


def test_ease_check_is_off_for_limited_style(tmp_path, block_master):
    r = run(bob_spec(tmp_path, block_master, style="limited", checks={}))
    assert "no-ease" not in codes(r)


def test_ease_message_tells_you_how_to_fix_it(tmp_path, block_master):
    msg = next(f["message"] for f in run(bob_spec(tmp_path, block_master))["findings"] if f["code"] == "no-ease")
    assert "retime --hold-extremes" in msg and "typical frame" in msg


def test_too_few_frames_depends_on_style(tmp_path, block_master):
    frames = [("f0", "master", None), ("f1", "f0", "shift 0,-1\n"), ("f2", "master", "shift 0,-2\n")]
    assert "too-few-frames" in codes(run(make_spec(tmp_path, block_master, frames, style="smooth", anchor="none")))
    sub = tmp_path / "s"
    sub.mkdir()
    assert "too-few-frames" not in codes(run(make_spec(sub, block_master, frames, style="sketch", anchor="none")))


def test_explicit_checks_override_the_style(tmp_path, block_master):
    frames = [("f0", "master", None), ("f1", "f0", "shift 0,-1\n"), ("f2", "master", "shift 0,-2\n")]
    p = make_spec(tmp_path, block_master, frames, style="smooth", anchor="none", checks={"min_frames": 2})
    assert "too-few-frames" not in codes(run(p))


def test_uniform_timing_flagged_only_for_smooth_or_snappy(tmp_path, block_master):
    frames = [(fid, base, patch, 100) for fid, base, patch in BOB]
    kw = dict(anchor="none", checks={"min_frames": 0, "ease_check": 0})
    assert "uniform-timing" in codes(run(make_spec(tmp_path, block_master, frames, style="smooth", **kw)))
    sub = tmp_path / "v"
    sub.mkdir()
    varied = [(fid, base, patch, d) for (fid, base, patch), d in zip(BOB, (200, 100, 140, 100))]
    assert "uniform-timing" not in codes(run(make_spec(sub, block_master, varied, style="smooth", **kw)))
    sub2 = tmp_path / "w"
    sub2.mkdir()
    assert "uniform-timing" not in codes(run(make_spec(sub2, block_master, frames, style="limited", **kw)))


def test_pingpong_skips_the_loop_seam(tmp_path, block_master):
    frames = [("f0", "master", None), ("f1", "f0", "shift 1,0\n"), ("f2", "f1", "shift 1,0\n"), ("f3", "f2", "shift 1,0\n")]
    assert "loop-seam" in codes(run(make_spec(tmp_path, block_master, frames, root_motion=True)))
    sub = tmp_path / "pp"
    sub.mkdir()
    assert "loop-seam" not in codes(run(make_spec(sub, block_master, frames, root_motion=True, direction="pingpong")))


def test_slime_choppy_example_is_flagged_under_smooth_style():
    import json
    import shutil
    from pathlib import Path

    spec = load_spec(str(SLIME / "anims" / "idle_choppy" / "spec.json"))
    spec.style = "smooth"
    c = codes(lint_animation(spec, resolve_frames(spec)))
    assert {"no-ease", "too-few-frames"} <= c


# ---- Task 3: multi-channel reversals, pingpong endpoints, shift-aligned redraw --------
CORPUS_CAL = SLIME.parents[1] / "evals" / "corpus" / "calibration"


@pytest.mark.parametrize(
    "cal_id,expected_revs",
    [
        ("cal_04_knight_walk_pop", [1, 4]),
        ("cal_06_sym_pulse_uneased", [1, 4]),
        ("cal_08_internal_eyes_uneased", [2, 4]),
    ],
)
def test_multichannel_reversals_catch_walk_symmetric_and_internal_no_ease(cal_id, expected_revs):
    r = run(CORPUS_CAL / cal_id / "spec.json")
    assert r["metrics"]["reversals"] == expected_revs
    assert "no-ease" in codes(r)


@pytest.mark.parametrize(
    "cal_id",
    [
        "cal_01_slime_idle_clean",
        "cal_03_knight_walk_clean",
        "cal_05_sym_pulse_clean",
        "cal_07_internal_eyes_clean",
        "cal_09_slime_jump_clean",
    ],
)
def test_multichannel_and_shift_aligned_clean_calibration_specs_pass(cal_id):
    r = run(CORPUS_CAL / cal_id / "spec.json")
    assert codes(r) == set(), format_anim_report(r)
    if cal_id == "cal_01_slime_idle_clean":
        assert r["metrics"]["reversals"] == [2, 4]


def test_pingpong_endpoints_flag_no_ease_until_held(tmp_path, block_master):
    frames = [
        ("f0", "master", None, 100),
        ("f1", "master", "shift 0,-1\n", 120),
        ("f2", "master", "shift 0,-2\n", 100),
        ("f3", "master", "shift 0,-3\n", 100),
        ("f4", "master", "shift 0,-4\n", 120),
        ("f5", "master", "shift 0,-5\n", 100),
    ]
    p = make_spec(tmp_path, block_master, frames, style="smooth", direction="pingpong", anchor="none")
    r = run(p)
    assert r["metrics"]["reversals"] == [0, 5]
    assert "no-ease" in codes(r)


def test_jump_that_translates_and_reshapes_still_flags_redraw_suspected(tmp_path, block_master):
    # Shift up 3px AND reshape/expand >45% of the sprite into a wide horizontal bar
    frames = [
        ("f0", "master", None, 200),
        ("f1", "master", "shift 0,-3\nfill 1,6,14,4 1\nfill 5,10,6,2 .\n", 200),
    ]
    p = make_spec(tmp_path, block_master, frames, anchor="none")
    assert "redraw-suspected" in codes(run(p))
    # And stationary un-anchored shift on idle_broken still keeps all 5 warnings
    rb = run(SLIME / "anims" / "idle_broken" / "spec.json")
    assert len([f for f in rb["findings"] if f["level"] == "warn"]) == 5

