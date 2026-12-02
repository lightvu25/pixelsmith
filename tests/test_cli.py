import json

import pytest

from conftest import SLIME, dirty_image
from pixelsmith.cli import main


def test_full_workflow(tmp_path, slime_master, capsys):
    proj = tmp_path / "proj"
    assert main(["init", str(proj), "--palette", "sweetie16", "--size", "16x16"]) == 0
    assert json.loads((proj / "style.json").read_text())["ppu"] == 16

    dirty = tmp_path / "dirty.png"
    dirty_image(slime_master).save(dirty)
    sprite = proj / "sprites" / "slime.pgrid"
    assert main(["clean", str(dirty), "-o", str(sprite), "--style", str(proj), "--preview", str(proj / "p.png")]) == 0
    assert sprite.exists() and (proj / "p.png").exists()

    assert main(["lint", str(sprite), "--ignore", "orphan-pixels", "--ignore", "unused-palette", "--strict"]) == 0
    assert main(["show", str(sprite), "--region", "0,0,8,8"]) == 0

    anim = proj / "anims" / "idle"
    assert main(["anim", "new", "idle", "--template", "idle", "--master", str(sprite), "--out", str(anim)]) == 0
    # Stubs are unfilled, so a strict build must fail with warnings...
    assert main(["anim", "build", str(anim / "spec.json"), "--strict"]) == 1
    out = capsys.readouterr().out
    assert "unfilled-patch" in out
    # ...and a non-strict build still succeeds and writes outputs.
    assert main(["anim", "build", str(anim / "spec.json")]) == 0
    assert (anim / "out" / "idle.gif").exists()


def test_example_builds_clean_in_strict_mode(tmp_path):
    assert main(["anim", "build", str(SLIME / "anims" / "idle" / "spec.json"), "-o", str(tmp_path), "--strict"]) == 0


def test_keys_only_sketch_pass_succeeds_on_smooth_example_and_catches_broken_keys(tmp_path):
    # C5 positive: clean smooth idle passes --keys-only --strict
    assert main(["anim", "build", str(SLIME / "anims" / "idle" / "spec.json"), "-o", str(tmp_path / "k"), "--keys-only", "--strict"]) == 0
    # Negative: unfilled key stub or baseline-moved key pose still fails --keys-only --strict
    anim = tmp_path / "unfilled"
    assert main(["anim", "new", "u", "--template", "idle", "--style", "smooth", "--master", str(SLIME / "master.pgrid"), "--out", str(anim)]) == 0
    assert main(["anim", "build", str(anim / "spec.json"), "--keys-only", "--strict"]) == 1


def test_errors_exit_2_with_message(tmp_path, capsys):
    assert main(["lint", str(tmp_path / "missing.pgrid")]) == 2
    assert "error:" in capsys.readouterr().err


def test_bad_patch_surfaces_actionable_error(tmp_path, slime_master, capsys):
    patch = tmp_path / "bad.patch"
    patch.write_text("move 0,0,99,99 by 1,1\n")
    assert main(["patch", str(SLIME / "master.pgrid"), str(patch), "-o", str(tmp_path / "o.pgrid")]) == 2
    err = capsys.readouterr().err
    assert "line 1" in err and "outside" in err


def test_diff_reports_changes(tmp_path, capsys):
    f0 = SLIME / "master.pgrid"
    patch = tmp_path / "p.patch"
    patch.write_text("set 7,7 4\n")
    out = tmp_path / "b.pgrid"
    assert main(["patch", str(f0), str(patch), "-o", str(out)]) == 0
    capsys.readouterr()
    assert main(["diff", str(f0), str(out), "-o", str(tmp_path / "d.png")]) == 0
    assert "1 px changed" in capsys.readouterr().out
    assert main(["diff", str(f0), str(f0)]) == 0
    assert "identical" in capsys.readouterr().out


def test_palette_commands(tmp_path, slime_master, capsys):
    assert main(["palette", "list"]) == 0
    assert "sweetie16" in capsys.readouterr().out
    img = tmp_path / "s.png"
    slime_master.to_image(4).save(img)
    assert main(["palette", "extract", str(img), "-n", "5"]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 5


def test_undetectable_grid_message(tmp_path, capsys):
    import numpy as np
    from PIL import Image

    rng = np.random.default_rng(1)
    arr = rng.integers(0, 255, (64, 64, 4), dtype=np.uint8)
    arr[..., 3] = 255
    Image.fromarray(arr, "RGBA").save(tmp_path / "n.png")
    assert main(["clean", str(tmp_path / "n.png"), "-o", str(tmp_path / "o.pgrid"), "--palette", "pico8"]) == 2
    assert "--size" in capsys.readouterr().err


def test_lint_frames_command(tmp_path, capsys):
    from pixelsmith.anim import load_spec, resolve_frames

    spec = load_spec(str(SLIME / "anims" / "idle" / "spec.json"))
    for i, f in enumerate(resolve_frames(spec)):
        f.grid.to_image(1).save(tmp_path / f"f{i}.png")
    assert main(["anim", "lint-frames", str(tmp_path), "--strict"]) == 0
    assert "colors: 5 distinct" in capsys.readouterr().out


def test_lint_frames_supports_style_and_timings_and_gif(tmp_path, capsys):
    from pixelsmith.anim import build

    # Build idle_choppy so we have both frames/*.png + sidecar slime_idle_choppy.json AND 1x gif
    out = tmp_path / "choppy_out"
    build(str(SLIME / "anims" / "idle_choppy" / "spec.json"), str(out), scale=1)
    # Without --style (unstyled backward compat): 0 warnings
    assert main(["anim", "lint-frames", str(out / "frames"), "--strict"]) == 0
    capsys.readouterr()
    # Negative (C12 fixed): with --style smooth, auto-reads sidecar JSON timings and flags too-few-frames + no-ease!
    assert main(["anim", "lint-frames", str(out / "frames"), "--style", "smooth", "--strict"]) == 1
    out_txt = capsys.readouterr().out
    assert "too-few-frames" in out_txt and "no-ease" in out_txt
    # Also works directly on a 1x .gif file!
    assert main(["anim", "lint-frames", str(out / "slime_idle_choppy.gif"), "--style", "smooth", "--strict"]) == 1
    assert "no-ease" in capsys.readouterr().out

