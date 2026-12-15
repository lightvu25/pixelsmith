"""Tests for Task 7: Built-in pixelsmith showcase builder and Frame-0 viewport verifier."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from pixelsmith.anatomy import SpecError
from pixelsmith.cli import main as cli_main
from pixelsmith.grid import Grid
from pixelsmith.palette import load_palette
from pixelsmith.showcase import build_showcase, verify_showcase_gif


def _make_clip(ws: Path, clip_dir: Path, name: str, color_idx: int = 3) -> Path:
    clip_dir.mkdir(parents=True, exist_ok=True)
    pal = load_palette("sweetie16")
    c = np.full((32, 32), -1, dtype=np.int16)
    c[8:26, 10:22] = 0
    c[9:25, 11:21] = color_idx
    c[11:22, 13:19] = 12
    Grid(c, pal).save(str(clip_dir / "master.pgrid"))
    (clip_dir / "f1.patch").write_text("shift 1,0\n", encoding="utf-8")
    sp = clip_dir / "spec.json"
    sp.write_text(
        json.dumps(
            {
                "name": name,
                "master": "master.pgrid",
                "loop": True,
                "style": "limited",
                "frames": [
                    {"id": "f0", "base": "master", "duration_ms": 110, "kind": "key", "events": []},
                    {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 130, "kind": "key", "events": []},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return sp


def test_build_showcase_custom_name_hero_frame0_and_normal_side_by_side(tmp_path: Path):
    ws = tmp_path / "ws_show"
    ws.mkdir()
    (ws / ".git").mkdir()
    sp_idle = _make_clip(ws, ws / "anims" / "idle", "stalker_idle", color_idx=3)
    sp_atk = _make_clip(ws, ws / "anims" / "attack", "stalker_attack", color_idx=5)

    out_dir = ws / "exports"
    rep1 = build_showcase(
        [sp_idle, sp_atk],
        out_dir,
        name="stalker_normal_showcase",
        title="ABYSSAL STALKER",
        scale=3,
        normal_side_by_side=True,
        workspace_root=ws,
    )
    gif_p = out_dir / "stalker_normal_showcase.gif"
    contact_p = out_dir / "stalker_normal_showcase_contact.png"
    assert gif_p.is_file() and contact_p.is_file()
    assert rep1["total_frames"] == 4
    assert rep1["normal_side_by_side"] is True

    vrep = verify_showcase_gif(gif_p, bg_rgb=tuple(rep1["bg_rgb"]))
    assert vrep["passed"] is True, f"hero Frame 0 failed verify: {vrep}"
    # Also passes without explicit bg_rgb (perimeter detection)
    vrep_auto = verify_showcase_gif(gif_p)
    assert vrep_auto["passed"] is True, f"auto bg_rgb verify failed: {vrep_auto}"

    # Deterministic across repeated runs
    b1 = gif_p.read_bytes()
    build_showcase(
        [sp_idle, sp_atk],
        out_dir,
        name="stalker_normal_showcase",
        title="ABYSSAL STALKER",
        scale=3,
        normal_side_by_side=True,
        workspace_root=ws,
    )
    assert gif_p.read_bytes() == b1

    # CLI roundtrip with --verify and --json
    out_cli = ws / "exports_cli"
    rc = cli_main([
        "showcase",
        str(sp_idle),
        str(sp_atk),
        "-o", str(out_cli),
        "--name", "cli_reel",
        "--scale", "3",
        "--normal-side-by-side",
        "--verify",
        "--workspace-root", str(ws),
        "--json",
    ])
    assert rc == 0
    assert (out_cli / "cli_reel.gif").is_file()


def test_verify_showcase_gif_distinct_hud_border_title_card_fails_and_1bit_hero_passes(tmp_path: Path):
    # Negative 1: Empty dark Frame 0
    blank_gif = tmp_path / "blank.gif"
    f_blank = Image.fromarray(np.full((240, 240, 3), (20, 20, 30), dtype=np.uint8), mode="RGB")
    f_body = np.full((240, 240, 3), (20, 20, 30), dtype=np.uint8)
    f_body[70:180, 80:160] = (140, 210, 240)
    f_blank.save(blank_gif, save_all=True, append_images=[Image.fromarray(f_body, "RGB")], duration=100, loop=0)
    v_blank = verify_showcase_gif(blank_gif)
    assert v_blank["passed"] is False and v_blank["code"] == "showcase-frame0-blank"

    # Negative 2 (Review Focus #3): Distinct outer HUD border [16,15,24] + central viewport [24,23,35] + thin title text
    # reproducing abyssal_stalker_showcase.gif f00!
    title_gif = tmp_path / "title_card.gif"
    tc = np.full((240, 240, 3), (16, 15, 24), dtype=np.uint8)
    tc[26:214, 10:230] = (24, 23, 35)  # distinct inner viewport panel
    # Thin horizontal cyan rule lines + sparse 1px-stroke title letters (solid_ratio < 0.45)
    tc[106, 44:196] = (90, 200, 220)
    tc[140, 44:196] = (90, 200, 220)
    for lx in range(60, 180, 10):
        tc[114:132, lx] = (230, 230, 210)
        tc[114, lx : lx + 6] = (230, 230, 210)
        tc[131, lx : lx + 6] = (230, 230, 210)
    # Frame 1 has an actual solid character silhouette
    hero_f1 = np.full((240, 240, 3), (16, 15, 24), dtype=np.uint8)
    hero_f1[26:214, 10:230] = (24, 23, 35)
    hero_f1[64:186, 74:166] = (180, 90, 120)
    Image.fromarray(tc, "RGB").save(
        title_gif, save_all=True, append_images=[Image.fromarray(hero_f1, "RGB")], duration=100, loop=0
    )
    v_title = verify_showcase_gif(title_gif)
    assert v_title["passed"] is False and v_title["code"] == "showcase-frame0-blank", (
        f"title card with distinct outer HUD border MUST fail showcase-frame0-blank, got: {v_title}"
    )

    # Positive: Solid filled 2-color (1bit) hero sprite on Frame 0 MUST PASS!
    onebit_gif = tmp_path / "onebit_hero.gif"
    ob = np.full((240, 240, 3), (16, 16, 20), dtype=np.uint8)
    ob[68:176, 84:156] = (240, 240, 236)  # single solid foreground color (2 total colors!)
    Image.fromarray(ob, "RGB").save(onebit_gif, save_all=True, append_images=[Image.fromarray(ob, "RGB")], duration=100, loop=0)
    v_ob = verify_showcase_gif(onebit_gif)
    assert v_ob["passed"] is True, f"2-color 1bit hero sprite falsely rejected: {v_ob}"


def test_showcase_rejects_symlink_or_workspace_escape(tmp_path: Path):
    ws = tmp_path / "ws_sec"
    ws.mkdir()
    (ws / ".git").mkdir()
    sp = _make_clip(ws, ws / "anims" / "idle", "hero_idle")

    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(SpecError) as ei:
        build_showcase([sp], outside / "exports", workspace_root=ws)
    assert ei.value.code == "path-escapes-trusted-root"

    bad_clip = _make_clip(outside, outside / "evil_clip", "evil")
    with pytest.raises(SpecError) as ei2:
        build_showcase([bad_clip], ws / "exports", workspace_root=ws)
    assert ei2.value.code == "path-escapes-trusted-root"

    link_sp = ws / "link_spec.json"
    try:
        os.symlink(str(sp), str(link_sp))
    except OSError:
        return
    with pytest.raises(SpecError) as ei3:
        build_showcase([link_sp], ws / "exports", workspace_root=ws)
    assert ei3.value.code == "path-escapes-trusted-root"


def test_showcase_preserves_existing_sibling_files_in_shared_out_dir(tmp_path: Path):
    ws = tmp_path / "ws_shared"
    ws.mkdir()
    (ws / ".git").mkdir()
    sp = _make_clip(ws, ws / "anims" / "idle", "hero_idle")
    exp = ws / "exports"
    exp.mkdir()
    sentinel = exp / "idle.gif"
    sentinel.write_bytes(b"GIF89a-sentinel")

    build_showcase([sp], exp, name="hero_showcase", scale=2, workspace_root=ws)
    build_showcase([sp], exp, name="hero_normal_showcase", scale=2, normal_side_by_side=True, workspace_root=ws)

    assert sentinel.is_file() and sentinel.read_bytes() == b"GIF89a-sentinel"
    assert (exp / "hero_showcase.gif").is_file()
    assert (exp / "hero_showcase_contact.png").is_file()
    assert (exp / "hero_normal_showcase.gif").is_file()
    assert (exp / "hero_normal_showcase_contact.png").is_file()


def test_verify_showcase_gif_handles_corrupt_gif_cleanly(tmp_path: Path):
    corrupt = tmp_path / "corrupt_showcase.gif"
    corrupt.write_bytes(b"NOT_A_VALID_GIF_HEADER_TRUNCATED")
    res = verify_showcase_gif(corrupt)
    assert res["passed"] is False
    assert res["code"] == "corrupt-showcase-gif"


def test_showcase_rejects_windows_reserved_name_and_small_16px_hud_stays_clear(tmp_path: Path):
    ws = tmp_path / "ws_small_res"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")
    c = np.full((16, 16), -1, dtype=np.int16)
    c[2:14, 3:13] = 4
    c[4:12, 5:11] = 12
    cdir = ws / "anims" / "idle"
    cdir.mkdir(parents=True)
    Grid(c, pal).save(str(cdir / "master.pgrid"))
    (cdir / "f1.patch").write_text("shift 1,0\n", encoding="utf-8")
    sp = cdir / "spec.json"
    sp.write_text(json.dumps({
        "name": "tiny_idle",
        "master": "master.pgrid",
        "loop": True,
        "style": "limited",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100, "kind": "key", "events": []},
        ],
    }), encoding="utf-8")

    with pytest.raises(SpecError) as ei:
        build_showcase([sp], ws / "exports", name="CON", workspace_root=ws)
    assert ei.value.code == "invalid-relative-path"

    rep = build_showcase([cdir], ws / "exports", name="tiny_showcase", scale=3, workspace_root=ws)
    assert rep["size"][1] >= 120, "16x16 @ 3x showcase canvas must keep 18%..82% band strictly HUD-free"
    vrep = verify_showcase_gif(ws / "exports" / "tiny_showcase.gif")
    assert vrep["passed"] is True, f"small 16x16 showcase failed verify: {vrep}"
