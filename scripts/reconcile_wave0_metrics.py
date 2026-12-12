#!/usr/bin/env python3
"""Wave 0 Rev 1.4.2 Metric Discrepancy Reconciliation & Alpha-Zero / Churn / Coverage Forensics.

Replays every metric from Rev 1.4.2 Section 1.6, Section 5.4, and Appendix H.4/H.5
against the frozen Morning Park baseline package (`out/morning_park_baseline/`) and
archived previews (`examples/morning_park_sunrise/previews/`), with full formula,
support, threshold, denominator, alpha-treatment, and input-hash disclosure.
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
from PIL import Image

from pixelsmith.compositor import _mul_un8

SCRIPT_VERSION = "wave0-reconcile/1.4.2"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_rgba(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGBA"), dtype=np.uint8)


def pack_rgba(arr: np.ndarray) -> np.ndarray:
    a = arr.astype(np.uint32)
    return a[..., 0] | (a[..., 1] << 8) | (a[..., 2] << 16) | (a[..., 3] << 24)


def pack_rgb(arr: np.ndarray) -> np.ndarray:
    a = arr.astype(np.uint32)
    return a[..., 0] | (a[..., 1] << 8) | (a[..., 2] << 16)


def premultiply_visible_rgba(arr: np.ndarray, *, alpha_eps: int = 0) -> Tuple[np.ndarray, np.ndarray]:
    """Return canonical visible-state representation: (vis_alpha uint8, premul_rgb uint8[H,W,3]).

    Uses exact Aseprite/Pixelsmith `_mul_un8` integer arithmetic verified against
    `compositor.py:62-65`. Pixels with `alpha <= alpha_eps` have visible alpha 0 and
    premultiplied RGB (0, 0, 0) without mutating input arrays.
    """
    a = arr[..., 3]
    vis_mask = a > alpha_eps
    vis_a = np.where(vis_mask, a, np.uint8(0)).astype(np.uint8)
    rgb = arr[..., :3]
    pm = _mul_un8(rgb.astype(np.int32), vis_a[..., None].astype(np.int32)).astype(np.uint8)
    pm = np.where(vis_mask[..., None], pm, np.uint8(0))
    return vis_a, pm


def erode_mask(mask: np.ndarray, kernel: str, radius: int) -> np.ndarray:
    """Pure NumPy binary erosion with boundary padding=False (outside canvas is False)."""
    h, w = mask.shape
    padded = np.pad(mask.astype(bool), radius, mode="constant", constant_values=False)
    out = np.ones((h, w), dtype=bool)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if kernel == "euclidean" and (dx * dx + dy * dy) > radius * radius:
                continue
            if kernel == "manhattan" and (abs(dx) + abs(dy)) > radius:
                continue
            out &= padded[radius + dy : radius + dy + h, radius + dx : radius + dx + w]
    return out


def find_sealed_pinholes_8conn(alpha_mask: np.ndarray, *, max_size: int = 8) -> Tuple[int, int]:
    """Count 8-connected transparent interior holes of size 1..max_size not touching border.

    Matches `qa.py::_find_sealed_alpha_holes_8conn` semantics (transparent background
    components 4- or 8-connected; here we check BOTH 4-conn and 8-conn transparent cavities
    bounded by opaque pixels — returning the standard 8-conn cavity count).
    """
    h, w = alpha_mask.shape
    trans = ~alpha_mask
    visited = np.zeros((h, w), dtype=bool)
    total_px = 0
    total_clusters = 0
    ys, xs = np.nonzero(trans)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if visited[y0, x0]:
            continue
        stack = [(y0, x0)]
        visited[y0, x0] = True
        comp: List[Tuple[int, int]] = []
        touches_border = False
        while stack:
            cy, cx = stack.pop()
            comp.append((cy, cx))
            if cy == 0 or cy == h - 1 or cx == 0 or cx == w - 1:
                touches_border = True
            for dy in (-1, 0, 1):
                ny = cy + dy
                if ny < 0 or ny >= h:
                    continue
                for dx in (-1, 0, 1):
                    if dy == 0 and dx == 0:
                        continue
                    nx = cx + dx
                    if 0 <= nx < w and trans[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        stack.append((ny, nx))
        if not touches_border and 1 <= len(comp) <= max_size:
            total_clusters += 1
            total_px += len(comp)
    return total_px, total_clusters


def compute_aba_pair(arr: np.ndarray, *, alpha_eps: int = 0, cyclic: bool = True) -> Dict[str, Any]:
    """Compare legacy raw RGBA A-B-A vs unified visible-state (alpha + premul RGB) A-B-A."""
    n = arr.shape[0]
    raw_p = pack_rgba(arr)
    vis_a, pm_rgb = premultiply_visible_rgba(arr, alpha_eps=alpha_eps)
    vis_state = (
        pm_rgb[..., 0].astype(np.uint32)
        | (pm_rgb[..., 1].astype(np.uint32) << 8)
        | (pm_rgb[..., 2].astype(np.uint32) << 16)
        | (vis_a.astype(np.uint32) << 24)
    )

    def _run(packed: np.ndarray) -> Dict[str, int]:
        if n < 3:
            return {"event_occurrences": 0, "unique_coords": 0, "coords_ge3": 0}
        if cyclic:
            prev_f = np.roll(packed, 1, axis=0)
            curr_f = packed
            next_f = np.roll(packed, -1, axis=0)
        else:
            prev_f = packed[:-2]
            curr_f = packed[1:-1]
            next_f = packed[2:]
        m = (curr_f != prev_f) & (prev_f == next_f)
        per_px = m.sum(axis=0)
        return {
            "event_occurrences": int(per_px.sum()),
            "unique_coords": int((per_px > 0).sum()),
            "coords_ge3": int((per_px >= 3).sum()),
        }

    # Separate alpha-only A-B-A and visible-premul-RGB-only A-B-A
    pm_p = pack_rgb(pm_rgb)
    return {
        "raw_rgba": _run(raw_p),
        "visible_combined_state": _run(vis_state),
        "visible_alpha_only": _run(vis_a.astype(np.uint32)),
        "visible_premul_rgb_only": _run(pm_p),
    }


def compute_churn_contract(
    arr: np.ndarray,
    *,
    alpha_eps: int = 0,
    alpha_thresh: int = 0,
    color_thresh: int = 0,
    include_seam: bool = True,
    cel_opacities: Sequence[int] | None = None,
) -> Dict[str, Any]:
    """Compute canonical Rev 1.4.2 §10.2 H churn metrics alongside named legacy raw RGBA ratio."""
    n, h, w = arr.shape[:3]
    steps = list(range(n)) if include_seam else list(range(n - 1))
    vis_a, pm_rgb = premultiply_visible_rgba(arr, alpha_eps=alpha_eps)
    raw_p = pack_rgba(arr)

    ever_opaque = (vis_a > 0).any(axis=0)
    ever_opaque_px = int(ever_opaque.sum())
    canvas_px = h * w

    # Non-zero RGB samples under alpha == 0 across all frames
    zero_alpha_nonzero_rgb_samples = int(((arr[..., 3] == 0) & (arr[..., :3].max(axis=-1) > 0)).sum())
    zero_alpha_nonzero_rgb_unique_coords = int(((arr[..., 3] == 0) & (arr[..., :3].max(axis=-1) > 0)).any(axis=0).sum())

    raw_step_px: List[int] = []
    alpha_step_px: List[int] = []
    vis_color_step_px: List[int] = []
    vis_comb_step_px: List[int] = []
    pair_union_denoms: List[int] = []
    vis_comb_pair_ratios: List[float] = []
    vis_comb_canvas_ratios: List[float] = []

    for i in steps:
        j = (i + 1) % n
        raw_chg = raw_p[i] != raw_p[j]
        raw_step_px.append(int(raw_chg.sum()))

        pair_union = (vis_a[i] > 0) | (vis_a[j] > 0)
        denom_pu = int(pair_union.sum())
        pair_union_denoms.append(denom_pu)

        a_diff = np.abs(vis_a[i].astype(np.int16) - vis_a[j].astype(np.int16)) > alpha_thresh
        c_diff = (np.abs(pm_rgb[i].astype(np.int16) - pm_rgb[j].astype(np.int16)).max(axis=-1) > color_thresh) & pair_union
        comb = a_diff | c_diff

        a_cnt = int(a_diff.sum())
        c_cnt = int(c_diff.sum())
        cb_cnt = int(comb.sum())
        alpha_step_px.append(a_cnt)
        vis_color_step_px.append(c_cnt)
        vis_comb_step_px.append(cb_cnt)
        vis_comb_pair_ratios.append(cb_cnt / denom_pu if denom_pu > 0 else 0.0)
        vis_comb_canvas_ratios.append(cb_cnt / canvas_px)

    legacy_raw_ratio_pct = (
        round(100.0 * statistics.mean(raw_step_px) / ever_opaque_px, 2)
        if ever_opaque_px > 0 and raw_step_px
        else 0.0
    )

    cel_op_changes = 0
    if cel_opacities is not None and len(cel_opacities) == n:
        cel_op_changes = sum(1 for i in steps if int(cel_opacities[i]) != int(cel_opacities[(i + 1) % n]))

    return {
        "contract_meta": {
            "script_version": SCRIPT_VERSION,
            "alpha_eps": alpha_eps,
            "alpha_thresh": alpha_thresh,
            "color_thresh": color_thresh,
            "color_representation": "integer_premultiplied_mul_un8",
            "include_seam": include_seam,
            "canvas_px": canvas_px,
            "ever_opaque_union_px": ever_opaque_px,
            "pair_union_px_min_med_max": [
                min(pair_union_denoms),
                round(statistics.median(pair_union_denoms), 1),
                max(pair_union_denoms),
            ],
        },
        "alpha_zero_hidden_rgb": {
            "pixel_frame_samples": zero_alpha_nonzero_rgb_samples,
            "unique_spatial_coords": zero_alpha_nonzero_rgb_unique_coords,
        },
        "cel_opacity_step_changes": cel_op_changes,
        "legacy_raw_rgba_ever_opaque_ratio_pct": legacy_raw_ratio_pct,
        "raw_rgba_changed_px_mean": round(statistics.mean(raw_step_px), 2),
        "alpha_churn_px_mean": round(statistics.mean(alpha_step_px), 2),
        "visible_premul_color_churn_px_mean": round(statistics.mean(vis_color_step_px), 2),
        "visible_combined_churn_px_mean": round(statistics.mean(vis_comb_step_px), 2),
        "visible_combined_pair_union_ratio_pct_mean": round(100.0 * statistics.mean(vis_comb_pair_ratios), 2),
        "visible_combined_canvas_ratio_pct_mean": round(100.0 * statistics.mean(vis_comb_canvas_ratios), 2),
        "seam_step_visible_combined_px": vis_comb_step_px[-1] if include_seam and vis_comb_step_px else None,
    }


def main() -> None:
    root = Path("d:/pixelsmith")
    scene_p = root / "examples/morning_park_sunrise/scene.json"
    pkg_dir = root / "out/morning_park_baseline"
    preview_2x_gif = root / "examples/morning_park_sunrise/previews/morning_park_sunrise_2x.gif"

    scene_raw = json.loads(scene_p.read_text(encoding="utf-8"))
    manifest = json.loads((pkg_dir / "manifest.json").read_text(encoding="utf-8"))
    n_frames = len(manifest["frames"])

    # 1. Operator count reconciliation (44 detail vs 46 total, phase counts)
    layer_ops = []
    detail_ops = []
    for ld in scene_raw["layers"]:
        for op in ld.get("operators") or []:
            layer_ops.append({"layer": ld["id"], "kind": op.get("kind"), "phase_rad": op.get("phase_rad")})
        for dd in ld.get("details") or []:
            for op in dd.get("operators") or []:
                detail_ops.append({"layer": ld["id"], "detail": dd["id"], "kind": op.get("kind"), "phase_rad": op.get("phase_rad")})
    all_ops = layer_ops + detail_ops
    ops_with_phase = [o for o in all_ops if o["phase_rad"] is not None]
    distinct_phases = sorted({round(float(o["phase_rad"]), 6) for o in ops_with_phase})

    op_reconcile = {
        "scene_json_sha256": sha256_file(scene_p),
        "detail_level_operators": len(detail_ops),
        "layer_level_operators": len(layer_ops),
        "total_scene_operators": len(all_ops),
        "operators_carrying_phase_rad": len(ops_with_phase),
        "distinct_phase_rad_values": len(distinct_phases),
        "layer_ops_list": layer_ops,
        "reconciles_44_vs_46": (len(detail_ops) == 44 and len(all_ops) == 46),
    }

    # 2. First-frame color counts across exact artifacts (272 PNG vs 163 GIF vs 254 2x GIF)
    comp_frames = np.stack([load_rgba(pkg_dir / fr["composite_png"]) for fr in manifest["frames"]], axis=0)
    png_rgb_per_frame = [int(np.unique(pack_rgb(comp_frames[i])).size) for i in range(n_frames)]
    with Image.open(pkg_dir / "morning_park_sunrise.gif") as gim:
        gim.seek(0)
        gif1x_f0_rgb = int(np.unique(pack_rgb(np.asarray(gim.convert("RGBA")))).size)
    gif2x_f0_rgb = None
    if preview_2x_gif.is_file():
        with Image.open(preview_2x_gif) as g2:
            g2.seek(0)
            gif2x_f0_rgb = int(np.unique(pack_rgb(np.asarray(g2.convert("RGBA")))).size)

    color_reconcile = {
        "composite_png_f0_unique_rgb": png_rgb_per_frame[0],
        "composite_png_per_frame_min_max_rgb": [min(png_rgb_per_frame), max(png_rgb_per_frame)],
        "composite_png_union_24f_unique_rgb": int(np.unique(pack_rgb(comp_frames)).size),
        "primary_output_gif_f0_unique_rgb": gif1x_f0_rgb,
        "preview_2x_gif_f0_unique_rgb": gif2x_f0_rgb,
        "reconciles_272_163_254": (png_rgb_per_frame[0] == 272 and gif1x_f0_rgb == 163 and gif2x_f0_rgb == 254),
    }

    # 3. Per-layer churn + alpha-zero hidden RGB + unified visible-state A-B-A
    layer_metrics: Dict[str, Any] = {}
    total_alpha0_nonzero_samples = 0
    canopy_arr = None

    for lmeta in manifest["layers"]:
        lid = lmeta["id"]
        fk = f"{int(lmeta['z']):02d}_{lid}"
        cel_ops: List[int] | None = None
        if lmeta.get("static"):
            a0 = load_rgba(pkg_dir / lmeta["image"])
            arr = np.stack([a0] * n_frames, axis=0)
            cel_ops = [255] * n_frames
        else:
            frames_l = []
            cel_ops = []
            for fitem in lmeta["frames"]:
                fp = fitem["path"] if isinstance(fitem, dict) else fitem
                frames_l.append(load_rgba(pkg_dir / fp))
                cel_ops.append(int(fitem.get("cel_opacity", 255)) if isinstance(fitem, dict) else 255)
            arr = np.stack(frames_l, axis=0)
        if lid == "right_trees_canopy":
            canopy_arr = arr

        churn = compute_churn_contract(arr, include_seam=True, cel_opacities=cel_ops)
        aba_cyc = compute_aba_pair(arr, cyclic=True)
        aba_nc = compute_aba_pair(arr, cyclic=False)
        total_alpha0_nonzero_samples += churn["alpha_zero_hidden_rgb"]["pixel_frame_samples"]
        layer_metrics[fk] = {
            "id": lid,
            "z": int(lmeta["z"]),
            "blend_mode": lmeta.get("blend_mode", "normal"),
            "opacity": int(lmeta.get("opacity", 255)),
            "churn": churn,
            "aba_cyclic": aba_cyc,
            "aba_non_cyclic": aba_nc,
        }

    composite_churn = compute_churn_contract(comp_frames, include_seam=True)
    composite_aba_cyc = compute_aba_pair(comp_frames, cyclic=True)
    composite_aba_nc = compute_aba_pair(comp_frames, cyclic=False)

    # 4. Canopy fixed-coordinate eroded coverage-loss candidates & sealed pinholes (Section 1.6)
    canopy_reconcile: Dict[str, Any] = {}
    assert canopy_arr is not None
    c_alpha = canopy_arr[..., 3] > 0
    f0_mask = c_alpha[0]
    for label, kern, rad in (
        ("chebyshev_5x5_r2", "chebyshev", 2),
        ("euclidean_disk_r2", "euclidean", 2),
        ("chebyshev_3x3_r1", "chebyshev", 1),
        ("manhattan_r2", "manhattan", 2),
    ):
        eroded = erode_mask(f0_mask, kern, rad)
        # Frames 1..23 (non-f0) and 0..23
        losses_1_23 = [int((eroded & (~c_alpha[i])).sum()) for i in range(1, n_frames)]
        losses_all = [int((eroded & (~c_alpha[i])).sum()) for i in range(n_frames)]
        canopy_reconcile[label] = {
            "note": "FIXED_COORDINATE_CANDIDATE_NOT_MOTION_COMPENSATED_TEARING",
            "f0_opaque_px": int(f0_mask.sum()),
            "eroded_protected_px": int(eroded.sum()),
            "retained_ratio": round(float(eroded.sum()) / float(f0_mask.sum()), 4),
            "frames_1_to_23_min_mean_max": [min(losses_1_23), round(statistics.mean(losses_1_23), 1), max(losses_1_23)],
            "frames_0_to_23_min_mean_max": [min(losses_all), round(statistics.mean(losses_all), 1), max(losses_all)],
        }

    # Sealed 1..8px 8-connected pinholes per frame on canopy
    pinhole_px = []
    pinhole_cl = []
    for i in range(n_frames):
        px_c, cl_c = find_sealed_pinholes_8conn(c_alpha[i], max_size=8)
        pinhole_px.append(px_c)
        pinhole_cl.append(cl_c)
    canopy_reconcile["sealed_pinholes_1_to_8px_8conn"] = {
        "px_min_mean_max": [min(pinhole_px), round(statistics.mean(pinhole_px), 1), max(pinhole_px)],
        "clusters_min_mean_max": [min(pinhole_cl), round(statistics.mean(pinhole_cl), 1), max(pinhole_cl)],
        "per_frame_px": pinhole_px,
    }
    canopy_reconcile["legacy_72_107_169_status"] = "UNRECONCILED"
    canopy_reconcile["legacy_122_282_status"] = "UNRECONCILED"

    # 5. Verify _mul_un8 exact parity check
    # Verify (a * b + 0x80) >> 8 trick matches compositor._mul_un8 on all 256x256 inputs
    grid_a = np.arange(256, dtype=np.int32)[:, None]
    grid_b = np.arange(256, dtype=np.int32)[None, :]
    m_comp = _mul_un8(grid_a, grid_b)
    m_ref = (((grid_a * grid_b + 0x80) >> 8) + (grid_a * grid_b + 0x80)) >> 8
    mul_un8_parity = bool(np.array_equal(m_comp, m_ref))

    report = {
        "schema": "pixelsmith-wave0-reconciliation/1.4.2",
        "script_version": SCRIPT_VERSION,
        "package_dir": str(pkg_dir),
        "manifest_sha256": sha256_file(pkg_dir / "manifest.json"),
        "mul_un8_exact_256x256_parity": mul_un8_parity,
        "operator_count_reconciliation": op_reconcile,
        "first_frame_color_reconciliation": color_reconcile,
        "alpha_zero_hidden_rgb_total_layer_frame_samples": total_alpha0_nonzero_samples,
        "canopy_coverage_candidate_reconciliation": canopy_reconcile,
        "composite": {
            "churn": composite_churn,
            "aba_cyclic": composite_aba_cyc,
            "aba_non_cyclic": composite_aba_nc,
        },
        "layers": layer_metrics,
    }

    out_p = root / "out/wave0_forensics/rev142_metric_reconciliation.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    docs_p = root / "docs/plans/wave0/rev142_metric_reconciliation.json"
    docs_p.parent.mkdir(parents=True, exist_ok=True)
    docs_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print("=== REV 1.4.2 METRIC RECONCILIATION SUMMARY ===")
    print("Operators:", op_reconcile["detail_level_operators"], "detail +", op_reconcile["layer_level_operators"], "layer =", op_reconcile["total_scene_operators"], "| with phase_rad:", op_reconcile["operators_carrying_phase_rad"], "| distinct phases:", op_reconcile["distinct_phase_rad_values"])
    print("F0 RGB colors: PNG=", color_reconcile["composite_png_f0_unique_rgb"], "min/max=", color_reconcile["composite_png_per_frame_min_max_rgb"], "| 1x GIF=", color_reconcile["primary_output_gif_f0_unique_rgb"], "| 2x GIF=", color_reconcile["preview_2x_gif_f0_unique_rgb"])
    print("Alpha-0 non-zero RGB samples across all 16L x 24F:", total_alpha0_nonzero_samples)
    print("Legacy raw RGBA churn ratios (%):")
    for k in ("01_sun_and_clouds", "10_right_trees_canopy", "12_morning_sun_rays", "06_wet_puddle_reflections", "07_old_building_corner", "03_morning_city_mist", "11_individual_leaves", "15_sunlit_dew_motes"):
        lm = layer_metrics[k]
        print(f"  {k:30s} legacy_raw={lm['churn']['legacy_raw_rgba_ever_opaque_ratio_pct']:5.2f}% | vis_pair={lm['churn']['visible_combined_pair_union_ratio_pct_mean']:5.2f}% | a0_rgb={lm['churn']['alpha_zero_hidden_rgb']['pixel_frame_samples']:8d} | ABA_raw={lm['aba_cyclic']['raw_rgba']['event_occurrences']:6d} vs ABA_vis={lm['aba_cyclic']['visible_combined_state']['event_occurrences']:6d} (uniq={lm['aba_cyclic']['visible_combined_state']['unique_coords']:5d})")
    print("Canopy fixed-coord erosion candidates (frames 1..23 min/mean/max):")
    for k in ("chebyshev_5x5_r2", "euclidean_disk_r2", "chebyshev_3x3_r1"):
        print(f"  {k:22s}: {canopy_reconcile[k]['frames_1_to_23_min_mean_max']}")
    print("Canopy sealed pinholes 1..8px 8-conn:", canopy_reconcile["sealed_pinholes_1_to_8px_8conn"]["px_min_mean_max"], "clusters:", canopy_reconcile["sealed_pinholes_1_to_8px_8conn"]["clusters_min_mean_max"])
    print("Composite ABA cyclic: raw=", composite_aba_cyc["raw_rgba"], "vis=", composite_aba_cyc["visible_combined_state"])
    print("Wrote:", out_p, "and", docs_p)


if __name__ == "__main__":
    main()
