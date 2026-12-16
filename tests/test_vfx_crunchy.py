"""Tests for Task 5: High-impact combat VFX primitives (vfx_smear_fan, vfx_speed_lines, styles)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import PatchError, save_parts_grid
from pixelsmith.anim import load_spec, resolve_frames_with_motion_context, resolve_frames_with_trace
from pixelsmith.grid import Grid
from pixelsmith.layers import save_segments_grid
from pixelsmith.palette import load_palette
from pixelsmith.provenance import LINEAGE_VFX_SMEAR
from pixelsmith.vfx_ops import (
    VFX_CMD_NAMES,
    VFX_PRIMITIVES,
    parse_vfx_command,
    render_dust_puff,
    render_impact_burst,
    render_smear_arc,
    render_smear_fan,
    render_speed_lines,
)


def test_vfx_smear_fan_styles_area_palette_lock_and_determinism():
    assert "smear_fan" in VFX_PRIMITIVES
    assert "speed_lines" in VFX_PRIMITIVES
    assert "vfx_smear_fan" in VFX_CMD_NAMES
    assert "vfx_speed_lines" in VFX_CMD_NAMES

    cols = (12, 10, 9)
    a_solid = render_smear_fan(
        64, 64, center=(26.0, 34.0), r_in=8.0, r_out=26.0, angle0_deg=-115.0, angle1_deg=25.0,
        colors=cols, style="solid",
    )
    a_serr1 = render_smear_fan(
        64, 64, center=(26.0, 34.0), r_in=8.0, r_out=26.0, angle0_deg=-115.0, angle1_deg=25.0,
        colors=cols, style="serrated", serration=5,
    )
    a_serr2 = render_smear_fan(
        64, 64, center=(26.0, 34.0), r_in=8.0, r_out=26.0, angle0_deg=-115.0, angle1_deg=25.0,
        colors=cols, style="serrated", serration=5,
    )
    a_strk = render_smear_fan(
        64, 64, center=(26.0, 34.0), r_in=8.0, r_out=26.0, angle0_deg=-115.0, angle1_deg=25.0,
        colors=cols, style="streaked",
    )

    # Deterministic & big bold area
    assert np.array_equal(a_serr1, a_serr2)
    assert int((a_solid >= 0).sum()) >= 200
    assert int((a_serr1 >= 0).sum()) >= 150
    assert int((a_strk >= 0).sum()) >= 100
    # Serrated and streaked actually differentiate from solid
    assert not np.array_equal(a_solid, a_serr1)
    assert not np.array_equal(a_solid, a_strk)

    # Strictly palette-locked to requested colors
    for arr in (a_solid, a_serr1, a_strk):
        used = set(np.unique(arr[arr >= 0]).tolist())
        assert used <= set(cols) and len(used) >= 2

    # Negative validation
    with pytest.raises(ValueError):
        render_smear_fan(32, 32, center=(16, 16), r_in=10.0, r_out=10.0, angle0_deg=0, angle1_deg=90, colors=cols)
    with pytest.raises(ValueError):
        render_smear_fan(32, 32, center=(16, 16), r_in=4.0, r_out=12.0, angle0_deg=0, angle1_deg=90, colors=cols, style="blur")


def test_vfx_speed_lines_splash_slash_hit_and_wisp_dust_positive_and_negative():
    sl1 = render_speed_lines(64, 64, p0=(8.0, 32.0), p1=(42.0, 32.0), count=5, spread=10.0, colors=(12, 10), seed=3)
    sl2 = render_speed_lines(64, 64, p0=(8.0, 32.0), p1=(42.0, 32.0), count=5, spread=10.0, colors=(12, 10), seed=3)
    assert np.array_equal(sl1, sl2)
    assert int((sl1 >= 0).sum()) >= 30
    assert set(np.unique(sl1[sl1 >= 0]).tolist()) <= {12, 10}

    imp_rays = render_impact_burst(48, 48, center=(24, 24), radius=10.0, colors=(12, 4, 2), style="rays")
    imp_splash = render_impact_burst(48, 48, center=(24, 24), radius=10.0, colors=(12, 4, 2), style="splash", angle_deg=35.0, seed=7)
    imp_slash = render_impact_burst(48, 48, center=(24, 24), radius=10.0, colors=(12, 4, 2), style="slash_hit", angle_deg=-40.0)
    assert int((imp_splash >= 0).sum()) >= 20 and not np.array_equal(imp_rays, imp_splash)
    assert int((imp_slash >= 0).sum()) >= 15 and not np.array_equal(imp_rays, imp_slash)

    d_clump = render_dust_puff(48, 48, center=(24, 38), radius=6.0, direction="left", colors=(13, 14), seed=1, style="clump")
    d_wisp = render_dust_puff(48, 48, center=(24, 38), radius=6.0, direction="left", colors=(13, 14), seed=1, style="wisp")
    d_push = render_dust_puff(48, 48, center=(24, 38), radius=6.0, direction="left", colors=(13, 14), seed=1, style="pushoff")
    assert int((d_wisp >= 0).sum()) >= 10 and not np.array_equal(d_clump, d_wisp)
    assert int((d_push >= 0).sum()) >= 12 and not np.array_equal(d_clump, d_push)

    arc_ser = render_smear_arc(64, 64, center=(32, 32), radius=18.0, angle0_deg=-90, angle1_deg=20, thickness=5, colors=(12, 10), style="serrated", inner_radius=10.0)
    assert int((arc_ser >= 0).sum()) >= 40

    # Parse conventions: `--over` and `style VALUE` tokens
    p_fan = parse_vfx_command(
        "vfx_smear_fan 24,30 r_in 6 r_out 22 from -110 to 20 colors c,a,9 style serrated serration 5 layer vfx --over",
        16,
        lineno=1,
    )
    assert p_fan.kind == "vfx_smear_fan" and p_fan.over is True and p_fan.params["style"] == "serrated" and p_fan.params["serration"] == 5

    p_sl = parse_vfx_command(
        "vfx_speed_lines 4,20 to 30,20 count 4 spread 8 colors c,a seed 2 layer vfx --over",
        16,
        lineno=2,
    )
    assert p_sl.kind == "vfx_speed_lines" and p_sl.params["count"] == 4 and p_sl.params["spread"] == 8.0

    # Negative parse checks
    with pytest.raises(PatchError) as ei:
        parse_vfx_command("vfx_smear_fan 20,20 r_in 15 r_out 10 from 0 to 90 colors c,a", 16, lineno=3)
    assert ei.value.code == "invalid-patch-syntax"

    with pytest.raises(PatchError) as ei2:
        parse_vfx_command("vfx_impact 20,20 r 8 colors c,a style laser", 16, lineno=4)
    assert ei2.value.code == "invalid-patch-syntax"

    with pytest.raises(PatchError) as ei3:
        parse_vfx_command("vfx_speed_lines 4,20 to 30,20 count 4 spread 8 colors c,a seed -1", 16, lineno=5)
    assert ei3.value.code == "invalid-patch-syntax"


def test_patch_and_motion_plan_vfx_emit_lineage_is_vfx_smear_8(tmp_path: Path):
    ws = tmp_path / "ws_vfx_mp"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")
    h, w = 48, 48
    c = np.full((h, w), -1, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)
    c[18:36, 16:28] = 2
    p[18:36, 16:28] = 0
    s[18:36, 16:28] = 0
    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "vfx"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_vfx"])

    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 32}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {},
    }), encoding="utf-8")
    (ws / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "vfx", "name": "VFX", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_vfx": {"part": "vfx", "layer": "vfx", "mirror_segment": None, "ephemeral_vfx": True},
        },
    }), encoding="utf-8")

    # Frame f1 uses .patch vfx_smear_fan + vfx_dust pushoff; frame f2 uses motion_plan vfx_emit speed_lines + impact splash
    (ws / "f1.patch").write_text(
        "vfx_smear_fan 24,24 r_in 6 r_out 20 from -100 to 25 colors c,a,9 style serrated serration 4 layer vfx\n"
        "vfx_dust 18,36 r 5 dir left style pushoff colors d,e layer vfx\n",
        encoding="utf-8",
    )
    (ws / "f2.patch").write_text("vfx_clear layer vfx\n", encoding="utf-8")
    (ws / "motion_plan.json").write_text(json.dumps({
        "schema": "pixelsmith-motion-plan/1",
        "execution_profile": "character_action",
        "part_compliance": {
            "torso": {"class": "rigid_skeleton"},
            "vfx": {"class": "vfx_emissive", "layer": "vfx"},
        },
        "operators": [
            {
                "id": "op_speed",
                "kind": "vfx_emit",
                "target_layer": "vfx",
                "part": "vfx",
                "segment": "seg_vfx",
                "frames": ["f2"],
                "primitive": "speed_lines",
                "p0": [4, 22],
                "p1": [36, 22],
                "count": 4,
                "spread": 8.0,
                "colors": ["c", "a"],
                "seed": 1,
            },
            {
                "id": "op_splash",
                "kind": "vfx_emit",
                "target_layer": "vfx",
                "part": "vfx",
                "segment": "seg_vfx",
                "frames": ["f2"],
                "primitive": "impact",
                "center": [36, 22],
                "radius": 8.0,
                "style": "splash",
                "angle_deg": 20.0,
                "colors": ["c", "4"],
                "seed": 2,
            },
        ],
    }, indent=2), encoding="utf-8")
    (ws / "spec.json").write_text(json.dumps({
        "name": "vfx_test",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 60, "kind": "key", "events": ["hit"]},
            {"id": "f2", "base": "f1", "patch": "f2.patch", "duration_ms": 120, "kind": "key", "events": []},
        ],
    }, indent=2), encoding="utf-8")

    spec = load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    frames, _ctx = resolve_frames_with_motion_context(spec, trace_enabled=True)
    # Check both f1 (.patch smear_fan) and f2 (motion_plan speed_lines + splash) have LINEAGE_VFX_SMEAR == 8
    for idx in (1, 2):
        st = frames[idx].m2_state
        vfx_op = st.layer_colors["vfx"] >= 0
        assert int(vfx_op.sum()) >= 30
        lin_cls = st.layer_lineage["vfx"].lineage_class[vfx_op]
        assert np.all(lin_cls == LINEAGE_VFX_SMEAR), f"frame f{idx} VFX lineage expected {LINEAGE_VFX_SMEAR}, got {np.unique(lin_cls)}"
