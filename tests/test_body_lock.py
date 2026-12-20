"""Tests for Task 5: 2-Stage Body Lock (`body_lock.py`), Collision-Free `z`-Ordering,
Clean `detail_overlay` Semantics & Tier-1 `locked-body-layer-mutated`.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from conftest import ROOT
from pixelsmith.anatomy import SpecError, save_parts_grid, verify_anatomy_lock, write_anatomy_lock
from pixelsmith.anim import load_spec, resolve_frames, resolve_frames_with_trace
from pixelsmith.animlint import lint_animation
from pixelsmith.body_lock import (
    PASS2_OVERLAY_LAYERS,
    allocate_overlay_z_values,
    compute_body_layer_digests,
    lock_body_layers,
    unlock_body_layers,
    validate_body_lock_dict,
    verify_body_lock,
)
from pixelsmith.cli import main as cli_main
from pixelsmith.gate import run_gate
from pixelsmith.grid import Grid
from pixelsmith.layers import check_layers_f0, save_segments_grid
from pixelsmith.palette import CHARSET, load_palette, to_hex
from pixelsmith.qa import evaluate_anim_qa
from pixelsmith.rig25d import draft_rig25d_animation, init_rig25d
from pixelsmith.visual_plan import load_visual_plan, new_visual_plan


def _make_blender_4layer_workspace(ws: Path, clip_dir: Path) -> Path:
    """Create a minimal 4-layer Blender-style M2 stack (`vfx_back=10`, `body=20`, `detail_overlay=30`, `vfx_front=40`)."""
    clip_dir.mkdir(parents=True, exist_ok=True)
    pal = load_palette("sweetie16")[:8]
    h, w = 32, 32
    c = np.full((h, w), -1, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)
    c[10:26, 10:22] = 1
    c[12:24, 12:20] = 2
    p[10:26, 10:22] = 0
    s[10:26, 10:22] = 0

    Grid(c, pal).save(str(clip_dir / "master.pgrid"))
    part_names = ["torso", "vfx_back", "detail_overlay", "vfx_front"]
    seg_names = [f"seg_{pn}" for pn in part_names]
    save_parts_grid(str(clip_dir / "master.parts"), p, part_names)
    save_segments_grid(str(clip_dir / "master.segments"), s, seg_names)

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "vfx_back": {
                "parent": None,
                "topology": {"mode": "multi", "max_components": 32},
                "connectivity": 8,
                "ephemeral_vfx": True,
            },
            "detail_overlay": {
                "parent": None,
                "topology": {"mode": "multi", "max_components": 32},
                "connectivity": 8,
                "ephemeral_vfx": True,
            },
            "vfx_front": {
                "parent": None,
                "topology": {"mode": "multi", "max_components": 32},
                "connectivity": 8,
                "ephemeral_vfx": True,
            },
        },
        "joints": {},
    }
    anat_p = clip_dir / "anatomy.json"
    anat_p.write_text(json.dumps(anat_obj, indent=2) + "\n", encoding="utf-8")

    layers_obj = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "in_place_same_layer",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "vfx_back", "name": "VFX Back", "z": 10, "visible": True, "opacity": 255},
            {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
            {"id": "detail_overlay", "name": "Detail Overlay", "z": 30, "visible": True, "opacity": 255},
            {"id": "vfx_front", "name": "VFX Front", "z": 40, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_vfx_back": {"part": "vfx_back", "layer": "vfx_back", "mirror_segment": None, "ephemeral_vfx": True},
            "seg_detail_overlay": {
                "part": "detail_overlay",
                "layer": "detail_overlay",
                "mirror_segment": None,
                "ephemeral_vfx": True,
            },
            "seg_vfx_front": {"part": "vfx_front", "layer": "vfx_front", "mirror_segment": None, "ephemeral_vfx": True},
        },
        "underpaint_contracts": [],
    }
    layers_p = clip_dir / "layers.json"
    layers_p.write_text(json.dumps(layers_obj, indent=2) + "\n", encoding="utf-8")

    (clip_dir / "f1.patch").write_text("# subtle shift\nmove_part torso by 0,-1 --self-only\n", encoding="utf-8")
    spec_obj = {
        "name": "blender_4layer_idle",
        "pipeline_mode": "hybrid_3d_2d",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "style": "limited",
        "loop": False,
        "anchor": "bottom",
        "ground_policy": "fixed_floor",
        "ground_y": 25,
        "root_motion": False,
        "ppu": 16,
        "pivot": "bottom",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 120, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 120, "kind": "key"},
        ],
    }
    spec_p = clip_dir / "spec.json"
    spec_p.write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")

    vp_obj = new_visual_plan(
        subject="blender 4layer",
        canvas=[w, h],
        palette_source=",".join(to_hex(col) for col in pal),
        light_dir="top-left",
        outline_mode="selective",
        plane_mode="layered",
        anatomy_mode="rigged",
        form_mode="volumetric_2d",
        motion_mode="animated",
        materials={
            "body": {"surface_class": "leather", "palette_chars": ["0", "1", "2"], "assigned_parts": ["torso"]},
        },
        anatomy_ref="anatomy.json",
        layers_ref="layers.json",
    )
    vp_obj["planes"]["depth_order"] = ["vfx_back", "body", "detail_overlay", "vfx_front"]
    (clip_dir / "visual_plan.json").write_text(json.dumps(vp_obj, indent=2) + "\n", encoding="utf-8")

    write_anatomy_lock(str(anat_p), workspace_root=ws, layers_path=str(layers_p))
    return spec_p


def _draft_rig25d_attack(ws: Path, out_dir: Path) -> Path:
    rig_p = ws / "rig.json"
    rig_doc = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rig_p.write_text(json.dumps(rig_doc, indent=2) + "\n", encoding="utf-8")
    rep = draft_rig25d_animation(rig_p, action="attack", out_dir=out_dir, frames=12)
    return Path(rep["spec"])


def test_lock_body_on_rig25d_output_avoids_z40_collision_and_syncs_visual_plan_and_lock(tmp_path: Path):
    assert PASS2_OVERLAY_LAYERS == ("vfx_back", "detail_overlay", "vfx_front")

    ws = tmp_path / "ws_rig"
    ws.mkdir()
    (ws / ".git").mkdir()
    out_dir = ws / "attack"
    spec_p = _draft_rig25d_attack(ws, out_dir)

    # First lock on rig25d (which already has vfx at z=40!)
    res = lock_body_layers(spec_p, workspace_root=ws)
    assert res["locked_layers"] == ["limbs_back", "torso_core", "limbs_front"]
    assert res["overlay_layers_added"] == ["vfx_back", "detail_overlay", "vfx_front"]
    assert res["frames_locked"] == 12
    assert res["anatomy_lock_resigned"] is True
    assert [it["z"] for it in res["layer_z_order"]] == [5, 10, 20, 30, 35, 40, 50]
    assert [it["id"] for it in res["layer_z_order"]] == [
        "vfx_back",
        "limbs_back",
        "torso_core",
        "limbs_front",
        "detail_overlay",
        "vfx",
        "vfx_front",
    ]

    # Distinct ephemeral_vfx parts in anatomy.json (Condition C2b)
    anat_raw = json.loads((out_dir / "anatomy.json").read_text(encoding="utf-8"))
    for ov in PASS2_OVERLAY_LAYERS:
        assert ov in anat_raw["parts"]
        assert anat_raw["parts"][ov]["ephemeral_vfx"] is True
        assert anat_raw["parts"][ov]["parent"] is None

    # visual_plan.json depth_order synced & valid
    vp_loaded = load_visual_plan(str(out_dir / "visual_plan.json"), workspace_root=ws)
    assert vp_loaded["planes"]["depth_order"] == [
        "vfx_back",
        "limbs_back",
        "torso_core",
        "limbs_front",
        "detail_overlay",
        "vfx",
        "vfx_front",
    ]

    # Policy B anatomy.lock.json verifies cleanly
    verify_anatomy_lock(str(spec_p), workspace_root=ws)

    # check_layers_f0 passes with zero duplicate-layer-z
    chk = check_layers_f0(str(out_dir / "layers.json"), workspace_root=ws)
    assert chk["ok"] is True
    assert chk["layers"] == 7

    # resolve_frames + evaluate_anim_qa Tier-1 PASS
    spec = load_spec(str(spec_p), workspace_root=str(ws))
    frames, op_table = resolve_frames_with_trace(spec)
    qa = evaluate_anim_qa(spec, frames, op_table=op_table, visual_plan=vp_loaded)
    assert qa["tier1_invariants"]["state"] == "PASS"
    assert verify_body_lock(spec, frames) == []

    # Idempotency on second run on rig25d
    layers_before = (out_dir / "layers.json").read_text(encoding="utf-8")
    anat_before = (out_dir / "anatomy.json").read_text(encoding="utf-8")
    res2 = lock_body_layers(spec_p, workspace_root=ws)
    assert res2["overlay_layers_added"] == []
    assert res2["anatomy_lock_resigned"] is False
    assert res2["layer_z_order"] == res["layer_z_order"]
    assert (out_dir / "layers.json").read_text(encoding="utf-8") == layers_before
    assert (out_dir / "anatomy.json").read_text(encoding="utf-8") == anat_before

    # Idempotency on Blender 4-layer stack (vfx_back=10, body=20, detail_overlay=30, vfx_front=40)
    bl_dir = ws / "blender_clip"
    bl_spec_p = _make_blender_4layer_workspace(ws, bl_dir)
    bl_layers_before = (bl_dir / "layers.json").read_text(encoding="utf-8")
    bl_anat_before = (bl_dir / "anatomy.json").read_text(encoding="utf-8")
    bl_res = lock_body_layers(bl_spec_p, workspace_root=ws)
    assert bl_res["locked_layers"] == ["body"]
    assert bl_res["overlay_layers_added"] == []
    assert bl_res["anatomy_lock_resigned"] is False
    assert [it["z"] for it in bl_res["layer_z_order"]] == [10, 20, 30, 40]
    assert (bl_dir / "layers.json").read_text(encoding="utf-8") == bl_layers_before
    assert (bl_dir / "anatomy.json").read_text(encoding="utf-8") == bl_anat_before
    verify_anatomy_lock(str(bl_spec_p), workspace_root=ws)

    # Direct unit tests of allocate_overlay_z_values (tight gap + no front VFX)
    tight_layers, tight_z = allocate_overlay_z_values(
        [
            {"id": "body", "name": "Body", "z": 30, "visible": True, "opacity": 255},
            {"id": "vfx", "name": "VFX", "z": 31, "visible": True, "opacity": 255},
        ],
        is_vfx_fn=lambda lid: lid == "vfx",
    )
    tight_zs = [l["z"] for l in tight_layers]
    assert len(tight_zs) == len(set(tight_zs))
    assert tight_zs == sorted(tight_zs)
    assert tight_z["vfx_back"] < 30 < tight_z["detail_overlay"] < dict((l["id"], l["z"]) for l in tight_layers)["vfx"] < tight_z["vfx_front"]
    assert tight_z["detail_overlay"] == 35

    no_vfx_layers, no_vfx_z = allocate_overlay_z_values(
        [
            {"id": "limbs_back", "name": "Limbs Back", "z": 10, "visible": True, "opacity": 255},
            {"id": "torso_core", "name": "Torso Core", "z": 20, "visible": True, "opacity": 255},
            {"id": "limbs_front", "name": "Limbs Front", "z": 30, "visible": True, "opacity": 255},
        ],
        is_vfx_fn=lambda lid: False,
    )
    assert no_vfx_z == {"vfx_back": 5, "detail_overlay": 40, "vfx_front": 50}
    assert [l["z"] for l in no_vfx_layers] == [5, 10, 20, 30, 40, 50]


def test_detail_overlay_isolated_from_vfx_clear_attack_qa_overlap_and_ground_plane(tmp_path: Path):
    ws = tmp_path / "ws_detail"
    ws.mkdir()
    (ws / ".git").mkdir()
    out_dir = ws / "attack_iso"
    spec_p = _draft_rig25d_attack(ws, out_dir)

    # Strip rig25d's Pass-1 vfx_* smear commands so we control exact VFX / detail_overlay content
    for k in range(1, 12):
        pp = out_dir / f"f{k}.patch"
        kept = [ln for ln in pp.read_text(encoding="utf-8").splitlines() if not ln.strip().startswith("vfx_")]
        pp.write_text("\n".join(kept) + "\n", encoding="utf-8")

    # Lock body layers (adds vfx_back=5, detail_overlay=35, vfx_front=50)
    lock_body_layers(spec_p, workspace_root=ws)
    spec0 = load_spec(str(spec_p), workspace_root=str(ws))
    frames0 = resolve_frames(spec0)
    f0_mask = frames0[0].grid.data >= 0
    ys0, xs0 = np.nonzero(f0_mask)
    f0_x0, f0_x1 = int(xs0.min()), int(xs0.max())
    f0_y0, f0_y1 = int(ys0.min()), int(ys0.max())
    ground_y = int(spec0.ground_y)
    assert ground_y < 63

    # Pick a body palette color NOT in rig25d's 3-color vfx ramp to prove Condition C2b avoids material-color-violation
    vp = load_visual_plan(str(out_dir / "visual_plan.json"), workspace_root=ws)
    vfx_ramp_chars = set(vp["materials"]["vfx"]["palette_chars"])
    non_vfx_char = next(ch for ch in vp["materials"]["torso"]["palette_chars"] if ch not in vfx_ramp_chars)
    vfx_char = vp["materials"]["vfx"]["palette_chars"][0]

    # Save clean baseline patches after Pass-1 strip
    base_patches = {k: (out_dir / f"f{k}.patch").read_text(encoding="utf-8") for k in range(1, 12)}

    # Build a 10x10 interior detail_overlay block strictly inside f0_bb (100px >> req_vfx_px)
    det_x0 = f0_x0 + max(1, (f0_x1 - f0_x0 - 10) // 2)
    det_y0 = f0_y0 + max(1, (f0_y1 - f0_y0 - 10) // 2)
    det_x1 = min(f0_x1, det_x0 + 9)
    det_y1 = min(min(f0_y1, ground_y), det_y0 + 9)
    det_block_lines = [
        "own -",
        "layer detail_overlay",
        "own detail_overlay",
        f"at {det_x0},{det_y0}",
        *[non_vfx_char * (det_x1 - det_x0 + 1) for _ in range(det_y1 - det_y0 + 1)],
        "",
    ]

    # --- Check 1: Goodhart loophole CLOSED (only interior detail_overlay -> STILL fails attack-missing-smear-trail) ---
    # Also paint detail_overlay on f6 and test unqualified `vfx_clear` vs explicit `vfx_clear detail_overlay` on f7/f8!
    (out_dir / "f6.patch").write_text(base_patches[6] + "\n" + "\n".join(det_block_lines), encoding="utf-8")
    spec_gh = load_spec(str(spec_p), workspace_root=str(ws))
    frames_gh, opt_gh = resolve_frames_with_trace(spec_gh)
    qa_gh = evaluate_anim_qa(spec_gh, frames_gh, op_table=opt_gh, visual_plan=vp)
    gh_codes = {f["code"] for f in qa_gh["findings"]}
    assert "attack-missing-smear-trail" in gh_codes
    assert "material-color-violation" not in gh_codes  # Condition C2b
    assert qa_gh["tier1_invariants"]["state"] == "PASS"

    # --- Check 2: Overlap + vfx_clear isolation + attack-cramped-reach (Condition C2a & C2d) ---
    # Paint 100 interior detail_overlay pixels + 24 outward detail_overlay-overlapped pixels on f6,
    # AND paint vfx_front smear overlapping 20 of those detail_overlay pixels + 10 non-overlapping outward pixels!
    # Total vfx_front = 30px (only 4px inside f0_bb -> trapped_ratio = 4/30 = 0.133 <= 0.75,
    # outward extension >= 10px >> req_ext).
    # If detail_overlay leaked into vfx_masks: trapped_ratio > 0.75 -> FALSE attack-cramped-reach!
    # If overlap wrongly masked out vfx_front: remaining vfx_front = 10px < req_vfx_px -> FALSE attack-missing-smear-trail!
    out_x0 = min(63 - 10, f0_x1 + 1)
    out_y0 = max(2, min(ground_y - 6, det_y0))
    # Overlap region outside f0_bb: 5 cols x 4 rows = 20px painted on BOTH detail_overlay and vfx_front
    # Extra vfx_front outside f0_bb (non-overlapping): 5 cols x 2 rows = 10px right below overlap
    # Plus 4px of vfx_front overlapping interior detail_overlay inside f0_bb
    f6_overlap_lines = [
        *det_block_lines,
        # Paint 20px on detail_overlay in the outward zone where vfx_front will overlap it
        "own -",
        "layer detail_overlay",
        "own detail_overlay",
        f"at {out_x0},{out_y0}",
        *[non_vfx_char * 5 for _ in range(4)],
        "",
        # Paint vfx_front: 4px inside f0_bb overlapping detail_overlay, 20px outside overlapping detail_overlay,
        # and 10px outside NOT overlapping detail_overlay (34px total, 4 inside -> trapped=11.8%)
        "own -",
        "layer vfx_front",
        "own vfx_front",
        f"at {det_x0},{det_y0}",
        vfx_char * 4,
        "",
        f"at {out_x0},{out_y0}",
        *[vfx_char * 5 for _ in range(6)],
        "",
    ]
    (out_dir / "f6.patch").write_text(base_patches[6] + "\n" + "\n".join(f6_overlap_lines), encoding="utf-8")
    # f7: unqualified `vfx_clear` MUST clear vfx_front while leaving detail_overlay 100% intact!
    (out_dir / "f7.patch").write_text(base_patches[7] + "\nvfx_clear\n", encoding="utf-8")
    # f8: explicit `vfx_clear detail_overlay` MUST clear detail_overlay completely!
    (out_dir / "f8.patch").write_text(base_patches[8] + "\nvfx_clear detail_overlay\n", encoding="utf-8")

    spec_ov = load_spec(str(spec_p), workspace_root=str(ws))
    frames_ov, opt_ov = resolve_frames_with_trace(spec_ov)
    by_id = {rf.spec.id: rf for rf in frames_ov}

    # Verify vfx_clear isolation across f6 -> f7 -> f8
    det_f6 = by_id["f6"].m2_state.layer_colors["detail_overlay"]
    vfx_f6 = by_id["f6"].m2_state.layer_colors["vfx_front"]
    det_f7 = by_id["f7"].m2_state.layer_colors["detail_overlay"]
    vfx_f7 = by_id["f7"].m2_state.layer_colors["vfx_front"]
    det_f8 = by_id["f8"].m2_state.layer_colors["detail_overlay"]
    assert int((det_f6 >= 0).sum()) >= 100
    assert int((vfx_f6 >= 0).sum()) == 34
    assert int((vfx_f7 >= 0).sum()) == 0  # unqualified vfx_clear cleared vfx_front!
    assert np.array_equal(det_f7, det_f6)  # detail_overlay 100% untouched!
    assert int((det_f8 >= 0).sum()) == 0  # explicit `vfx_clear detail_overlay` cleared detail_overlay!

    # Verify Condition C2a QA outcomes (neither missing-smear nor cramped-reach!)
    qa_ov = evaluate_anim_qa(spec_ov, frames_ov, op_table=opt_ov, visual_plan=vp)
    ov_codes = {f["code"] for f in qa_ov["findings"]}
    assert "attack-missing-smear-trail" not in ov_codes
    assert "attack-cramped-reach" not in ov_codes
    assert "material-color-violation" not in ov_codes
    assert qa_ov["tier1_invariants"]["state"] == "PASS"

    # Also verify explicit `vfx_clear layer detail_overlay` syntax works
    (out_dir / "f8.patch").write_text(base_patches[8] + "\nvfx_clear layer detail_overlay\n", encoding="utf-8")
    spec_ov2 = load_spec(str(spec_p), workspace_root=str(ws))
    frames_ov2 = resolve_frames(spec_ov2)
    by_id2 = {rf.spec.id: rf for rf in frames_ov2}
    assert int((by_id2["f8"].m2_state.layer_colors["detail_overlay"] >= 0).sum()) == 0

    # --- Check 3: Ground-plane penetration on detail_overlay triggers in BOTH animlint and qa ---
    pen_y = ground_y + 1
    (out_dir / "f6.patch").write_text(
        base_patches[6]
        + f"\nown -\nlayer detail_overlay\nown detail_overlay\nset {det_x0},{pen_y} {non_vfx_char}\n",
        encoding="utf-8",
    )
    (out_dir / "f7.patch").write_text(base_patches[7], encoding="utf-8")
    (out_dir / "f8.patch").write_text(base_patches[8], encoding="utf-8")
    spec_gp = load_spec(str(spec_p), workspace_root=str(ws))
    frames_gp, opt_gp = resolve_frames_with_trace(spec_gp)
    lint_gp = lint_animation(spec_gp, frames_gp)
    qa_gp = evaluate_anim_qa(spec_gp, frames_gp, op_table=opt_gp, visual_plan=vp)
    assert any(f["code"] == "ground-plane-penetration" and f.get("frame") == "f6" for f in lint_gp["findings"])
    assert any(f["code"] == "ground-plane-penetration" and f.get("frame") == "f6" for f in qa_gp["findings"])


def test_body_lock_fails_tier1_if_pass2_mutates_1px_on_locked_body_layer(tmp_path: Path):
    ws = tmp_path / "ws_mutate"
    ws.mkdir()
    (ws / ".git").mkdir()
    out_dir = ws / "attack_mut"
    spec_p = _draft_rig25d_attack(ws, out_dir)
    lock_body_layers(spec_p, workspace_root=ws)

    # Find an opaque pixel owned by 'torso' on locked layer 'torso_core' in f1 and flip its color by 1 index
    spec_ok = load_spec(str(spec_p), workspace_root=str(ws))
    frames_ok = resolve_frames(spec_ok)
    f1_torso = frames_ok[1].m2_state.layer_colors["torso_core"]
    f1_parts = frames_ok[1].m2_state.layer_parts["torso_core"]
    torso_pidx = spec_ok.anatomy_spec.part_to_idx["torso"]
    ys, xs = np.nonzero((f1_torso >= 0) & (f1_parts == torso_pidx))
    assert len(xs) > 0
    mx, my = int(xs[0]), int(ys[0])
    old_c = int(f1_torso[my, mx])
    new_c = (old_c + 1) % len(frames_ok[1].grid.palette)
    new_ch = CHARSET[new_c]

    f1_patch_p = out_dir / "f1.patch"
    f1_patch_p.write_text(
        f1_patch_p.read_text(encoding="utf-8")
        + f"\nown -\nlayer torso_core\nown torso\nset {mx},{my} {new_ch}\n",
        encoding="utf-8",
    )

    spec_mut = load_spec(str(spec_p), workspace_root=str(ws))
    frames_mut, opt_mut = resolve_frames_with_trace(spec_mut)
    vp = load_visual_plan(str(out_dir / "visual_plan.json"), workspace_root=ws)

    # Direct verify_body_lock + evaluate_anim_qa (cannot be ignored via --ignore!)
    v_findings = verify_body_lock(spec_mut, frames_mut)
    f1_mut = [f for f in v_findings if f["frame"] == "f1" and f["layer"] == "torso_core"]
    assert len(f1_mut) == 1
    assert f1_mut[0]["code"] == "locked-body-layer-mutated"
    assert f1_mut[0]["tier"] == "tier1_invariants"
    assert f1_mut[0]["level"] == "fail"
    assert f1_mut[0]["expected_sha256"] != f1_mut[0]["actual_sha256"]

    qa_mut = evaluate_anim_qa(
        spec_mut,
        frames_mut,
        op_table=opt_mut,
        visual_plan=vp,
        ignored_codes=["locked-body-layer-mutated"],
    )
    assert qa_mut["tier1_invariants"]["state"] == "FAIL"
    assert any(
        f["code"] == "locked-body-layer-mutated" and f.get("frame") == "f1" and f.get("layer") == "torso_core"
        for f in qa_mut["findings"]
    )

    # Gate (deliver profile) MUST also FAIL Tier-1 with locked-body-layer-mutated
    gate_rep = run_gate(spec_p, profile="deliver", workspace_root=str(ws))
    assert gate_rep["overall_passed"] is False
    assert gate_rep["exit_code"] == 1
    deliv = gate_rep["deliverables"][0]
    assert deliv["tier1_state"] == "FAIL"
    assert "locked-body-layer-mutated" in deliv["codes"]

    # Also test verify_body_lock flags missing locked frame and missing locked layer
    miss_frame_f = verify_body_lock(spec_ok, frames_ok[:-1])
    assert any(f["code"] == "locked-body-layer-mutated" and f["frame"] == frames_ok[-1].spec.id for f in miss_frame_f)

    spec_bad_layer = load_spec(str(spec_p), workspace_root=str(ws))
    spec_bad_layer.body_lock = {
        "locked_layers": ["torso_core", "nonexistent_body"],
        "frame_digests": {
            fid: {**lmap, "nonexistent_body": "a" * 64}
            for fid, lmap in spec_ok.body_lock["frame_digests"].items()
        },
    }
    miss_layer_f = verify_body_lock(spec_bad_layer, frames_ok)
    assert any(f["code"] == "locked-body-layer-mutated" and f["layer"] == "nonexistent_body" for f in miss_layer_f)


def test_cli_anim_lock_body_round_trip_and_flat_spec_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
):
    ws = tmp_path / "ws_cli"
    ws.mkdir()
    (ws / ".git").mkdir()
    clip_dir = ws / "clip"
    spec_p = _make_blender_4layer_workspace(ws, clip_dir)

    # 1. CLI lock-body --json
    rc = cli_main(["anim", "lock-body", str(spec_p), "--workspace-root", str(ws), "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    payload = json.loads(out)
    assert payload["locked_layers"] == ["body"]
    assert payload["overlay_layers_added"] == []
    assert payload["frames_locked"] == 2
    assert "body_lock" in json.loads(spec_p.read_text(encoding="utf-8"))

    # 2. CLI compact single-line summary (default without --json)
    rc_compact = cli_main(["anim", "lock-body", str(spec_p), "--workspace-root", str(ws)])
    out_compact = capsys.readouterr().out.strip()
    assert rc_compact == 0
    assert len(out_compact.splitlines()) == 1
    assert "locked" in out_compact

    # 3. CLI --unlock --json removes body_lock cleanly
    rc_un = cli_main(["anim", "lock-body", str(spec_p), "--unlock", "--workspace-root", str(ws), "--json"])
    out_un = capsys.readouterr().out
    assert rc_un == 0
    un_payload = json.loads(out_un)
    assert un_payload["unlocked"] is True
    assert un_payload["had_body_lock"] is True
    assert "body_lock" not in json.loads(spec_p.read_text(encoding="utf-8"))

    # 4. Flat spec returns clean non-zero error
    flat_spec = ROOT / "examples" / "slime" / "anims" / "idle" / "spec.json"
    rc_flat = cli_main(["anim", "lock-body", str(flat_spec)])
    err_flat = capsys.readouterr().err
    assert rc_flat != 0
    assert "error:" in err_flat

    # 5. validate_body_lock_dict closed-schema & sha256 validation
    with pytest.raises(SpecError) as ei_unk:
        validate_body_lock_dict({"locked_layers": ["body"], "frame_digests": {}, "extra": 1})
    assert ei_unk.value.code == "unknown-schema-field"

    with pytest.raises(SpecError) as ei_app:
        validate_body_lock_dict({"locked_layers": ["body"], "frame_digests": {}, "approved": True})
    assert ei_app.value.code == "ai-approval-field-forbidden"

    with pytest.raises(SpecError) as ei_empty:
        validate_body_lock_dict({"locked_layers": [], "frame_digests": {}})
    assert ei_empty.value.code == "invalid-spec-field"

    with pytest.raises(SpecError) as ei_hex:
        validate_body_lock_dict({"locked_layers": ["body"], "frame_digests": {"f0": {"body": "not-a-sha256"}}})
    assert ei_hex.value.code == "invalid-spec-field"

    # 6. compute_body_layer_digests rejects missing locked layer
    sp_bl = load_spec(str(spec_p), workspace_root=str(ws))
    rfs_bl = resolve_frames(sp_bl)
    with pytest.raises(SpecError):
        compute_body_layer_digests(sp_bl, rfs_bl, locked_layers=["missing_layer"])

    # 7. Containment guard rejects locking a spec escaping workspace_root or via symlinked visual_plan.json
    other_ws = tmp_path / "other_ws"
    other_ws.mkdir()
    (other_ws / ".git").mkdir()
    with pytest.raises(SpecError) as ei_esc:
        lock_body_layers(spec_p, workspace_root=other_ws)
    assert ei_esc.value.code == "path-escapes-trusted-root"

    sym_ws = tmp_path / "sym_ws"
    sym_ws.mkdir()
    (sym_ws / ".git").mkdir()
    outside_vp = tmp_path / "outside_vp.json"
    outside_vp.write_text("{}", encoding="utf-8")
    sym_dir = sym_ws / "attack_sym"
    sym_spec_p = _draft_rig25d_attack(sym_ws, sym_dir)
    vp_in_sym = sym_dir / "visual_plan.json"
    orig_vp_txt = vp_in_sym.read_text(encoding="utf-8")
    vp_in_sym.unlink()
    created_link = False
    try:
        os.symlink(outside_vp, vp_in_sym)
        created_link = True
    except OSError:
        vp_in_sym.write_text(orig_vp_txt, encoding="utf-8")
    if created_link:
        with pytest.raises(SpecError) as ei_sym:
            lock_body_layers(sym_spec_p, workspace_root=sym_ws)
        assert ei_sym.value.code == "path-escapes-trusted-root"
    else:
        with monkeypatch.context() as mp:
            mp.setattr(Path, "is_symlink", lambda self: self.name == "visual_plan.json")
            with pytest.raises(SpecError) as ei_sym:
                lock_body_layers(sym_spec_p, workspace_root=sym_ws)
            assert ei_sym.value.code == "path-escapes-trusted-root"
        with monkeypatch.context() as mp:
            mp.setattr(Path, "is_symlink", lambda self: self.name == "anatomy.lock.json")
            with pytest.raises(SpecError) as ei_lock_sym:
                lock_body_layers(sym_spec_p, workspace_root=sym_ws)
            assert ei_lock_sym.value.code == "path-escapes-trusted-root"
