import json

import pytest

from conftest import SLIME
from pixelsmith import brief as B
from pixelsmith.cli import main


def test_new_brief_is_entirely_unset():
    b = B.new_brief()
    assert b["description"] is None and b["guidance"]["camera_view"] is None
    assert [k for k, req in B.missing(b) if req] == ["description", "general.size", "general.palette"]


@pytest.mark.parametrize(
    "key,raw,dotted,expected",
    [
        ("camera", "side", "guidance.camera_view", "side"),
        ("dir", "south-east", "guidance.direction", "south-east"),
        ("size", "32x48", "general.size", [32, 48]),
        ("ppu", "32", "general.ppu", 32),
        ("remove_bg", "no", "general.remove_background", False),
        ("style", "snappy", "animation.style", "snappy"),
        ("palette", "pico8", "general.palette", "pico8"),
        ("palette", "extract:8", "general.palette", "extract:8"),
        ("seed", "42", "general.advanced.seed", 42),
    ],
)
def test_set_value_aliases_and_parsing(key, raw, dotted, expected):
    b = B.new_brief()
    assert B.set_value(b, key, raw) == dotted
    assert B._get(b, dotted) == expected


def test_init_image_set_and_cleared():
    b = B.new_brief()
    B.set_value(b, "init", "ref.png")
    assert b["init_image"] == {"use": True, "path": "ref.png"}
    B.set_value(b, "init", "none")
    assert b["init_image"] == {"use": False, "path": None}


@pytest.mark.parametrize(
    "key,raw,match",
    [
        ("outline", "fancy", "must be one of"),
        ("size", "big", "32x32"),
        ("size", "0x4", "positive"),
        ("ppu", "x", "whole number"),
        ("remove_bg", "maybe", "yes/no"),
        ("palette", "nonsense", "unknown palette"),
        ("colour", "red", "unknown field"),
    ],
)
def test_set_value_errors_are_actionable(key, raw, match):
    with pytest.raises(B.BriefError, match=match):
        B.set_value(B.new_brief(), key, raw)


def test_effective_fills_defaults_but_not_required_fields():
    e = B.effective(B.new_brief())
    assert e["guidance"]["outline"] == "selective" and e["animation"]["style"] == "smooth"
    assert e["general"]["remove_background"] is True
    assert e["general"]["size"] is None and e["description"] is None
    b = B.new_brief()
    B.set_value(b, "size", "48x32")
    assert B.effective(b)["general"]["ppu"] == 48  # defaults to the larger side


def test_apply_style_fills_only_unset_values():
    b = B.new_brief()
    B.set_value(b, "size", "16x16")
    out = B.apply_style(b, {"size": [64, 64], "palette": ["#000000", "#ffffff"], "ppu": 32})
    assert out["general"]["size"] == [16, 16]  # the brief wins
    assert out["general"]["palette"] == "#000000,#ffffff" and out["general"]["ppu"] == 32


def test_ask_lists_required_first_with_options_and_defaults():
    text = B.render_ask(B.new_brief())
    lines = text.splitlines()
    assert lines[0].startswith("description (required)")
    assert any("options: lineless | single_color | selective" in ln and "default: selective" in ln for ln in lines)
    assert B.render_ask(B.new_brief(), required_only=True).count("\n") == 2
    full = B.new_brief()
    for k, v in (("description", "orc"), ("size", "32x32"), ("palette", "pico8")):
        B.set_value(full, k, v)
    assert "description" not in B.render_ask(full)


def test_image_prompt_composes_the_brief():
    b = B.new_brief()
    for k, v in (("description", "cute wizard"), ("camera", "side"), ("dir", "east"), ("outline", "selective"),
                 ("detail", "high"), ("size", "32x32"), ("palette", "sweetie16")):
        B.set_value(b, k, v)
    p = B.image_prompt(b)
    for part in ("cute wizard", "side view", "facing right", "selective outline", "highly detailed",
                 "limited palette of 16 colors", "32x32", "solid plain flat background", "no anti-aliasing"):
        assert part in p
    with pytest.raises(B.BriefError, match="description"):
        B.image_prompt(B.new_brief())


def test_interactive_fill_accepts_defaults_and_reprompts_required():
    answers = iter(["", "orc", "garbage", "24x24", "pico8"] + [""] * 30)
    out = B.fill_interactive(B.new_brief(), ask=lambda prompt: next(answers), say=lambda *_: None)
    assert out["description"] == "orc" and out["general"]["size"] == [24, 24]
    assert out["guidance"]["outline"] == "selective"  # Enter took the default
    assert out["init_image"]["use"] is False


def test_cli_brief_flow_and_exit_codes(tmp_path, capsys):
    f = str(tmp_path / "brief.json")
    assert main(["brief", "init", "--file", f]) == 0
    assert main(["brief", "init", "--file", f]) == 2  # refuses to overwrite
    assert main(["brief", "check", "--file", f]) == 1  # required fields unset
    assert main(["brief", "set", "--file", f, "description=fireball", "size=16x16", "palette=gameboy"]) == 0
    assert main(["brief", "check", "--file", f]) == 0
    capsys.readouterr()
    assert main(["brief", "show", "--file", f]) == 0
    assert "description: fireball" in capsys.readouterr().out
    assert main(["brief", "prompt", "--file", f]) == 0
    assert "pixel art sprite of fireball" in capsys.readouterr().out
    assert main(["brief", "set", "--file", f, "outline=nope"]) == 2


def test_anim_new_takes_its_settings_from_the_brief(tmp_path, capsys):
    f = str(tmp_path / "brief.json")
    main(["brief", "init", "--file", f])
    main(["brief", "set", "--file", f, "description=slime", "size=16x16", "palette=sweetie16",
          "type=attack", "style=snappy", "playback=once", "ppu=16"])
    capsys.readouterr()
    out = tmp_path / "anim"
    assert main(["anim", "new", "hit", "--brief", f, "--master", str(SLIME / "master.pgrid"), "--out", str(out)]) == 0
    spec = json.loads((out / "spec.json").read_text())
    assert spec["style"] == "snappy" and spec["loop"] is False
    assert [x["id"] for x in spec["frames"] if x["kind"] == "key"] == ["f0", "f1", "f2", "f3", "f4"]
    assert len(spec["frames"]) >= 12 and any(x["kind"] == "inbetween" for x in spec["frames"])
    # an explicit flag beats the brief
    out2 = tmp_path / "anim2"
    main(["anim", "new", "hit", "--brief", f, "--style", "smooth", "--master", str(SLIME / "master.pgrid"), "--out", str(out2)])
    assert json.loads((out2 / "spec.json").read_text())["style"] == "smooth"


def test_clean_uses_palette_size_and_background_from_the_brief(tmp_path, slime_master):
    from conftest import dirty_image
    from PIL import Image

    img = dirty_image(slime_master)
    bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
    bg.alpha_composite(img)
    bg.save(tmp_path / "ai.png")
    f = str(tmp_path / "brief.json")
    main(["brief", "init", "--file", f])
    main(["brief", "set", "--file", f, "description=slime", "size=16x16", "palette=extract:5", "remove_bg=yes"])
    out = tmp_path / "s.pgrid"
    assert main(["clean", str(tmp_path / "ai.png"), "-o", str(out), "--brief", f]) == 0
    from pixelsmith.grid import load_grid

    g = load_grid(str(out))
    assert (g.width, g.height) == (16, 16) and len(g.palette) == 5
    assert (g.data < 0).sum() == (slime_master.data < 0).sum()  # background was removed


def test_brief_fps_sets_constant_timing_disables_ease_and_uniform_and_prints_note(tmp_path, capsys):
    f = str(tmp_path / "brief.json")
    main(["brief", "init", "--file", f])
    main(["brief", "set", "--file", f, "description=slime", "size=16x16", "palette=sweetie16",
          "type=idle", "style=smooth", "fps=10"])
    capsys.readouterr()
    out = tmp_path / "anim_fps"
    assert main(["anim", "new", "idle_fps", "--brief", f, "--master", str(SLIME / "master.pgrid"), "--out", str(out)]) == 0
    note = capsys.readouterr().out
    assert "10 fps" in note and "no-ease" in note and "uniform-timing" in note
    spec = json.loads((out / "spec.json").read_text(encoding="utf-8"))
    assert all(fr["duration_ms"] == 100 for fr in spec["frames"])
    assert spec["checks"].get("uniform_check") == 0 and spec["checks"].get("ease_check") == 0

    # Fill a genuinely REVERSING 12-frame cycle (4 keys + 8 in-betweens) at constant 100ms -> must pass smooth --strict!
    rel_shifts = [(0, -1), (0, -2), (0, -3), (0, -1), (0, -2), (1, -2), (0, 1), (0, 2), (0, 3), (0, 1), (0, 2)]
    spec["anchor"] = "none"
    (out / "spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
    for fr, (dx, dy) in zip(spec["frames"][1:], rel_shifts):
        (out / fr["patch"]).write_text(f"shift {dx},{dy}\n", encoding="utf-8")
    assert main(["anim", "lint", str(out / "spec.json"), "--strict"]) == 0


def test_brief_top_down_camera_and_style_file_ppu(tmp_path):
    proj = tmp_path / "proj"
    assert main(["init", str(proj), "--palette", "sweetie16", "--size", "32x32", "--ppu", "24"]) == 0
    f = str(tmp_path / "brief.json")
    main(["brief", "init", "--file", f])
    main(["brief", "set", "--file", f, "description=mage", "camera=top-down", "type=walk", "style=limited"])
    out = tmp_path / "walk_td"
    assert main(["anim", "new", "walk_td", "--brief", f, "--style-file", str(proj),
                 "--master", str(SLIME / "master.pgrid"), "--out", str(out)]) == 0
    spec = json.loads((out / "spec.json").read_text(encoding="utf-8"))
    assert spec["anchor"] == "none"
    assert spec["ppu"] == 24


def test_clean_uses_init_image_advanced_colors_and_no_remove_bg_override(tmp_path, slime_master, capsys):
    from conftest import dirty_image
    from PIL import Image
    from pixelsmith.grid import load_grid

    # Negative: clean without IMAGE or brief init_image fails with exit 2
    assert main(["clean", "-o", str(tmp_path / "x.pgrid")]) == 2
    capsys.readouterr()

    img = dirty_image(slime_master)
    bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
    bg.alpha_composite(img)
    ai_path = tmp_path / "ai.png"
    bg.save(ai_path)

    f = str(tmp_path / "brief.json")
    main(["brief", "init", "--file", f])
    main(["brief", "set", "--file", f, "description=slime", "size=16x16", "colors=5", "remove_bg=yes", f"init={ai_path}"])
    capsys.readouterr()
    assert main(["brief", "show", "--file", f]) == 0
    assert "advanced: colors=5" in capsys.readouterr().out

    # Clean omitting positional IMAGE (taken from init_image.path), overriding remove_bg=yes with --no-remove-bg
    out = tmp_path / "kept_bg.pgrid"
    assert main(["clean", "-o", str(out), "--brief", f, "--no-remove-bg"]) == 0
    g = load_grid(str(out))
    assert (g.width, g.height) == (16, 16) and len(g.palette) == 5
    assert (g.data >= 0).all()  # --no-remove-bg beat brief's remove_background=True!

    # Negative: nonexistent init_image.path exits 2 naming the missing file
    main(["brief", "set", "--file", f, "init=missing_ref.png"])
    capsys.readouterr()
    assert main(["clean", "-o", str(tmp_path / "y.pgrid"), "--brief", f]) == 2
    assert "missing_ref.png" in capsys.readouterr().err

