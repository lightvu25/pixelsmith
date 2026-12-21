"""Tests for Task 6B: Pass-1/Pass-2 Body-Keyed Normal Cache Reconciliation
(`rig25d.py`, `normal_map.py`, `anim.py`).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
from pathlib import Path
from typing import Tuple

import numpy as np
from PIL import Image
import pytest

from pixelsmith.anatomy import save_parts_grid, write_anatomy_lock
from pixelsmith.anim import (
    _resolve_body_only_normal_bytes,
    _resolve_frame_normal_bytes,
    build as anim_build,
    compute_m2_body_composite,
    load_spec,
    resolve_frames,
    resolve_frames_with_trace,
)
from pixelsmith.body_lock import lock_body_layers, verify_body_lock
from pixelsmith.grid import Grid
from pixelsmith.layers import save_segments_grid
from pixelsmith.normal_map import (
    FLAT_NORMAL_RGBA,
    TRANSPARENT_NORMAL_RGBA,
    encode_normal_rgba,
    resolve_frame_normal_masks,
    synthesize_normal_map_2d,
    verify_normal_map_parity,
)
from pixelsmith.palette import load_palette
from pixelsmith.rig25d import draft_rig25d_animation, init_rig25d


def _find_clear_rect(mask: np.ndarray, w_box: int, h_box: int, max_y: int) -> Tuple[int, int]:
    """Find top-left `(x0, y0)` of a `(w_box, h_box)` box with zero True pixels in `mask` and `y < max_y`."""
    h, w = mask.shape
    y_lim = min(h - h_box, max_y - h_box + 1)
    for y0 in range(2, max(3, y_lim)):
        for x0 in range(2, w - w_box - 1):
            if not mask[y0 : y0 + h_box, x0 : x0 + w_box].any():
                return x0, y0
    raise AssertionError(f"could not find clear {w_box}x{h_box} rect")


def _find_occupied_rect(body_mask: np.ndarray, avoid_mask: np.ndarray, w_box: int, h_box: int) -> Tuple[int, int]:
    """Find top-left `(x0, y0)` inside `body_mask` that avoids `avoid_mask`."""
    h, w = body_mask.shape
    for y0 in range(1, h - h_box - 1):
        for x0 in range(1, w - w_box - 1):
            sub_b = body_mask[y0 : y0 + h_box, x0 : x0 + w_box]
            sub_a = avoid_mask[y0 : y0 + h_box, x0 : x0 + w_box]
            if sub_b.all() and not sub_a.any():
                return x0, y0
    # Fallback: any box with at least half body pixels and zero avoid pixels
    for y0 in range(1, h - h_box - 1):
        for x0 in range(1, w - w_box - 1):
            sub_b = body_mask[y0 : y0 + h_box, x0 : x0 + w_box]
            sub_a = avoid_mask[y0 : y0 + h_box, x0 : x0 + w_box]
            if int(sub_b.sum()) >= (w_box * h_box) // 2 and not sub_a.any():
                return x0, y0
    raise AssertionError(f"could not find occupied {w_box}x{h_box} rect")


def _make_blender_4layer_normal_project(ws: Path, clip_dir: Path) -> Path:
    """Create a 4-layer Blender-style M2 project with dual-keyed Pass-1 3D normal cache."""
    clip_dir.mkdir(parents=True, exist_ok=True)
    pal = load_palette("sweetie16")[:8]
    h, w = 32, 32
    c = np.full((h, w), -1, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)
    c[8:26, 10:22] = 2
    c[10:24, 12:20] = 4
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
    (clip_dir / "f1.patch").write_text("# empty Pass-1 delta\n", encoding="utf-8")
    (clip_dir / "f2.patch").write_text("# empty Pass-1 delta\n", encoding="utf-8")

    spec_obj = {
        "name": "blender_4layer_test",
        "pipeline_mode": "hybrid_3d_2d",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "style": "limited",
        "loop": False,
        "anchor": "bottom",
        "ground_policy": "fixed_floor",
        "ground_y": 25,
        "normal_maps": True,
        "normal_y_convention": "opengl",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100, "kind": "key"},
            {"id": "f2", "base": "f0", "patch": "f2.patch", "duration_ms": 100, "kind": "key"},
        ],
    }
    spec_p = clip_dir / "spec.json"
    spec_p.write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")
    write_anatomy_lock(str(clip_dir / "anatomy.json"), workspace_root=ws, layers_path=str(clip_dir / "layers.json"))

    # Synthesize distinctive analytic 3D-like normal map (distinct from 2D EDT!)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = np.clip((xx - 15.5) / 8.0, -0.7, 0.7) * 0.6 + 0.25
    ny = np.clip((16.5 - yy) / 10.0, -0.7, 0.7) * 0.5 - 0.15
    nz = np.sqrt(np.maximum(0.1, 1.0 - nx * nx - ny * ny))
    n_xyz = np.stack([nx, ny, nz], axis=-1)
    body_norm = encode_normal_rgba(n_xyz, c >= 0, y_convention="opengl")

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
            {
                "schema": "pixelsmith-normal-cache/1",
                "y_convention": "opengl",
                "frames": frames_cache,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return spec_p


def test_rig25d_pass2_vfx_and_detail_overlay_preserve_pass1_3d_normals_with_overlap_and_zero_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    ws = tmp_path / "ws_rig_reconcile"
    ws.mkdir()
    (ws / ".git").mkdir()

    rig_p = ws / "rig.json"
    rig_p.write_text(
        json.dumps(init_rig25d(archetype="humanoid", canvas_size=(64, 64)), indent=2),
        encoding="utf-8",
    )
    out_anim = ws / "attack"
    draft_rig25d_animation(rig_p, action="attack", out_dir=out_anim, frames=12, normal_maps=True)

    # 1. Verify rig25d emitted BOTH legacy sha256/normal_png AND body_sha256/body_normal_png
    cache_path = out_anim / "normals" / "normal_cache.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cache["schema"] == "pixelsmith-normal-cache/1"
    spec_pre = load_spec(str(out_anim / "spec.json"), workspace_root=str(ws))
    frames_pre = resolve_frames(spec_pre)
    for rf in frames_pre:
        fid = rf.spec.id
        entry = cache["frames"][fid]
        assert "sha256" in entry and "normal_png" in entry
        assert "body_sha256" in entry and "body_normal_png" in entry
        bp = out_anim / entry["body_normal_png"]
        assert bp.is_file(), f"missing {bp}"
        body_c, _body_p = compute_m2_body_composite(spec_pre, rf)
        expected_body_sha = hashlib.sha256(np.ascontiguousarray(body_c, dtype=np.int16).tobytes()).hexdigest()
        assert entry["body_sha256"] == expected_body_sha
        body_diff_rgba = np.asarray(Grid(body_c, rf.grid.palette).to_image(1).convert("RGBA"), dtype=np.uint8)
        body_norm_rgba = np.asarray(Image.open(bp).convert("RGBA"), dtype=np.uint8)
        assert verify_normal_map_parity(body_diff_rgba, body_norm_rgba, label=f"{fid}_body") == []

    # 2. Lock Pass-1 body layers (adds vfx_back=5, detail_overlay=35, vfx_front=50)
    lock_body_layers(out_anim / "spec.json", workspace_root=str(ws))

    # Inspect f5 and f6 geometry to pick clean non-colliding test rectangles
    spec_locked = load_spec(str(out_anim / "spec.json"), workspace_root=str(ws))
    frames_locked = resolve_frames(spec_locked)
    f5_rf = frames_locked[5]
    f6_rf = frames_locked[6]
    gy = int(spec_locked.ground_y) if spec_locked.ground_y is not None else 60
    f6_body_c, _ = compute_m2_body_composite(spec_locked, f6_rf)
    f6_body_op = f6_body_c >= 0
    f6_vfx_op = f6_rf.m2_state.layer_colors["vfx"] >= 0
    f6_any_op = f6_body_op | f6_vfx_op

    # Clear rect for standalone vfx_back (visible behind body)
    vb_x, vb_y = _find_clear_rect(f6_any_op, 4, 4, gy)
    # Clear rect for 6x4 detail_overlay patch (distinct from vfx_back & Pass-1 vfx; right 2x4 overlapped by vfx_front!)
    taken_mask = f6_any_op.copy()
    taken_mask[vb_y : vb_y + 4, vb_x : vb_x + 4] = True
    det_x, det_y = _find_clear_rect(taken_mask, 8, 4, gy)
    # f5 clear rect for vfx_front-only (testing empty detail_overlay fast-skip!)
    f5_op = f5_rf.grid.data >= 0
    vf5_x, vf5_y = _find_clear_rect(f5_op, 4, 4, gy)

    # Paint vfx_front-only on f5.patch (detail_overlay stays empty on f5!)
    f5_patch_p = out_anim / "f5.patch"
    f5_patch_p.write_text(
        f5_patch_p.read_text(encoding="utf-8")
        + f"\nown -\nlayer vfx_front\nown vfx_front\nfill {vf5_x},{vf5_y},4,4 5\n",
        encoding="utf-8",
    )

    # Also pick an occupied body rect to paint vfx_back behind the body (body 3D normal MUST win!)
    occ_x, occ_y = _find_occupied_rect(f6_body_op, f6_vfx_op, 3, 3)

    # Paint vfx_back (both visible outside body AND behind body!), 6x4 detail_overlay, and overlapping vfx_front on f6.patch
    # detail_overlay occupies [det_x..det_x+5, det_y..det_y+3] (6x4)
    # vfx_front overlaps right 2 cols [det_x+4..det_x+5, det_y..det_y+3] AND extends to [det_x+6..det_x+7, det_y..det_y+3]
    f6_patch_p = out_anim / "f6.patch"
    f6_patch_p.write_text(
        f6_patch_p.read_text(encoding="utf-8")
        + "\nown -\n"
        + f"layer vfx_back\nown vfx_back\nfill {vb_x},{vb_y},4,4 4\nfill {occ_x},{occ_y},3,3 4\n"
        + "own -\n"
        + f"layer detail_overlay\nown detail_overlay\nfill {det_x},{det_y},6,4 6\n"
        + "own -\n"
        + f"layer vfx_front\nown vfx_front\nfill {det_x + 4},{det_y},4,4 7\n",
        encoding="utf-8",
    )

    # Confirm Pass-1 body lock is still 100% intact
    spec_p2 = load_spec(str(out_anim / "spec.json"), workspace_root=str(ws))
    frames_p2, _ = resolve_frames_with_trace(spec_p2)
    assert verify_body_lock(spec_p2, frames_p2) == []

    # 3. Verify empty detail_overlay fast-skip on f5 (VFX-only Pass-2 edit) -> 0 synthesize_normal_map_2d calls!
    import pixelsmith.normal_map as nm_mod

    synth_calls = []
    orig_synth = nm_mod.synthesize_normal_map_2d

    def _counting_synth(*args, **kwargs):
        synth_calls.append((args, kwargs))
        return orig_synth(*args, **kwargs)

    monkeypatch.setattr(nm_mod, "synthesize_normal_map_2d", _counting_synth)
    _f5_norm_bytes, _ = _resolve_frame_normal_bytes(spec_p2, [frames_p2[5]], columns=1, y_convention="opengl")
    assert len(synth_calls) == 0, "empty detail_overlay on f5 must fast-skip synthesize_normal_map_2d!"
    _f5_body_bytes, _ = _resolve_body_only_normal_bytes(spec_p2, [frames_p2[5]], columns=1, y_convention="opengl")
    assert len(synth_calls) == 0, "empty detail_overlay on f5 body-only normal must fast-skip synthesize_normal_map_2d!"
    monkeypatch.setattr(nm_mod, "synthesize_normal_map_2d", orig_synth)

    # 4. Build with --normal-maps and resolve body-only normals
    summ = anim_build(str(out_anim / "spec.json"), workspace_root=str(ws), normal_maps=True)
    out_d = Path(summ["out_dir"])

    full_n6 = np.asarray(Image.open(out_d / "frames" / "humanoid_attack_06_normal.png").convert("RGBA"), dtype=np.uint8)
    full_d6 = np.asarray(Image.open(out_d / "frames" / "humanoid_attack_06.png").convert("RGBA"), dtype=np.uint8)
    cached_body_n6 = np.asarray(
        Image.open(out_anim / "normals" / "f6_body_normal.png").convert("RGBA"),
        dtype=np.uint8,
    )

    body_norm_frame_bytes, body_norm_sheet_bytes = _resolve_body_only_normal_bytes(
        spec_p2, frames_p2, columns=None, y_convention="opengl"
    )
    body_n6 = np.asarray(Image.open(io.BytesIO(body_norm_frame_bytes[6])).convert("RGBA"), dtype=np.uint8)

    # Build expected body-only diffuse for f6 (non-VFX body + detail_overlay)
    f6_body_c_p2, _ = compute_m2_body_composite(spec_p2, frames_p2[6])
    f6_det_c_p2 = frames_p2[6].m2_state.layer_colors["detail_overlay"]
    f6_body_plus_det = np.where(f6_det_c_p2 >= 0, f6_det_c_p2, f6_body_c_p2)
    body_d6 = np.asarray(Grid(f6_body_plus_det, frames_p2[6].grid.palette).to_image(1).convert("RGBA"), dtype=np.uint8)

    # Assertion 1: Unoccluded Pass-1 rig25d body pixels match normals/f6_body_normal.png RGB VERBATIM!
    f6_vfx_all_front = (frames_p2[6].m2_state.layer_colors["vfx"] >= 0) | (
        frames_p2[6].m2_state.layer_colors["vfx_front"] >= 0
    )
    unocc_body_m = (f6_body_c_p2 >= 0) & (~f6_vfx_all_front) & (f6_det_c_p2 < 0)
    assert unocc_body_m.any()
    assert np.array_equal(full_n6[unocc_body_m], cached_body_n6[unocc_body_m]), (
        "unoccluded Pass-1 rig25d body pixels must match cached f6_body_normal.png verbatim!"
    )
    # In body-only normal, ALL Pass-1 body pixels (unoccluded by detail_overlay, even under Pass-1 vfx!) match verbatim!
    body_only_unocc_m = (f6_body_c_p2 >= 0) & (f6_det_c_p2 < 0)
    assert np.array_equal(body_n6[body_only_unocc_m], cached_body_n6[body_only_unocc_m]), (
        "body-only normal must preserve Pass-1 3D body normals verbatim even under VFX!"
    )

    # Assertion 2: Unoccluded detail_overlay pixels have non-flat 2D EDT normals (not all (128,128,255))
    unocc_det_slice = full_n6[det_y : det_y + 4, det_x : det_x + 4]
    assert np.all(unocc_det_slice[..., 3] == 255)
    assert not np.all(unocc_det_slice == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8)), (
        "unoccluded detail_overlay 4x4 patch must receive non-flat 2D EDT relief!"
    )
    # Body-only normal gives ALL detail_overlay pixels (even those under vfx_front in full frame) 2D EDT relief
    body_det_slice = body_n6[det_y : det_y + 4, det_x : det_x + 6]
    assert np.all(body_det_slice[..., 3] == 255)
    assert not np.all(body_det_slice == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))

    # Assertion 3: vfx_front pixels — INCLUDING those overlapping detail_overlay! — encode flat (128,128,255,255)
    overlap_slice = full_n6[det_y : det_y + 4, det_x + 4 : det_x + 6]
    vf_standalone_slice = full_n6[det_y : det_y + 4, det_x + 6 : det_x + 8]
    assert np.all(overlap_slice == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8)), (
        "Condition C2a: vfx_front pixels overlapping detail_overlay MUST encode flat (128,128,255,255)!"
    )
    assert np.all(vf_standalone_slice == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))

    # Assertion 4: vfx_back visible pixels encode flat (128,128,255,255) in full normal, TRANSPARENT in body-only!
    # Meanwhile vfx_back pixels BEHIND body (occ_x, occ_y) are occluded by body and MUST preserve Pass-1 3D normal!
    vb_slice_full = full_n6[vb_y : vb_y + 4, vb_x : vb_x + 4]
    assert np.all(vb_slice_full == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))
    assert np.array_equal(
        full_n6[occ_y : occ_y + 3, occ_x : occ_x + 3],
        cached_body_n6[occ_y : occ_y + 3, occ_x : occ_x + 3],
    ), "body Pass-1 3D normal must overwrite vfx_back pixels painted behind body!"
    vb_slice_body = body_n6[vb_y : vb_y + 4, vb_x : vb_x + 4]
    assert np.all(vb_slice_body == np.array(TRANSPARENT_NORMAL_RGBA, dtype=np.uint8))
    vf_only_slice_body = body_n6[det_y : det_y + 4, det_x + 6 : det_x + 8]
    assert np.all(vf_only_slice_body == np.array(TRANSPARENT_NORMAL_RGBA, dtype=np.uint8))

    # Assertion 5: verify_normal_map_parity == [] on BOTH full normal sheet AND body-only normal sheet!
    assert verify_normal_map_parity(full_d6, full_n6, label="f6_full") == []
    assert verify_normal_map_parity(body_d6, body_n6, label="f6_body_only") == []
    full_sheet_d = np.asarray(Image.open(out_d / "humanoid_attack.png").convert("RGBA"), dtype=np.uint8)
    full_sheet_n = np.asarray(Image.open(out_d / "humanoid_attack_normal.png").convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(full_sheet_d, full_sheet_n, label="full_sheet") == []

    # Build body-only diffuse sheet across all 12 frames and verify sheet-level parity
    body_sheet_cols = len(frames_p2)
    h0, w0 = frames_p2[0].grid.height, frames_p2[0].grid.width
    body_diff_sheet = np.zeros((h0, w0 * body_sheet_cols, 4), dtype=np.uint8)
    for idx, rf in enumerate(frames_p2):
        bc, _ = compute_m2_body_composite(spec_p2, rf)
        dc = rf.m2_state.layer_colors["detail_overlay"]
        bpd = np.where(dc >= 0, dc, bc)
        body_diff_sheet[:, idx * w0 : (idx + 1) * w0] = np.asarray(
            Grid(bpd, rf.grid.palette).to_image(1).convert("RGBA"), dtype=np.uint8
        )
    body_norm_sheet = np.asarray(Image.open(io.BytesIO(body_norm_sheet_bytes)).convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(body_diff_sheet, body_norm_sheet, label="body_only_sheet") == []


def test_legacy_normal_cache_without_body_sha256_works_and_mutated_body_falls_back_to_edt(tmp_path: Path):
    ws = tmp_path / "ws_legacy_and_mutated"
    ws.mkdir()
    (ws / ".git").mkdir()

    # Case A: Legacy v1.5.1 normal_cache.json WITHOUT body_sha256/body_normal_png
    clip_legacy = ws / "clip_legacy"
    spec_p = _make_blender_4layer_normal_project(ws, clip_legacy)
    cache_p = clip_legacy / "normals" / "normal_cache.json"
    raw_cache = json.loads(cache_p.read_text(encoding="utf-8"))
    for fid in list(raw_cache["frames"]):
        raw_cache["frames"][fid].pop("body_sha256", None)
        raw_cache["frames"][fid].pop("body_normal_png", None)
    cache_p.write_text(json.dumps(raw_cache, indent=2) + "\n", encoding="utf-8")

    # Add Pass-2 vfx_front on f1 only; f0 stays unmodified
    (clip_legacy / "f1.patch").write_text(
        "layer vfx_front\nown vfx_front\nfill 2,2,4,4 5\n",
        encoding="utf-8",
    )
    summ_leg = anim_build(str(spec_p), workspace_root=str(ws), normal_maps=True)
    out_leg = Path(summ_leg["out_dir"])
    cached_f0_bytes = (clip_legacy / "normals" / "f0_normal.png").read_bytes()
    assert (out_leg / "frames" / "blender_4layer_test_00_normal.png").read_bytes() == cached_f0_bytes
    d1_leg = np.asarray(Image.open(out_leg / "frames" / "blender_4layer_test_01.png").convert("RGBA"), dtype=np.uint8)
    n1_leg = np.asarray(
        Image.open(out_leg / "frames" / "blender_4layer_test_01_normal.png").convert("RGBA"),
        dtype=np.uint8,
    )
    assert verify_normal_map_parity(d1_leg, n1_leg, label="legacy_f1") == []
    assert np.all(n1_leg[2:6, 2:6] == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))

    # Case B: Dual-keyed cache, but a body pixel is mutated on f1 -> MUST fall back to 2D EDT (never return stale 3D!)
    clip_mut = ws / "clip_mut"
    spec_mut_p = _make_blender_4layer_normal_project(ws, clip_mut)
    cached_body_n = np.asarray(Image.open(clip_mut / "normals" / "f1_body_normal.png").convert("RGBA"), dtype=np.uint8)
    # Mutate 1 pixel on body layer (keeps opaque mask identical? Change color index at 14,14 -> body_sha256 changes!)
    (clip_mut / "f1.patch").write_text(
        "layer body\nown torso\nset 14,14 6\n",
        encoding="utf-8",
    )
    summ_mut = anim_build(str(spec_mut_p), workspace_root=str(ws), normal_maps=True)
    out_mut = Path(summ_mut["out_dir"])
    n1_mut = np.asarray(
        Image.open(out_mut / "frames" / "blender_4layer_test_01_normal.png").convert("RGBA"),
        dtype=np.uint8,
    )
    d1_mut = np.asarray(Image.open(out_mut / "frames" / "blender_4layer_test_01.png").convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(d1_mut, n1_mut, label="mutated_f1") == []
    assert not np.array_equal(n1_mut, cached_body_n), "mutated body must NOT return stale cached Pass-1 normals!"

    # Also confirm body-only normal rejects stale cache when body mutated
    spec_mut = load_spec(str(spec_mut_p), workspace_root=str(ws))
    frames_mut = resolve_frames(spec_mut)
    b_bytes_mut, _ = _resolve_body_only_normal_bytes(spec_mut, frames_mut, columns=None, y_convention="opengl")
    bn1_mut = np.asarray(Image.open(io.BytesIO(b_bytes_mut[1])).convert("RGBA"), dtype=np.uint8)
    assert not np.array_equal(bn1_mut, cached_body_n)
    assert verify_normal_map_parity(d1_mut, bn1_mut, label="mutated_f1_body") == []

    # Case C: Symlinked / junctioned body_normal_png inside normal_cache.json MUST be rejected (falls back to 2D EDT!)
    clip_sym = ws / "clip_sym"
    spec_sym_p = _make_blender_4layer_normal_project(ws, clip_sym)
    # Paint vfx_front on f1 so Path 1 misses and Path 2 attempts to read body_normal_png!
    (clip_sym / "f1.patch").write_text(
        "layer vfx_front\nown vfx_front\nfill 2,2,4,4 5\n",
        encoding="utf-8",
    )
    # Create a distinctive poisoned body normal inside clip_sym/poison_dir and link normals/alias -> poison_dir
    poison_dir = clip_sym / "poison_dir"
    poison_dir.mkdir()
    orig_body_n = np.asarray(Image.open(clip_sym / "normals" / "f1_body_normal.png").convert("RGBA"), dtype=np.uint8)
    poison_body_n = orig_body_n.copy()
    op_b = poison_body_n[..., 3] == 255
    poison_body_n[op_b, 0] = 210
    poison_body_n[op_b, 1] = 45
    poison_body_n[op_b, 2] = 190
    Image.fromarray(poison_body_n, mode="RGBA").save(poison_dir / "f1_body_normal.png", format="PNG")

    alias_dir = clip_sym / "normals" / "alias"
    linked = False
    try:
        alias_dir.symlink_to(poison_dir, target_is_directory=True)
        linked = True
    except OSError:
        if os.name == "nt":
            r = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(alias_dir), str(poison_dir)],
                capture_output=True,
                text=True,
            )
            linked = r.returncode == 0
    if not linked:
        pytest.skip("symlinks/junctions unavailable in this environment")

    sym_cache_p = clip_sym / "normals" / "normal_cache.json"
    sym_cache = json.loads(sym_cache_p.read_text(encoding="utf-8"))
    sym_cache["frames"]["f1"]["body_normal_png"] = "normals/alias/f1_body_normal.png"
    sym_cache_p.write_text(json.dumps(sym_cache, indent=2) + "\n", encoding="utf-8")

    summ_sym = anim_build(str(spec_sym_p), workspace_root=str(ws), normal_maps=True)
    n1_sym = np.asarray(
        Image.open(Path(summ_sym["out_dir"]) / "frames" / "blender_4layer_test_01_normal.png").convert("RGBA"),
        dtype=np.uint8,
    )
    assert not np.array_equal(n1_sym[op_b], poison_body_n[op_b]), (
        "symlinked/junctioned body_normal_png MUST be rejected, never read!"
    )

    # Also test body-only normal rejects symlinked body_normal_png
    spec_sym = load_spec(str(spec_sym_p), workspace_root=str(ws))
    frames_sym = resolve_frames(spec_sym)
    b_bytes_sym, _ = _resolve_body_only_normal_bytes(spec_sym, frames_sym, columns=None, y_convention="opengl")
    bn1_sym = np.asarray(Image.open(io.BytesIO(b_bytes_sym[1])).convert("RGBA"), dtype=np.uint8)
    assert not np.array_equal(bn1_sym[op_b], poison_body_n[op_b]), (
        "body-only normal MUST reject symlinked/junctioned body_normal_png!"
    )

    # Also test path-traversal "../outside.png" in body_normal_png is rejected cleanly
    sym_cache["frames"]["f1"]["body_normal_png"] = "../clip_legacy/normals/f0_normal.png"
    sym_cache_p.write_text(json.dumps(sym_cache, indent=2) + "\n", encoding="utf-8")
    summ_trav = anim_build(str(spec_sym_p), workspace_root=str(ws), normal_maps=True)
    n1_trav = np.asarray(
        Image.open(Path(summ_trav["out_dir"]) / "frames" / "blender_4layer_test_01_normal.png").convert("RGBA"),
        dtype=np.uint8,
    )
    d1_trav = np.asarray(
        Image.open(Path(summ_trav["out_dir"]) / "frames" / "blender_4layer_test_01.png").convert("RGBA"),
        dtype=np.uint8,
    )
    assert verify_normal_map_parity(d1_trav, n1_trav, label="trav_f1") == []
    assert not np.array_equal(n1_trav[op_b], orig_body_n[op_b])


def test_2d_edt_fallback_gives_detail_overlay_relief_and_keeps_overlapping_vfx_front_flat(tmp_path: Path):
    """Condition C2a: resolve_frame_normal_masks excludes detail_overlay strictly by top visible layer,
    even when LINEAGE_VFX_SMEAR is stamped on detail_overlay, while vfx_front overlapping detail_overlay stays flat!
    """
    ws = tmp_path / "ws_edt_c2a"
    ws.mkdir()
    (ws / ".git").mkdir()

    clip_dir = ws / "clip"
    spec_p = _make_blender_4layer_normal_project(ws, clip_dir)
    # Remove normal_cache.json completely so we exercise pure 2D EDT fallback!
    (clip_dir / "normals" / "normal_cache.json").unlink()

    # Paint vfx_back [2..5, 2..5], detail_overlay [2..7, 14..17] (6x4), and vfx_front overlapping [6..9, 14..17]
    (clip_dir / "f1.patch").write_text(
        "layer vfx_back\nown vfx_back\nfill 2,2,4,4 3\n"
        "own -\nlayer detail_overlay\nown detail_overlay\nfill 2,14,6,4 6\n"
        "own -\nlayer vfx_front\nown vfx_front\nfill 6,14,4,4 7\n",
        encoding="utf-8",
    )

    spec = load_spec(str(spec_p), workspace_root=str(ws))
    # Use resolve_frames_with_trace so LINEAGE_VFX_SMEAR is stamped onto detail_overlay (the exact C2a trap!)
    frames, _ops = resolve_frames_with_trace(spec)
    rf1 = frames[1]

    part_g, vfx_m = resolve_frame_normal_masks(spec, rf1)
    assert vfx_m is not None

    # Unoccluded detail_overlay pixels [14:18, 2:6] MUST NOT be in vfx_m!
    assert not vfx_m[14:18, 2:6].any(), (
        "Condition C2a: unoccluded detail_overlay pixels must be excluded from vfx_m despite LINEAGE_VFX_SMEAR!"
    )
    # vfx_front pixels overlapping detail_overlay [14:18, 6:8] AND standalone [14:18, 8:10] MUST be in vfx_m!
    assert vfx_m[14:18, 6:8].all(), (
        "Condition C2a: vfx_front pixels overlapping detail_overlay MUST remain True in vfx_m!"
    )
    assert vfx_m[14:18, 8:10].all()
    # Unoccluded vfx_back pixels [2:6, 2:6] MUST be in vfx_m!
    assert vfx_m[2:6, 2:6].all()

    # Synthesize 2D EDT normal map and verify actual normal pixel values
    n_rgba = synthesize_normal_map_2d(rf1.grid, part_grid=part_g, vfx_mask=vfx_m, y_convention="opengl")
    d_rgba = np.asarray(rf1.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(d_rgba, n_rgba, label="c2a_edt") == []

    # Unoccluded detail_overlay receives genuine non-flat 2D EDT relief
    assert not np.all(n_rgba[14:18, 2:6] == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))
    # Overlapping vfx_front + standalone vfx_front + vfx_back ALL encode flat (128, 128, 255, 255)
    assert np.all(n_rgba[14:18, 6:10] == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))
    assert np.all(n_rgba[2:6, 2:6] == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))


def test_blender_4layer_pass2_vfx_and_detail_overlay_preserve_pass1_3d_normals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Blender Mode-2 4-layer stack preserves Pass-1 3D normals verbatim after Pass-2 VFX & detail_overlay edits."""
    ws = tmp_path / "ws_blender_reconcile"
    ws.mkdir()
    (ws / ".git").mkdir()

    clip_dir = ws / "clip"
    spec_p = _make_blender_4layer_normal_project(ws, clip_dir)
    # f1: vfx_front only (empty detail_overlay -> fast-skip!)
    (clip_dir / "f1.patch").write_text(
        "layer vfx_front\nown vfx_front\nfill 2,2,4,4 7\n",
        encoding="utf-8",
    )
    # f2: vfx_back partly outside & partly behind body (x=8..11, y=10..13; body starts at x=10),
    #     detail_overlay ON TOP of body (x=10..15, y=16..19; 6x4),
    #     vfx_front overlapping right 2 cols of detail_overlay ON TOP of body (x=14..17, y=16..19)
    (clip_dir / "f2.patch").write_text(
        "layer vfx_back\nown vfx_back\nfill 8,10,4,4 3\n"
        "own -\nlayer detail_overlay\nown detail_overlay\nfill 10,16,6,4 6\n"
        "own -\nlayer vfx_front\nown vfx_front\nfill 14,16,4,4 7\n",
        encoding="utf-8",
    )

    spec = load_spec(str(spec_p), workspace_root=str(ws))
    frames, _ = resolve_frames_with_trace(spec)
    cached_body_n = np.asarray(Image.open(clip_dir / "normals" / "f2_body_normal.png").convert("RGBA"), dtype=np.uint8)

    # Confirm fast-skip on f1 (vfx_front only, empty detail_overlay)
    import pixelsmith.normal_map as nm_mod

    calls = []
    orig_synth = nm_mod.synthesize_normal_map_2d

    def _spy(*args, **kwargs):
        calls.append(1)
        return orig_synth(*args, **kwargs)

    monkeypatch.setattr(nm_mod, "synthesize_normal_map_2d", _spy)
    f_bytes, _ = _resolve_frame_normal_bytes(spec, frames, columns=None, y_convention="opengl")
    # f0 hits Path 1 (0 synth), f1 hits Path 2 with empty detail_overlay (0 synth), f2 hits Path 2 with non-empty detail_overlay (1 synth)!
    assert len(calls) == 1, f"expected exactly 1 synthesize_normal_map_2d call (f2 detail_overlay only), got {len(calls)}"

    calls.clear()
    b_bytes, _ = _resolve_body_only_normal_bytes(spec, frames, columns=None, y_convention="opengl")
    assert len(calls) == 1, f"expected exactly 1 body-only synthesize_normal_map_2d call (f2 detail_overlay), got {len(calls)}"
    monkeypatch.setattr(nm_mod, "synthesize_normal_map_2d", orig_synth)

    n2_full = np.asarray(Image.open(io.BytesIO(f_bytes[2])).convert("RGBA"), dtype=np.uint8)
    n2_body = np.asarray(Image.open(io.BytesIO(b_bytes[2])).convert("RGBA"), dtype=np.uint8)
    body_op = frames[2].m2_state.layer_colors["body"] >= 0
    det_op = frames[2].m2_state.layer_colors["detail_overlay"] >= 0
    vf_op = frames[2].m2_state.layer_colors["vfx_front"] >= 0

    # Unoccluded body pixels (including over vfx_back at x=10..11, y=10..13!) match Pass-1 3D normal verbatim!
    unocc_body = body_op & (~det_op) & (~vf_op)
    assert unocc_body.any()
    assert np.array_equal(n2_full[unocc_body], cached_body_n[unocc_body])
    assert np.array_equal(n2_full[10:14, 10:12], cached_body_n[10:14, 10:12])
    # Body-only preserves Pass-1 3D normal everywhere on body not covered by detail_overlay (even under vfx_front at x=16..17!)
    assert np.array_equal(n2_body[body_op & (~det_op)], cached_body_n[body_op & (~det_op)])
    # Unoccluded detail_overlay ON TOP of body [16:20, 10:14] gets 2D EDT relief (non-flat)
    assert not np.all(n2_full[16:20, 10:14] == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))
    # vfx_front overlapping detail_overlay [16:20, 14:16] & body [16:20, 16:18] encodes flat in full normal
    assert np.all(n2_full[16:20, 14:18] == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))
    # In body-only normal, the overlapped detail_overlay [16:20, 14:16] is revealed with its 2D EDT normal (NOT flat!)
    assert not np.all(n2_body[16:20, 10:16] == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))
    # Visible vfx_back outside body [10:14, 8:10] is flat in full normal and transparent in body-only normal!
    assert np.all(n2_full[10:14, 8:10] == np.array(FLAT_NORMAL_RGBA, dtype=np.uint8))
    assert np.all(n2_body[10:14, 8:10] == np.array(TRANSPARENT_NORMAL_RGBA, dtype=np.uint8))
    # Exact alpha parity on both full and body-only!
    d2_full = np.asarray(frames[2].grid.to_image(1).convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(d2_full, n2_full, label="blender_f2_full") == []
    bpd2 = np.where(det_op, frames[2].m2_state.layer_colors["detail_overlay"], frames[2].m2_state.layer_colors["body"])
    d2_body = np.asarray(Grid(bpd2, frames[2].grid.palette).to_image(1).convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(d2_body, n2_body, label="blender_f2_body") == []
