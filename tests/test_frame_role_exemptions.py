"""Task 7a TDD tests — Bounded M1/M2/animlint frame-role exemptions, polish:* provenance, Condition C5, and anti-gaming."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pytest

from pixelsmith.anatomy import PART_NONE, lint_anatomy_frames, save_parts_grid
from pixelsmith.anim import AnimSpec, load_spec, resolve_frames, resolve_frames_with_trace
from pixelsmith.animlint import lint_animation
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.layers import lint_m2_frames, save_segments_grid
from pixelsmith.mold import MOLD_SCHEMA
from pixelsmith.palette import load_palette
from pixelsmith.qa import evaluate_anim_qa

ROOT = Path(__file__).resolve().parents[1]
PLAYER_RIGGED_DIR = ROOT / "examples" / "player_rigged"


def _copy_player_sword_slash(dst_ws: Path) -> Tuple[Path, Path]:
    """Copy `examples/player_rigged` + `sword_slash` into an isolated workspace."""
    dst_ws.mkdir(parents=True, exist_ok=True)
    (dst_ws / ".git").mkdir(exist_ok=True)
    for fname in (
        "master.pgrid",
        "master.parts",
        "master.segments",
        "anatomy.json",
        "layers.json",
        "visual_plan.json",
    ):
        shutil.copy2(PLAYER_RIGGED_DIR / fname, dst_ws / fname)
    shutil.copytree(PLAYER_RIGGED_DIR / "underpaint", dst_ws / "underpaint")
    anim_dst = dst_ws / "anims" / "sword_slash"
    anim_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(PLAYER_RIGGED_DIR / "anims" / "sword_slash", anim_dst)
    return dst_ws, anim_dst / "spec.json"


def _make_m1_ws(
    root: Path,
    *,
    name: str = "m1_slash",
    frames: List[Dict[str, Any]],
    patches: Dict[str, str],
    override_patches: Optional[Dict[str, str]] = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")

    h, w = 40, 40
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), PART_NONE, dtype=np.int16)

    # torso: 14x14 at x=[8..22), y=[12..26) -> 196px
    c[12:26, 8:22] = 3
    c[12, 8:22] = 1
    c[25, 8:22] = 1
    c[12:26, 8] = 1
    c[12:26, 21] = 1
    p[12:26, 8:22] = 0

    # sword: 10x4 at x=[22..32), y=[17..21) -> 40px, 4-adjacent to torso x=21
    c[17:21, 22:32] = 12
    c[17, 22:32] = 1
    c[20, 22:32] = 1
    c[18:20, 29:32] = 7
    p[17:21, 22:32] = 1

    Grid(c, pal).save(str(root / "master.pgrid"))
    save_parts_grid(str(root / "master.parts"), p, ["torso", "sword"])

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "sword": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
        },
        "joints": {
            "j_grip": {"child": "sword", "connectivity": 4, "min_contact_edges": 3},
        },
    }
    (root / "anatomy.json").write_text(json.dumps(anat_obj, indent=2), encoding="utf-8")

    for fname, txt in patches.items():
        (root / fname).write_text(txt, encoding="utf-8")
    for fname, txt in (override_patches or {}).items():
        (root / fname).write_text(txt, encoding="utf-8")

    sp_obj = {
        "name": name,
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "loop": False,
        "anchor": "none",
        "style": "snappy",
        "frames": frames,
    }
    sp_p = root / "spec.json"
    sp_p.write_text(json.dumps(sp_obj, indent=2), encoding="utf-8")
    return sp_p


def _make_10f_m2_ws(
    root: Path,
    *,
    name: str = "knight_attack",
    style: str = "smooth",
    frame_roles: Optional[Dict[str, Optional[str]]] = None,
    override_patches: Optional[Dict[str, str]] = None,
    raw_patches: Optional[Dict[str, str]] = None,
    with_mold: bool = True,
) -> Tuple[Path, Dict[str, Any]]:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")

    h, w = 64, 64
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), PART_NONE, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)

    # torso: 21x21 at x=[22..43), y=[38..59)
    c[38:59, 22:43] = 3
    c[38, 22:43] = 1
    c[58, 22:43] = 1
    c[38:59, 22] = 1
    c[38:59, 42] = 1
    c[43:54, 27:38] = 2
    c[40:44, 25:31] = 4
    p[38:59, 22:43] = 0
    s[38:59, 22:43] = 0

    # head: 11x12 at x=[27..38), y=[26..38)
    c[26:38, 27:38] = 3
    c[26, 27:38] = 1
    c[26:38, 27] = 1
    c[26:38, 37] = 1
    c[30:33, 30:35] = 2
    c[28:30, 29:32] = 4
    p[26:38, 27:38] = 1
    s[26:38, 27:38] = 1

    # sword: 12x4 at x=[43..55), y=[40..44)
    c[40:44, 43:55] = 12
    c[40, 43:55] = 1
    c[43, 43:55] = 1
    c[41:43, 45:54] = 13
    c[41, 52:55] = 7
    p[40:44, 43:55] = 2
    s[40:44, 43:55] = 2

    # vfx seed pixel
    c[60, 60] = 5
    p[60, 60] = 3
    s[60, 60] = 3

    Grid(c, pal).save(str(root / "master.pgrid"))
    save_parts_grid(str(root / "master.parts"), p, ["torso", "head", "sword", "vfx"])
    save_segments_grid(str(root / "master.segments"), s, ["seg_torso", "seg_head", "seg_sword", "seg_vfx"])

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.35},
            "head": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "sword": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.45},
            "vfx": {"parent": None, "topology": "single", "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {
            "j_neck": {"child": "head", "connectivity": 4, "min_contact_edges": 4},
            "j_grip": {"child": "sword", "connectivity": 4, "min_contact_edges": 3},
        },
    }
    (root / "anatomy.json").write_text(json.dumps(anat_obj, indent=2), encoding="utf-8")

    layers_obj = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
            {"id": "fg_weapon", "name": "Weapon", "z": 30, "visible": True, "opacity": 255},
            {"id": "vfx_fx", "name": "VFX", "z": 40, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_head": {"part": "head", "layer": "body", "mirror_segment": None},
            "seg_sword": {"part": "sword", "layer": "fg_weapon", "mirror_segment": None},
            "seg_vfx": {"part": "vfx", "layer": "vfx_fx", "mirror_segment": None, "ephemeral_vfx": True},
        },
    }
    (root / "layers.json").write_text(json.dumps(layers_obj, indent=2), encoding="utf-8")

    if with_mold:
        mold_obj = {
            "schema": MOLD_SCHEMA,
            "mode": "master_cage25d",
            "bounds_policy": "clip",
            "interpolation": "ease_in_out",
            "defaults": {"max_depth_px": 6.0, "mls_alpha": 1.5, "micro_normal_strength": 0.35},
            "rig": {
                "spine": {
                    "pelvis_xy": [32.0, 58.0],
                    "mid_xy": [32.0, 48.0],
                    "chest_xy": [32.0, 39.0],
                    "parts": ["torso"],
                    "layer": "body",
                },
                "bones": {
                    "head": {"parent": "spine:chest", "rest_xy": [32.0, 37.0], "tip_xy": [32.0, 26.0], "part": "head", "layer": "body", "kind": "soft"},
                    "sword": {"parent": "spine:chest", "rest_xy": [43.0, 42.0], "tip_xy": [54.0, 42.0], "part": "sword", "layer": "fg_weapon", "kind": "rigid_prop", "length_px": 11.0},
                },
                "landmarks": {
                    "hand": {"xy": [43.0, 42.0], "bone": "sword"},
                    "tail_tip": {"xy": [52.0, 50.0], "bone": "spine:pelvis"},
                },
                "layer_base_z": {"body": 20, "fg_weapon": 30, "vfx_fx": 40},
                "torso_z_ref": 20,
            },
            "keyframes": {
                "f0": {"role": "neutral"},
                "f3": {
                    "role": "anticipation",
                    "spine": {"pelvis_pitch_deg": -5.0, "chest_pitch_deg": -8.0},
                    "bones": {"sword": {"roll_deg": -20.0, "dx": -1.0, "dy": -2.0}},
                },
                "f4": {
                    "role": "breakdown_smear",
                    "spine": {"pelvis_pitch_deg": 6.0, "chest_pitch_deg": 14.0, "torso_yaw_deg": -10.0},
                    "bones": {"sword": {"roll_deg": 20.0, "dx": 1.0, "dy": 2.0}},
                },
                "f5": {
                    "role": "impact_squash",
                    "spine": {"pelvis_pitch_deg": 3.0, "chest_pitch_deg": 6.0},
                    "squash": {"axis_deg": 90.0, "factor": 0.90, "anchor_xy": [32.0, 58.0]},
                },
                "f9": {"role": "recovery"},
            },
        }
        (root / "mold.json").write_text(json.dumps(mold_obj, indent=2), encoding="utf-8")

    vp_obj = {
        "schema": "pixelsmith-visual-plan/1",
        "intent": {
            "subject": "knight",
            "role": "player_character_sprite",
            "viewing_scale": "1x",
            "hard_constraints": ["palette-locked", "pixel-crisp-no-aa"],
            "acceptance_criteria": ["readable silhouette"],
            "canvas": [64, 64],
        },
        "planes": {"mode": "layered", "depth_order": [], "notes": "", "layers_ref": "layers.json"},
        "anatomy": {"mode": "rigged", "parts_summary": [], "attachment_notes": "", "anatomy_ref": "anatomy.json"},
        "shape": {"silhouette_goal": "clear knight", "proportion_notes": "", "negative_space_cues": [], "key_readability_features": []},
        "form": {"mode": "volumetric_2d", "primary_masses": [], "plane_breaks": []},
        "materials": {
            "cloth_body": {"palette_chars": ["1", "2", "3", "4"], "surface_class": "cloth", "assigned_parts": ["torso", "head"]},
            "blade": {"palette_chars": ["1", "c", "d", "7"], "surface_class": "metal", "assigned_parts": ["sword"]},
            "fx_trail": {"palette_chars": ["1", "5", "7"], "surface_class": "cloth", "assigned_parts": ["vfx"]},
        },
        "palette_light": {
            "palette_source": "sweetie16",
            "light_dir": "top-left",
            "outline_mode": "selective",
            "value_hierarchy": "dark outline -> shadow -> mid -> highlight",
            "hue_shift_notes": "cool shadows",
        },
        "pixel_grammar": {"cluster_strategy": "coherent clusters", "dither_policy": "none", "intentional_1px": [], "contour_rules": "1px"},
        "motion": {"mode": "animated", "anticipated_clearance_parts": []},
    }
    (root / "visual_plan.json").write_text(json.dumps(vp_obj, indent=2), encoding="utf-8")

    role_map = frame_roles or {}
    ov_map = override_patches or {}
    raw_map = raw_patches or {}

    frames_spec: List[Dict[str, Any]] = []
    for k in range(10):
        fid = f"f{k}"
        fe: Dict[str, Any] = {
            "id": fid,
            "base": "master" if (k == 0 or with_mold) else "f0",
            "duration_ms": 120 if k in (0, 3, 4, 5, 9) else 80,
            "kind": "key" if k in (0, 3, 4, 5, 9) else "inbetween",
        }
        if fid in role_map and role_map[fid] is not None:
            fe["role"] = role_map[fid]
        if fid in raw_map:
            pname = f"{fid}.patch"
            (root / pname).write_text(raw_map[fid], encoding="utf-8")
            fe["patch"] = pname
        if fid in ov_map:
            ovname = f"{fid}_ov.patch"
            (root / ovname).write_text(ov_map[fid], encoding="utf-8")
            fe["override_patch"] = ovname
        frames_spec.append(fe)

    sp_obj: Dict[str, Any] = {
        "name": name,
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "anchor": "none",
        "style": style,
        "frames": frames_spec,
    }
    if with_mold:
        sp_obj["mold"] = "mold.json"
    sp_p = root / "spec.json"
    sp_p.write_text(json.dumps(sp_obj, indent=2), encoding="utf-8")
    return sp_p, vp_obj


# ---------------------------------------------------------------------------
# 1. Blocking #1 & F7: M2 `sword_slash` bounded frame-role exemptions
# ---------------------------------------------------------------------------


def test_m2_sword_slash_integrated_smear_clears_area_drift_and_topology_with_role_and_fails_without(tmp_path: Path):
    # Integrated smear on f3 widening sword to ~258px (3.15x of 82px <= 3.5x) across 2 components
    smear_f3_patch = "\n".join([
        "move_part torso by 1,1 --with-children --under",
        "move_part front_arm by 2,0 --self-only --over",
        "move_part back_arm by 0,0 --self-only --over",
        "move_part scarf by 0,1 --self-only --under",
        "layer fg_weapon_arm",
        "fill 41,18,22,23 .",
        "own front_arm",
        "at 41,34",
        "0233",
        "0203",
        "0220",
        "own sword",
        "at 45,32",
        "..070.............",
        ".07e08888888880...",
        "07cebbbbbbbbccc0..",
        "07cebbbbbbbbcccc0.",
        "07eeddddddeeeec0..",
        "..070000000000....",
        "fill 45,21,17,10 b --deform",
    ]) + "\n"

    # Case A: With role="breakdown_smear" on f3 (and follow_through on f4) -> clears part-area-drift, topology-change, redraw-suspected
    ws_ok, sp_ok_p = _copy_player_sword_slash(tmp_path / "ws_f7_ok")
    (sp_ok_p.parent / "f3.patch").write_text(smear_f3_patch, encoding="utf-8")
    raw_ok = json.loads(sp_ok_p.read_text(encoding="utf-8"))
    for fe in raw_ok["frames"]:
        if fe["id"] == "f3":
            fe["role"] = "breakdown_smear"
        elif fe["id"] == "f4":
            fe["role"] = "follow_through"
    sp_ok_p.write_text(json.dumps(raw_ok, indent=2), encoding="utf-8")

    sp_ok = load_spec(str(sp_ok_p), workspace_root=str(ws_ok))
    vp_ok = json.loads((ws_ok / "visual_plan.json").read_text(encoding="utf-8"))

    # Check both untraced (`resolve_frames`) and traced (`resolve_frames_with_trace` + `evaluate_anim_qa`)
    rep_untraced = lint_animation(sp_ok, resolve_frames(sp_ok))
    f3_codes_untraced = {f["code"] for f in rep_untraced["findings"] if f.get("frame") == "f3"}
    assert "part-area-drift" not in f3_codes_untraced
    assert "topology-change" not in f3_codes_untraced
    assert not any(
        f["code"] == "redraw-suspected" and ("2->3" in f["message"] or "3->4" in f["message"])
        for f in rep_untraced["findings"]
    )
    assert not any(f["code"] == "silhouette-drift" and "f3" in f["message"] for f in rep_untraced["findings"])

    fr_tr, op_tr = resolve_frames_with_trace(sp_ok)
    qa_ok = evaluate_anim_qa(sp_ok, fr_tr, op_table=op_tr, visual_plan=vp_ok)
    assert not any(f.get("code") in ("part-area-drift", "topology-change") and f.get("frame") == "f3" for f in qa_ok["findings"])
    assert not any(
        f.get("code") == "redraw-suspected" and ("2->3" in f.get("message", "") or "3->4" in f.get("message", ""))
        for f in qa_ok["findings"]
    )

    # Case B: Removing role (role=None) STILL emits part-area-drift, topology-change, and 2->3 redraw-suspected!
    ws_no_role, sp_nr_p = _copy_player_sword_slash(tmp_path / "ws_f7_no_role")
    (sp_nr_p.parent / "f3.patch").write_text(smear_f3_patch, encoding="utf-8")
    sp_nr = load_spec(str(sp_nr_p), workspace_root=str(ws_no_role))
    fr_nr, _op_nr = resolve_frames_with_trace(sp_nr)
    nr_rep = lint_animation(sp_nr, fr_nr)
    m2_nr_codes = {f["code"] for f in lint_m2_frames(sp_nr, fr_nr) if f.get("frame") == "f3"}
    assert {"part-area-drift", "topology-change"}.issubset(m2_nr_codes), m2_nr_codes
    assert any(f["code"] == "redraw-suspected" and "2->3" in f["message"] for f in nr_rep["findings"])

    # Case C: Safety cap negative test 1 — erasing sword to 0px (af == 0) on breakdown_smear STILL triggers part-area-drift
    ws_zero, sp_zero_p = _copy_player_sword_slash(tmp_path / "ws_f7_zero")
    erase_sword_f3 = "\n".join([
        "move_part torso by 1,1 --with-children --under",
        "move_part front_arm by 2,0 --self-only --over",
        "layer fg_weapon_arm",
        "fill 41,18,22,23 .",
        "own front_arm",
        "at 41,34",
        "0233",
        "0203",
        "0220",
    ]) + "\n"
    (sp_zero_p.parent / "f3.patch").write_text(erase_sword_f3, encoding="utf-8")
    raw_z = json.loads(sp_zero_p.read_text(encoding="utf-8"))
    for fe in raw_z["frames"]:
        if fe["id"] == "f3":
            fe["role"] = "breakdown_smear"
    sp_zero_p.write_text(json.dumps(raw_z, indent=2), encoding="utf-8")
    sp_z = load_spec(str(sp_zero_p), workspace_root=str(ws_zero))
    z_codes = {f["code"] for f in lint_m2_frames(sp_z, resolve_frames(sp_z)) if f.get("frame") == "f3"}
    assert "part-area-drift" in z_codes

    # Case D: Safety cap negative test 2 — inflating sword > 3.5x (> 300px) on breakdown_smear STILL triggers part-area-drift
    ws_bloat, sp_bloat_p = _copy_player_sword_slash(tmp_path / "ws_f7_bloat")
    bloat_f3 = smear_f3_patch + "fill 38,5,24,15 b --deform\n"
    (sp_bloat_p.parent / "f3.patch").write_text(bloat_f3, encoding="utf-8")
    raw_b = json.loads(sp_bloat_p.read_text(encoding="utf-8"))
    for fe in raw_b["frames"]:
        if fe["id"] == "f3":
            fe["role"] = "breakdown_smear"
    sp_bloat_p.write_text(json.dumps(raw_b, indent=2), encoding="utf-8")
    sp_b = load_spec(str(sp_bloat_p), workspace_root=str(ws_bloat))
    b_codes = {f["code"] for f in lint_m2_frames(sp_b, resolve_frames(sp_b)) if f.get("frame") == "f3"}
    assert "part-area-drift" in b_codes

    # Case E: Unrelated stationary part split into 2 components on breakdown_smear STILL triggers topology-change
    # and > 0.85 full wipeout STILL triggers redraw-suspected!
    ws_stat, sp_stat_p = _copy_player_sword_slash(tmp_path / "ws_f7_stat_split")
    stat_split_f3 = (
        "layer body\n"
        "fill 20,13,24,2 .\n"
        "layer fg_weapon_arm\n"
        "own sword\n"
        "fill 45,21,17,10 b --deform\n"
    )
    (sp_stat_p.parent / "f3.patch").write_text(stat_split_f3, encoding="utf-8")
    raw_s = json.loads(sp_stat_p.read_text(encoding="utf-8"))
    for fe in raw_s["frames"]:
        if fe["id"] == "f3":
            fe["role"] = "breakdown_smear"
    sp_stat_p.write_text(json.dumps(raw_s, indent=2), encoding="utf-8")
    sp_s = load_spec(str(sp_stat_p), workspace_root=str(ws_stat))
    fr_s, _ = resolve_frames_with_trace(sp_s)
    s_msgs = [f["message"] for f in lint_m2_frames(sp_s, fr_s) if f.get("frame") == "f3" and f.get("code") == "topology-change"]
    assert s_msgs, "unrelated stationary part split on breakdown_smear must still trigger topology-change"

    # Full > 0.85 wipeout on breakdown_smear STILL triggers redraw-suspected
    ws_wipe, sp_wipe_p = _copy_player_sword_slash(tmp_path / "ws_f7_wipe")
    wipe_f3 = (
        "layer bg_scarf_arm\nfill 0,0,64,64 .\n"
        "layer body\nfill 0,0,64,64 .\n"
        "layer fg_weapon_arm\nfill 0,0,64,64 .\n"
        "own front_arm\nfill 2,2,4,4 2 --deform\n"
    )
    (sp_wipe_p.parent / "f3.patch").write_text(wipe_f3, encoding="utf-8")
    raw_w = json.loads(sp_wipe_p.read_text(encoding="utf-8"))
    for fe in raw_w["frames"]:
        if fe["id"] == "f3":
            fe["role"] = "breakdown_smear"
    sp_wipe_p.write_text(json.dumps(raw_w, indent=2), encoding="utf-8")
    sp_w = load_spec(str(sp_wipe_p), workspace_root=str(ws_wipe))
    w_codes = [f["code"] for f in lint_animation(sp_w, resolve_frames(sp_w))["findings"]]
    assert "redraw-suspected" in w_codes


# ---------------------------------------------------------------------------
# 2. M1 parity with M2 bounds
# ---------------------------------------------------------------------------


def test_m1_frame_role_exemptions_match_m2_bounds(tmp_path: Path):
    # M1 fixture: sword is 40px at f0; sculpt_ribbon widens sword to ~105px (2.6x <= 3.5x) with 2 components
    ov_smear = "sculpt_ribbon 22,12 ctrl 30,10 to 36,14 width 3,2 colors c,7 part sword --over\n"

    # Positive: breakdown_smear clears part-area-drift & topology-change (both untraced & traced)
    sp_ok_p = _make_m1_ws(
        tmp_path / "m1_ok",
        frames=[
            {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
            {"id": "f1", "base": "f0", "override_patch": "f1_ov.patch", "kind": "key", "role": "breakdown_smear"},
        ],
        patches={},
        override_patches={"f1_ov.patch": ov_smear},
    )
    sp_ok = load_spec(str(sp_ok_p), workspace_root=str(tmp_path / "m1_ok"))
    for fr_list in (resolve_frames(sp_ok), resolve_frames_with_trace(sp_ok)[0]):
        f1_codes = {f["code"] for f in lint_anatomy_frames(sp_ok, fr_list) if f.get("frame") == "f1"}
        assert "part-area-drift" not in f1_codes
        assert "topology-change" not in f1_codes

    # Negative 1: role=None STILL triggers part-area-drift & topology-change
    sp_nr_p = _make_m1_ws(
        tmp_path / "m1_nr",
        frames=[
            {"id": "f0", "base": "master", "kind": "key"},
            {"id": "f1", "base": "f0", "override_patch": "f1_ov.patch", "kind": "key"},
        ],
        patches={},
        override_patches={"f1_ov.patch": ov_smear},
    )
    sp_nr = load_spec(str(sp_nr_p), workspace_root=str(tmp_path / "m1_nr"))
    nr_codes = {f["code"] for f in lint_anatomy_frames(sp_nr, resolve_frames_with_trace(sp_nr)[0]) if f.get("frame") == "f1"}
    assert {"part-area-drift", "topology-change"}.issubset(nr_codes), nr_codes

    # Negative 2: af == 0 (complete erasure of sword) STILL triggers part-area-drift even with breakdown_smear
    sp_zero_p = _make_m1_ws(
        tmp_path / "m1_zero",
        frames=[
            {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "kind": "key", "role": "breakdown_smear"},
        ],
        patches={"f1.patch": "fill 22,17,10,4 .\n"},
    )
    sp_zero = load_spec(str(sp_zero_p), workspace_root=str(tmp_path / "m1_zero"))
    z_codes = {f["code"] for f in lint_anatomy_frames(sp_zero, resolve_frames(sp_zero)) if f.get("frame") == "f1"}
    assert "part-area-drift" in z_codes

    # Negative 3: > 3.5x bloat (> 140px vs 40px) STILL triggers part-area-drift on breakdown_smear
    ov_bloat = "\n".join([
        "sculpt_ribbon 22,8 ctrl 30,6 to 36,10 width 5,4 colors c,7 part sword --over",
        "sculpt_ribbon 22,26 ctrl 30,28 to 36,30 width 5,4 colors c,7 part sword --over",
    ]) + "\n"
    sp_bl_p = _make_m1_ws(
        tmp_path / "m1_bloat",
        frames=[
            {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
            {"id": "f1", "base": "f0", "override_patch": "f1_ov.patch", "kind": "key", "role": "breakdown_smear"},
        ],
        patches={},
        override_patches={"f1_ov.patch": ov_bloat},
    )
    sp_bl = load_spec(str(sp_bl_p), workspace_root=str(tmp_path / "m1_bloat"))
    bl_codes = {f["code"] for f in lint_anatomy_frames(sp_bl, resolve_frames_with_trace(sp_bl)[0]) if f.get("frame") == "f1"}
    assert "part-area-drift" in bl_codes

    # Bounded impact_squash (+/-50% cap): ~35% drift passes, >50% drift fails
    ov_sq_ok = "sculpt_ribbon 24,14 ctrl 28,13 to 31,14 width 2,2 colors c part sword --over\n"
    sp_sq_ok_p = _make_m1_ws(
        tmp_path / "m1_sq_ok",
        frames=[
            {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
            {"id": "f1", "base": "f0", "override_patch": "f1_ov.patch", "kind": "key", "role": "impact_squash"},
        ],
        patches={},
        override_patches={"f1_ov.patch": ov_sq_ok},
    )
    sp_sq_ok = load_spec(str(sp_sq_ok_p), workspace_root=str(tmp_path / "m1_sq_ok"))
    sq_ok_codes = {f["code"] for f in lint_anatomy_frames(sp_sq_ok, resolve_frames_with_trace(sp_sq_ok)[0]) if f.get("frame") == "f1"}
    assert "part-area-drift" not in sq_ok_codes

    ov_sq_bad = "sculpt_ribbon 22,10 ctrl 30,8 to 36,12 width 4,3 colors c part sword --over\n"
    sp_sq_bad_p = _make_m1_ws(
        tmp_path / "m1_sq_bad",
        frames=[
            {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
            {"id": "f1", "base": "f0", "override_patch": "f1_ov.patch", "kind": "key", "role": "impact_squash"},
        ],
        patches={},
        override_patches={"f1_ov.patch": ov_sq_bad},
    )
    sp_sq_bad = load_spec(str(sp_sq_bad_p), workspace_root=str(tmp_path / "m1_sq_bad"))
    sq_bad_codes = {f["code"] for f in lint_anatomy_frames(sp_sq_bad, resolve_frames_with_trace(sp_sq_bad)[0]) if f.get("frame") == "f1"}
    assert "part-area-drift" in sq_bad_codes


# ---------------------------------------------------------------------------
# 3. Hostile Probe H3 & Condition C5: polish:* conservation & shimmer parity
# ---------------------------------------------------------------------------


def test_polish_dsl_ops_do_not_trigger_pixel_conservation_anomaly_or_deform_shimmer_with_and_without_op_table(tmp_path: Path):
    f4_ov = "\n".join([
        "layer fg_weapon",
        "own sword",
        "limb_smear sword style solid edge 7",
        "own -",
        "layer vfx_fx",
        "own vfx",
        "sculpt_ribbon @hand ctrl 46,45 to @tail_tip width 3,1 colors 5,1 --over",
        "own -",
        "layer -",
        "relight_clusters torso strength 0.8 light_dir top-left ramp 2,3,4",
        "pixel_craft_clean all",
    ]) + "\n"
    f5_ov = "\n".join([
        "ground_squash torso factor 0.82 anchor_y 58 children",
        "relight_clusters torso strength 0.6 light_dir top-left ramp 2,3,4",
        "pixel_craft_clean all",
    ]) + "\n"

    sp_p, vp = _make_10f_m2_ws(
        tmp_path / "ws_h3_clean",
        name="knight_attack",
        style="smooth",
        frame_roles={
            "f0": "neutral",
            "f3": "anticipation",
            "f4": "breakdown_smear",
            "f5": "impact_squash",
            "f6": "follow_through",
            "f9": "recovery",
        },
        override_patches={"f4": f4_ov, "f5": f5_ov},
        with_mold=True,
    )
    sp = load_spec(str(sp_p), workspace_root=str(tmp_path / "ws_h3_clean"))
    frames, ops = resolve_frames_with_trace(sp)

    rep_with_ops = evaluate_anim_qa(sp, frames, visual_plan=vp, op_table=ops)
    rep_no_ops = evaluate_anim_qa(sp, frames, visual_plan=vp, op_table=None)

    for label, rep in (("op_table=ops", rep_with_ops), ("op_table=None", rep_no_ops)):
        codes = [f["code"] for f in rep["findings"]]
        assert "pixel-conservation-anomaly" not in codes, f"{label} falsely tripped pixel-conservation-anomaly: {rep['findings']}"
        assert "deform-shimmer-budget" not in codes, f"{label} falsely tripped deform-shimmer-budget: {rep['findings']}"

    # Condition C5 parity: op_table=ops and op_table=None must yield identical tier states and code sets
    assert rep_with_ops["tier1_invariants"]["state"] == rep_no_ops["tier1_invariants"]["state"]
    assert rep_with_ops["tier2_contracts"]["state"] == rep_no_ops["tier2_contracts"]["state"]
    assert rep_with_ops["tier3_heuristics"]["state"] == rep_no_ops["tier3_heuristics"]["state"]
    assert sorted(f["code"] for f in rep_with_ops["findings"]) == sorted(f["code"] for f in rep_no_ops["findings"])

    # Negative check 1: raw unexempted set/replace recolor on stationary torso STILL triggers stationary-recolor (both op_table & None!)
    raw_recolor_patch = "\n".join([
        "layer body",
        "own torso",
        "set 28,45 4",
        "set 29,45 4",
        "set 30,45 4",
    ]) + "\n"
    sp_bad_p, vp_bad = _make_10f_m2_ws(
        tmp_path / "ws_h3_raw_recolor",
        name="knight_attack",
        style="smooth",
        frame_roles={"f0": "neutral", "f4": "breakdown_smear"},
        raw_patches={"f2": raw_recolor_patch},
        override_patches={"f4": f4_ov},
        with_mold=True,
    )
    sp_bad = load_spec(str(sp_bad_p), workspace_root=str(tmp_path / "ws_h3_raw_recolor"))
    fr_bad, ops_bad = resolve_frames_with_trace(sp_bad)
    for label, ot in (("op_table=ops", ops_bad), ("op_table=None", None)):
        rep_bad = evaluate_anim_qa(sp_bad, fr_bad, visual_plan=vp_bad, op_table=ot)
        assert any(
            f.get("code") == "pixel-conservation-anomaly" and f.get("subcode") == "stationary-recolor"
            for f in rep_bad["findings"]
        ), f"{label} missed raw stationary-recolor: {rep_bad['findings']}"

    # Negative check 2: calm/undeclared deform spam (role=None on 10f smooth) STILL triggers deform-shimmer-budget
    spam_patches: Dict[str, str] = {}
    for k in range(1, 10):
        c_ch = "2" if (k % 2 == 1) else "4"
        rows = [list(c_ch * 21) for _ in range(16)] + [list("3" * 21) for _ in range(5)]
        rows[2 + (k % 2)][2 + (k % 2)] = "c"
        rows[18][6] = "9" if (k % 2 == 1) else "3"
        rows[18][12] = "b" if (k % 2 == 1) else "3"
        spam_patches[f"f{k}"] = (
            "layer body\n"
            "deform_clear 22,38,21,21 layer body\n"
            "own torso\n"
            "at 22,38 --deform\n"
            + "\n".join("".join(r) for r in rows)
            + "\n"
        )
    sp_spam_p, vp_spam = _make_10f_m2_ws(
        tmp_path / "ws_h3_spam",
        name="knight_attack",
        style="smooth",
        frame_roles={},
        raw_patches=spam_patches,
        with_mold=False,
    )
    sp_spam = load_spec(str(sp_spam_p), workspace_root=str(tmp_path / "ws_h3_spam"))
    fr_spam, ops_spam = resolve_frames_with_trace(sp_spam)
    for ot in (ops_spam, None):
        rep_spam = evaluate_anim_qa(sp_spam, fr_spam, visual_plan=vp_spam, op_table=ot)
        assert any(f.get("code") == "deform-shimmer-budget" for f in rep_spam["findings"])


# ---------------------------------------------------------------------------
# 4. Review Focus #4: Tier-2 excessive-deform-role-ratio anti-gaming guard
# ---------------------------------------------------------------------------


def test_excessive_deform_role_ratio_blocks_qa_gaming(tmp_path: Path):
    # 1. Attack clip marking 5/10 frames (50% > 40%) as breakdown_smear -> Tier-2 FAIL excessive-deform-role-ratio
    roles_50 = {f"f{k}": "breakdown_smear" for k in range(1, 6)}
    sp_50_p, vp_50 = _make_10f_m2_ws(
        tmp_path / "ws_gaming_50",
        name="knight_attack",
        frame_roles=roles_50,
        with_mold=False,
    )
    sp_50 = load_spec(str(sp_50_p), workspace_root=str(tmp_path / "ws_gaming_50"))
    fr_50, ops_50 = resolve_frames_with_trace(sp_50)
    for ot in (ops_50, None):
        rep_50 = evaluate_anim_qa(sp_50, fr_50, visual_plan=vp_50, op_table=ot)
        assert rep_50["tier2_contracts"]["state"] == "FAIL"
        assert any(
            f.get("code") == "excessive-deform-role-ratio" and f.get("tier") == "tier2_contracts" and f.get("level") == "fail"
            for f in rep_50["findings"]
        )

    # 2. Idle clip marking even 1/6 frames as breakdown_smear -> Tier-2 FAIL excessive-deform-role-ratio
    sp_idle_p, vp_idle = _make_10f_m2_ws(
        tmp_path / "ws_gaming_idle",
        name="knight_idle",
        frame_roles={"f2": "breakdown_smear"},
        with_mold=False,
    )
    # Trim to 6 frames for exact 1/6 idle check
    raw_idle = json.loads(sp_idle_p.read_text(encoding="utf-8"))
    raw_idle["frames"] = raw_idle["frames"][:6]
    sp_idle_p.write_text(json.dumps(raw_idle, indent=2), encoding="utf-8")
    sp_idle = load_spec(str(sp_idle_p), workspace_root=str(tmp_path / "ws_gaming_idle"))
    fr_idle, ops_idle = resolve_frames_with_trace(sp_idle)
    for ot in (ops_idle, None):
        rep_idle = evaluate_anim_qa(sp_idle, fr_idle, visual_plan=vp_idle, op_table=ot)
        assert rep_idle["tier2_contracts"]["state"] == "FAIL"
        assert any(
            f.get("code") == "excessive-deform-role-ratio" and f.get("tier") == "tier2_contracts" and f.get("level") == "fail"
            for f in rep_idle["findings"]
        )

    # 3. Attack clip marking 3/10 frames (30% <= 40%) as deform roles -> 0 excessive-deform-role-ratio
    roles_30 = {"f4": "breakdown_smear", "f5": "impact_squash", "f6": "overshoot"}
    sp_30_p, vp_30 = _make_10f_m2_ws(
        tmp_path / "ws_ok_30",
        name="knight_attack",
        frame_roles=roles_30,
        with_mold=False,
    )
    sp_30 = load_spec(str(sp_30_p), workspace_root=str(tmp_path / "ws_ok_30"))
    fr_30, ops_30 = resolve_frames_with_trace(sp_30)
    rep_30 = evaluate_anim_qa(sp_30, fr_30, visual_plan=vp_30, op_table=ops_30)
    assert not any(f.get("code") == "excessive-deform-role-ratio" for f in rep_30["findings"])


# ---------------------------------------------------------------------------
# 5. Review Fix Round 1 regressions: Condition C5 clear/VFX parity & smear_masks rigid check
# ---------------------------------------------------------------------------


def test_condition_c5_polish_with_transparent_clears_and_vfx_at_parity(tmp_path: Path):
    """Condition C5 parity holds when a Polish frame combines `.` clears & VFX-layer `at`/`fill` with `relight_clusters`."""
    f4_raw = "\n".join([
        "layer body",
        "fill 2,2,2,2 .",
        "set 3,3 .",
        "replace 6 .",
        "layer vfx_fx",
        "own vfx",
        "at 57,36",
        "55",
        "55",
        "fill 57,39,2,1 7",
    ]) + "\n"
    f4_ov = "\n".join([
        "relight_clusters torso strength 0.8 light_dir top-left ramp 2,3,4",
        "pixel_craft_clean all",
    ]) + "\n"

    sp_p, vp = _make_10f_m2_ws(
        tmp_path / "ws_c5_vfx_clear",
        name="knight_attack",
        style="smooth",
        frame_roles={
            "f0": "neutral",
            "f3": "anticipation",
            "f4": "breakdown_smear",
            "f5": "impact_squash",
            "f9": "recovery",
        },
        raw_patches={"f4": f4_raw},
        override_patches={"f4": f4_ov},
        with_mold=True,
    )
    sp = load_spec(str(sp_p), workspace_root=str(tmp_path / "ws_c5_vfx_clear"))
    frames, ops = resolve_frames_with_trace(sp)

    rep_with_ops = evaluate_anim_qa(sp, frames, visual_plan=vp, op_table=ops)
    rep_no_ops = evaluate_anim_qa(sp, frames, visual_plan=vp, op_table=None)

    for label, rep in (("op_table=ops", rep_with_ops), ("op_table=None", rep_no_ops)):
        pca = [f for f in rep["findings"] if f.get("code") == "pixel-conservation-anomaly"]
        assert not pca, f"{label} falsely emitted pixel-conservation-anomaly: {pca}"
    assert rep_with_ops["tier1_invariants"]["state"] == rep_no_ops["tier1_invariants"]["state"]
    assert rep_with_ops["tier2_contracts"]["state"] == rep_no_ops["tier2_contracts"]["state"]
    assert rep_with_ops["tier3_heuristics"]["state"] == rep_no_ops["tier3_heuristics"]["state"]
    assert sorted(f["code"] for f in rep_with_ops["findings"]) == sorted(f["code"] for f in rep_no_ops["findings"])


def test_rigid_translating_part_with_smear_mask_not_exempted_from_topology_change(tmp_path: Path):
    """Purely translating rigid part with auto-populated `bp.smear_masks[part]` MUST still fail `topology-change`."""
    from pixelsmith.mold import MoldFrameBlueprint

    # M2 + mold.json: sword translates rigidly by (4, 0) on f4 (|vel| >= 2 populates bp.smear_masks["sword"])
    # and is split in two without limb_smear / --deform / MLS warp.
    f4_split_patch = "layer fg_weapon\nfill 52,40,2,4 .\n"
    ws_m2 = tmp_path / "ws_rigid_smear_m2"
    sp_p, _vp = _make_10f_m2_ws(
        ws_m2,
        name="knight_attack",
        style="smooth",
        frame_roles={"f0": "neutral", "f3": "anticipation", "f4": "breakdown_smear", "f5": "impact_squash", "f9": "recovery"},
        raw_patches={"f4": f4_split_patch},
        with_mold=True,
    )
    mold_raw = json.loads((ws_m2 / "mold.json").read_text(encoding="utf-8"))
    mold_raw["keyframes"]["f3"] = {"role": "anticipation", "bones": {"sword": {"roll_deg": 0.0, "dx": -2.0, "dy": 0.0}}}
    mold_raw["keyframes"]["f4"] = {"role": "breakdown_smear", "bones": {"sword": {"roll_deg": 0.0, "dx": 4.0, "dy": 0.0}}}
    (ws_m2 / "mold.json").write_text(json.dumps(mold_raw, indent=2), encoding="utf-8")

    sp = load_spec(str(sp_p), workspace_root=str(ws_m2))
    frames, _ops = resolve_frames_with_trace(sp)
    rf4 = next(f for f in frames if f.spec.id == "f4")
    assert rf4.mold_blueprint is not None
    assert "sword" in rf4.mold_blueprint.smear_masks and bool(np.any(rf4.mold_blueprint.smear_masks["sword"]))

    m2_topo = [
        f for f in lint_m2_frames(sp, frames)
        if f.get("frame") == "f4" and f.get("code") == "topology-change" and "'sword'" in f.get("message", "")
    ]
    assert m2_topo, "purely rigid translating sword with bp.smear_masks must NOT be exempted from topology-change"

    # M1 parity: purely translating sword + non-empty MoldFrameBlueprint.smear_masks["sword"] STILL fails topology-change
    sp_m1_p = _make_m1_ws(
        tmp_path / "ws_rigid_smear_m1",
        frames=[
            {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "kind": "key", "role": "breakdown_smear"},
        ],
        patches={"f1.patch": "move_part sword by 4,0 --self-only --over\nfill 30,17,2,4 .\n"},
    )
    sp_m1 = load_spec(str(sp_m1_p), workspace_root=str(tmp_path / "ws_rigid_smear_m1"))
    fr_m1, _ = resolve_frames_with_trace(sp_m1)
    fr_m1[1].mold_blueprint = MoldFrameBlueprint(
        frame_id="f1",
        role="breakdown_smear",
        landmarks_2d={},
        landmarks_3d={},
        spine_curve_2d=[],
        spine_flex_deg=0.0,
        layer_z_override={},
        part_transforms={"sword": {"kind": "rigid_prop", "part": "sword", "translate_xy": [4.0, 0.0]}},
        part_velocities_2d={"sword": (4.0, 0.0)},
        smear_masks={"sword": np.ones((40, 40), dtype=bool)},
        analytic_normals=None,
    )
    m1_topo = [
        f for f in lint_anatomy_frames(sp_m1, fr_m1)
        if f.get("frame") == "f1" and f.get("code") == "topology-change" and "'sword'" in f.get("message", "")
    ]
    assert m1_topo, "M1 purely rigid sword with bp.smear_masks must NOT be exempted from topology-change"
