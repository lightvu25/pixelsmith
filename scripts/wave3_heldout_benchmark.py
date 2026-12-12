#!/usr/bin/env python3
"""Wave 3 Held-Out Environmental Benchmark (`lantern_pier`, Arm A Baseline vs Arm B Upgraded)
and Frozen Held-Out Corpus SHA-256 Integrity Check (Rev 1.4.2 §8.6).

NOTE: Arm C (Pixelcore external system) and >=3 independent blind human ratings are
explicitly recorded as NOT RUN (external tool / independent human raters required).
Morning Park is NOT used as held-out benchmark evidence.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.grid import Grid
from pixelsmith.output_package import verify_output_package
from pixelsmith.palette import parse_hex
from pixelsmith.qa import evaluate_scene_qa, evaluate_temporal_metrics_sequence
from pixelsmith.review_pack import generate_scene_review_pack
from pixelsmith.scene import build_scene_package, composite_scene_frames, load_scene_spec, render_scene_layers

ROOT = Path("d:/pixelsmith")
ASEPRITE_CLI = Path("D:/Aseprite-v1.3.16.1/build/bin/aseprite.exe")


def verify_frozen_corpora_integrity() -> Dict[str, Any]:
    """Verify SHA-256 integrity of frozen repo held-out manifests without touching them."""
    manifests = [
        ROOT / "evals" / "benchmark_v3" / "pilot_12_freeze_manifest.json",
        ROOT / "evals" / "corpus" / "anatomy_held_out" / "freeze_manifest.json",
    ]
    out: Dict[str, Any] = {}
    for mp in manifests:
        if not mp.is_file():
            out[str(mp.relative_to(ROOT))] = {"exists": False}
            continue
        data = json.loads(mp.read_text(encoding="utf-8"))
        # Record manifest SHA-256 and verify any file/sha256 entries if structured
        checked = 0
        mismatches = 0
        files_map = data.get("files") if isinstance(data, dict) else None
        if isinstance(files_map, dict):
            for rel, expected_h in files_map.items():
                fp = mp.parent / rel
                if fp.is_file() and isinstance(expected_h, str):
                    checked += 1
                    actual_h = hashlib.sha256(fp.read_bytes()).hexdigest()
                    if actual_h != expected_h:
                        mismatches += 1
        elif isinstance(files_map, list):
            for item in files_map:
                if isinstance(item, dict) and item.get("path") and item.get("sha256"):
                    fp = (mp.parent / item["path"]) if (mp.parent / item["path"]).is_file() else (ROOT / item["path"])
                    if fp.is_file():
                        checked += 1
                        if hashlib.sha256(fp.read_bytes()).hexdigest() != item["sha256"]:
                            mismatches += 1
        out[str(mp.relative_to(ROOT))] = {
            "exists": True,
            "manifest_sha256": hashlib.sha256(mp.read_bytes()).hexdigest(),
            "checked_entries": checked,
            "mismatches": mismatches,
            "intact": mismatches == 0,
        }
    return out


def _save_alpha_mask(mask: np.ndarray, path: Path) -> None:
    rgba = np.zeros(mask.shape + (4,), dtype=np.uint8)
    rgba[mask] = (255, 255, 255, 255)
    Image.fromarray(rgba, "RGBA").save(path)


def _create_lantern_pier_assets(asset_dir: Path) -> None:
    """Create crisp pixel-art .pgrid layers for the held-out `lantern_pier` 192x128 dusk scene."""
    asset_dir.mkdir(parents=True, exist_ok=True)
    w, h = 192, 128

    pal_hex = [
        "#13192b",  # 0 deep dusk sky
        "#1f2c4a",  # 1 mid sky
        "#354a73",  # 2 horizon blue
        "#68638a",  # 3 purple haze
        "#c97f6c",  # 4 dusk peach
        "#f2bc79",  # 5 warm lantern gold
        "#fff2bd",  # 6 lantern core
        "#1c2230",  # 7 dark mountain
        "#2d3748",  # 8 stone shadow
        "#526075",  # 9 stone mid
        "#8392a8",  # 10 stone highlight
        "#3b2722",  # 11 timber dark
        "#5c3d31",  # 12 timber mid
        "#855c47",  # 13 timber highlight
        "#17332b",  # 14 reed dark
        "#295944",  # 15 reed mid
        "#4d8c5a",  # 16 reed highlight
        "#7d2431",  # 17 banner shadow
        "#b83842",  # 18 banner mid
        "#e36b5b",  # 19 banner highlight
        "#122436",  # 20 deep harbor water
    ]
    pal = [parse_hex(c) for c in pal_hex]

    # 1. Dusk sky + quiet mountains (y=0..88)
    sky = Grid.blank(w, h, pal)
    for y in range(h):
        if y < 22:
            c = 0
        elif y < 44:
            c = 1
        elif y < 64:
            c = 2
        elif y < 78:
            c = 3
        elif y < 88:
            c = 4
        else:
            c = 20
        sky.data[y, :] = c
    # Distant quiet mountain silhouette (y=68..88)
    for x in range(w):
        peak = int(76 - 10 * np.exp(-((x - 42) / 26.0) ** 2) - 13 * np.exp(-((x - 148) / 34.0) ** 2))
        sky.data[peak:88, x] = 7
    sky.save(str(asset_dir / "sky_and_harbor.pgrid"))

    # 2. Timber pier deck (y=80..94, x=0..130) + wooden pilings
    pier = Grid.blank(w, h, pal)
    pier.data[82:85, 0:132] = 13
    pier.data[85:90, 0:132] = 12
    pier.data[90:93, 0:132] = 11
    for px in (18, 54, 92, 122):
        pier.data[90:122, px : px + 5] = 11
        pier.data[90:122, px + 1 : px + 3] = 12
    # Plank seams
    for px in range(4, 130, 12):
        pier.data[82:92, px] = 11
    pier.save(str(asset_dir / "timber_pier.pgrid"))

    # 3. Stone lighthouse pillar & lantern post (x=48..66, y=24..88) — opaque occluder!
    pillar = Grid.blank(w, h, pal)
    pillar.data[34:86, 50:64] = 9
    pillar.data[34:86, 50:54] = 8
    pillar.data[34:86, 61:64] = 10
    # Stone mortar rows
    for y in range(40, 84, 8):
        pillar.data[y, 50:64] = 8
    # Iron lantern cap & warm glowing glass housing (focal anchor)
    pillar.data[24:28, 48:66] = 8
    pillar.data[28:34, 52:62] = 5
    pillar.data[29:33, 54:60] = 6
    pillar.data[28:34, 51] = 8
    pillar.data[28:34, 62] = 8
    pillar.save(str(asset_dir / "stone_pillar_lantern.pgrid"))

    # 4. Hanging dock banner (two overlapping cloth halves + underpaint backing) at x=98..120, y=38..76
    banner_post = Grid.blank(w, h, pal)
    banner_post.data[34:84, 96:99] = 11
    banner_post.data[35:38, 96:122] = 12
    banner_post.save(str(asset_dir / "banner_pole.pgrid"))

    banner_back = Grid.blank(w, h, pal)
    banner_back.data[39:73, 100:118] = 17
    banner_back.save(str(asset_dir / "banner_underpaint.pgrid"))

    banner_top = Grid.blank(w, h, pal)
    banner_top.data[38:58, 99:119] = 18
    banner_top.data[38:56, 114:119] = 19
    banner_top.data[38:56, 99:103] = 17
    banner_top.save(str(asset_dir / "banner_top.pgrid"))

    banner_bot = Grid.blank(w, h, pal)
    banner_bot.data[56:75, 99:119] = 18
    banner_bot.data[56:73, 114:119] = 19
    banner_bot.data[56:73, 99:103] = 17
    banner_bot.save(str(asset_dir / "banner_bot.pgrid"))

    # 5. Three shoreline reed clusters (left x=8..28, mid x=138..158, right x=166..186)
    for idx, rx0 in enumerate((6, 140, 168)):
        reeds = Grid.blank(w, h, pal)
        for bx in range(rx0, rx0 + 18, 4):
            top_y = 58 + (bx % 7)
            reeds.data[top_y:90, bx : bx + 2] = 15
            reeds.data[top_y : top_y + 10, bx + 1] = 16
            reeds.data[80:90, bx] = 14
        reeds.save(str(asset_dir / f"reeds_{idx}.pgrid"))

    # 6. Masks (true RGBA alpha!)
    yy, xx = np.mgrid[0:h, 0:w]
    # Harbor water reflection basin (y=90..126, excluding wooden pier pilings)
    pier_op = pier.opaque_mask()
    water_mask = (yy >= 90) & (yy <= 126) & (~pier_op)
    _save_alpha_mask(water_mask, asset_dir / "harbor_water_mask.png")

    # Pier deck shadow receiver mask (y=82..91, x=88..132)
    deck_mask = (yy >= 82) & (yy <= 91) & (xx >= 86) & (xx <= 132)
    _save_alpha_mask(deck_mask, asset_dir / "pier_deck_mask.png")


def main() -> None:
    out_root = ROOT / "out" / "wave3_heldout_benchmark" / "lantern_pier"
    if out_root.exists():
        shutil.rmtree(out_root)
    out_root.mkdir(parents=True, exist_ok=True)

    print("[1/4] Verifying frozen held-out corpus SHA-256 integrity...", flush=True)
    frozen_check = verify_frozen_corpora_integrity()

    # Build shared held-out art assets
    shared_assets = out_root / "assets"
    _create_lantern_pier_assets(shared_assets)

    # ---- ARM A: Baseline Pixelsmith (independent oscillators, object-anchored mist, unoccluded glow, no dynamic shadow/reflection, no underpaint) ----
    arm_a_src = out_root / "arm_A_baseline_src"
    arm_a_pkg = out_root / "arm_A_baseline_pkg"
    shutil.copytree(shared_assets, arm_a_src / "assets")
    spec_a = {
        "schema": "pixelsmith-scene/1",
        "name": "lantern_pier_armA_baseline",
        "canvas": {"width": 192, "height": 128},
        "frames": 16,
        "duration_ms": 125,
        "loop": True,
        "layers": [
            {"id": "sky_and_harbor", "kind": "pgrid", "z": 0, "source": "assets/sky_and_harbor.pgrid", "static": True, "semantic_role": "sky"},
            {
                "id": "harbor_mist",
                "kind": "fog",
                "z": 1,
                "color": [175, 190, 215, 118],
                "band_y": 64,
                "band_height": 24,
                "density": 0.7,
                "wisp_scale": 2,
                "seed": 11,
                "opacity": 110,
                "blend_mode": "screen",
                "dither": {"matrix": 4, "levels": 2, "dither_alpha": True, "anchor_uv": True},
                "operators": [{"kind": "wrap_drift", "dx": 32, "dy": 0}],
            },
            {"id": "timber_pier", "kind": "pgrid", "z": 2, "source": "assets/timber_pier.pgrid", "static": True},
            {"id": "banner_pole", "kind": "pgrid", "z": 3, "source": "assets/banner_pole.pgrid", "static": True},
            {
                "id": "banner_assembly",
                "kind": "pgrid",
                "z": 4,
                "source": "assets/banner_top.pgrid",
                "operators": [{"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0, "cycles_per_loop": 1, "phase_rad": 0.0}],
                "details": [
                    {
                        "id": "banner_lower",
                        "source": "assets/banner_bot.pgrid",
                        "promote_to_layer": True,
                        "operators": [{"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0, "cycles_per_loop": 1, "phase_rad": 3.14}],
                    }
                ],
            },
            {"id": "stone_pillar", "kind": "pgrid", "z": 5, "source": "assets/stone_pillar_lantern.pgrid", "static": True},
            {"id": "reeds_0", "kind": "pgrid", "z": 6, "source": "assets/reeds_0.pgrid", "operators": [{"kind": "wave_sway", "axis": "x", "amplitude_px": 2.0, "cycles_per_loop": 1, "phase_rad": 0.0}]},
            {"id": "reeds_1", "kind": "pgrid", "z": 7, "source": "assets/reeds_1.pgrid", "operators": [{"kind": "wave_sway", "axis": "x", "amplitude_px": 2.0, "cycles_per_loop": 1, "phase_rad": 0.0}]},
            {"id": "reeds_2", "kind": "pgrid", "z": 8, "source": "assets/reeds_2.pgrid", "operators": [{"kind": "wave_sway", "axis": "x", "amplitude_px": 2.0, "cycles_per_loop": 1, "phase_rad": 0.0}]},
            {
                "id": "lantern_beam",
                "kind": "sunlight",
                "z": 9,
                "color": [255, 224, 150, 115],
                "opacity": 145,
                "blend_mode": "screen",
                "shafts": [{"x_top": 57, "width_top": 18, "y_top": 26, "x_bottom": 90, "width_bottom": 58, "y_bottom": 100, "top_alpha": 220, "bottom_alpha": 25}],
            },
        ],
    }
    sp_a_path = arm_a_src / "scene.json"
    sp_a_path.write_text(json.dumps(spec_a, indent=2), encoding="utf-8")

    # ---- ARM B: Upgraded Wave 1-3 Pixelsmith (shared spatial wind + springs, plane-anchored loop-closed mist, underpaint + coverage_contract, occluded lantern beam, dynamic banner cast shadow, rippling harbor planar reflection!) ----
    arm_b_src = out_root / "arm_B_upgraded_src"
    arm_b_pkg = out_root / "arm_B_upgraded_pkg"
    shutil.copytree(shared_assets, arm_b_src / "assets")
    spec_b = {
        "schema": "pixelsmith-scene/1",
        "name": "lantern_pier_armB_upgraded",
        "canvas": {"width": 192, "height": 128},
        "frames": 16,
        "duration_ms": 125,
        "loop": True,
        "fields": [
            {"id": "harbor_wind", "kind": "wind", "direction_deg": 0.0, "wavelength_px": 160.0, "cycles_per_loop": 1, "strength": 0.0, "gust_amp": 1.0},
            {"id": "harbor_swell", "kind": "water_current", "direction_deg": 90.0, "wavelength_px": 10.0, "cycles_per_loop": 1, "strength": 0.0, "gust_amp": 1.0},
        ],
        "layers": [
            {"id": "sky_and_harbor", "kind": "pgrid", "z": 0, "source": "assets/sky_and_harbor.pgrid", "static": True, "semantic_role": "sky"},
            {
                "id": "harbor_mist",
                "kind": "fog",
                "z": 1,
                "color": [175, 190, 215, 118],
                "band_y": 64,
                "band_height": 24,
                "density": 0.7,
                "wisp_scale": 1,
                "period_x_px": 32,
                "seed": 11,
                "opacity": 110,
                "blend_mode": "screen",
                "dither": {"matrix": 8, "levels": 2, "dither_alpha": True, "anchor_space": "plane", "plane_offset": [0, 0]},
                "operators": [{"kind": "wrap_drift", "dx": 32, "dy": 0}],
            },
            {
                "id": "harbor_reflection",
                "kind": "planar_reflection",
                "z": 2,
                "source_layers": ["sky_and_harbor", "stone_pillar", "banner_assembly"],
                "mirror_y": 88.0,
                "ripple_field_id": "harbor_swell",
                "ripple_amp_px": 1.5,
                "tint_color": "#122436",
                "tint_strength": 0.30,
                "opacity": 175,
                "mask": {"kind": "png", "path": "assets/harbor_water_mask.png", "channel": "alpha"},
                "semantic_role": "water",
            },
            {"id": "timber_pier", "kind": "pgrid", "z": 3, "source": "assets/timber_pier.pgrid", "static": True},
            {
                "id": "banner_shadow",
                "kind": "cast_shadow",
                "z": 4,
                "source_layers": ["banner_assembly"],
                "color": [18, 22, 34, 130],
                "shadow_offset": [4.0, 14.0],
                "shadow_scale_y": 0.32,
                "shadow_skew_x": 0.25,
                "receiver_mask": {"kind": "png", "path": "assets/pier_deck_mask.png", "channel": "alpha"},
                "semantic_role": "lighting",
            },
            {"id": "banner_pole", "kind": "pgrid", "z": 5, "source": "assets/banner_pole.pgrid", "static": True},
            {"id": "banner_underpaint", "kind": "pgrid", "z": 6, "source": "assets/banner_underpaint.pgrid", "static": True},
            {
                "id": "banner_assembly",
                "kind": "pgrid",
                "z": 7,
                "source": "assets/banner_top.pgrid",
                "coverage_contract": {"backing_layers": ["banner_underpaint"], "contour_reserve_px": 2, "reserve_kernel": "cross4", "bulk_transform_mode": "none"},
                "operators": [{"kind": "oscillate", "field_id": "harbor_wind", "response_mode": "spring", "omega0": 7.5, "zeta_drag": 0.45, "amp_x": 1.5, "max_disp_px": 2.0, "hysteresis_px": 0.2}],
                "details": [
                    {
                        "id": "banner_lower",
                        "source": "assets/banner_bot.pgrid",
                        "promote_to_layer": True,
                        "operators": [{"kind": "oscillate", "field_id": "harbor_wind", "response_mode": "spring", "omega0": 4.8, "zeta_drag": 0.30, "amp_x": 1.5, "max_disp_px": 2.0, "hysteresis_px": 0.2}],
                    }
                ],
            },
            {"id": "stone_pillar", "kind": "pgrid", "z": 8, "source": "assets/stone_pillar_lantern.pgrid", "static": True},
            {
                "id": "reeds_0",
                "kind": "pgrid",
                "z": 9,
                "source": "assets/reeds_0.pgrid",
                "operators": [{"kind": "wave_sway", "field_id": "harbor_wind", "response_mode": "spring", "omega0": 6.0, "zeta_drag": 0.35, "axis": "x", "anchor_edge": "bottom", "anchor_lock_lines": 4, "amplitude_px": 2.0, "hysteresis_px": 0.2}],
            },
            {
                "id": "reeds_1",
                "kind": "pgrid",
                "z": 10,
                "source": "assets/reeds_1.pgrid",
                "operators": [{"kind": "wave_sway", "field_id": "harbor_wind", "response_mode": "spring", "omega0": 6.0, "zeta_drag": 0.35, "axis": "x", "anchor_edge": "bottom", "anchor_lock_lines": 4, "amplitude_px": 2.0, "hysteresis_px": 0.2}],
            },
            {
                "id": "reeds_2",
                "kind": "pgrid",
                "z": 11,
                "source": "assets/reeds_2.pgrid",
                "operators": [{"kind": "wave_sway", "field_id": "harbor_wind", "response_mode": "spring", "omega0": 6.0, "zeta_drag": 0.35, "axis": "x", "anchor_edge": "bottom", "anchor_lock_lines": 4, "amplitude_px": 2.0, "hysteresis_px": 0.2}],
            },
            {
                "id": "lantern_beam",
                "kind": "sunlight",
                "z": 12,
                "color": [255, 224, 150, 115],
                "opacity": 145,
                "blend_mode": "screen",
                "shafts": [{"x_top": 57, "width_top": 18, "y_top": 26, "x_bottom": 90, "width_bottom": 58, "y_bottom": 100, "top_alpha": 220, "bottom_alpha": 25}],
                "occlude_by_layers": ["stone_pillar"],
                "rim_preserve_px": 1,
            },
        ],
    }
    sp_b_path = arm_b_src / "scene.json"
    sp_b_path.write_text(json.dumps(spec_b, indent=2), encoding="utf-8")

    print("[2/4] Building & verifying Arm A (Baseline) and Arm B (Upgraded)...", flush=True)
    arms_out: Dict[str, Any] = {}
    frames_by_arm: Dict[str, List[np.ndarray]] = {}
    for arm_name, sp_p, pkg_p in (("arm_A_baseline", sp_a_path, arm_a_pkg), ("arm_B_upgraded", sp_b_path, arm_b_pkg)):
        build_scene_package(sp_p, pkg_p, emit_apng=True, verify=True, aseprite_cli=ASEPRITE_CLI if ASEPRITE_CLI.exists() else None)
        ver = verify_output_package(pkg_p, aseprite_exe=ASEPRITE_CLI if ASEPRITE_CLI.exists() else None)
        sp, bdir = load_scene_spec(sp_p)
        rend = render_scene_layers(sp, base_dir=bdir)
        comp, lf = composite_scene_frames(sp, rend)
        qa = evaluate_scene_qa(sp, comp, layer_frames=lf, layer_meta=rend["layer_meta"], detail_telemetry=rend, base_dir=bdir)
        comp_t = evaluate_temporal_metrics_sequence(comp, include_seam=True)
        mist_t = evaluate_temporal_metrics_sequence(lf["harbor_mist"], include_seam=True)
        # Check lantern light bleed inside stone pillar interior (erode 1)
        pil_m = lf["stone_pillar"][0][..., 3] > 0
        pil_int = pil_m[1:-1, 1:-1] & pil_m[:-2, 1:-1] & pil_m[2:, 1:-1] & pil_m[1:-1, :-2] & pil_m[1:-1, 2:]
        beam_bleed = int((pil_int & (lf["lantern_beam"][0][1:-1, 1:-1, 3] > 0)).sum())
        frames_by_arm[arm_name] = comp
        arms_out[arm_name] = {
            "odf_verify_passed": bool(ver["passed"]),
            "qa_tier1": qa["tier1_invariants"],
            "qa_tier2": qa["tier2_contracts"],
            "qa_tier3_count": qa["tier3_heuristics"]["count"],
            "composite_visible_aba_events": comp_t["screen_space_aba"]["visible_combined"]["event_occurrences"],
            "mist_visible_aba_events": mist_t["screen_space_aba"]["visible_combined"]["event_occurrences"],
            "lantern_beam_pillar_interior_bleed_px": beam_bleed,
            "has_dynamic_shadow": "banner_shadow" in lf,
            "has_planar_reflection": "harbor_reflection" in lf,
            "motion_coverage_integrity": qa["metrics"].get("motion_coverage_integrity"),
        }
        if arm_name == "arm_B_upgraded":
            generate_scene_review_pack(
                sp, comp, pkg_p / "review_pack",
                scene_path=sp_p, base_dir=bdir, layer_frames=lf, layer_meta=rend["layer_meta"], qa_report=qa,
            )

    print("[3/4] Rendering native 1x & 3x Arm A vs Arm B plates...", flush=True)
    # Native 1x plate (Arm A f00/f04 vs Arm B f00/f04)
    p1 = Image.new("RGB", (192 * 2 + 12, 128 * 2 + 44), (18, 20, 26))
    d1 = ImageDraw.Draw(p1)
    d1.text((4, 4), "Arm A: Baseline (1x)", fill=(255, 160, 150))
    d1.text((204, 4), "Arm B: Upgraded Wave 1-3 (1x)", fill=(170, 255, 190))
    p1.paste(Image.fromarray(frames_by_arm["arm_A_baseline"][0], "RGBA").convert("RGB"), (0, 22))
    p1.paste(Image.fromarray(frames_by_arm["arm_B_upgraded"][0], "RGBA").convert("RGB"), (204, 22))
    p1.paste(Image.fromarray(frames_by_arm["arm_A_baseline"][4], "RGBA").convert("RGB"), (0, 128 + 34))
    p1.paste(Image.fromarray(frames_by_arm["arm_B_upgraded"][4], "RGBA").convert("RGB"), (204, 128 + 34))
    p1_path = out_root / "lantern_pier_armA_vs_armB_native_1x.png"
    p1.save(p1_path)

    # 3x plate (f04 where wind banner & reflection peak)
    p3 = Image.new("RGB", (192 * 6 + 16, 128 * 3 + 30), (18, 20, 26))
    d3 = ImageDraw.Draw(p3)
    d3.text((8, 6), "Arm A: Baseline (3x f04 — mist flicker, light bleeds through stone, torn banner, flat water)", fill=(255, 160, 150))
    d3.text((192 * 3 + 12, 6), "Arm B: Upgraded (3x f04 — plane mist, occluded beam, backed banner + shadow, harbor reflection)", fill=(170, 255, 190))
    p3.paste(Image.fromarray(frames_by_arm["arm_A_baseline"][4], "RGBA").convert("RGB").resize((192 * 3, 128 * 3), Image.Resampling.NEAREST), (0, 26))
    p3.paste(Image.fromarray(frames_by_arm["arm_B_upgraded"][4], "RGBA").convert("RGB").resize((192 * 3, 128 * 3), Image.Resampling.NEAREST), (192 * 3 + 12, 26))
    p3_path = out_root / "lantern_pier_armA_vs_armB_3x.png"
    p3.save(p3_path)

    print("[4/4] Archiving held-out benchmark JSON...", flush=True)
    report = {
        "benchmark_scene": "lantern_pier (separate held-out scene, NOT morning_park_sunrise)",
        "frozen_corpora_integrity": frozen_check,
        "arms": {
            **arms_out,
            "arm_C_pixelcore": {"status": "NOT_RUN", "reason": "External Pixelcore runtime unavailable in local workspace"},
        },
        "independent_human_raters": {
            "status": "NOT_RUN",
            "reason": "Requires >=3 independent blind human raters + owner review per Rev 1.4.2 §8.6",
        },
        "plates": {"native_1x": str(p1_path), "zoom_3x": str(p3_path)},
    }
    rep_path = ROOT / "docs" / "plans" / "wave0" / "wave3_heldout_benchmark_report.json"
    rep_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
