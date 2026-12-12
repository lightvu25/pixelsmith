#!/usr/bin/env python3
"""Wave 0 Rev 1.4.2 Temporal Pixel Churn & Unified Visible-State A-B-A Fixture Pack.

Implements and verifies all 9 synthetic temporal metric controls required by
Rev 1.4.2 Section 5.6, Section 10.2 H, Section 10.3, Appendix B (E-11),
and Appendix H.5.2 (RC-02) using exact compositor `_mul_un8` integer parity
without mutating input buffers.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from pixelsmith.compositor import _mul_un8, blend_rgba_onto

SCRIPT_VERSION = "wave0-temporal-fixtures/1.4.2"


def premultiply_visible(arr: np.ndarray, *, alpha_eps: int = 0) -> Tuple[np.ndarray, np.ndarray]:
    """Canonical non-mutating visible-state representation via exact `_mul_un8`."""
    a = arr[..., 3]
    vis = a > alpha_eps
    vis_a = np.where(vis, a, np.uint8(0)).astype(np.uint8)
    pm = _mul_un8(arr[..., :3].astype(np.int32), vis_a[..., None].astype(np.int32)).astype(np.uint8)
    pm = np.where(vis[..., None], pm, np.uint8(0))
    return vis_a, pm


def evaluate_temporal_contract(
    frames_rgba: np.ndarray,
    *,
    effect_class: str = "generic",
    alpha_eps: int = 0,
    alpha_thresh: int = 0,
    color_thresh: int = 0,
    include_seam: bool = True,
    cel_opacities: Optional[Sequence[int]] = None,
    layer_opacity: int = 255,
    validated_rigid_shifts: Optional[Sequence[Tuple[int, int]]] = None,
    backdrop_rgba: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Evaluate unified Temporal Pixel Churn + A-B-A contract (Rev 1.4.2 §10.2 H & §10.3)."""
    orig_bytes = frames_rgba.tobytes()
    n, h, w = frames_rgba.shape[:3]
    steps = list(range(n)) if include_seam else list(range(n - 1))

    vis_a, pm_rgb = premultiply_visible(frames_rgba, alpha_eps=alpha_eps)
    raw_p = (
        frames_rgba[..., 0].astype(np.uint32)
        | (frames_rgba[..., 1].astype(np.uint32) << 8)
        | (frames_rgba[..., 2].astype(np.uint32) << 16)
        | (frames_rgba[..., 3].astype(np.uint32) << 24)
    )
    vis_state = (
        pm_rgb[..., 0].astype(np.uint32)
        | (pm_rgb[..., 1].astype(np.uint32) << 8)
        | (pm_rgb[..., 2].astype(np.uint32) << 16)
        | (vis_a.astype(np.uint32) << 24)
    )

    ever_op = int((vis_a > 0).any(axis=0).sum())
    canvas_px = h * w

    # Screen-space churn
    raw_steps, a_steps, c_steps, comb_steps, pu_denoms = [], [], [], [], []
    for i in steps:
        j = (i + 1) % n
        raw_steps.append(int((raw_p[i] != raw_p[j]).sum()))
        pu = (vis_a[i] > 0) | (vis_a[j] > 0)
        pu_denoms.append(int(pu.sum()))
        ad = np.abs(vis_a[i].astype(np.int16) - vis_a[j].astype(np.int16)) > alpha_thresh
        cd = (np.abs(pm_rgb[i].astype(np.int16) - pm_rgb[j].astype(np.int16)).max(axis=-1) > color_thresh) & pu
        a_steps.append(int(ad.sum()))
        c_steps.append(int(cd.sum()))
        comb_steps.append(int((ad | cd).sum()))

    # Screen-space A-B-A (event occurrences vs unique coords)
    def _aba(packed: np.ndarray) -> Dict[str, int]:
        if n < 3:
            return {"event_occurrences": 0, "unique_coords": 0}
        if include_seam:
            p_prev, p_curr, p_next = np.roll(packed, 1, axis=0), packed, np.roll(packed, -1, axis=0)
        else:
            p_prev, p_curr, p_next = packed[:-2], packed[1:-1], packed[2:]
        m = (p_curr != p_prev) & (p_prev == p_next)
        per_px = m.sum(axis=0)
        return {"event_occurrences": int(per_px.sum()), "unique_coords": int((per_px > 0).sum())}

    aba_raw = _aba(raw_p)
    aba_vis = _aba(vis_state)
    aba_alpha = _aba(vis_a.astype(np.uint32))
    aba_pm_rgb = _aba(
        pm_rgb[..., 0].astype(np.uint32)
        | (pm_rgb[..., 1].astype(np.uint32) << 8)
        | (pm_rgb[..., 2].astype(np.uint32) << 16)
    )

    # Cel/layer opacity separation + composite churn
    cel_ops = list(cel_opacities) if cel_opacities is not None else [255] * n
    cel_op_changes = sum(1 for i in steps if int(cel_ops[i]) != int(cel_ops[(i + 1) % n]))
    comp_steps = None
    if backdrop_rgba is not None:
        comp_frames = []
        for i in range(n):
            buf = backdrop_rgba.copy()
            eff_op = int(_mul_un8(np.int32(layer_opacity), np.int32(cel_ops[i])))
            blend_rgba_onto(buf, frames_rgba[i], blend_mode="normal", opacity=eff_op)
            comp_frames.append(buf)
        comp_arr = np.stack(comp_frames, axis=0)
        c_p = (
            comp_arr[..., 0].astype(np.uint32)
            | (comp_arr[..., 1].astype(np.uint32) << 8)
            | (comp_arr[..., 2].astype(np.uint32) << 16)
            | (comp_arr[..., 3].astype(np.uint32) << 24)
        )
        comp_steps = [int((c_p[i] != c_p[(i + 1) % n]).sum()) for i in steps]

    # Motion-compensated residual churn & object-space A-B-A (ONLY if validated rigid correspondence exists!)
    if validated_rigid_shifts is not None and len(validated_rigid_shifts) == n:
        # Map each frame back into Frame-0 object coordinates via exact inverse integer shift (non-wrapping overlap)
        mc_churn_steps = []
        unshifted_vis = []
        for i in range(n):
            dx, dy = validated_rigid_shifts[i]
            # Roll/slice back to canonical coords
            inv = np.zeros_like(vis_state[i])
            sx0 = max(0, dx)
            sy0 = max(0, dy)
            dx0 = max(0, -dx)
            dy0 = max(0, -dy)
            cw = min(w - sx0, w - dx0)
            ch = min(h - sy0, h - dy0)
            if cw > 0 and ch > 0:
                inv[dy0 : dy0 + ch, dx0 : dx0 + cw] = vis_state[i, sy0 : sy0 + ch, sx0 : sx0 + cw]
            unshifted_vis.append(inv)
        unshifted_arr = np.stack(unshifted_vis, axis=0)
        for i in steps:
            j = (i + 1) % n
            mc_churn_steps.append(int((unshifted_arr[i] != unshifted_arr[j]).sum()))
        mc_status = "VALIDATED_RIGID_CORRESPONDENCE"
        mc_residual_mean = round(statistics.mean(mc_churn_steps), 2)
        mc_aba_obj = _aba(unshifted_arr)
    else:
        mc_status = "INDETERMINATE"
        mc_residual_mean = None
        mc_aba_obj = {"status": "INDETERMINATE", "reason": "no_validated_source_pixel_correspondence"}

    # Confirm zero source buffer mutation!
    input_unmutated = (frames_rgba.tobytes() == orig_bytes)

    return {
        "script_version": SCRIPT_VERSION,
        "effect_class": effect_class,
        "report_only": True,
        "input_buffer_unmutated": input_unmutated,
        "contract": {
            "alpha_eps": alpha_eps,
            "alpha_thresh": alpha_thresh,
            "color_thresh": color_thresh,
            "color_representation": "integer_premultiplied_mul_un8",
            "include_seam": include_seam,
            "canvas_px": canvas_px,
            "ever_opaque_union_px": ever_op,
            "pair_union_mean_px": round(statistics.mean(pu_denoms), 2) if pu_denoms else 0.0,
        },
        "screen_space_churn": {
            "legacy_raw_rgba_mean_px": round(statistics.mean(raw_steps), 2) if raw_steps else 0.0,
            "legacy_raw_rgba_ever_opaque_pct": round(100.0 * statistics.mean(raw_steps) / ever_op, 2) if ever_op > 0 else 0.0,
            "alpha_churn_mean_px": round(statistics.mean(a_steps), 2) if a_steps else 0.0,
            "visible_premul_color_churn_mean_px": round(statistics.mean(c_steps), 2) if c_steps else 0.0,
            "visible_combined_churn_mean_px": round(statistics.mean(comb_steps), 2) if comb_steps else 0.0,
            "per_step_visible_combined_px": comb_steps,
        },
        "cel_opacity_step_changes": cel_op_changes,
        "composite_churn_mean_px": round(statistics.mean(comp_steps), 2) if comp_steps is not None else None,
        "screen_space_aba": {
            "legacy_raw_rgba": aba_raw,
            "visible_combined": aba_vis,
            "visible_alpha_only": aba_alpha,
            "visible_premul_rgb_only": aba_pm_rgb,
        },
        "motion_compensation": {
            "status": mc_status,
            "residual_churn_mean_px": mc_residual_mean,
            "object_space_aba": mc_aba_obj,
        },
    }


def run_all_fixtures() -> Dict[str, Any]:
    h, w, n = 32, 32, 6
    fixtures: Dict[str, Any] = {}

    # T1: Fully transparent pixels (alpha == 0) with alternating hidden RGB
    t1 = np.zeros((n, h, w, 4), dtype=np.uint8)
    for i in range(n):
        t1[i, 8:16, 8:16, 0] = 255 if (i % 2 == 0) else 0
        t1[i, 8:16, 8:16, 1] = 0 if (i % 2 == 0) else 255
        t1[i, 8:16, 8:16, 3] = 0  # alpha ZERO!
    r1 = evaluate_temporal_contract(t1, effect_class="transparent_hidden_rgb")
    r1["fixture_passed"] = (
        r1["input_buffer_unmutated"]
        and r1["screen_space_churn"]["legacy_raw_rgba_mean_px"] == 64.0
        and r1["screen_space_churn"]["visible_premul_color_churn_mean_px"] == 0.0
        and r1["screen_space_aba"]["legacy_raw_rgba"]["event_occurrences"] == 64 * 6
        and r1["screen_space_aba"]["visible_combined"]["event_occurrences"] == 0
    )
    fixtures["t1_alpha_zero_hidden_rgb"] = r1

    # T2: Partial alpha (alpha toggles 64 <-> 128 on constant RGB=(200,100,50))
    t2 = np.zeros((n, h, w, 4), dtype=np.uint8)
    for i in range(n):
        t2[i, 10:14, 10:14, :3] = (200, 100, 50)
        t2[i, 10:14, 10:14, 3] = 64 if (i % 2 == 0) else 128
    r2 = evaluate_temporal_contract(t2, effect_class="partial_alpha_fade")
    # Note: straight RGB didn't change, YET premultiplied visible color DID change because alpha changed!
    r2["fixture_passed"] = (
        r2["screen_space_churn"]["alpha_churn_mean_px"] == 16.0
        and r2["screen_space_churn"]["visible_premul_color_churn_mean_px"] == 16.0
        and r2["screen_space_aba"]["visible_alpha_only"]["event_occurrences"] == 16 * 6
        and r2["screen_space_aba"]["visible_alpha_only"]["unique_coords"] == 16
        and r2["screen_space_aba"]["visible_premul_rgb_only"]["event_occurrences"] == 16 * 6
    )
    fixtures["t2_partial_alpha_premul"] = r2

    # T3: Cel/layer opacity variation on static pixels (composite changes, pixel buffer does not!)
    t3 = np.zeros((n, h, w, 4), dtype=np.uint8)
    t3[:, 8:16, 8:16] = (240, 200, 80, 255)
    bg3 = np.full((h, w, 4), (30, 40, 60, 255), dtype=np.uint8)
    r3 = evaluate_temporal_contract(
        t3,
        effect_class="opacity_pulse_glow",
        cel_opacities=[255, 160, 255, 160, 255, 160],
        backdrop_rgba=bg3,
    )
    r3["fixture_passed"] = (
        r3["screen_space_churn"]["visible_combined_churn_mean_px"] == 0.0
        and r3["cel_opacity_step_changes"] == 6
        and r3["composite_churn_mean_px"] == 64.0
    )
    fixtures["t3_cel_opacity_separation"] = r3

    # T4: Static layer -> zero everywhere
    t4 = np.zeros((n, h, w, 4), dtype=np.uint8)
    t4[:, 6:20, 6:20] = (90, 140, 80, 255)
    r4 = evaluate_temporal_contract(t4, effect_class="static_architecture")
    r4["fixture_passed"] = (
        r4["screen_space_churn"]["visible_combined_churn_mean_px"] == 0.0
        and r4["screen_space_aba"]["visible_combined"]["event_occurrences"] == 0
    )
    fixtures["t4_static_layer"] = r4

    # T5: Exact rigid translation (+2 px per step across 0..5, non-wrapping linear sweep, include_seam=False)
    t5 = np.zeros((n, h, w, 4), dtype=np.uint8)
    shifts5 = [(2 * i, 0) for i in range(n)]
    for i, (dx, dy) in enumerate(shifts5):
        t5[i, 10:18, 4 + dx : 12 + dx] = (210, 130, 60, 255)
    r5 = evaluate_temporal_contract(
        t5,
        effect_class="rigid_object_translation",
        include_seam=False,
        validated_rigid_shifts=shifts5,
    )
    r5["fixture_passed"] = (
        r5["screen_space_churn"]["visible_combined_churn_mean_px"] > 0.0
        and r5["motion_compensation"]["status"] == "VALIDATED_RIGID_CORRESPONDENCE"
        and r5["motion_compensation"]["residual_churn_mean_px"] == 0.0
        and r5["motion_compensation"]["object_space_aba"]["event_occurrences"] == 0
    )
    fixtures["t5_exact_rigid_translation"] = r5

    # T6: Visible color change at constant alpha=255 (distinguishes occurrences vs unique coords)
    t6 = np.zeros((n, h, w, 4), dtype=np.uint8)
    t6[:, 8:12, 8:12] = (100, 120, 140, 255)  # 16 px
    for i in (1, 3, 5):
        t6[i, 8:10, 8:10] = (220, 230, 240, 255)  # 4 px toggle every frame
    r6 = evaluate_temporal_contract(t6, effect_class="visible_recolor")
    r6["fixture_passed"] = (
        r6["screen_space_churn"]["alpha_churn_mean_px"] == 0.0
        and r6["screen_space_churn"]["visible_premul_color_churn_mean_px"] == 4.0
        and r6["screen_space_aba"]["visible_combined"]["event_occurrences"] == 24
        and r6["screen_space_aba"]["visible_combined"]["unique_coords"] == 4
    )
    fixtures["t6_visible_color_change_and_units"] = r6

    # T7: Patch-driven content without transform metadata -> MC MUST be INDETERMINATE
    r7 = evaluate_temporal_contract(t5, effect_class="patch_sprite_no_correspondence", include_seam=False, validated_rigid_shifts=None)
    r7["fixture_passed"] = (
        r7["screen_space_churn"]["visible_combined_churn_mean_px"] > 0.0
        and r7["motion_compensation"]["status"] == "INDETERMINATE"
        and r7["motion_compensation"]["residual_churn_mean_px"] is None
        and r7["motion_compensation"]["object_space_aba"]["status"] == "INDETERMINATE"
    )
    fixtures["t7_patch_no_transform_indeterminate"] = r7

    # T8: Intentional high-churn sparkle VFX -> report-only, annotated, not hard-failed
    t8 = np.zeros((n, h, w, 4), dtype=np.uint8)
    rng = np.random.default_rng(42)
    for i in range(n):
        pts = rng.integers(4, 28, size=(12, 2))
        for y, x in pts:
            t8[i, y, x] = (255, 250, 210, 255)
    r8 = evaluate_temporal_contract(t8, effect_class="vfx_intentional_sparkle")
    r8["fixture_passed"] = (
        r8["report_only"] is True
        and r8["effect_class"] == "vfx_intentional_sparkle"
        and r8["screen_space_churn"]["visible_combined_churn_mean_px"] > 0.0
    )
    fixtures["t8_intentional_sparkle_report_only"] = r8

    # T9: Loop-seam behavior (linear ramp 0..5 has huge 5->0 seam jump only when include_seam=True)
    r9_inc = evaluate_temporal_contract(t5, effect_class="non_closed_loop_seam", include_seam=True)
    r9_exc = evaluate_temporal_contract(t5, effect_class="non_closed_loop_seam", include_seam=False)
    seam_step = r9_inc["screen_space_churn"]["per_step_visible_combined_px"][-1]
    interior_step = r9_exc["screen_space_churn"]["per_step_visible_combined_px"][0]
    fixtures["t9_loop_seam_inclusion"] = {
        "include_seam_true": r9_inc,
        "include_seam_false": r9_exc,
        "seam_step_px": seam_step,
        "interior_step_px": interior_step,
        "fixture_passed": (
            seam_step > interior_step
            and len(r9_inc["screen_space_churn"]["per_step_visible_combined_px"]) == 6
            and len(r9_exc["screen_space_churn"]["per_step_visible_combined_px"]) == 5
        ),
    }

    return {
        "schema": "pixelsmith-wave0-temporal-fixtures/1.4.2",
        "script_version": SCRIPT_VERSION,
        "fixture_count": len(fixtures),
        "all_fixtures_passed": all(v["fixture_passed"] for v in fixtures.values()),
        "fixtures": fixtures,
    }


def main() -> None:
    root = Path("d:/pixelsmith")
    report = run_all_fixtures()
    out_p = root / "out/wave0_forensics/wave0_temporal_fixtures.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    docs_p = root / "docs/plans/wave0/wave0_temporal_fixtures.json"
    docs_p.parent.mkdir(parents=True, exist_ok=True)
    docs_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"=== WAVE 0 TEMPORAL CHURN & A-B-A FIXTURES (T1..T9): {sum(1 for v in report['fixtures'].values() if v['fixture_passed'])}/{report['fixture_count']} PASSED ===")
    for k, v in report["fixtures"].items():
        print(f"  {k:40s} passed={str(v['fixture_passed']):5s}")
    print("Wrote:", out_p, "and", docs_p)


if __name__ == "__main__":
    main()
