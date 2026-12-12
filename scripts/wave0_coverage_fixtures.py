#!/usr/bin/env python3
"""Wave 0 Rev 1.4.2 Motion Coverage Integrity Fixture Pack (Fixtures a..k).

Implements and verifies all 11 isolated synthetic fixtures required by Rev 1.4.2
Section 5.5, Section 10.2 G, Appendix B (E-10), and Appendix H.5.1 (RC-01),
prior to any engine/source changes in `src/pixelsmith/`.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

SCRIPT_VERSION = "wave0-coverage-fixtures/1.4.2"


def erode_mask(mask: np.ndarray, kernel: str = "chebyshev", radius: int = 1) -> np.ndarray:
    if radius <= 0:
        return mask.astype(bool).copy()
    h, w = mask.shape
    padded = np.pad(mask.astype(bool), radius, mode="constant", constant_values=False)
    out = np.ones((h, w), dtype=bool)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if kernel == "euclidean" and (dx * dx + dy * dy) > radius * radius:
                continue
            out &= padded[radius + dy : radius + dy + h, radius + dx : radius + dx + w]
    return out


def dilate_mask(mask: np.ndarray, kernel: str = "chebyshev", radius: int = 1) -> np.ndarray:
    if radius <= 0:
        return mask.astype(bool).copy()
    h, w = mask.shape
    padded = np.pad(mask.astype(bool), radius, mode="constant", constant_values=False)
    out = np.zeros((h, w), dtype=bool)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if kernel == "euclidean" and (dx * dx + dy * dy) > radius * radius:
                continue
            out |= padded[radius + dy : radius + dy + h, radius + dx : radius + dx + w]
    return out


def morph_close(mask: np.ndarray, kernel: str = "chebyshev", radius: int = 1) -> np.ndarray:
    return erode_mask(dilate_mask(mask, kernel, radius), kernel, radius)


def shift_mask(mask: np.ndarray, dx: int, dy: int) -> np.ndarray:
    h, w = mask.shape
    out = np.zeros((h, w), dtype=bool)
    sx0 = max(0, -dx)
    sy0 = max(0, -dy)
    dx0 = max(0, dx)
    dy0 = max(0, dy)
    cw = min(w - sx0, w - dx0)
    ch = min(h - sy0, h - dy0)
    if cw > 0 and ch > 0:
        out[dy0 : dy0 + ch, dx0 : dx0 + cw] = mask[sy0 : sy0 + ch, sx0 : sx0 + cw]
    return out


def row_shear_mask(mask: np.ndarray, row_shifts: Sequence[int]) -> np.ndarray:
    """Pointwise row-shear rasterizer (same operation as wave_sway axis='x')."""
    h, w = mask.shape
    out = np.zeros((h, w), dtype=bool)
    for y in range(h):
        sh = int(row_shifts[y])
        if sh == 0:
            out[y] = mask[y]
        elif sh > 0 and sh < w:
            out[y, sh:] = mask[y, : w - sh]
        elif sh < 0 and -sh < w:
            out[y, : w + sh] = mask[y, -sh:]
    return out


def count_8conn_components(mask: np.ndarray) -> int:
    h, w = mask.shape
    visited = np.zeros((h, w), dtype=bool)
    ys, xs = np.nonzero(mask)
    total = 0
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if visited[y0, x0]:
            continue
        total += 1
        stack = [(y0, x0)]
        visited[y0, x0] = True
        while stack:
            cy, cx = stack.pop()
            for dy in (-1, 0, 1):
                ny = cy + dy
                if ny < 0 or ny >= h:
                    continue
                for dx in (-1, 0, 1):
                    if dy == 0 and dx == 0:
                        continue
                    nx = cx + dx
                    if 0 <= nx < w and mask[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        stack.append((ny, nx))
    return total


def evaluate_coverage_contract(
    *,
    canonical_region_mask: np.ndarray,
    actual_layer_mask: np.ndarray,
    oracle_kind: str,
    expected_mask: Optional[np.ndarray],
    intentional_void_mask: Optional[np.ndarray] = None,
    linked_backing_masks: Optional[Dict[str, np.ndarray]] = None,
    unlinked_backdrop_mask: Optional[np.ndarray] = None,
    reserve_kernel: str = "chebyshev",
    reserve_radius: int = 1,
    min_retained_ratio: float = 0.25,
    min_retained_px: int = 8,
    layer_allow_holes: bool = False,
    explicit_protected_contract: bool = True,
) -> Dict[str, Any]:
    """Reference Wave 0 Motion Coverage Integrity evaluator obeying OD-17, OD-21, OD-22, OD-25."""
    base_mask = canonical_region_mask.astype(bool)
    if intentional_void_mask is not None:
        base_mask = base_mask & (~intentional_void_mask.astype(bool))
    orig_area = int(base_mask.sum())
    protected_rest = erode_mask(base_mask, reserve_kernel, reserve_radius)
    if intentional_void_mask is not None:
        protected_rest = protected_rest & (~intentional_void_mask.astype(bool))
    retained_area = int(protected_rest.sum())
    retained_ratio = round(retained_area / orig_area, 4) if orig_area > 0 else 0.0

    meta = {
        "oracle_kind": oracle_kind,
        "reserve_kernel": reserve_kernel,
        "reserve_radius": reserve_radius,
        "original_protected_area_px": orig_area,
        "retained_area_px": retained_area,
        "retained_area_ratio": retained_ratio,
        "layer_allow_holes": layer_allow_holes,
        "explicit_protected_contract": explicit_protected_contract,
    }

    # Rule: vacuous or over-eroded protected mask MUST return INDETERMINATE, never PASS
    if retained_area == 0 or retained_area < min_retained_px or retained_ratio < min_retained_ratio:
        return {
            **meta,
            "status": "INDETERMINATE",
            "tier": "indeterminate",
            "reason": "vacuous_or_over_eroded_protected_mask",
            "layer_missing_px": None,
            "backed_px": None,
            "unintended_exposure_px": None,
        }

    # Rule: unsupported / missing correspondence returns INDETERMINATE
    if oracle_kind == "UNSUPPORTED" or expected_mask is None:
        return {
            **meta,
            "status": "INDETERMINATE",
            "tier": "indeterminate",
            "reason": "correspondence_unavailable",
            "layer_missing_px": None,
            "backed_px": None,
            "unintended_exposure_px": None,
        }

    # Rule: renderer-identical pointwise warp is SELF_REFERENTIAL -> forbidden for Tier 2
    if oracle_kind == "SELF_REFERENTIAL":
        missing = expected_mask.astype(bool) & (~actual_layer_mask.astype(bool))
        return {
            **meta,
            "status": "SELF_REFERENTIAL_DIAGNOSTIC_ONLY",
            "tier": "tier3_advisory_forbidden_for_tier2",
            "reason": "monotone_pointwise_warp_tautology",
            "layer_missing_px": int(missing.sum()),
            "backed_px": 0,
            "unintended_exposure_px": int(missing.sum()),
        }

    # Valid independent expected mask comparison
    exp = expected_mask.astype(bool)
    act = actual_layer_mask.astype(bool)
    layer_missing = exp & (~act)
    layer_missing_px = int(layer_missing.sum())

    # Semantic backing resolution (OD-22): ONLY explicitly linked backing layers qualify!
    backing_union = np.zeros_like(layer_missing, dtype=bool)
    backing_attribution: Dict[str, int] = {}
    if linked_backing_masks:
        for bname, bmask in linked_backing_masks.items():
            covered = layer_missing & bmask.astype(bool)
            cnt = int(covered.sum())
            if cnt > 0:
                backing_attribution[bname] = cnt
            backing_union |= covered

    backed_px = int((layer_missing & backing_union).sum())
    unintended = layer_missing & (~backing_union)
    unintended_px = int(unintended.sum())

    # Unrelated backdrop check (explicitly NOT valid backing; recorded for diagnostics)
    unrelated_backdrop_overlap_px = (
        int((unintended & unlinked_backdrop_mask.astype(bool)).sum())
        if unlinked_backdrop_mask is not None
        else 0
    )

    ys, xs = np.nonzero(unintended)
    sample_coords = [[int(x), int(y)] for x, y in zip(xs[:16].tolist(), ys[:16].tolist())]

    # Severity determination: explicit contract overrides layer_allow_holes!
    if unintended_px == 0:
        status = "PASS_BACKED" if (layer_missing_px > 0 and backed_px == layer_missing_px) else "PASS"
        tier = "pass"
    elif explicit_protected_contract:
        status = "TIER2_FAIL"
        tier = "tier2_contracts"
    elif layer_allow_holes:
        status = "PASS_UNPROTECTED_ALLOWED"
        tier = "pass"
    else:
        status = "TIER3_ADVISORY"
        tier = "tier3_heuristics"

    return {
        **meta,
        "status": status,
        "tier": tier,
        "layer_missing_px": layer_missing_px,
        "backed_px": backed_px,
        "backing_attribution": backing_attribution,
        "unintended_exposure_px": unintended_px,
        "unrelated_backdrop_overlap_px": unrelated_backdrop_overlap_px,
        "sample_coords": sample_coords,
    }


def run_all_fixtures(out_dir: Optional[Path] = None) -> Dict[str, Any]:
    h, w = 64, 64
    results: Dict[str, Any] = {}

    # Shared base solid 24x24 square at [16..40, 16..40]
    sq_rest = np.zeros((h, w), dtype=bool)
    sq_rest[16:40, 16:40] = True
    sq_prot_r1 = erode_mask(sq_rest, "chebyshev", 1)

    # (a) Rigid object that legitimately translates (+6, +2)
    sq_trans = shift_mask(sq_rest, 6, 2)
    fixed_coord_false_holes = int((sq_prot_r1 & (~sq_trans)).sum())
    exp_a = shift_mask(sq_prot_r1, 6, 2)
    res_a = evaluate_coverage_contract(
        canonical_region_mask=sq_rest,
        actual_layer_mask=sq_trans,
        oracle_kind="RIGID_BULK_TRANSPORT",
        expected_mask=exp_a,
        reserve_radius=1,
    )
    res_a["fixed_coord_naive_false_positive_px"] = fixed_coord_false_holes
    res_a["fixture_passed"] = (res_a["status"] == "PASS" and res_a["unintended_exposure_px"] == 0 and fixed_coord_false_holes > 0)
    results["a_rigid_translation"] = res_a

    # (b) Real injected 3x3 (9px) hole introduced AFTER independent expected footprint generation
    sq_trans_hole = sq_trans.copy()
    sq_trans_hole[28:31, 30:33] = False  # strictly inside translated interior [23..45, 19..41]
    res_b = evaluate_coverage_contract(
        canonical_region_mask=sq_rest,
        actual_layer_mask=sq_trans_hole,
        oracle_kind="RIGID_BULK_TRANSPORT",
        expected_mask=exp_a,
        reserve_radius=1,
    )
    res_b["fixture_passed"] = (res_b["status"] == "TIER2_FAIL" and res_b["unintended_exposure_px"] == 9)
    results["b_injected_hole_after_oracle"] = res_b

    # (c) Intentional negative space (6x6 authored window inside square)
    void_mask = np.zeros((h, w), dtype=bool)
    void_mask[25:31, 25:31] = True
    sq_with_void_rest = sq_rest & (~void_mask)
    sq_with_void_trans = shift_mask(sq_with_void_rest, 6, 2)
    prot_c = erode_mask(sq_with_void_rest, "chebyshev", 1) & (~void_mask)
    exp_c = shift_mask(prot_c, 6, 2)
    res_c = evaluate_coverage_contract(
        canonical_region_mask=sq_rest,
        actual_layer_mask=sq_with_void_trans,
        oracle_kind="RIGID_BULK_TRANSPORT",
        expected_mask=exp_c,
        intentional_void_mask=void_mask,
        reserve_radius=1,
    )
    res_c["fixture_passed"] = (res_c["status"] == "PASS" and res_c["unintended_exposure_px"] == 0)
    results["c_intentional_negative_space"] = res_c

    # (d) Valid explicitly linked underpainting covering the 9px foreground loss
    linked_underpaint = np.zeros((h, w), dtype=bool)
    linked_underpaint[22:42, 24:44] = True
    res_d = evaluate_coverage_contract(
        canonical_region_mask=sq_rest,
        actual_layer_mask=sq_trans_hole,
        oracle_kind="RIGID_BULK_TRANSPORT",
        expected_mask=exp_a,
        linked_backing_masks={"canopy_underpaint": linked_underpaint},
        reserve_radius=1,
    )
    res_d["fixture_passed"] = (
        res_d["status"] == "PASS_BACKED"
        and res_d["layer_missing_px"] == 9
        and res_d["backed_px"] == 9
        and res_d["unintended_exposure_px"] == 0
    )
    results["d_valid_linked_underpainting"] = res_d

    # (e) Unrelated opaque sky/ground backdrop (100% opaque composite, NOT linked backing)
    opaque_sky = np.ones((h, w), dtype=bool)
    res_e = evaluate_coverage_contract(
        canonical_region_mask=sq_rest,
        actual_layer_mask=sq_trans_hole,
        oracle_kind="RIGID_BULK_TRANSPORT",
        expected_mask=exp_a,
        linked_backing_masks={},
        unlinked_backdrop_mask=opaque_sky,
        reserve_radius=1,
    )
    res_e["composite_alpha_all_opaque"] = bool((sq_trans_hole | opaque_sky).all())
    res_e["fixture_passed"] = (
        res_e["status"] == "TIER2_FAIL"
        and res_e["unintended_exposure_px"] == 9
        and res_e["unrelated_backdrop_overlap_px"] == 9
        and res_e["composite_alpha_all_opaque"]
    )
    results["e_unrelated_opaque_backdrop"] = res_e

    # (f) Protected subregion inside a layer with allow_holes=True
    # Two 2x2 (4px) holes: one inside protected_subregion [18..30, 18..30], one outside [34..38, 34..38]
    layer_f = sq_rest.copy()
    layer_f[22:24, 22:24] = False  # inside protected subregion
    layer_f[35:37, 35:37] = False  # outside protected subregion (allowed!)
    sub_prot = np.zeros((h, w), dtype=bool)
    sub_prot[18:30, 18:30] = True
    exp_f_prot = erode_mask(sub_prot, "chebyshev", 1)
    res_f_prot = evaluate_coverage_contract(
        canonical_region_mask=sub_prot,
        actual_layer_mask=layer_f,
        oracle_kind="RIGID_BULK_TRANSPORT",
        expected_mask=exp_f_prot,
        reserve_radius=1,
        layer_allow_holes=True,
        explicit_protected_contract=True,
    )
    sub_unprot = np.zeros((h, w), dtype=bool)
    sub_unprot[32:40, 32:40] = True
    exp_f_unprot = erode_mask(sub_unprot, "chebyshev", 1)
    res_f_unprot = evaluate_coverage_contract(
        canonical_region_mask=sub_unprot,
        actual_layer_mask=layer_f,
        oracle_kind="RIGID_BULK_TRANSPORT",
        expected_mask=exp_f_unprot,
        reserve_radius=1,
        layer_allow_holes=True,
        explicit_protected_contract=False,
    )
    results["f_allow_holes_precedence"] = {
        "protected_subregion_result": res_f_prot,
        "unprotected_region_result": res_f_unprot,
        "fixture_passed": (
            res_f_prot["status"] == "TIER2_FAIL"
            and res_f_prot["unintended_exposure_px"] == 4
            and res_f_unprot["status"] == "PASS_UNPROTECTED_ALLOWED"
            and res_f_unprot["unintended_exposure_px"] == 4
        ),
    }

    # (g) Unsupported or ambiguous deformation mapping -> INDETERMINATE
    res_g = evaluate_coverage_contract(
        canonical_region_mask=sq_rest,
        actual_layer_mask=sq_trans_hole,
        oracle_kind="UNSUPPORTED",
        expected_mask=None,
        reserve_radius=1,
    )
    res_g["fixture_passed"] = (res_g["status"] == "INDETERMINATE")
    results["g_unsupported_mapping_indeterminate"] = res_g

    # (h) Multi-part continuous assembly: children move differentially (-3px / +3px), opening a real seam,
    #     while assembly bulk transform is (+2, 0).
    child_l_rest = np.zeros((h, w), dtype=bool)
    child_r_rest = np.zeros((h, w), dtype=bool)
    child_l_rest[14:46, 12:30] = True
    child_r_rest[14:46, 28:46] = True  # 2px rest overlap at x=28..29
    assembly_rest = child_l_rest | child_r_rest
    # Bulk transform (+2, 0) + differential child shifts (-3, 0) and (+3, 0)
    child_l_moved = shift_mask(child_l_rest, 2 - 3, 0)  # net -1 -> x=11..29
    child_r_moved = shift_mask(child_r_rest, 2 + 3, 0)  # net +5 -> x=33..51 -> 4px seam gap at x=29..32!
    actual_union = child_l_moved | child_r_moved

    # Naive child-warped expected mask (WRONG: inherits the seam!)
    naive_child_exp = shift_mask(erode_mask(child_l_rest, "chebyshev", 1), -1, 0) | shift_mask(
        erode_mask(child_r_rest, "chebyshev", 1), 5, 0
    )
    naive_missing_px = int((naive_child_exp & (~actual_union)).sum())

    # Valid bulk-transported united-assembly expected mask (r=4 contour reserve <= 3px diff + 1px margin)
    asm_prot_r4 = erode_mask(assembly_rest, "chebyshev", 4)
    bulk_exp_h = shift_mask(asm_prot_r4, 2, 0)
    res_h = evaluate_coverage_contract(
        canonical_region_mask=assembly_rest,
        actual_layer_mask=actual_union,
        oracle_kind="ASSEMBLY_BULK_TRANSPORT",
        expected_mask=bulk_exp_h,
        reserve_radius=4,
    )
    res_h["naive_child_warped_missing_px"] = naive_missing_px
    res_h["fixture_passed"] = (
        naive_missing_px == 0
        and res_h["status"] == "TIER2_FAIL"
        and res_h["unintended_exposure_px"] > 0
    )
    results["h_multipart_assembly_bulk_vs_child"] = res_h

    # (i) Single-part non-rigid deformation (RC-01 exact toy wave: round(5 * sin(2*pi*y/4)))
    #     Shows renderer-identical pointwise warp is SELF_REFERENTIAL (0 missing by monotone tautology),
    #     while independent connectivity/topology oracle catches the catastrophic shearing!
    block_i = np.zeros((h, w), dtype=bool)
    block_i[16:40, 20:44] = True
    shifts_i = [int(round(5.0 * math.sin(2.0 * math.pi * y / 4.0))) for y in range(h)]
    warped_actual_i = row_shear_mask(block_i, shifts_i)
    warped_prot_same_op = row_shear_mask(erode_mask(block_i, "chebyshev", 1), shifts_i)
    res_i_selfref = evaluate_coverage_contract(
        canonical_region_mask=block_i,
        actual_layer_mask=warped_actual_i,
        oracle_kind="SELF_REFERENTIAL",
        expected_mask=warped_prot_same_op,
        reserve_radius=1,
    )
    # Independent topology & bulk-envelope diagnostic
    rest_cc = count_8conn_components(block_i)
    warped_cc = count_8conn_components(warped_actual_i)
    max_adj_row_jump = max(abs(shifts_i[y + 1] - shifts_i[y]) for y in range(16, 39))
    max_span_row_diff = max(shifts_i[16:40]) - min(shifts_i[16:40])
    # Independent swept/unwarped bulk reference catches interior loss when bulk motion is 0
    res_i_bulk = evaluate_coverage_contract(
        canonical_region_mask=block_i,
        actual_layer_mask=warped_actual_i,
        oracle_kind="INDEPENDENT_ZERO_BULK_CONTINUITY",
        expected_mask=erode_mask(block_i, "chebyshev", 2),
        reserve_radius=2,
    )
    results["i_single_part_nonrigid_tautology"] = {
        "max_adjacent_row_shift_px": max_adj_row_jump,
        "max_peak_to_trough_shift_px": max_span_row_diff,
        "pointwise_self_referential_result": res_i_selfref,
        "independent_topology_components": {"rest": rest_cc, "warped": warped_cc, "sheared_apart": warped_cc > rest_cc},
        "independent_bulk_continuity_result": res_i_bulk,
        "fixture_passed": (
            res_i_selfref["layer_missing_px"] == 0
            and res_i_selfref["status"] == "SELF_REFERENTIAL_DIAGNOSTIC_ONLY"
            and max_adj_row_jump == 5
            and max_span_row_diff == 10
            and res_i_bulk["unintended_exposure_px"] > 0
        ),
    }

    # (j) Morphological-closing negative controls (RC-01):
    #     j1: Intentional 2px narrow opening erased by r=2 (5x5) closing -> false alarm!
    #     j2: Two separate adjacent objects (2px apart) falsely bridged by r=2 closing!
    #     j3: Wide 6px interior tear missed by r=1 (3x3) closing!
    j1_img = np.zeros((h, w), dtype=bool)
    j1_img[16:40, 16:40] = True
    j1_img[22:34, 27:29] = False  # intentional 2px vertical slit
    j1_closed_r2 = morph_close(j1_img, "chebyshev", 2)
    j1_erased_opening_px = int((j1_closed_r2 & (~j1_img)).sum())

    j2_img = np.zeros((h, w), dtype=bool)
    j2_img[16:40, 14:26] = True  # object A
    j2_img[16:40, 28:40] = True  # object B (2px separation at x=26..27)
    j2_closed_r2 = morph_close(j2_img, "chebyshev", 2)
    j2_cc_before = count_8conn_components(j2_img)
    j2_cc_after = count_8conn_components(j2_closed_r2)
    j2_bridged_px = int((j2_closed_r2 & (~j2_img)).sum())

    j3_img = np.zeros((h, w), dtype=bool)
    j3_img[12:52, 12:52] = True
    j3_img[24:36, 26:32] = False  # real 6x12 interior tear (72px)
    j3_closed_r1 = morph_close(j3_img, "chebyshev", 1)
    j3_detected_by_r1 = int((j3_closed_r1 & (~j3_img)).sum())

    results["j_morph_closing_negative_controls"] = {
        "j1_intentional_narrow_opening_erased_px": j1_erased_opening_px,
        "j2_separate_objects_cc_before_after": [j2_cc_before, j2_cc_after],
        "j2_false_bridge_px": j2_bridged_px,
        "j3_wide_6px_tear_actual_px": 72,
        "j3_detected_by_r1_closing_px": j3_detected_by_r1,
        "verdict": "MORPHOLOGICAL_CLOSING_NOT_NORMATIVE_EXPERIMENTAL_ONLY",
        "fixture_passed": (
            j1_erased_opening_px > 0
            and j2_cc_before == 2
            and j2_cc_after == 1
            and j3_detected_by_r1 < 72
        ),
    }

    # (k) Contour-reserve vacuous-mask control: thin 4px stem under r=2 erosion -> 0 retained px -> INDETERMINATE!
    thin_stem = np.zeros((h, w), dtype=bool)
    thin_stem[16:40, 30:34] = True  # 4x24 = 96px
    res_k_empty = evaluate_coverage_contract(
        canonical_region_mask=thin_stem,
        actual_layer_mask=thin_stem,
        oracle_kind="RIGID_BULK_TRANSPORT",
        expected_mask=erode_mask(thin_stem, "chebyshev", 2),
        reserve_radius=2,
    )
    thin_5px = np.zeros((h, w), dtype=bool)
    thin_5px[16:40, 30:35] = True  # 5x24 = 120px -> r=2 retains only 1x20 = 20px (16.7% < 25%!)
    res_k_low_ratio = evaluate_coverage_contract(
        canonical_region_mask=thin_5px,
        actual_layer_mask=thin_5px,
        oracle_kind="RIGID_BULK_TRANSPORT",
        expected_mask=erode_mask(thin_5px, "chebyshev", 2),
        reserve_radius=2,
        min_retained_ratio=0.25,
    )
    results["k_contour_reserve_vacuous_mask"] = {
        "empty_mask_case": res_k_empty,
        "low_retained_ratio_case": res_k_low_ratio,
        "fixture_passed": (
            res_k_empty["status"] == "INDETERMINATE"
            and res_k_empty["retained_area_px"] == 0
            and res_k_low_ratio["status"] == "INDETERMINATE"
            and res_k_low_ratio["retained_area_ratio"] < 0.25
        ),
    }

    all_passed = all(v["fixture_passed"] for v in results.values())

    # Optional visual diagnostic strip for fixtures (h) and (i)
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        # Render fixture (h) tear overlay (green=actual children, red=caught tear!)
        ov_h = np.zeros((h, w, 4), dtype=np.uint8)
        ov_h[..., 3] = 255
        ov_h[..., :3] = (20, 24, 34)
        ov_h[actual_union, :3] = (70, 190, 95)
        tear_h = bulk_exp_h & (~actual_union)
        ov_h[tear_h, :3] = (255, 45, 55)
        Image.fromarray(ov_h, mode="RGBA").resize((w * 4, h * 4), Image.Resampling.NEAREST).save(
            out_dir / "fixture_h_assembly_tear_4x.png"
        )
        # Render fixture (i) non-rigid shear (cyan=warped strips, red=lost bulk continuity)
        ov_i = np.zeros((h, w, 4), dtype=np.uint8)
        ov_i[..., 3] = 255
        ov_i[..., :3] = (20, 24, 34)
        ov_i[warped_actual_i, :3] = (60, 210, 230)
        lost_i = erode_mask(block_i, "chebyshev", 2) & (~warped_actual_i)
        ov_i[lost_i, :3] = (255, 50, 120)
        Image.fromarray(ov_i, mode="RGBA").resize((w * 4, h * 4), Image.Resampling.NEAREST).save(
            out_dir / "fixture_i_nonrigid_tautology_4x.png"
        )

    return {
        "schema": "pixelsmith-wave0-coverage-fixtures/1.4.2",
        "script_version": SCRIPT_VERSION,
        "fixture_count": len(results),
        "all_fixtures_passed": all_passed,
        "fixtures": results,
    }


def main() -> None:
    root = Path("d:/pixelsmith")
    vis_dir = root / "out/wave0_forensics/coverage_fixtures"
    report = run_all_fixtures(out_dir=vis_dir)
    out_p = root / "out/wave0_forensics/wave0_coverage_fixtures.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    docs_p = root / "docs/plans/wave0/wave0_coverage_fixtures.json"
    docs_p.parent.mkdir(parents=True, exist_ok=True)
    docs_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"=== WAVE 0 COVERAGE FIXTURES (a..k): {sum(1 for v in report['fixtures'].values() if v['fixture_passed'])}/{report['fixture_count']} PASSED ===")
    for k, v in report["fixtures"].items():
        status = v.get("status", "COMPOSITE")
        print(f"  {k:40s} passed={str(v['fixture_passed']):5s}  status={status}")
    print("Wrote:", out_p, "and", docs_p)


if __name__ == "__main__":
    main()
