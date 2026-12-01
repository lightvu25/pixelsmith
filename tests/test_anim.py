import json

import pytest
from PIL import Image

from conftest import SLIME, make_spec
from pixelsmith.anim import SpecError, build, load_spec, resolve_frames
from pixelsmith.templates import TEMPLATES, scaffold


def test_slime_example_builds_all_outputs(tmp_path):
    r = build(str(SLIME / "anims" / "idle" / "spec.json"), str(tmp_path))
    for key in ("sheet", "json", "gif", "contact", "diff"):
        assert (tmp_path / r["files"][key].split("/")[-1]).exists()
    gif = Image.open(r["files"]["gif"])
    assert gif.n_frames == 4 and gif.info["loop"] == 0
    meta = json.loads((tmp_path / "slime_idle.json").read_text())
    assert len(meta["frames"]) == 4
    assert meta["meta"]["size"] == {"w": 64, "h": 16}
    assert meta["meta"]["frameTags"][0]["to"] == 3
    assert meta["meta"]["pixelsmith"]["ppu"] == 16
    assert Image.open(tmp_path / "slime_idle.png").size == (64, 16)


def test_sheet_columns(tmp_path):
    build(str(SLIME / "anims" / "idle" / "spec.json"), str(tmp_path), columns=2)
    assert Image.open(tmp_path / "slime_idle.png").size == (32, 32)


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


@pytest.mark.parametrize("name", list(TEMPLATES))
def test_every_template_scaffolds_a_loadable_spec(tmp_path, block_master, name):
    out = tmp_path / name
    spec = scaffold(name, name, str(block_master), str(out))
    assert len(spec["frames"]) == len(TEMPLATES[name]["frames"])
    frames = resolve_frames(load_spec(str(out / "spec.json")))
    assert len(frames) == len(spec["frames"])
    assert all(f.empty_patch for f in frames[1:])  # stubs are detectable


def test_custom_template_frame_count(tmp_path, block_master):
    spec = scaffold("c", "custom", str(block_master), str(tmp_path / "c"), frames=7)
    assert len(spec["frames"]) == 7
    with pytest.raises(ValueError, match="fixed"):
        scaffold("w", "walk", str(block_master), str(tmp_path / "w"), frames=3)
