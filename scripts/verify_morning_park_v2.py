#!/usr/bin/env python3
"""Verify built Morning Park v2 package, run Scene QA & forensic comparison, and render visual plates."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.output_package import verify_output_package
from pixelsmith.qa import evaluate_scene_qa, evaluate_temporal_metrics_sequence
from pixelsmith.scene import composite_scene_frames, load_scene_spec, render_scene_layers

ROOT = Path("d:/pixelsmith")
ASEPRITE_CLI = Path("D:/Aseprite-v1.3.16.1/build/bin/aseprite.exe")


def _erode_box(mask: np.ndarray, radius: int) -> np.ndarray:
    if radius <= 0:
        return mask.copy()
    h, w = mask.shape
    pad = np.pad(mask, radius, mode="constant", constant_values=False)
    out = np.ones((h, w), dtype=bool)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            out &= pad[radius + dy : radius + dy + h, radius + dx : radius + dx + w]
    return out


def main() -> None:
    mp_src = ROOT / "examples" / "morning_park_sunrise"
    v2_src = ROOT / "out" / "morning_park_v2_src"
    v2_pkg = ROOT / "out" / "morning_park_v2"
    scene_path = v2_src / "scene.json"

    print("[1/4] Verifying Morning Park v2 package with real Aseprite CLI...", flush=True)
    ver = verify_output_package(v2_pkg, aseprite_exe=ASEPRITE_CLI if ASEPRITE_CLI.exists() else None)
    print(f"      package verify: passed={ver['passed']} ({len(ver['checks'])} checks, findings={len(ver['findings'])})", flush=True)

    print("[2/4] Rendering in-memory telemetry & evaluating Scene QA...", flush=True)
    sp, bdir = load_scene_spec(scene_path)
    rend = render_scene_layers(sp, base_dir=bdir)
    comp, lf = composite_scene_frames(sp, rend)
    qa = evaluate_scene_qa(
        sp,
        comp,
        layer_frames=lf,
        layer_meta=rend["layer_meta"],
        detail_telemetry=rend,
        base_dir=bdir,
    )
    print(
        f"      QA: T1={qa['tier1_invariants']['state']}({qa['tier1_invariants']['count']}) "
        f"T2={qa['tier2_contracts']['state']}({qa['tier2_contracts']['count']}) "
        f"T3={qa['tier3_heuristics']['state']}({qa['tier3_heuristics']['count']}) "
        f"IND={len(qa['indeterminate_checks'])}",
        flush=True,
    )
    for f in qa["findings"]:
        if f["tier"] in ("tier1_invariants", "tier2_contracts"):
            print(f"      [T1/T2] {f['code']}: {f['message']}", flush=True)

    print("[3/4] Computing before-vs-after forensic metrics & rendering plates...", flush=True)
    sun_bleed = {}
    for occ_id in ("cat_sitting", "old_building_corner", "right_trees_trunks", "right_trees_canopy"):
        worst = 0
        for fi in range(24):
            occ_int = _erode_box(lf[occ_id][fi][..., 3] > 0, 1)
            sun_m = lf["morning_sun_rays"][fi][..., 3] > 0
            worst = max(worst, int((occ_int & sun_m).sum()))
        sun_bleed[occ_id] = worst

    sh_frames = lf["canopy_ground_shadow"]
    sh_moving_px = int(
        np.any(np.stack([sh_frames[i][..., 3] != sh_frames[0][..., 3] for i in range(1, 24)], axis=0), axis=0).sum()
    )
    sh_area_f0 = int((sh_frames[0][..., 3] > 0).sum())

    rf_frames = lf["wet_puddle_reflections"]
    rf_area_f0 = int((rf_frames[0][..., 3] > 0).sum())
    rf_moving_px = int(
        np.any(np.stack([np.any(rf_frames[i] != rf_frames[0], axis=-1) for i in range(1, 24)], axis=0), axis=0).sum()
    )

    v2_patch_bytes = sum(p.stat().st_size for p in (v2_src / "anims").rglob("*.patch"))
    base_patch_bytes = sum(p.stat().st_size for p in (mp_src / "anims").rglob("*.patch"))

    mist_t = evaluate_temporal_metrics_sequence(lf["morning_city_mist"], include_seam=True)
    mist_steps = mist_t["screen_space_churn"]["per_step_visible_combined_px"]
    comp_t = evaluate_temporal_metrics_sequence(comp, include_seam=True)

    base_comp = [
        np.asarray(Image.open(ROOT / "out" / "morning_park_baseline" / "composite_frames" / f"{fi:03d}.png").convert("RGBA"), dtype=np.uint8)
        for fi in range(24)
    ]
    base_comp_t = evaluate_temporal_metrics_sequence(base_comp, include_seam=True)

    # Focal motion hierarchy ratio (non-cat vs cat visible churn across layers)
    cat_churn = evaluate_temporal_metrics_sequence(lf["cat_sitting"], include_seam=True)["screen_space_churn"]["visible_combined_churn_mean_px"]
    non_cat_churn = sum(
        evaluate_temporal_metrics_sequence(lf[lid], include_seam=True)["screen_space_churn"]["visible_combined_churn_mean_px"]
        for lid in lf
        if lid != "cat_sitting"
    )
    focal_ratio = round(non_cat_churn / max(0.01, cat_churn), 2)

    plates_dir = ROOT / "out" / "morning_park_v2_plates"
    plates_dir.mkdir(parents=True, exist_ok=True)

    # Plate 1: Native 1x full frame comparison (Baseline f00 / v2 f00 / Baseline f12 / v2 f12)
    p1 = Image.new("RGB", (640 * 2 + 12, 360 * 2 + 52), (18, 20, 26))
    d1 = ImageDraw.Draw(p1)
    d1.text((8, 6), "Frozen Baseline — Native 1x (f00 top, f12 bottom)", fill=(255, 160, 150))
    d1.text((652, 6), "Morning Park v2 (Wave 1+2) — Native 1x (f00 top, f12 bottom)", fill=(170, 255, 190))
    p1.paste(Image.fromarray(base_comp[0], "RGBA").convert("RGB"), (0, 26))
    p1.paste(Image.fromarray(comp[0], "RGBA").convert("RGB"), (652, 26))
    p1.paste(Image.fromarray(base_comp[12], "RGBA").convert("RGB"), (0, 360 + 40))
    p1.paste(Image.fromarray(comp[12], "RGBA").convert("RGB"), (652, 360 + 40))
    p1_path = plates_dir / "baseline_vs_v2_native_1x.png"
    p1.save(p1_path)

    # Plate 2: 2x Focal Crops
    crops_spec = [
        ("Cat, Occluded Sun Rays & Puddle Reflection (f06)", (95, 175, 310, 165), 6),
        ("Oak Canopy (0px Tear) & Dynamic Ground Shadow (f06)", (315, 25, 310, 295), 6),
    ]
    p2 = Image.new("RGB", (310 * 4 + 24, (165 + 295) * 2 + 70), (18, 20, 26))
    d2 = ImageDraw.Draw(p2)
    y_cur = 8
    for title, (cx, cy, cw, ch), fi in crops_spec:
        d2.text((8, y_cur), f"BASELINE — {title}", fill=(255, 160, 150))
        d2.text((cw * 2 + 16, y_cur), f"MORNING PARK V2 — {title}", fill=(170, 255, 190))
        y_cur += 20
        cb = Image.fromarray(base_comp[fi][cy : cy + ch, cx : cx + cw], "RGBA").convert("RGB").resize((cw * 2, ch * 2), Image.Resampling.NEAREST)
        cv = Image.fromarray(comp[fi][cy : cy + ch, cx : cx + cw], "RGBA").convert("RGB").resize((cw * 2, ch * 2), Image.Resampling.NEAREST)
        p2.paste(cb, (0, y_cur))
        p2.paste(cv, (cw * 2 + 16, y_cur))
        y_cur += ch * 2 + 14
    p2_path = plates_dir / "baseline_vs_v2_focal_2x.png"
    p2.save(p2_path)

    print("[4/4] Writing forensic report JSON...", flush=True)
    rep: Dict[str, Any] = {
        "package_verify_passed": bool(ver["passed"]),
        "package_verify_checks": len(ver["checks"]),
        "qa_tiers": {
            "tier1": qa["tier1_invariants"],
            "tier2": qa["tier2_contracts"],
            "tier3_count": qa["tier3_heuristics"]["count"],
            "indeterminate_count": len(qa["indeterminate_checks"]),
        },
        "motion_coverage_integrity": qa["metrics"].get("motion_coverage_integrity"),
        "baseline_vs_v2": {
            "composite_visible_aba_events": {
                "baseline": base_comp_t["screen_space_aba"]["visible_combined"]["event_occurrences"],
                "v2": comp_t["screen_space_aba"]["visible_combined"]["event_occurrences"],
                "reduction_pct": round(
                    100.0 * (1.0 - comp_t["screen_space_aba"]["visible_combined"]["event_occurrences"] / max(1, base_comp_t["screen_space_aba"]["visible_combined"]["event_occurrences"])),
                    1,
                ),
            },
            "composite_visible_aba_unique_coords": {
                "baseline": base_comp_t["screen_space_aba"]["visible_combined"]["unique_coords"],
                "v2": comp_t["screen_space_aba"]["visible_combined"]["unique_coords"],
            },
            "mist_visible_aba_events": {
                "baseline_recorded": 39759,
                "v2": mist_t["screen_space_aba"]["visible_combined"]["event_occurrences"],
            },
            "mist_seam_ratio": round(mist_steps[-1] / max(1.0, float(np.mean(mist_steps[:-1]))), 3),
            "sun_rays_interior_bleed_px_v2": sun_bleed,
            "canopy_ground_shadow_v2": {"area_f0_px": sh_area_f0, "moving_px_across_loop": sh_moving_px},
            "puddle_planar_reflection_v2": {"area_f0_px": rf_area_f0, "moving_px_across_loop": rf_moving_px},
            "focal_motion_energy_ratio": {"baseline": 893.09, "v2": focal_ratio},
            "patch_dump_bytes": {
                "baseline": base_patch_bytes,
                "v2": v2_patch_bytes,
                "reduction_pct": round(100.0 * (1.0 - v2_patch_bytes / max(1, base_patch_bytes)), 1),
            },
        },
        "plates": {"native_1x": str(p1_path), "focal_2x": str(p2_path)},
    }
    rep_path = ROOT / "docs" / "plans" / "wave0" / "morning_park_v2_forensics.json"
    rep_path.write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(json.dumps(rep["baseline_vs_v2"], indent=2), flush=True)


if __name__ == "__main__":
    main()
