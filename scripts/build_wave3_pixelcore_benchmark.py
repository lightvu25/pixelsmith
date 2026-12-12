#!/usr/bin/env python3
"""Part C1 — Complete 3-Way Held-Out Benchmark Artifact & Quantitative Analysis Builder.

Compares:
  - Arm A: Frozen Pixelsmith baseline (`out/wave3_heldout_benchmark/lantern_pier/arm_A_baseline_pkg`)
  - Arm B: Upgraded Pixelsmith Rev 1.4.2 (`out/wave3_heldout_benchmark/lantern_pier/arm_B_upgraded_pkg`)
  - Arm C: Genuine Pixelcore v0.2.0 (`d6ed15e49621`) WebGL2 render (`out/wave3_pixelcore_benchmark/arm_C_pixelcore_project/captures_16f`)

Preserves all original Arm A and Arm B output packages and SHA-256 hashes untouched,
packages Arm C into lossless 125ms GIF/APNG + PNGs + hashes, generates all 8 C1.3 visual
comparison artifacts, and writes full C1.4 quantitative analysis JSON.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.qa import evaluate_temporal_metrics_sequence

ROOT = Path("d:/pixelsmith")
OUT_ROOT = ROOT / "out" / "wave3_pixelcore_benchmark"
ARM_A_PKG = ROOT / "out" / "wave3_heldout_benchmark" / "lantern_pier" / "arm_A_baseline_pkg"
ARM_B_PKG = ROOT / "out" / "wave3_heldout_benchmark" / "lantern_pier" / "arm_B_upgraded_pkg"
ARM_C_PROJ = OUT_ROOT / "arm_C_pixelcore_project"
ARM_C_CAP = ARM_C_PROJ / "captures_16f"
ARM_C_PKG = OUT_ROOT / "arm_C_pixelcore_pkg"
PLATES_DIR = OUT_ROOT / "comparison_plates"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_rgba_frames(paths: List[Path]) -> List[np.ndarray]:
    return [np.asarray(Image.open(p).convert("RGBA"), dtype=np.uint8) for p in paths]


def _save_gif_apng(frames: List[np.ndarray], gif_path: Path, apng_path: Path, duration_ms: int = 125) -> None:
    pil_rgba = [Image.fromarray(f, mode="RGBA") for f in frames]
    # Lossless APNG (exact native pixels, 125 ms, infinite loop)
    pil_rgba[0].save(
        apng_path,
        save_all=True,
        append_images=pil_rgba[1:],
        duration=duration_ms,
        loop=0,
        disposal=2,
    )
    # Crisp adaptive-palette GIF (nearest-color, NO dithering so pixel art stays razor-sharp)
    pil_p = [im.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for im in pil_rgba]
    pil_p[0].save(
        gif_path,
        save_all=True,
        append_images=pil_p[1:],
        duration=duration_ms,
        loop=0,
        disposal=2,
        optimize=False,
    )


def _compute_aba_map(frames: List[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    """Per-pixel visible premultiplied A-B-A count map and motion-change count map (including loop seam)."""
    from pixelsmith.compositor import _mul_un8

    arr = np.stack(frames, axis=0)
    n, h, w, _ = arr.shape
    a = arr[..., 3]
    vis = a > 0
    vis_a = np.where(vis, a, np.uint8(0)).astype(np.uint8)
    pm = _mul_un8(arr[..., :3].astype(np.int32), vis_a[..., None].astype(np.int32)).astype(np.uint8)
    pm = np.where(vis[..., None], pm, np.uint8(0))
    packed = (
        pm[..., 0].astype(np.uint32)
        | (pm[..., 1].astype(np.uint32) << 8)
        | (pm[..., 2].astype(np.uint32) << 16)
        | (vis_a.astype(np.uint32) << 24)
    )
    aba_map = np.zeros((h, w), dtype=np.int32)
    change_map = np.zeros((h, w), dtype=np.int32)
    for fi in range(n):
        prev_f = packed[(fi - 1) % n]
        cur_f = packed[fi]
        next_f = packed[(fi + 1) % n]
        change_map += (cur_f != next_f).astype(np.int32)
        aba_map += ((prev_f == next_f) & (cur_f != prev_f)).astype(np.int32)
    return aba_map, change_map


def _colorize_heatmap(vals: np.ndarray, vmax: int, mode: str = "hot") -> np.ndarray:
    h, w = vals.shape
    rgb = np.zeros((h, w, 3), dtype=np.uint8)
    rgb[:] = (16, 20, 28)
    if vmax <= 0:
        return rgb
    norm = np.clip(vals.astype(np.float32) / float(vmax), 0.0, 1.0)
    nz = vals > 0
    if mode == "hot":
        # Dark blue -> cyan -> yellow -> bright magenta/red for A-B-A
        r = np.clip(norm * 2.2, 0, 1) * 255
        g = np.clip((1.0 - np.abs(norm - 0.45) * 2.2), 0, 1) * 220
        b = np.clip((1.0 - norm * 1.4), 0, 1) * 240
    else:
        # Cool teal -> bright green -> gold for motion energy
        r = np.clip((norm - 0.35) * 2.0, 0, 1) * 255
        g = np.clip(0.35 + norm * 0.65, 0, 1) * 245
        b = np.clip(1.0 - norm * 0.9, 0, 1) * 210
    rgb[nz, 0] = r[nz].astype(np.uint8)
    rgb[nz, 1] = g[nz].astype(np.uint8)
    rgb[nz, 2] = b[nz].astype(np.uint8)
    return rgb


def _png_b64(arr: np.ndarray) -> str:
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGBA").save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _region_metrics(frames: List[np.ndarray], aba_map: np.ndarray, change_map: np.ndarray) -> Dict[str, Any]:
    """Segment metrics into semantic scene regions to separate beneficial motion vs harmful flicker."""
    regions = {
        "sky_and_mist": (0, 0, 192, 86),
        "mist_band": (0, 64, 192, 88),
        "lantern_and_pillar": (44, 22, 70, 86),
        "banner_and_shadow": (92, 34, 126, 90),
        "reeds_all": (0, 56, 192, 92),
        "harbor_water": (0, 88, 192, 128),
    }
    out: Dict[str, Any] = {}
    for name, (x0, y0, x1, y1) in regions.items():
        sub_aba = aba_map[y0:y1, x0:x1]
        sub_chg = change_map[y0:y1, x0:x1]
        # Exclude banner/pillar from reeds_all mask
        if name == "reeds_all":
            m = np.zeros_like(aba_map, dtype=bool)
            m[56:92, 2:28] = True
            m[56:92, 136:190] = True
            sub_aba = aba_map[m]
            sub_chg = change_map[m]
            area = int(m.sum())
        else:
            area = (x1 - x0) * (y1 - y0)
        active_px = int((sub_chg > 0).sum())
        aba_events = int(sub_aba.sum())
        aba_unique = int((sub_aba > 0).sum())
        out[name] = {
            "area_px": area,
            "active_motion_px": active_px,
            "active_motion_pct": round(100.0 * active_px / max(1, area), 2),
            "aba_events": aba_events,
            "aba_unique_coords": aba_unique,
            "aba_to_change_ratio": round(aba_events / max(1.0, float(sub_chg.sum())), 4),
        }
    return out


def _package_arm_c() -> Tuple[List[Path], Dict[str, Any]]:
    """Collect verified Pixelcore 16-frame capture into a self-contained Arm C package with hashes."""
    if ARM_C_PKG.exists():
        shutil.rmtree(ARM_C_PKG)
    (ARM_C_PKG / "composite_frames").mkdir(parents=True, exist_ok=True)
    (ARM_C_PKG / "debug_views").mkdir(parents=True, exist_ok=True)

    # Pixelcore record.mjs writes 0000.png .. 0015.png (or 0001.png .. 0016.png) inside captures_16f/
    raw_pngs = sorted(
        [p for p in ARM_C_CAP.glob("*.png") if p.name not in ("sheet.png",) and not p.name.startswith("motion")],
        key=lambda p: p.name,
    )
    if len(raw_pngs) < 16:
        # Also check frames/ subfolder if record.mjs placed frames there
        sub_pngs = sorted((ARM_C_CAP / "frames").glob("*.png")) if (ARM_C_CAP / "frames").exists() else []
        if len(sub_pngs) >= 16:
            raw_pngs = sub_pngs
    assert len(raw_pngs) >= 16, f"Expected 16 Pixelcore PNG frames in {ARM_C_CAP}, found {len(raw_pngs)}: {[p.name for p in raw_pngs]}"
    raw_pngs = raw_pngs[:16]

    out_paths: List[Path] = []
    frames: List[np.ndarray] = []
    for idx, src in enumerate(raw_pngs):
        dst = ARM_C_PKG / "composite_frames" / f"{idx:03d}.png"
        im = Image.open(src).convert("RGBA")
        assert im.size == (192, 128), f"Unexpected Pixelcore frame size {im.size}"
        im.save(dst)
        out_paths.append(dst)
        frames.append(np.asarray(im, dtype=np.uint8))

    # Copy Pixelcore record.json, sheet.png, debug shots, and main.js for full provenance
    for extra in ("record.json", "sheet.png", "motion.png"):
        ep = ARM_C_CAP / extra
        if ep.exists():
            shutil.copy2(ep, ARM_C_PKG / extra)
    for dbg in (ARM_C_PROJ / "shots").glob("final_debug*.png"):
        shutil.copy2(dbg, ARM_C_PKG / "debug_views" / dbg.name)
    for src_f in ("main.js", "DECISIONS.md", "index.html"):
        sp = ARM_C_PROJ / src_f
        if sp.exists():
            shutil.copy2(sp, ARM_C_PKG / src_f)

    gif_path = ARM_C_PKG / "lantern_pier_armC_pixelcore.gif"
    apng_path = ARM_C_PKG / "lantern_pier_armC_pixelcore.apng"
    _save_gif_apng(frames, gif_path, apng_path, duration_ms=125)
    Image.fromarray(frames[0], mode="RGBA").save(ARM_C_PKG / "lantern_pier_armC_pixelcore.png")

    rec_meta = json.loads((ARM_C_CAP / "record.json").read_text(encoding="utf-8")) if (ARM_C_CAP / "record.json").exists() else {}
    return out_paths, rec_meta


def main() -> None:
    PLATES_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Load Arm A, Arm B (frozen untouched) and package Arm C (genuine Pixelcore 0.2.0)
    a_paths = [ARM_A_PKG / "composite_frames" / f"{i:03d}.png" for i in range(16)]
    b_paths = [ARM_B_PKG / "composite_frames" / f"{i:03d}.png" for i in range(16)]
    c_paths, c_record_meta = _package_arm_c()

    frames_by_arm = {
        "arm_A": _load_rgba_frames(a_paths),
        "arm_B": _load_rgba_frames(b_paths),
        "arm_C": _load_rgba_frames(c_paths),
    }
    labels = {
        "arm_A": "Arm A — Pixelsmith Baseline (Frozen)",
        "arm_B": "Arm B — Pixelsmith Rev 1.4.2 (Upgraded)",
        "arm_C": "Arm C — Pixelcore v0.2.0 (Adapted WebGL2)",
    }

    # 2. Quantitative analysis across all 3 arms (identical formulas!)
    arm_metrics: Dict[str, Any] = {}
    aba_maps: Dict[str, np.ndarray] = {}
    chg_maps: Dict[str, np.ndarray] = {}
    for arm_id, frs in frames_by_arm.items():
        t_rep = evaluate_temporal_metrics_sequence(frs, include_seam=True)
        aba_m, chg_m = _compute_aba_map(frs)
        aba_maps[arm_id] = aba_m
        chg_maps[arm_id] = chg_m

        # Loop seam metrics: f15 -> f00 vs mean internal adjacent step (f0->f1 .. f14->f15)
        steps_l1 = [float(np.abs(frs[i + 1].astype(np.int16) - frs[i].astype(np.int16)).mean()) for i in range(15)]
        seam_l1 = float(np.abs(frs[0].astype(np.int16) - frs[15].astype(np.int16)).mean())
        steps_px = [int(np.any(frs[i + 1] != frs[i], axis=-1).sum()) for i in range(15)]
        seam_px = int(np.any(frs[0] != frs[15], axis=-1).sum())

        # Unique colors across entire 16-frame sequence
        all_rgb = np.concatenate([f[..., :3].reshape(-1, 3) for f in frs], axis=0)
        uniq_rgb = int(np.unique(all_rgb, axis=0).shape[0])
        per_frame_rgb = [int(np.unique(f[..., :3].reshape(-1, 3), axis=0).shape[0]) for f in frs]

        # Frame-to-frame motion continuity (std/mean coefficient of variation of per-step changed px)
        mean_step_px = float(np.mean(steps_px))
        std_step_px = float(np.std(steps_px))

        # Static backdrop stability check: upper sky y=0..22 should remain 100% calm (0 changing px)
        upper_sky_chg = int((chg_m[0:22, :] > 0).sum())

        # Exact lantern pillar occlusion check (pillar interior x=50..63, y=36..82)
        pillar_chg = int((chg_m[36:82, 50:63] > 0).sum())

        arm_metrics[arm_id] = {
            "label": labels[arm_id],
            "canvas": [192, 128],
            "frames": 16,
            "duration_ms": 125,
            "loop": True,
            "unique_rgb_colors_sequence": uniq_rgb,
            "unique_rgb_colors_per_frame_min_max": [min(per_frame_rgb), max(per_frame_rgb)],
            "visible_premult_aba_events": t_rep["screen_space_aba"]["visible_combined"]["event_occurrences"],
            "visible_premult_aba_unique_coords": t_rep["screen_space_aba"]["visible_combined"]["unique_coords"],
            "visible_churn_mean_step_px": round(mean_step_px, 2),
            "visible_churn_std_step_px": round(std_step_px, 2),
            "visible_churn_cv": round(std_step_px / max(1.0, mean_step_px), 4),
            "total_active_pixels_across_loop": int((chg_m > 0).sum()),
            "total_active_pixels_pct": round(100.0 * float((chg_m > 0).sum()) / float(192 * 128), 2),
            "per_step_changed_px_internal": steps_px,
            "seam_changed_px_f15_to_f00": seam_px,
            "seam_px_ratio_vs_mean_step": round(seam_px / max(1.0, mean_step_px), 3),
            "mean_internal_step_l1": round(float(np.mean(steps_l1)), 4),
            "seam_l1_f15_to_f00": round(seam_l1, 4),
            "seam_l1_ratio": round(seam_l1 / max(1e-6, float(np.mean(steps_l1))), 3),
            "upper_sky_calm_violations_px": upper_sky_chg,
            "stone_pillar_interior_changing_px": pillar_chg,
            "region_breakdown": _region_metrics(frs, aba_m, chg_m),
        }

    # Attach exact hashes of all preserved output packages
    hashes = {
        "arm_A_baseline_pkg": {
            "dir": str(ARM_A_PKG),
            "gif_sha256": _sha256_file(ARM_A_PKG / "lantern_pier_armA_baseline.gif"),
            "apng_sha256": _sha256_file(ARM_A_PKG / "lantern_pier_armA_baseline.apng"),
            "aseprite_sha256": _sha256_file(ARM_A_PKG / "lantern_pier_armA_baseline.aseprite"),
            "manifest_sha256": _sha256_file(ARM_A_PKG / "manifest.json"),
            "composite_frames_sha256": [_sha256_file(p) for p in a_paths],
        },
        "arm_B_upgraded_pkg": {
            "dir": str(ARM_B_PKG),
            "gif_sha256": _sha256_file(ARM_B_PKG / "lantern_pier_armB_upgraded.gif"),
            "apng_sha256": _sha256_file(ARM_B_PKG / "lantern_pier_armB_upgraded.apng"),
            "aseprite_sha256": _sha256_file(ARM_B_PKG / "lantern_pier_armB_upgraded.aseprite"),
            "manifest_sha256": _sha256_file(ARM_B_PKG / "manifest.json"),
            "composite_frames_sha256": [_sha256_file(p) for p in b_paths],
        },
        "arm_C_pixelcore_pkg": {
            "dir": str(ARM_C_PKG),
            "pixelcore_repo": "https://github.com/xikhar/pixelcore",
            "pixelcore_version": "0.2.0",
            "pixelcore_commit": "d6ed15e496217985402e6ef0f6c37bb6d35d7b42",
            "main_js_sha256": _sha256_file(ARM_C_PKG / "main.js"),
            "gif_sha256": _sha256_file(ARM_C_PKG / "lantern_pier_armC_pixelcore.gif"),
            "apng_sha256": _sha256_file(ARM_C_PKG / "lantern_pier_armC_pixelcore.apng"),
            "composite_frames_sha256": [_sha256_file(p) for p in c_paths],
            "pixelcore_record_meta": c_record_meta,
        },
    }

    # 3. Generate ALL 8 C1.3 comparison artifacts!
    # (3.1) Native 1x animated side-by-side comparison (Arm A | Arm B | Arm C) @ 125ms
    pad = 8
    hdr = 22
    sbs_w = 192 * 3 + pad * 4
    sbs_h = 128 + hdr + pad * 2
    sbs_frames: List[np.ndarray] = []
    for fi in range(16):
        im = Image.new("RGBA", (sbs_w, sbs_h), (15, 18, 24, 255))
        dr = ImageDraw.Draw(im)
        for idx, (aid, short_lbl, col) in enumerate((
            ("arm_A", f"Arm A: Baseline (f{fi:02d})", (255, 165, 150, 255)),
            ("arm_B", f"Arm B: Rev 1.4.2 (f{fi:02d})", (150, 245, 180, 255)),
            ("arm_C", f"Arm C: Pixelcore (f{fi:02d})", (150, 205, 255, 255)),
        )):
            x0 = pad + idx * (192 + pad)
            dr.text((x0, 4), short_lbl, fill=col)
            im.paste(Image.fromarray(frames_by_arm[aid][fi], mode="RGBA"), (x0, hdr))
        sbs_frames.append(np.asarray(im, dtype=np.uint8))
    _save_gif_apng(sbs_frames, PLATES_DIR / "native_1x_side_by_side_A_B_C.gif", PLATES_DIR / "native_1x_side_by_side_A_B_C.apng", 125)
    Image.fromarray(sbs_frames[4], mode="RGBA").save(PLATES_DIR / "native_1x_side_by_side_f04.png")

    # (3.2) Side-by-side contact sheets at matching frame indices (f00, f03, f06, f09, f12, f15) at 1x & 2x
    sample_idx = [0, 3, 6, 9, 12, 15]
    for sc in (1, 2):
        cw, ch = 192 * sc, 128 * sc
        sh_w = len(sample_idx) * (cw + pad) + pad + 110
        sh_h = 3 * (ch + hdr + pad) + pad
        cs = Image.new("RGBA", (sh_w, sh_h), (15, 18, 24, 255))
        dr = ImageDraw.Draw(cs)
        for row, (aid, rlbl, rcol) in enumerate((
            ("arm_A", "Arm A\nBaseline", (255, 165, 150, 255)),
            ("arm_B", "Arm B\nRev 1.4.2", (150, 245, 180, 255)),
            ("arm_C", "Arm C\nPixelcore\n0.2.0", (150, 205, 255, 255)),
        )):
            y0 = pad + row * (ch + hdr + pad)
            dr.text((8, y0 + hdr + 12), rlbl, fill=rcol)
            for col_i, fi in enumerate(sample_idx):
                x0 = 110 + pad + col_i * (cw + pad)
                if row == 0:
                    dr.text((x0, 4), f"Frame {fi:02d} (t={fi*125}ms)", fill=(220, 226, 236, 255))
                tile = Image.fromarray(frames_by_arm[aid][fi], mode="RGBA")
                if sc > 1:
                    tile = tile.resize((cw, ch), Image.NEAREST)
                cs.paste(tile, (x0, y0 + hdr))
        cs.save(PLATES_DIR / f"contact_sheet_A_B_C_{sc}x.png")

    # (3.3) Enlarged 3x focal crops for key motion regions (f04 & f08)
    crop_defs = [
        ("Lantern & Stone Pillar Occlusion (f04)", (36, 18, 82, 90), 4),
        ("Banner Cloth & Pier Shadow (f04)", (86, 32, 132, 92), 4),
        ("Shoreline Reeds Wind Sway (f06)", (134, 52, 190, 94), 6),
        ("Harbor Water Reflections (f06)", (34, 84, 136, 126), 6),
    ]
    sc_c = 3
    max_cw = max((b[2] - b[0]) * sc_c for _, b, _ in crop_defs)
    total_h = sum((b[3] - b[1]) * sc_c + 34 for _, b, _ in crop_defs) + 20
    fc = Image.new("RGBA", (max_cw * 3 + pad * 4, total_h), (15, 18, 24, 255))
    dr_fc = ImageDraw.Draw(fc)
    y_cur = 8
    for title, (x0, y0, x1, y1), fi in crop_defs:
        dr_fc.text((pad, y_cur), title, fill=(240, 242, 248, 255))
        y_cur += 16
        cw_i, ch_i = (x1 - x0) * sc_c, (y1 - y0) * sc_c
        for idx, (aid, sl, col) in enumerate((
            ("arm_A", "Arm A", (255, 165, 150, 255)),
            ("arm_B", "Arm B", (150, 245, 180, 255)),
            ("arm_C", "Arm C", (150, 205, 255, 255)),
        )):
            px = pad + idx * (max_cw + pad)
            dr_fc.text((px, y_cur), sl, fill=col)
            sub = Image.fromarray(frames_by_arm[aid][fi][y0:y1, x0:x1], mode="RGBA").resize((cw_i, ch_i), Image.NEAREST)
            fc.paste(sub, (px, y_cur + 14))
        y_cur += ch_i + 22
    fc.save(PLATES_DIR / "focal_crops_3x.png")

    # (3.4) Loop-boundary comparison (f15, f00, and seam delta heatmap at 2x)
    sc_l = 2
    lw_l, lh_l = 192 * sc_l, 128 * sc_l
    lb = Image.new("RGBA", (lw_l * 3 + pad * 4 + 100, lh_l * 3 + hdr * 3 + pad * 4), (15, 18, 24, 255))
    dr_lb = ImageDraw.Draw(lb)
    for r_i, (aid, rlbl, rcol) in enumerate((
        ("arm_A", "Arm A\nBaseline", (255, 165, 150, 255)),
        ("arm_B", "Arm B\nRev 1.4.2", (150, 245, 180, 255)),
        ("arm_C", "Arm C\nPixelcore", (150, 205, 255, 255)),
    )):
        y0 = pad + r_i * (lh_l + hdr + pad)
        frs = frames_by_arm[aid]
        seam_d = np.abs(frs[0].astype(np.int16) - frs[15].astype(np.int16)).max(axis=-1)
        seam_rgb = _colorize_heatmap(seam_d, max(1, int(seam_d.max())), mode="hot")
        dr_lb.text((8, y0 + hdr + 12), rlbl, fill=rcol)
        m = arm_metrics[aid]
        panels = [
            (f"f15 (last frame, t=1875ms)", Image.fromarray(frs[15], mode="RGBA").resize((lw_l, lh_l), Image.NEAREST)),
            (f"f00 (loop wrap, t=0ms)", Image.fromarray(frs[0], mode="RGBA").resize((lw_l, lh_l), Image.NEAREST)),
            (f"f15->f00 delta: {m['seam_changed_px_f15_to_f00']}px (ratio {m['seam_px_ratio_vs_mean_step']}x)",
             Image.fromarray(seam_rgb, mode="RGB").resize((lw_l, lh_l), Image.NEAREST)),
        ]
        for c_i, (plbl, pim) in enumerate(panels):
            x0 = 100 + pad + c_i * (lw_l + pad)
            dr_lb.text((x0, y0 + 2), plbl, fill=(220, 226, 236, 255))
            lb.paste(pim, (x0, y0 + hdr))
    lb.save(PLATES_DIR / "loop_boundary_f15_to_f00_2x.png")

    # (3.5) Motion energy, Visible A-B-A flicker, & Structural Stability heatmaps (2x)
    mh = Image.new("RGBA", (lw_l * 3 + pad * 4 + 120, lh_l * 3 + hdr * 3 + pad * 4), (15, 18, 24, 255))
    dr_mh = ImageDraw.Draw(mh)
    for r_i, (aid, rlbl, rcol) in enumerate((
        ("arm_A", "Arm A\nBaseline", (255, 165, 150, 255)),
        ("arm_B", "Arm B\nRev 1.4.2", (150, 245, 180, 255)),
        ("arm_C", "Arm C\nPixelcore", (150, 205, 255, 255)),
    )):
        y0 = pad + r_i * (lh_l + hdr + pad)
        m = arm_metrics[aid]
        dr_mh.text((8, y0 + hdr + 12), rlbl, fill=rcol)
        # Panel 0: Motion energy (per-pixel change count across 16 frames)
        me_rgb = _colorize_heatmap(chg_maps[aid], 16, mode="cool")
        # Panel 1: Visible premultiplied A-B-A flicker count
        aba_rgb = _colorize_heatmap(aba_maps[aid], 12, mode="hot")
        # Panel 2: Silhouette / structural stability overlay (dim f00 + green moving + red A-B-A flicker)
        base_f0 = (frames_by_arm[aid][0][..., :3].astype(np.float32) * 0.45).astype(np.uint8)
        stab = base_f0.copy()
        only_smooth = (chg_maps[aid] > 0) & (aba_maps[aid] == 0)
        has_aba = aba_maps[aid] > 0
        stab[only_smooth] = np.clip(stab[only_smooth].astype(np.int32) + np.array([0, 115, 70]), 0, 255).astype(np.uint8)
        stab[has_aba] = (255, 45, 120)
        panels = [
            (f"Motion Energy ({m['total_active_pixels_pct']}% active)", Image.fromarray(me_rgb).resize((lw_l, lh_l), Image.NEAREST)),
            (f"Visible A-B-A ({m['visible_premult_aba_events']} ev / {m['visible_premult_aba_unique_coords']} px)", Image.fromarray(aba_rgb).resize((lw_l, lh_l), Image.NEAREST)),
            ("Green=Smooth Motion | Pink=A-B-A Flicker", Image.fromarray(stab).resize((lw_l, lh_l), Image.NEAREST)),
        ]
        for c_i, (plbl, pim) in enumerate(panels):
            x0 = 120 + pad + c_i * (lw_l + pad)
            dr_mh.text((x0, y0 + 2), plbl, fill=(220, 226, 236, 255))
            mh.paste(pim, (x0, y0 + hdr))
    mh.save(PLATES_DIR / "motion_energy_and_aba_heatmaps_2x.png")

    # (3.6) Interactive Native-Speed 3-Way Comparison HTML Player (100% offline, synced 125ms playback)
    frames_b64 = {aid: [_png_b64(f) for f in frs] for aid, frs in frames_by_arm.items()}
    viewer_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Lantern Pier — 3-Way Native-Speed Benchmark (Arm A vs Arm B vs Arm C)</title>
<style>
body {{ margin:0; padding:20px; background:#0f1218; color:#e6ecf5; font-family:system-ui,-apple-system,sans-serif; }}
h1 {{ margin:0 0 6px; font-size:20px; }}
.sub {{ color:#9aa8bd; font-size:13px; margin-bottom:16px; }}
.bar {{ display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin-bottom:16px; padding:10px 14px; background:#171c26; border:1px solid #2a3344; border-radius:8px; }}
button {{ background:#263145; color:#eef3fa; border:1px solid #3c4d6b; border-radius:6px; padding:6px 12px; cursor:pointer; font-size:13px; }}
button.active {{ background:#2d6a4f; border-color:#52b788; }}
.grid {{ display:flex; gap:16px; flex-wrap:wrap; align-items:flex-start; }}
.card {{ background:#171c26; border:1px solid #2a3344; border-radius:8px; padding:12px; }}
.card h2 {{ margin:0 0 8px; font-size:14px; }}
.a h2 {{ color:#ffaba0; }} .b h2 {{ color:#95f5b4; }} .c h2 {{ color:#96cdff; }}
canvas {{ image-rendering:pixelated; image-rendering:crisp-edges; display:block; background:#090c11; border:1px solid #2f3b52; }}
.meta {{ margin-top:8px; font-size:12px; color:#9fb0c7; line-height:1.45; max-width:390px; }}
table {{ border-collapse:collapse; margin-top:20px; width:100%; max-width:1100px; font-size:12.5px; }}
th, td {{ border:1px solid #2a3344; padding:6px 10px; text-align:left; }}
th {{ background:#1a2230; color:#c8d6ea; }}
</style></head><body>
<h1>Lantern Pier Held-Out Benchmark — 3-Way Native-Speed Comparison (192×128, 16F @ 125 ms)</h1>
<div class="sub">Direct Pixelsmith A/B comparison + Adapted Equivalent Pixelcore v0.2.0 (commit d6ed15e49621) WebGL2 comparison. Evaluate at <strong>Native 1×</strong> first.</div>
<div class="bar">
  <button id="playBtn" class="active">Pause</button>
  <button id="prevBtn">◀ Prev</button>
  <button id="nextBtn">Next ▶</button>
  <button id="seamBtn">Step Loop Seam (f15 ↔ f00)</button>
  <span>Scale:</span>
  <button class="sc active" data-s="1">Native 1×</button>
  <button class="sc" data-s="2">2×</button>
  <button class="sc" data-s="3">3×</button>
  <span id="frameLbl" style="margin-left:auto;font-family:monospace">Frame 00 / 15 (t = 0 ms)</span>
</div>
<div class="grid">
  <div class="card a"><h2>Arm A — Pixelsmith Baseline (Frozen)</h2><canvas id="cA" width="192" height="128"></canvas>
    <div class="meta">Legacy .pgrid scene: screen-dither mist, unoccluded lantern beam, unbacked banner, flat harbor water.</div></div>
  <div class="card b"><h2>Arm B — Pixelsmith Rev 1.4.2 (Upgraded)</h2><canvas id="cB" width="192" height="128"></canvas>
    <div class="meta">Shared spatial wind + RK4 springs, plane-anchored Bayer-8 mist, occluded lantern beam, backed banner + dynamic cast shadow, planar harbor reflection.</div></div>
  <div class="card c"><h2>Arm C — Pixelcore v0.2.0 (Adapted WebGL2)</h2><canvas id="cC" width="192" height="128"></canvas>
    <div class="meta">Procedural WebGL2 deferred 2D light (warm lantern + moonlit key), cylindrical stone courses, WaveCloth banner, CreateBlades reeds, RowDrift mist, live CreateReflection water.</div></div>
</div>
<table>
  <tr><th>Metric (Unified 192×128, 16F @ 125ms)</th><th>Arm A (Baseline)</th><th>Arm B (Rev 1.4.2)</th><th>Arm C (Pixelcore 0.2.0)</th></tr>
  <tr><td>Visible Premultiplied A-B-A Events</td><td>{arm_metrics['arm_A']['visible_premult_aba_events']}</td><td>{arm_metrics['arm_B']['visible_premult_aba_events']}</td><td>{arm_metrics['arm_C']['visible_premult_aba_events']}</td></tr>
  <tr><td>Visible A-B-A Unique Coords</td><td>{arm_metrics['arm_A']['visible_premult_aba_unique_coords']}</td><td>{arm_metrics['arm_B']['visible_premult_aba_unique_coords']}</td><td>{arm_metrics['arm_C']['visible_premult_aba_unique_coords']}</td></tr>
  <tr><td>Mean Changed px / Step (Internal)</td><td>{arm_metrics['arm_A']['visible_churn_mean_step_px']}</td><td>{arm_metrics['arm_B']['visible_churn_mean_step_px']}</td><td>{arm_metrics['arm_C']['visible_churn_mean_step_px']}</td></tr>
  <tr><td>Loop Seam f15→f00 Changed px (Ratio)</td><td>{arm_metrics['arm_A']['seam_changed_px_f15_to_f00']} ({arm_metrics['arm_A']['seam_px_ratio_vs_mean_step']}×)</td><td>{arm_metrics['arm_B']['seam_changed_px_f15_to_f00']} ({arm_metrics['arm_B']['seam_px_ratio_vs_mean_step']}×)</td><td>{arm_metrics['arm_C']['seam_changed_px_f15_to_f00']} ({arm_metrics['arm_C']['seam_px_ratio_vs_mean_step']}×)</td></tr>
  <tr><td>Active Motion Area (% of 24,576 px)</td><td>{arm_metrics['arm_A']['total_active_pixels_pct']}%</td><td>{arm_metrics['arm_B']['total_active_pixels_pct']}%</td><td>{arm_metrics['arm_C']['total_active_pixels_pct']}%</td></tr>
  <tr><td>Unique RGB Colors (Sequence)</td><td>{arm_metrics['arm_A']['unique_rgb_colors_sequence']}</td><td>{arm_metrics['arm_B']['unique_rgb_colors_sequence']}</td><td>{arm_metrics['arm_C']['unique_rgb_colors_sequence']}</td></tr>
  <tr><td>Upper Sky Calm Violations (y=0..21)</td><td>{arm_metrics['arm_A']['upper_sky_calm_violations_px']} px</td><td>{arm_metrics['arm_B']['upper_sky_calm_violations_px']} px</td><td>{arm_metrics['arm_C']['upper_sky_calm_violations_px']} px</td></tr>
</table>
<script>
const FRAMES = {json.dumps(frames_b64)};
const imgs = {{ arm_A: [], arm_B: [], arm_C: [] }};
let loaded = 0, total = 48, fi = 0, playing = true, scale = 1, timer = null, seamToggle = false;
const canvases = {{ arm_A: document.getElementById('cA'), arm_B: document.getElementById('cB'), arm_C: document.getElementById('cC') }};
for (const k of Object.keys(FRAMES)) {{
  FRAMES[k].forEach((src, i) => {{
    const im = new Image(); im.onload = () => {{ if (++loaded === total) draw(); }}; im.src = src; imgs[k][i] = im;
  }});
}}
function applyScale() {{
  for (const c of Object.values(canvases)) {{ c.style.width = (192 * scale) + 'px'; c.style.height = (128 * scale) + 'px'; }}
}}
function draw() {{
  for (const [k, c] of Object.entries(canvases)) {{
    const ctx = c.getContext('2d'); ctx.imageSmoothingEnabled = false; ctx.clearRect(0, 0, 192, 128);
    if (imgs[k][fi]) ctx.drawImage(imgs[k][fi], 0, 0);
  }}
  document.getElementById('frameLbl').textContent = `Frame ${{String(fi).padStart(2,'0')}} / 15 (t = ${{fi*125}} ms)`;
}}
function startLoop() {{ if (timer) clearInterval(timer); timer = setInterval(() => {{ if (playing) {{ fi = (fi + 1) % 16; draw(); }} }}, 125); }}
document.getElementById('playBtn').onclick = (e) => {{ playing = !playing; e.target.textContent = playing ? 'Pause' : 'Play'; e.target.classList.toggle('active', playing); }};
document.getElementById('prevBtn').onclick = () => {{ playing = false; document.getElementById('playBtn').textContent = 'Play'; fi = (fi + 15) % 16; draw(); }};
document.getElementById('nextBtn').onclick = () => {{ playing = false; document.getElementById('playBtn').textContent = 'Play'; fi = (fi + 1) % 16; draw(); }};
document.getElementById('seamBtn').onclick = () => {{ playing = false; document.getElementById('playBtn').textContent = 'Play'; seamToggle = !seamToggle; fi = seamToggle ? 15 : 0; draw(); }};
document.querySelectorAll('.sc').forEach(b => b.onclick = () => {{
  scale = parseInt(b.dataset.s, 10);
  document.querySelectorAll('.sc').forEach(x => x.classList.toggle('active', x === b));
  applyScale();
}});
applyScale(); startLoop();
</script></body></html>"""
    (OUT_ROOT / "comparison_viewer.html").write_text(viewer_html, encoding="utf-8")

    # 4. Save machine-readable JSON reports
    full_report = {
        "benchmark_scene": "lantern_pier",
        "comparison_classification": {
            "arm_A_vs_arm_B": "DIRECT_COMPARISON (identical .pgrid source artwork, 192x128, 16F @ 125ms, loop=true)",
            "arm_C_pixelcore": "ADAPTED_EQUIVALENT_COMPARISON (Pixelcore v0.2.0 forbids pre-drawn sprite sheets; built procedurally with Pixelcore WebGL2 engine matching exact 192x128 canvas, 16F @ 125ms, 2.0s seamless loop, layout, palette ramps, and lighting/motion brief)",
        },
        "arms": arm_metrics,
        "hashes": hashes,
        "artifacts": {
            "viewer_html": str(OUT_ROOT / "comparison_viewer.html"),
            "native_1x_gif": str(PLATES_DIR / "native_1x_side_by_side_A_B_C.gif"),
            "native_1x_apng": str(PLATES_DIR / "native_1x_side_by_side_A_B_C.apng"),
            "contact_sheet_1x": str(PLATES_DIR / "contact_sheet_A_B_C_1x.png"),
            "contact_sheet_2x": str(PLATES_DIR / "contact_sheet_A_B_C_2x.png"),
            "focal_crops_3x": str(PLATES_DIR / "focal_crops_3x.png"),
            "loop_boundary_2x": str(PLATES_DIR / "loop_boundary_f15_to_f00_2x.png"),
            "motion_energy_aba_2x": str(PLATES_DIR / "motion_energy_and_aba_heatmaps_2x.png"),
        },
    }
    (OUT_ROOT / "benchmark_3way_metrics.json").write_text(json.dumps(full_report, indent=2), encoding="utf-8")
    (OUT_ROOT / "package_hashes.json").write_text(json.dumps(hashes, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": "OK",
        "arm_A": {k: arm_metrics["arm_A"][k] for k in ("visible_premult_aba_events", "visible_premult_aba_unique_coords", "visible_churn_mean_step_px", "seam_changed_px_f15_to_f00", "seam_px_ratio_vs_mean_step", "total_active_pixels_pct", "unique_rgb_colors_sequence")},
        "arm_B": {k: arm_metrics["arm_B"][k] for k in ("visible_premult_aba_events", "visible_premult_aba_unique_coords", "visible_churn_mean_step_px", "seam_changed_px_f15_to_f00", "seam_px_ratio_vs_mean_step", "total_active_pixels_pct", "unique_rgb_colors_sequence")},
        "arm_C": {k: arm_metrics["arm_C"][k] for k in ("visible_premult_aba_events", "visible_premult_aba_unique_coords", "visible_churn_mean_step_px", "seam_changed_px_f15_to_f00", "seam_px_ratio_vs_mean_step", "total_active_pixels_pct", "unique_rgb_colors_sequence")},
    }, indent=2))


if __name__ == "__main__":
    main()
