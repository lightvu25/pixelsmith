"""Wave 3 (System C) — Four-Tier Epistemic Quality Assurance Engine (`pixelsmith-qa-report/1`).

Strictly separates four independent epistemic tiers:
  - Tier 1 (`tier1_invariants`): Deterministic invariants (PASS | FAIL)
  - Tier 2 (`tier2_contracts`): Authoritative contracts (PASS | FAIL | INDETERMINATE)
  - Tier 3 (`tier3_heuristics`): Calibrated visual heuristics (PASS | WARNING | INDETERMINATE)
  - Tier 4 (`tier4_artistic`): Human artistic acceptance (PENDING_HUMAN_REVIEW | PASS | FAIL)

Never collapses missing contracts into PASS or FAIL; always records explicit INDETERMINATE
reasons and audits spec/CLI check overrides (`overridden_checks`).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .anatomy import (
    AnatomySpec,
    SpecError,
    check_anatomy_f0,
    connected_components_mask,
)
from .anim import DEFAULT_CHECKS, STYLE_CHECKS, AnimSpec, ResolvedFrame
from .animlint import lint_animation
from .grid import Grid
from .layers import LayersSpec, check_layers_f0, compute_composite_stack
from .lint import lint_grid
from .palette import CHARSET, to_hex
from .provenance import (
    LINEAGE_EMPTY,
    LINEAGE_LOCAL_DEFORM,
    LINEAGE_MASTER_DISPLACED,
    LINEAGE_MASTER_RIGID,
    LINEAGE_PATCH_COPY,
    LINEAGE_PATCH_PAINT,
    LINEAGE_PATCH_RECOLOR,
    LINEAGE_UNDERPAINT_REVEAL,
    LINEAGE_UNKNOWN,
    LINEAGE_VFX_SMEAR,
    BuildOpTable,
    _frame_composite_lineage,
)
from .repair import verify_repair_scope
from .visual_plan import verify_master_acceptance

QA_REPORT_SCHEMA = "pixelsmith-qa-report/1"

_TIER1_CODES = {
    "lock-invalidated",
    "layer-composite-mismatch",
    "frame0-ownership-mismatch",
    "frame0-layer-composite-mismatch",
    "provenance-unknown-opaque",
    "unowned-pixels",
    "unowned-segments",
    "missing-frame-parts",
    "palette-too-large",
    "empty",
    "empty-sprite",
    "deform-hole-created",
}

_TIER2_CODES = {
    "material-color-violation",
    "material-deform-violation",
    "deform-connectivity-broken",
    "motion-layer-collision",
    "motion-out-of-bounds",
    "grip-contact-insufficient",
    "repair-scope-violation",
    "downstream-base-regression",
    "joint-disconnected",
    "joint-contact-insufficient",
    "forbidden-contact",
    "pin-violation",
    "underpaint-gap",
    "underpaint-coverage-gap",
    "unrestored-hole",
    "area-drift",
    "part-split",
    "part-disconnected",
    "mirror-asymmetry",
    "seam-break",
    "ownership-swap-anomaly",
    "dynamic-detail-unanimated",
    "static-detail-drift",
}


def _luminance_lut(palette: Sequence[Tuple[int, int, int]]) -> np.ndarray:
    if not palette:
        return np.zeros((0,), dtype=np.float64)
    arr = np.array(palette, dtype=np.float64)
    return 0.2126 * arr[:, 0] + 0.7152 * arr[:, 1] + 0.0722 * arr[:, 2]


def _orphan_mask_8conn(data: np.ndarray) -> np.ndarray:
    """Boolean mask of opaque pixels having zero 8-connected neighbors of the exact same color.

    Matches pixel-art curve discipline (same 8-conn definition as `lint.py` so diagonal lines
    and curved outlines are never false-positived as 1px orphans).
    """
    op = data >= 0
    if not op.any():
        return np.zeros_like(op)
    h, w = data.shape
    pad = np.pad(data, 1, constant_values=-999)
    same = np.zeros_like(op)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            same |= pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w] == data
    return op & (~same)


def _intentional_1px_set(visual_plan: Optional[Dict[str, Any]]) -> Set[Tuple[int, int]]:
    out: Set[Tuple[int, int]] = set()
    if not visual_plan:
        return out
    for item in visual_plan.get("pixel_grammar", {}).get("intentional_1px") or []:
        for pt in item.get("coords") or []:
            out.add((int(pt[0]), int(pt[1])))
    for dh in visual_plan.get("detail_hierarchy") or []:
        if dh.get("scale") == "micro":
            for pt in dh.get("coords") or []:
                out.add((int(pt[0]), int(pt[1])))
    return out


def _is_exempt_micro_or_pulse_pixel(
    px: int,
    py: int,
    *,
    w: int,
    h: int,
    exempt_1px: Set[Tuple[int, int]],
    lin: Optional[Any] = None,
    op_table: Optional[BuildOpTable] = None,
) -> bool:
    """Return True if pixel `(px, py)` is an intentional 1px/micro detail (matching root origin) or `motion:pixel_pulse`."""
    if (px, py) in exempt_1px:
        return True
    if lin is not None:
        rx, ry = int(lin.root_origin_xy[py, px, 0]), int(lin.root_origin_xy[py, px, 1])
        if 0 <= rx < w and 0 <= ry < h and (rx, ry) in exempt_1px:
            return True
        if op_table is not None:
            oid = int(lin.op_id_grid[py, px])
            rec = op_table.get(oid) if oid > 0 else None
            if rec is not None and rec.op_kind == "motion:pixel_pulse":
                return True
    return False


def _check_detail_hierarchy_shallow(
    visual_plan: Optional[Dict[str, Any]],
    *,
    canvas_w: int,
    canvas_h: int,
) -> List[Dict[str, Any]]:
    """Tier-3 adaptive advisory: warn only when explicit `detail_hierarchy` on >=48x48 non-flat/non-minimal art has only primary entries."""
    if not visual_plan:
        return []
    dh = visual_plan.get("detail_hierarchy")
    if not isinstance(dh, list) or not dh:
        return []
    if canvas_w < 48 or canvas_h < 48:
        return []
    if (visual_plan.get("form") or {}).get("mode") == "flat_cel":
        return []
    if bool((visual_plan.get("pixel_grammar") or {}).get("minimal_style", False)):
        return []
    scales = {str(d.get("scale", "")) for d in dh}
    if scales == {"primary"}:
        return [{
            "level": "warn",
            "tier": "tier3_heuristics",
            "code": "detail-hierarchy-shallow",
            "canvas": [int(canvas_w), int(canvas_h)],
            "scales": sorted(scales),
            "message": (
                f"visual_plan.detail_hierarchy on {canvas_w}x{canvas_h} asset declares only 'primary' scale; "
                "consider adding secondary/tertiary/micro structural details where appropriate."
            ),
        }]
    return []


def _emissive_or_vfx_chars(visual_plan: Optional[Dict[str, Any]]) -> Set[int]:
    chars: Set[int] = set()
    if not visual_plan:
        return chars
    for mdef in (visual_plan.get("materials") or {}).values():
        if mdef.get("surface_class") in ("emissive", "vfx"):
            for ch in mdef.get("palette_chars") or []:
                pos = CHARSET.find(ch)
                if pos >= 0:
                    chars.add(pos)
    return chars


# ---------------------------------------------------------------------------
# New Tier-2 Contract Validators
# ---------------------------------------------------------------------------


def check_material_colors(
    grid: Grid,
    visual_plan: Optional[Dict[str, Any]],
    *,
    part_grid: Optional[np.ndarray] = None,
    part_names: Optional[Sequence[str]] = None,
    frame_id: str = "master",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Tier-2: Validate part pixels against `visual_plan.materials` allowed palette ramps."""
    if visual_plan is None:
        return [], [{"check": "material-color-violation", "tier": "tier2_contracts", "reason": "missing visual_plan.json"}]
    mats = visual_plan.get("materials") or {}
    if not mats:
        return [], [{"check": "material-color-violation", "tier": "tier2_contracts", "reason": "visual_plan.materials is empty"}]

    # Build part -> union of allowed palette indices
    part_allowed: Dict[str, Set[int]] = {}
    for _mid, mdef in mats.items():
        allowed_idx = {CHARSET.find(ch) for ch in mdef["palette_chars"] if CHARSET.find(ch) >= 0}
        for pname in mdef.get("assigned_parts") or []:
            part_allowed.setdefault(pname, set()).update(allowed_idx)

    if not part_allowed:
        # Global union check when no per-part material assignment exists
        all_allowed = set()
        for mdef in mats.values():
            all_allowed.update(CHARSET.find(ch) for ch in mdef["palette_chars"] if CHARSET.find(ch) >= 0)
        op = grid.data >= 0
        ys, xs = np.nonzero(op)
        bad_coords = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist()) if int(grid.data[y, x]) not in all_allowed]
        if not bad_coords:
            return [], []
        return [{
            "level": "fail",
            "tier": "tier2_contracts",
            "code": "material-color-violation",
            "frame": frame_id,
            "coords": bad_coords,
            "count": len(bad_coords),
            "message": f"{frame_id}: {len(bad_coords)} pixel(s) outside declared visual_plan.materials palette ramps.",
        }], []

    if part_grid is None or part_names is None:
        return [], [{
            "check": "material-color-violation",
            "tier": "tier2_contracts",
            "reason": "materials declare assigned_parts but no anatomy .parts grid was supplied",
        }]

    findings: List[Dict[str, Any]] = []
    name_to_idx = {n: i for i, n in enumerate(part_names)}
    for pname, allowed_set in sorted(part_allowed.items()):
        pidx = name_to_idx.get(pname)
        if pidx is None:
            continue
        pmask = (part_grid == pidx) & (grid.data >= 0)
        if not pmask.any():
            continue
        ys, xs = np.nonzero(pmask)
        bad_pts: List[Tuple[int, int]] = []
        bad_chars: Set[str] = set()
        for py, px in zip(ys.tolist(), xs.tolist()):
            c = int(grid.data[py, px])
            if c not in allowed_set:
                bad_pts.append((px, py))
                bad_chars.add(CHARSET[c])
        if bad_pts:
            findings.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "material-color-violation",
                "frame": frame_id,
                "part": pname,
                "offending_chars": sorted(bad_chars),
                "coords": bad_pts,
                "count": len(bad_pts),
                "message": (
                    f"{frame_id} part {pname!r}: {len(bad_pts)} pixel(s) use forbidden color(s) "
                    f"{','.join(sorted(bad_chars))} outside material ramp (e.g. {bad_pts[:6]})."
                ),
            })
    return findings, []


def check_grip_contracts(
    part_grid: Optional[np.ndarray],
    part_names: Optional[Sequence[str]],
    grip_contracts: Optional[Sequence[Dict[str, Any]]],
    *,
    frame_id: str = "master",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Tier-2: Validate weapon/prop grip contact beyond 1px corner touch."""
    if not grip_contracts:
        return [], [{"check": "grip-contact-insufficient", "tier": "tier2_contracts", "reason": "no grip_contracts declared"}]
    if part_grid is None or part_names is None:
        return [], [{"check": "grip-contact-insufficient", "tier": "tier2_contracts", "reason": "no anatomy parts grid"}]

    name_to_idx = {n: i for i, n in enumerate(part_names)}
    findings: List[Dict[str, Any]] = []
    for gc in grip_contracts:
        hand_p = str(gc["hand_part"])
        prop_p = str(gc["prop_part"])
        min_edges = int(gc.get("min_contact_edges", 2))
        if hand_p not in name_to_idx or prop_p not in name_to_idx:
            continue
        mh = part_grid == name_to_idx[hand_p]
        mp = part_grid == name_to_idx[prop_p]
        if not mh.any() or not mp.any():
            findings.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "grip-contact-insufficient",
                "frame": frame_id,
                "parts": [hand_p, prop_p],
                "contact_edges_4": 0,
                "required_edges_4": min_edges,
                "message": f"{frame_id}: grip ({hand_p} <-> {prop_p}) missing part pixels.",
            })
            continue
        # 4-connected edge count (rejects 1px diagonal-only corner touch!)
        e4 = (
            int((mh[:, :-1] & mp[:, 1:]).sum())
            + int((mp[:, :-1] & mh[:, 1:]).sum())
            + int((mh[:-1, :] & mp[1:, :]).sum())
            + int((mp[:-1, :] & mh[1:, :]).sum())
        )
        if e4 < min_edges:
            ys, xs = np.nonzero(mp)
            sample = [(int(xs[0]), int(ys[0]))] if len(xs) else []
            findings.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "grip-contact-insufficient",
                "frame": frame_id,
                "parts": [hand_p, prop_p],
                "contact_edges_4": e4,
                "required_edges_4": min_edges,
                "coords": sample,
                "message": (
                    f"{frame_id}: grip ({hand_p} <-> {prop_p}) has only {e4} 4-connected contact edge(s) "
                    f"(required >= {min_edges}; diagonal-only 1px touch is insufficient)."
                ),
            })
    return findings, []


# ---------------------------------------------------------------------------
# New Tier-3 Calibrated Heuristic Signals
# ---------------------------------------------------------------------------


def check_static_orphans_with_contract(
    grid: Grid,
    visual_plan: Optional[Dict[str, Any]],
    *,
    part_grid: Optional[np.ndarray] = None,
    part_names: Optional[Sequence[str]] = None,
    frame_id: str = "master",
) -> List[Dict[str, Any]]:
    """Tier-3: Detect 1px isolated pixels while honoring `visual_plan.pixel_grammar.intentional_1px`."""
    orph = _orphan_mask_8conn(grid.data)
    if not orph.any():
        return []
    exempt = _intentional_1px_set(visual_plan)
    ys, xs = np.nonzero(orph)
    flagged: List[Tuple[int, int]] = []
    by_part: Dict[str, List[Tuple[int, int]]] = {}
    for py, px in zip(ys.tolist(), xs.tolist()):
        if (px, py) in exempt:
            continue
        flagged.append((px, py))
        if part_grid is not None and part_names is not None:
            pi = int(part_grid[py, px])
            pname = part_names[pi] if 0 <= pi < len(part_names) else "unowned"
            by_part.setdefault(pname, []).append((px, py))
    if not flagged:
        return []
    if by_part:
        out: List[Dict[str, Any]] = []
        for pname, pts in sorted(by_part.items()):
            out.append({
                "level": "warn",
                "tier": "tier3_heuristics",
                "code": "part-local-orphan",
                "frame": frame_id,
                "part": pname,
                "coords": pts,
                "count": len(pts),
                "message": f"{frame_id} part {pname!r}: {len(pts)} unexempted 1px orphan(s) at {pts[:8]}.",
            })
        return out
    return [{
        "level": "warn",
        "tier": "tier3_heuristics",
        "code": "part-local-orphan",
        "frame": frame_id,
        "coords": flagged,
        "count": len(flagged),
        "message": f"{frame_id}: {len(flagged)} unexempted 1px orphan(s) at {flagged[:8]}.",
    }]


def check_shading_and_pillow(
    grid: Grid,
    visual_plan: Optional[Dict[str, Any]],
    *,
    frame_id: str = "master",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Tier-3: Check value gradient alignment against `light_dir` and symmetric pillow-shading."""
    if visual_plan is None:
        return [], [{"check": "shading-direction", "tier": "tier3_heuristics", "reason": "missing visual_plan.json"}]
    light_dir = str(visual_plan.get("palette_light", {}).get("light_dir", "none"))
    if light_dir in ("none", "ambient", "front", ""):
        return [], [{"check": "shading-direction", "tier": "tier3_heuristics", "reason": f"light_dir is {light_dir!r} (non-directional)"}]

    dir_vec = {
        "top-left": (-0.707, -0.707),
        "top-right": (0.707, -0.707),
        "top": (0.0, -1.0),
        "bottom": (0.0, 1.0),
        "side-left": (-1.0, 0.0),
        "side-right": (1.0, 0.0),
    }.get(light_dir)
    if dir_vec is None:
        return [], [{"check": "shading-direction", "tier": "tier3_heuristics", "reason": f"unsupported light_dir {light_dir!r}"}]

    op = grid.data >= 0
    if int(op.sum()) < 24:
        return [], []  # too small to compute meaningful directional shading gradient

    # Exclude 1px silhouette border (dark outline) and emissive/vfx colors
    pad = np.pad(op, 1, constant_values=False)
    interior = op & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    emissive = _emissive_or_vfx_chars(visual_plan)
    if emissive:
        for idx_c in emissive:
            interior = interior & (grid.data != idx_c)
    if int(interior.sum()) < 16:
        return [], []

    luma_lut = _luminance_lut(grid.palette)
    ys, xs = np.nonzero(interior)
    lumas = luma_lut[grid.data[ys, xs]]
    if float(np.std(lumas)) < 8.0:
        return [], []  # flat-cel single-value fill -> not a directional shading error

    cx, cy = float(xs.mean()), float(ys.mean())
    lx, ly = dir_vec
    proj = (xs.astype(np.float64) - cx) * lx + (ys.astype(np.float64) - cy) * ly
    q_hi = float(np.percentile(proj, 70))
    q_lo = float(np.percentile(proj, 30))
    lit_luma = float(lumas[proj >= q_hi].mean()) if (proj >= q_hi).any() else float(lumas.mean())
    shd_luma = float(lumas[proj <= q_lo].mean()) if (proj <= q_lo).any() else float(lumas.mean())

    findings: List[Dict[str, Any]] = []
    # Flag only strongly inverted lighting (shadow side significantly brighter than light side)
    if lit_luma + 22.0 < shd_luma:
        findings.append({
            "level": "warn",
            "tier": "tier3_heuristics",
            "code": "shading-direction",
            "frame": frame_id,
            "light_dir": light_dir,
            "lit_mean_luma": round(lit_luma, 1),
            "shadow_mean_luma": round(shd_luma, 1),
            "message": (
                f"{frame_id}: interior luminance opposes declared light_dir={light_dir!r} "
                f"(lit_side={lit_luma:.1f} vs shadow_side={shd_luma:.1f})."
            ),
        })

    # Pillow-shading: strong radial falloff (center >> outer ring) combined with near-zero directional bias
    dists = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2)
    r_inner = float(np.percentile(dists, 35))
    r_outer = float(np.percentile(dists, 75))
    center_luma = float(lumas[dists <= r_inner].mean())
    ring_luma = float(lumas[dists >= r_outer].mean())
    if (center_luma - ring_luma) >= 35.0 and abs(lit_luma - shd_luma) <= 4.0:
        findings.append({
            "level": "warn",
            "tier": "tier3_heuristics",
            "code": "pillow-shading",
            "frame": frame_id,
            "center_luma": round(center_luma, 1),
            "ring_luma": round(ring_luma, 1),
            "message": (
                f"{frame_id}: symmetric radial pillow-shading detected despite directional light_dir={light_dir!r} "
                f"(center={center_luma:.1f}, ring={ring_luma:.1f}, dir_bias={lit_luma - shd_luma:+.1f})."
            ),
        })
    return findings, []


def check_cluster_and_silhouette(
    grid: Grid,
    visual_plan: Optional[Dict[str, Any]],
    *,
    frame_id: str = "master",
    baseline_lone_ratio: Optional[float] = None,
    lin: Optional[Any] = None,
    op_table: Optional[BuildOpTable] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Tier-3: Pixel cluster coherence (lone-pixel / checkerboard density) and 1x silhouette readability."""
    op = grid.data >= 0
    n_op = int(op.sum())
    if n_op == 0:
        return [], {"opaque_px": 0, "lone_ratio": 0.0, "checker_2x2": 0, "fill_ratio": 0.0}

    exempt = _intentional_1px_set(visual_plan)
    orph = _orphan_mask_8conn(grid.data)
    if exempt or (lin is not None and op_table is not None):
        oys, oxs = np.nonzero(orph)
        for py, px in zip(oys.tolist(), oxs.tolist()):
            if _is_exempt_micro_or_pulse_pixel(
                px, py, w=grid.width, h=grid.height, exempt_1px=exempt, lin=lin, op_table=op_table
            ):
                orph[py, px] = False
    lone_cnt = int(orph.sum())
    lone_ratio = lone_cnt / float(n_op)

    # 2x2 alternating checkerboard count (A B / B A where A != B and all opaque)
    d = grid.data
    c00, c01, c10, c11 = d[:-1, :-1], d[:-1, 1:], d[1:, :-1], d[1:, 1:]
    chk = (c00 >= 0) & (c01 >= 0) & (c00 == c11) & (c01 == c10) & (c00 != c01)
    checker_cnt = int(chk.sum())

    bb = grid.bbox()
    fill_ratio = n_op / float((bb[2] - bb[0] + 1) * (bb[3] - bb[1] + 1)) if bb else 0.0
    comps = connected_components_mask(op, 8)

    dither_pol = (visual_plan or {}).get("pixel_grammar", {}).get("dither_policy", "none")
    max_lone = float((visual_plan or {}).get("pixel_grammar", {}).get("max_lone_px_ratio", 0.08))

    findings: List[Dict[str, Any]] = []
    if baseline_lone_ratio is not None:
        if lone_ratio > max(baseline_lone_ratio + 0.03, max_lone) and lone_cnt >= 4:
            findings.append({
                "level": "warn",
                "tier": "tier3_heuristics",
                "code": "cluster-anomaly",
                "frame": frame_id,
                "lone_ratio": round(lone_ratio, 4),
                "baseline_lone_ratio": round(baseline_lone_ratio, 4),
                "message": f"{frame_id}: isolated pixel ratio drifted {baseline_lone_ratio:.3f} -> {lone_ratio:.3f} ({lone_cnt}px).",
            })
    elif lone_ratio > max_lone and lone_cnt >= 6:
        findings.append({
            "level": "warn",
            "tier": "tier3_heuristics",
            "code": "cluster-anomaly",
            "frame": frame_id,
            "lone_ratio": round(lone_ratio, 4),
            "message": f"{frame_id}: noisy pixel clustering ({lone_cnt} lone px, {lone_ratio:.1%} > {max_lone:.1%}).",
        })

    if dither_pol == "none" and checker_cnt >= max(12, int(n_op * 0.08)):
        findings.append({
            "level": "warn",
            "tier": "tier3_heuristics",
            "code": "cluster-anomaly",
            "frame": frame_id,
            "checker_2x2": checker_cnt,
            "message": f"{frame_id}: {checker_cnt} mechanical 2x2 checkerboard tiles detected under dither_policy='none'.",
        })

    if fill_ratio > 0.94 and n_op >= 64:
        findings.append({
            "level": "warn",
            "tier": "tier3_heuristics",
            "code": "silhouette-readability-1x",
            "frame": frame_id,
            "fill_ratio": round(fill_ratio, 3),
            "message": f"{frame_id}: 1x silhouette is overly blocky (bbox fill {fill_ratio:.1%} > 94%; low negative space).",
        })

    metrics = {
        "opaque_px": n_op,
        "lone_px": lone_cnt,
        "lone_ratio": round(lone_ratio, 4),
        "checker_2x2": checker_cnt,
        "fill_ratio": round(fill_ratio, 3),
        "components_8": len(comps),
    }
    return findings, metrics


# ---------------------------------------------------------------------------
# Audit of Spec & CLI Check Overrides
# ---------------------------------------------------------------------------


def audit_overridden_checks(spec: AnimSpec, ignored_codes: Sequence[str] = ()) -> List[Dict[str, Any]]:
    """Surface any spec check relaxations or CLI --ignore flags as explicit audit records."""
    audits: List[Dict[str, Any]] = []
    style_defaults = STYLE_CHECKS.get(spec.style or "", {})
    # Keys where LOWER relaxes check vs keys where HIGHER relaxes check
    higher_relaxes = {"max_changed_ratio", "silhouette_tolerance", "baseline_tolerance", "centroid_tolerance", "seam_factor", "detached_tolerance", "max_step_px"}
    lower_relaxes = {"ease_check", "uniform_check", "detached_check", "pop_check", "min_frames", "ease_hold_factor"}
    for key, val in sorted(spec.checks.items()):
        base = float(style_defaults.get(key, DEFAULT_CHECKS.get(key, val)))
        relaxed = (key in higher_relaxes and val > base) or (key in lower_relaxes and val < base)
        if relaxed:
            audits.append({
                "source": "spec.checks",
                "key": key,
                "value": val,
                "default_value": base,
                "style": spec.style,
                "message": f"spec relaxes {key}={val} (default for style={spec.style!r} is {base})",
            })
    for code in sorted(set(ignored_codes)):
        audits.append({
            "source": "cli.--ignore",
            "key": code,
            "value": "ignored",
            "message": f"CLI ignored finding code {code!r}",
        })
    return audits


# ---------------------------------------------------------------------------
# Tier Aggregation Helpers
# ---------------------------------------------------------------------------


def _build_four_tier_report(
    *,
    subject: str,
    findings: List[Dict[str, Any]],
    indeterminate: List[Dict[str, Any]],
    overridden: List[Dict[str, Any]],
    tier4_record: Dict[str, Any],
    metrics: Dict[str, Any],
) -> Dict[str, Any]:
    t1_f = [f for f in findings if f.get("tier") == "tier1_invariants"]
    t2_f = [f for f in findings if f.get("tier") == "tier2_contracts"]
    t3_f = [f for f in findings if f.get("tier") == "tier3_heuristics"]

    t2_ind = [x for x in indeterminate if x.get("tier") == "tier2_contracts"]
    t3_ind = [x for x in indeterminate if x.get("tier") == "tier3_heuristics"]

    t1_state = "FAIL" if any(f.get("level") in ("fail", "warn") for f in t1_f) else "PASS"
    if any(f.get("level") in ("fail", "warn") for f in t2_f):
        t2_state = "FAIL"
    elif t2_ind:
        t2_state = "INDETERMINATE"
    else:
        t2_state = "PASS"

    if any(f.get("level") in ("fail", "warn") for f in t3_f):
        t3_state = "WARNING"
    elif t3_ind:
        t3_state = "INDETERMINATE"
    else:
        t3_state = "PASS"

    return {
        "schema": QA_REPORT_SCHEMA,
        "subject": subject,
        "tier1_invariants": {"state": t1_state, "count": len(t1_f)},
        "tier2_contracts": {"state": t2_state, "count": len(t2_f), "indeterminate_count": len(t2_ind)},
        "tier3_heuristics": {"state": t3_state, "count": len(t3_f), "indeterminate_count": len(t3_ind)},
        "tier4_artistic": tier4_record,
        "indeterminate_checks": indeterminate,
        "overridden_checks": overridden,
        "findings": findings,
        "metrics": metrics,
    }


def _classify_legacy_finding(f: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(f)
    code = str(out.get("code", ""))
    if code in _TIER1_CODES:
        out["tier"] = "tier1_invariants"
        if out.get("level") == "warn":
            out["level"] = "fail"
    elif code in _TIER2_CODES:
        out["tier"] = "tier2_contracts"
        if out.get("level") == "warn":
            out["level"] = "fail"
    else:
        out["tier"] = "tier3_heuristics"
    return out


# ---------------------------------------------------------------------------
# Public Entrypoints: Static Sprite QA & Animation QA
# ---------------------------------------------------------------------------


def _filter_ignored_tier3(
    findings: List[Dict[str, Any]], ignored_codes: Sequence[str]
) -> List[Dict[str, Any]]:
    """Filter ignored Tier-3 heuristic codes while never suppressing Tier-1/Tier-2 failures."""
    if not ignored_codes:
        return findings
    ign = set(ignored_codes)
    return [
        f
        for f in findings
        if not (f.get("tier") == "tier3_heuristics" and str(f.get("code", "")) in ign)
    ]


def evaluate_static_qa(
    grid: Grid,
    *,
    grid_path: Optional[str | Path] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    anatomy_spec: Optional[AnatomySpec] = None,
    layers_spec: Optional[LayersSpec] = None,
    grip_contracts: Optional[Sequence[Dict[str, Any]]] = None,
    acceptance_path: Optional[str | Path] = None,
    ignored_codes: Sequence[str] = (),
) -> Dict[str, Any]:
    """Run four-tier epistemic QA on a static sprite or rigged Frame-0 master."""
    if not isinstance(grid, Grid) or grid.data.ndim != 2 or grid.width <= 0 or grid.height <= 0:
        raise SpecError("evaluate_static_qa requires a non-empty 2D Grid instance", code="invalid-spec-field")
    findings: List[Dict[str, Any]] = []
    indeterminate: List[Dict[str, Any]] = []

    # Legacy static lint (excluding orphan-pixels when visual_plan governs intentional_1px)
    base_rep = lint_grid(grid)
    for f in base_rep["findings"]:
        if f["code"] == "orphan-pixels":
            continue  # Replaced by contract-aware part-local-orphan below
        findings.append(_classify_legacy_finding(f))

    # M1 / M2 Frame-0 checks if rig provided
    if anatomy_spec is not None:
        a_rep = check_anatomy_f0(str(anatomy_spec.path), workspace_root=str(anatomy_spec.workspace_root))
        for f in a_rep["findings"]:
            findings.append(_classify_legacy_finding(f))
    if layers_spec is not None:
        l_rep = check_layers_f0(str(layers_spec.path), workspace_root=str(layers_spec.workspace_root))
        for f in l_rep["findings"]:
            findings.append(_classify_legacy_finding(f))

    part_grid = anatomy_spec.parts_grid if anatomy_spec is not None else None
    part_names = anatomy_spec.part_names if anatomy_spec is not None else None

    # Tier-2 material & grip contracts
    mat_f, mat_ind = check_material_colors(grid, visual_plan, part_grid=part_grid, part_names=part_names, frame_id="master")
    findings.extend(mat_f)
    indeterminate.extend(mat_ind)

    grip_f, grip_ind = check_grip_contracts(part_grid, part_names, grip_contracts, frame_id="master")
    findings.extend(grip_f)
    indeterminate.extend(grip_ind)

    # Tier-3 orphans (honoring intentional_1px), shading/pillow, cluster & silhouette
    findings.extend(check_static_orphans_with_contract(grid, visual_plan, part_grid=part_grid, part_names=part_names, frame_id="master"))
    sh_f, sh_ind = check_shading_and_pillow(grid, visual_plan, frame_id="master")
    findings.extend(sh_f)
    indeterminate.extend(sh_ind)
    cl_f, cl_metrics = check_cluster_and_silhouette(grid, visual_plan, frame_id="master")
    findings.extend(cl_f)

    # Tier-4 human master acceptance (never self-certified)
    if grid_path and Path(grid_path).is_file():
        gate = verify_master_acceptance(grid_path, acceptance_path=acceptance_path)
        if gate["state"] == "PASS":
            tier4 = {"state": "PASS", "code": gate["code"], "message": gate["message"]}
        elif gate["state"] == "FAIL":
            tier4 = {"state": "FAIL", "code": gate["code"], "message": gate["message"]}
        else:
            tier4 = {"state": "PENDING_HUMAN_REVIEW", "code": gate["code"], "message": gate["message"]}
    else:
        tier4 = {"state": "PENDING_HUMAN_REVIEW", "code": "no-master-acceptance", "message": "Human visual review required at 1x and 8x."}

    overridden = [{"source": "cli.--ignore", "key": c, "value": "ignored", "message": f"CLI ignored {c!r}"} for c in sorted(set(ignored_codes))]
    findings = _filter_ignored_tier3(findings, ignored_codes)
    return _build_four_tier_report(
        subject=Path(grid_path).name if grid_path else "static_grid",
        findings=findings,
        indeterminate=indeterminate,
        overridden=overridden,
        tier4_record=tier4,
        metrics={"static": cl_metrics},
    )


def evaluate_anim_qa(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    op_table: Optional[BuildOpTable] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    grip_contracts: Optional[Sequence[Dict[str, Any]]] = None,
    repair_scope: Optional[Dict[str, Any]] = None,
    before_snapshot: Optional[Dict[str, Any]] = None,
    scope_dir: Optional[Path] = None,
    acceptance_path: Optional[str | Path] = None,
    ignored_codes: Sequence[str] = (),
    motion_ctx: Optional[Any] = None,
    motion_plan: Optional[Dict[str, Any]] = None,
    choreo: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run four-tier epistemic QA across a resolved animation (with provenance when available)."""
    findings: List[Dict[str, Any]] = []
    indeterminate: List[Dict[str, Any]] = []

    # 1. Existing animlint findings mapped into epistemic tiers (suppressing new-orphans when all new orphans are exempted)
    f0 = frames[0]
    g0 = f0.grid
    h, w = g0.height, g0.width
    exempt_1px = _intentional_1px_set(visual_plan)
    f0_orph = _orphan_mask_8conn(g0.data)
    by_fid = {rf.spec.id: rf for rf in frames}

    legacy_rep = lint_animation(spec, list(frames))
    for f in legacy_rep["findings"]:
        if f.get("code") == "new-orphans" and f.get("frame") in by_fid:
            rf_o = by_fid[f["frame"]]
            lin_o = _frame_composite_lineage(rf_o)
            cur_o = _orphan_mask_8conn(rf_o.grid.data)
            oys, oxs = np.nonzero(cur_o)
            unexempted_new = False
            for py, px in zip(oys.tolist(), oxs.tolist()):
                if _is_exempt_micro_or_pulse_pixel(
                    px, py, w=w, h=h, exempt_1px=exempt_1px, lin=lin_o, op_table=op_table
                ):
                    continue
                was_f0 = False
                if lin_o is not None:
                    rx, ry = int(lin_o.root_origin_xy[py, px, 0]), int(lin_o.root_origin_xy[py, px, 1])
                    if 0 <= rx < w and 0 <= ry < h and bool(f0_orph[ry, rx]):
                        was_f0 = True
                elif bool(f0_orph[py, px]):
                    was_f0 = True
                if not was_f0:
                    unexempted_new = True
                    break
            if not unexempted_new:
                continue
        findings.append(_classify_legacy_finding(f))

    _, f0_cl_metrics = check_cluster_and_silhouette(g0, visual_plan, frame_id=f0.spec.id)
    base_lone_ratio = float(f0_cl_metrics["lone_ratio"])

    part_names = spec.anatomy_spec.part_names if spec.anatomy_spec is not None else None

    # Precompute Frame-0 color counts for material-color conservation
    f0_color_counts = {
        int(c): int((g0.data == c).sum())
        for c in range(len(g0.palette))
        if (g0.data == c).any()
    }
    f0_comps = len(connected_components_mask(g0.data >= 0, 8))

    # 2. Per-frame Tier 1 / Tier 2 / Tier 3 checks
    for idx_f, rf in enumerate(frames):
        fid = rf.spec.id
        g = rf.grid
        op = g.data >= 0
        lin = _frame_composite_lineage(rf)

        # Tier-1: Provenance completeness (0 UNKNOWN opaque pixels)
        if lin is not None:
            unk = lin.unknown_opaque_count(op)
            if unk > 0:
                findings.append({
                    "level": "fail",
                    "tier": "tier1_invariants",
                    "code": "provenance-unknown-opaque",
                    "frame": fid,
                    "count": unk,
                    "message": f"frame ({fid}): {unk} opaque pixel(s) have UNKNOWN provenance lineage.",
                })

        # Tier-1: M2 composite integrity (catches layer_order_composite_error!)
        if rf.m2_state is not None and spec.layers_spec is not None:
            expected_stack = compute_composite_stack(
                rf.m2_state.layer_colors, rf.m2_state.layer_parts, spec.layers_spec
            )
            diff_comp = g.data != expected_stack.comp_color.astype(np.int16)
            if diff_comp.any():
                ys, xs = np.nonzero(diff_comp)
                coords = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
                findings.append({
                    "level": "fail",
                    "tier": "tier1_invariants",
                    "code": "layer-composite-mismatch",
                    "frame": fid,
                    "coords": coords[:32],
                    "count": len(coords),
                    "message": f"frame ({fid}): {len(coords)} pixel(s) in flattened frame disagree with recomputed M2 layer composite.",
                })

        # Part grid for current frame
        p_grid = (
            rf.m2_state.stack.comp_part
            if rf.m2_state is not None
            else (rf.m1_state.part_grid if rf.m1_state is not None else None)
        )

        # Tier-2: Material color contract (check every frame; record missing contract once on f0)
        mat_f, mat_ind = check_material_colors(g, visual_plan, part_grid=p_grid, part_names=part_names, frame_id=fid)
        findings.extend(mat_f)
        if idx_f == 0:
            indeterminate.extend(mat_ind)

        # Tier-2: Grip contact contract
        grip_f, grip_ind = check_grip_contracts(p_grid, part_names, grip_contracts, frame_id=fid)
        findings.extend(grip_f)
        if idx_f == 0:
            indeterminate.extend(grip_ind)

        # Tier-2: Ownership swap anomaly (part changed vs root_origin_part OR explicit --reown swap op)
        if idx_f >= 1 and lin is not None and p_grid is not None and part_names is not None and spec.anatomy_spec is not None:
            s_canvas = rf.m2_state.s_canvas if rf.m2_state is not None else (rf.m1_state.s_canvas if rf.m1_state is not None else 1)
            if s_canvas == 1:
                valid_root = (lin.root_origin_part >= 0) & (p_grid >= 0) & (
                    (lin.lineage_class == LINEAGE_MASTER_RIGID)
                    | (lin.lineage_class == LINEAGE_MASTER_DISPLACED)
                    | (lin.lineage_class == LINEAGE_LOCAL_DEFORM)
                )
                swapped = valid_root & (p_grid != lin.root_origin_part)
                if op_table is not None:
                    reown_oids = [
                        rec.op_id for rec in op_table.ops
                        if rec.frame_id == fid and rec.op_kind.endswith(":reown")
                    ]
                    for roid in reown_oids:
                        swapped = swapped | (op & (lin.op_id_grid == roid))
                if swapped.any():
                    ys, xs = np.nonzero(swapped)
                    coords = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
                    findings.append({
                        "level": "fail",
                        "tier": "tier2_contracts",
                        "code": "ownership-swap-anomaly",
                        "frame": fid,
                        "coords": coords[:32],
                        "count": len(coords),
                        "message": f"frame ({fid}): {len(coords)} pixel(s) swapped part ownership relative to Frame-0/base owner.",
                    })

        if idx_f == 0:
            sh_f, sh_ind = check_shading_and_pillow(g, visual_plan, frame_id=fid)
            findings.extend(sh_f)
            indeterminate.extend(sh_ind)
            continue

        # ---- Tier-3 Frame >= 1 Temporal & Provenance-Backed Detectors ----

        # A. Part-local orphan & underpaint-boundary orphan (ZERO +2 slack masking!)
        cur_orph = _orphan_mask_8conn(g.data)
        if cur_orph.any():
            ys, xs = np.nonzero(cur_orph)
            up_orphs: List[Dict[str, Any]] = []
            part_orphs: List[Tuple[int, int]] = []
            for py, px in zip(ys.tolist(), xs.tolist()):
                if _is_exempt_micro_or_pulse_pixel(
                    px, py, w=w, h=h, exempt_1px=exempt_1px, lin=lin, op_table=op_table
                ):
                    continue
                if lin is not None and int(lin.lineage_class[py, px]) == LINEAGE_VFX_SMEAR:
                    continue
                # Check whether this pixel was ALREADY an orphan in Frame 0 at its root_origin_xy
                was_f0_orph = False
                if lin is not None:
                    rx, ry = int(lin.root_origin_xy[py, px, 0]), int(lin.root_origin_xy[py, px, 1])
                    if 0 <= rx < w and 0 <= ry < h and bool(f0_orph[ry, rx]):
                        was_f0_orph = True
                elif bool(f0_orph[py, px]) and int(g.data[py, px]) == int(g0.data[py, px]):
                    was_f0_orph = True
                if was_f0_orph:
                    continue

                # Check if adjacent (4-conn) to an UNDERPAINT_REVEAL cell
                reveal_info = None
                if lin is not None:
                    for dxs, dys in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        nx, ny = px + dxs, py + dys
                        if 0 <= nx < w and 0 <= ny < h and int(lin.lineage_class[ny, nx]) == LINEAGE_UNDERPAINT_REVEAL:
                            n_oid = int(lin.op_id_grid[ny, nx])
                            rev_oid = int(lin.revealed_by_op_id[ny, nx])
                            n_rec = op_table.get(n_oid) if op_table else None
                            r_rec = op_table.get(rev_oid) if (op_table and rev_oid > 0) else None
                            reveal_info = {
                                "coord": [px, py],
                                "underpaint_neighbor": [nx, ny],
                                "underpaint_source": f"{n_rec.source_file}:{n_rec.line_no}" if n_rec else None,
                                "revealed_by": f"{r_rec.source_file}:{r_rec.line_no}" if r_rec else None,
                            }
                            break
                if reveal_info is not None:
                    up_orphs.append(reveal_info)
                else:
                    part_orphs.append((px, py))

            if up_orphs:
                coords = [(o["coord"][0], o["coord"][1]) for o in up_orphs]
                first = up_orphs[0]
                src_s = first["underpaint_source"] or "underpaint"
                via_s = f" revealed by {first['revealed_by']}" if first["revealed_by"] else ""
                findings.append({
                    "level": "warn",
                    "tier": "tier3_heuristics",
                    "code": "underpaint-boundary-orphan",
                    "frame": fid,
                    "coords": coords,
                    "details": up_orphs,
                    "count": len(up_orphs),
                    "message": (
                        f"frame ({fid}): {len(up_orphs)} new 1px orphan(s) at revealed underpaint boundary "
                        f"(e.g. {coords[0]} adjacent to {tuple(first['underpaint_neighbor'])} from {src_s}{via_s})."
                    ),
                })
            if part_orphs:
                findings.append({
                    "level": "warn",
                    "tier": "tier3_heuristics",
                    "code": "part-local-orphan",
                    "frame": fid,
                    "coords": part_orphs[:32],
                    "count": len(part_orphs),
                    "message": f"frame ({fid}): {len(part_orphs)} new 1px orphan pixel(s) not present in master (e.g. {part_orphs[:6]}).",
                })

        # B. Provenance-backed pixel conservation anomaly (stray paint / hidden paint / stationary erase / unexpected recolor)
        # Active on rigged specs (M1/M2) or frames with rigid displacement; flat hand-drawn frames rely on orphan/fragment checks
        # so symmetric hand-drawn squash/stretch contours do not false-positive.
        if lin is not None:
            cls = lin.lineage_class
            has_rig_or_disp = (spec.anatomy_spec is not None) or bool(
                (op & ((cls == LINEAGE_MASTER_DISPLACED) | (cls == LINEAGE_LOCAL_DEFORM))).any()
            )
            base_rf = next((x for x in frames if x.spec.id == rf.spec.base), f0)
            # 1) Isolated PATCH_PAINT / PATCH_COPY painted via set/at onto a rigged or rigidly-displaced frame
            # Catches 1-4px stray clusters AND disconnected 5-24px stray blobs (no arbitrary <=6px total cap).
            paint_mask = op & ((cls == LINEAGE_PATCH_PAINT) | (cls == LINEAGE_PATCH_COPY))
            if has_rig_or_disp and paint_mask.any():
                p_comps = connected_components_mask(paint_mask, 8)
                tiny_paints: List[Tuple[int, int]] = []
                max_stray_total = max(24, int(0.15 * max(1, int(op.sum()))))
                for comp in p_comps:
                    if len(comp) <= 20:
                        for px, py in comp:
                            if (px, py) not in exempt_1px:
                                tiny_paints.append((px, py))
                if tiny_paints and int(paint_mask.sum()) <= max_stray_total:
                    oid0 = int(lin.op_id_grid[tiny_paints[0][1], tiny_paints[0][0]])
                    rec0 = op_table.get(oid0) if op_table else None
                    op_ref = f"{rec0.source_file}:{rec0.line_no}" if rec0 else f"op:{oid0}"
                    findings.append({
                        "level": "warn",
                        "tier": "tier3_heuristics",
                        "code": "pixel-conservation-anomaly",
                        "subcode": "isolated-patch-paint",
                        "frame": fid,
                        "coords": tiny_paints[:64],
                        "op_ref": op_ref,
                        "count": len(tiny_paints),
                        "message": f"frame ({fid}): {len(tiny_paints)} isolated painted pixel(s) at {tiny_paints[:6]} via {op_ref}.",
                    })

            # 2) Isolated stationary erase (erased by set/fill/replace, NOT by move/move_part/shift)
            erased = (~op) & (base_rf.grid.data >= 0)
            if has_rig_or_disp and erased.any() and op_table is not None:
                eys, exs = np.nonzero(erased)
                stat_erases: List[Tuple[int, int]] = []
                for py, px in zip(eys.tolist(), exs.tolist()):
                    oid = int(lin.op_id_grid[py, px])
                    rec = op_table.get(oid)
                    if rec is not None and rec.op_kind in ("set", "fill", "replace"):
                        stat_erases.append((px, py))
                max_erase_total = max(24, int(0.15 * max(1, int((base_rf.grid.data >= 0).sum()))))
                if 1 <= len(stat_erases) <= max_erase_total:
                    findings.append({
                        "level": "warn",
                        "tier": "tier3_heuristics",
                        "code": "pixel-conservation-anomaly",
                        "subcode": "stationary-erase",
                        "frame": fid,
                        "coords": stat_erases[:64],
                        "count": len(stat_erases),
                        "message": f"frame ({fid}): {len(stat_erases)} isolated stationary pixel(s) erased at {stat_erases[:6]}.",
                    })

            # 3) Isolated in-place recolor on stationary pixels (exempting palette-locked motion/micro_motion ops)
            recol = op & (cls == LINEAGE_PATCH_RECOLOR)
            if has_rig_or_disp and recol.any():
                rys, rxs = np.nonzero(recol)
                rcoords: List[Tuple[int, int]] = []
                for py, px in zip(rys.tolist(), rxs.tolist()):
                    if op_table is not None:
                        oid_r = int(lin.op_id_grid[py, px])
                        rec_r = op_table.get(oid_r)
                        if rec_r is not None and (
                            rec_r.motion_op_id is not None or str(rec_r.op_kind).startswith("motion:")
                        ):
                            continue
                    rcoords.append((int(px), int(py)))
                max_recol_total = max(24, int(0.15 * max(1, int(op.sum()))))
                if 1 <= len(rcoords) <= max_recol_total:
                    oid0 = int(lin.op_id_grid[rcoords[0][1], rcoords[0][0]])
                    rec0 = op_table.get(oid0) if op_table else None
                    op_ref = f"{rec0.source_file}:{rec0.line_no}" if rec0 else f"op:{oid0}"
                    findings.append({
                        "level": "warn",
                        "tier": "tier3_heuristics",
                        "code": "pixel-conservation-anomaly",
                        "subcode": "stationary-recolor",
                        "frame": fid,
                        "coords": rcoords[:64],
                        "op_ref": op_ref,
                        "count": len(rcoords),
                        "message": f"frame ({fid}): {len(rcoords)} localized in-place recolor pixel(s) at {rcoords[:6]} via {op_ref}.",
                    })

        # C. Material/color conservation across frames (catches player/idle f1 cyan 17px -> 0px!)
        for c_idx, c0_cnt in f0_color_counts.items():
            if c0_cnt >= 8:
                cur_cnt = int((g.data == c_idx).sum())
                if cur_cnt == 0:
                    findings.append({
                        "level": "warn",
                        "tier": "tier3_heuristics",
                        "code": "material-color-conservation",
                        "frame": fid,
                        "color_char": CHARSET[c_idx],
                        "color_hex": to_hex(g.palette[c_idx]),
                        "f0_count": c0_cnt,
                        "frame_count": 0,
                        "message": (
                            f"frame ({fid}): palette color {CHARSET[c_idx]} ({to_hex(g.palette[c_idx])}) "
                            f"dropped completely ({c0_cnt}px in f0 -> 0px in {fid})."
                        ),
                    })

        # D. VFX-aware detached-part / stray-fragments check
        non_vfx_op = op if lin is None else (op & (lin.lineage_class != LINEAGE_VFX_SMEAR))
        cur_comps = connected_components_mask(non_vfx_op, 8)
        extra_big = [c for c in cur_comps if len(c) >= 3]
        f0_big = [c for c in connected_components_mask(g0.data >= 0, 8) if len(c) >= 3]
        if len(extra_big) > len(f0_big):
            # Identify smallest extra component(s) as stray fragments
            by_sz = sorted(extra_big, key=len)
            stray = by_sz[0]
            findings.append({
                "level": "warn",
                "tier": "tier3_heuristics",
                "code": "stray-fragments",
                "frame": fid,
                "coords": stray[:16],
                "count": len(stray),
                "message": (
                    f"frame ({fid}): {len(extra_big) - len(f0_big)} extra disconnected non-VFX fragment(s) "
                    f"(smallest {len(stray)}px at {stray[:4]})."
                ),
            })

        # E. Cluster drift vs master
        cl_f, _ = check_cluster_and_silhouette(
            g, visual_plan, frame_id=fid, baseline_lone_ratio=base_lone_ratio, lin=lin, op_table=op_table
        )
        findings.extend(cl_f)

    # 2a. Adaptive visual_plan.detail_hierarchy coverage & shallow-hierarchy advisory on .pgrid animations (Contract F)
    findings.extend(_check_detail_hierarchy_shallow(visual_plan, canvas_w=w, canvas_h=h))
    if visual_plan and isinstance(visual_plan.get("detail_hierarchy"), list) and len(frames) >= 2:
        dh_f, dh_ind = _evaluate_anim_detail_hierarchy_qa(spec, frames, visual_plan)
        findings.extend(dh_f)
        indeterminate.extend(dh_ind)

    # 2b. Motion Operator System QA (only active when motion_plan or motion_ctx is supplied)
    eff_plan = motion_plan if motion_plan is not None else getattr(spec, "motion_plan_spec", None)
    if eff_plan is not None or motion_ctx is not None:
        m_f, m_ind = _evaluate_motion_qa(
            spec,
            frames,
            motion_plan=eff_plan,
            motion_ctx=motion_ctx,
            visual_plan=visual_plan,
            choreo=choreo,
            exempt_1px=exempt_1px,
            op_table=op_table,
        )
        findings.extend(m_f)
        indeterminate.extend(m_ind)

    # 3. Repair Scope Lock verification (Tier-2)
    repair_report = None
    if repair_scope is not None and before_snapshot is not None:
        repair_report = verify_repair_scope(
            before_snapshot, frames, spec, repair_scope, op_table=op_table, scope_dir=scope_dir
        )
        findings.extend(repair_report["findings"])
    elif repair_scope is not None:
        indeterminate.append({
            "check": "repair-scope-violation",
            "tier": "tier2_contracts",
            "reason": "repair_scope supplied without before_snapshot",
        })

    # 4. Overridden check audit + Tier-3 ignore filtering (never suppresses Tier-1/Tier-2)
    overridden = audit_overridden_checks(spec, ignored_codes=ignored_codes)
    findings = _filter_ignored_tier3(findings, ignored_codes)

    # 5. Tier-4 Human Review / Acceptance Record (hash-verified via verify_acceptance)
    tier4: Dict[str, Any] = {
        "state": "PENDING_HUMAN_REVIEW",
        "code": "pending-human-review",
        "message": "Automated QA verifies invariants, contracts, and heuristics only; human visual review is required for Tier-4 acceptance.",
    }
    acc_p = Path(acceptance_path) if acceptance_path else (spec.dir / "acceptance.json")
    if acc_p.is_file():
        from .review_pack import AcceptanceError, verify_acceptance

        choreo_p = (spec.dir / spec.choreography) if getattr(spec, "choreography", None) else None
        if choreo_p is not None and not choreo_p.is_file():
            choreo_p = None
        try:
            tier4 = verify_acceptance(spec, acc_p, choreo_path=choreo_p)
        except AcceptanceError as exc:
            tier4 = {
                "state": "FAIL",
                "code": exc.code,
                "message": str(exc),
            }

    return _build_four_tier_report(
        subject=spec.name,
        findings=findings,
        indeterminate=indeterminate,
        overridden=overridden,
        tier4_record=tier4,
        metrics={
            "frames": len(frames),
            "legacy_metrics": legacy_rep.get("metrics", {}),
            "master_clusters": f0_cl_metrics,
            "repair_scope": repair_report["history_entry"] if repair_report else None,
        },
    )


def _evaluate_anim_detail_hierarchy_qa(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    visual_plan: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Contract F evaluation for `visual_plan.detail_hierarchy` on `.pgrid` / rigged animations."""
    from .masks import build_mask_from_spec

    findings: List[Dict[str, Any]] = []
    indet: List[Dict[str, Any]] = []
    f0 = frames[0]
    g0 = f0.grid
    h, w = g0.height, g0.width

    p0_grid = (
        f0.m2_state.stack.comp_part
        if f0.m2_state is not None
        else (f0.m1_state.part_grid if f0.m1_state is not None else None)
    )
    part_to_idx = spec.anatomy_spec.part_to_idx if spec.anatomy_spec is not None else {}
    idx_to_part = {idx: name for name, idx in part_to_idx.items()}
    base_dir = getattr(spec, "dir", None)

    for dh in visual_plan.get("detail_hierarchy") or []:
        did = str(dh["id"])
        role = str(dh["motion_role"])
        mkind = str(dh.get("motion_kind") or "any")
        part_name = dh.get("part")
        mask_spec = dh.get("mask")
        coords_raw = dh.get("coords")
        if part_name is None and mask_spec is None and not coords_raw:
            continue

        # Whole-part entry (no mask/coords) compares against parent part's transform (or identity for root);
        # sub-detail entry (mask/coords) compares against its owning part's transform (resolved via part_name or p0_grid).
        is_whole_part = part_name is not None and mask_spec is None and not coords_raw

        # Build Frame-0 master pixel coordinates belonging to this detail
        sel = g0.data >= 0
        if part_name is not None and p0_grid is not None and part_name in part_to_idx:
            sel = sel & (p0_grid == part_to_idx[part_name])
        if mask_spec is not None:
            sel = sel & (build_mask_from_spec(mask_spec, w, h, base_dir=base_dir) > 0)
        if coords_raw:
            cm = np.zeros((h, w), dtype=bool)
            for pt in coords_raw:
                ix, iy = int(pt[0]), int(pt[1])
                if 0 <= ix < w and 0 <= iy < h:
                    cm[iy, ix] = True
            sel = sel & cm

        ys0, xs0 = np.nonzero(sel)
        if not len(ys0):
            continue
        f0_pts: Dict[Tuple[int, int], int] = {
            (int(x), int(y)): int(g0.data[y, x]) for y, x in zip(ys0.tolist(), xs0.tolist())
        }
        # Map each Frame-0 pixel to its reference rigid-motion part (parent for whole-part, owner for sub-detail)
        whole_ref_part: Optional[str] = None
        if is_whole_part and spec.anatomy_spec is not None and part_name in spec.anatomy_spec.parts:
            whole_ref_part = spec.anatomy_spec.parts[part_name].parent
        pt_ref_part: Dict[Tuple[int, int], Optional[str]] = {}
        for rx, ry in f0_pts:
            if is_whole_part:
                pt_ref_part[(rx, ry)] = whole_ref_part
            elif part_name is not None:
                pt_ref_part[(rx, ry)] = str(part_name)
            elif p0_grid is not None:
                pt_ref_part[(rx, ry)] = idx_to_part.get(int(p0_grid[ry, rx]))
            else:
                pt_ref_part[(rx, ry)] = None

        appear_changed = False
        geom_changed = False

        for rf in frames[1:]:
            lin = _frame_composite_lineage(rf)
            gd = rf.grid.data
            tr_map = (
                rf.m2_state.transforms
                if rf.m2_state is not None
                else (rf.m1_state.transforms if rf.m1_state is not None else {})
            )

            if lin is not None:
                # Map every opaque pixel in frame k back to its Frame-0 root_origin_xy
                matched_origins: Dict[Tuple[int, int], Tuple[int, int, int]] = {}
                oys, oxs = np.nonzero(gd >= 0)
                for py, px in zip(oys.tolist(), oxs.tolist()):
                    rx, ry = int(lin.root_origin_xy[py, px, 0]), int(lin.root_origin_xy[py, px, 1])
                    if (rx, ry) in f0_pts:
                        matched_origins[(rx, ry)] = (px, py, int(gd[py, px]))
                for (rx, ry), c0 in f0_pts.items():
                    hit = matched_origins.get((rx, ry))
                    if hit is None:
                        geom_changed = True
                        continue
                    px, py, ck = hit
                    if ck != c0:
                        appear_changed = True
                    ref_p = pt_ref_part[(rx, ry)]
                    ref_tr = tr_map.get(ref_p) if ref_p is not None else None
                    exp_x, exp_y = ref_tr.apply_point(rx, ry) if ref_tr is not None else (rx, ry)
                    if px != exp_x or py != exp_y:
                        geom_changed = True
            else:
                # Fallback when lineage is absent: compare against reference rigid transform
                for (rx, ry), c0 in f0_pts.items():
                    ref_p = pt_ref_part[(rx, ry)]
                    ref_tr = tr_map.get(ref_p) if ref_p is not None else None
                    exp_x, exp_y = ref_tr.apply_point(rx, ry) if ref_tr is not None else (rx, ry)
                    if is_whole_part and part_name in tr_map:
                        own_x, own_y = tr_map[part_name].apply_point(rx, ry)
                        if own_x != exp_x or own_y != exp_y:
                            geom_changed = True
                        tx, ty = own_x, own_y
                    else:
                        tx, ty = exp_x, exp_y
                    if not (0 <= tx < w and 0 <= ty < h):
                        geom_changed = True
                        continue
                    ck = int(gd[ty, tx])
                    if ck < 0:
                        geom_changed = True
                    elif ck != c0:
                        appear_changed = True

        local_changed = appear_changed or geom_changed
        satisfied = (
            appear_changed
            if mkind == "appearance"
            else (geom_changed if mkind == "geometric" else local_changed)
        )

        if role == "static":
            if local_changed:
                findings.append({
                    "level": "fail",
                    "tier": "tier2_contracts",
                    "code": "static-detail-drift",
                    "detail_id": did,
                    "message": f"detail {did!r} declared motion_role='static' exhibited unintended local drift across animation frames.",
                })
        elif role == "dynamic":
            if not satisfied:
                findings.append({
                    "level": "fail",
                    "tier": "tier2_contracts",
                    "code": "dynamic-detail-unanimated",
                    "detail_id": did,
                    "motion_kind": mkind,
                    "message": f"detail {did!r} declared motion_role='dynamic' (motion_kind={mkind!r}) showed no local animation.",
                })
        elif role == "conditional":
            c_act = dh.get("condition_active")
            if c_act is True:
                if not satisfied:
                    findings.append({
                        "level": "fail",
                        "tier": "tier2_contracts",
                        "code": "dynamic-detail-unanimated",
                        "detail_id": did,
                        "motion_kind": mkind,
                        "message": f"conditional detail {did!r} (condition_active=true) showed no local animation.",
                    })
            elif c_act is False:
                if local_changed:
                    findings.append({
                        "level": "fail",
                        "tier": "tier2_contracts",
                        "code": "static-detail-drift",
                        "detail_id": did,
                        "message": f"conditional detail {did!r} (condition_active=false) drifted while inactive.",
                    })
            else:
                if not satisfied:
                    indet.append({
                        "check": "conditional-detail-coverage",
                        "tier": "tier2_contracts",
                        "detail_id": did,
                        "reason": (
                            f"conditional detail {did!r} has omitted condition_active and remained static "
                            f"(condition={dh.get('condition')!r}); cannot determine whether condition was active."
                        ),
                    })

    return findings, indet


def _evaluate_motion_qa(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    motion_plan: Optional[Dict[str, Any]],
    motion_ctx: Optional[Any],
    visual_plan: Optional[Dict[str, Any]],
    choreo: Optional[Dict[str, Any]],
    exempt_1px: Set[Tuple[int, int]],
    op_table: Optional[BuildOpTable] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Evaluate MDS T1/T2 invariants and calibrated T3 motion heuristics."""
    from .motion_plan import check_rigid_material_vetoes

    findings: List[Dict[str, Any]] = []
    indet: List[Dict[str, Any]] = []

    if motion_plan is not None:
        veto_f, veto_ind = check_rigid_material_vetoes(motion_plan, visual_plan)
        findings.extend(veto_f)
        indet.extend(veto_ind)

    if motion_ctx is not None:
        for pf in getattr(motion_ctx, "post_validation_findings", []):
            findings.append(dict(pf))
        for wr in getattr(motion_ctx, "warnings", []):
            code = wr.get("code", "")
            if code in ("pingpong-spring-asymmetry", "primary-op-overwritten-by-patch", "shear-slope-clamped"):
                findings.append(dict(wr))

        # operator-quantization-chatter: rapid >=3-step alternating +/-1px zigzag without driver reversal or frame event
        for op_id, sdata in sorted(getattr(motion_ctx, "spring_states", {}).items()):
            qs = list(sdata.get("q") or [])
            ps = list(sdata.get("p") or [])
            for k in range(3, len(qs)):
                d1 = qs[k - 2] - qs[k - 3]
                d2 = qs[k - 1] - qs[k - 2]
                d3 = qs[k] - qs[k - 1]
                if abs(d1) == 1 and d2 == -d1 and d3 == d1:
                    ev_near = any(
                        bool(getattr(frames[idx].spec, "events", None))
                        for idx in (k - 2, k - 1, k)
                        if 0 <= idx < len(frames)
                    )
                    p_steps = [ps[idx] - ps[idx - 1] for idx in (k - 2, k - 1, k) if 0 < idx < len(ps)]
                    has_driver_rev = any(p_steps[i] * p_steps[i + 1] < 0 for i in range(len(p_steps) - 1))
                    if not ev_near and not has_driver_rev:
                        findings.append({
                            "level": "warn",
                            "tier": "tier3_heuristics",
                            "code": "operator-quantization-chatter",
                            "op_id": op_id,
                            "frame": frames[k].spec.id if k < len(frames) else f"f{k}",
                            "message": f"operator {op_id!r}: rapid 1px chatter at frame {k} (q={qs[k-3:k+1]}).",
                        })
                        break

    # loop-velocity-discontinuity only when forward cyclic
    if spec.loop and spec.direction != "pingpong":
        if motion_ctx is not None:
            for op_id, sdata in sorted(getattr(motion_ctx, "spring_states", {}).items()):
                seam_res = float(sdata.get("cyclic_delta_px", 0.0))
                if seam_res > 0.05:
                    findings.append({
                        "level": "warn",
                        "tier": "tier3_heuristics",
                        "code": "loop-velocity-discontinuity",
                        "op_id": op_id,
                        "seam_delta_px": round(seam_res, 4),
                        "message": f"operator {op_id!r}: cyclic seam residual {seam_res:.4f}px exceeds 0.05px.",
                    })
    else:
        indet.append({
            "check": "loop-velocity-discontinuity",
            "tier": "tier3_heuristics",
            "reason": "animation is non-cyclic or pingpong; forward cyclic loop seam check not applicable",
        })

    # secondary-lag-absent requires choreo part_roles & >= 4 active frames with driver travel >= 2.0px
    has_roles = isinstance(choreo, dict) and bool(choreo.get("part_roles"))
    if not has_roles:
        indet.append({
            "check": "secondary-lag-absent",
            "tier": "tier3_heuristics",
            "reason": "choreography.json part_roles not provided; secondary lag heuristic INDETERMINATE",
        })
    elif motion_ctx is not None and len(frames) >= 4:
        for op_id, sdata in sorted(getattr(motion_ctx, "spring_states", {}).items()):
            ps = [float(v) for v in (sdata.get("p") or [])]
            qs = [float(v) for v in (sdata.get("q") or [])]
            if ps and (max(ps) - min(ps)) >= 2.0:
                if qs and max(abs(q) for q in qs) == 0:
                    findings.append({
                        "level": "warn",
                        "tier": "tier3_heuristics",
                        "code": "secondary-lag-absent",
                        "op_id": op_id,
                        "message": f"operator {op_id!r}: driver traveled {max(ps)-min(ps):.1f}px but quantized secondary lag remained 0px.",
                    })
    else:
        indet.append({
            "check": "secondary-lag-absent",
            "tier": "tier3_heuristics",
            "reason": "insufficient active frames (<4) for secondary lag evaluation",
        })

    # cluster-noise-regression (delta lone-pixel ratio vs f0 excluding intentional_1px & VFX_SMEAR)
    if len(frames) >= 2:
        g0 = frames[0].grid
        op0 = g0.data >= 0
        n0 = max(1, int(op0.sum()))
        o0 = _orphan_mask_8conn(g0.data)
        c0 = sum(1 for py, px in zip(*np.nonzero(o0)) if (int(px), int(py)) not in exempt_1px)
        r0 = c0 / float(n0)
        for rf in frames[1:]:
            lin = _frame_composite_lineage(rf)
            opk = rf.grid.data >= 0
            nk = max(1, int(opk.sum()))
            ok = _orphan_mask_8conn(rf.grid.data)
            ck = 0
            for py, px in zip(*np.nonzero(ok)):
                if _is_exempt_micro_or_pulse_pixel(
                    int(px), int(py), w=rf.grid.width, h=rf.grid.height, exempt_1px=exempt_1px, lin=lin, op_table=op_table
                ):
                    continue
                if lin is not None and int(lin.lineage_class[py, px]) == LINEAGE_VFX_SMEAR:
                    continue
                ck += 1
            rk = ck / float(nk)
            if rk - r0 > 0.025 and (ck - c0) >= 2:
                findings.append({
                    "level": "warn",
                    "tier": "tier3_heuristics",
                    "code": "cluster-noise-regression",
                    "frame": rf.spec.id,
                    "delta_ratio": round(rk - r0, 4),
                    "message": f"frame ({rf.spec.id}): unexempted lone-pixel ratio rose +{rk - r0:.3f} ({c0} -> {ck}px).",
                })

    return findings, indet


def _normalize_detail_op_signature(ops: Sequence[Dict[str, Any]]) -> str:
    """Canonical operator signature for `uniform-detail-motion`, excluding per-detail spatial `pivot` coords."""
    cleaned: List[Dict[str, Any]] = []
    for op in ops:
        entry = {k: v for k, v in sorted(op.items()) if k != "pivot"}
        cleaned.append(entry)
    return json.dumps(cleaned, sort_keys=True, separators=(",", ":"))


def evaluate_scene_qa(
    spec: Dict[str, Any],
    composite_frames: Sequence[np.ndarray],
    *,
    layer_frames: Optional[Dict[str, Sequence[np.ndarray]]] = None,
    layer_meta: Optional[Sequence[Dict[str, Any]]] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    detail_telemetry: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Scene temporal & detail coverage QA emitting a standard `pixelsmith-qa-report/1` (R3 + Rev 4.1 Contract F)."""
    findings: List[Dict[str, Any]] = []
    indeterminate: List[Dict[str, Any]] = []
    n_frames = len(composite_frames)
    is_loop = bool(spec.get("loop", True))
    canvas_w = int((spec.get("canvas") or {}).get("width", composite_frames[0].shape[1] if n_frames else 0))
    canvas_h = int((spec.get("canvas") or {}).get("height", composite_frames[0].shape[0] if n_frames else 0))

    def _mean_delta(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())

    seam_metrics: Dict[str, Any] = {}
    if is_loop and n_frames >= 3:
        steps = [_mean_delta(composite_frames[i + 1], composite_frames[i]) for i in range(n_frames - 1)]
        seam = _mean_delta(composite_frames[0], composite_frames[-1])
        avg_step = sum(steps) / float(len(steps))
        seam_metrics["composite_avg_step"] = round(avg_step, 4)
        seam_metrics["composite_seam"] = round(seam, 4)
        if seam > max(2.2 * avg_step, avg_step + 4.0) and seam > 1.0:
            findings.append({
                "level": "warn",
                "tier": "tier3_heuristics",
                "code": "loop-seam-continuity",
                "layer": "composite",
                "seam_delta": round(seam, 4),
                "avg_step_delta": round(avg_step, 4),
                "message": (
                    f"composite loop seam jump {seam:.2f} exceeds average step {avg_step:.2f}; "
                    "use integer wrap_drift multiples of canvas size or harmonic cycles_per_loop."
                ),
            })

        if layer_frames:
            for lid, lframes in layer_frames.items():
                if len(lframes) < 3:
                    continue
                l_steps = [_mean_delta(lframes[i + 1], lframes[i]) for i in range(len(lframes) - 1)]
                l_seam = _mean_delta(lframes[0], lframes[-1])
                l_avg = sum(l_steps) / float(len(l_steps))
                if l_seam > max(2.2 * l_avg, l_avg + 4.0) and l_seam > 1.0:
                    findings.append({
                        "level": "warn",
                        "tier": "tier3_heuristics",
                        "code": "loop-seam-continuity",
                        "layer": lid,
                        "seam_delta": round(l_seam, 4),
                        "avg_step_delta": round(l_avg, 4),
                        "message": (
                            f"layer {lid!r} loop seam jump {l_seam:.2f} exceeds average step {l_avg:.2f}; "
                            "align drift or cycle frequency to the loop period."
                        ),
                    })

    shimmer_metrics: Dict[str, float] = {}
    pre_detail_map = (detail_telemetry or {}).get("parent_pre_detail_frames") or {}
    if layer_frames and layer_meta:
        for meta in layer_meta:
            lid = str(meta["id"])
            has_dither = meta.get("dither") is not None or "dither_pulse" in (meta.get("operators") or [])
            if not has_dither or (lid not in pre_detail_map and lid not in layer_frames):
                continue
            lframes = pre_detail_map.get(lid) or layer_frames[lid]
            uv_shifts = list(meta.get("uv_shifts") or [])
            if len(lframes) < 2 or len(uv_shifts) < len(lframes):
                continue
            if not any(s != (0, 0) for s in uv_shifts):
                continue
            is_wrap = bool(meta.get("has_wrap_op")) or ("wrap_drift" in (meta.get("operators") or []))
            worst_flip = 0.0
            for fi in range(len(lframes) - 1):
                dx = int(uv_shifts[fi + 1][0]) - int(uv_shifts[fi][0])
                dy = int(uv_shifts[fi + 1][1]) - int(uv_shifts[fi][1])
                if dx == 0 and dy == 0:
                    continue
                a = np.asarray(lframes[fi], dtype=np.uint8)
                b = np.asarray(lframes[fi + 1], dtype=np.uint8)
                if is_wrap:
                    comp_a = np.roll(np.roll(a, dx, axis=1), dy, axis=0)
                    mask = (comp_a[..., 3] > 0) & (b[..., 3] > 0)
                    if mask.any():
                        changed = (comp_a[..., :3] != b[..., :3]).any(axis=-1) & mask
                        flip = float(changed.sum()) / float(mask.sum())
                        worst_flip = max(worst_flip, flip)
                else:
                    fh, fw = a.shape[:2]
                    sx0, sy0 = max(0, -dx), max(0, -dy)
                    dx0, dy0 = max(0, dx), max(0, dy)
                    cw, ch = min(fw - sx0, fw - dx0), min(fh - sy0, fh - dy0)
                    if cw > 0 and ch > 0:
                        ca = a[sy0 : sy0 + ch, sx0 : sx0 + cw]
                        cb = b[dy0 : dy0 + ch, dx0 : dx0 + cw]
                        mask = (ca[..., 3] > 0) & (cb[..., 3] > 0)
                        if mask.any():
                            changed = (ca[..., :3] != cb[..., :3]).any(axis=-1) & mask
                            flip = float(changed.sum()) / float(mask.sum())
                            worst_flip = max(worst_flip, flip)
            shimmer_metrics[lid] = round(worst_flip, 4)
            # Only flag unanchored shimmer when dither_pulse is NOT intentionally pulsing thresholds
            if "dither_pulse" not in (meta.get("operators") or []) and worst_flip > 0.12:
                findings.append({
                    "level": "warn",
                    "tier": "tier3_heuristics",
                    "code": "dither-shimmer",
                    "layer": lid,
                    "flip_rate": round(worst_flip, 4),
                    "message": (
                        f"layer {lid!r}: motion-compensated dither pixel flip rate {worst_flip:.1%} > 12%; "
                        "enable layer-anchored Bayer UVs (anchor_uv=true)."
                    ),
                })

    # Contract F: Sub-layer detail static/dynamic/conditional coverage + Tier-3 uniform-detail-motion & detail-hierarchy-shallow
    findings.extend(_check_detail_hierarchy_shallow(visual_plan, canvas_w=canvas_w, canvas_h=canvas_h))

    if detail_telemetry is not None:
        dmeta_map: Dict[str, Dict[str, Any]] = detail_telemetry.get("detail_meta") or {}
        rest_appear_map: Dict[str, List[np.ndarray]] = detail_telemetry.get("rest_appear_detail_frames") or {}
        geom_motion_map: Dict[str, bool] = detail_telemetry.get("has_geom_local_motion") or {}
        local_map: Dict[str, List[np.ndarray]] = detail_telemetry.get("local_detail_frames") or {}
        world_map: Dict[str, List[np.ndarray]] = detail_telemetry.get("world_detail_frames") or {}
        cops_map: Dict[str, Optional[List[int]]] = detail_telemetry.get("detail_cel_opacities") or {}

        vp_by_id: Dict[str, Dict[str, Any]] = {}
        if visual_plan and isinstance(visual_plan.get("detail_hierarchy"), list):
            for dh in visual_plan["detail_hierarchy"]:
                vp_by_id[str(dh["id"])] = dh

        if n_frames >= 2:
            # Group sibling dynamic details for Tier-3 `uniform-detail-motion`
            sibling_sigs: Dict[Tuple[str, str, str], List[str]] = {}

            for did, dm in dmeta_map.items():
                vp_entry = vp_by_id.get(did)
                role = dm.get("motion_role")
                if role is None and vp_entry is not None:
                    role = vp_entry.get("motion_role")
                mkind = dm.get("motion_kind") or (vp_entry.get("motion_kind") if vp_entry else None) or "any"
                cond_active = dm.get("condition_active")
                if cond_active is None and vp_entry is not None:
                    cond_active = vp_entry.get("condition_active")
                cond_desc = dm.get("condition") or (vp_entry.get("condition") if vp_entry else None)
                is_sync = bool(dm.get("synchronized", False)) or bool(vp_entry.get("synchronized", False) if vp_entry else False)

                # Uniform-detail-motion grouping (Tier-3 advisory)
                if role == "dynamic" and not is_sync and dm.get("operators"):
                    sig = _normalize_detail_op_signature(dm["operators"])
                    grp_key = (str(dm["layer_id"]), str(dm["parent_id"]), sig)
                    sibling_sigs.setdefault(grp_key, []).append(did)

                if role is None:
                    continue

                ra_frames = rest_appear_map.get(did) or []
                loc_frames = local_map.get(did) or []
                wld_frames = world_map.get(did) or []
                d_cops = cops_map.get(did)

                cel_changed = d_cops is not None and len(d_cops) >= 2 and any(int(c) != int(d_cops[0]) for c in d_cops[1:])
                appear_changed = (
                    (len(ra_frames) >= 2 and any(not np.array_equal(ra_frames[fi], ra_frames[0]) for fi in range(1, len(ra_frames))))
                    or cel_changed
                )
                # Strictly consume post-rasterization `has_geom_local_motion[did]` (Rev 4.1 Fix B)
                geom_changed = bool(geom_motion_map.get(did, False))
                local_changed = (
                    (len(loc_frames) >= 2 and any(not np.array_equal(loc_frames[fi], loc_frames[0]) for fi in range(1, len(loc_frames))))
                    or cel_changed
                )
                world_changed = (
                    len(wld_frames) >= 2 and any(not np.array_equal(wld_frames[fi], wld_frames[0]) for fi in range(1, len(wld_frames)))
                )
                anc_static = bool(dm.get("ancestor_chain_is_static", True))

                satisfied = (
                    appear_changed
                    if mkind == "appearance"
                    else (geom_changed if mkind == "geometric" else (appear_changed or geom_changed))
                )

                if role == "static":
                    if local_changed or (anc_static and world_changed):
                        findings.append({
                            "level": "fail",
                            "tier": "tier2_contracts",
                            "code": "static-detail-drift",
                            "detail_id": did,
                            "layer": dm.get("layer_id"),
                            "message": f"detail {did!r} declared motion_role='static' drifted across frames.",
                        })
                elif role == "dynamic":
                    if not satisfied:
                        findings.append({
                            "level": "fail",
                            "tier": "tier2_contracts",
                            "code": "dynamic-detail-unanimated",
                            "detail_id": did,
                            "layer": dm.get("layer_id"),
                            "motion_kind": mkind,
                            "message": f"detail {did!r} declared motion_role='dynamic' (motion_kind={mkind!r}) exhibited zero local animation.",
                        })
                elif role == "conditional":
                    if cond_active is True:
                        if not satisfied:
                            findings.append({
                                "level": "fail",
                                "tier": "tier2_contracts",
                                "code": "dynamic-detail-unanimated",
                                "detail_id": did,
                                "layer": dm.get("layer_id"),
                                "motion_kind": mkind,
                                "message": f"conditional detail {did!r} (condition_active=true, motion_kind={mkind!r}) exhibited zero local animation.",
                            })
                    elif cond_active is False:
                        if local_changed or (anc_static and world_changed):
                            findings.append({
                                "level": "fail",
                                "tier": "tier2_contracts",
                                "code": "static-detail-drift",
                                "detail_id": did,
                                "layer": dm.get("layer_id"),
                                "message": f"conditional detail {did!r} (condition_active=false) drifted while inactive.",
                            })
                    else:
                        if not satisfied:
                            indeterminate.append({
                                "check": "conditional-detail-coverage",
                                "tier": "tier2_contracts",
                                "detail_id": did,
                                "reason": (
                                    f"conditional detail {did!r} has omitted condition_active and remained static "
                                    f"(condition={cond_desc!r}); cannot verify whether trigger condition was met."
                                ),
                            })

            for (lid_k, pid_k, _sig), dids in sorted(sibling_sigs.items()):
                if len(dids) >= 3:
                    findings.append({
                        "level": "warn",
                        "tier": "tier3_heuristics",
                        "code": "uniform-detail-motion",
                        "layer": lid_k,
                        "parent_id": pid_k,
                        "detail_ids": list(dids),
                        "message": (
                            f"parent {pid_k!r} has {len(dids)} dynamic sibling details ({', '.join(dids)}) sharing identical "
                            "operator parameters without synchronized=true; vary phase, amplitude, or timing for natural motion."
                        ),
                    })

    tier4 = {
        "state": "PENDING_HUMAN_REVIEW",
        "code": "pending-human-review",
        "message": "Automated scene QA checks temporal loop continuity, detail coverage, and dither stability; human visual review is required for Tier-4 acceptance.",
    }
    return _build_four_tier_report(
        subject=str(spec.get("name", "scene")),
        findings=findings,
        indeterminate=indeterminate,
        overridden=[],
        tier4_record=tier4,
        metrics={
            "frames": n_frames,
            "seam": seam_metrics,
            "dither_shimmer": shimmer_metrics,
        },
    )


def format_qa_report(rep: Dict[str, Any]) -> str:
    """Compact LLM-readable four-tier epistemic QA summary."""
    t1 = rep["tier1_invariants"]
    t2 = rep["tier2_contracts"]
    t3 = rep["tier3_heuristics"]
    t4 = rep["tier4_artistic"]
    lines = [
        f"QA ({rep['subject']}): "
        f"T1={t1['state']}({t1['count']}) "
        f"T2={t2['state']}({t2['count']}) "
        f"T3={t3['state']}({t3['count']}) "
        f"T4={t4['state']}",
    ]
    if rep["overridden_checks"]:
        ov = ", ".join(f"{o['key']}={o['value']}" for o in rep["overridden_checks"])
        lines.append(f"AUDIT: overridden checks: {ov}")
    for ind in rep["indeterminate_checks"]:
        lines.append(f"INDETERMINATE [{ind['check']}] ({ind['tier']}): {ind['reason']}")
    for f in rep["findings"]:
        tag = f.get("level", "warn").upper()
        tier_s = f.get("tier", "tier3_heuristics").replace("tier", "T").split("_")[0]
        lines.append(f"{tag} [{tier_s}:{f['code']}] {f['message']}")
    if t4["state"] == "PENDING_HUMAN_REVIEW":
        lines.append(f"T4 [{t4['code']}] {t4['message']}")
    return "\n".join(lines)
