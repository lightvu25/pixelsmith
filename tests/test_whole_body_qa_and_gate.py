"""Task 7 tests: Whole-Body Anti-Stiffness QA, Background 3D Depth QA & Sidecar --export-scale K."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pytest
from PIL import Image

from conftest import ROOT
from pixelsmith import anim as anim_mod
from pixelsmith.anatomy import SpecError, save_parts_grid
from pixelsmith.anim import build, load_spec, resolve_frames, resolve_frames_with_trace
from pixelsmith.choreo import CHOREO_SCHEMA, evaluate_choreo_qa, load_choreography
from pixelsmith.cli import main as cli_main
from pixelsmith.game_workflows import check_background
from pixelsmith.grid import Grid, TRANSPARENT
from pixelsmith.layers import save_segments_grid
from pixelsmith.output_package import verify_output_package
from pixelsmith.export_layers import verify_standalone_manifest
from pixelsmith.qa import evaluate_anim_qa, evaluate_scene_qa, evaluate_static_qa
from pixelsmith.scene import SCENE_SCHEMA, build_scene_package, composite_scene_frames, render_scene_layers, validate_scene_spec
from pixelsmith.visual_plan import load_visual_plan, new_visual_plan

PAL_CHAR = [
    (20, 22, 34),    # 0 outline
    (90, 100, 130),  # 1 torso mid
    (135, 148, 180), # 2 torso highlight
    (185, 110, 75),  # 3 leg/arm front
    (115, 70, 50),   # 4 leg/arm recessed
    (240, 220, 130), # 5 accent/eye
    (255, 250, 210), # 6 vfx bright
]


def _make_rigged_walk_ws(
    tmp_path: Path,
    name: str = "walk_ws",
    *,
    n_frames: int = 12,
    move_torso: bool = False,
    move_arm: bool = False,
    move_legs: bool = True,
    body_participation_min: float = 0.4,
    torso_role: str = "supporting",
) -> Tuple[Path, Path]:
    ws = tmp_path / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "pyproject.toml").write_text('[project]\nname = "walk_test"\n', encoding="utf-8")

    w, h = 32, 32
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)

    # 0: torso (x=12..19, y=10..19)
    c[10:20, 12:20] = 1
    c[11:13, 14:18] = 2
    p[10:20, 12:20] = 0
    s[10:20, 12:20] = 0

    # 1: head (x=13..18, y=5..9)
    c[5:10, 13:19] = 2
    c[7, 17] = 5
    p[5:10, 13:19] = 1
    s[5:10, 13:19] = 1

    # 2: arm_l (back arm, x=9..11, y=11..17)
    c[11:18, 9:12] = 4
    p[11:18, 9:12] = 2
    s[11:18, 9:12] = 2

    # 3: arm_r (front arm, x=20..22, y=11..17)
    c[11:18, 20:23] = 3
    p[11:18, 20:23] = 3
    s[11:18, 20:23] = 3

    # 4: leg_l (x=12..14, y=20..27)
    c[20:28, 12:15] = 4
    p[20:28, 12:15] = 4
    s[20:28, 12:15] = 4

    # 5: leg_r (x=17..19, y=20..27)
    c[20:28, 17:20] = 3
    p[20:28, 17:20] = 5
    s[20:28, 17:20] = 5

    Grid(c, PAL_CHAR).save(str(ws / "master.pgrid"))
    part_names = ["torso", "head", "arm_l", "arm_r", "leg_l", "leg_r"]
    save_parts_grid(str(ws / "master.parts"), p, part_names)

    anat = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "groups": {
            "legs": {"members": ["leg_l", "leg_r"]},
            "arms": {"members": ["arm_l", "arm_r"]},
        },
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "head": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "arm_l": {"parent": "torso", "mirror_of": "arm_r", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "arm_r": {"parent": "torso", "mirror_of": "arm_l", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "leg_l": {"parent": "torso", "mirror_of": "leg_r", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "leg_r": {"parent": "torso", "mirror_of": "leg_l", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
        },
        "joints": {
            "j_head": {"child": "head", "connectivity": 4, "min_contact_edges": 3},
            "j_arm_l": {"child": "arm_l", "connectivity": 4, "min_contact_edges": 3},
            "j_arm_r": {"child": "arm_r", "connectivity": 4, "min_contact_edges": 3},
            "j_leg_l": {"child": "leg_l", "connectivity": 4, "min_contact_edges": 2},
            "j_leg_r": {"child": "leg_r", "connectivity": 4, "min_contact_edges": 2},
        },
        "overlaps": [],
        "separations": [],
        "occlusions": [],
        "cavities": [],
    }
    (ws / "anatomy.json").write_text(json.dumps(anat, indent=2), encoding="utf-8")

    seg_names = ["seg_torso", "seg_head", "seg_arm_l", "seg_arm_r", "seg_leg_l", "seg_leg_r"]
    save_segments_grid(str(ws / "master.segments"), s, seg_names)
    layers = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "bg_limbs", "name": "Back Limbs", "z": 10, "visible": True, "opacity": 255},
            {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
            {"id": "fg_limbs", "name": "Front Limbs", "z": 30, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_arm_l": {"part": "arm_l", "layer": "bg_limbs", "mirror_segment": None},
            "seg_leg_l": {"part": "leg_l", "layer": "bg_limbs", "mirror_segment": None},
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_head": {"part": "head", "layer": "body", "mirror_segment": None},
            "seg_arm_r": {"part": "arm_r", "layer": "fg_limbs", "mirror_segment": None},
            "seg_leg_r": {"part": "leg_r", "layer": "fg_limbs", "mirror_segment": None},
        },
        "underpaint_contracts": [],
    }
    (ws / "layers.json").write_text(json.dumps(layers, indent=2), encoding="utf-8")

    anim_dir = ws / "anims" / "walk"
    anim_dir.mkdir(parents=True)
    frames_spec = [{"id": "f0", "base": "master", "duration_ms": 110, "kind": "key"}]
    beats = [{"frame_id": "f0", "phase": "contact"}]
    phases = ["down", "passing", "up", "contact"]
    for fi in range(1, n_frames):
        fid = f"f{fi}"
        step_dx = 1 if (fi % 4 in (1, 2)) else (-1 if fi % 4 == 3 else 0)
        lines: List[str] = []
        if move_torso and fi % 2 == 1:
            lines.append("layer body")
            lines.append("move_part head by 0,-1 --self-only")
            lines.append("move_part torso by 0,-1 --self-only")
        if move_arm and step_dx != 0:
            lines.append("layer fg_limbs")
            lines.append(f"move_part arm_r by {-step_dx},0 --self-only")
            lines.append("layer bg_limbs")
            lines.append(f"move_part arm_l by {step_dx},0 --self-only")
        if move_legs and step_dx != 0:
            lines.append("layer fg_limbs")
            lines.append(f"move_part leg_r by {step_dx},0 --self-only")
            lines.append("layer bg_limbs")
            lines.append(f"move_part leg_l by {-step_dx},0 --self-only")
        if not lines:
            lines.append("# hold")
        (anim_dir / f"{fid}.patch").write_text("\n".join(lines) + "\n", encoding="utf-8")
        frames_spec.append({"id": fid, "base": "f0", "patch": f"{fid}.patch", "duration_ms": 90 if fi % 2 else 110, "kind": "key"})
        beats.append({"frame_id": fid, "phase": phases[(fi - 1) % len(phases)]})

    choreo = {
        "schema": CHOREO_SCHEMA,
        "spec": "spec.json",
        "anatomy": "../../anatomy.json",
        "layers": "../../layers.json",
        "action_class": "walk",
        "motion_mode": "hybrid_discrete",
        "motion_contract": {
            "trajectory_kind": "oscillatory",
            "expected_key_iou_max": 0.99,
            "body_participation_min": body_participation_min,
        },
        "part_roles": {
            "group:legs": "primary_driver",
            "torso": torso_role,
            "head": "supporting",
            "arm_r": "counterbalance",
            "arm_l": "counterbalance",
        },
        "beats": beats,
    }
    (anim_dir / "choreography.json").write_text(json.dumps(choreo, indent=2), encoding="utf-8")
    spec = {
        "name": "hero_walk",
        "master": "../../master.pgrid",
        "anatomy": "../../anatomy.json",
        "layers": "../../layers.json",
        "choreography": "choreography.json",
        "loop": True,
        "anchor": "none",
        "root_motion": False,
        "style": "smooth",
        "frames": frames_spec,
    }
    sp_p = anim_dir / "spec.json"
    sp_p.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    return ws, sp_p


# ---------------------------------------------------------------------------
# 1 & 2. Whole-Body Anti-Stiffness QA & Legacy Carve-Outs
# ---------------------------------------------------------------------------


def test_frozen_torso_and_single_limb_only_motion_vs_whole_body_participation(tmp_path: Path):
    # Negative: 12f rigged walk with body_participation_min=0.4, legs shifted while torso & arms frozen
    ws_bad, sp_bad_p = _make_rigged_walk_ws(
        tmp_path, "walk_frozen", move_torso=False, move_arm=False, move_legs=True, body_participation_min=0.4
    )
    sp_bad = load_spec(str(sp_bad_p), workspace_root=str(ws_bad))
    fr_bad, ot_bad = resolve_frames_with_trace(sp_bad)
    ch_bad = load_choreography(sp_bad_p.parent / "choreography.json", anatomy_spec=sp_bad.anatomy_spec, valid_frame_ids={f.spec.id for f in fr_bad})

    cre_bad = evaluate_choreo_qa(ch_bad, sp_bad, fr_bad)
    assert cre_bad["tier2_state"] == "FAIL"
    ch_codes_bad = {f["code"] for f in cre_bad["findings"] if f["tier"] == "tier2_contracts"}
    assert "frozen-torso-in-active-motion" in ch_codes_bad
    assert "single-limb-only-motion" in ch_codes_bad

    qa_bad = evaluate_anim_qa(sp_bad, fr_bad, op_table=ot_bad, choreo=ch_bad)
    assert qa_bad["tier2_contracts"]["state"] == "FAIL"
    qa_codes_bad = {f["code"] for f in qa_bad["findings"] if f["tier"] == "tier2_contracts"}
    assert "frozen-torso-in-active-motion" in qa_codes_bad
    assert "single-limb-only-motion" in qa_codes_bad

    # Positive: moving torso + counterbalance arms + legs passes both cleanly
    ws_ok, sp_ok_p = _make_rigged_walk_ws(
        tmp_path, "walk_alive", move_torso=True, move_arm=True, move_legs=True, body_participation_min=0.4
    )
    sp_ok = load_spec(str(sp_ok_p), workspace_root=str(ws_ok))
    fr_ok, ot_ok = resolve_frames_with_trace(sp_ok)
    ch_ok = load_choreography(sp_ok_p.parent / "choreography.json", anatomy_spec=sp_ok.anatomy_spec, valid_frame_ids={f.spec.id for f in fr_ok})

    cre_ok = evaluate_choreo_qa(ch_ok, sp_ok, fr_ok)
    assert cre_ok["tier2_state"] == "PASS", cre_ok["findings"]
    assert not any(f["code"] in ("frozen-torso-in-active-motion", "single-limb-only-motion") for f in cre_ok["findings"])

    qa_ok = evaluate_anim_qa(sp_ok, fr_ok, op_table=ot_ok, choreo=ch_ok)
    assert not any(f["code"] in ("frozen-torso-in-active-motion", "single-limb-only-motion") for f in qa_ok["findings"])

    # Carve-out 1: body_participation_min == 0.0 exempts both
    ch_zero = copy.deepcopy(ch_bad)
    ch_zero["motion_contract"]["body_participation_min"] = 0.0
    cre_zero = evaluate_choreo_qa(ch_zero, sp_bad, fr_bad, op_table=ot_bad)
    assert cre_zero["tier2_state"] == "PASS", cre_zero["findings"]
    qa_zero = evaluate_anim_qa(sp_bad, fr_bad, op_table=ot_bad, choreo=ch_zero)
    assert not any(f["code"] in ("frozen-torso-in-active-motion", "single-limb-only-motion") for f in qa_zero["findings"])

    # Occlusion regression (Important 1): M2 higher-z arm_r (z=20) swings over frozen torso (z=10)
    occ_dir = ws_bad / "anims" / "walk_occluded_torso"
    occ_dir.mkdir(parents=True)
    occ_frames = [{"id": "f0", "base": "master", "duration_ms": 110, "kind": "key"}]
    occ_beats = [{"frame_id": "f0", "phase": "neutral"}]
    for fi in range(1, 12):
        fid = f"f{fi}"
        dx_arm = -3 if fi % 2 == 1 else 0
        dx_leg = 1 if fi % 2 == 1 else 0
        lines = []
        if dx_arm or dx_leg:
            lines.append("layer fg_limbs")
            if dx_arm:
                lines.append(f"move_part arm_r by {dx_arm},0 --self-only")
            if dx_leg:
                lines.append(f"move_part leg_r by {dx_leg},0 --self-only")
            if dx_leg:
                lines.append("layer bg_limbs")
                lines.append(f"move_part leg_l by {-dx_leg},0 --self-only")
        else:
            lines.append("# hold")
        (occ_dir / f"{fid}.patch").write_text("\n".join(lines) + "\n", encoding="utf-8")
        occ_frames.append({"id": fid, "base": "f0", "patch": f"{fid}.patch", "duration_ms": 100, "kind": "key"})
        occ_beats.append({"frame_id": fid, "phase": ["anticipation", "strike", "recovery", "neutral"][(fi - 1) % 4]})
    occ_choreo = copy.deepcopy(json.loads((sp_bad_p.parent / "choreography.json").read_text(encoding="utf-8")))
    occ_choreo["beats"] = occ_beats
    (occ_dir / "choreography.json").write_text(json.dumps(occ_choreo, indent=2), encoding="utf-8")
    occ_spec = json.loads(sp_bad_p.read_text(encoding="utf-8"))
    occ_spec["frames"] = occ_frames
    (occ_dir / "spec.json").write_text(json.dumps(occ_spec, indent=2), encoding="utf-8")

    sp_occ = load_spec(str(occ_dir / "spec.json"), workspace_root=str(ws_bad))
    fr_occ, ot_occ = resolve_frames_with_trace(sp_occ)
    ch_occ = load_choreography(occ_dir / "choreography.json", anatomy_spec=sp_occ.anatomy_spec, valid_frame_ids={f.spec.id for f in fr_occ})
    qa_occ = evaluate_anim_qa(sp_occ, fr_occ, op_table=ot_occ, choreo=ch_occ)
    assert "frozen-torso-in-active-motion" in {f["code"] for f in qa_occ["findings"] if f["tier"] == "tier2_contracts"}
    cre_occ = evaluate_choreo_qa(ch_occ, sp_occ, fr_occ, op_table=ot_occ)
    assert "frozen-torso-in-active-motion" in {f["code"] for f in cre_occ["findings"] if f["tier"] == "tier2_contracts"}


def test_tree_enemy_remediated_quiet_trunk_and_b23_preserve_pass(tmp_path: Path):
    # 1. tree_enemy_remediated declares "trunk": "quiet" -> choreo PASS, anim_qa 0 Tier-2 failures
    sp_p = ROOT / "examples" / "tree_enemy_remediated" / "anims" / "claw_strike_vslice" / "spec.json"
    spec = load_spec(str(sp_p), workspace_root=str(ROOT))
    frames, ot = resolve_frames_with_trace(spec)
    choreo = load_choreography(sp_p.parent / "choreography.json", anatomy_spec=spec.anatomy_spec, valid_frame_ids={f.spec.id for f in frames})
    vp = load_visual_plan(ROOT / "examples" / "tree_enemy_remediated" / "visual_plan.json", workspace_root=str(ROOT))

    ch_rep = evaluate_choreo_qa(choreo, spec, frames)
    assert ch_rep["tier2_state"] == "PASS", ch_rep["findings"]
    assert ch_rep["tier3_state"] == "PASS", ch_rep["findings"]

    for ch_arg in (choreo, None):
        qa_rep = evaluate_anim_qa(spec, frames, op_table=ot, visual_plan=vp, choreo=ch_arg)
        t2_fails = [f for f in qa_rep["findings"] if f["tier"] == "tier2_contracts"]
        assert t2_fails == [], t2_fails
        assert not any(
            f["code"] in ("frozen-torso-in-active-motion", "single-limb-only-motion", "attack-missing-vfx-or-arc")
            for f in qa_rep["findings"]
        )
        # Only grip-contact-insufficient remains INDETERMINATE when no grip_contracts declared
        assert qa_rep["tier2_contracts"]["state"] == "INDETERMINATE"
        assert [i["check"] for i in qa_rep["indeterminate_checks"] if i["tier"] == "tier2_contracts"] == ["grip-contact-insufficient"]

    # 2. B23 remains green
    b23_p = ROOT / "evals" / "benchmark_v3" / "pilot_12" / "B23" / "spec.json"
    b23_sp = load_spec(str(b23_p), workspace_root=str(ROOT))
    b23_fr, b23_ot = resolve_frames_with_trace(b23_sp)
    b23_qa = evaluate_anim_qa(b23_sp, b23_fr, op_table=b23_ot)
    assert not any(f["tier"] == "tier2_contracts" for f in b23_qa["findings"])


# ---------------------------------------------------------------------------
# 3. High-Frame Static Inflation (AdvCase A & Idle Eye-Blink Calibration)
# ---------------------------------------------------------------------------


def test_advcase_a_high_frame_static_inflation_vs_idle_eye_blink(tmp_path: Path):
    # AdvCase A: 32x32 12f frozen walk statue (16x16=256px) toggling 2px/frame (0.78%)
    adv_dir = tmp_path / "advcase_walk"
    adv_dir.mkdir()
    g0 = Grid.blank(32, 32, PAL_CHAR)
    g0.data[8:24, 8:24] = 1  # 256px opaque body
    g0.save(str(adv_dir / "master.pgrid"))
    frames_adv = [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"}]
    for fi in range(1, 12):
        p = adv_dir / f"f{fi}.patch"
        if fi % 2 == 1:
            p.write_text("set 15,12 5\nset 16,12 5\n", encoding="utf-8")
        else:
            p.write_text("# back to base\n", encoding="utf-8")
        frames_adv.append({"id": f"f{fi}", "base": "f0", "patch": f"f{fi}.patch", "duration_ms": 100, "kind": "key"})
    (adv_dir / "spec.json").write_text(json.dumps({
        "name": "hero_walk",
        "master": "master.pgrid",
        "loop": True,
        "style": "smooth",
        "frames": frames_adv,
    }), encoding="utf-8")

    sp_adv = load_spec(str(adv_dir / "spec.json"))
    fr_adv, ot_adv = resolve_frames_with_trace(sp_adv)
    qa_adv = evaluate_anim_qa(sp_adv, fr_adv, op_table=ot_adv)
    assert any(f["code"] == "high-frame-static-inflation" for f in qa_adv["findings"])

    # Positive: gentle 12f idle with 2px eye blink passes with ZERO high-frame-static-inflation
    idle_dir = tmp_path / "gentle_idle"
    idle_dir.mkdir()
    g0.save(str(idle_dir / "master.pgrid"))
    frames_idle = [{"id": "f0", "base": "master", "duration_ms": 120, "kind": "key"}]
    for fi in range(1, 12):
        p = idle_dir / f"f{fi}.patch"
        if fi in (5, 6):
            p.write_text("set 15,12 0\nset 16,12 0\n", encoding="utf-8")
        else:
            p.write_text("# rest\n", encoding="utf-8")
        frames_idle.append({"id": f"f{fi}", "base": "f0", "patch": f"f{fi}.patch", "duration_ms": 120, "kind": "key"})
    (idle_dir / "spec.json").write_text(json.dumps({
        "name": "hero_idle",
        "master": "master.pgrid",
        "loop": True,
        "style": "smooth",
        "frames": frames_idle,
    }), encoding="utf-8")

    sp_idle = load_spec(str(idle_dir / "spec.json"))
    fr_idle, ot_idle = resolve_frames_with_trace(sp_idle)
    qa_idle = evaluate_anim_qa(sp_idle, fr_idle, op_table=ot_idle)
    assert not any(f["code"] == "high-frame-static-inflation" for f in qa_idle["findings"])

    # Positive (Important 2): 48x48 12f enclosed smooth motion: max_step_px < px_floor (8 < 11), max_vs_f0_px >= px_floor (48 >= 11)
    sm_dir = tmp_path / "enclosed_smooth"
    sm_dir.mkdir()
    gs0 = Grid.blank(48, 48, PAL_CHAR)
    gs0.data[10:38, 10:38] = 1  # 28x28 = 784px -> px_floor = int(0.015 * 784) = 11
    gs0.data[20:24, 14:20] = 2  # internal 4x6 core shifts 1px/frame inside fixed bbox
    gs0.save(str(sm_dir / "master.pgrid"))
    sm_frames = [{"id": "f0", "base": "master", "duration_ms": 90, "kind": "key"}]
    offsets = [0, 1, 2, 3, 4, 5, 6, 5, 4, 3, 2, 1]
    for fi in range(1, 12):
        dx = offsets[fi]
        lines = []
        # Reset base inner band to 1 and paint shifted 4x6 core at col 14+dx..20+dx -> 8px step delta < 11 floor!
        for y in range(20, 24):
            for x in range(14, 28):
                col = 2 if (14 + dx <= x < 20 + dx) else 1
                if (gs0.data[y, x] != col):
                    lines.append(f"set {x},{y} {col}")
        (sm_dir / f"f{fi}.patch").write_text("\n".join(lines) + "\n", encoding="utf-8")
        sm_frames.append({"id": f"f{fi}", "base": "f0", "patch": f"f{fi}.patch", "duration_ms": 90, "kind": "key"})
    (sm_dir / "spec.json").write_text(json.dumps({
        "name": "hero_walk_smooth_enclosed",
        "master": "master.pgrid",
        "loop": True,
        "style": "smooth",
        "frames": sm_frames,
    }), encoding="utf-8")
    sp_sm = load_spec(str(sm_dir / "spec.json"))
    fr_sm, ot_sm = resolve_frames_with_trace(sp_sm)
    qa_sm = evaluate_anim_qa(sp_sm, fr_sm, op_table=ot_sm)
    assert not any(f["code"] == "high-frame-static-inflation" for f in qa_sm["findings"])


# ---------------------------------------------------------------------------
# 4. Attack Missing VFX or Arc
# ---------------------------------------------------------------------------


def test_attack_missing_vfx_or_arc_negative_and_positive(tmp_path: Path):
    ws = tmp_path / "atk_ws"
    ws.mkdir()
    (ws / "pyproject.toml").write_text('[project]\nname = "atk"\n', encoding="utf-8")

    c = np.full((24, 24), TRANSPARENT, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    s = np.full((24, 24), -1, dtype=np.int16)
    c[10:20, 6:12] = 1  # torso
    p[10:20, 6:12] = 0
    s[10:20, 6:12] = 0
    c[12:15, 12:18] = 3  # arm/sword
    p[12:15, 12:18] = 1
    s[12:15, 12:18] = 1
    Grid(c, PAL_CHAR).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "sword", "vfx"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_sword", "seg_vfx"])

    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "sword": {"parent": "torso", "topology": "single", "connectivity": 8},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 16}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {"j_sw": {"child": "sword", "connectivity": 4, "min_contact_edges": 2}},
    }), encoding="utf-8")
    (ws / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "fg", "name": "FG", "z": 20, "visible": True, "opacity": 255},
            {"id": "vfx", "name": "VFX", "z": 30, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_sword": {"part": "sword", "layer": "fg", "mirror_segment": None},
            "seg_vfx": {"part": "vfx", "layer": "vfx", "mirror_segment": None, "ephemeral_vfx": True},
        },
        "underpaint_contracts": [],
    }), encoding="utf-8")

    # Negative: attack_hero with tiny 1px shift, no rotation, no VFX
    bad_dir = ws / "atk_bad"
    bad_dir.mkdir()
    (bad_dir / "f1.patch").write_text("layer fg\nmove_part sword by 1,0 --self-only\n", encoding="utf-8")
    (bad_dir / "f2.patch").write_text("layer fg\nmove_part sword by 2,0 --self-only\n", encoding="utf-8")
    (bad_dir / "f3.patch").write_text("layer fg\nmove_part sword by 1,0 --self-only\n", encoding="utf-8")
    choreo_bad = {
        "schema": CHOREO_SCHEMA,
        "spec": "spec.json",
        "anatomy": "../anatomy.json",
        "layers": "../layers.json",
        "action_class": "attack_hero",
        "motion_mode": "hybrid_discrete",
        "motion_contract": {"trajectory_kind": "arc", "body_participation_min": 0.0},
        "part_roles": {"sword": "primary_driver", "torso": "quiet"},
        "beats": [
            {"frame_id": "f0", "phase": "neutral"},
            {"frame_id": "f1", "phase": "anticipation"},
            {"frame_id": "f2", "phase": "strike"},
            {"frame_id": "f3", "phase": "recovery"},
        ],
    }
    (bad_dir / "choreography.json").write_text(json.dumps(choreo_bad), encoding="utf-8")
    (bad_dir / "spec.json").write_text(json.dumps({
        "name": "attack_hero_bad",
        "master": "../master.pgrid",
        "anatomy": "../anatomy.json",
        "layers": "../layers.json",
        "choreography": "choreography.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 90, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 90, "kind": "key"},
            {"id": "f2", "base": "f0", "patch": "f2.patch", "duration_ms": 110, "kind": "key"},
            {"id": "f3", "base": "f0", "patch": "f3.patch", "duration_ms": 90, "kind": "key"},
        ],
    }), encoding="utf-8")

    sp_b = load_spec(str(bad_dir / "spec.json"), workspace_root=str(ws))
    fr_b, ot_b = resolve_frames_with_trace(sp_b)
    qa_b = evaluate_anim_qa(sp_b, fr_b, op_table=ot_b)
    assert any(f["code"] == "attack-missing-vfx-or-arc" and f["tier"] == "tier3_heuristics" for f in qa_b["findings"])

    # Positive A: adding LINEAGE_VFX_SMEAR via vfx_smear_arc clears attack-missing-vfx-or-arc
    vfx_dir = ws / "atk_vfx"
    vfx_dir.mkdir()
    (vfx_dir / "f1.patch").write_text("layer fg\nmove_part sword by 1,0 --self-only\n", encoding="utf-8")
    (vfx_dir / "f2.patch").write_text("layer fg\nmove_part sword by 2,0 --self-only\nvfx_smear_arc 14,13 r 5 from -60 to 60 thickness 2 colors 5,6 layer vfx part vfx segment seg_vfx\n", encoding="utf-8")
    (vfx_dir / "f3.patch").write_text("vfx_clear layer vfx part vfx segment seg_vfx\n", encoding="utf-8")
    (vfx_dir / "choreography.json").write_text(json.dumps(choreo_bad), encoding="utf-8")
    (vfx_dir / "spec.json").write_text(json.dumps({
        "name": "attack_hero_vfx",
        "master": "../master.pgrid",
        "anatomy": "../anatomy.json",
        "layers": "../layers.json",
        "choreography": "choreography.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 90, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 90, "kind": "key"},
            {"id": "f2", "base": "f0", "patch": "f2.patch", "duration_ms": 110, "kind": "key"},
            {"id": "f3", "base": "f0", "patch": "f3.patch", "duration_ms": 90, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp_v = load_spec(str(vfx_dir / "spec.json"), workspace_root=str(ws))
    fr_v, ot_v = resolve_frames_with_trace(sp_v)
    qa_v = evaluate_anim_qa(sp_v, fr_v, op_table=ot_v)
    assert not any(f["code"] == "attack-missing-vfx-or-arc" for f in qa_v["findings"])

    # Positive B: significant rotation arc (35 deg) without VFX also passes
    rot_dir = ws / "atk_rot"
    rot_dir.mkdir()
    (rot_dir / "f1.patch").write_text("layer fg\nrotate_part sword by -25\n", encoding="utf-8")
    (rot_dir / "f2.patch").write_text("layer fg\nrotate_part sword by 35\n", encoding="utf-8")
    (rot_dir / "f3.patch").write_text("# recover\n", encoding="utf-8")
    (rot_dir / "choreography.json").write_text(json.dumps(choreo_bad), encoding="utf-8")
    (rot_dir / "spec.json").write_text(json.dumps({
        "name": "attack_hero_rot",
        "master": "../master.pgrid",
        "anatomy": "../anatomy.json",
        "layers": "../layers.json",
        "choreography": "choreography.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 90, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 90, "kind": "key"},
            {"id": "f2", "base": "f0", "patch": "f2.patch", "duration_ms": 110, "kind": "key"},
            {"id": "f3", "base": "f0", "patch": "f3.patch", "duration_ms": 90, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp_r = load_spec(str(rot_dir / "spec.json"), workspace_root=str(ws))
    fr_r, ot_r = resolve_frames_with_trace(sp_r)
    qa_r = evaluate_anim_qa(sp_r, fr_r, op_table=ot_r)
    assert not any(f["code"] == "attack-missing-vfx-or-arc" for f in qa_r["findings"])


# ---------------------------------------------------------------------------
# 5. Receding Limb Contrast Flat
# ---------------------------------------------------------------------------


def test_receding_limb_contrast_flat_vs_depth_separated(tmp_path: Path):
    ws = tmp_path / "limb_depth"
    ws.mkdir()
    (ws / "pyproject.toml").write_text('[project]\nname = "limb"\n', encoding="utf-8")

    # Colors: 0=torso, 1=fg limb (L*~52), 2=near-identical bg limb (L*~53, |dL|<3), 3=recessed bg limb (L*~30, |dL|>=8)
    pal = [(70, 80, 100), (130, 120, 140), (132, 123, 142), (65, 60, 75)]
    p = np.full((16, 16), -1, dtype=np.int16)
    p[3:10, 5:10] = 0   # torso
    p[7:14, 7:10] = 1   # leg_front (overlaps/touches leg_back)
    p[7:14, 5:8] = 2    # leg_back (adjacent/overlapping bbox)
    # Wait: p can only hold one part per cell in master.parts; place leg_back overlapping horizontally on rows 9..13, cols 6..8, adjacent to leg_front!
    c_flat = np.full((16, 16), TRANSPARENT, dtype=np.int16)
    c_flat[3:10, 5:10] = 0
    c_flat[7:14, 7:10] = 1
    c_flat[7:14, 5:7] = 2  # adjacent 4-conn at x=6/7 -> |dL| < 3.0!
    p[7:14, 7:10] = 1
    p[7:14, 5:7] = 2

    Grid(c_flat, pal).save(str(ws / "master_flat.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "leg_front", "leg_back"])
    anat_p = ws / "anatomy.json"
    anat_p.write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master_flat.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "leg_front": {"parent": "torso", "mirror_of": "leg_back", "topology": "single", "connectivity": 8},
            "leg_back": {"parent": "torso", "mirror_of": "leg_front", "topology": "single", "connectivity": 8},
        },
        "joints": {
            "j_lf": {"child": "leg_front", "connectivity": 4, "min_contact_edges": 2},
            "j_lb": {"child": "leg_back", "connectivity": 4, "min_contact_edges": 2},
        },
    }), encoding="utf-8")

    from pixelsmith.anatomy import load_anatomy
    anat = load_anatomy(str(anat_p), workspace_root=str(ws))
    qa_flat = evaluate_static_qa(anat.master_grid, grid_path=ws / "master_flat.pgrid", anatomy_spec=anat)
    assert any(f["code"] == "receding-limb-contrast-flat" and f["tier"] == "tier3_heuristics" for f in qa_flat["findings"])

    # Positive: |dL| >= 8.0 passes cleanly
    c_sep = c_flat.copy()
    c_sep[p == 2] = 3
    qa_sep = evaluate_static_qa(Grid(c_sep, pal), anatomy_spec=anat)
    assert not any(f["code"] == "receding-limb-contrast-flat" for f in qa_sep["findings"])

    # Regression (Minor 1): one-way mirror_of with lexically larger owner name (wing_near -> wing_far)
    ws_ow = tmp_path / "limb_oneway"
    ws_ow.mkdir()
    (ws_ow / "pyproject.toml").write_text('[project]\nname = "ow"\n', encoding="utf-8")
    p_ow = np.full((16, 16), -1, dtype=np.int16)
    p_ow[3:10, 5:10] = 0
    p_ow[7:14, 7:10] = 1  # wing_near
    p_ow[7:14, 5:7] = 2   # wing_far
    save_parts_grid(str(ws_ow / "master.parts"), p_ow, ["torso", "wing_near", "wing_far"])
    Grid(c_flat, pal).save(str(ws_ow / "master.pgrid"))
    anat_ow_p = ws_ow / "anatomy.json"
    anat_ow_p.write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "wing_near": {"parent": "torso", "mirror_of": "wing_far", "topology": "single", "connectivity": 8},
            "wing_far": {"parent": "torso", "mirror_of": "wing_near", "topology": "single", "connectivity": 8},
        },
        "joints": {
            "j_wn": {"child": "wing_near", "connectivity": 4, "min_contact_edges": 2},
            "j_wf": {"child": "wing_far", "connectivity": 4, "min_contact_edges": 2},
        },
    }), encoding="utf-8")
    from dataclasses import replace
    anat_ow = load_anatomy(str(anat_ow_p), workspace_root=str(ws_ow))
    anat_ow.parts["wing_far"] = replace(anat_ow.parts["wing_far"], mirror_of=None)
    qa_ow = evaluate_static_qa(anat_ow.master_grid, anatomy_spec=anat_ow)
    assert any(f["code"] == "receding-limb-contrast-flat" for f in qa_ow["findings"])


# ---------------------------------------------------------------------------
# 6. Scene/Background 3D Depth QA (bg-flat-depth-planes & bg-missing-ground-contact)
# ---------------------------------------------------------------------------


def _save_rgba(path: Path, arr: np.ndarray) -> str:
    Image.fromarray(arr.astype(np.uint8), mode="RGBA").save(path)
    return path.name


def test_bg_flat_depth_planes_and_missing_ground_contact(tmp_path: Path):
    h, w = 24, 32

    # 1. bg-flat-depth-planes: high-contrast striped BG (> FG contrast) triggers; atmospheric BG passes
    bg_loud = np.zeros((h, w, 4), dtype=np.uint8)
    for y in range(h):
        for x in range(w):
            bg_loud[y, x] = (20, 20, 20, 255) if (x + y) % 2 == 0 else (240, 240, 240, 255)
    bg_atmo = np.zeros((h, w, 4), dtype=np.uint8)
    for y in range(h):
        for x in range(w):
            bg_atmo[y, x] = (115, 122, 138, 255) if (x + y) % 2 == 0 else (122, 128, 144, 255)
    fg_med = np.zeros((h, w, 4), dtype=np.uint8)
    fg_med[10:24, :] = (55, 65, 80, 255)
    fg_med[10:12, :] = (110, 125, 145, 255)  # moderate FG contrast

    _save_rgba(tmp_path / "bg_loud.png", bg_loud)
    _save_rgba(tmp_path / "bg_atmo.png", bg_atmo)
    _save_rgba(tmp_path / "fg_med.png", fg_med)

    sc_flat = validate_scene_spec({
        "schema": SCENE_SCHEMA,
        "name": "flat_planes",
        "canvas": {"width": w, "height": h},
        "frames": 1,
        "layers": [
            {"id": "bg_far", "kind": "image", "z": 0, "source": "bg_loud.png", "semantic_role": "background"},
            {"id": "fg_near", "kind": "image", "z": 1, "source": "fg_med.png", "semantic_role": "foreground"},
        ],
    }, base_dir=tmp_path)
    rend_flat = render_scene_layers(sc_flat, base_dir=tmp_path)
    comp_flat, lf_flat = composite_scene_frames(sc_flat, rend_flat)
    qa_flat = evaluate_scene_qa(sc_flat, comp_flat, layer_frames=lf_flat, layer_meta=rend_flat["layer_meta"], base_dir=tmp_path)
    assert any(f["code"] == "bg-flat-depth-planes" and f["tier"] == "tier3_heuristics" for f in qa_flat["findings"])

    # Also verify check_background detects it
    pal_bg = [(20, 20, 20), (240, 240, 240), (55, 65, 80), (110, 125, 145), (115, 122, 138), (122, 128, 144)]
    g_loud = np.where((np.indices((16, 16)).sum(axis=0) % 2) == 0, 0, 1).astype(np.int16)
    g_fg = np.full((16, 16), 2, dtype=np.int16)
    g_fg[:4, :] = 3
    gw_rep = check_background([("bg", Grid(g_loud, pal_bg)), ("fg", Grid(g_fg, pal_bg))])
    assert any(f["code"] == "bg-flat-depth-planes" for f in gw_rep["tier3_heuristics"])

    # Atmospheric BG compression passes cleanly
    fg_rich = np.zeros((h, w, 4), dtype=np.uint8)
    fg_rich[10:24, :] = (25, 28, 40, 255)
    fg_rich[10:15, 4:28] = (230, 220, 190, 255)
    _save_rgba(tmp_path / "fg_rich.png", fg_rich)
    sc_atmo = validate_scene_spec({
        "schema": SCENE_SCHEMA,
        "name": "atmo_planes",
        "canvas": {"width": w, "height": h},
        "frames": 1,
        "layers": [
            {"id": "bg_far", "kind": "image", "z": 0, "source": "bg_atmo.png", "semantic_role": "background"},
            {"id": "fg_near", "kind": "image", "z": 1, "source": "fg_rich.png", "semantic_role": "foreground"},
        ],
    }, base_dir=tmp_path)
    rend_atmo = render_scene_layers(sc_atmo, base_dir=tmp_path)
    comp_atmo, lf_atmo = composite_scene_frames(sc_atmo, rend_atmo)
    qa_atmo = evaluate_scene_qa(sc_atmo, comp_atmo, layer_frames=lf_atmo, layer_meta=rend_atmo["layer_meta"], base_dir=tmp_path)
    assert not any(f["code"] == "bg-flat-depth-planes" for f in qa_atmo["findings"])

    # 2. bg-missing-ground-contact: groundless declared attachment & missing contact shadow under directional light
    ground = np.zeros((h, w, 4), dtype=np.uint8)
    ground[18:24, :] = (90, 130, 75, 255)
    crate_float = np.zeros((h, w, 4), dtype=np.uint8)
    crate_float[8:14, 10:18] = (160, 110, 70, 255)  # 4px gap above ground!
    crate_grounded = np.zeros((h, w, 4), dtype=np.uint8)
    crate_grounded[12:19, 10:18] = (160, 110, 70, 255)  # touches row 18
    _save_rgba(tmp_path / "ground.png", ground)
    _save_rgba(tmp_path / "crate_float.png", crate_float)
    _save_rgba(tmp_path / "crate_grounded.png", crate_grounded)

    vp_ground = new_visual_plan(subject="crate_scene", canvas=[w, h], light_dir="top-left")
    vp_ground["structural_attachments"] = [
        {"id": "crate_ground", "child": "crate", "parent": "ground", "relation": "grounded_on", "min_contact_px": 4, "max_gap_px": 0}
    ]
    sc_g_float = validate_scene_spec({
        "schema": SCENE_SCHEMA, "name": "g_float", "canvas": {"width": w, "height": h}, "frames": 1,
        "layers": [
            {"id": "ground", "kind": "image", "z": 0, "source": "ground.png"},
            {"id": "crate", "kind": "image", "z": 1, "source": "crate_float.png"},
        ],
    }, base_dir=tmp_path)
    r_gf = render_scene_layers(sc_g_float, base_dir=tmp_path)
    c_gf, l_gf = composite_scene_frames(sc_g_float, r_gf)
    qa_gf = evaluate_scene_qa(sc_g_float, c_gf, layer_frames=l_gf, layer_meta=r_gf["layer_meta"], visual_plan=vp_ground, base_dir=tmp_path)
    assert any(f["code"] == "bg-missing-ground-contact" and f["tier"] == "tier3_heuristics" for f in qa_gf["findings"])

    # Grounded crate touching flat ground under directional light WITHOUT cast shadow / contact band -> also warns!
    sc_g_noshad = validate_scene_spec({
        "schema": SCENE_SCHEMA, "name": "g_noshad", "canvas": {"width": w, "height": h}, "frames": 1,
        "layers": [
            {"id": "ground", "kind": "image", "z": 0, "source": "ground.png"},
            {"id": "crate", "kind": "image", "z": 1, "source": "crate_grounded.png"},
        ],
    }, base_dir=tmp_path)
    r_gns = render_scene_layers(sc_g_noshad, base_dir=tmp_path)
    c_gns, l_gns = composite_scene_frames(sc_g_noshad, r_gns)
    qa_gns = evaluate_scene_qa(sc_g_noshad, c_gns, layer_frames=l_gns, layer_meta=r_gns["layer_meta"], visual_plan=vp_ground, base_dir=tmp_path)
    assert any(f["code"] == "bg-missing-ground-contact" and f["tier"] == "tier3_heuristics" for f in qa_gns["findings"])

    # Adding a dark contact shadow band on ground right beneath/around crate clears bg-missing-ground-contact!
    ground_shad = ground.copy()
    ground_shad[18:20, 9:20] = (35, 50, 30, 255)
    _save_rgba(tmp_path / "ground_shad.png", ground_shad)
    sc_g_ok = validate_scene_spec({
        "schema": SCENE_SCHEMA, "name": "g_ok", "canvas": {"width": w, "height": h}, "frames": 1,
        "layers": [
            {"id": "ground", "kind": "image", "z": 0, "source": "ground_shad.png"},
            {"id": "crate", "kind": "image", "z": 1, "source": "crate_grounded.png"},
        ],
    }, base_dir=tmp_path)
    r_gok = render_scene_layers(sc_g_ok, base_dir=tmp_path)
    c_gok, l_gok = composite_scene_frames(sc_g_ok, r_gok)
    qa_gok = evaluate_scene_qa(sc_g_ok, c_gok, layer_frames=l_gok, layer_meta=r_gok["layer_meta"], visual_plan=vp_ground, base_dir=tmp_path)
    assert not any(f["code"] == "bg-missing-ground-contact" for f in qa_gok["findings"])


# ---------------------------------------------------------------------------
# 7. --export-scale K (OD-F Native 1x Preserved + export_{K}x/ Sidecars)
# ---------------------------------------------------------------------------


def test_export_scale_scene_and_anim_preserve_native_1x_and_reject_invalid(tmp_path: Path):
    # 1. Scene 480x270 with export_scale=4 -> native manifest & Form A/B/C stay 480x270, export_4x/ is 1920x1080
    bg = np.full((270, 480, 4), (40, 60, 90, 255), dtype=np.uint8)
    fg = np.zeros((270, 480, 4), dtype=np.uint8)
    fg[100:180, 180:300] = (210, 170, 90, 255)
    _save_rgba(tmp_path / "s_bg.png", bg)
    _save_rgba(tmp_path / "s_fg.png", fg)

    sc_raw = {
        "schema": SCENE_SCHEMA,
        "name": "hd_sidecar",
        "canvas": {"width": 480, "height": 270},
        "frames": 4,
        "duration_ms": 120,
        "loop": True,
        "layers": [
            {"id": "bg", "kind": "image", "z": 0, "source": "s_bg.png", "static": True},
            {"id": "fg", "kind": "image", "z": 1, "source": "s_fg.png", "operators": [{"kind": "oscillate", "amp_x": 3, "cycles_per_loop": 1}]},
        ],
    }
    out_sc = tmp_path / "out_scene"
    res = build_scene_package(sc_raw, out_sc, base_dir=tmp_path, export_scale=4, verify=True)
    assert res["verification"]["passed"] is True

    manifest = json.loads((out_sc / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["canvas_size"] == [480, 270]
    with Image.open(out_sc / "hd_sidecar.png") as im1x:
        assert im1x.size == (480, 270)
    with Image.open(out_sc / "composite_frames" / "000.png") as cf1x:
        assert cf1x.size == (480, 270)

    exp4 = out_sc / "export_4x"
    assert exp4.is_dir()
    with Image.open(exp4 / "hd_sidecar.png") as im4x:
        assert im4x.size == (1920, 1080)
    with Image.open(exp4 / "composite_frames" / "001.png") as cf4x:
        assert cf4x.size == (1920, 1080)
    with Image.open(exp4 / "hd_sidecar.gif") as gif4x:
        assert gif4x.size == (1920, 1080)
        assert getattr(gif4x, "n_frames", 1) == 4

    # Static scene (frames omitted -> static asset_kind) with export_scale=2 produces export_2x/{name}.png while keeping native 1x manifest
    sc_static = {
        "schema": SCENE_SCHEMA,
        "name": "hd_static",
        "canvas": {"width": 480, "height": 270},
        "layers": [{"id": "bg", "kind": "image", "z": 0, "source": "s_bg.png", "static": True}],
    }
    out_stat = tmp_path / "out_static_scene"
    res_stat = build_scene_package(sc_static, out_stat, base_dir=tmp_path, export_scale=2, verify=True)
    assert res_stat["spec"]["asset_kind"] == "static"
    assert res_stat["verification"]["passed"] is True
    with Image.open(out_stat / "hd_static.png") as s1x:
        assert s1x.size == (480, 270)
    with Image.open(out_stat / "export_2x" / "hd_static.png") as s2x:
        assert s2x.size == (960, 540)

    # verify_output_package remains PASS even with export_4x present
    assert verify_output_package(out_sc)["passed"] is True

    # Negative: export_scale=0 raises SpecError / ValueError
    with pytest.raises((SpecError, ValueError)):
        build_scene_package(sc_raw, tmp_path / "bad_sc", base_dir=tmp_path, export_scale=0)
    with pytest.raises((SpecError, ValueError)):
        build_scene_package(sc_raw, tmp_path / "bad_sc_neg", base_dir=tmp_path, export_scale=-1)

    # 2. anim.build(..., export_scale=3) on rigged layered spec + CLI --export-scale
    ws_anim, sp_anim = _make_rigged_walk_ws(tmp_path, "anim_scale_ws", n_frames=4, move_torso=True, move_arm=True)
    out_anim = tmp_path / "out_anim"
    summ = build(str(sp_anim), out_dir=str(out_anim), workspace_root=str(ws_anim), export_scale=3)
    assert verify_standalone_manifest(summ["files"]["manifest"], workspace_root=str(out_anim))["rgba_diff_px"] == 0
    anim_man = json.loads((out_anim / "manifest.json").read_text(encoding="utf-8"))
    assert anim_man["size"] == {"w": 32, "h": 32}
    with Image.open(out_anim / "frames" / "hero_walk_00.png") as f1x:
        assert f1x.size == (32, 32)
    exp3 = out_anim / "export_3x"
    assert exp3.is_dir()
    with Image.open(exp3 / "frames" / "hero_walk_00.png") as f3x:
        assert f3x.size == (96, 96)
    with Image.open(exp3 / "hero_walk.gif") as g3x:
        assert g3x.size == (96, 96)
    with Image.open(exp3 / "hero_walk.png") as s3x:
        assert s3x.size == (32 * 4 * 3, 32 * 3)

    with pytest.raises((SpecError, ValueError)):
        build(str(sp_anim), out_dir=str(tmp_path / "bad_anim"), workspace_root=str(ws_anim), export_scale=0)

    # Re-exporting K=1 removes stale export_3x directory cleanly
    summ_1x = build(str(sp_anim), out_dir=str(out_anim), workspace_root=str(ws_anim), export_scale=1)
    assert summ_1x["files"]["export_scale_dir"] is None
    assert not (out_anim / "export_3x").exists()

    # CLI flags work end-to-end
    sc_json = tmp_path / "cli_scene.json"
    sc_json.write_text(json.dumps(sc_raw), encoding="utf-8")
    out_cli_sc = tmp_path / "out_cli_scene"
    assert cli_main(["scene", "build", str(sc_json), "-o", str(out_cli_sc), "--export-scale", "2", "--json"]) == 0
    with Image.open(out_cli_sc / "export_2x" / "hd_sidecar.png") as im2x:
        assert im2x.size == (960, 540)

    out_cli_an = tmp_path / "out_cli_anim"
    assert cli_main(["anim", "build", str(sp_anim), "-o", str(out_cli_an), "--workspace-root", str(ws_anim), "--export-scale", "2", "--no-lint"]) == 0
    with Image.open(out_cli_an / "export_2x" / "hero_walk.gif") as g2x:
        assert g2x.size == (64, 64)

    # CLI rejects --export-scale < 1 cleanly with non-zero exit code
    assert cli_main(["anim", "build", str(sp_anim), "-o", str(tmp_path / "out_cli_bad_an"), "--workspace-root", str(ws_anim), "--export-scale", "0", "--no-lint"]) != 0
    assert cli_main(["scene", "build", str(sc_json), "-o", str(tmp_path / "out_cli_bad_sc"), "--export-scale", "0"]) != 0
