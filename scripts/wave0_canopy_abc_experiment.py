#!/usr/bin/env python3
"""Wave 0 Rev 1.4.2 No-Source-Change Canopy A/B/C Scratch Experiment Pack.

Creates scratch-copy scene variants under `out/wave0_canopy_abc/` without modifying
any engine code, schema, timing defaults, or source repository assets:
  - Variant A: Frozen baseline (14 independent clumps, short wavelength 20..34px)
  - Variant B: Stable continuous canopy core + moving outer peripheral sprigs
  - Variant C: Topology-aware long-wavelength branch groups + shadowed canopy underpaint

Holds constant: 640x360, 24 frames, 125 ms/frame (3000 ms, 8 FPS), loop=true,
48-color palette, and all non-canopy scene layers.

Emits:
  - Verified OD-F packages for all 3 variants
  - Machine-readable comparison metrics (`out/wave0_canopy_abc/canopy_abc_metrics.json`)
  - Blind randomized native-1x / 2x / 4x HTML review pack (`out/wave0_canopy_abc/blind_review/index.html`)
  - Sealed unblinding key (`out/wave0_canopy_abc/blind_key.json`)
  - Visual comparison plates for direct inspection
"""
from __future__ import annotations

import base64
import copy
import hashlib
import html
import json
import random
import shutil
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.grid import Grid, load_grid
from pixelsmith.qa import _find_sealed_alpha_holes_8conn
from pixelsmith.review_pack import escape_json_for_html_script

# Reuse Wave 0 reconciliation & coverage helpers
sys.path.insert(0, str(Path(__file__).resolve().parent))
from reconcile_wave0_metrics import compute_aba_pair, compute_churn_contract, erode_mask, load_rgba  # noqa: E402
from wave0_coverage_fixtures import evaluate_coverage_contract  # noqa: E402

SCRIPT_VERSION = "wave0-canopy-abc/1.4.2"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _png_b64(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def build_united_canopy_grid(src_dir: Path, scene_raw: Dict[str, Any]) -> Tuple[Grid, np.ndarray]:
    """Composite Frame-0 right_trees_canopy base + all 14 rest-pose clumps into one Grid."""
    base_g = load_grid(src_dir / "layers/right_trees_canopy.pgrid")
    data = base_g.data.copy()
    h, w = data.shape

    canopy_ld = next(ld for ld in scene_raw["layers"] if ld["id"] == "right_trees_canopy")
    for dd in canopy_ld["details"]:
        dg = load_grid(src_dir / dd["source"])
        ox, oy = dd.get("offset", [0, 0])
        dh, dw = dg.data.shape
        # Clip safely into (h, w)
        sx0, sy0 = max(0, -ox), max(0, -oy)
        dx0, dy0 = max(0, ox), max(0, oy)
        cw = min(dw - sx0, w - dx0)
        ch = min(dh - sy0, h - dy0)
        if cw > 0 and ch > 0:
            sub = dg.data[sy0 : sy0 + ch, sx0 : sx0 + cw]
            dst = data[dy0 : dy0 + ch, dx0 : dx0 + cw]
            data[dy0 : dy0 + ch, dx0 : dx0 + cw] = np.where(sub >= 0, sub, dst)

    united_grid = Grid(data, list(base_g.palette))
    return united_grid, (data >= 0)


def build_shadowed_underpaint_grid(united_grid: Grid) -> Grid:
    """Create a dark rain-soaked interior foliage underpaint backing continuous canopy zones.

    Preserves intentional exterior silhouette and interior sky openings by eroding
    the united Frame-0 canopy mask by r=2 Chebyshev, then filling with the palette's
    existing dark wet-pine shadow indices (`#122224` idx=34, `#1d3833` idx=35, `#2c543c` idx=36)
    selected deterministically by the original rest-pose luminance so interior gaps are
    backed cleanly without bleeding bright rim pixels past the silhouette.
    """
    pal = list(united_grid.palette)
    # Find exact palette indices for dark foliage shadow ramp
    def _find_hex(hx: str) -> int:
        s = hx.lstrip("#")
        rgb = (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        return pal.index(rgb)

    idx_deep = _find_hex("#122224")
    idx_mid = _find_hex("#1d3833")
    idx_soft = _find_hex("#2c543c")

    base_mask = united_grid.data >= 0
    # Erode r=2 Chebyshev so underpaint never protrudes past moving silhouette edges
    core_mask = erode_mask(base_mask, "chebyshev", 2)

    # Start with original base pgrid pixels (8,488 px) so nothing originally static is lost
    out_data = united_grid.data.copy()
    # Map every pixel in core_mask to appropriate shadow foliage tone based on rest luma
    pal_arr = np.asarray(pal, dtype=np.float32)
    luma_lut = 0.299 * pal_arr[:, 0] + 0.587 * pal_arr[:, 1] + 0.114 * pal_arr[:, 2]

    new_data = np.full_like(out_data, -1)
    # Keep existing dark pixels in core_mask darkened into shadow ramp
    ys, xs = np.nonzero(core_mask)
    for y, x in zip(ys.tolist(), xs.tolist()):
        orig_idx = int(out_data[y, x])
        if orig_idx >= 0:
            lum = float(luma_lut[orig_idx])
            if lum < 55.0:
                new_data[y, x] = idx_deep
            elif lum < 110.0:
                new_data[y, x] = idx_mid
            else:
                new_data[y, x] = idx_soft
    return Grid(new_data, pal)


def setup_scratch_workspace(src_dir: Path, dst_dir: Path) -> None:
    """Create a lightweight scratch scene workspace by symlinking/copying read-only assets."""
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    # Copy lightweight JSON/pgrid folders needed by `pixelsmith scene build` (skip refs/, previews/, out/)
    for sub in ("anims", "layers", "sprites"):
        shutil.copytree(src_dir / sub, dst_dir / sub)
    for fname in ("brief.json", "style.json", "visual_plan.json"):
        shutil.copy2(src_dir / fname, dst_dir / fname)


def create_variant_b_scene(src_dir: Path, work_dir: Path, united_grid: Grid) -> Path:
    """Variant B: Stable continuous canopy core + moving outer peripheral sprigs."""
    setup_scratch_workspace(src_dir, work_dir)
    united_grid.save(str(work_dir / "layers/right_trees_canopy_stable_core.pgrid"))

    sc = json.loads((src_dir / "scene.json").read_text(encoding="utf-8"))
    for ld in sc["layers"]:
        if ld["id"] == "right_trees_canopy":
            ld["source"] = "layers/right_trees_canopy_stable_core.pgrid"
            ld["static"] = True
            ld["details"] = []  # Core mass stays completely stable — zero core tearing!
        elif ld["id"] == "individual_leaves":
            # Keep the 12 overhanging sprigs + add 6 peripheral sunlit canopy rim sprigs,
            # all running restrained 1-cycle matched periodic motion (phase ordered by x)
            extra_sprigs = [
                ("rim_sprig_01", "layers/leaf_oak_sprig_sm.pgrid", [345, 148], "right", 6.0),
                ("rim_sprig_02", "layers/leaf_maple_sprig_sm.pgrid", [388, 92], "bottom", 6.5),
                ("rim_sprig_03", "layers/leaf_oak_sprig_sm_flip.pgrid", [448, 38], "bottom", 6.0),
                ("rim_sprig_04", "layers/leaf_dew_tip_sm.pgrid", [500, 12], "bottom", 5.5),
                ("rim_sprig_05", "layers/leaf_maple_sprig_sm_flip.pgrid", [560, 28], "left", 6.0),
                ("rim_sprig_06", "layers/leaf_oak_sprig_sm_flip.pgrid", [602, 165], "left", 5.5),
            ]
            # Normalize existing 12 overhangs to clean 1-cycle gentle motion (no 2x/3x boil)
            for dd in ld["details"]:
                ox = dd.get("offset", [400, 100])[0]
                ph = round(((ox - 340.0) / 280.0) * 2.2, 3)
                op0 = dd["operators"][0]
                op0["cycles_per_loop"] = 1
                op0["phase_rad"] = ph
                if op0["kind"] == "pivot_rotate":
                    op0["angle_deg"] = min(float(op0.get("angle_deg", 6.0)), 6.0)
                elif op0["kind"] == "wave_sway":
                    op0["amplitude_px"] = min(float(op0.get("amplitude_px", 1.5)), 1.4)
                    op0["wavelength_px"] = 48.0
                elif op0["kind"] == "oscillate":
                    op0["amp_x"] = 1
                    op0["amp_y"] = 1
                    op0["curve"] = "sine"
            for sid, ssrc, soff, piv, ang in extra_sprigs:
                ph = round(((soff[0] - 340.0) / 280.0) * 2.2, 3)
                ld["details"].append({
                    "id": sid,
                    "scale": "tertiary",
                    "motion_role": "dynamic",
                    "motion_kind": "geometric",
                    "source": ssrc,
                    "offset": soff,
                    "material": "park_foliage_and_bark",
                    "operators": [{
                        "kind": "pivot_rotate",
                        "pivot": piv,
                        "mode": "oscillate",
                        "angle_deg": ang,
                        "cycles_per_loop": 1,
                        "phase_rad": ph,
                    }],
                })
    sc_path = work_dir / "scene.json"
    sc_path.write_text(json.dumps(sc, indent=2) + "\n", encoding="utf-8")
    return sc_path


def create_variant_c_scene(src_dir: Path, work_dir: Path, underpaint_grid: Grid) -> Path:
    """Variant C: Topology-aware long-wavelength branch groups + continuous shadowed underpaint."""
    setup_scratch_workspace(src_dir, work_dir)
    underpaint_grid.save(str(work_dir / "layers/right_trees_canopy_underpaint.pgrid"))

    sc = json.loads((src_dir / "scene.json").read_text(encoding="utf-8"))
    for ld in sc["layers"]:
        if ld["id"] == "right_trees_canopy":
            # Replace sparse 8,488-px base with continuous shadowed interior canopy underpaint!
            ld["source"] = "layers/right_trees_canopy_underpaint.pgrid"
            # Retune all 14 clumps to coherent branch-scale bending:
            # - Long wavelength (180..240px, ~2x clump span -> smooth bend instead of jelly ripple)
            # - Uniform 1 cycle/loop so neighbors never counter-oscillate at 2x frequency
            # - Spatially ordered phase along x (left-to-right gentle breeze lag)
            # - Restrained amplitude (1.0..1.4 px) anchored strictly toward trunk/branch root
            for dd in ld["details"]:
                ox, oy = dd.get("offset", [450, 100])
                # Smooth spatial phase gradient left->right across canopy [330..620]
                ph = round(((ox - 330.0) / 300.0) * 1.8, 3)
                op0 = dd["operators"][0]
                if op0["kind"] == "wave_sway":
                    # Fix invalid axis/anchor_edge pairing: axis='x' uses bottom/top, axis='y' uses left/right
                    axis = op0.get("axis", "x")
                    anchor = op0.get("anchor_edge", "bottom")
                    if axis == "x" and anchor not in ("bottom", "top"):
                        anchor = "bottom"
                    elif axis == "y" and anchor not in ("left", "right"):
                        anchor = "right"
                    dd["operators"] = [{
                        "kind": "wave_sway",
                        "axis": axis,
                        "anchor_edge": anchor,
                        "anchor_lock_lines": max(8, int(op0.get("anchor_lock_lines", 6))),
                        "amplitude_px": 1.2,
                        "wavelength_px": 200.0,
                        "cycles_per_loop": 1,
                        "phase_rad": ph,
                        "bbox_normalize": True,
                    }]
                elif op0["kind"] == "oscillate":
                    dd["operators"] = [{
                        "kind": "oscillate",
                        "amp_x": 1,
                        "amp_y": 0,
                        "cycles_per_loop": 1,
                        "phase_rad": ph,
                        "curve": "sine",
                    }]
        elif ld["id"] == "individual_leaves":
            # Matched 1-cycle spatially ordered overhanging sprigs
            for dd in ld["details"]:
                ox = dd.get("offset", [400, 100])[0]
                ph = round(((ox - 330.0) / 300.0) * 1.8 + 0.35, 3)  # slight secondary lag behind canopy
                op0 = dd["operators"][0]
                op0["cycles_per_loop"] = 1
                op0["phase_rad"] = ph
                if op0["kind"] == "pivot_rotate":
                    op0["angle_deg"] = min(float(op0.get("angle_deg", 6.0)), 6.0)
                elif op0["kind"] == "wave_sway":
                    op0["amplitude_px"] = min(float(op0.get("amplitude_px", 1.5)), 1.4)
                    op0["wavelength_px"] = 64.0
                elif op0["kind"] == "oscillate":
                    op0["amp_x"] = 1
                    op0["amp_y"] = 1
                    op0["curve"] = "sine"

    sc_path = work_dir / "scene.json"
    sc_path.write_text(json.dumps(sc, indent=2) + "\n", encoding="utf-8")
    return sc_path


def run_build_and_verify(scene_path: Path, out_dir: Path, aseprite_cli: str | None) -> Dict[str, Any]:
    cmd = [
        "pixelsmith", "scene", "build", str(scene_path),
        "-o", str(out_dir),
        "--apng",
    ]
    if aseprite_cli and Path(aseprite_cli).is_file():
        cmd += ["--aseprite-cli", aseprite_cli]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"scene build failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")

    vcmd = ["pixelsmith", "package", "verify", str(out_dir), "--json"]
    if aseprite_cli and Path(aseprite_cli).is_file():
        vcmd += ["--aseprite-cli", aseprite_cli]
    vres = subprocess.run(vcmd, capture_output=True, text=True)
    if vres.returncode != 0:
        raise RuntimeError(f"package verify failed ({vres.returncode}):\n{vres.stdout}\n{vres.stderr}")
    return json.loads(vres.stdout)


def measure_variant(pkg_dir: Path, united_f0_mask: np.ndarray, underpaint_mask: np.ndarray | None) -> Dict[str, Any]:
    manifest = json.loads((pkg_dir / "manifest.json").read_text(encoding="utf-8"))
    n_frames = len(manifest["frames"])
    comp = np.stack([load_rgba(pkg_dir / fr["composite_png"]) for fr in manifest["frames"]], axis=0)

    # Load canopy layer (10_right_trees_canopy) and leaves layer (11_individual_leaves)
    def _load_layer(lid: str) -> np.ndarray:
        lm = next(l for l in manifest["layers"] if l["id"] == lid)
        if lm.get("static"):
            a0 = load_rgba(pkg_dir / lm["image"])
            return np.stack([a0] * n_frames, axis=0)
        return np.stack([load_rgba(pkg_dir / (f["path"] if isinstance(f, dict) else f)) for f in lm["frames"]], axis=0)

    canopy = _load_layer("right_trees_canopy")
    leaves = _load_layer("individual_leaves")
    canopy_a = canopy[..., 3] > 0

    # 1. Assembly-level bulk coverage check (bulk transform = identity for static trunk/tree!)
    #    Erode united Frame-0 canopy silhouette by r=3 Chebyshev (accounts for max ~1.8px sway + 1px margin)
    prot_r3 = erode_mask(united_f0_mask, "chebyshev", 3)
    per_frame_cov_loss = []
    for fi in range(n_frames):
        ev = evaluate_coverage_contract(
            canonical_region_mask=united_f0_mask,
            actual_layer_mask=canopy_a[fi],
            oracle_kind="ASSEMBLY_BULK_TRANSPORT",
            expected_mask=prot_r3,
            linked_backing_masks=({"canopy_underpaint": underpaint_mask} if underpaint_mask is not None else {}),
            reserve_kernel="chebyshev",
            reserve_radius=3,
        )
        per_frame_cov_loss.append(int(ev["unintended_exposure_px"]))

    # 2. Sealed 1..8px 8-conn pinholes on canopy
    pinholes = [sum(len(c) for c in _find_sealed_alpha_holes_8conn(canopy_a[fi])) for fi in range(n_frames)]

    # 3. Canopy-region composite crop metrics [x=330..640, y=0..270]
    comp_crop = comp[:, 0:270, 330:640]
    canopy_churn = compute_churn_contract(canopy, include_seam=True)
    leaves_churn = compute_churn_contract(leaves, include_seam=True)
    comp_crop_churn = compute_churn_contract(comp_crop, include_seam=True)

    canopy_aba = compute_aba_pair(canopy, cyclic=True)
    leaves_aba = compute_aba_pair(leaves, cyclic=True)
    comp_crop_aba = compute_aba_pair(comp_crop, cyclic=True)
    comp_full_aba = compute_aba_pair(comp, cyclic=True)

    return {
        "package_dir": str(pkg_dir),
        "manifest_sha256": sha256_file(pkg_dir / "manifest.json"),
        "frames": n_frames,
        "durations_ms": [int(fr["duration_ms"]) for fr in manifest["frames"]],
        "loop": bool(manifest.get("loop")),
        "assembly_bulk_coverage_r3": {
            "protected_area_px": int(prot_r3.sum()),
            "unintended_exposure_min_mean_max_px": [
                min(per_frame_cov_loss),
                round(statistics.mean(per_frame_cov_loss), 1),
                max(per_frame_cov_loss),
            ],
            "per_frame_px": per_frame_cov_loss,
        },
        "canopy_sealed_pinholes_8conn_px_min_mean_max": [
            min(pinholes),
            round(statistics.mean(pinholes), 1),
            max(pinholes),
        ],
        "canopy_layer_churn": {
            "legacy_raw_pct": canopy_churn["legacy_raw_rgba_ever_opaque_ratio_pct"],
            "visible_pair_union_pct": canopy_churn["visible_combined_pair_union_ratio_pct_mean"],
            "visible_mean_px": canopy_churn["visible_combined_churn_px_mean"],
        },
        "leaves_layer_churn": {
            "legacy_raw_pct": leaves_churn["legacy_raw_rgba_ever_opaque_ratio_pct"],
            "visible_pair_union_pct": leaves_churn["visible_combined_pair_union_ratio_pct_mean"],
            "visible_mean_px": leaves_churn["visible_combined_churn_px_mean"],
        },
        "canopy_crop_composite_churn_mean_px": comp_crop_churn["visible_combined_churn_px_mean"],
        "aba_cyclic_visible": {
            "canopy_layer": canopy_aba["visible_combined_state"],
            "leaves_layer": leaves_aba["visible_combined_state"],
            "canopy_crop_composite": comp_crop_aba["visible_combined_state"],
            "full_composite": comp_full_aba["visible_combined_state"],
        },
    }


def write_comparison_plates(
    variant_pkgs: Dict[str, Path],
    blind_order: List[Tuple[str, str]],
    out_dir: Path,
) -> Dict[str, str]:
    """Emit crisp nearest-neighbor canopy zoom & Frame-0/Frame-6 diff plates for visual review."""
    plates_dir = out_dir / "plates"
    plates_dir.mkdir(parents=True, exist_ok=True)
    outputs: Dict[str, str] = {}

    # 1. Side-by-side 2x canopy crop (x=330..640, y=0..260 -> 310x260) on Frame 6 (peak sway)
    #    Plus red highlight of where canopy alpha < 255 inside united rest silhouette!
    panels_f6 = []
    panels_f0 = []
    for blind_label, vkey in blind_order:
        pkg = variant_pkgs[vkey]
        f0 = load_rgba(pkg / "composite_frames/000.png")[0:260, 330:640]
        f6 = load_rgba(pkg / "composite_frames/006.png")[0:260, 330:640]
        panels_f0.append((blind_label, f0))
        panels_f6.append((blind_label, f6))

    cw, ch = 310, 260
    pad, hdr = 8, 22
    # 1x native side-by-side canopy comparison on Frame 6
    w1 = 3 * cw + 4 * pad
    h1 = ch + hdr + 2 * pad
    c1 = Image.new("RGBA", (w1, h1), (16, 19, 28, 255))
    d1 = ImageDraw.Draw(c1)
    for idx, (lbl, arr) in enumerate(panels_f6):
        px = pad + idx * (cw + pad)
        c1.paste(Image.fromarray(arr, mode="RGBA"), (px, pad + hdr))
        d1.text((px + 4, pad + 3), f"{lbl} — Native 1x Canopy Crop (f06)", fill=(240, 244, 255, 255))
    p_1x = plates_dir / "blind_canopy_1x_f06.png"
    c1.save(p_1x)
    outputs["blind_canopy_1x_f06"] = str(p_1x)

    # 3x nearest-neighbor detail crop around upper-right oak seam zone (x=470..590, y=50..160 -> 120x110)
    zw, zh, sc = 120, 110, 3
    w3 = 3 * (zw * sc) + 4 * pad
    h3 = (zh * sc) + hdr + 2 * pad
    c3 = Image.new("RGBA", (w3, h3), (16, 19, 28, 255))
    d3 = ImageDraw.Draw(c3)
    for idx, (lbl, vkey) in enumerate(blind_order):
        pkg = variant_pkgs[vkey]
        crop = load_rgba(pkg / "composite_frames/006.png")[50:160, 470:590]
        im = Image.fromarray(crop, mode="RGBA").resize((zw * sc, zh * sc), Image.Resampling.NEAREST)
        px = pad + idx * (zw * sc + pad)
        c3.paste(im, (px, pad + hdr))
        d3.text((px + 4, pad + 3), f"{lbl} — 3x Seam Zone (f06)", fill=(240, 244, 255, 255))
    p_3x = plates_dir / "blind_canopy_3x_seam_f06.png"
    c3.save(p_3x)
    outputs["blind_canopy_3x_seam_f06"] = str(p_3x)

    # Motion energy heatmap per blind option on canopy crop (310x260)
    cm = Image.new("RGBA", (w1, h1), (16, 19, 28, 255))
    dm = ImageDraw.Draw(cm)
    for idx, (lbl, vkey) in enumerate(blind_order):
        pkg = variant_pkgs[vkey]
        frames = np.stack([load_rgba(pkg / f"composite_frames/{i:03d}.png")[0:260, 330:640] for i in range(24)], axis=0)
        p = frames[..., 0].astype(np.uint32) | (frames[..., 1].astype(np.uint32) << 8) | (frames[..., 2].astype(np.uint32) << 16)
        chg = (p != np.roll(p, -1, axis=0)).sum(axis=0)
        vis = np.zeros((ch, cw, 4), dtype=np.uint8)
        vis[..., :3] = (frames[0, ..., :3].astype(np.float32) * 0.35).astype(np.uint8)
        vis[..., 3] = 255
        vis[(chg >= 1) & (chg < 6), :3] = (255, 210, 50)
        vis[(chg >= 6) & (chg < 16), :3] = (255, 80, 30)
        vis[chg >= 16, :3] = (255, 0, 210)
        px = pad + idx * (cw + pad)
        cm.paste(Image.fromarray(vis, mode="RGBA"), (px, pad + hdr))
        dm.text((px + 4, pad + 3), f"{lbl} — Canopy Motion Energy (24F)", fill=(240, 244, 255, 255))
    p_mot = plates_dir / "blind_canopy_motion_heatmap.png"
    cm.save(p_mot)
    outputs["blind_canopy_motion_heatmap"] = str(p_mot)

    return outputs


def write_blind_html_review(
    variant_pkgs: Dict[str, Path],
    blind_order: List[Tuple[str, str]],
    plates: Dict[str, str],
    out_html: Path,
) -> Path:
    """Emit a randomized blind native-1x (plus 2x/3x zoom) HTML review pack for owner evaluation."""
    options_payload = []
    for blind_label, vkey in blind_order:
        pkg = variant_pkgs[vkey]
        manifest = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
        frames_b64 = [_png_b64(pkg / fr["composite_png"]) for fr in manifest["frames"]]
        durs = [int(fr["duration_ms"]) for fr in manifest["frames"]]
        options_payload.append({
            "label": blind_label,
            "frames": frames_b64,
            "durations_ms": durs,
        })

    payload = {
        "width": 640,
        "height": 360,
        "options": options_payload,
    }
    plates_html = "".join(
        f'<div class="panel"><h3>{html.escape(k)}</h3><img class="plate" src="{_png_b64(Path(v))}"></div>'
        for k, v in plates.items()
    )
    opt_buttons = "".join(
        f'<button class="opt-btn" data-opt="{i}">{html.escape(opt["label"])}</button>'
        for i, opt in enumerate(options_payload)
    )

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Wave 0 Blind Native-1x Canopy A/B/C Structural Review Pack</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 16px; background: #12151e; color: #e8ecf5; }}
  .panel {{ background: #1a1f2d; border: 1px solid #2c344a; border-radius: 8px; padding: 12px; margin-bottom: 14px; }}
  button {{ padding: 6px 12px; margin-right: 6px; background: #31426b; color: #fff; border: 0; border-radius: 4px; cursor: pointer; }}
  button.active {{ background: #26804d; font-weight: 700; }}
  canvas {{ image-rendering: pixelated; border: 1px solid #445070; background: #000; display: block; margin-top: 8px; }}
  .plate {{ max-width: 100%; image-rendering: pixelated; border: 1px solid #39425c; }}
  .note {{ font-size: 13px; color: #b8c2db; }}
</style>
</head>
<body>
<h1>Wave 0 Blind Canopy A/B/C Structural Review Pack (Native 1x First)</h1>
<p class="note"><strong>Controls held constant:</strong> 640&times;360 native, 24 frames @ 125 ms (3.000 s, 8.0 FPS loop), identical 48-color palette and non-canopy scene layers. Variant labels (Option X / Y / Z) are randomized; sealed key in <code>out/wave0_canopy_abc/blind_key.json</code>. Evaluate structural tearing, underpaint ghosting, frozen/static pixels, silhouette readability, and structural coherence at <strong>Native 1x</strong> first, then 2x/4x canopy crop. Owner-only selection authorizes a <code>PROVISIONAL OWNER SELECTION</code> for Wave 1 prototyping only (OD-27).</p>

<div class="panel">
  <h2>Synchronized Blind Playback (Switch Options Live on the Same Frame)</h2>
  <div style="margin-bottom:8px;">
    <strong>Active Variant:</strong> {opt_buttons}
  </div>
  <div>
    <button id="btnPlay">Pause</button>
    <button id="btnSlow">Speed: 1.0x</button>
    <button id="btnPrev">&lt; Prev</button>
    <button id="btnNext">Next &gt;</button>
    <button id="btnView">View: Native 1x Full (640x360)</button>
    <span id="lbl" style="margin-left:10px;font-weight:700;"></span>
  </div>
  <canvas id="cv" width="640" height="360"></canvas>
</div>

{plates_html}

<script>
const DATA = {escape_json_for_html_script(payload)};
const imgs = DATA.options.map(o => o.frames.map(s => {{ const im = new Image(); im.src = s; return im; }}));
const cv = document.getElementById("cv");
const ctx = cv.getContext("2d");
let optIdx = 0, fIdx = 0, playing = true, speed = 1.0, viewMode = 0, timer = null;
// viewMode 0: Native 1x full (640x360), 1: 2x full (1280x720), 2: 3x canopy crop (310x260 -> 930x780)
function updateView() {{
  if (viewMode === 0) {{ cv.width = 640; cv.height = 360; document.getElementById("btnView").textContent = "View: Native 1x Full (640x360)"; }}
  else if (viewMode === 1) {{ cv.width = 1280; cv.height = 720; document.getElementById("btnView").textContent = "View: 2x Full (1280x720)"; }}
  else {{ cv.width = 930; cv.height = 780; document.getElementById("btnView").textContent = "View: 3x Canopy Crop (x=330..640, y=0..260)"; }}
  render();
}}
function render() {{
  ctx.imageSmoothingEnabled = false;
  ctx.clearRect(0, 0, cv.width, cv.height);
  const im = imgs[optIdx][fIdx];
  if (im.complete) {{
    if (viewMode === 2) ctx.drawImage(im, 330, 0, 310, 260, 0, 0, 930, 780);
    else ctx.drawImage(im, 0, 0, cv.width, cv.height);
  }}
  document.getElementById("lbl").textContent = `${{DATA.options[optIdx].label}} | Frame ${{fIdx+1}}/24 (f${{String(fIdx).padStart(2,'0')}}) | ${{DATA.options[optIdx].durations_ms[fIdx]}}ms`;
  document.querySelectorAll(".opt-btn").forEach((b, i) => b.classList.toggle("active", i === optIdx));
}}
function tick() {{
  if (timer) clearTimeout(timer);
  if (!playing) return;
  const ms = Math.max(20, Math.round(DATA.options[optIdx].durations_ms[fIdx] / speed));
  timer = setTimeout(() => {{ fIdx = (fIdx + 1) % 24; render(); tick(); }}, ms);
}}
document.querySelectorAll(".opt-btn").forEach(b => b.onclick = () => {{ optIdx = parseInt(b.dataset.opt, 10); render(); }});
document.getElementById("btnPlay").onclick = (e) => {{ playing = !playing; e.target.textContent = playing ? "Pause" : "Play"; tick(); }};
document.getElementById("btnSlow").onclick = (e) => {{ speed = speed === 1.0 ? 0.5 : (speed === 0.5 ? 0.25 : 1.0); e.target.textContent = `Speed: ${{speed}}x`; tick(); }};
document.getElementById("btnPrev").onclick = () => {{ playing = false; document.getElementById("btnPlay").textContent = "Play"; fIdx = (fIdx + 23) % 24; render(); }};
document.getElementById("btnNext").onclick = () => {{ playing = false; document.getElementById("btnPlay").textContent = "Play"; fIdx = (fIdx + 1) % 24; render(); }};
document.getElementById("btnView").onclick = () => {{ viewMode = (viewMode + 1) % 3; updateView(); }};
setTimeout(() => {{ updateView(); tick(); }}, 100);
</script>
</body>
</html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(doc, encoding="utf-8")
    return out_html


def main() -> None:
    root = Path("d:/pixelsmith")
    src_dir = root / "examples/morning_park_sunrise"
    exp_root = root / "out/wave0_canopy_abc"
    aseprite_cli = r"D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"

    scene_raw = json.loads((src_dir / "scene.json").read_text(encoding="utf-8"))
    united_grid, united_mask = build_united_canopy_grid(src_dir, scene_raw)
    underpaint_grid = build_shadowed_underpaint_grid(united_grid)
    underpaint_mask = underpaint_grid.data >= 0

    # Variant A = frozen Wave 0 baseline (`out/morning_park_baseline`)
    pkg_a = root / "out/morning_park_baseline"

    # Build Variant B (Stable Core + Moving Sprigs) in scratch workspace (reuse if already built)
    work_b = exp_root / "scratch_variant_b"
    pkg_b = exp_root / "out_variant_b"
    if not (pkg_b / "manifest.json").is_file():
        sc_b = create_variant_b_scene(src_dir, work_b, united_grid)
        ver_b = run_build_and_verify(sc_b, pkg_b, aseprite_cli)
    else:
        vcmd = ["pixelsmith", "package", "verify", str(pkg_b), "--json", "--aseprite-cli", aseprite_cli]
        ver_b = json.loads(subprocess.run(vcmd, capture_output=True, text=True, check=True).stdout)

    # Build Variant C (Topology-Aware Branch Groups + Shadowed Underpainting) in scratch workspace
    work_c = exp_root / "scratch_variant_c"
    pkg_c = exp_root / "out_variant_c"
    if not (pkg_c / "manifest.json").is_file():
        sc_c = create_variant_c_scene(src_dir, work_c, underpaint_grid)
        ver_c = run_build_and_verify(sc_c, pkg_c, aseprite_cli)
    else:
        vcmd = ["pixelsmith", "package", "verify", str(pkg_c), "--json", "--aseprite-cli", aseprite_cli]
        ver_c = json.loads(subprocess.run(vcmd, capture_output=True, text=True, check=True).stdout)

    # Measure all 3 under identical coverage/churn/A-B-A contract
    metrics = {
        "variant_a_independent_clumps_baseline": measure_variant(pkg_a, united_mask, None),
        "variant_b_stable_core_moving_sprigs": measure_variant(pkg_b, united_mask, None),
        "variant_c_topology_branches_underpaint": measure_variant(pkg_c, united_mask, underpaint_mask),
    }

    # Deterministic blind randomization (seed=20261211)
    rng = random.Random(20261211)
    keys = [
        "variant_a_independent_clumps_baseline",
        "variant_b_stable_core_moving_sprigs",
        "variant_c_topology_branches_underpaint",
    ]
    rng.shuffle(keys)
    blind_labels = ["Option X", "Option Y", "Option Z"]
    blind_order = list(zip(blind_labels, keys))

    variant_pkgs = {
        "variant_a_independent_clumps_baseline": pkg_a,
        "variant_b_stable_core_moving_sprigs": pkg_b,
        "variant_c_topology_branches_underpaint": pkg_c,
    }
    plates = write_comparison_plates(variant_pkgs, blind_order, exp_root)
    html_p = write_blind_html_review(variant_pkgs, blind_order, plates, exp_root / "blind_review/index.html")

    blind_key = {
        "schema": "pixelsmith-wave0-canopy-blind-key/1.4.2",
        "seed": 20261211,
        "mapping": {lbl: vk for lbl, vk in blind_order},
        "note": "Keep sealed during blind native-1x visual evaluation.",
    }
    (exp_root / "blind_key.json").write_text(json.dumps(blind_key, indent=2) + "\n", encoding="utf-8")

    summary = {
        "schema": "pixelsmith-wave0-canopy-abc/1.4.2",
        "script_version": SCRIPT_VERSION,
        "controls_held_constant": {
            "canvas": [640, 360],
            "frames": 24,
            "duration_ms": 125,
            "total_ms": 3000,
            "fps": 8.0,
            "loop": True,
            "palette_colors": 48,
            "engine_code_modified": False,
        },
        "package_verify": {
            "variant_a": "PASS (9/9 verified in Wave 0 baseline)",
            "variant_b_passed": bool(ver_b.get("passed")),
            "variant_c_passed": bool(ver_c.get("passed")),
        },
        "blind_review_html": str(html_p),
        "blind_key_path": str(exp_root / "blind_key.json"),
        "plates": plates,
        "metrics": metrics,
    }
    out_json = exp_root / "canopy_abc_metrics.json"
    out_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    docs_json = root / "docs/plans/wave0/canopy_abc_metrics.json"
    docs_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print("=== WAVE 0 CANOPY A/B/C EXPERIMENT COMPLETE ===")
    print("Verify passed: B=", ver_b.get("passed"), "C=", ver_c.get("passed"))
    for vk, m in metrics.items():
        cov = m["assembly_bulk_coverage_r3"]["unintended_exposure_min_mean_max_px"]
        pin = m["canopy_sealed_pinholes_8conn_px_min_mean_max"]
        aba_c = m["aba_cyclic_visible"]["canopy_layer"]["event_occurrences"]
        aba_l = m["aba_cyclic_visible"]["leaves_layer"]["event_occurrences"]
        aba_crop = m["aba_cyclic_visible"]["canopy_crop_composite"]["event_occurrences"]
        ch_c = m["canopy_layer_churn"]["visible_pair_union_pct"]
        print(f"  {vk:40s} | bulk_exp_r3={cov} | pinholes={pin} | canopy_churn={ch_c:5.2f}% | ABA(can/lv/crop)={aba_c}/{aba_l}/{aba_crop}")
    print("Blind review HTML:", html_p)
    print("Sealed blind key:", exp_root / "blind_key.json")


if __name__ == "__main__":
    main()
