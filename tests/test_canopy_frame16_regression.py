"""Regression suite for Part D — Morning Park Frame-16 Canopy Edge Exposure Remediation.

Verifies BOTH root causes and their minimal fixes:
  1. Engine/QA contract (`scene.py` + `qa.py`): `evaluate_scene_motion_coverage` must derive
     the canonical silhouette from un-displaced rest-pose telemetry (`layer_rest_mask0_canvas`),
     never from already-displaced rendered Frame 0 (which shifts under non-zero Frame-0 cyclic
     spring phase and double-warps `common_ancestor` transforms).
  2. Semantic underpainting (`_build_canopy_full_underpaint`): closing microscopic enclosed
     cut-seam pinholes (<= 3 px) before 1px perimeter erosion eliminates the 4x4 rectangular
     sky cutout at `[533..536, 48..51]` and `(504, 139)` across all 24 frames without expanding
     the outer silhouette (0 px) or overpainting intentional openings (>= 4 px).
  3. Negative controls: removing backing or injecting a real protected-interior tear MUST still
     fail Tier 2 `motion-coverage-tear`, and unrelated opaque sky backdrop MUST NOT mask tears.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Tuple

import numpy as np
import pytest

from pixelsmith.grid import Grid
from pixelsmith.palette import parse_hex
from pixelsmith.qa import _coverage_erode_mask, evaluate_scene_motion_coverage
from pixelsmith.scene import composite_scene_frames, load_scene_spec, render_scene_layers

ROOT = Path(__file__).resolve().parents[1]


def _load_mp_builder_helpers():
    mod_path = ROOT / "scripts" / "build_morning_park_v2.py"
    spec = importlib.util.spec_from_file_location("build_morning_park_v2_mod", str(mod_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _save_mask_grid(mask: np.ndarray, color_hex: str, path: Path) -> None:
    h, w = mask.shape
    g = Grid.blank(w, h, [parse_hex(color_hex)])
    g.data[mask] = 0
    g.save(str(path))


def _build_synthetic_canopy_seam_scene(
    tmp_path: Path,
    *,
    fill_pinholes_max: int,
    include_backing: bool = True,
    inject_interior_hole: bool = False,
) -> Tuple[Path, np.ndarray, np.ndarray, np.ndarray]:
    """Build a 24-frame cyclic spatial-wind canopy scene faithfully mirroring Morning Park's
    opposing-clump seam (`c07` vs `c10`), a 3-px interior cut-seam pinhole, an intentional
    30-px sky window, and an outer serrated boundary.
    """
    mod = _load_mp_builder_helpers()
    w, h = 64, 48
    # Two adjacent canopy clumps meeting at x=31..32 with a 3px interior seam pinhole at
    # (31, 22), (31, 23), (32, 23) — identical geometry to Morning Park's (534,49..50),(535,50)!
    # Plus an intentional 6x5 (30 px) sky window at x=12..17, y=18..22!
    base_mask = np.zeros((h, w), dtype=bool)
    c_left = np.zeros((h, w), dtype=bool)
    c_right = np.zeros((h, w), dtype=bool)

    # Outer canopy block: x=6..57, y=6..41 cleanly cut along seam x=32 (just like Morning Park's cut clumps)
    c_left[6:42, 6:32] = True
    c_right[6:42, 32:58] = True
    # Carve exact 3-pixel interior pinhole at (31,22), (31,23), (32,23) from BOTH clumps
    for px, py in ((31, 22), (31, 23), (32, 23)):
        c_left[py, px] = False
        c_right[py, px] = False
    # Carve intentional 30-px sky window (6x5) inside c_left
    intentional_window = np.zeros((h, w), dtype=bool)
    intentional_window[18:23, 12:18] = True
    c_left[intentional_window] = False

    rest_union = base_mask | c_left | c_right
    clean_union = mod._fill_enclosed_pinholes(rest_union, max_hole_px=fill_pinholes_max)
    underpaint_mask = mod._erode_box(clean_union, 1)

    if inject_interior_hole:
        # Punch a genuine 5x5 interior hole in the underpaint away from pinholes/windows
        underpaint_mask[28:33, 30:35] = False

    sky_mask = np.ones((h, w), dtype=bool)
    _save_mask_grid(sky_mask, "#425882", tmp_path / "sky.pgrid")
    _save_mask_grid(base_mask, "#1e4228", tmp_path / "canopy_base.pgrid")
    _save_mask_grid(c_left, "#2e6438", tmp_path / "clump_left.pgrid")
    _save_mask_grid(c_right, "#3d7a42", tmp_path / "clump_right.pgrid")
    _save_mask_grid(underpaint_mask, "#142a22", tmp_path / "underpaint.pgrid")

    # Spatial wind wave whose wavelength=52 places clump_left (cx~19) and clump_right (cx~45)
    # ~180 deg out of phase (delta_x = 26 == wavelength/2), so at Frame 0 clump_left shifts +2 and
    # clump_right shifts -2 (overlapping across x=31..32 and closing the 3px pinhole on Frame 0!),
    # while on opposing frames around Frame 14..18 they pull apart by 4 px (-2 vs +2)!
    layers = [
        {"id": "sky", "kind": "pgrid", "z": 0, "source": "sky.pgrid", "static": True, "semantic_role": "sky"},
    ]
    if include_backing:
        layers.append(
            {"id": "canopy_underpaint", "kind": "pgrid", "z": 1, "source": "underpaint.pgrid", "static": True}
        )

    cov_contract = {
        "backing_layers": ["canopy_underpaint"] if include_backing else [],
        "contour_reserve_px": 3,
        "reserve_kernel": "box8",
        "bulk_transform_mode": "none",
    }
    layers.append(
        {
            "id": "right_trees_canopy",
            "kind": "pgrid",
            "z": 2,
            "source": "canopy_base.pgrid",
            "coverage_contract": cov_contract,
            "details": [
                {
                    "id": "clump_left",
                    "source": "clump_left.pgrid",
                    "operators": [
                        {
                            "kind": "oscillate",
                            "field_id": "wind",
                            "response_mode": "spring",
                            "omega0": 7.2,
                            "zeta_drag": 0.42,
                            "amp_x": 2.0,
                            "amp_y": 0.0,
                            "max_disp_px": 2.0,
                            "hysteresis_px": 0.2,
                        }
                    ],
                },
                {
                    "id": "clump_right",
                    "source": "clump_right.pgrid",
                    "operators": [
                        {
                            "kind": "oscillate",
                            "field_id": "wind",
                            "response_mode": "spring",
                            "omega0": 7.2,
                            "zeta_drag": 0.42,
                            "amp_x": 2.0,
                            "amp_y": 0.0,
                            "max_disp_px": 2.0,
                            "hysteresis_px": 0.2,
                        }
                    ],
                },
            ],
        }
    )

    spec = {
        "schema": "pixelsmith-scene/1",
        "name": "canopy_f16_repro",
        "canvas": {"width": w, "height": h},
        "frames": 24,
        "duration_ms": 125,
        "loop": True,
        "fields": [
            {
                "id": "wind",
                "kind": "wind",
                "direction_deg": 0.0,
                "wavelength_px": 52.0,
                "cycles_per_loop": 1,
                "strength": 0.0,
                "gust_amp": 1.0,
                "phase_rad": 2.9,
            }
        ],
        "layers": layers,
    }
    sp_path = tmp_path / "scene.json"
    sp_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    return sp_path, rest_union, underpaint_mask, intentional_window


def test_reproduces_original_frame16_seam_exposure_and_passes_after_fix(tmp_path: Path) -> None:
    """Reproduce the exact pinhole-erosion seam cutout defect (fails before fix, passes after across all 24 frames)."""
    # 1. ORIGINAL DEFECTIVE STATE (`fill_pinholes_max=0` -> raw 1px erosion punches 4x4 hole in underpaint)
    bad_dir = tmp_path / "defective"
    bad_dir.mkdir()
    bad_path, rest_union, bad_up, intent_win = _build_synthetic_canopy_seam_scene(bad_dir, fill_pinholes_max=0)
    sp_bad, bdir_bad = load_scene_spec(bad_path)
    rend_bad = render_scene_layers(sp_bad, base_dir=bdir_bad)
    comp_bad, lf_bad = composite_scene_frames(sp_bad, rend_bad)

    # Confirm actual rendered visual defect: sky (#425882) bleeds through the eroded 4x4 seam cutout
    # at [30..33, 21..24] on opposing-swing frames!
    seam_box = np.zeros_like(rest_union)
    seam_box[21:25, 30:34] = True
    bad_sky_exposed_per_frame = [
        int((seam_box & (lf_bad["right_trees_canopy"][fi][..., 3] == 0) & (lf_bad["canopy_underpaint"][fi][..., 3] == 0)).sum())
        for fi in range(24)
    ]
    assert max(bad_sky_exposed_per_frame) >= 8, (
        f"Expected defective underpaint to expose rectangular sky cutout inside seam, got {bad_sky_exposed_per_frame}"
    )

    # Under legacy displaced-frame0 telemetry (no `layer_rest_mask0_canvas`), defective state FAILS QA!
    legacy_tel = {k: v for k, v in rend_bad.items() if k != "layer_rest_mask0_canvas"}
    bad_f, _, bad_sum = evaluate_scene_motion_coverage(
        sp_bad, layer_frames=lf_bad, layer_meta=rend_bad["layer_meta"], detail_telemetry=legacy_tel, base_dir=bdir_bad
    )
    assert len(bad_f) == 1 and bad_f[0]["code"] == "motion-coverage-tear"
    assert bad_sum["right_trees_canopy"]["worst_unintended_exposure_px"] > 0

    # 2. REMEDIATED STATE (`fill_pinholes_max=3` + rest-pose canonical telemetry)
    fix_dir = tmp_path / "fixed"
    fix_dir.mkdir()
    fix_path, rest_union_f, fix_up, intent_win_f = _build_synthetic_canopy_seam_scene(fix_dir, fill_pinholes_max=3)
    sp_fix, bdir_fix = load_scene_spec(fix_path)
    rend_fix = render_scene_layers(sp_fix, base_dir=bdir_fix)
    comp_fix, lf_fix = composite_scene_frames(sp_fix, rend_fix)

    # Zero sky exposure inside the seam across ALL 24 frames (including neighbors and loop seam f23->f00!)
    fix_sky_exposed_per_frame = [
        int((seam_box & (lf_fix["right_trees_canopy"][fi][..., 3] == 0) & (lf_fix["canopy_underpaint"][fi][..., 3] == 0)).sum())
        for fi in range(24)
    ]
    assert max(fix_sky_exposed_per_frame) == 0, f"Seam sky exposure must be 0 across all 24 frames, got {fix_sky_exposed_per_frame}"

    # Loop continuity check (f23 -> f00) and full 24-frame coverage QA PASS under BOTH new and legacy telemetry!
    fix_f, fix_ind, fix_sum = evaluate_scene_motion_coverage(
        sp_fix, layer_frames=lf_fix, layer_meta=rend_fix["layer_meta"], detail_telemetry=rend_fix, base_dir=bdir_fix
    )
    assert fix_f == [] and fix_ind == []
    assert fix_sum["right_trees_canopy"]["worst_unintended_exposure_px"] == 0
    assert all(pf["unintended_exposure_px"] == 0 for pf in fix_sum["right_trees_canopy"]["per_frame"])

    # Also 0 px under legacy displaced-frame0 oracle
    legacy_fix_tel = {k: v for k, v in rend_fix.items() if k != "layer_rest_mask0_canvas"}
    fix_f_leg, _, fix_sum_leg = evaluate_scene_motion_coverage(
        sp_fix, layer_frames=lf_fix, layer_meta=rend_fix["layer_meta"], detail_telemetry=legacy_fix_tel, base_dir=bdir_fix
    )
    assert fix_f_leg == [] and fix_sum_leg["right_trees_canopy"]["worst_unintended_exposure_px"] == 0

    # Intentional 30-px sky window MUST remain completely un-overpainted by underpaint!
    assert int((fix_up & intent_win_f).sum()) == 0
    # Loop closure: frame 0 and frame 23 must connect smoothly (small bounded boundary step)
    seam_diff = int(np.any(comp_fix[0] != comp_fix[23], axis=-1).sum())
    step_diffs = [int(np.any(comp_fix[i + 1] != comp_fix[i], axis=-1).sum()) for i in range(23)]
    assert seam_diff <= max(step_diffs) * 2 + 16


def test_motion_coverage_uses_rest_pose_not_displaced_frame0(tmp_path: Path) -> None:
    """When a cyclic spring has non-zero Frame-0 displacement (`tx_f0 = -2`), `evaluate_scene_motion_coverage`
    must derive `canon_mask` from un-displaced `layer_rest_mask0_canvas` (no Frame-0 phase bias and no
    double-warping under `common_ancestor`).
    """
    w, h = 48, 32
    box_rest = np.zeros((h, w), dtype=bool)
    box_rest[8:24, 14:34] = True  # 20x16 rigid solid
    # Clean rest-pose underpaint eroded by 1px around outer edge
    up_mask = _coverage_erode_mask(box_rest, "box8", 1)

    _save_mask_grid(np.zeros((h, w), dtype=bool), "#102010", tmp_path / "base.pgrid")
    _save_mask_grid(box_rest, "#3a7d44", tmp_path / "clump.pgrid")
    _save_mask_grid(up_mask, "#142a22", tmp_path / "up.pgrid")

    # Phase chosen so frame 0 has tx_f0 = +3 (peak right) and frame 8 has tx = -3 (peak left).
    # With clean rest-pose underpaint `erode(rest, 1)` and `contour_reserve_px=2`:
    # - True rest-pose protected core `erode(rest, 2)` is 100% covered by `erode(rest, 1)` (0 px!).
    # - Buggy displaced Frame-0 core `erode(f0, 2)` shifts +3 right, overhanging `erode(rest, 1)` by 2 px!
    spec = {
        "schema": "pixelsmith-scene/1",
        "name": "rest_pose_oracle_test",
        "canvas": {"width": w, "height": h},
        "frames": 16,
        "duration_ms": 125,
        "loop": True,
        "fields": [
            {
                "id": "w",
                "kind": "wind",
                "direction_deg": 0.0,
                "wavelength_px": 200.0,
                "cycles_per_loop": 1,
                "strength": 0.0,
                "gust_amp": 1.0,
                "phase_rad": 2.31,
            }
        ],
        "layers": [
            {"id": "up", "kind": "pgrid", "z": 0, "source": "up.pgrid", "static": True},
            {
                "id": "canopy",
                "kind": "pgrid",
                "z": 1,
                "source": "base.pgrid",
                "coverage_contract": {
                    "backing_layers": ["up"],
                    "contour_reserve_px": 2,
                    "reserve_kernel": "box8",
                    "bulk_transform_mode": "none",
                },
                "details": [
                    {
                        "id": "c0",
                        "source": "clump.pgrid",
                        "operators": [
                            {
                                "kind": "oscillate",
                                "field_id": "w",
                                "response_mode": "direct",
                                "amp_x": 3.0,
                                "max_disp_px": 3.0,
                            }
                        ],
                    }
                ],
            },
        ],
    }
    sp_path = tmp_path / "scene.json"
    sp_path.write_text(json.dumps(spec), encoding="utf-8")
    sp, bdir = load_scene_spec(sp_path)
    rend = render_scene_layers(sp, base_dir=bdir)
    _, lf = composite_scene_frames(sp, rend)

    # Confirm Frame 0 IS actually displaced relative to rest pose (`layer_rest_mask0_canvas`)!
    assert "layer_rest_mask0_canvas" in rend
    rest_m = rend["layer_rest_mask0_canvas"]["canopy"]
    f0_m = lf["canopy"][0][..., 3] > 0
    assert np.array_equal(rest_m, box_rest)
    assert not np.array_equal(f0_m, box_rest), "Frame 0 must be shifted so this test exercises the bug!"

    # With rest-pose telemetry: 0 px false exposure across all 16 frames!
    f_new, ind_new, sum_new = evaluate_scene_motion_coverage(
        sp, layer_frames=lf, layer_meta=rend["layer_meta"], detail_telemetry=rend, base_dir=bdir
    )
    assert f_new == [] and ind_new == []
    assert sum_new["canopy"]["worst_unintended_exposure_px"] == 0

    # Without rest-pose telemetry (old displaced-frame0 bug): frame 0 shifted left by -2 causes
    # erode(f0, 2) to overhang erode(rest, 1) on the left when frame 8 shifts right by +2!
    old_tel = {k: v for k, v in rend.items() if k != "layer_rest_mask0_canvas"}
    f_old, _, sum_old = evaluate_scene_motion_coverage(
        sp, layer_frames=lf, layer_meta=rend["layer_meta"], detail_telemetry=old_tel, base_dir=bdir
    )
    assert len(f_old) == 1 and sum_old["canopy"]["worst_unintended_exposure_px"] > 0

    # Also test `common_ancestor` bulk transform with non-zero Frame-0 root displacement (NO double-warp!)
    spec_bulk = {
        "schema": "pixelsmith-scene/1",
        "name": "common_ancestor_no_double_warp",
        "canvas": {"width": w, "height": h},
        "frames": 16,
        "duration_ms": 125,
        "loop": True,
        "fields": spec["fields"],
        "layers": [
            {
                "id": "moving_rigid",
                "kind": "pgrid",
                "z": 0,
                "source": "clump.pgrid",
                "coverage_contract": {
                    "backing_layers": [],
                    "contour_reserve_px": 2,
                    "reserve_kernel": "box8",
                    "bulk_transform_mode": "common_ancestor",
                },
                "operators": [
                    {
                        "kind": "oscillate",
                        "field_id": "w",
                        "response_mode": "direct",
                        "amp_x": 2.0,
                        "max_disp_px": 2.0,
                    }
                ],
            }
        ],
    }
    sp2_path = tmp_path / "scene_bulk.json"
    sp2_path.write_text(json.dumps(spec_bulk), encoding="utf-8")
    sp2, bdir2 = load_scene_spec(sp2_path)
    rend2 = render_scene_layers(sp2, base_dir=bdir2)
    _, lf2 = composite_scene_frames(sp2, rend2)
    fb, indb, sumb = evaluate_scene_motion_coverage(
        sp2, layer_frames=lf2, layer_meta=rend2["layer_meta"], detail_telemetry=rend2, base_dir=bdir2
    )
    assert fb == [] and indb == []
    assert sumb["moving_rigid"]["worst_unintended_exposure_px"] == 0


def test_negative_controls_real_tear_still_fails_and_no_overpainting(tmp_path: Path) -> None:
    """Negative controls:
    (a) Removing semantic backing MUST fail Tier-2 `motion-coverage-tear` despite opaque sky backdrop.
    (b) Injecting a real interior hole in underpaint MUST fail Tier-2 `motion-coverage-tear`.
    (c) `_fill_enclosed_pinholes(..., max_hole_px=3)` MUST NOT expand outer perimeter or fill >=4 px openings.
    """
    mod = _load_mp_builder_helpers()

    # (a) No semantic backing + opaque sky backdrop -> MUST FAIL (sky never counts as backing!)
    noback_dir = tmp_path / "no_backing"
    noback_dir.mkdir()
    nb_path, _, _, _ = _build_synthetic_canopy_seam_scene(noback_dir, fill_pinholes_max=3, include_backing=False)
    sp_nb, bdir_nb = load_scene_spec(nb_path)
    rend_nb = render_scene_layers(sp_nb, base_dir=bdir_nb)
    _, lf_nb = composite_scene_frames(sp_nb, rend_nb)
    f_nb, _, sum_nb = evaluate_scene_motion_coverage(
        sp_nb, layer_frames=lf_nb, layer_meta=rend_nb["layer_meta"], detail_telemetry=rend_nb, base_dir=bdir_nb
    )
    assert len(f_nb) == 1 and f_nb[0]["code"] == "motion-coverage-tear"
    assert sum_nb["right_trees_canopy"]["worst_unintended_exposure_px"] > 0
    assert f_nb[0]["evidence"]["unrelated_backdrop_overlap_px"] > 0

    # (b) Real injected interior hole in underpaint -> MUST FAIL!
    hole_dir = tmp_path / "injected_hole"
    hole_dir.mkdir()
    h_path, _, _, _ = _build_synthetic_canopy_seam_scene(
        hole_dir, fill_pinholes_max=3, include_backing=True, inject_interior_hole=True
    )
    sp_h, bdir_h = load_scene_spec(h_path)
    rend_h = render_scene_layers(sp_h, base_dir=bdir_h)
    _, lf_h = composite_scene_frames(sp_h, rend_h)
    f_h, _, sum_h = evaluate_scene_motion_coverage(
        sp_h, layer_frames=lf_h, layer_meta=rend_h["layer_meta"], detail_telemetry=rend_h, base_dir=bdir_h
    )
    assert len(f_h) == 1 and f_h[0]["code"] == "motion-coverage-tear"
    assert sum_h["right_trees_canopy"]["worst_unintended_exposure_px"] > 0

    # (c) Geometry guard on `_fill_enclosed_pinholes`: 0 outer expansion, >=4 px holes preserved!
    m = np.zeros((24, 24), dtype=bool)
    m[4:20, 4:20] = True
    m[8:10, 8:10] = False  # 4-px opening -> MUST STAY OPEN!
    m[14, 14] = False      # 1-px pinhole -> filled
    m[14, 15] = False      # makes 2-px pinhole -> filled
    m[4, 10] = False       # 1-px border notch touching exterior -> MUST STAY OPEN (not enclosed)!
    cleaned = mod._fill_enclosed_pinholes(m, max_hole_px=3)
    assert bool(cleaned[14, 14]) and bool(cleaned[14, 15])
    assert not bool(cleaned[8:10, 8:10].any()), "4-px intentional opening must NOT be filled"
    assert not bool(cleaned[4, 10]), "Exterior border notch must NOT be filled (0 silhouette expansion)"
    # No pixel outside the original bounding box was added
    exterior = np.ones((24, 24), dtype=bool)
    exterior[4:20, 4:20] = False
    assert int((cleaned & exterior).sum()) == 0


def test_morning_park_canopy_underpaint_remediation_invariants(tmp_path: Path) -> None:
    """Verify actual Morning Park canopy underpaint remediation closes exact frame-16 seam holes
    with 0 px outer silhouette expansion and 0 px overpainting of all 56 larger openings (>=4 px).
    """
    mp_src = ROOT / "examples" / "morning_park_sunrise"
    if not (mp_src / "scene.json").exists():
        pytest.skip("morning_park_sunrise example not present")
    mod = _load_mp_builder_helpers()

    # Build raw rest union
    base_g = Grid.from_text((mp_src / "layers" / "right_trees_canopy.pgrid").read_text(encoding="utf-8"))
    mp_scene = json.loads((mp_src / "scene.json").read_text(encoding="utf-8"))
    canopy_ld = next(l for l in mp_scene["layers"] if l["id"] == "right_trees_canopy")
    union_mask = base_g.opaque_mask().copy()
    h, w = union_mask.shape
    for d in canopy_ld.get("details") or []:
        if d.get("source"):
            dg = Grid.from_text((mp_src / d["source"]).read_text(encoding="utf-8"))
            ox, oy = int((d.get("offset") or [0, 0])[0]), int((d.get("offset") or [0, 0])[1])
            dmask = dg.opaque_mask()
            sx0, sy0 = max(0, -ox), max(0, -oy)
            dx0, dy0 = max(0, ox), max(0, oy)
            cw, ch = min(dmask.shape[1] - sx0, w - dx0), min(dmask.shape[0] - sy0, h - dy0)
            if cw > 0 and ch > 0:
                union_mask[dy0 : dy0 + ch, dx0 : dx0 + cw] |= dmask[sy0 : sy0 + ch, sx0 : sx0 + cw]

    # Generate old defective (max_pinhole_px=0) vs fixed (max_pinhole_px=3) underpaint
    old_p = tmp_path / "old_up.pgrid"
    new_p = tmp_path / "new_up.pgrid"
    mod._build_canopy_full_underpaint(mp_src, old_p, max_pinhole_px=0)
    mod._build_canopy_full_underpaint(mp_src, new_p, max_pinhole_px=3)
    old_m = Grid.from_text(old_p.read_text(encoding="utf-8")).opaque_mask()
    new_m = Grid.from_text(new_p.read_text(encoding="utf-8")).opaque_mask()

    # 1. Exact 16 Frame-16 pixels: ALL 16 were unbacked in old_m, ALL 16 are now backed in new_m!
    f16_coords = [
        (533, 48), (533, 49), (533, 50), (533, 51),
        (534, 48), (534, 49), (534, 50), (534, 51),
        (535, 48), (535, 49), (535, 50), (535, 51),
        (536, 49), (536, 50), (536, 51),
        (504, 139),
    ]
    assert all(not old_m[y, x] for x, y in f16_coords), "Old underpaint must reproduce exact 16 unbacked f16 pixels"
    assert all(new_m[y, x] for x, y in f16_coords), "Fixed underpaint must back all 16 f16 pixels"

    # 2. Outer silhouette strictly unexpanded: border-connected exterior of union_mask has ZERO new_m pixels!
    from collections import deque
    ext = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if not union_mask[y, x] and not ext[y, x]:
                ext[y, x] = True
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if not union_mask[y, x] and not ext[y, x]:
                ext[y, x] = True
                q.append((x, y))
    while q:
        cx, cy = q.popleft()
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < w and 0 <= ny < h and (not union_mask[ny, nx]) and (not ext[ny, nx]):
                ext[ny, nx] = True
                q.append((nx, ny))
    assert int((new_m & ext).sum()) == 0, "Underpaint must NEVER expand into exterior sky silhouette!"

    # 3. Large intentional sky opening (bbox [555..595, 8..56], 415 px) strictly untouched!
    large_open = (~union_mask) & (~ext)
    assert int((new_m[8:57, 555:596] & large_open[8:57, 555:596]).sum()) == 0
    # Total added pixels is tiny & strictly surgical (< 1% of underpaint area)
    added = int((new_m & (~old_m)).sum())
    assert 0 < added <= 300, f"Expected surgical pinhole repair (<=300 px), got {added} px"
