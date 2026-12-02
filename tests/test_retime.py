import json

import pytest

from conftest import make_spec
from pixelsmith.anim import SpecError, load_spec, resolve_frames
from pixelsmith.animlint import lint_animation
from pixelsmith.retime import eased_durations, retime

BOB = [
    ("f0", "master", None, 100),
    ("f1", "master", "shift 0,-1\n", 100),
    ("f2", "master", "shift 0,-2\n", 100),
    ("f3", "master", "shift 0,-1\n", 100),
]


def smooth_bob(tmp_path, master):
    return make_spec(tmp_path, master, BOB, style="smooth", anchor="none", checks={"min_frames": 0, "uniform_check": 0})


def codes(path):
    spec = load_spec(str(path))
    return {f["code"] for f in lint_animation(spec, resolve_frames(spec))["findings"] if f["level"] == "warn"}


def durations(path):
    return [f["duration_ms"] for f in json.loads(path.read_text())["frames"]]


def test_hold_extremes_fixes_the_ease_warning(tmp_path, block_master):
    p = smooth_bob(tmp_path, block_master)
    assert "no-ease" in codes(p)
    res = retime(str(p), hold_extremes=1.6)
    assert res["after"] == [160, 100, 160, 100]  # only the reversal frames (0 and 2) were held
    assert "no-ease" not in codes(p)
    assert durations(p) == [160, 100, 160, 100]  # and it was written back


def test_dry_run_writes_nothing(tmp_path, block_master):
    p = smooth_bob(tmp_path, block_master)
    res = retime(str(p), hold_extremes=2.0, dry_run=True)
    assert res["after"] != res["before"] and durations(p) == [100, 100, 100, 100]


def test_fps_sets_constant_durations(tmp_path, block_master):
    p = smooth_bob(tmp_path, block_master)
    assert retime(str(p), fps=12)["after"] == [80, 80, 80, 80]


def test_ease_in_out_curve_slows_both_ends_and_keeps_total(tmp_path, block_master):
    d = eased_durations("ease-in-out", 6, 600)
    assert d[0] > d[2] and d[-1] > d[3] and d[0] == d[-1]
    assert abs(sum(d) - 600) <= 30
    assert eased_durations("linear", 4, 400) == [100] * 4
    ei, eo = eased_durations("ease-in", 5, 500), eased_durations("ease-out", 5, 500)
    assert ei[0] > ei[-1] and eo[0] < eo[-1]


def test_curve_over_a_segment_only(tmp_path, block_master):
    p = smooth_bob(tmp_path, block_master)
    res = retime(str(p), curve="ease-in-out", seg_from="f1", seg_to="f3")
    assert res["after"][0] == 100  # outside the segment, untouched
    assert res["after"][1] > res["after"][2]  # slower at the start of the eased segment


@pytest.mark.parametrize(
    "kwargs,match",
    [
        ({}, "nothing to do"),
        ({"hold_extremes": 0.5}, "at least 1.0"),
        ({"fps": 0}, "positive"),
        ({"curve": "ease-in", "seg_from": "nope"}, "not a frame id"),
        ({"curve": "ease-in", "seg_from": "f3", "seg_to": "f1"}, "must not come before"),
        ({"curve": "bouncy"}, "unknown curve"),
    ],
)
def test_retime_errors(tmp_path, block_master, kwargs, match):
    p = smooth_bob(tmp_path, block_master)
    with pytest.raises(SpecError, match=match):
        retime(str(p), **kwargs)


def test_hold_extremes_retimes_walk_symmetric_internal_and_pingpong(tmp_path, block_master):
    import shutil
    from conftest import ROOT

    cal = ROOT / "evals" / "corpus" / "calibration"
    shutil.copytree(ROOT / "evals" / "corpus" / "masters", tmp_path / "corpus" / "masters")
    sub_cal = tmp_path / "corpus" / "cal"
    for cid in ("cal_04_knight_walk_pop", "cal_06_sym_pulse_uneased", "cal_08_internal_eyes_uneased"):
        dst = sub_cal / cid
        shutil.copytree(cal / cid, dst)
        spec_p = dst / "spec.json"
        assert "no-ease" in codes(spec_p)
        res = retime(str(spec_p), hold_extremes=1.6)
        assert res["after"] != res["before"]
        assert "no-ease" not in codes(spec_p)

    pp = make_spec(
        tmp_path / "pp" if (tmp_path / "pp").mkdir() is None else tmp_path,
        block_master,
        [
            ("f0", "master", None, 100),
            ("f1", "master", "shift 0,-1\n", 120),
            ("f2", "master", "shift 0,-2\n", 100),
            ("f3", "master", "shift 0,-3\n", 100),
            ("f4", "master", "shift 0,-4\n", 120),
            ("f5", "master", "shift 0,-5\n", 100),
        ],
        style="smooth",
        direction="pingpong",
        anchor="none",
    )
    assert "no-ease" in codes(pp)
    res_pp = retime(str(pp), hold_extremes=1.6)
    assert res_pp["after"][0] > 100 and res_pp["after"][5] > 100
    assert "no-ease" not in codes(pp)

