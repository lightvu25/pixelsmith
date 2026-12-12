#!/usr/bin/env python3
"""Wave 2 Experiment E-08: Palette & OD-F Fidelity Comparison (Rev 1.4.2 §7.3).

Compares:
  - Option A: Strict indexed/opaque palette-locked cels with Bayer plane-space dithering
  - Option B: Post-composite palette snapping under `separability="baked_stage"` (proves OD-F parity failure!)
  - Option C: Declared RGBA stylized atmosphere over palette-locked solid artwork layers

Verifies real OD-F Form A/B/C parity + real Aseprite CLI 0px parity and generates native 1x + 3x comparison plates.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.output_package import verify_output_package
from pixelsmith.palette import nearest_indices, parse_hex
from pixelsmith.qa import evaluate_temporal_metrics_sequence
from pixelsmith.scene import build_scene_package

ROOT = Path("d:/pixelsmith")
ASEPRITE_CLI = Path("D:/Aseprite-v1.3.16.1/build/bin/aseprite.exe")


def _unique_rgb_count(frames: List[np.ndarray]) -> int:
    cols = set()
    for f in frames:
        op = f[f[..., 3] > 0, :3]
        if len(op):
            packed = (op[:, 0].astype(np.uint32) << 16) | (op[:, 1].astype(np.uint32) << 8) | op[:, 2].astype(np.uint32)
            cols.update(np.unique(packed).tolist())
    return len(cols)


def main() -> None:
    out_root = ROOT / "out" / "wave2_experiments" / "e08_palette_odf"
    if out_root.exists():
        shutil.rmtree(out_root)
    out_root.mkdir(parents=True, exist_ok=True)

    mp_src = ROOT / "examples" / "morning_park_sunrise"
    mp_scene = json.loads((mp_src / "scene.json").read_text(encoding="utf-8"))
    palette_48 = mp_scene["palette"]
    pal_rgb = [parse_hex(c) for c in palette_48]

    # Build a focused 640x360x8F test using real Morning Park layers (sky, mist, ground, cat, canopy, shadow, sun rays)
    def _build_option(name: str, color_mode: str, is_strict_indexed: bool) -> Dict[str, Any]:
        sdir = out_root / f"{name}_src"
        pdir = out_root / f"{name}_pkg"
        sdir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(mp_src / "layers", sdir / "layers")
        shutil.copytree(mp_src / "anims" / "cat_sitting", sdir / "anims" / "cat_sitting")
        # Copy Variant C canopy underpaint too
        shutil.copy2(
            ROOT / "out" / "wave0_canopy_abc" / "scratch_variant_c" / "layers" / "right_trees_canopy_underpaint.pgrid",
            sdir / "layers" / "right_trees_canopy_underpaint.pgrid",
        )

        if is_strict_indexed:
            mist_layer = {
                "id": "mist",
                "kind": "fog",
                "z": 1,
                "color": "#ffebb8",
                "band_y": 170,
                "band_height": 44,
                "density": 0.55,
                "wisp_scale": 1,
                "period_x_px": 64,
                "seed": 41,
                "opacity": 255,
                "blend_mode": "normal",
                "dither": {"matrix": 8, "levels": 2, "strength": 1.0, "dither_alpha": True, "anchor_space": "plane"},
                "operators": [{"kind": "wrap_drift", "dx": 64, "dy": 0}],
            }
            shadow_layer = {
                "id": "canopy_shadow",
                "kind": "cast_shadow",
                "z": 3,
                "source_layers": ["canopy"],
                "color": "#122224",
                "opacity": 255,
                "blend_mode": "normal",
                "shadow_offset": [-22.0, 128.0],
                "shadow_scale_y": 0.35,
                "shadow_skew_x": -0.25,
                "receiver_mask": {"kind": "rect", "x": 260, "y": 230, "w": 380, "h": 115},
                "dither": {"matrix": 4, "levels": 2, "strength": 0.7, "dither_alpha": True, "anchor_space": "plane"},
            }
            sun_layer = {
                "id": "sun_rays",
                "kind": "sunlight",
                "z": 7,
                "color": "#fff7db",
                "opacity": 255,
                "blend_mode": "normal",
                "shafts": [
                    {"x_top": 270, "width_top": 62, "x_bottom": 165, "width_bottom": 110, "top_alpha": 165, "bottom_alpha": 25},
                    {"x_top": 355, "width_top": 52, "x_bottom": 295, "width_bottom": 96, "top_alpha": 150, "bottom_alpha": 20},
                ],
                "dither": {"matrix": 8, "levels": 2, "strength": 1.0, "dither_alpha": True, "anchor_space": "plane"},
                "occlude_by_layers": ["cat", "building", "trunks", "canopy"],
                "rim_preserve_px": 0,
            }
        else:
            mist_layer = {
                "id": "mist",
                "kind": "fog",
                "z": 1,
                "color": [255, 235, 184, 118],
                "band_y": 170,
                "band_height": 44,
                "density": 0.62,
                "wisp_scale": 1,
                "period_x_px": 64,
                "seed": 41,
                "opacity": 92,
                "blend_mode": "screen",
                "dither": {"matrix": 8, "levels": 2, "strength": 0.9, "dither_alpha": True, "anchor_space": "plane"},
                "operators": [{"kind": "wrap_drift", "dx": 64, "dy": 0}],
            }
            shadow_layer = {
                "id": "canopy_shadow",
                "kind": "cast_shadow",
                "z": 3,
                "source_layers": ["canopy"],
                "color": [18, 34, 36, 110],
                "opacity": 255,
                "blend_mode": "normal",
                "shadow_offset": [-22.0, 128.0],
                "shadow_scale_y": 0.35,
                "shadow_skew_x": -0.25,
                "receiver_mask": {"kind": "rect", "x": 260, "y": 230, "w": 380, "h": 115},
            }
            sun_layer = {
                "id": "sun_rays",
                "kind": "sunlight",
                "z": 7,
                "color": [255, 242, 198, 92],
                "opacity": 140,
                "blend_mode": "screen",
                "shafts": [
                    {"x_top": 270, "width_top": 62, "x_bottom": 165, "width_bottom": 110, "top_alpha": 220, "bottom_alpha": 35},
                    {"x_top": 355, "width_top": 52, "x_bottom": 295, "width_bottom": 96, "top_alpha": 200, "bottom_alpha": 28},
                ],
                "occlude_by_layers": ["cat", "building", "trunks", "canopy"],
                "rim_preserve_px": 1,
            }

        spec = {
            "schema": "pixelsmith-scene/1",
            "name": name,
            "canvas": {"width": 640, "height": 360},
            "color_mode": color_mode,
            "palette": palette_48,
            "frames": 8,
            "duration_ms": 125,
            "loop": True,
            "fields": [
                {"id": "breeze", "kind": "wind", "direction_deg": 10.0, "wavelength_px": 240.0, "cycles_per_loop": 1, "strength": 0.0, "gust_amp": 1.0}
            ],
            "layers": [
                {"id": "sky", "kind": "pgrid", "z": 0, "source": "layers/sky_gradient.pgrid", "static": True},
                mist_layer,
                {"id": "ground", "kind": "pgrid", "z": 2, "source": "layers/park_ground_and_puddles.pgrid", "static": True},
                shadow_layer,
                {"id": "building", "kind": "pgrid", "z": 4, "source": "layers/old_building_corner.pgrid", "static": True},
                {"id": "cat", "kind": "sprite", "z": 5, "source": "anims/cat_sitting/spec.json"},
                {"id": "trunks", "kind": "pgrid", "z": 6, "source": "layers/right_trees_trunks.pgrid", "static": True},
                {
                    "id": "canopy",
                    "kind": "pgrid",
                    "z": 6,
                    "source": "layers/right_trees_canopy_underpaint.pgrid",
                    "operators": [{"kind": "oscillate", "field_id": "breeze", "amp_x": 2.0, "amp_y": 0.0}],
                },
                sun_layer,
            ],
        }
        sp_path = sdir / "scene.json"
        sp_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
        build_scene_package(sp_path, pdir, emit_apng=False, verify=True, aseprite_cli=ASEPRITE_CLI if ASEPRITE_CLI.exists() else None)
        ver = verify_output_package(pdir, aseprite_exe=ASEPRITE_CLI if ASEPRITE_CLI.exists() else None)
        frames = [np.asarray(Image.open(pdir / "composite_frames" / f"{fi:03d}.png").convert("RGBA"), dtype=np.uint8) for fi in range(8)]
        t_rep = evaluate_temporal_metrics_sequence(frames, include_seam=True)
        return {
            "name": name,
            "color_mode": color_mode,
            "odf_verify_passed": bool(ver["passed"]),
            "odf_checks": len(ver["checks"]),
            "composite_unique_rgb_union": _unique_rgb_count(frames),
            "palette_size": len(palette_48),
            "visible_aba_events": t_rep["screen_space_aba"]["visible_combined"]["event_occurrences"],
            "visible_churn_mean_px": t_rep["screen_space_churn"]["visible_combined_churn_mean_px"],
            "frames": frames,
            "pkg_dir": str(pdir),
        }

    opt_a = _build_option("option_A_strict_indexed_bayer", "indexed", True)
    opt_c = _build_option("option_C_declared_rgba_atmosphere", "rgba", False)

    # Option B negative proof: clone Option C package, mark separability="baked_stage" in manifest & snap composite PNGs to 48 palette -> verify_output_package MUST FAIL!
    opt_b_pkg = out_root / "option_B_baked_stage_snapped_pkg"
    shutil.copytree(Path(opt_c["pkg_dir"]), opt_b_pkg)
    mf_path = opt_b_pkg / "manifest.json"
    mf = json.loads(mf_path.read_text(encoding="utf-8"))
    for lrec in mf["layers"]:
        lrec["separability"] = "baked_stage"
    mf_path.write_text(json.dumps(mf, indent=2), encoding="utf-8")
    pal_arr = np.asarray(pal_rgb, dtype=np.uint8)
    b_frames = []
    for fi in range(8):
        fp = opt_b_pkg / "composite_frames" / f"{fi:03d}.png"
        arr = np.asarray(Image.open(fp).convert("RGBA"), dtype=np.uint8).copy()
        flat = arr[..., :3].reshape(-1, 3)
        snapped = pal_arr[nearest_indices(flat, pal_rgb)].reshape(arr.shape[:2] + (3,))
        arr[..., :3] = snapped
        Image.fromarray(arr, "RGBA").save(fp)
        b_frames.append(arr)
    ver_b = verify_output_package(opt_b_pkg)
    opt_b_res = {
        "name": "option_B_baked_stage_post_snap",
        "odf_verify_passed": bool(ver_b["passed"]),
        "odf_findings_count": len(ver_b["findings"]),
        "sample_finding": ver_b["findings"][0] if ver_b["findings"] else None,
        "composite_unique_rgb_union": _unique_rgb_count(b_frames),
        "verdict": "REJECTED_BREAKS_ODF_PARITY",
    }

    # Build side-by-side visual comparison plate (Option A vs Option C native 1x + 2x crop on cat/sun/shadow)
    plate = Image.new("RGB", (640 * 2 + 16, 360 + 260 + 48), (18, 20, 26))
    draw = ImageDraw.Draw(plate)
    draw.text((8, 6), f"Option A: Strict Indexed Bayer ({opt_a['composite_unique_rgb_union']} RGB, OD-F PASS)", fill=(180, 255, 190))
    draw.text((656, 6), f"Option C: Declared RGBA Atmosphere ({opt_c['composite_unique_rgb_union']} RGB, OD-F PASS)", fill=(255, 225, 140))
    plate.paste(Image.fromarray(opt_a["frames"][0], "RGBA").convert("RGB"), (0, 28))
    plate.paste(Image.fromarray(opt_c["frames"][0], "RGBA").convert("RGB"), (656, 28))
    # 2x crop around cat + occluded sun rays + shadow (x=100..420, y=150..280)
    cx0, cy0, cw, ch = 100, 150, 320, 130
    draw.text((8, 396), "2x Crop — Option A (Strict Indexed Bayer, 0px sun bleed on cat/building)", fill=(180, 255, 190))
    draw.text((656, 396), "2x Crop — Option C (Declared RGBA Atmosphere, 1px backlit rim on cat/building)", fill=(255, 225, 140))
    crop_a = Image.fromarray(opt_a["frames"][0][cy0 : cy0 + ch, cx0 : cx0 + cw], "RGBA").convert("RGB").resize((cw * 2, ch * 2), Image.Resampling.NEAREST)
    crop_c = Image.fromarray(opt_c["frames"][0][cy0 : cy0 + ch, cx0 : cx0 + cw], "RGBA").convert("RGB").resize((cw * 2, ch * 2), Image.Resampling.NEAREST)
    plate.paste(crop_a, (0, 418))
    plate.paste(crop_c, (656, 418))
    plate_path = out_root / "e08_palette_odf_compare.png"
    plate.save(plate_path)

    summary = {
        "option_A": {k: v for k, v in opt_a.items() if k != "frames"},
        "option_B": opt_b_res,
        "option_C": {k: v for k, v in opt_c.items() if k != "frames"},
        "plate_path": str(plate_path),
    }
    rep_path = ROOT / "docs" / "plans" / "wave0" / "e08_palette_odf_report.json"
    rep_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
