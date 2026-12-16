"""Task 5 TDD tests — Landmark-anchored Pass-3 2D Creative Polish DSL (`polish2d.py`), Conditions C3 & C5 + NB2."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pytest
from PIL import Image

from pixelsmith.anatomy import PART_NONE, PatchError, save_parts_grid
from pixelsmith.anim import build as anim_build, load_spec, resolve_frames_with_trace
from pixelsmith.animlint import lint_animation
from pixelsmith.cage25d import evaluate_mode_m_frame
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.layers import init_m2_frame0, load_layers, save_segments_grid
from pixelsmith.mold import MOLD_SCHEMA, load_mold_spec, solve_mold_kinematics
from pixelsmith.normal_map import FLAT_NORMAL_RGBA, verify_normal_map_parity
from pixelsmith.palette import load_palette
from pixelsmith.polish2d import POLISH_CMD_NAMES, apply_polish_patch, is_polish_command
from pixelsmith.provenance import (
    LINEAGE_LOCAL_DEFORM,
    LINEAGE_PATCH_RECOLOR,
    LINEAGE_VFX_SMEAR,
    BuildOpTable,
)
from pixelsmith.qa import evaluate_anim_qa


def _pal_lum(pal: List[Tuple[int, int, int]]) -> List[float]:
    return [0.2126 * r + 0.7152 * g + 0.0722 * b for (r, g, b) in pal]


def _make_64x64_polish_ws(
    root: Path,
    *,
    with_head: bool = True,
    with_sword: bool = True,
    with_vfx: bool = True,
    intentional_glint_xy: Optional[Tuple[int, int]] = None,
) -> Dict[str, Any]:
    """Create a clean 64x64 M2 rigged workspace for Pass-3 Polish DSL verification."""
    root.mkdir(parents=True, exist_ok=True)
    (root / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")

    h, w = 64, 64
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), PART_NONE, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)

    # Color choices from sweetie16:
    # 1: dark purple-blue outline, 2: dark red/plum shadow, 3: mid orange/rust, 4: bright yellow/gold highlight
    # 7: pale cream/white bright edge, 12: steel/cyan, 13: sky blue, 5: lime/emerald
    part_names: List[str] = ["torso"]
    seg_names: List[str] = ["seg_torso"]

    # Torso: x in [22, 43) (21px wide), y in [38, 59) (21px tall, bottom row y=58)
    c[38:59, 22:43] = 3
    c[38, 22:43] = 1
    c[58, 22:43] = 1
    c[38:59, 22] = 1
    c[38:59, 42] = 1
    c[43:54, 27:38] = 2
    c[40:44, 25:31] = 4
    p[38:59, 22:43] = 0
    s[38:59, 22:43] = 0

    parts_def: Dict[str, Any] = {
        "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.35},
    }
    joints_def: Dict[str, Any] = {}
    layers_list: List[Dict[str, Any]] = [
        {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
    ]
    segs_def: Dict[str, Any] = {
        "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
    }
    layer_base_z: Dict[str, int] = {"body": 20}
    bones_def: Dict[str, Any] = {}
    landmarks_def: Dict[str, Any] = {
        "cheek": {"xy": [38.0, 32.0], "bone": "head" if with_head else "spine:chest"},
        "tail_tip": {"xy": [48.0, 48.0], "bone": "spine:pelvis"},
    }
    mats_def: Dict[str, Any] = {
        "cloth_body": {
            "palette_chars": ["1", "2", "3", "4"],
            "surface_class": "cloth",
            "assigned_parts": ["torso"],
        },
    }

    if with_head:
        h_idx = len(part_names)
        sh_idx = len(seg_names)
        part_names.append("head")
        seg_names.append("seg_head")
        # Head: x in [27, 38) (11px wide), y in [26, 38) (12px tall; y=37 directly touches torso y=38!)
        c[26:38, 27:38] = 3
        c[26, 27:38] = 1
        c[26:38, 27] = 1
        c[26:38, 37] = 1
        if intentional_glint_xy is not None:
            gx, gy = intentional_glint_xy
            c[gy, gx] = 7
        p[26:38, 27:38] = h_idx
        s[26:38, 27:38] = sh_idx
        parts_def["head"] = {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.25}
        joints_def["j_neck"] = {"child": "head", "connectivity": 4, "min_contact_edges": 4}
        segs_def["seg_head"] = {"part": "head", "layer": "body", "mirror_segment": None}
        bones_def["head"] = {
            "parent": "spine:chest",
            "rest_xy": [32.0, 37.0],
            "tip_xy": [32.0, 26.0],
            "part": "head",
            "layer": "body",
            "kind": "soft",
        }
        mats_def["cloth_body"]["assigned_parts"].append("head")
        if intentional_glint_xy is not None:
            mats_def["cloth_body"]["palette_chars"].append("7")

    if with_sword:
        w_idx = len(part_names)
        sw_idx = len(seg_names)
        part_names.append("sword")
        seg_names.append("seg_sword")
        # Sword: x in [43, 55) (12px long), y in [40, 44) (4px thick), 4-adjacent to torso x=42
        c[40:44, 43:55] = 12
        c[40, 43:55] = 1
        c[43, 43:55] = 1
        c[41:43, 45:54] = 13
        c[41, 52:55] = 7
        p[40:44, 43:55] = w_idx
        s[40:44, 43:55] = sw_idx
        parts_def["sword"] = {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.4}
        joints_def["j_grip"] = {"child": "sword", "connectivity": 4, "min_contact_edges": 3}
        layers_list.append({"id": "fg_weapon", "name": "Weapon", "z": 30, "visible": True, "opacity": 255})
        segs_def["seg_sword"] = {"part": "sword", "layer": "fg_weapon", "mirror_segment": None}
        layer_base_z["fg_weapon"] = 30
        bones_def["sword"] = {
            "parent": "spine:chest",
            "rest_xy": [43.0, 42.0],
            "tip_xy": [54.0, 42.0],
            "part": "sword",
            "layer": "fg_weapon",
            "kind": "rigid_prop",
            "length_px": 11.0,
        }
        landmarks_def["hand"] = {"xy": [43.0, 42.0], "bone": "sword"}
        landmarks_def["sword_tip"] = {"xy": [54.0, 42.0], "bone": "sword"}
        mats_def["blade"] = {
            "palette_chars": ["1", "12", "13", "7"],
            "surface_class": "metal",
            "assigned_parts": ["sword"],
        }

    if with_vfx:
        v_idx = len(part_names)
        sv_idx = len(seg_names)
        part_names.append("vfx")
        seg_names.append("seg_vfx")
        # 1 seed pixel for vfx layer
        c[60, 60] = 5
        p[60, 60] = v_idx
        s[60, 60] = sv_idx
        parts_def["vfx"] = {"parent": None, "topology": "single", "connectivity": 8, "ephemeral_vfx": True}
        layers_list.append({"id": "vfx_fx", "name": "VFX", "z": 40, "visible": True, "opacity": 255})
        segs_def["seg_vfx"] = {"part": "vfx", "layer": "vfx_fx", "mirror_segment": None, "ephemeral_vfx": True}
        layer_base_z["vfx_fx"] = 40
        mats_def["fx_trail"] = {
            "palette_chars": ["1", "5", "7"],
            "surface_class": "cloth",
            "assigned_parts": ["vfx"],
        }

    Grid(c, pal).save(str(root / "master.pgrid"))
    save_parts_grid(str(root / "master.parts"), p, part_names)
    save_segments_grid(str(root / "master.segments"), s, seg_names)

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": parts_def,
        "joints": joints_def,
    }
    (root / "anatomy.json").write_text(json.dumps(anat_obj, indent=2), encoding="utf-8")

    layers_obj = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": layers_list,
        "segments": segs_def,
    }
    (root / "layers.json").write_text(json.dumps(layers_obj, indent=2), encoding="utf-8")

    kf_f1_bones = {}
    if with_sword:
        kf_f1_bones["sword"] = {"roll_deg": -55.0, "dx": -1.0, "dy": -6.0}
    kf_f2_bones = {}
    if with_sword:
        kf_f2_bones["sword"] = {"roll_deg": 45.0, "dx": 2.0, "dy": 4.0}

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
            "bones": bones_def,
            "landmarks": landmarks_def,
            "layer_base_z": layer_base_z,
            "torso_z_ref": 20,
        },
        "keyframes": {
            "f0": {"role": "neutral"},
            "f1": {
                "role": "anticipation",
                "spine": {"pelvis_pitch_deg": -4.0, "chest_pitch_deg": -8.0},
                **({"bones": kf_f1_bones} if kf_f1_bones else {}),
            },
            "f2": {
                "role": "breakdown_smear",
                "spine": {"pelvis_pitch_deg": 5.0, "chest_pitch_deg": 14.0, "torso_yaw_deg": -10.0},
                **({"bones": kf_f2_bones} if kf_f2_bones else {}),
            },
        },
    }
    (root / "mold.json").write_text(json.dumps(mold_obj, indent=2), encoding="utf-8")

    int_1px = (
        [{"coords": [[intentional_glint_xy[0], intentional_glint_xy[1]]], "label": "eye_glint", "part": "head"}]
        if intentional_glint_xy is not None
        else []
    )
    vp_obj = {
        "schema": "pixelsmith-visual-plan/1",
        "intent": {
            "subject": "polish knight",
            "role": "player_character_sprite",
            "viewing_scale": "1x",
            "hard_constraints": ["palette-locked", "pixel-crisp-no-aa"],
            "acceptance_criteria": ["readable silhouette"],
            "canvas": [64, 64],
        },
        "planes": {"mode": "layered", "depth_order": [], "notes": "", "layers_ref": "layers.json"},
        "anatomy": {"mode": "rigged", "parts_summary": [], "attachment_notes": "", "anatomy_ref": "anatomy.json"},
        "shape": {
            "silhouette_goal": "clear knight",
            "proportion_notes": "",
            "negative_space_cues": [],
            "key_readability_features": [],
        },
        "form": {"mode": "volumetric_2d", "primary_masses": [], "plane_breaks": []},
        "materials": mats_def,
        "palette_light": {
            "palette_source": "sweetie16",
            "light_dir": "top-left",
            "outline_mode": "selective",
            "value_hierarchy": "dark outline -> shadow -> mid -> highlight",
            "hue_shift_notes": "cool shadows, warm highlights",
        },
        "pixel_grammar": {
            "cluster_strategy": "coherent clusters",
            "dither_policy": "none",
            "intentional_1px": int_1px,
            "contour_rules": "1px dark contour",
        },
        "motion": {"mode": "animated", "anticipated_clearance_parts": []},
    }
    (root / "visual_plan.json").write_text(json.dumps(vp_obj, indent=2), encoding="utf-8")

    return {"root": root, "pal": pal, "vp": vp_obj}


def test_polish_command_predicate_and_constants():
    assert len(POLISH_CMD_NAMES) == 7
    for name in POLISH_CMD_NAMES:
        assert is_polish_command(f"{name} arg1") is True
        assert is_polish_command(f"  {name} arg1 # trailing comment") is True
    assert is_polish_command("# ground_squash torso factor 0.80 anchor_y 58") is False
    assert is_polish_command("set 1,1 2") is False
    assert is_polish_command("vfx_smear_arc center 10,10") is False


def test_ground_squash_flattens_floor_preserves_volume_and_propagates_children(tmp_path: Path):
    info = _make_64x64_polish_ws(tmp_path / "ws_gs", with_head=True, with_sword=False, with_vfx=False)
    ws = info["root"]
    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws)
    anat = lspec.anatomy_spec
    op_table = BuildOpTable("gs_test")
    st0 = init_m2_frame0(lspec, op_table=op_table)

    torso_idx = anat.part_to_idx["torso"]
    head_idx = anat.part_to_idx["head"]
    m_pre_t = st0.layer_parts["body"] == torso_idx
    m_pre_h = st0.layer_parts["body"] == head_idx
    ty0, tx0 = np.nonzero(m_pre_t)
    hy0, _hx0 = np.nonzero(m_pre_h)
    pre_h = int(ty0.max()) - int(ty0.min()) + 1
    pre_w = int(tx0.max()) - int(tx0.min()) + 1
    pre_area = int(m_pre_t.sum())
    pre_head_y_mean = float(hy0.mean())

    res = apply_polish_patch(
        st0,
        "ground_squash torso factor 0.80 anchor_y 58 children",
        lspec=lspec,
        visual_plan=info["vp"],
        op_table=op_table,
        frame_id="f1",
        source_file="f1_ov.patch",
        f0_state=st0,
    )
    st1 = res["state"]
    m_post_t = st1.layer_parts["body"] == torso_idx
    m_post_h = st1.layer_parts["body"] == head_idx
    ty1, tx1 = np.nonzero(m_post_t)
    hy1, _hx1 = np.nonzero(m_post_h)
    post_h = int(ty1.max()) - int(ty1.min()) + 1
    post_w = int(tx1.max()) - int(tx1.min()) + 1
    post_area = int(m_post_t.sum())
    post_head_y_mean = float(hy1.mean())

    # Height reduced ~20%, width widened ~25%, area preserved within <=12%, bottom anchored at y=58
    assert post_h <= int(round(pre_h * 0.85))
    assert post_w >= int(round(pre_w * 1.18))
    assert abs(post_area - pre_area) / float(pre_area) <= 0.12
    assert int(ty1.max()) == 58

    # Child head lowered cleanly and stays attached (single silhouette component, 0 detached-part)
    assert post_head_y_mean > pre_head_y_mean + 2.5
    # Verify 4-adjacent contact between head and torso
    pad_t = np.pad(m_post_t, 1, constant_values=False)
    adj_t = pad_t[:-2, 1:-1] | pad_t[2:, 1:-1] | pad_t[1:-1, :-2] | pad_t[1:-1, 2:]
    assert bool((m_post_h & adj_t).any())

    # Provenance & Condition C5 root_origin_part check
    assert any(rec.op_kind == "polish:ground_squash" for rec in op_table.ops)
    lin = st1.lineage
    assert lin is not None
    assert bool((lin.lineage_class[m_post_t] == LINEAGE_LOCAL_DEFORM).any())
    deform_t = m_post_t & (lin.lineage_class == LINEAGE_LOCAL_DEFORM)
    assert bool((lin.root_origin_part[deform_t] == torso_idx).all())

    # Run animlint & evaluate_anim_qa to confirm 0 detached-part and 0 ownership-swap-anomaly
    (ws / "f1_ov.patch").write_text("ground_squash torso factor 0.80 anchor_y 58 children\n", encoding="utf-8")
    sp_obj = {
        "name": "gs_anim",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
            {"id": "f1", "base": "f0", "override_patch": "f1_ov.patch", "kind": "key", "role": "impact_squash"},
        ],
    }
    sp_p = ws / "spec.json"
    sp_p.write_text(json.dumps(sp_obj, indent=2), encoding="utf-8")
    spec = load_spec(str(sp_p), workspace_root=str(ws))
    frames, ops = resolve_frames_with_trace(spec)
    lint_rep = lint_animation(spec, frames)
    assert not any(f.get("code") == "detached-part" for f in lint_rep["findings"])
    qa_rep = evaluate_anim_qa(spec, frames, visual_plan=info["vp"], op_table=ops)
    assert not any(f.get("code") == "ownership-swap-anomaly" for f in qa_rep["findings"])


def test_limb_smear_uses_part_ramp_fills_swept_mask_and_stays_on_palette(tmp_path: Path):
    info = _make_64x64_polish_ws(tmp_path / "ws_smear", with_head=True, with_sword=True, with_vfx=True)
    ws = info["root"]
    (ws / "f2_ov.patch").write_text("limb_smear sword style serrated edge 7\n", encoding="utf-8")

    sp_obj = {
        "name": "smear_anim",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "mold": "mold.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
            {"id": "f1", "base": "master", "kind": "key", "role": "anticipation"},
            {"id": "f2", "base": "master", "override_patch": "f2_ov.patch", "kind": "key", "role": "breakdown_smear"},
        ],
    }
    sp_p = ws / "spec.json"
    sp_p.write_text(json.dumps(sp_obj, indent=2), encoding="utf-8")
    spec = load_spec(str(sp_p), workspace_root=str(ws))
    frames, ops = resolve_frames_with_trace(spec)

    rf2 = frames[2]
    assert rf2.mold_blueprint is not None
    smear_m = rf2.mold_blueprint.smear_masks.get("sword")
    assert smear_m is not None and int(smear_m.sum()) >= 20

    st2 = rf2.m2_state
    assert st2 is not None
    sword_idx = spec.layers_spec.anatomy_spec.part_to_idx["sword"]
    w_c = st2.layer_colors["fg_weapon"]
    w_p = st2.layer_parts["fg_weapon"]

    # Smear mask filled >= 60% with sword ownership
    filled_in_smear = smear_m & (w_c >= 0) & (w_p == sword_idx)
    coverage = float(filled_in_smear.sum()) / float(smear_m.sum())
    assert coverage >= 0.60

    # Strictly within sword ramp {1, 12, 13, 7} and 0 off-palette indices
    used_cols = set(int(v) for v in np.unique(w_c[filled_in_smear]).tolist())
    assert used_cols.issubset({1, 12, 13, 7})
    assert all(0 <= c_i < len(info["pal"]) for c_i in used_cols)
    assert 7 in used_cols

    # Provenance tags: LINEAGE_LOCAL_DEFORM on part-ramp smear, LINEAGE_VFX_SMEAR on leading edge 7, op_kind="polish:limb_smear"
    assert any(rec.op_kind == "polish:limb_smear" and rec.frame_id == "f2" for rec in ops.ops)
    lin2 = rf2.lineage
    assert lin2 is not None
    assert bool((lin2.lineage_class[filled_in_smear] == LINEAGE_LOCAL_DEFORM).any())
    assert bool((lin2.lineage_class[filled_in_smear] == LINEAGE_VFX_SMEAR).any())

    # Verify qa.py:1088 emits ZERO ownership-swap-anomaly and ZERO material-color-violation
    qa_rep = evaluate_anim_qa(spec, frames, visual_plan=info["vp"], op_table=ops)
    assert not any(f.get("code") == "ownership-swap-anomaly" for f in qa_rep["findings"])
    assert not any(f.get("code") == "material-color-conservation" for f in qa_rep["findings"])

    # Also verify streaked, solid, and empty-smear graceful no-op
    lspec = spec.layers_spec
    bp_empty = rf2.mold_blueprint
    bp_zero = type(bp_empty)(**{**bp_empty.__dict__, "smear_masks": {"sword": np.zeros_like(smear_m)}})
    res_noop = apply_polish_patch(
        st2, "limb_smear sword style streaked", bp=bp_zero, lspec=lspec, op_table=ops, frame_id="f2"
    )
    assert res_noop["changed_pixels"] == 0


def test_sculpt_ribbon_supports_landmark_refs_and_relight_clusters_obeys_normal_map(tmp_path: Path):
    info = _make_64x64_polish_ws(tmp_path / "ws_rib_rel", with_head=True, with_sword=True, with_vfx=True)
    ws = info["root"]
    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws)
    mold_spec = load_mold_spec(ws / "mold.json", anatomy_spec=lspec.anatomy_spec, layers_spec=lspec)
    bps = solve_mold_kinematics(mold_spec, ["f0", "f2"], canvas_size=(64, 64))
    op_table = BuildOpTable("rib_rel")
    st0 = init_m2_frame0(lspec, op_table=op_table)
    st2 = evaluate_mode_m_frame(st0, st0, lspec, bps[1], mold_spec, op_table=op_table)

    # 1. sculpt_ribbon using @hand and @tail_tip landmarks on ephemeral vfx layer/part
    res_rib = apply_polish_patch(
        st2,
        "sculpt_ribbon @hand ctrl 46,45 to @tail_tip width 3,1 colors 5,1 layer vfx_fx part vfx --over",
        bp=bps[1],
        lspec=lspec,
        visual_plan=info["vp"],
        op_table=op_table,
        frame_id="f2",
        f0_state=st0,
    )
    st_rib = res_rib["state"]
    assert res_rib["changed_pixels"] > 0
    assert any(rec.op_kind == "polish:sculpt_ribbon" for rec in op_table.ops)

    vfx_idx = lspec.anatomy_spec.part_to_idx["vfx"]
    tx_tip, ty_tip = int(round(bps[1].landmarks_2d["tail_tip"][0])), int(round(bps[1].landmarks_2d["tail_tip"][1]))
    hx_lm, hy_lm = int(round(bps[1].landmarks_2d["hand"][0])), int(round(bps[1].landmarks_2d["hand"][1]))
    assert int(st_rib.layer_parts["vfx_fx"][ty_tip, tx_tip]) == vfx_idx
    assert int(st_rib.layer_parts["vfx_fx"][hy_lm, hx_lm]) == vfx_idx
    assert int(st_rib.layer_lineage["vfx_fx"].lineage_class[ty_tip, tx_tip]) == LINEAGE_VFX_SMEAR

    # Non-VFX sculpt_ribbon writes LINEAGE_LOCAL_DEFORM + valid root_origin_part
    res_rib_nv = apply_polish_patch(
        st0,
        "layer body\nown torso\nsculpt_ribbon 30,45 ctrl 33,47 to 36,45 width 2,1 colors 4",
        bp=bps[0],
        lspec=lspec,
        visual_plan=info["vp"],
        op_table=op_table,
        frame_id="f0",
    )
    st_nv = res_rib_nv["state"]
    torso_idx = lspec.anatomy_spec.part_to_idx["torso"]
    assert int(st_nv.layer_lineage["body"].lineage_class[45, 30]) == LINEAGE_LOCAL_DEFORM
    assert int(st_nv.layer_lineage["body"].root_origin_part[45, 30]) == torso_idx

    # 2. relight_clusters on flat-shaded torso patch with top-left light_dir & ramp 2,3,4
    st_rel_in = init_m2_frame0(lspec, op_table=op_table)
    # Set interior of torso (x=24..40, y=40..56) uniformly to mid-tone '3' while keeping outline '1'
    st_rel_in.layer_colors["body"][40:57, 24:41] = 3
    st_rel_in.recompute_composite(lspec)
    # Synthesize fresh dome normals on st_rel_in
    from pixelsmith.cage25d import synthesize_mold_normals

    bps[0].analytic_normals = synthesize_mold_normals(st_rel_in, lspec, bps[0])
    pre_c = st_rel_in.layer_colors["body"].copy()
    pre_orig = st_rel_in.layer_lineage["body"].root_origin_xy.copy()

    res_rel = apply_polish_patch(
        st_rel_in,
        "relight_clusters torso strength 0.90 light_dir top-left ramp 2,3,4",
        bp=bps[0],
        lspec=lspec,
        visual_plan=info["vp"],
        op_table=op_table,
        frame_id="f0",
    )
    st_rel = res_rel["state"]
    post_c = st_rel.layer_colors["body"]
    lums = _pal_lum(info["pal"])

    # Outline '1' preserved 100%
    outline_pre = (st_rel_in.layer_parts["body"] == torso_idx) & (pre_c == 1)
    assert bool((post_c[outline_pre] == 1).all())

    # Top-left quadrant brighter than bottom-right quadrant (strictly within {2, 3, 4})
    tl_region = post_c[40:46, 24:30]
    br_region = post_c[51:57, 35:41]
    assert set(int(v) for v in np.unique(post_c[40:57, 24:41]).tolist()).issubset({2, 3, 4})
    mean_tl = float(np.mean([lums[int(v)] for v in tl_region.ravel()]))
    mean_br = float(np.mean([lums[int(v)] for v in br_region.ravel()]))
    assert mean_tl > mean_br + 5.0
    assert 4 in tl_region
    assert 2 in br_region
    # All ramp buckets conserved (>= 1px each)
    for rc in (2, 3, 4):
        assert int((post_c == rc).sum()) >= 1

    # Provenance: op_kind="polish:relight_clusters" and LINEAGE_PATCH_RECOLOR with preserved root_origin_xy
    assert any(rec.op_kind == "polish:relight_clusters" for rec in op_table.ops)
    changed_m = (post_c != pre_c) & (st_rel.layer_parts["body"] == torso_idx)
    assert bool((st_rel.layer_lineage["body"].lineage_class[changed_m] == LINEAGE_PATCH_RECOLOR).all())
    assert bool((st_rel.layer_lineage["body"].root_origin_xy[changed_m] == pre_orig[changed_m]).all())


def test_pixel_craft_clean_removes_stray_orphans_and_jaggies_but_preserves_intentional_1px_glint(tmp_path: Path):
    glint_xy = (31, 30)
    info = _make_64x64_polish_ws(
        tmp_path / "ws_clean", with_head=True, with_sword=False, with_vfx=False, intentional_glint_xy=glint_xy
    )
    ws = info["root"]
    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws)
    anat = lspec.anatomy_spec
    torso_idx = anat.part_to_idx["torso"]
    op_table = BuildOpTable("clean_test")
    st = init_m2_frame0(lspec, op_table=op_table)

    # Inject:
    # (a) floating 1px isolated stray speck at (10, 10) owned by torso (0 same-part 8-neighbors)
    st.layer_colors["body"][10, 10] = 4
    st.layer_parts["body"][10, 10] = torso_idx
    st.layer_segments["body"][10, 10] = 0
    # (b) interior 1px stray speck at (32, 48) inside torso color 2 region
    st.layer_colors["body"][48, 32] = 7
    # (c) 1px diagonal pimple/jaggy pinch protruding from torso top-left edge at (21, 45)
    st.layer_colors["body"][45, 21] = 1
    st.layer_parts["body"][45, 21] = torso_idx
    st.layer_segments["body"][45, 21] = 0
    # (d) thin 1px tip endpoint on head/antenna at (32, 24)-(32, 25) connected to head y=26
    head_idx = anat.part_to_idx["head"]
    st.layer_colors["body"][24:26, 32] = 4
    st.layer_parts["body"][24:26, 32] = head_idx
    st.layer_segments["body"][24:26, 32] = 1
    st.recompute_composite(lspec)

    res = apply_polish_patch(
        st,
        "pixel_craft_clean all",
        lspec=lspec,
        visual_plan=info["vp"],
        op_table=op_table,
        frame_id="f0",
    )
    st_clean = res["state"]
    c_out = st_clean.layer_colors["body"]

    # Floating orphan removed, interior speck cleaned to neighbor '2', 1px pinch removed
    assert int(c_out[10, 10]) == TRANSPARENT
    assert int(c_out[48, 32]) == 2
    assert int(c_out[45, 21]) == TRANSPARENT

    # Intentional 1px eye glint AND thin 1px tip endpoint strictly preserved!
    assert int(c_out[glint_xy[1], glint_xy[0]]) == 7
    assert int(c_out[24, 32]) == 4
    assert int(c_out[25, 32]) == 4
    assert any(rec.op_kind == "polish:pixel_craft_clean" for rec in op_table.ops)


def test_exaggerate_part_stretches_toward_landmark_and_sculpt_contour_pushes_silhouette(tmp_path: Path):
    info = _make_64x64_polish_ws(tmp_path / "ws_exag", with_head=True, with_sword=True, with_vfx=False)
    ws = info["root"]
    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws)
    anat = lspec.anatomy_spec
    mold_spec = load_mold_spec(ws / "mold.json", anatomy_spec=anat, layers_spec=lspec)
    bps = solve_mold_kinematics(mold_spec, ["f0"], canvas_size=(64, 64))
    op_table = BuildOpTable("exag_sc")
    st0 = init_m2_frame0(lspec, op_table=op_table)

    # 1. exaggerate_part sword toward @sword_tip stretch 1.35
    sword_idx = anat.part_to_idx["sword"]
    pre_sw = st0.layer_parts["fg_weapon"] == sword_idx
    _sy0, sx0 = np.nonzero(pre_sw)
    pre_span_x = int(sx0.max()) - int(sx0.min()) + 1

    res_ex = apply_polish_patch(
        st0,
        "exaggerate_part sword toward @sword_tip stretch 1.35",
        bp=bps[0],
        lspec=lspec,
        visual_plan=info["vp"],
        op_table=op_table,
        frame_id="f0",
    )
    st_ex = res_ex["state"]
    post_sw = st_ex.layer_parts["fg_weapon"] == sword_idx
    _sy1, sx1 = np.nonzero(post_sw)
    post_span_x = int(sx1.max()) - int(sx1.min()) + 1
    assert post_span_x >= pre_span_x + 3
    assert any(rec.op_kind == "polish:exaggerate_part" for rec in op_table.ops)
    assert bool((st_ex.lineage.lineage_class[post_sw] == LINEAGE_LOCAL_DEFORM).any())
    assert bool((st_ex.lineage.root_origin_part[post_sw] == sword_idx).all())

    # 2. sculpt_contour head push 3,0 radius 6 at @cheek
    head_idx = anat.part_to_idx["head"]
    pre_hd = st0.layer_parts["body"] == head_idx
    _hy0, hx0 = np.nonzero(pre_hd)
    pre_max_hx = int(hx0.max())

    res_sc = apply_polish_patch(
        st0,
        "sculpt_contour head push 3,0 radius 6 at @cheek",
        bp=bps[0],
        lspec=lspec,
        visual_plan=info["vp"],
        op_table=op_table,
        frame_id="f0",
    )
    st_sc = res_sc["state"]
    post_hd = st_sc.layer_parts["body"] == head_idx
    _hy1, hx1 = np.nonzero(post_hd)
    assert int(hx1.max()) >= pre_max_hx + 2
    assert any(rec.op_kind == "polish:sculpt_contour" for rec in op_table.ops)
    deform_h = post_hd & (st_sc.lineage.lineage_class == LINEAGE_LOCAL_DEFORM)
    assert bool(deform_h.any())
    assert bool((st_sc.lineage.root_origin_part[deform_h] == head_idx).all())


def test_override_patch_mixes_polish_dsl_and_standard_ops_preserves_cursor_normals_and_line_errors(tmp_path: Path):
    # Condition C3 + Condition C5 end-to-end verification
    info = _make_64x64_polish_ws(tmp_path / "ws_mixed", with_head=True, with_sword=True, with_vfx=True)
    ws = info["root"]

    ov_txt = "\n".join([
        "# Mixed Pass-3 override_patch with stateful cursor",
        "layer fg_weapon",
        "own sword",
        "limb_smear sword style serrated edge 7",
        "set 44,41 7",
        "own -",
        "layer vfx_fx",
        "own vfx",
        "sculpt_ribbon @hand ctrl 46,45 to @tail_tip width 3,1 colors 5,1 --over",
        "ground_squash torso factor 0.85 anchor_y 58 children",
        "own -",
        "layer body",
        "own torso",
        "at 25,45",
        "44",
        "44",
    ]) + "\n"
    (ws / "f2_ov.patch").write_text(ov_txt, encoding="utf-8")

    sp_obj = {
        "name": "mixed_c3_c5",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "mold": "mold.json",
        "loop": False,
        "normal_maps": True,
        "frames": [
            {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
            {"id": "f1", "base": "master", "kind": "key", "role": "anticipation"},
            {"id": "f2", "base": "master", "override_patch": "f2_ov.patch", "kind": "key", "role": "breakdown_smear"},
        ],
    }
    sp_p = ws / "spec.json"
    sp_p.write_text(json.dumps(sp_obj, indent=2), encoding="utf-8")

    # 1. Build with normal_maps=True -> verify Condition C3 (0px alpha parity!)
    summ = anim_build(str(sp_p), out_dir=str(ws / "out_c3"), workspace_root=str(ws), normal_maps=True, trace_enabled=True)
    out_d = Path(summ["out_dir"])
    for idx in range(3):
        d_img = np.array(Image.open(out_d / "frames" / f"mixed_c3_c5_{idx:02d}.png").convert("RGBA"), dtype=np.uint8)
        n_img = np.array(Image.open(out_d / "frames" / f"mixed_c3_c5_{idx:02d}_normal.png").convert("RGBA"), dtype=np.uint8)
        assert verify_normal_map_parity(d_img, n_img, label=f"c3_f{idx}") == []

    # 2. Verify Condition C5: stateful cursor applied, lineage refreshed, exact op_table line numbers, 0 ownership-swap-anomaly
    spec = load_spec(str(sp_p), workspace_root=str(ws))
    frames, ops = resolve_frames_with_trace(spec)
    rf2 = frames[2]
    assert rf2.m2_state is not None
    assert rf2.lineage is not None
    assert rf2.mold_blueprint is not None
    n2_img = np.array(Image.open(out_d / "frames" / "mixed_c3_c5_02_normal.png").convert("RGBA"), dtype=np.uint8)
    tx_t, ty_t = int(round(rf2.mold_blueprint.landmarks_2d["tail_tip"][0])), int(round(rf2.mold_blueprint.landmarks_2d["tail_tip"][1]))
    assert tuple(int(v) for v in n2_img[ty_t, tx_t]) == FLAT_NORMAL_RGBA
    assert int(rf2.m2_state.layer_colors["body"][45, 25]) == 4
    assert int(rf2.m2_state.layer_parts["body"][45, 25]) == spec.layers_spec.anatomy_spec.part_to_idx["torso"]
    # set 44,41 7 ran on sword before ground_squash torso ... children shifted child sword by (dx, dy)
    assert 7 in set(int(v) for v in np.unique(rf2.m2_state.layer_colors["fg_weapon"]).tolist())
    # Exact line numbers recorded in op_table
    f2_ops = [rec for rec in ops.ops if rec.frame_id == "f2" and rec.source_file == "f2_ov.patch"]
    assert any(rec.op_kind == "polish:limb_smear" and rec.line_no == 4 for rec in f2_ops)
    assert any(rec.op_kind == "set" and rec.line_no == 5 for rec in f2_ops)
    assert any(rec.op_kind == "polish:sculpt_ribbon" and rec.line_no == 9 for rec in f2_ops)
    assert any(rec.op_kind == "polish:ground_squash" and rec.line_no == 10 for rec in f2_ops)
    assert any(rec.op_kind == "at" and rec.line_no == 14 for rec in f2_ops)

    qa_rep = evaluate_anim_qa(spec, frames, visual_plan=info["vp"], op_table=ops)
    assert qa_rep["tier1_invariants"]["state"] == "PASS"
    assert not any(f.get("code") == "ownership-swap-anomaly" for f in qa_rep["findings"])

    # 3. Standalone flat Grid support + crisp PatchError on M2-only part lookups
    pal = info["pal"]
    flat_arr = np.full((32, 32), TRANSPARENT, dtype=np.int16)
    flat_arr[10:26, 10:22] = 3
    flat_arr[10, 10:22] = 1
    flat_arr[25, 10:22] = 1
    flat_arr[10:26, 10] = 1
    flat_arr[10:26, 21] = 1
    flat_arr[5, 5] = 4  # stray orphan to clean
    g_flat = Grid(flat_arr, pal)
    flat_res = apply_polish_patch(
        g_flat,
        "\n".join([
            "ground_squash all factor 0.80 anchor_y 25",
            "relight_clusters all strength 0.8 light_dir top-left ramp 2,3,4",
            "sculpt_ribbon 2,2 ctrl 6,4 to 10,8 width 2,1 colors 5",
            "pixel_craft_clean all",
        ]),
    )
    g_out = flat_res["grid"]
    assert int(g_out.data[5, 5]) == TRANSPARENT
    assert int(g_out.data[8, 10]) == 5

    with pytest.raises(PatchError) as exc_flat_part:
        apply_polish_patch(g_flat, "ground_squash torso factor 0.8 anchor_y 25")
    assert re.search(r"line 1\b", str(exc_flat_part.value))

    # 4. Exact line N error reporting across bad @landmark, bad color, bad syntax
    lspec = spec.layers_spec
    st0 = init_m2_frame0(lspec)
    with pytest.raises(PatchError) as exc_lm:
        apply_polish_patch(
            st0,
            "layer body\nown torso\n# comment\nsculpt_ribbon 10,10 ctrl 12,12 to @missing_lm width 2,1 colors 5\n",
            bp=rf2.mold_blueprint,
            lspec=lspec,
        )
    assert re.search(r"line 4\b", str(exc_lm.value))
    assert exc_lm.value.code == "unknown-reference-id"

    with pytest.raises(PatchError) as exc_col:
        apply_polish_patch(
            st0,
            "layer body\nown torso\nset 25,45 ?\n",
            lspec=lspec,
        )
    assert re.search(r"line 3\b", str(exc_col.value))

    with pytest.raises(PatchError) as exc_syn:
        apply_polish_patch(
            st0,
            "ground_squash torso factor 0.85 anchor_y 58\nlayer body\nrelight_clusters torso strength 1.5\n",
            lspec=lspec,
        )
    assert re.search(r"line 3\b", str(exc_syn.value))


def test_override_patch_polish_dsl_works_in_m1_and_flat_modes(tmp_path: Path):
    # M1 mode through Pass-3 override_patch
    info = _make_64x64_polish_ws(tmp_path / "ws_m1_flat", with_head=True, with_sword=False, with_vfx=False)
    ws = info["root"]
    (ws / "f1_m1_ov.patch").write_text(
        "own torso\nground_squash torso factor 0.82 anchor_y 58 children\nset 5,5 4\nat 25,48\n44\n44\npixel_craft_clean all\n",
        encoding="utf-8",
    )
    sp_m1 = ws / "spec_m1.json"
    sp_m1.write_text(
        json.dumps(
            {
                "name": "m1_ov",
                "master": "master.pgrid",
                "anatomy": "anatomy.json",
                "loop": False,
                "frames": [
                    {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
                    {"id": "f1", "base": "f0", "override_patch": "f1_m1_ov.patch", "kind": "key", "role": "impact_squash"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    spec_m1 = load_spec(str(sp_m1), workspace_root=str(ws))
    frames_m1, ops_m1 = resolve_frames_with_trace(spec_m1)
    assert int(frames_m1[1].grid.data[5, 5]) == TRANSPARENT  # stray 1px speck cleaned
    assert int(frames_m1[1].grid.data[48, 25]) == 4  # 2x2 cluster preserved
    assert any(rec.op_kind == "polish:ground_squash" and rec.line_no == 2 for rec in ops_m1.ops)
    assert any(rec.op_kind == "set" and rec.line_no == 3 for rec in ops_m1.ops)
    assert any(rec.op_kind == "at" and rec.line_no == 4 for rec in ops_m1.ops)
    assert any(rec.op_kind == "polish:pixel_craft_clean" and rec.line_no == 7 for rec in ops_m1.ops)

    # Flat mode through Pass-3 override_patch
    (ws / "f1_flat_ov.patch").write_text(
        "ground_squash all factor 0.85 anchor_y 58\nsculpt_ribbon 10,10 ctrl 14,12 to 18,16 width 2,1 colors 5\nset 12,12 7\n",
        encoding="utf-8",
    )
    sp_flat = ws / "spec_flat.json"
    sp_flat.write_text(
        json.dumps(
            {
                "name": "flat_ov",
                "master": "master.pgrid",
                "loop": False,
                "frames": [
                    {"id": "f0", "base": "master", "kind": "key"},
                    {"id": "f1", "base": "f0", "override_patch": "f1_flat_ov.patch", "kind": "key"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    spec_flat = load_spec(str(sp_flat), workspace_root=str(ws))
    frames_flat, ops_flat = resolve_frames_with_trace(spec_flat)
    assert int(frames_flat[1].grid.data[12, 12]) == 7
    assert any(rec.op_kind == "polish:ground_squash" and rec.line_no == 1 for rec in ops_flat.ops)
    assert any(rec.op_kind == "polish:sculpt_ribbon" and rec.line_no == 2 for rec in ops_flat.ops)
    assert any(rec.op_kind == "set" and rec.line_no == 3 for rec in ops_flat.ops)


def test_polish_all_part_preserves_root_origin_part_and_updates_rigid_state(tmp_path: Path):
    from pixelsmith.anatomy import init_m1_frame0

    info = _make_64x64_polish_ws(tmp_path / "ws_all_part", with_head=True, with_sword=False, with_vfx=False)
    ws = info["root"]
    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws)
    anat = lspec.anatomy_spec
    torso_idx = anat.part_to_idx["torso"]
    head_idx = anat.part_to_idx["head"]
    op_table = BuildOpTable("all_part_test")
    st0 = init_m2_frame0(lspec, op_table=op_table)
    assert st0.rigid["torso"] is True and st0.rigid["head"] is True

    # 1. ground_squash all on M2 preserves root_origin_part == p_grid and sets rigid=False for both parts
    res_gs = apply_polish_patch(
        st0, "ground_squash all factor 0.80 anchor_y 58", lspec=lspec, visual_plan=info["vp"], op_table=op_table, f0_state=st0
    )
    st_gs = res_gs["state"]
    assert st_gs.rigid["torso"] is False
    assert st_gs.rigid["head"] is False
    p_gs = st_gs.stack.comp_part
    lin_gs = st_gs.lineage
    assert lin_gs is not None
    owned_gs = (st_gs.grid.data >= 0) & (p_gs >= 0)
    assert owned_gs.any()
    assert bool((lin_gs.root_origin_part[owned_gs] == p_gs[owned_gs]).all())
    assert bool((lin_gs.lineage_class[owned_gs] == LINEAGE_LOCAL_DEFORM).any())

    # 2. exaggerate_part all and sculpt_contour all on M2 also preserve root_origin_part and rigid=False
    res_ex = apply_polish_patch(
        st0, "exaggerate_part all toward 1,0 stretch 1.25", lspec=lspec, visual_plan=info["vp"], op_table=op_table, f0_state=st0
    )
    st_ex = res_ex["state"]
    assert st_ex.rigid["torso"] is False and st_ex.rigid["head"] is False
    owned_ex = (st_ex.grid.data >= 0) & (st_ex.stack.comp_part >= 0)
    assert bool((st_ex.lineage.root_origin_part[owned_ex] == st_ex.stack.comp_part[owned_ex]).all())

    res_sc = apply_polish_patch(
        st0, "sculpt_contour all push 2,0 radius 8 at 37,48", lspec=lspec, visual_plan=info["vp"], op_table=op_table, f0_state=st0
    )
    st_sc = res_sc["state"]
    assert st_sc.rigid["torso"] is False and st_sc.rigid["head"] is False
    owned_sc = (st_sc.grid.data >= 0) & (st_sc.stack.comp_part >= 0)
    assert bool((st_sc.lineage.root_origin_part[owned_sc] == st_sc.stack.comp_part[owned_sc]).all())

    # 3. pixel_craft_clean all erases orphan on head -> marks rigid["head"] = False
    st_orb = init_m2_frame0(lspec, op_table=op_table)
    st_orb.layer_colors["body"][10, 10] = 4
    st_orb.layer_parts["body"][10, 10] = head_idx
    st_orb.layer_segments["body"][10, 10] = 1
    st_orb.recompute_composite(lspec)
    res_cl = apply_polish_patch(
        st_orb, "pixel_craft_clean all", lspec=lspec, visual_plan=info["vp"], op_table=op_table
    )
    st_cl = res_cl["state"]
    assert int(st_cl.layer_colors["body"][10, 10]) == TRANSPARENT
    assert st_cl.rigid["head"] is False

    # 4. ground_squash all on M1 preserves root_origin_part == part_grid and rigid=False
    st_m1_0 = init_m1_frame0(anat, trace_enabled=True)
    res_m1_gs = apply_polish_patch(
        st_m1_0, "ground_squash all factor 0.80 anchor_y 58", anat=anat, visual_plan=info["vp"], op_table=op_table, f0_state=st_m1_0
    )
    st_m1 = res_m1_gs["state"]
    assert st_m1.rigid["torso"] is False and st_m1.rigid["head"] is False
    owned_m1 = (st_m1.grid.data >= 0) & (st_m1.part_grid >= 0)
    assert bool((st_m1.lineage.root_origin_part[owned_m1] == st_m1.part_grid[owned_m1]).all())
    assert int(torso_idx) != int(head_idx)


def test_intra_patch_ground_squash_refreshes_normals_and_composite_before_relight_and_clean(tmp_path: Path):
    from pixelsmith.cage25d import synthesize_mold_normals

    info = _make_64x64_polish_ws(tmp_path / "ws_intra_seam", with_head=True, with_sword=False, with_vfx=False)
    ws = info["root"]
    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws)
    mold_spec = load_mold_spec(ws / "mold.json", anatomy_spec=lspec.anatomy_spec, layers_spec=lspec)
    bps = solve_mold_kinematics(mold_spec, ["f0"], canvas_size=(64, 64))
    op_table = BuildOpTable("intra_seam")

    st0 = init_m2_frame0(lspec, op_table=op_table)
    # Uniformly shade torso interior with mid-tone '3' so relighting reflects active normals clearly
    st0.layer_colors["body"][40:57, 24:41] = 3
    st0.recompute_composite(lspec)
    bp_two = type(bps[0])(**{**bps[0].__dict__, "analytic_normals": synthesize_mold_normals(st0, lspec, bps[0])})
    bp_one = type(bps[0])(**{**bps[0].__dict__, "analytic_normals": bp_two.analytic_normals.copy()})

    # Compare two-step (squash -> recompute normals -> relight) vs single intra-patch (squash + relight)
    r_step1 = apply_polish_patch(
        st0, "ground_squash torso factor 0.65 anchor_y 58", bp=bp_two, lspec=lspec, visual_plan=info["vp"], op_table=op_table, f0_state=st0
    )
    r_step2 = apply_polish_patch(
        r_step1["state"], "relight_clusters torso strength 0.90 light_dir top ramp 2,3,4", bp=bp_two, lspec=lspec, visual_plan=info["vp"], op_table=op_table, f0_state=st0
    )
    r_single = apply_polish_patch(
        st0,
        "ground_squash torso factor 0.65 anchor_y 58\nrelight_clusters torso strength 0.90 light_dir top ramp 2,3,4",
        bp=bp_one,
        lspec=lspec,
        visual_plan=info["vp"],
        op_table=op_table,
        f0_state=st0,
    )
    assert np.array_equal(r_single["state"].grid.data, r_step2["state"].grid.data)
    assert bp_one.analytic_normals is not None
    assert np.allclose(bp_one.analytic_normals, bp_two.analytic_normals)

    # Verify intra-patch pixel_craft_clean after ground_squash sees post-squash comp_part (via intentional_clusters part exemption)
    vp_part_exempt = json.loads(json.dumps(info["vp"]))
    vp_part_exempt["pixel_grammar"]["intentional_clusters"] = [{"part": "head", "kind": "positive_feature"}]
    st_p = init_m2_frame0(lspec, op_table=op_table)
    st_p.layer_colors["body"][10, 10] = 7
    st_p.layer_parts["body"][10, 10] = lspec.anatomy_spec.part_to_idx["head"]
    st_p.layer_segments["body"][10, 10] = 1
    st_p.recompute_composite(lspec)
    res_pc_single = apply_polish_patch(
        st_p,
        "ground_squash torso factor 0.80 anchor_y 58 children\npixel_craft_clean all",
        lspec=lspec,
        visual_plan=vp_part_exempt,
        op_table=op_table,
        f0_state=st_p,
    )
    head_idx = lspec.anatomy_spec.part_to_idx["head"]
    # The shifted head glint dot moved down from y=10; its shifted location must still be preserved by refreshed part=="head" exemption!
    assert int((res_pc_single["state"].layer_parts["body"][11:18, 10] == head_idx).sum()) == 1

