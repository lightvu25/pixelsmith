"""Wave 6 (WP6.3) positive & negative tests for Specialized Game-Art Workflows (B27-B30)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from pixelsmith.cli import main as cli_main
from pixelsmith.game_workflows import check_background, check_tileset, check_ui_sprite, check_vfx
from pixelsmith.grid import Grid
from pixelsmith.qa import QA_REPORT_SCHEMA

PAL = [
    (26, 28, 44),    # 0 dark navy
    (51, 60, 87),    # 1 slate dark
    (86, 108, 134),  # 2 slate mid
    (148, 176, 194), # 3 pale blue-gray
    (244, 244, 244), # 4 bright white
    (255, 205, 117), # 5 warm gold
    (239, 125, 87),  # 6 orange
    (56, 183, 100),  # 7 grass green
    (37, 113, 121),  # 8 deep teal
    (115, 239, 247), # 9 bright cyan
]


def test_tileset_workflow_positive_and_negative(tmp_path: Path, capsys):
    """B27: Seamless 16x16 tile passes; indivisible canvas and harsh seam mismatch fail."""
    # Positive: clean seamless 16x16 grass tile
    good = np.full((16, 16), 7, dtype=np.int16)
    good[4:12, 4:12] = 8
    g_good = Grid(good, PAL)
    rep = check_tileset(g_good, tile_size=(16, 16), seamless=True)
    assert rep["schema"] == QA_REPORT_SCHEMA
    assert rep["summary"]["tier1_state"] == "PASS"
    assert rep["summary"]["tier2_state"] == "PASS"
    assert rep["summary"]["tier4_artistic"] == "PENDING_HUMAN_REVIEW"

    # Negative 1: Indivisible grid (15x16 for 16x16 tile)
    g_bad_dim = Grid(np.full((16, 15), 7, dtype=np.int16), PAL)
    rep_dim = check_tileset(g_bad_dim, tile_size=(16, 16))
    assert rep_dim["summary"]["tier1_state"] == "FAIL"
    assert any(f["code"] == "tile-grid-indivisible" for f in rep_dim["tier1_invariants"])

    # Negative 2: Harsh horizontal seam discontinuity (dark navy left col vs bright white right col)
    bad_seam = np.full((16, 16), 7, dtype=np.int16)
    bad_seam[:, 0] = 0
    bad_seam[:, 15] = 4
    p_seam = tmp_path / "bad_tile.pgrid"
    Grid(bad_seam, PAL).save(str(p_seam))
    rc = cli_main(["tile", "check", str(p_seam), "--tile-size", "16x16", "--json"])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert any(f["code"] == "tile-seam-mismatch" for f in out["tier2_contracts"])


def test_ui_workflow_positive_and_negative(tmp_path: Path, capsys):
    """B28: Clean 9-slice button + hover state pass; smeared stretch strip, low contrast, and size drift fail."""
    # Positive: 16x12 9-slice button (L=3, R=3, T=3, B=3) with dark border + bright center
    btn = np.full((12, 16), 4, dtype=np.int16)
    btn[0, :] = 0
    btn[-1, :] = 0
    btn[:, 0] = 0
    btn[:, -1] = 0
    btn[1, 1:-1] = 3
    btn[-2, 1:-1] = 1
    btn[2:-2, 1] = 3
    btn[2:-2, -2] = 1
    g_btn = Grid(btn, PAL)

    hover = btn.copy()
    hover[2:-2, 2:-2] = 5  # warm gold highlight still in PAL
    g_hover = Grid(hover, PAL)

    p_btn = tmp_path / "btn.pgrid"
    p_hov = tmp_path / "btn_hover.pgrid"
    g_btn.save(str(p_btn))
    g_hover.save(str(p_hov))

    rc = cli_main(["ui", "check", str(p_btn), "--nine-slice", "3,3,3,3", "--state", str(p_hov), "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["summary"]["tier1_state"] == "PASS"
    assert out["summary"]["tier2_state"] == "PASS"
    assert out["metrics"]["contrast_ratio"] >= 3.0

    # Negative 1: Corrupt 9-slice stretch strip (non-uniform top stretch region)
    bad_btn = btn.copy()
    bad_btn[1, 6] = 6  # diagonal/notch decoration inside horizontal stretch strip!
    rep_corrupt = check_ui_sprite(Grid(bad_btn, PAL), nine_slice=(3, 3, 3, 3))
    assert any(f["code"] == "ui-nine-slice-stretch-corrupt" for f in rep_corrupt["tier2_contracts"])

    # Negative 2: Low contrast (only dark slate 0 & 1)
    low_c = np.full((12, 16), 1, dtype=np.int16)
    low_c[0, :] = 0
    rep_lc = check_ui_sprite(Grid(low_c, PAL))
    assert any(f["code"] == "ui-contrast-insufficient" for f in rep_lc["tier2_contracts"])

    # Negative 3: State dimension mismatch
    g_wrong = Grid(np.full((10, 16), 4, dtype=np.int16), PAL)
    rep_dim = check_ui_sprite(g_btn, state_grids=[("pressed", g_wrong)])
    assert any(f["code"] == "ui-state-dimension-mismatch" for f in rep_dim["tier1_invariants"])


def test_background_workflow_positive_and_negative(tmp_path: Path, capsys):
    """B30: Separated seamless parallax planes pass; muddy planes and broken horizontal seam fail."""
    # Positive: Pale sky BG (color 3) -> mid teal MG (color 8) -> dark navy FG silhouette (color 0)
    bg = Grid(np.full((16, 32), 3, dtype=np.int16), PAL)
    mg = Grid(np.full((16, 32), 8, dtype=np.int16), PAL)
    fg = Grid(np.full((16, 32), 0, dtype=np.int16), PAL)

    p_bg, p_mg, p_fg = tmp_path / "bg.pgrid", tmp_path / "mg.pgrid", tmp_path / "fg.pgrid"
    bg.save(str(p_bg))
    mg.save(str(p_mg))
    fg.save(str(p_fg))

    rc = cli_main(["bg", "check", str(p_bg), str(p_mg), str(p_fg), "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["summary"]["tier1_state"] == "PASS"
    assert out["summary"]["tier2_state"] == "PASS"
    assert out["metrics"]["min_plane_separation"] >= 6.0

    # Negative 1: Muddy planes (identical BG and MG colors -> separation 0.0)
    rep_muddy = check_background([("bg", bg), ("mg", bg)])
    assert any(f["code"] == "bg-depth-separation-weak" for f in rep_muddy["tier2_contracts"])

    # Negative 2: Broken horizontal seam (dark left edge vs bright white right edge)
    seam_arr = np.full((16, 32), 8, dtype=np.int16)
    seam_arr[:, 0] = 0
    seam_arr[:, -1] = 4
    rep_seam = check_background([("mg", Grid(seam_arr, PAL))], seamless_x=True)
    assert any(f["code"] == "bg-horizontal-seam" for f in rep_seam["tier2_contracts"])


def test_vfx_workflow_positive_and_negative(tmp_path: Path, capsys):
    """B29: One-shot emissive burst with clean dissipation passes; looping/dim/non-dissipating VFX fail."""
    vdir = tmp_path / "spark_burst"
    vdir.mkdir()
    # Frame 0: small core
    f0 = np.full((16, 16), -1, dtype=np.int16)
    f0[6:10, 6:10] = 9  # bright cyan
    f0[7:9, 7:9] = 4    # white hot core
    # Frame 1: peak burst (warm orange falloff + cyan + white core)
    f1 = np.full((16, 16), -1, dtype=np.int16)
    f1[3:13, 3:13] = 6  # orange falloff
    f1[5:11, 5:11] = 5  # gold
    f1[6:10, 6:10] = 4  # white core
    # Frame 2: dissipated tiny wisps
    f2 = np.full((16, 16), -1, dtype=np.int16)
    f2[4:6, 4:6] = 6
    f2[10:12, 10:12] = 6

    Grid(f0, PAL).save(str(vdir / "master.pgrid"))
    # Create patches for f1 and f2 by simple set/rect commands
    (vdir / "f1.patch").write_text("fill 3,3,10,10 6\nfill 5,5,6,6 5\nfill 6,6,4,4 4\n", encoding="utf-8")
    (vdir / "f2.patch").write_text("fill 0,0,16,16 .\nfill 4,4,2,2 6\nfill 10,10,2,2 6\n", encoding="utf-8")
    spec = {
        "name": "spark_burst",
        "master": "master.pgrid",
        "loop": False,
        "frames": [
            {"id": "f0", "kind": "key", "duration_ms": 60, "base": "master"},
            {"id": "f1", "kind": "key", "duration_ms": 80, "base": "f0", "patch": "f1.patch"},
            {"id": "f2", "kind": "key", "duration_ms": 80, "base": "f1", "patch": "f2.patch"},
        ],
    }
    spec_p = vdir / "spec.json"
    spec_p.write_text(json.dumps(spec, indent=2), encoding="utf-8")

    rc = cli_main(["vfx", "check", str(spec_p), "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["summary"]["tier1_state"] == "PASS"
    assert out["summary"]["tier2_state"] == "PASS"
    assert out["metrics"]["peak_luma_lab"] >= 72.0
    assert out["metrics"]["final_area_px"] < out["metrics"]["peak_area_px"]

    # Negative: loop=True AND no dissipation (f2 stays full peak size)
    bad_spec = dict(spec)
    bad_spec["loop"] = True
    bad_spec["frames"] = [
        {"id": "f0", "kind": "key", "duration_ms": 60, "base": "master"},
        {"id": "f1", "kind": "key", "duration_ms": 80, "base": "f0", "patch": "f1.patch"},
        {"id": "f2", "kind": "key", "duration_ms": 80, "base": "f1"},
    ]
    bad_p = vdir / "bad_spec.json"
    bad_p.write_text(json.dumps(bad_spec, indent=2), encoding="utf-8")
    rep_bad = check_vfx(bad_p, oneshot=True)
    codes = {f["code"] for f in rep_bad["tier2_contracts"]}
    assert "vfx-oneshot-loop-flag" in codes
    assert "vfx-dissipation-missing" in codes

    # Negative: dim dark-navy-only VFX fails emissive hierarchy
    dim_p = tmp_path / "dim_vfx.pgrid"
    Grid(np.full((16, 16), 0, dtype=np.int16), PAL).save(str(dim_p))
    rep_dim = check_vfx(dim_p)
    assert any(f["code"] == "vfx-emissive-hierarchy" for f in rep_dim["tier2_contracts"])


def test_specialized_workflows_never_collapse_indeterminate_to_pass(tmp_path: Path):
    """R0.1: Missing contracts produce INDETERMINATE tier2_state (never collapsed to PASS)."""
    # 1. UI sprite without --nine-slice but passing contrast -> tier2_state MUST be INDETERMINATE
    btn = np.full((12, 16), 4, dtype=np.int16)
    btn[0, :] = 0
    rep_ui = check_ui_sprite(Grid(btn, PAL), nine_slice=None)
    assert rep_ui["summary"]["tier1_state"] == "PASS"
    assert rep_ui["summary"]["tier2_state"] == "INDETERMINATE"
    assert rep_ui["summary"]["indeterminate_count"] >= 1
    assert rep_ui["subject"] == "ui.pgrid"
    assert isinstance(rep_ui["findings"], list)

    # 2. Single-layer seamless background -> depth separation INDETERMINATE (not PASS)
    bg_only = Grid(np.full((16, 32), 3, dtype=np.int16), PAL)
    rep_bg = check_background([("bg", bg_only)], seamless_x=True)
    assert rep_bg["summary"]["tier2_state"] == "INDETERMINATE"
    assert any(x["check"] == "bg-depth-separation-weak" for x in rep_bg["indeterminate_checks"])

    # 3. Static bright VFX .pgrid -> dissipation INDETERMINATE (not PASS)
    bright_vfx = np.full((16, 16), -1, dtype=np.int16)
    bright_vfx[4:12, 4:12] = 6  # orange
    bright_vfx[6:10, 6:10] = 4  # bright white core
    p_vfx = tmp_path / "static_vfx.pgrid"
    Grid(bright_vfx, PAL).save(str(p_vfx))
    rep_vfx = check_vfx(p_vfx, oneshot=True)
    assert rep_vfx["summary"]["tier2_state"] == "INDETERMINATE"
    assert any(x["check"] == "vfx-dissipation-missing" for x in rep_vfx["indeterminate_checks"])

