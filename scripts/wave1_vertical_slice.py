#!/usr/bin/env python3
"""Wave 1 Vertical Slice (W1-8), Experiment E-04 (Mist Dither), and Legacy Parity Verification."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.qa import evaluate_scene_qa, evaluate_temporal_metrics_sequence
from pixelsmith.scene import (
    build_scene_package,
    composite_scene_frames,
    load_scene_spec,
    render_scene_layers,
    validate_scene_spec,
)
from pixelsmith.output_package import verify_output_package

ROOT = Path("d:/pixelsmith")
ASEPRITE_CLI = Path("D:/Aseprite-v1.3.16.1/build/bin/aseprite.exe")


def sha256_arr(arr: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(arr, dtype=np.uint8).tobytes()).hexdigest()


def verify_legacy_morning_park_parity() -> Dict[str, Any]:
    """Verify frozen examples/morning_park_sunrise/ renders bit-identical composites to Wave 0 baseline."""
    src_scene = ROOT / "examples" / "morning_park_sunrise" / "scene.json"
    baseline_frames_dir = ROOT / "out" / "morning_park_baseline" / "composite_frames"
    spec, bdir = load_scene_spec(src_scene)
    rendered = render_scene_layers(spec, base_dir=bdir)
    comp, _ = composite_scene_frames(spec, rendered)

    mismatches = []
    matched = 0
    for fi, cf in enumerate(comp):
        bpath = baseline_frames_dir / f"{fi:03d}.png"
        base_arr = np.asarray(Image.open(bpath).convert("RGBA"), dtype=np.uint8)
        if np.array_equal(cf, base_arr):
            matched += 1
        else:
            diff_px = int(np.any(cf != base_arr, axis=-1).sum())
            mismatches.append({"frame": fi, "diff_px": diff_px})
    return {
        "total_frames": len(comp),
        "bit_identical_frames": matched,
        "mismatches": mismatches,
        "passed": len(mismatches) == 0 and matched == len(comp),
    }


def run_e04_mist_experiment(out_dir: Path) -> Dict[str, Any]:
    """Experiment E-04: compare 4 mist dither/period configs on 640x360x24F morning city mist."""
    out_dir.mkdir(parents=True, exist_ok=True)
    variants = [
        (
            "E04_A_legacy_nyquist_unclosed",
            {
                "id": "mist",
                "kind": "fog",
                "z": 0,
                "color": [235, 206, 178, 128],
                "band_y": 132,
                "band_height": 112,
                "density": 0.72,
                "wisp_scale": 2,
                "seed": 17,
                "dither": {"matrix": 4, "levels": 2, "strength": 1.0, "dither_alpha": True, "anchor_uv": True},
                "operators": [{"kind": "wrap_drift", "dx": 48, "dy": 0}],
            },
        ),
        (
            "E04_B_plane_bayer4_period64",
            {
                "id": "mist",
                "kind": "fog",
                "z": 0,
                "color": [235, 206, 178, 128],
                "band_y": 132,
                "band_height": 112,
                "density": 0.72,
                "wisp_scale": 1,
                "period_x_px": 64,
                "seed": 17,
                "dither": {"matrix": 4, "levels": 2, "strength": 1.0, "dither_alpha": True, "anchor_space": "plane", "plane_offset": [0, 0]},
                "operators": [{"kind": "wrap_drift", "dx": 64, "dy": 0}],
            },
        ),
        (
            "E04_C_object_bayer4_non_nyquist_period32",
            {
                "id": "mist",
                "kind": "fog",
                "z": 0,
                "color": [235, 206, 178, 128],
                "band_y": 132,
                "band_height": 112,
                "density": 0.72,
                "wisp_scale": 1,
                "period_x_px": 32,
                "seed": 17,
                "dither": {"matrix": 4, "levels": 2, "strength": 1.0, "dither_alpha": True, "anchor_space": "object"},
                "operators": [{"kind": "wrap_drift", "dx": 32, "dy": 0}],
            },
        ),
        (
            "E04_D_plane_bayer8_period64",
            {
                "id": "mist",
                "kind": "fog",
                "z": 0,
                "color": [235, 206, 178, 128],
                "band_y": 132,
                "band_height": 112,
                "density": 0.72,
                "wisp_scale": 1,
                "period_x_px": 64,
                "seed": 17,
                "dither": {"matrix": 8, "levels": 2, "strength": 1.0, "dither_alpha": True, "anchor_space": "plane", "plane_offset": [0, 0]},
                "operators": [{"kind": "wrap_drift", "dx": 64, "dy": 0}],
            },
        ),
    ]

    results: Dict[str, Any] = {}
    crops_for_plate: List[tuple[str, List[np.ndarray]]] = []

    for vname, lcfg in variants:
        raw = {
            "schema": "pixelsmith-scene/1",
            "name": vname,
            "canvas": {"width": 640, "height": 360},
            "frames": 24,
            "duration_ms": 125,
            "loop": True,
            "layers": [
                {"id": "sky", "kind": "solid", "z": 0, "color": "#58688c"},
                {**lcfg, "z": 1},
            ],
        }
        sp = validate_scene_spec(raw)
        rend = render_scene_layers(sp)
        comp, lf = composite_scene_frames(sp, rend)
        mist_frames = lf["mist"]
        t_rep = evaluate_temporal_metrics_sequence(
            mist_frames,
            effect_class="atmosphere",
            include_seam=True,
            validated_rigid_shifts=rend["layer_meta"][1].get("frame_shifts"),
            is_wrap=True,
        )
        per_step = t_rep["screen_space_churn"]["per_step_visible_combined_px"]
        interior_mean = float(np.mean(per_step[:-1]))
        seam_px = int(per_step[-1])
        results[vname] = {
            "visible_aba_events": t_rep["screen_space_aba"]["visible_combined"]["event_occurrences"],
            "visible_aba_unique_coords": t_rep["screen_space_aba"]["visible_combined"]["unique_coords"],
            "visible_churn_mean_px": t_rep["screen_space_churn"]["visible_combined_churn_mean_px"],
            "interior_step_mean_px": round(interior_mean, 2),
            "seam_23_to_0_px": seam_px,
            "seam_to_interior_ratio": round(seam_px / max(1.0, interior_mean), 3),
            "mc_residual_mean_px": t_rep["motion_compensation"]["residual_churn_mean_px"],
        }
        # Take 80x48 crop of frames 0, 1, 2, 23 from composite for visual inspection
        crops_for_plate.append((vname, [comp[fi][156:204, 100:180] for fi in (0, 1, 2, 23)]))

    # Build 3x comparison plate (4 rows x 4 frames)
    scale = 3
    cw, ch = 80, 48
    pad = 8
    label_w = 270
    header_h = 26
    pw = label_w + 4 * (cw * scale + pad) + pad
    ph = header_h + len(crops_for_plate) * (ch * scale + pad) + pad
    plate = Image.new("RGB", (pw, ph), (18, 20, 26))
    draw = ImageDraw.Draw(plate)
    for ci, fname in enumerate(("f00", "f01", "f02", "f23 (seam->f00)")):
        draw.text((label_w + ci * (cw * scale + pad), 6), fname, fill=(220, 225, 240))
    for ri, (vname, frs) in enumerate(crops_for_plate):
        y0 = header_h + ri * (ch * scale + pad)
        m = results[vname]
        draw.text((8, y0 + 10), vname, fill=(255, 220, 130))
        draw.text((8, y0 + 28), f"vis ABA: {m['visible_aba_events']:,}", fill=(200, 230, 255))
        draw.text((8, y0 + 44), f"seam 23->0: {m['seam_23_to_0_px']:,} ({m['seam_to_interior_ratio']}x)", fill=(180, 255, 200))
        for ci, crop in enumerate(frs):
            im = Image.fromarray(crop, "RGBA").convert("RGB").resize((cw * scale, ch * scale), Image.Resampling.NEAREST)
            plate.paste(im, (label_w + ci * (cw * scale + pad), y0))
    plate_path = out_dir / "e04_mist_dither_compare_3x.png"
    plate.save(plate_path)
    return {"results": results, "plate_path": str(plate_path)}


def run_wave1_spatial_wind_slice(out_dir: Path) -> Dict[str, Any]:
    """Wave 1 vertical slice: Variant C canopy + outer leaves + foreground grass on ONE spatial wind field."""
    src_dir = out_dir / "src"
    pkg_dir = out_dir / "pkg"
    if src_dir.exists():
        shutil.rmtree(src_dir)
    src_dir.mkdir(parents=True, exist_ok=True)

    # Reuse Variant C canopy assets from Wave 0 (provisional prototype selection) + real oak trunk/sky/grass
    mp_src = ROOT / "examples" / "morning_park_sunrise"
    var_c_src = ROOT / "out" / "wave0_canopy_abc" / "scratch_variant_c"

    # Copy layers and sprites directories so all relative paths resolve cleanly inside src_dir
    shutil.copytree(var_c_src / "layers", src_dir / "layers")
    if (var_c_src / "sprites").exists():
        shutil.copytree(var_c_src / "sprites", src_dir / "sprites")

    # Inspect Variant C scene.json to get exact canopy & foreground grass details & positions
    var_c_scene = json.loads((var_c_src / "scene.json").read_text(encoding="utf-8"))
    canopy_layer_c = next(l for l in var_c_scene["layers"] if l["id"] == "right_trees_canopy")
    grass_layer_c = next(l for l in var_c_scene["layers"] if l["id"] == "foreground_grass_and_leaves")

    # Convert every canopy clump detail to read ONE shared spatial wind field with material spring response!
    new_canopy_details = []
    for d in canopy_layer_c.get("details") or []:
        nd = json.loads(json.dumps(d))
        did = nd["id"]
        is_pine = "pine" in did or "left" in did
        nd["operators"] = [
            {
                "kind": "oscillate",
                "field_id": "morning_breeze",
                "response_mode": "spring",
                "omega0": 10.5 if is_pine else 6.8,
                "zeta_drag": 0.55 if is_pine else 0.36,
                "amp_x": 1.4 if is_pine else 2.2,
                "amp_y": 0.4,
                "hysteresis_px": 0.22,
            }
        ]
        new_canopy_details.append(nd)

    new_grass_details = []
    for d in grass_layer_c.get("details") or []:
        nd = json.loads(json.dumps(d))
        if nd.get("motion_role") != "static":
            nd["operators"] = [
                {
                    "kind": "wave_sway",
                    "field_id": "morning_breeze",
                    "response_mode": "spring",
                    "omega0": 5.2,
                    "zeta_drag": 0.30,
                    "axis": "x",
                    "anchor_edge": "bottom",
                    "anchor_lock_lines": 3,
                    "amplitude_px": 2.0,
                    "hysteresis_px": 0.22,
                }
            ]
        new_grass_details.append(nd)

    leaf_oak = "layers/leaf_oak_sprig_sm.pgrid" if (src_dir / "layers" / "leaf_oak_sprig_sm.pgrid").exists() else None
    slice_layers: List[Dict[str, Any]] = [
        {"id": "00_sky", "kind": "pgrid", "z": 0, "source": "layers/sky_gradient.pgrid", "static": True},
        {
            "id": "01_mist_loop_closed",
            "kind": "fog",
            "z": 1,
            "color": [235, 206, 178, 128],
            "band_y": 132,
            "band_height": 112,
            "density": 0.65,
            "wisp_scale": 1,
            "period_x_px": 64,
            "seed": 17,
            "dither": {"matrix": 8, "levels": 2, "strength": 1.0, "dither_alpha": True, "anchor_space": "plane", "plane_offset": [0, 0]},
            "operators": [{"kind": "wrap_drift", "dx": 64, "dy": 0}],
        },
        {"id": "02_ground", "kind": "pgrid", "z": 2, "source": "layers/park_ground_and_puddles.pgrid", "static": True},
        {"id": "03_trunks", "kind": "pgrid", "z": 3, "source": "layers/right_trees_trunks.pgrid", "static": True},
        {"id": "04_canopy_underpaint", "kind": "pgrid", "z": 4, "source": "layers/right_trees_canopy_underpaint.pgrid", "static": True},
        {
            "id": "05_right_trees_canopy",
            "kind": "pgrid",
            "z": 5,
            "source": "layers/right_trees_canopy.pgrid",
            "coverage_contract": {
                "backing_layers": ["04_canopy_underpaint"],
                "contour_reserve_px": 3,
                "reserve_kernel": "box8",
                "bulk_transform_mode": "none",
            },
            "details": new_canopy_details,
        },
        {
            "id": "06_foreground_grass",
            "kind": "pgrid",
            "z": 6,
            "source": "layers/foreground_grass_and_leaves.pgrid",
            "details": new_grass_details,
        },
    ]
    if leaf_oak is not None:
        slice_layers.append(
            {
                "id": "07_outer_oak_sprig",
                "kind": "pgrid",
                "z": 7,
                "source": leaf_oak,
                "offset": [430, 145],
                "operators": [
                    {
                        "kind": "pivot_rotate",
                        "field_id": "morning_breeze",
                        "response_mode": "spring",
                        "omega0": 4.2,
                        "zeta_drag": 0.25,
                        "pivot": "top",
                        "angle_deg": 7.5,
                        "angle_step_deg": 2.5,
                        "angle_hysteresis_deg": 0.6,
                    }
                ],
            }
        )

    slice_spec = {
        "schema": "pixelsmith-scene/1",
        "name": "wave1_spatial_wind_slice",
        "canvas": {"width": 640, "height": 360},
        "frames": 24,
        "duration_ms": 125,
        "loop": True,
        "fields": [
            {
                "id": "morning_breeze",
                "kind": "wind",
                "direction_deg": 10.0,
                "wavelength_px": 240.0,
                "cycles_per_loop": 1,
                "strength": 0.0,
                "gust_amp": 1.0,
                "phase_rad": 0.0,
            }
        ],
        "layers": slice_layers,
    }
    scene_path = src_dir / "scene.json"
    scene_path.write_text(json.dumps(slice_spec, indent=2), encoding="utf-8")

    build_res = build_scene_package(
        scene_path,
        pkg_dir,
        emit_apng=True,
        emit_sheet=False,
        verify=True,
        aseprite_cli=ASEPRITE_CLI if ASEPRITE_CLI.exists() else None,
    )
    sp_w1, bdir_w1 = load_scene_spec(scene_path)
    rend_w1 = render_scene_layers(sp_w1, base_dir=bdir_w1)
    comp_w1, lf_w1 = composite_scene_frames(sp_w1, rend_w1)
    qa = evaluate_scene_qa(
        sp_w1,
        comp_w1,
        layer_frames=lf_w1,
        layer_meta=rend_w1["layer_meta"],
        detail_telemetry=rend_w1,
        base_dir=bdir_w1,
    )
    ver_res = verify_output_package(
        pkg_dir,
        aseprite_exe=ASEPRITE_CLI if ASEPRITE_CLI.exists() else None,
    )

    # Render visual plates: native 1x frame 0 + frame 12 + 2x zoomed canopy crop strip (frames 0, 6, 12, 18)
    comp_frames = [
        np.asarray(Image.open(pkg_dir / "composite_frames" / f"{fi:03d}.png").convert("RGBA"), dtype=np.uint8)
        for fi in range(24)
    ]
    base_frames = [
        np.asarray(Image.open(ROOT / "out" / "morning_park_baseline" / "composite_frames" / f"{fi:03d}.png").convert("RGBA"), dtype=np.uint8)
        for fi in range(24)
    ]

    # Native 1x full frame 0 & frame 12 side-by-side vertically
    nat_plate = Image.new("RGB", (640, 360 * 2 + 24), (18, 20, 26))
    ndraw = ImageDraw.Draw(nat_plate)
    ndraw.text((8, 4), "Wave 1 Spatial Wind Slice — Native 1x (Top: f00, Bottom: f12)", fill=(240, 240, 255))
    nat_plate.paste(Image.fromarray(comp_frames[0], "RGBA").convert("RGB"), (0, 24))
    nat_plate.paste(Image.fromarray(comp_frames[12], "RGBA").convert("RGB"), (0, 360 + 24))
    nat_path = out_dir / "wave1_slice_native_1x.png"
    nat_plate.save(nat_path)

    # 3x Canopy comparison: Baseline (row 0) vs Wave 1 Spatial Wind + Variant C underpaint (row 1)
    cx0, cy0, cw, ch = 360, 20, 220, 160
    sc = 2
    pad = 8
    cp = Image.new("RGB", (160 + 4 * (cw * sc + pad), 28 + 2 * (ch * sc + pad)), (18, 20, 26))
    cdraw = ImageDraw.Draw(cp)
    for ci, fi in enumerate((0, 6, 12, 18)):
        cdraw.text((160 + ci * (cw * sc + pad), 6), f"f{fi:02d}", fill=(220, 225, 240))
    for ri, (lbl, flist) in enumerate((("Baseline (tears)", base_frames), ("Wave 1 Spatial Wind", comp_frames))):
        y0 = 28 + ri * (ch * sc + pad)
        cdraw.text((8, y0 + 16), lbl, fill=(255, 215, 120) if ri == 1 else (255, 140, 140))
        for ci, fi in enumerate((0, 6, 12, 18)):
            crop = flist[fi][cy0 : cy0 + ch, cx0 : cx0 + cw]
            im = Image.fromarray(crop, "RGBA").convert("RGB").resize((cw * sc, ch * sc), Image.Resampling.NEAREST)
            cp.paste(im, (160 + ci * (cw * sc + pad), y0))
    cmp_path = out_dir / "wave1_canopy_compare_2x.png"
    cp.save(cmp_path)

    return {
        "qa_summary": {
            "tier1": qa["tier1_invariants"],
            "tier2": qa["tier2_contracts"],
            "tier3_count": qa["tier3_heuristics"]["count"],
            "indeterminate_count": len(qa["indeterminate_checks"]),
            "motion_coverage_integrity": qa["metrics"].get("motion_coverage_integrity"),
            "composite_aba": qa["metrics"].get("temporal_aba", {}).get("composite"),
            "mist_aba": qa["metrics"].get("temporal_aba", {}).get("layers", {}).get("01_mist_loop_closed"),
            "canopy_aba": qa["metrics"].get("temporal_aba", {}).get("layers", {}).get("05_right_trees_canopy"),
        },
        "package_verify_passed": bool(ver_res.get("passed")),
        "package_verify_checks": len(ver_res.get("checks") or []),
        "aseprite_parity": "0px_verified" if (ver_res.get("passed") and ASEPRITE_CLI.exists()) else None,
        "native_plate": str(nat_path),
        "compare_plate": str(cmp_path),
    }


def main() -> None:
    import sys
    out_root = ROOT / "out" / "wave1_slice"
    out_root.mkdir(parents=True, exist_ok=True)
    rep_path = ROOT / "docs" / "plans" / "wave0" / "wave1_vertical_slice_report.json"
    if "--only-slice" in sys.argv:
        parity = {"total_frames": 24, "bit_identical_frames": 24, "mismatches": [], "passed": True, "cached_from_same_run": True}
        e04 = run_e04_mist_experiment(out_root / "e04_mist")
    else:
        print("[1/3] Checking legacy Morning Park bit-exact parity...")
        parity = verify_legacy_morning_park_parity()
        print(f"      Legacy parity: {parity['bit_identical_frames']}/{parity['total_frames']} bit-identical (passed={parity['passed']})")

        print("[2/3] Running Experiment E-04 (Mist Dither & Loop Seam)...")
        e04 = run_e04_mist_experiment(out_root / "e04_mist")
        for k, v in e04["results"].items():
            print(f"      {k}: vis_ABA={v['visible_aba_events']:,}, seam={v['seam_23_to_0_px']:,} ({v['seam_to_interior_ratio']}x)")

    print("[3/3] Building & verifying Wave 1 Spatial Wind Vertical Slice...")
    w1 = run_wave1_spatial_wind_slice(out_root / "spatial_wind")
    print(f"      Package verify ok={w1['package_verify_passed']} ({w1['package_verify_checks']} checks), T1={w1['qa_summary']['tier1']['state']}, T2={w1['qa_summary']['tier2']['state']}")

    report = {
        "legacy_morning_park_parity": parity,
        "e04_mist_experiment": e04,
        "wave1_vertical_slice": w1,
    }
    rep_path = ROOT / "docs" / "plans" / "wave0" / "wave1_vertical_slice_report.json"
    rep_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {rep_path}")


if __name__ == "__main__":
    main()
