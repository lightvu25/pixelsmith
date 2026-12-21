"""Tests for Task 1: Hard Asymmetric Ground-Plane Engine (`ground.py`), Deduplicated QA/Gate Suite Enforcement & rig25d Floor Clamp."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import SpecError, save_parts_grid, write_anatomy_lock
from pixelsmith.anim import build as anim_build
from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.animlint import lint_animation
from pixelsmith.cli import main as cli_main
from pixelsmith.gate import run_gate
from pixelsmith.grid import Grid
from pixelsmith.layers import save_segments_grid
from pixelsmith.palette import load_palette, to_hex
from pixelsmith.qa import _TIER1_CODES, _TIER2_CODES, evaluate_anim_qa
from pixelsmith.rig25d import draft_rig25d_animation, init_rig25d
from pixelsmith.showcase import build_showcase
from pixelsmith.spec_compiler import compile_prompt_to_work_order
from pixelsmith.templates import scaffold
from pixelsmith.visual_plan import new_visual_plan

from test_skin_master import _build_master_workspace


def _make_block_grid(width: int, height: int, *, x0: int, y0: int, bw: int, bh: int) -> Grid:
    pal = load_palette("sweetie16")[:6]
    data = np.full((height, width), -1, dtype=np.int16)
    data[y0 : y0 + bh, x0 : x0 + bw] = 1
    if bw >= 3 and bh >= 3:
        data[y0 + 1 : y0 + bh - 1, x0 + 1 : x0 + bw - 1] = 2
    return Grid(data, pal)


def _write_flat_anim(
    anim_dir: Path,
    *,
    name: str,
    master_grid: Grid,
    patches: list[tuple[str, str, str | None, int]],
    anchor: str = "bottom",
    ground_policy: str | None = "fixed_floor",
    ground_y: int | None = None,
    style: str = "limited",
    checks: dict | None = None,
    loop: bool = False,
) -> Path:
    anim_dir.mkdir(parents=True, exist_ok=True)
    master_p = anim_dir / "master.pgrid"
    master_grid.save(str(master_p))
    frames = []
    for fid, base, patch_txt, dur in patches:
        fe: dict = {"id": fid, "base": base, "duration_ms": dur, "kind": "key"}
        if patch_txt is not None:
            pname = f"{fid}.patch"
            (anim_dir / pname).write_text(patch_txt, encoding="utf-8")
            fe["patch"] = pname
        frames.append(fe)
    spec: dict = {
        "name": name,
        "master": "master.pgrid",
        "style": style,
        "loop": loop,
        "anchor": anchor,
        "root_motion": False,
        "ppu": 16,
        "pivot": "bottom",
        "checks": checks or {},
        "frames": frames,
    }
    if ground_policy is not None:
        spec["ground_policy"] = ground_policy
    if ground_y is not None:
        spec["ground_y"] = ground_y
    spec_p = anim_dir / "spec.json"
    spec_p.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    return spec_p


def _write_m2_detail_overlay_anim(
    ws: Path,
    anim_dir: Path,
    *,
    ground_y: int = 50,
    detail_overlay_y: int | None = None,
    vfx_y: int | None = None,
) -> Path:
    """Create a 64x64 M2 clip with body at y=35..50, plus optional detail_overlay & vfx pixels on f1."""
    anim_dir.mkdir(parents=True, exist_ok=True)
    pal = load_palette("sweetie16")[:6]
    h, w = 64, 64
    c = np.full((h, w), -1, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)
    # Body occupies x=26..37, y=35..50 (bottom row == 50)
    c[35:51, 26:38] = 1
    c[37:49, 28:36] = 2
    p[35:51, 26:38] = 0
    s[35:51, 26:38] = 0

    Grid(c, pal).save(str(anim_dir / "master.pgrid"))
    save_parts_grid(str(anim_dir / "master.parts"), p, ["body", "detail_overlay", "vfx"])
    save_segments_grid(str(anim_dir / "master.segments"), s, ["seg_body", "seg_detail_overlay", "seg_vfx"])

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "body": {"parent": None, "topology": "single", "connectivity": 8},
            "detail_overlay": {
                "parent": None,
                "topology": {"mode": "multi", "max_components": 32},
                "connectivity": 8,
                "ephemeral_vfx": True,
            },
            "vfx": {
                "parent": None,
                "topology": {"mode": "multi", "max_components": 32},
                "connectivity": 8,
                "ephemeral_vfx": True,
            },
        },
        "joints": {},
    }
    anat_p = anim_dir / "anatomy.json"
    anat_p.write_text(json.dumps(anat_obj, indent=2) + "\n", encoding="utf-8")

    layers_obj = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
            {"id": "detail_overlay", "name": "Detail Overlay", "z": 30, "visible": True, "opacity": 255},
            {"id": "vfx", "name": "VFX", "z": 40, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_body": {"part": "body", "layer": "body", "mirror_segment": None},
            "seg_detail_overlay": {
                "part": "detail_overlay",
                "layer": "detail_overlay",
                "mirror_segment": None,
                "ephemeral_vfx": True,
            },
            "seg_vfx": {
                "part": "vfx",
                "layer": "vfx",
                "mirror_segment": None,
                "ephemeral_vfx": True,
            },
        },
    }
    layers_p = anim_dir / "layers.json"
    layers_p.write_text(json.dumps(layers_obj, indent=2) + "\n", encoding="utf-8")

    lines = ["# f1 test overlay"]
    if detail_overlay_y is not None:
        lines.extend([
            "layer detail_overlay",
            "own detail_overlay",
            f"set 30,{detail_overlay_y} 3",
            f"set 31,{detail_overlay_y} 3",
        ])
    if vfx_y is not None:
        lines.extend([
            "layer vfx",
            "own vfx",
            f"set 30,{vfx_y} 4",
            f"set 31,{vfx_y} 4",
        ])
    (anim_dir / "f1.patch").write_text("\n".join(lines) + "\n", encoding="utf-8")

    spec_obj = {
        "name": "detail_overlay_check",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "style": "limited",
        "loop": False,
        "anchor": "bottom",
        "ground_policy": "fixed_floor",
        "ground_y": ground_y,
        "root_motion": False,
        "ppu": 16,
        "pivot": "bottom",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 120, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 120, "kind": "key"},
        ],
    }
    spec_p = anim_dir / "spec.json"
    spec_p.write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")
    write_anatomy_lock(str(anat_p), workspace_root=ws, layers_path=str(layers_p))
    return spec_p


def test_asymmetric_ground_plane_allows_upward_lift_and_blocks_1px_penetration_without_duplicates(tmp_path: Path):
    from pixelsmith.ground import GROUND_POLICIES, evaluate_ground_plane, is_detail_overlay_layer, is_fixed_floor_enforced

    assert GROUND_POLICIES == ("fixed_floor", "unconstrained")
    assert is_detail_overlay_layer("detail_overlay") is True
    assert is_detail_overlay_layer("vfx") is False

    # Binding C5a: Tier-1 and Tier-2 code registration
    assert "locked-body-layer-mutated" in _TIER1_CODES
    assert "ground-plane-penetration" in _TIER2_CODES
    assert "suite-ground-plane-mismatch" in _TIER2_CODES

    ws = tmp_path / "ws_asym"
    ws.mkdir()
    (ws / ".git").mkdir()

    # Master: 64x64 sprite with bottom row at y=50 (rows 35..50)
    master = _make_block_grid(64, 64, x0=24, y0=35, bw=16, bh=16)

    # 1. Upward lift (-5px -> y=45) MUST yield 0 baseline-moved & 0 ground-plane-penetration in BOTH animlint & qa,
    #    and anim build --strict MUST exit 0!
    up_dir = ws / "up_only"
    spec_up_p = _write_flat_anim(
        up_dir,
        name="up_lift",
        master_grid=master,
        patches=[
            ("f0", "master", None, 120),
            ("f1", "f0", "shift 0,-5\n", 120),
        ],
        anchor="bottom",
        ground_policy="fixed_floor",
        ground_y=50,
        checks={"max_changed_ratio": 0.95},
    )
    sp_up = load_spec(str(spec_up_p), workspace_root=str(ws))
    assert is_fixed_floor_enforced(sp_up) is True
    rfs_up = resolve_frames(sp_up)
    gy_up, gp_up = evaluate_ground_plane(sp_up, rfs_up)
    assert gy_up == 50
    assert gp_up == []

    lint_up = lint_animation(sp_up, rfs_up)
    lint_up_codes = [f["code"] for f in lint_up["findings"]]
    assert "baseline-moved" not in lint_up_codes
    assert "ground-plane-penetration" not in lint_up_codes

    qa_up = evaluate_anim_qa(sp_up, rfs_up)
    qa_up_codes = [f["code"] for f in qa_up["findings"]]
    assert "baseline-moved" not in qa_up_codes
    assert "ground-plane-penetration" not in qa_up_codes
    assert cli_main(["anim", "build", str(spec_up_p), "--out", str(up_dir / "out"), "--strict"]) == 0

    # 2. Upward lift on f1 (-5px) + 1px downward sink on f2 (y=51) ->
    #    EXACTLY ONE Tier-2 FAIL ground-plane-penetration in qa (ZERO duplicates!),
    #    warn in animlint, and anim build --strict exits 1!
    sink_dir = ws / "sink_1px"
    spec_sink_p = _write_flat_anim(
        sink_dir,
        name="sink_1px",
        master_grid=master,
        patches=[
            ("f0", "master", None, 120),
            ("f1", "f0", "shift 0,-5\n", 120),
            ("f2", "f0", "shift 0,1\n", 120),
        ],
        anchor="bottom",
        ground_policy="fixed_floor",
        ground_y=50,
        checks={"max_changed_ratio": 0.95},
    )
    sp_sink = load_spec(str(spec_sink_p), workspace_root=str(ws))
    rfs_sink = resolve_frames(sp_sink)

    lint_sink = lint_animation(sp_sink, rfs_sink)
    lint_gp = [f for f in lint_sink["findings"] if f["code"] == "ground-plane-penetration"]
    assert len(lint_gp) == 1
    assert lint_gp[0]["level"] == "warn"
    assert lint_gp[0]["frame"] == "f2"
    assert "baseline-moved" not in [f["code"] for f in lint_sink["findings"]]
    assert cli_main(["anim", "build", str(spec_sink_p), "--out", str(sink_dir / "out"), "--strict"]) == 1

    qa_sink = evaluate_anim_qa(sp_sink, rfs_sink)
    qa_gp = [f for f in qa_sink["findings"] if f["code"] == "ground-plane-penetration"]
    assert len(qa_gp) == 1, f"expected exactly 1 deduplicated finding, got {len(qa_gp)}: {qa_gp}"
    f_gp = qa_gp[0]
    assert f_gp["level"] == "fail"
    assert f_gp["tier"] == "tier2_contracts"
    assert f_gp["frame"] == "f2"
    assert f_gp["ground_y"] == 50
    assert f_gp["max_y"] == 51
    assert f_gp["penetration_px"] == 1
    assert f_gp["coords"] and all(y == 51 for _x, y in f_gp["coords"])
    assert qa_sink["tier2_contracts"]["state"] == "FAIL"

    # 3. Binding C2c: detail_overlay pixel below ground_y MUST be caught by BOTH animlint AND qa (no duplicates!),
    #    whereas ephemeral vfx layer pixel below ground_y is ignored.
    det_dir = ws / "detail_sink"
    spec_det_p = _write_m2_detail_overlay_anim(ws, det_dir, ground_y=50, detail_overlay_y=51)
    sp_det = load_spec(str(spec_det_p), workspace_root=str(ws))
    rfs_det = resolve_frames(sp_det)

    lint_det = lint_animation(sp_det, rfs_det)
    lint_det_gp = [f for f in lint_det["findings"] if f["code"] == "ground-plane-penetration"]
    assert len(lint_det_gp) == 1
    assert lint_det_gp[0]["level"] == "warn"
    assert lint_det_gp[0]["max_y"] == 51
    assert cli_main(["anim", "build", str(spec_det_p), "--out", str(det_dir / "out"), "--strict"]) == 1

    qa_det = evaluate_anim_qa(sp_det, rfs_det)
    qa_det_gp = [f for f in qa_det["findings"] if f["code"] == "ground-plane-penetration"]
    assert len(qa_det_gp) == 1
    assert qa_det_gp[0]["tier"] == "tier2_contracts"
    assert qa_det_gp[0]["level"] == "fail"
    assert qa_det_gp[0]["penetration_px"] == 1

    # Ephemeral non-detail_overlay VFX pixel below ground_y is allowed (e.g. dust/impact sparks)
    vfx_dir = ws / "vfx_only_below"
    spec_vfx_p = _write_m2_detail_overlay_anim(ws, vfx_dir, ground_y=50, vfx_y=53)
    sp_vfx = load_spec(str(spec_vfx_p), workspace_root=str(ws))
    rfs_vfx = resolve_frames(sp_vfx)
    assert evaluate_ground_plane(sp_vfx, rfs_vfx)[1] == []
    assert "ground-plane-penetration" not in [f["code"] for f in lint_animation(sp_vfx, rfs_vfx)["findings"]]
    assert "ground-plane-penetration" not in [f["code"] for f in evaluate_anim_qa(sp_vfx, rfs_vfx)["findings"]]


def test_legacy_anchor_none_exempt_and_templates_topdown_unconstrained(tmp_path: Path):
    from pixelsmith.ground import evaluate_ground_plane, is_fixed_floor_enforced

    ws = tmp_path / "ws_legacy"
    ws.mkdir()
    (ws / ".git").mkdir()
    master = _make_block_grid(32, 32, x0=10, y0=12, bw=10, bh=10)

    # 1. Legacy spec (no ground_policy) with anchor="none" sinking 3px -> exempt (0 findings)
    leg_none_p = _write_flat_anim(
        ws / "leg_none",
        name="leg_none",
        master_grid=master,
        patches=[("f0", "master", None, 100), ("f1", "f0", "shift 0,3\n", 100)],
        anchor="none",
        ground_policy=None,
    )
    sp_ln = load_spec(str(leg_none_p), workspace_root=str(ws))
    assert sp_ln.ground_policy is None
    assert is_fixed_floor_enforced(sp_ln) is False
    rfs_ln = resolve_frames(sp_ln)
    assert evaluate_ground_plane(sp_ln, rfs_ln)[1] == []
    assert "ground-plane-penetration" not in [f["code"] for f in lint_animation(sp_ln, rfs_ln)["findings"]]
    assert "ground-plane-penetration" not in [f["code"] for f in evaluate_anim_qa(sp_ln, rfs_ln)["findings"]]

    # 2. Legacy spec (no ground_policy) with anchor="bottom" and baseline_tolerance=3 sinking 1px -> FAILS!
    leg_bot_p = _write_flat_anim(
        ws / "leg_bot",
        name="leg_bot",
        master_grid=master,
        patches=[("f0", "master", None, 100), ("f1", "f0", "shift 0,1\n", 100)],
        anchor="bottom",
        ground_policy=None,
        checks={"baseline_tolerance": 3},
    )
    sp_lb = load_spec(str(leg_bot_p), workspace_root=str(ws))
    assert is_fixed_floor_enforced(sp_lb) is True
    rfs_lb = resolve_frames(sp_lb)
    lint_lb_codes = [f["code"] for f in lint_animation(sp_lb, rfs_lb)["findings"]]
    assert "ground-plane-penetration" in lint_lb_codes
    qa_lb = evaluate_anim_qa(sp_lb, rfs_lb)
    qa_lb_gp = [f for f in qa_lb["findings"] if f["code"] == "ground-plane-penetration"]
    assert len(qa_lb_gp) == 1
    assert qa_lb_gp[0]["tier"] == "tier2_contracts"
    assert qa_lb_gp[0]["penetration_px"] == 1

    # 3. templates.scaffold defaults & explicit overrides
    master_file = ws / "master.pgrid"
    master.save(str(master_file))

    sc_topdown = scaffold("walk_td", "walk", str(master_file), str(ws / "sc_td"), anchor="none", style="limited")
    assert sc_topdown["anchor"] == "none"
    assert sc_topdown["ground_policy"] == "unconstrained"

    sc_jump = scaffold("jump_def", "jump", str(master_file), str(ws / "sc_jump"), style="limited")
    assert sc_jump["anchor"] == "none"
    assert sc_jump["ground_policy"] == "unconstrained"

    sc_idle = scaffold("idle_def", "idle", str(master_file), str(ws / "sc_idle"), style="limited")
    assert sc_idle["anchor"] == "bottom"
    assert sc_idle["ground_policy"] == "fixed_floor"

    sc_override = scaffold(
        "jump_fixed",
        "jump",
        str(master_file),
        str(ws / "sc_override"),
        style="limited",
        pipeline_mode="hybrid_3d_2d",
        ground_policy="fixed_floor",
        ground_y=28,
    )
    assert sc_override["pipeline_mode"] == "hybrid_3d_2d"
    assert sc_override["ground_policy"] == "fixed_floor"
    assert sc_override["ground_y"] == 28


def _make_rig_clip(
    ws: Path,
    anim_dir: Path,
    *,
    action: str,
    ground_y: int,
    build_out: bool = True,
) -> Path:
    rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rig["ground_y"] = ground_y
    rig_p = anim_dir.parent / f"rig_{action}_{ground_y}.json"
    rig_p.parent.mkdir(parents=True, exist_ok=True)
    rig_p.write_text(json.dumps(rig, indent=2), encoding="utf-8")
    draft_rig25d_animation(rig_p, action=action, out_dir=anim_dir, frames=12)
    spec_p = anim_dir / "spec.json"
    if build_out:
        anim_build(str(spec_p), workspace_root=str(ws))
    return spec_p


def test_suite_ground_parity_in_gate_for_character_dir_and_work_order(tmp_path: Path):
    ws = tmp_path / "ws_suite"
    ws.mkdir()
    (ws / ".git").mkdir()

    # 1. anims/-only directory (no root JSON): mismatch -> Tier-2 FAIL suite-ground-plane-mismatch
    char_only = ws / "hero_anims_only"
    sp_idle_56 = _make_rig_clip(ws, char_only / "anims" / "idle", action="idle", ground_y=56)
    sp_atk_60 = _make_rig_clip(ws, char_only / "anims" / "attack", action="attack", ground_y=60)

    rep_bad = run_gate(char_only, workspace_root=str(ws), profile="deliver", build_missing=False)
    assert rep_bad["overall_passed"] is False
    all_codes_bad = [c for d in rep_bad["deliverables"] for c in d["codes"]]
    assert "suite-ground-plane-mismatch" in all_codes_bad
    assert any(d["tier2_state"] == "FAIL" for d in rep_bad["deliverables"])

    # Showcase diagnostic reports mismatch cleanly
    sc_bad = build_showcase([sp_idle_56, sp_atk_60], ws / "show_bad", name="hero_bad", workspace_root=ws)
    assert sc_bad["suite_ground_ok"] is False
    assert set(sc_bad["ground_y_by_clip"].values()) == {56, 60}

    # Align both clips to ground_y=56 -> PASS!
    sp_atk_56 = _make_rig_clip(ws, char_only / "anims" / "attack", action="attack", ground_y=56)
    rep_ok = run_gate(char_only, workspace_root=str(ws), profile="deliver", build_missing=False)
    assert rep_ok["overall_passed"] is True, f"expected suite PASS after aligning ground_y: {rep_ok}"
    assert all("suite-ground-plane-mismatch" not in d["codes"] for d in rep_ok["deliverables"])

    sc_ok = build_showcase([sp_idle_56, sp_atk_56], ws / "show_ok", name="hero_ok", workspace_root=ws)
    assert sc_ok["suite_ground_ok"] is True
    assert set(sc_ok["ground_y_by_clip"].values()) == {56}

    # 2. visual_plan.json + anims/ directory: mismatch -> FAIL, matching -> PASS
    char_vp = ws / "hero_with_vp"
    _make_rig_clip(ws, char_vp / "anims" / "idle", action="idle", ground_y=56)
    _make_rig_clip(ws, char_vp / "anims" / "attack", action="attack", ground_y=60)
    (char_vp / "visual_plan.json").write_text(
        (char_vp / "anims" / "idle" / "visual_plan.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    rep_vp_bad = run_gate(char_vp, workspace_root=str(ws), profile="deliver", build_missing=False)
    assert rep_vp_bad["overall_passed"] is False
    assert "suite-ground-plane-mismatch" in [c for d in rep_vp_bad["deliverables"] for c in d["codes"]]

    _make_rig_clip(ws, char_vp / "anims" / "attack", action="attack", ground_y=56)
    rep_vp_ok = run_gate(char_vp, workspace_root=str(ws), profile="deliver", build_missing=False)
    assert rep_vp_ok["overall_passed"] is True, f"expected visual_plan+anims PASS: {rep_vp_ok}"

    # 3. Static-only visual_plan.json dir (no anims/) stays 100% unchanged
    static_dir = ws / "static_prop"
    static_dir.mkdir()
    pal = load_palette("sweetie16")[:4]
    prop_g = _make_block_grid(32, 32, x0=8, y0=8, bw=16, bh=16)
    prop_g.save(str(static_dir / "master.pgrid"))
    vp_static = new_visual_plan(
        subject="static_crate",
        canvas=[32, 32],
        palette_source=",".join(to_hex(c) for c in prop_g.palette),
        materials={
            "wood": {
                "surface_class": "wood",
                "palette_chars": ["1", "2"],
                "assigned_parts": ["all"],
            }
        },
    )
    (static_dir / "visual_plan.json").write_text(json.dumps(vp_static, indent=2) + "\n", encoding="utf-8")
    rep_static = run_gate(static_dir, workspace_root=str(ws), profile="review", build_missing=False)
    assert rep_static["target_kind"] == "visual_plan"
    assert rep_static["deliverables"][0]["kind"] == "visual_plan"
    assert "suite-ground-plane-mismatch" not in rep_static["deliverables"][0]["codes"]

    # 4. work_order.json with 2 clips disagreeing on ground_y -> FAIL suite-ground-plane-mismatch
    wo_ws = tmp_path / "ws_wo_ground"
    wo_ws.mkdir()
    (wo_ws / ".git").mkdir()
    wo_p = wo_ws / "work_order.json"
    wo_obj = compile_prompt_to_work_order(
        "64x64 knight with idle and attack animations",
        out_path=wo_p,
        non_interactive=True,
    )
    d0 = wo_obj["deliverables"][0]
    d0["animations"] = ["idle", "attack"]
    d0["min_frames"] = 12
    wo_p.write_text(json.dumps(wo_obj, indent=2) + "\n", encoding="utf-8")

    wo_char = wo_ws / d0["dir_name"]
    _make_rig_clip(wo_ws, wo_char / "anims" / "idle", action="idle", ground_y=56)
    _make_rig_clip(wo_ws, wo_char / "anims" / "attack", action="attack", ground_y=60)
    (wo_char / "visual_plan.json").write_text(
        (wo_char / "anims" / "idle" / "visual_plan.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    rep_wo_bad = run_gate(wo_p, workspace_root=str(wo_ws), profile="deliver", build_missing=False)
    assert rep_wo_bad["overall_passed"] is False
    assert rep_wo_bad["deliverables"][0]["tier2_state"] == "FAIL"
    assert "suite-ground-plane-mismatch" in rep_wo_bad["deliverables"][0]["codes"]

    _make_rig_clip(wo_ws, wo_char / "anims" / "attack", action="attack", ground_y=56)
    rep_wo_ok = run_gate(wo_p, workspace_root=str(wo_ws), profile="deliver", build_missing=False)
    assert rep_wo_ok["overall_passed"] is True, f"expected work_order PASS once aligned: {rep_wo_ok}"


def test_rig25d_procedural_and_skin_master_zero_downward_penetration_and_shared_ground_y(tmp_path: Path):
    from pixelsmith.ground import evaluate_ground_plane
    from pixelsmith.vfx_ops import extract_non_vfx_grid

    ws = tmp_path / "ws_rig_ground"
    ws.mkdir()
    (ws / ".git").mkdir()

    # 1. Procedural rigs: all 4 archetypes x 4 core actions (+ jump/death check on humanoid)
    for arch in ("humanoid", "quadruped", "heavy_boss", "slime_blob"):
        rig_p = ws / f"{arch}.json"
        rig_p.write_text(json.dumps(init_rig25d(archetype=arch, canvas_size=(64, 64)), indent=2), encoding="utf-8")
        actions = ("idle", "walk", "run", "attack", "jump", "death") if arch == "humanoid" else ("idle", "walk", "run", "attack")
        ground_ys = set()
        for act in actions:
            od = ws / f"{arch}_{act}"
            draft_rig25d_animation(rig_p, action=act, out_dir=od, frames=12)
            spec_raw = json.loads((od / "spec.json").read_text(encoding="utf-8"))
            assert spec_raw.get("ground_policy") == "fixed_floor", f"{arch}.{act} missing fixed_floor"
            assert isinstance(spec_raw.get("ground_y"), int), f"{arch}.{act} missing ground_y"
            assert "baseline_tolerance" not in (spec_raw.get("checks") or {}), f"{arch}.{act} kept legacy baseline_tolerance"

            sp = load_spec(str(od / "spec.json"), workspace_root=str(ws))
            rfs = resolve_frames(sp)
            gy, gp_findings = evaluate_ground_plane(sp, rfs)
            assert gy == spec_raw["ground_y"]
            assert gp_findings == [], f"{arch}.{act} penetrated ground_y={gy}: {gp_findings}"
            ground_ys.add(gy)

            # Direct pixel-level verification: max_penetration == 0 across all frames
            for rf in rfs:
                nv = extract_non_vfx_grid(rf, sp).data >= 0
                if nv.any():
                    ys = np.nonzero(nv.any(axis=1))[0]
                    assert int(ys.max()) <= gy, f"{arch}.{act} {rf.spec.id}: max_y={int(ys.max())} > {gy}"

            # 0 baseline-moved and 0 ground-plane-penetration warnings in animlint
            lrep = lint_animation(sp, rfs)
            lcodes = [f["code"] for f in lrep["findings"]]
            assert "baseline-moved" not in lcodes, f"{arch}.{act} emitted baseline-moved: {lrep['findings']}"
            assert "ground-plane-penetration" not in lcodes, f"{arch}.{act} emitted ground-plane-penetration"
        assert len(ground_ys) == 1, f"{arch} disagreed on ground_y across actions: {ground_ys}"

    # 2. --skin-master quadruped across all 4 actions: 0px downward penetration & shared ground_y!
    skin_ws = tmp_path / "ws_skin_ground"
    rig_p, master_p, _anat_p, _layers_p = _build_master_workspace(skin_ws)
    skin_ground_ys = set()
    for act in ("idle", "walk", "run", "attack"):
        od = skin_ws / "anims" / act
        draft_rig25d_animation(
            rig_p,
            action=act,
            out_dir=od,
            frames=12,
            skin_master=master_p,
            part_map={"fore_r": "front_right", "hind_r": ["rear_right_upper", "rear_right_lower"]},
        )
        spec_raw = json.loads((od / "spec.json").read_text(encoding="utf-8"))
        assert spec_raw.get("ground_policy") == "fixed_floor"
        assert isinstance(spec_raw.get("ground_y"), int)
        assert "baseline_tolerance" not in (spec_raw.get("checks") or {})

        sp = load_spec(str(od / "spec.json"), workspace_root=str(skin_ws))
        rfs = resolve_frames(sp)
        gy, gp_findings = evaluate_ground_plane(sp, rfs)
        assert gy == spec_raw["ground_y"] == 50
        assert gp_findings == [], f"skin-master.{act} penetrated ground_y={gy}: {gp_findings}"
        skin_ground_ys.add(gy)

        lrep = lint_animation(sp, rfs)
        lcodes = [f["code"] for f in lrep["findings"]]
        assert "baseline-moved" not in lcodes
        assert "ground-plane-penetration" not in lcodes

    assert len(skin_ground_ys) == 1


def test_compute_ground_pivot_norm_unity_and_style_json_ground_y(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from pixelsmith.ground import clamp_grid_to_ground_y, compute_ground_pivot_norm_unity, resolve_ground_y

    # 1. Unity pivot math
    assert compute_ground_pivot_norm_unity(64, 58) == [0.5, 0.078125]
    assert compute_ground_pivot_norm_unity(64, 63) == [0.5, 0.0]
    assert compute_ground_pivot_norm_unity(32, 0) == [0.5, round(31 / 32.0, 6)]
    with pytest.raises(SpecError):
        compute_ground_pivot_norm_unity(64, 64)
    with pytest.raises(SpecError):
        compute_ground_pivot_norm_unity(64, -1)

    # 2. Precedence: spec.ground_y > style_ground_y > workspace style.json["ground_y"] > Frame-0 lowest row
    parent_outside = tmp_path / "outer"
    parent_outside.mkdir()
    # Poison style.json ABOVE workspace root -> MUST NEVER BE READ!
    (parent_outside / "style.json").write_text(json.dumps({"ground_y": 11}), encoding="utf-8")

    ws = parent_outside / "repo"
    ws.mkdir()
    (ws / ".git").mkdir()

    master = _make_block_grid(64, 64, x0=24, y0=30, bw=12, bh=16)  # bottom row = 45
    anim_dir = ws / "anims" / "idle"
    spec_p = _write_flat_anim(
        anim_dir,
        name="style_test",
        master_grid=master,
        patches=[("f0", "master", None, 100), ("f1", "f0", "shift 0,-2\n", 100)],
        ground_policy="fixed_floor",
        ground_y=None,
    )

    sp = load_spec(str(spec_p), workspace_root=str(ws))
    rfs = resolve_frames(sp)
    # Outer style.json above ws is ignored -> falls back to Frame-0 bottom row (45)
    assert resolve_ground_y(sp, rfs) == 45

    # Put style.json inside ws root with ground_y=52 -> resolves to 52!
    (ws / "style.json").write_text(json.dumps({"ground_y": 52}), encoding="utf-8")
    assert resolve_ground_y(sp, rfs) == 52

    # Explicit style_ground_y arg overrides style.json
    assert resolve_ground_y(sp, rfs, style_ground_y=54) == 54

    # Explicit spec.ground_y overrides both style_ground_y and style.json
    spec_raw = json.loads(spec_p.read_text(encoding="utf-8"))
    spec_raw["ground_y"] = 58
    spec_p.write_text(json.dumps(spec_raw, indent=2), encoding="utf-8")
    sp_exp = load_spec(str(spec_p), workspace_root=str(ws))
    assert resolve_ground_y(sp_exp, rfs, style_ground_y=54) == 58

    # 3. Symlinked style.json inside workspace MUST be rejected with path-escapes-trusted-root
    #    (portable across unprivileged Windows via monkeypatch, plus real symlink if OS permits)
    sym_ws = tmp_path / "ws_sym"
    sym_ws.mkdir()
    (sym_ws / ".git").mkdir()
    evil_style = tmp_path / "evil_style.json"
    evil_style.write_text(json.dumps({"ground_y": 40}), encoding="utf-8")
    sym_anim = sym_ws / "anims" / "idle"
    sym_spec_p = _write_flat_anim(
        sym_anim,
        name="sym_test",
        master_grid=master,
        patches=[("f0", "master", None, 100)],
        ground_policy="fixed_floor",
        ground_y=None,
    )
    sym_style_p = sym_ws / "style.json"
    sp_sym = load_spec(str(sym_spec_p), workspace_root=str(sym_ws))
    rfs_sym = resolve_frames(sp_sym)

    created_real_link = False
    try:
        os.symlink(evil_style, sym_style_p)
        created_real_link = True
    except OSError:
        sym_style_p.write_text(json.dumps({"ground_y": 40}), encoding="utf-8")
    if created_real_link:
        with pytest.raises(SpecError) as ei:
            resolve_ground_y(sp_sym, rfs_sym)
        assert ei.value.code == "path-escapes-trusted-root"
    else:
        with monkeypatch.context() as mp:
            mp.setattr(Path, "is_symlink", lambda self: self.name == "style.json")
            with pytest.raises(SpecError) as ei:
                resolve_ground_y(sp_sym, rfs_sym)
            assert ei.value.code == "path-escapes-trusted-root"

    # Also verify symlinked anims/ directory inside <character_dir> is rejected by run_gate
    with monkeypatch.context() as mp:
        mp.setattr(Path, "is_symlink", lambda self: self.name == "anims")
        with pytest.raises(SpecError) as ei_gate:
            run_gate(sym_ws, workspace_root=str(sym_ws))
        assert ei_gate.value.code == "path-escapes-trusted-root"

    # 4. AnimSpec closed validation for new v1.6.0 optional fields
    bad_pm = dict(spec_raw, pipeline_mode="invalid_mode")
    bad_p = anim_dir / "bad_spec.json"
    bad_p.write_text(json.dumps(bad_pm), encoding="utf-8")
    with pytest.raises(SpecError) as ei_pm:
        load_spec(str(bad_p), workspace_root=str(ws))
    assert ei_pm.value.code == "invalid-spec-field"

    bad_gp = dict(spec_raw, ground_policy="floating")
    bad_p.write_text(json.dumps(bad_gp), encoding="utf-8")
    with pytest.raises(SpecError) as ei_gp:
        load_spec(str(bad_p), workspace_root=str(ws))
    assert ei_gp.value.code == "invalid-spec-field"

    bad_gy = dict(spec_raw, ground_y=-1)
    bad_p.write_text(json.dumps(bad_gy), encoding="utf-8")
    with pytest.raises(SpecError) as ei_gy:
        load_spec(str(bad_p), workspace_root=str(ws))
    assert ei_gy.value.code == "invalid-spec-field"

    bad_bl = dict(spec_raw, body_lock={"locked_layers": ["body"], "frame_digests": {}, "approved": True})
    bad_p.write_text(json.dumps(bad_bl), encoding="utf-8")
    with pytest.raises(SpecError) as ei_bl:
        load_spec(str(bad_p), workspace_root=str(ws))
    assert ei_bl.value.code == "ai-approval-field-forbidden"

    # 5. Direct unit test of clamp_grid_to_ground_y (shifts colors/parts/segs/normals identically, respects min_y=0)
    lc = {"body": np.full((10, 8), -1, dtype=np.int16)}
    lp = {"body": np.full((10, 8), -1, dtype=np.int16)}
    ls = {"body": np.full((10, 8), -1, dtype=np.int16)}
    ln = {"body": np.zeros((10, 8, 3), dtype=np.float32)}
    ln["body"][..., 2] = 1.0
    cn = ln["body"].copy()
    lc["body"][4:9, 2:6] = 3
    lp["body"][4:9, 2:6] = 0
    ls["body"][4:9, 2:6] = 0
    ln["body"][4:9, 2:6] = (0.6, 0.0, 0.8)
    cn[4:9, 2:6] = (0.6, 0.0, 0.8)
    dy = clamp_grid_to_ground_y(lc, lp, ls, ground_y=6, non_vfx_layers=["body"], layer_normals=ln, composite_normal=cn)
    assert dy == -2
    assert int(np.nonzero((lc["body"] >= 0).any(axis=1))[0].max()) == 6
    assert np.allclose(cn[2:7, 2:6], (0.6, 0.0, 0.8))
    assert np.allclose(cn[7:, :, 2], 1.0) and np.allclose(cn[7:, :, 0], 0.0)
    # Re-clamping when already <= ground_y is a 0-shift no-op
    assert clamp_grid_to_ground_y(lc, lp, ls, ground_y=6, non_vfx_layers=["body"], layer_normals=ln, composite_normal=cn) == 0
