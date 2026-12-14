import json
from pathlib import Path

import pytest
from PIL import Image

from conftest import SLIME, make_spec
from pixelsmith.anim import SpecError, build, load_spec, resolve_frames
from pixelsmith.cli import main
from pixelsmith.templates import TEMPLATES, scaffold


def test_slime_example_builds_all_outputs(tmp_path):
    r = build(str(SLIME / "anims" / "idle" / "spec.json"), str(tmp_path))
    for key in ("sheet", "json", "gif", "contact", "diff"):
        assert (tmp_path / Path(r["files"][key]).name).exists()
    gif = Image.open(r["files"]["gif"])
    assert gif.n_frames == 6 and gif.info["loop"] == 0
    meta = json.loads((tmp_path / "slime_idle.json").read_text())
    assert len(meta["frames"]) == 6
    assert meta["meta"]["size"] == {"w": 96, "h": 16}
    assert meta["meta"]["frameTags"][0]["to"] == 5
    assert meta["meta"]["pixelsmith"]["ppu"] == 16
    assert Image.open(tmp_path / "slime_idle.png").size == (96, 16)


def test_sheet_columns(tmp_path):
    build(str(SLIME / "anims" / "idle" / "spec.json"), str(tmp_path), columns=2)
    assert Image.open(tmp_path / "slime_idle.png").size == (32, 48)


def test_frames_share_master_palette_and_size(slime_master):
    spec = load_spec(str(SLIME / "anims" / "idle" / "spec.json"))
    for f in resolve_frames(spec):
        assert f.grid.palette == slime_master.palette
        assert (f.grid.width, f.grid.height) == (16, 16)


def test_events_are_exported(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "set 0,0 1\n")])
    spec = json.loads(p.read_text())
    spec["frames"][1]["events"] = ["hit"]
    p.write_text(json.dumps(spec))
    build(str(p), str(tmp_path / "o"))
    meta = json.loads((tmp_path / "o" / "t.json").read_text())
    assert meta["meta"]["pixelsmith"]["events"] == [{"frame": 1, "name": "hit"}]


@pytest.mark.parametrize(
    "mutate,match",
    [
        (lambda s: s["frames"][1].update(base="nope"), "not 'master' or an earlier"),
        (lambda s: s["frames"][1].update(id="f0"), "duplicate frame id"),
        (lambda s: s["frames"][1].update(patch="missing.patch"), "patch file not found"),
        (lambda s: s.pop("master"), "missing required"),
        (lambda s: s.update(checks={"bogus": 1}), "unknown check"),
    ],
)
def test_spec_errors_are_clear(tmp_path, block_master, mutate, match):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "set 0,0 1\n")])
    spec = json.loads(p.read_text())
    mutate(spec)
    p.write_text(json.dumps(spec))
    with pytest.raises(SpecError, match=match):
        resolve_frames(load_spec(str(p)))


def test_bad_patch_error_names_frame_and_file(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "set 99,99 1\n")])
    with pytest.raises(SpecError, match=r"f1.*f1\.patch.*line 1"):
        resolve_frames(load_spec(str(p)))


STYLES = ["sketch", "limited", "smooth", "snappy"]


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("name", list(TEMPLATES))
def test_every_template_and_style_scaffolds_a_loadable_spec(tmp_path, block_master, name, style):
    out = tmp_path / f"{name}_{style}"
    spec = scaffold(name, name, str(block_master), str(out), style=style)
    keys = [f for f in spec["frames"] if f["kind"] == "key"]
    assert len(keys) == len(TEMPLATES[name]["frames"])
    frames = resolve_frames(load_spec(str(out / "spec.json")))
    assert len(frames) == len(spec["frames"])
    assert frames[0].spec.kind == "key"
    assert all(f.empty_patch for f in frames[1:])  # stubs are detectable
    has_between = any(f["kind"] == "inbetween" for f in spec["frames"])
    assert has_between == (style in ("smooth", "snappy"))


def test_smooth_inserts_inbetweens_that_close_the_loop(tmp_path, block_master):
    spec = scaffold("w", "walk", str(block_master), str(tmp_path / "w"), style="smooth")
    assert len(spec["frames"]) == 12  # 6 keys + 6 in-betweens
    last = spec["frames"][-1]
    assert last["kind"] == "inbetween" and last["between"] == ["f5", "f0"] and last["base"] == "f5"
    assert (tmp_path / "w" / "f2_1.patch").exists()
    # in-betweens are quicker than the keys they connect
    keys = {f["id"]: f for f in spec["frames"] if f["kind"] == "key"}
    for f in spec["frames"]:
        if f["kind"] == "inbetween":
            a, b = f["between"]
            assert f["duration_ms"] < max(keys[a]["duration_ms"], keys[b]["duration_ms"])


def test_one_shot_animation_has_no_closing_inbetween(tmp_path, block_master):
    spec = scaffold("a", "attack", str(block_master), str(tmp_path / "a"), style="smooth")
    assert spec["frames"][-1]["kind"] == "key"  # attack does not loop
    assert len(spec["frames"]) == 12
    assert len([f for f in spec["frames"] if f["kind"] == "inbetween"]) == 12 - len(TEMPLATES["attack"]["frames"])


def test_two_inbetweens_and_pingpong(tmp_path, block_master):
    spec = scaffold("i", "idle", str(block_master), str(tmp_path / "i"), style="smooth", inbetweens=2)
    assert len(spec["frames"]) == 4 * 3
    pp = scaffold("p", "idle", str(block_master), str(tmp_path / "p"), style="smooth", playback="pingpong")
    assert pp["direction"] == "pingpong" and pp["frames"][-1]["kind"] == "key"
    once = scaffold("o", "idle", str(block_master), str(tmp_path / "o"), playback="once")
    assert once["loop"] is False


def test_style_timing_changes(tmp_path, block_master):
    base = scaffold("a", "attack", str(block_master), str(tmp_path / "a"), style="limited")["frames"]
    sketch = scaffold("b", "attack", str(block_master), str(tmp_path / "b"), style="sketch")["frames"]
    snappy = scaffold("c", "attack", str(block_master), str(tmp_path / "c"), style="snappy")["frames"]
    assert all(s["duration_ms"] >= 120 for s in sketch)
    hit_base = next(f for f in base if f.get("events"))
    hit_snappy = next(f for f in snappy if f.get("events"))
    assert hit_snappy["duration_ms"] > hit_base["duration_ms"]  # hit-stop on the strike
    assert snappy[0]["duration_ms"] < base[0]["duration_ms"]  # quicker elsewhere


def test_bad_scaffold_arguments(tmp_path, block_master):
    with pytest.raises(ValueError, match="smooth.*snappy"):
        scaffold("x", "idle", str(block_master), str(tmp_path / "x"), style="limited", inbetweens=1)
    with pytest.raises(ValueError, match="smooth.*snappy"):
        scaffold("x2", "idle", str(block_master), str(tmp_path / "x2"), style="sketch", inbetweens=1)
    sn = scaffold("xs", "idle", str(block_master), str(tmp_path / "xs"), style="snappy", inbetweens=1)
    assert any(f["kind"] == "inbetween" for f in sn["frames"])
    with pytest.raises(ValueError, match="unknown style"):
        scaffold("x", "idle", str(block_master), str(tmp_path / "y"), style="wobbly")
    with pytest.raises(ValueError, match="playback"):
        scaffold("x", "idle", str(block_master), str(tmp_path / "z"), playback="sideways")


def test_custom_template_frame_count(tmp_path, block_master):
    spec = scaffold("c", "custom", str(block_master), str(tmp_path / "c"), frames=7, style="limited")
    assert len(spec["frames"]) == 7
    spec_w12 = scaffold("w12", "walk", str(block_master), str(tmp_path / "w12"), frames=12)
    assert len(spec_w12["frames"]) == 12
    with pytest.raises(ValueError, match="at least 6 key poses"):
        scaffold("w", "walk", str(block_master), str(tmp_path / "w"), frames=3)


def test_keys_only_pass_merges_timing_and_writes_to_keys_folder(tmp_path, block_master):
    out = tmp_path / "w"
    spec = scaffold("w", "idle", str(block_master), str(out), style="smooth")
    total = sum(f["duration_ms"] for f in spec["frames"])
    summary = build(str(out / "spec.json"), str(tmp_path / "o"), only_keys=True)
    assert summary["frames"] == 4 and summary["out_dir"].endswith("keys")
    meta = json.loads((tmp_path / "o" / "keys" / "w.json").read_text())
    assert sum(f["duration"] for f in meta["frames"]) == total  # nothing lost, in-betweens folded into keys


def test_spec_style_validation(tmp_path, block_master):
    p = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "set 0,0 1\n")], style="wobbly")
    with pytest.raises(SpecError, match="style must be one of"):
        load_spec(str(p))
    p2 = make_spec(tmp_path, block_master, [("f0", "master", None), ("f1", "f0", "set 0,0 1\n")], direction="sideways")
    with pytest.raises(SpecError, match="direction"):
        load_spec(str(p2))


def test_scaffold_cross_mount_falls_back_with_note(tmp_path, block_master, monkeypatch, capsys):
    import os

    def boom(*_args, **_kwargs):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(os.path, "relpath", boom)
    out = tmp_path / "cross"
    spec = scaffold("x", "idle", str(block_master), str(out))
    err = capsys.readouterr().err
    assert spec["master"] == block_master.resolve().as_posix()
    assert "absolute master path" in err
    assert len(resolve_frames(load_spec(str(out / "spec.json")))) == len(spec["frames"])


def test_single_frame_build_omits_nonexistent_diff_file(tmp_path, block_master, capsys):
    p = make_spec(tmp_path, block_master, [("f0", "master", None)])
    out = tmp_path / "o"
    summary = build(str(p), str(out))
    assert summary["files"]["diff"] is None
    assert not (out / "t_diff.png").exists()
    assert main(["anim", "build", str(p), "-o", str(tmp_path / "o2")]) == 0
    printed = capsys.readouterr().out
    assert "diff:" not in printed
    assert "gif:" in printed


def test_pingpong_build_expands_gif_while_keeping_sheet_unique(tmp_path, block_master):
    frames = [
        ("f0", "master", None, 180),
        ("f1", "master", "shift 0,-1\n", 90),
        ("f2", "master", "shift 0,-2\n", 80),
        ("f3", "master", "shift 0,-3\n", 80),
        ("f4", "master", "shift 0,-4\n", 90),
        ("f5", "master", "shift 0,-5\n", 180),
    ]
    p = make_spec(tmp_path, block_master, frames, style="smooth", direction="pingpong", anchor="none")
    out = tmp_path / "out"
    r = build(str(p), str(out))
    with Image.open(r["files"]["gif"]) as gif:
        assert gif.n_frames == 10  # 0,1,2,3,4,5,4,3,2,1 (2*6 - 2)
    meta = json.loads((out / "t.json").read_text(encoding="utf-8"))
    assert len(meta["frames"]) == 6
    assert meta["meta"]["frameTags"][0]["direction"] == "pingpong"


