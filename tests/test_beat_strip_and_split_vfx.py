"""Tests for Task 8: Combat Beat-Strip (`anim beat-strip`), Atomic 3-Sheet `--split-vfx` + `_body_normal.png`,
`--combat-events` (`combat_events.json`), Condition C4 closed manifest validation, and `gate.py:951` polish.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Tuple

import numpy as np
from PIL import Image
import pytest

from pixelsmith.anatomy import SpecError, save_parts_grid, write_anatomy_lock
from pixelsmith.anchors import build_anchors_doc, save_anchors
from pixelsmith.anim import (
    COMBAT_EVENTS_SCHEMA,
    build as anim_build,
    build_combat_events_dict,
    compute_m2_body_composite,
    load_spec,
    render_beat_strip,
    resolve_frames,
)
from pixelsmith.body_lock import lock_body_layers
from pixelsmith.cli import main as cli_main
from pixelsmith.export_layers import validate_manifest_dict, verify_standalone_manifest
from pixelsmith.gate import run_gate
from pixelsmith.grid import Grid
from pixelsmith.ground import compute_ground_pivot_norm_unity
from pixelsmith.layers import save_segments_grid
from pixelsmith.normal_map import encode_normal_rgba, verify_normal_map_parity
from pixelsmith.palette import CHARSET, load_palette, to_hex
from pixelsmith.rig25d import draft_rig25d_animation, init_rig25d
from pixelsmith.visual_plan import new_visual_plan, save_visual_plan


def _find_clear_rect(mask: np.ndarray, w_box: int, h_box: int, max_y: int) -> Tuple[int, int]:
    h, w = mask.shape
    y_lim = min(h - h_box, max_y - h_box + 1)
    for y0 in range(2, max(3, y_lim)):
        for x0 in range(2, w - w_box - 1):
            if not mask[y0 : y0 + h_box, x0 : x0 + w_box].any():
                return x0, y0
    raise AssertionError(f"could not find clear {w_box}x{h_box} rect")


def _make_blender_4layer_deliverable(ws: Path, clip_dir: Path) -> Path:
    """Create a deliver-ready 4-layer Blender-style M2 clip with Pass-1 3D normal cache, anchors, visual_plan, choreo."""
    clip_dir.mkdir(parents=True, exist_ok=True)
    pal = load_palette("sweetie16")[:8]
    h, w = 32, 32
    gy = 25

    c = np.full((h, w), -1, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)
    # Torso sitting squarely on ground_y = 25 (rows 8..25, cols 10..21)
    c[8:26, 10:22] = 2
    c[10:24, 12:20] = 4
    c[12:18, 13:19] = 5
    p[8:26, 10:22] = 0
    s[8:26, 10:22] = 0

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
    (clip_dir / "anatomy.json").write_text(json.dumps(anat_obj, indent=2) + "\n", encoding="utf-8")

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
    (clip_dir / "layers.json").write_text(json.dumps(layers_obj, indent=2) + "\n", encoding="utf-8")

    # Pass-2 edits across vfx_back, detail_overlay (on top of body), and overlapping vfx_front
    (clip_dir / "f1.patch").write_text(
        "own -\nlayer vfx_back\nown vfx_back\nfill 7,10,5,5 3\n"
        "own -\nlayer detail_overlay\nown detail_overlay\nfill 12,14,6,4 6\n"
        "own -\nlayer vfx_front\nown vfx_front\nfill 16,14,6,4 7\n",
        encoding="utf-8",
    )
    (clip_dir / "f2.patch").write_text(
        "own -\nlayer vfx_front\nown vfx_front\nfill 20,12,4,4 7\n",
        encoding="utf-8",
    )

    anchors_doc = build_anchors_doc(
        source_backend="blender",
        canvas_size=(w, h),
        ground_y=gy,
        frame_points={
            "f0": {"torso_center": (16.0, 17.0), "weapon_tip": (22.0, 16.0), "foot_l": (12.0, 25.0), "foot_r": (20.0, 25.0)},
            "f1": {"torso_center": (16.0, 17.0), "weapon_tip": (27.0, 15.0), "foot_l": (12.0, 25.0), "foot_r": (20.0, 25.0)},
            "f2": {"torso_center": (16.0, 17.0), "weapon_tip": (24.0, 14.0), "foot_l": (12.0, 25.0), "foot_r": (20.0, 25.0)},
        },
        frame_bboxes={
            "f0": [10, 8, 12, 18],
            "f1": [10, 8, 12, 18],
            "f2": [10, 8, 12, 18],
        },
    )
    save_anchors(clip_dir / "anchors.json", anchors_doc)

    # Visual plan + choreography so run_gate(profile="deliver") passes cleanly
    vp = new_visual_plan(
        subject="blender_4layer_test",
        canvas=(w, h),
        palette_source=",".join(to_hex(rgb) for rgb in pal),
        plane_mode="layered",
        anatomy_mode="rigged",
        form_mode="flat_cel",
        motion_mode="animated",
        materials={
            "torso": {
                "surface_class": "cloth",
                "palette_chars": [CHARSET[2], CHARSET[4], CHARSET[5]],
                "assigned_parts": ["torso"],
            },
            "vfx": {
                "surface_class": "vfx",
                "palette_chars": [CHARSET[3], CHARSET[6], CHARSET[7]],
                "assigned_parts": ["vfx_back", "detail_overlay", "vfx_front"],
            },
        },
        anatomy_ref="anatomy.json",
        layers_ref="layers.json",
    )
    vp["planes"]["depth_order"] = ["vfx_back", "body", "detail_overlay", "vfx_front"]
    vp["motion"]["choreography_ref"] = "choreography.json"
    save_visual_plan(vp, clip_dir / "visual_plan.json")

    choreo = {
        "schema": "pixelsmith-choreography/1",
        "spec": "spec.json",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "action_class": "slash",
        "motion_mode": "hybrid_discrete",
        "motion_contract": {
            "trajectory_kind": "minimal",
            "expected_key_iou_max": 1.0,
            "body_participation_min": 0.0,
            "grip_contacts": [],
            "vfx_layers": ["vfx_back", "vfx_front"],
        },
        "part_roles": {"torso": "primary_driver"},
        "beats": [
            {"frame_id": "f0", "phase": "anticipation", "drivers": ["torso"]},
            {"frame_id": "f1", "phase": "strike", "drivers": ["torso"]},
            {"frame_id": "f2", "phase": "recovery", "drivers": ["torso"]},
        ],
    }
    (clip_dir / "choreography.json").write_text(json.dumps(choreo, indent=2) + "\n", encoding="utf-8")

    spec_obj = {
        "name": "blender_4layer_test",
        "pipeline_mode": "hybrid_3d_2d",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "choreography": "choreography.json",
        "anchors": "anchors.json",
        "style": "limited",
        "loop": False,
        "anchor": "bottom",
        "pivot": "bottom",
        "ground_policy": "fixed_floor",
        "ground_y": gy,
        "normal_maps": True,
        "normal_y_convention": "opengl",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 90, "kind": "key", "events": []},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 140, "kind": "key", "events": ["hit"]},
            {"id": "f2", "base": "f0", "patch": "f2.patch", "duration_ms": 100, "kind": "key", "events": []},
        ],
    }
    spec_p = clip_dir / "spec.json"
    spec_p.write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")
    write_anatomy_lock(str(clip_dir / "anatomy.json"), workspace_root=ws, layers_path=str(clip_dir / "layers.json"))

    # Pass-1 3D normal cache (dual-keyed with body_sha256 & body_normal_png)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = np.clip((xx - 15.5) / 8.0, -0.7, 0.7) * 0.6 + 0.2
    ny = np.clip((16.5 - yy) / 10.0, -0.7, 0.7) * 0.5 - 0.1
    nz = np.sqrt(np.maximum(0.1, 1.0 - nx * nx - ny * ny))
    body_norm = encode_normal_rgba(np.stack([nx, ny, nz], axis=-1), c >= 0, y_convention="opengl")

    norm_dir = clip_dir / "normals"
    norm_dir.mkdir(parents=True, exist_ok=True)
    body_sha = hashlib.sha256(np.ascontiguousarray(c, dtype=np.int16).tobytes()).hexdigest()
    frames_cache = {}
    for fid in ("f0", "f1", "f2"):
        Image.fromarray(body_norm, mode="RGBA").save(norm_dir / f"{fid}_normal.png", format="PNG")
        Image.fromarray(body_norm, mode="RGBA").save(norm_dir / f"{fid}_body_normal.png", format="PNG")
        frames_cache[fid] = {
            "sha256": body_sha,
            "normal_png": f"normals/{fid}_normal.png",
            "body_sha256": body_sha,
            "body_normal_png": f"normals/{fid}_body_normal.png",
        }
    (norm_dir / "normal_cache.json").write_text(
        json.dumps(
            {"schema": "pixelsmith-normal-cache/1", "y_convention": "opengl", "frames": frames_cache},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return spec_p


def _assert_split_vfx_bundle(
    *,
    spec_p: Path,
    ws: Path,
    expected_name: str,
    expected_h: int,
    expected_gy: int,
    expected_vfx_layer_ids: set[str],
) -> None:
    rc = cli_main([
        "anim", "build", str(spec_p),
        "--workspace-root", str(ws),
        "--split-vfx",
        "--normal-maps",
        "--combat-events",
        "--aseprite",
        "--export-scale", "2",
        "--no-lint",
    ])
    assert rc == 0

    out_dir = spec_p.parent / "out"
    canon_p = out_dir / f"{expected_name}.png"
    vb_p = out_dir / f"{expected_name}_vfx_back.png"
    bd_p = out_dir / f"{expected_name}_body.png"
    vf_p = out_dir / f"{expected_name}_vfx_front.png"
    bn_p = out_dir / f"{expected_name}_body_normal.png"
    ce_p = out_dir / f"{expected_name}_combat_events.json"
    ase_p = out_dir / f"{expected_name}.aseprite"
    man_p = out_dir / "manifest.json"
    sheet_meta_p = out_dir / f"{expected_name}.json"

    for p in (canon_p, vb_p, bd_p, vf_p, bn_p, ce_p, ase_p, man_p, sheet_meta_p):
        assert p.is_file(), f"missing expected output: {p}"

    # 1. Alpha-compositing _vfx_back -> _body -> _vfx_front has 0px RGBA diff against canonical <name>.png!
    with Image.open(vb_p) as im_vb, Image.open(bd_p) as im_bd, Image.open(vf_p) as im_vf, Image.open(canon_p) as im_c:
        vb_rgba = im_vb.convert("RGBA")
        bd_rgba = im_bd.convert("RGBA")
        vf_rgba = im_vf.convert("RGBA")
        canon_arr = np.asarray(im_c.convert("RGBA"), dtype=np.uint8)
        comp_arr = np.asarray(
            Image.alpha_composite(Image.alpha_composite(vb_rgba, bd_rgba), vf_rgba),
            dtype=np.uint8,
        )
        assert comp_arr.shape == canon_arr.shape
        assert int((comp_arr != canon_arr).any(axis=-1).sum()) == 0
        # Confirm all 3 split sheets actually carry content (vfx_back, body, vfx_front non-empty)
        assert int((np.asarray(vb_rgba)[..., 3] > 0).sum()) > 0
        assert int((np.asarray(bd_rgba)[..., 3] > 0).sum()) > 0
        assert int((np.asarray(vf_rgba)[..., 3] > 0).sum()) > 0
        bd_arr = np.asarray(bd_rgba, dtype=np.uint8)

    # 2. verify_normal_map_parity(_body.png, _body_normal.png) == [] (0px alpha diff)!
    bn_arr = np.asarray(Image.open(bn_p).convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(bd_arr, bn_arr, label=f"{expected_name}_body_normal") == []

    # 3. Locked D7: manifest.json["pivot_norm_unity"] == [0.5, 0.0] unchanged;
    #    combat_events.json emits ground_y, ground_offset_from_bottom_px, ground_pivot_norm_unity!
    man = json.loads(man_p.read_text(encoding="utf-8"))
    assert man["pivot"] == "bottom"
    assert man["pivot_norm_unity"] == [0.5, 0.0]
    assert man["split_vfx"] == {
        "vfx_back": f"{expected_name}_vfx_back.png",
        "body": f"{expected_name}_body.png",
        "vfx_front": f"{expected_name}_vfx_front.png",
    }
    assert man["body_normal_sheet"] == f"{expected_name}_body_normal.png"
    assert man["combat_events"] == f"{expected_name}_combat_events.json"

    expected_gpiv = [0.5, round((expected_h - (expected_gy + 1)) / expected_h, 6)]
    assert expected_gpiv == compute_ground_pivot_norm_unity(expected_h, expected_gy)

    ce = json.loads(ce_p.read_text(encoding="utf-8"))
    assert ce["schema"] == COMBAT_EVENTS_SCHEMA
    assert ce["name"] == expected_name
    assert ce["ground_y"] == expected_gy
    assert ce["ground_offset_from_bottom_px"] == expected_h - 1 - expected_gy
    assert ce["ground_pivot_norm_unity"] == expected_gpiv
    assert len(ce["hit_frames"]) >= 1
    hit_idx = ce["hit_frames"][0]
    hit_entry = ce["frames"][hit_idx]
    assert hit_entry["hitstop_ms"] > 0
    assert isinstance(hit_entry["impact_xy"], list) and len(hit_entry["impact_xy"]) == 2
    assert hit_entry["recoil_px"] > 0
    assert hit_entry["screen_shake"] > 0
    emitted_vfx_ids = {item["id"] for item in ce["vfx_layers"]}
    assert expected_vfx_layer_ids.issubset(emitted_vfx_ids)

    # Sheet metadata mirrors optional groundY, groundPivotNormUnity, splitVfx, combatEvents
    smeta = json.loads(sheet_meta_p.read_text(encoding="utf-8"))["meta"]["pixelsmith"]
    assert smeta["groundY"] == expected_gy
    assert smeta["groundPivotNormUnity"] == expected_gpiv
    assert smeta["splitVfx"]["vfxBack"] == f"{expected_name}_vfx_back.png"
    assert smeta["splitVfx"]["body"] == f"{expected_name}_body.png"
    assert smeta["splitVfx"]["vfxFront"] == f"{expected_name}_vfx_front.png"
    assert smeta["splitVfx"]["bodyNormal"] == f"{expected_name}_body_normal.png"
    assert smeta["combatEvents"] == f"{expected_name}_combat_events.json"

    # 4. Standalone manifest verification & export_2x scaled split sheets + deliver gate PASS
    m_rep = verify_standalone_manifest(man_p, workspace_root=out_dir)
    assert m_rep["ok"] is True

    exp2 = out_dir / "export_2x"
    for sf_name in (
        f"{expected_name}_vfx_back.png",
        f"{expected_name}_body.png",
        f"{expected_name}_vfx_front.png",
        f"{expected_name}_body_normal.png",
    ):
        assert (exp2 / sf_name).is_file(), f"missing scaled split artifact: {exp2 / sf_name}"

    with (
        Image.open(exp2 / f"{expected_name}_vfx_back.png") as svb,
        Image.open(exp2 / f"{expected_name}_body.png") as sbd,
        Image.open(exp2 / f"{expected_name}_vfx_front.png") as svf,
        Image.open(exp2 / f"{expected_name}.png") as sc,
        Image.open(exp2 / f"{expected_name}_body_normal.png") as sbn,
    ):
        assert sbd.size == (bd_arr.shape[1] * 2, bd_arr.shape[0] * 2)
        scomp = np.asarray(
            Image.alpha_composite(Image.alpha_composite(svb.convert("RGBA"), sbd.convert("RGBA")), svf.convert("RGBA")),
            dtype=np.uint8,
        )
        assert int((scomp != np.asarray(sc.convert("RGBA"), dtype=np.uint8)).any(axis=-1).sum()) == 0
        assert verify_normal_map_parity(
            np.asarray(sbd.convert("RGBA"), dtype=np.uint8),
            np.asarray(sbn.convert("RGBA"), dtype=np.uint8),
            label=f"export_2x/{expected_name}_body_normal",
        ) == []

    gate_rep = run_gate(spec_p, workspace_root=str(ws), profile="deliver", build_missing=False)
    assert gate_rep["overall_passed"] is True, f"expected deliver gate PASS, got: {gate_rep}"

    # 5. Condition C4 negative tests: closed sub-schema + traversal + 1px tampering fail closed!
    bad_unknown = json.loads(json.dumps(man))
    bad_unknown["split_vfx"]["extra_layer"] = "extra.png"
    with pytest.raises(SpecError) as ei_unk:
        validate_manifest_dict(bad_unknown)
    assert ei_unk.value.code == "unknown-schema-field"

    bad_trav = json.loads(json.dumps(man))
    bad_trav["split_vfx"]["vfx_back"] = "../escape.png"
    with pytest.raises(SpecError) as ei_tr:
        validate_manifest_dict(bad_trav)
    assert ei_tr.value.code == "invalid-relative-path"

    bad_bn_trav = json.loads(json.dumps(man))
    bad_bn_trav["body_normal_sheet"] = "../evil_norm.png"
    with pytest.raises(SpecError) as ei_bnt:
        validate_manifest_dict(bad_bn_trav)
    assert ei_bnt.value.code == "invalid-relative-path"

    bad_ce_trav = json.loads(json.dumps(man))
    bad_ce_trav["combat_events"] = "../evil_events.json"
    with pytest.raises(SpecError) as ei_cet:
        validate_manifest_dict(bad_ce_trav)
    assert ei_cet.value.code == "invalid-relative-path"

    bad_bn_orphan = json.loads(json.dumps(man))
    bad_bn_orphan.pop("split_vfx")
    with pytest.raises(SpecError) as ei_bno:
        validate_manifest_dict(bad_bn_orphan)
    assert ei_bno.value.code == "invalid-spec-field"

    # Tamper 1px in export_2x/_body_normal.png -> run_gate MUST catch scaled normal parity mismatch!
    exp2_bn_p = exp2 / f"{expected_name}_body_normal.png"
    orig_exp2_bn_bytes = exp2_bn_p.read_bytes()
    try:
        t_sbn = np.asarray(Image.open(exp2_bn_p).convert("RGBA"), dtype=np.uint8).copy()
        t_sbn[0, 0] = (128, 128, 255, 255)
        Image.fromarray(t_sbn, mode="RGBA").save(exp2_bn_p, format="PNG")
        gate_sbn_bad = run_gate(spec_p, workspace_root=str(ws), profile="deliver", build_missing=False)
        assert gate_sbn_bad["overall_passed"] is False
        assert "normal-map-parity-mismatch" in gate_sbn_bad["deliverables"][0]["codes"]
    finally:
        exp2_bn_p.write_bytes(orig_exp2_bn_bytes)

    # Tamper 1px in _vfx_front.png -> verify_standalone_manifest AND run_gate MUST fail closed!
    orig_vf_bytes = vf_p.read_bytes()
    try:
        tampered_vf = np.asarray(Image.open(vf_p).convert("RGBA"), dtype=np.uint8).copy()
        tampered_vf[0, 0] = (250, 10, 10, 255)
        Image.fromarray(tampered_vf, mode="RGBA").save(vf_p, format="PNG")
        with pytest.raises(SpecError) as ei_vf:
            verify_standalone_manifest(man_p, workspace_root=out_dir)
        assert ei_vf.value.code == "split-vfx-composite-mismatch"

        gate_vf_bad = run_gate(spec_p, workspace_root=str(ws), profile="deliver", build_missing=False)
        assert gate_vf_bad["overall_passed"] is False
        assert gate_vf_bad["deliverables"][0]["tier1_state"] == "FAIL"
    finally:
        vf_p.write_bytes(orig_vf_bytes)

    # Tamper 1px alpha in _body_normal.png -> verify_standalone_manifest AND run_gate MUST fail closed!
    orig_bn_bytes = bn_p.read_bytes()
    try:
        tampered_bn = np.asarray(Image.open(bn_p).convert("RGBA"), dtype=np.uint8).copy()
        tampered_bn[0, 0] = (128, 128, 255, 255)  # opaque normal on transparent body pixel!
        Image.fromarray(tampered_bn, mode="RGBA").save(bn_p, format="PNG")
        with pytest.raises(SpecError) as ei_bn:
            verify_standalone_manifest(man_p, workspace_root=out_dir)
        assert ei_bn.value.code == "normal-map-parity-mismatch"

        gate_bn_bad = run_gate(spec_p, workspace_root=str(ws), profile="deliver", build_missing=False)
        assert gate_bn_bad["overall_passed"] is False
        assert "normal-map-parity-mismatch" in gate_bn_bad["deliverables"][0]["codes"]
    finally:
        bn_p.write_bytes(orig_bn_bytes)


def test_split_vfx_3_sheets_composite_zero_diff_and_body_normal_zero_parity_on_both_blender_and_rig25d_stacks(
    tmp_path: Path,
):
    # --- Stack 1: 4-layer Blender-style stack (vfx_back=10, body=20, detail_overlay=30, vfx_front=40) ---
    ws_b = tmp_path / "ws_blender_split"
    ws_b.mkdir()
    (ws_b / ".git").mkdir()
    sp_b = _make_blender_4layer_deliverable(ws_b, ws_b / "clip_4layer")
    _assert_split_vfx_bundle(
        spec_p=sp_b,
        ws=ws_b,
        expected_name="blender_4layer_test",
        expected_h=32,
        expected_gy=25,
        expected_vfx_layer_ids={"vfx_back", "detail_overlay", "vfx_front"},
    )

    # --- Stack 2: Locked 7-layer rig25d stack (vfx_back=5, limbs_back=10, torso_core=20,
    #     limbs_front=30, detail_overlay=35, vfx=40, vfx_front=50) ---
    ws_r = tmp_path / "ws_rig25d_split"
    ws_r.mkdir()
    (ws_r / ".git").mkdir()
    rig_p = ws_r / "rig.json"
    rig_p.write_text(
        json.dumps(init_rig25d(archetype="humanoid", canvas_size=(64, 64)), indent=2),
        encoding="utf-8",
    )
    anim_dir = ws_r / "anims" / "attack"
    draft_rig25d_animation(rig_p, action="attack", out_dir=anim_dir, frames=12, normal_maps=True)

    # Lock body layers -> adds vfx_back=5, detail_overlay=35, vfx_front=50
    lock_body_layers(anim_dir / "spec.json", workspace_root=str(ws_r))
    spec_r = load_spec(str(anim_dir / "spec.json"), workspace_root=str(ws_r))
    frames_r = resolve_frames(spec_r)
    gy_r = int(spec_r.ground_y)
    f6 = frames_r[6]
    f6_body_c, _ = compute_m2_body_composite(spec_r, f6)
    f6_occ = (f6_body_c >= 0) | (f6.m2_state.layer_colors["vfx"] >= 0)

    vb_x, vb_y = _find_clear_rect(f6_occ, 4, 4, gy_r)
    taken = f6_occ.copy()
    taken[vb_y : vb_y + 4, vb_x : vb_x + 4] = True
    det_x, det_y = _find_clear_rect(taken, 8, 4, gy_r)

    f6_patch_p = anim_dir / "f6.patch"
    f6_patch_p.write_text(
        f6_patch_p.read_text(encoding="utf-8")
        + "\nown -\n"
        + f"layer vfx_back\nown vfx_back\nfill {vb_x},{vb_y},4,4 4\n"
        + "own -\n"
        + f"layer detail_overlay\nown detail_overlay\nfill {det_x},{det_y},6,4 6\n"
        + "own -\n"
        + f"layer vfx_front\nown vfx_front\nfill {det_x + 4},{det_y},4,4 7\n",
        encoding="utf-8",
    )

    _assert_split_vfx_bundle(
        spec_p=anim_dir / "spec.json",
        ws=ws_r,
        expected_name="humanoid_attack",
        expected_h=64,
        expected_gy=gy_r,
        expected_vfx_layer_ids={"vfx_back", "detail_overlay", "vfx", "vfx_front"},
    )

    # Pixel-level D6 verification on 7-layer rig25d cell f6:
    # - vfx_back rect lives in _vfx_back.png (transparent in _body.png and _vfx_front.png)
    # - detail_overlay rect (incl. 2 cols hidden under vfx_front!) lives in _body.png
    # - BOTH Pass-1 vfx (z=40) AND Pass-2 vfx_front (z=50) live in _vfx_front.png!
    out_r = anim_dir / "out"
    cell_x0 = 6 * 64
    vb_c6 = np.asarray(Image.open(out_r / "humanoid_attack_vfx_back.png").convert("RGBA"))[:, cell_x0 : cell_x0 + 64]
    bd_c6 = np.asarray(Image.open(out_r / "humanoid_attack_body.png").convert("RGBA"))[:, cell_x0 : cell_x0 + 64]
    vf_c6 = np.asarray(Image.open(out_r / "humanoid_attack_vfx_front.png").convert("RGBA"))[:, cell_x0 : cell_x0 + 64]
    assert np.all(vb_c6[vb_y : vb_y + 4, vb_x : vb_x + 4, 3] == 255)
    assert np.all(bd_c6[vb_y : vb_y + 4, vb_x : vb_x + 4, 3] == 0)
    assert np.all(bd_c6[det_y : det_y + 4, det_x : det_x + 6, 3] == 255)
    assert np.all(bd_c6[det_y : det_y + 4, det_x + 6 : det_x + 8, 3] == 0)
    assert np.all(vf_c6[det_y : det_y + 4, det_x + 4 : det_x + 8, 3] == 255)
    pass1_vfx_mask = f6.m2_state.layer_colors["vfx"] >= 0
    if pass1_vfx_mask.any():
        assert np.all(vf_c6[pass1_vfx_mask, 3] == 255)
        # Pixels that are ONLY on Pass-1 vfx (not overlapping body/detail_overlay) are transparent in _body.png!
        vfx_only_m = pass1_vfx_mask & (f6_body_c < 0)
        if vfx_only_m.any():
            assert np.all(bd_c6[vfx_only_m, 3] == 0)

    # Verify beat-strip on 12-frame rig25d attack caps at max_frames=8 in chronological order & includes f0, hit, f11
    spec_r_p2 = load_spec(str(anim_dir / "spec.json"), workspace_root=str(ws_r))
    frames_r_p2 = resolve_frames(spec_r_p2)
    bs_r_p = ws_r / "rig25d_attack_beat_strip.png"
    bs_rep = render_beat_strip(spec_r_p2, frames_r_p2, bs_r_p, scale=2, max_frames=8, workspace_root=str(ws_r))
    assert bs_r_p.is_file()
    assert len(bs_rep["selected_frames"]) == 8
    assert bs_rep["selected_frames"][0] == "f0"
    assert bs_rep["selected_frames"][-1] == "f11"
    id_to_idx = {rf.spec.id: i for i, rf in enumerate(frames_r_p2)}
    sel_idxs = [id_to_idx[fid] for fid in bs_rep["selected_frames"]]
    assert sel_idxs == sorted(sel_idxs)
    hit_fids = [rf.spec.id for rf in frames_r_p2 if "hit" in rf.spec.events]
    for hfid in hit_fids:
        assert hfid in bs_rep["selected_frames"]
    assert bs_rep["penetration_frames"] == 0


def test_beat_strip_renders_ground_line_and_flags_penetration_count(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    ws = tmp_path / "ws_beat_strip"
    ws.mkdir()
    (ws / ".git").mkdir()

    # Clean clip (0px ground penetration)
    clip_clean = ws / "clean_clip"
    sp_clean = _make_blender_4layer_deliverable(ws, clip_clean)
    strip_clean_p = ws / "beat_clean.png"
    rc = cli_main([
        "anim", "beat-strip", str(sp_clean),
        "-o", str(strip_clean_p),
        "--scale", "3",
        "--max-frames", "8",
        "--workspace-root", str(ws),
        "--json",
    ])
    assert rc == 0
    cli_rep = json.loads(capsys.readouterr().out)
    assert strip_clean_p.is_file()
    assert cli_rep["ground_y"] == 25
    assert cli_rep["penetration_frames"] == 0
    assert cli_rep["scale"] == 3
    assert "f0" in cli_rep["selected_frames"]
    assert "f1" in cli_rep["selected_frames"]

    clean_arr = np.asarray(Image.open(strip_clean_p).convert("RGB"), dtype=np.uint8)
    # Green/cyan ground line pixels present, and NO bright red penetration highlight pixels!
    green_floor = (clean_arr[..., 1] >= 180) & (clean_arr[..., 0] <= 100)
    assert int(green_floor.sum()) > 20, "clean beat-strip must render visible green/cyan ground_y line"
    bright_red = (clean_arr[..., 0] >= 230) & (clean_arr[..., 1] <= 60) & (clean_arr[..., 2] <= 60)
    assert int(bright_red.sum()) == 0, "clean beat-strip should have zero red penetration alert pixels"

    # Penetrating clip: paint detail_overlay pixels below ground_y=25 (rows 26..28) on f1
    clip_pen = ws / "pen_clip"
    sp_pen = _make_blender_4layer_deliverable(ws, clip_pen)
    (clip_pen / "f1.patch").write_text(
        (clip_pen / "f1.patch").read_text(encoding="utf-8")
        + "\nown -\nlayer detail_overlay\nown detail_overlay\nfill 12,26,4,3 6\n",
        encoding="utf-8",
    )
    spec_pen = load_spec(str(sp_pen), workspace_root=str(ws))
    frames_pen = resolve_frames(spec_pen)
    strip_pen_p = ws / "beat_pen.png"
    rep_pen = render_beat_strip(spec_pen, frames_pen, strip_pen_p, scale=3, max_frames=8)
    assert strip_pen_p.is_file()
    assert rep_pen["ground_y"] == 25
    assert rep_pen["penetration_frames"] >= 1
    assert "f1" in rep_pen["selected_frames"]

    pen_arr = np.asarray(Image.open(strip_pen_p).convert("RGB"), dtype=np.uint8)
    bright_red_pen = (pen_arr[..., 0] >= 230) & (pen_arr[..., 1] <= 60) & (pen_arr[..., 2] <= 60)
    assert int(bright_red_pen.sum()) > 20, "penetrating beat-strip must highlight penetrating cells/pixels in bright red"

    # Containment safety: output path escaping --workspace-root MUST raise SpecError!
    outside_p = tmp_path / "escaped_beat_strip.png"
    with pytest.raises(SpecError) as ei_esc:
        render_beat_strip(spec_pen, frames_pen, outside_p, scale=3, max_frames=8, workspace_root=str(ws))
    assert ei_esc.value.code == "path-escapes-trusted-root"
    assert not outside_p.exists()

    # Symlink/junction safety on render_beat_strip output parent (even without explicit workspace_root!)
    outside_dir = tmp_path / "outside_target_dir"
    outside_dir.mkdir()
    sym_parent = ws / "sym_out"
    linked = False
    try:
        sym_parent.symlink_to(outside_dir, target_is_directory=True)
        linked = True
    except OSError:
        if os.name == "nt":
            r = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(sym_parent), str(outside_dir)],
                capture_output=True,
                text=True,
            )
            linked = r.returncode == 0
    if linked:
        with pytest.raises(SpecError) as ei_sym:
            render_beat_strip(spec_pen, frames_pen, sym_parent / "sneaky.png", scale=2, max_frames=4)
        assert ei_sym.value.code == "path-escapes-trusted-root"
        assert not (outside_dir / "sneaky.png").exists()


def test_split_vfx_on_flat_spec_raises_clean_spec_error(tmp_path: Path):
    ws = tmp_path / "ws_flat_split"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")[:8]
    c = np.full((16, 16), -1, dtype=np.int16)
    c[4:12, 5:11] = 2
    Grid(c, pal).save(str(ws / "master.pgrid"))
    (ws / "f1.patch").write_text("set 7,6 4\n", encoding="utf-8")
    sp = ws / "spec.json"
    sp.write_text(
        json.dumps(
            {
                "name": "flat_slash",
                "master": "master.pgrid",
                "loop": False,
                "anchor": "bottom",
                "pivot": "bottom",
                "ground_policy": "fixed_floor",
                "ground_y": 11,
                "style": "limited",
                "frames": [
                    {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []},
                    {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 140, "kind": "key", "events": ["hit"]},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    with pytest.raises(SpecError) as ei:
        anim_build(str(sp), workspace_root=str(ws), split_vfx=True)
    assert ei.value.code == "invalid-spec-field"
    assert "layers.json" in str(ei.value)

    # --combat-events on flat spec succeeds cleanly!
    summ = anim_build(str(sp), workspace_root=str(ws), combat_events=True)
    ce_p = Path(summ["out_dir"]) / "flat_slash_combat_events.json"
    assert ce_p.is_file()
    ce = json.loads(ce_p.read_text(encoding="utf-8"))
    assert ce["schema"] == COMBAT_EVENTS_SCHEMA
    assert ce["ground_y"] == 11
    assert ce["ground_offset_from_bottom_px"] == 4
    assert ce["ground_pivot_norm_unity"] == compute_ground_pivot_norm_unity(16, 11)
    assert ce["hit_frames"] == [1]
    assert ce["vfx_layers"] == []


def test_gate_character_suite_clip_local_visual_plan_with_shared_root_master(tmp_path: Path):
    """Task 1 minor polish at gate.py:951: anims/-only character dir with shared root master.pgrid
    and clip-local visual_plan.json resolves clip-local visual_plan.json cleanly."""
    ws = tmp_path / "ws_char_suite_vp"
    ws.mkdir()
    (ws / ".git").mkdir()

    char_dir = ws / "hero"
    char_dir.mkdir()
    clip_dir = char_dir / "anims" / "idle"
    sp = _make_blender_4layer_deliverable(ws, clip_dir)

    # Move master.pgrid + anatomy/layers to char_dir root so spec.sprite_root == char_dir (no root visual_plan.json!)
    for fname in ("master.pgrid", "master.parts", "master.segments", "anatomy.json", "layers.json"):
        (char_dir / fname).write_bytes((clip_dir / fname).read_bytes())
        (clip_dir / fname).unlink()
    (clip_dir / "anatomy.lock.json").unlink()
    write_anatomy_lock(str(char_dir / "anatomy.json"), workspace_root=ws, layers_path=str(char_dir / "layers.json"))

    spec_raw = json.loads(sp.read_text(encoding="utf-8"))
    spec_raw["master"] = "../../master.pgrid"
    spec_raw["anatomy"] = "../../anatomy.json"
    spec_raw["layers"] = "../../layers.json"
    sp.write_text(json.dumps(spec_raw, indent=2) + "\n", encoding="utf-8")

    choreo_raw = json.loads((clip_dir / "choreography.json").read_text(encoding="utf-8"))
    choreo_raw["anatomy"] = "../../anatomy.json"
    choreo_raw["layers"] = "../../layers.json"
    (clip_dir / "choreography.json").write_text(json.dumps(choreo_raw, indent=2) + "\n", encoding="utf-8")

    # Keep visual_plan.json strictly clip-local inside anims/idle/visual_plan.json (updating refs)
    vp_raw = json.loads((clip_dir / "visual_plan.json").read_text(encoding="utf-8"))
    vp_raw["anatomy"]["anatomy_ref"] = "../../anatomy.json"
    vp_raw["planes"]["layers_ref"] = "../../layers.json"
    (clip_dir / "visual_plan.json").write_text(json.dumps(vp_raw, indent=2) + "\n", encoding="utf-8")
    assert not (char_dir / "visual_plan.json").exists()

    anim_build(str(sp), workspace_root=str(ws), normal_maps=True)
    rep = run_gate(char_dir, workspace_root=str(ws), profile="deliver", build_missing=False)
    assert "missing-visual-plan" not in rep["deliverables"][0]["codes"]
    assert rep["overall_passed"] is True, f"expected suite gate PASS with clip-local visual_plan: {rep}"


def test_beat_strip_counts_all_penetrating_frames_beyond_max_frames_and_respects_unconstrained(tmp_path: Path):
    """Fix Round 1 (#1): penetration_frames counts across ALL frames even when max_frames truncates selection,
    and ground_policy='unconstrained' suppresses false red PEN alerts."""
    ws = tmp_path / "ws_bs_all_pen"
    ws.mkdir()
    (ws / ".git").mkdir()

    clip = ws / "clip4"
    sp = _make_blender_4layer_deliverable(ws, clip)
    # Expand to 4 frames: f0 (clean), f1 (clean hit frame), f2 (penetrates ground_y=25), f3 (clean)
    (clip / "f2.patch").write_text(
        "own -\nlayer detail_overlay\nown detail_overlay\nfill 12,26,4,3 6\n",
        encoding="utf-8",
    )
    (clip / "f3.patch").write_text(
        "own -\nlayer vfx_front\nown vfx_front\nfill 20,12,3,3 7\n",
        encoding="utf-8",
    )
    raw = json.loads(sp.read_text(encoding="utf-8"))
    raw["frames"].append({"id": "f3", "base": "f0", "patch": "f3.patch", "duration_ms": 90, "kind": "key", "events": []})
    sp.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")

    spec = load_spec(str(sp), workspace_root=str(ws))
    frames = resolve_frames(spec)

    # With max_frames=2, f0 and hit-frame f1 fill the 2 slots, excluding penetrating f2 from selected_frames!
    out_trunc = ws / "beat_trunc.png"
    rep_trunc = render_beat_strip(spec, frames, out_trunc, scale=3, max_frames=2, workspace_root=str(ws))
    assert rep_trunc["selected_frames"] == ["f0", "f1"]
    assert rep_trunc["penetration_frames"] == 1, "penetration_frames MUST count all frames, not only selected_frames!"

    # Switching to ground_policy='unconstrained' suppresses false penetration alerts and counts 0
    raw["ground_policy"] = "unconstrained"
    sp.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    spec_unc = load_spec(str(sp), workspace_root=str(ws))
    frames_unc = resolve_frames(spec_unc)
    out_unc = ws / "beat_unc.png"
    rep_unc = render_beat_strip(spec_unc, frames_unc, out_unc, scale=3, max_frames=4, workspace_root=str(ws))
    assert rep_unc["penetration_frames"] == 0
    unc_arr = np.asarray(Image.open(out_unc).convert("RGB"), dtype=np.uint8)
    bright_red = (unc_arr[..., 0] >= 230) & (unc_arr[..., 1] <= 60) & (unc_arr[..., 2] <= 60)
    assert int(bright_red.sum()) == 0, "unconstrained clip must not emit false red PEN alerts!"


def test_rebuild_without_split_vfx_or_combat_events_prunes_stale_sidecars_in_out_and_export_scale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Fix Round 1 (#2): rebuilding an existing out_dir (including POSIX-style in-place sessions)
    without --split-vfx / --normal-maps / --combat-events prunes stale sidecars in out/ and export_2x/."""
    from contextlib import contextmanager
    import pixelsmith.anim as anim_mod
    from pixelsmith.export_layers import (
        _verify_manifest_and_images_with_reader,
        _WindowsValidatedExportSession,
    )

    ws = tmp_path / "ws_stale_prune"
    ws.mkdir()
    (ws / ".git").mkdir()
    sp = _make_blender_4layer_deliverable(ws, ws / "clip_prune")
    out_dir = ws / "clip_prune" / "out"

    # 1. Build WITH split-vfx + normal-maps + combat-events + export-scale 2
    anim_build(
        str(sp),
        out_dir=str(out_dir),
        workspace_root=str(ws),
        split_vfx=True,
        normal_maps=True,
        combat_events=True,
        export_scale=2,
    )
    stale_root_names = [
        "blender_4layer_test_vfx_back.png",
        "blender_4layer_test_body.png",
        "blender_4layer_test_vfx_front.png",
        "blender_4layer_test_body_normal.png",
        "blender_4layer_test_normal.png",
        "blender_4layer_test_combat_events.json",
    ]
    stale_2x_names = [
        "blender_4layer_test_vfx_back.png",
        "blender_4layer_test_body.png",
        "blender_4layer_test_vfx_front.png",
        "blender_4layer_test_body_normal.png",
        "blender_4layer_test_normal.png",
    ]
    for fn in stale_root_names:
        assert (out_dir / fn).is_file(), f"expected {fn} after first build"
    for fn in stale_2x_names:
        assert (out_dir / "export_2x" / fn).is_file(), f"expected export_2x/{fn} after first build"
    assert (out_dir / "frames" / "blender_4layer_test_00_normal.png").is_file()

    # Place an unrelated user file in out_dir to ensure surgical pruning never deletes unrelated files
    keep_custom = out_dir / "custom_notes.txt"
    keep_custom.write_text("keep me\n", encoding="utf-8")

    # 2. Simulate an in-place POSIX-style session operating directly on existing out_dir
    #    (bypasses Windows fresh-staging swap so we directly verify remove_files & prune_stale_files!)
    prune_calls: list[tuple] = []
    remove_calls: list[tuple] = []

    class _InPlaceSession(_WindowsValidatedExportSession):
        def __init__(self, target_dir: Path) -> None:
            target_dir.mkdir(parents=True, exist_ok=True)
            self._target_abs = target_dir.resolve(strict=True)
            self._out_abs = self._target_abs
            self._root = self._target_abs
            self.publication_mode = "in_place_test"

        def commit(self) -> str:
            return "in_place_test"

        def abort(self) -> None:
            pass

        def remove_files(self, rel_dir_parts, names):
            removed = super().remove_files(rel_dir_parts, names)
            remove_calls.append((tuple(rel_dir_parts), sorted(names), sorted(removed)))
            return removed

        def prune_stale_files(self, rel_dir_parts, keep_names, suffix=".png"):
            removed = super().prune_stale_files(rel_dir_parts, keep_names, suffix=suffix)
            prune_calls.append((tuple(rel_dir_parts), suffix, sorted(removed)))
            return removed

        def verify_isolated_export(self):
            mb = self._read_rel_bytes("manifest.json")
            return _verify_manifest_and_images_with_reader(mb, self._read_rel_bytes)

    @contextmanager
    def _open_in_place(d):
        sess = _InPlaceSession(Path(d))
        yield sess

    monkeypatch.setattr(anim_mod, "open_isolated_export_session", _open_in_place)

    # Rebuild into the SAME out_dir with split_vfx=False, normal_maps=False, combat_events=False, export_scale=2
    anim_build(
        str(sp),
        out_dir=str(out_dir),
        workspace_root=str(ws),
        split_vfx=False,
        normal_maps=False,
        combat_events=False,
        export_scale=2,
    )

    for fn in stale_root_names:
        assert not (out_dir / fn).exists(), f"stale root sidecar {fn} was NOT pruned!"
    for fn in stale_2x_names:
        assert not (out_dir / "export_2x" / fn).exists(), f"stale export_2x/{fn} was NOT pruned!"
    assert not list((out_dir / "frames").glob("*_normal.png")), "stale frames/*_normal.png were NOT pruned!"
    assert keep_custom.is_file(), "surgical sidecar pruning must preserve unrelated files in out_dir!"
    assert any(c[0] == () and set(stale_root_names).issubset(set(c[2])) for c in remove_calls)
    assert any(c[0] == ("export_2x",) and set(stale_2x_names).issubset(set(c[2])) for c in prune_calls)

    # Standalone manifest verification still passes cleanly after in-place rebuild!
    assert verify_standalone_manifest(out_dir / "manifest.json", workspace_root=out_dir)["ok"] is True

    # Also verify real Windows staged rebuild leaves zero stale split/combat sidecars when toggled off
    monkeypatch.undo()
    anim_build(
        str(sp),
        out_dir=str(out_dir),
        workspace_root=str(ws),
        split_vfx=True,
        normal_maps=True,
        combat_events=True,
        export_scale=2,
    )
    assert (out_dir / "blender_4layer_test_vfx_front.png").is_file()
    anim_build(
        str(sp),
        out_dir=str(out_dir),
        workspace_root=str(ws),
        split_vfx=False,
        normal_maps=True,
        combat_events=False,
        export_scale=2,
    )
    assert not (out_dir / "blender_4layer_test_vfx_front.png").exists()
    assert not (out_dir / "blender_4layer_test_body_normal.png").exists()
    assert not (out_dir / "blender_4layer_test_combat_events.json").exists()
    assert not (out_dir / "export_2x" / "blender_4layer_test_vfx_front.png").exists()
    assert (out_dir / "blender_4layer_test_normal.png").is_file()
    gate_ok = run_gate(sp, workspace_root=str(ws), profile="deliver", build_missing=False)
    assert gate_ok["overall_passed"] is True, f"expected deliver gate PASS after toggling off split-vfx: {gate_ok}"

