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

import copy
import json
import math
import re
from hashlib import blake2b
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np

from .anatomy import (
    _DEFORM_FRAME_ROLES,
    AnatomySpec,
    SpecError,
    check_anatomy_f0,
    connected_components_mask,
)
from .anim import DEFAULT_CHECKS, STYLE_CHECKS, AnimSpec, ResolvedFrame
from .animlint import lint_animation
from .grid import Grid
from .layers import LayersSpec, _eff_z, check_layers_f0, compute_composite_stack
from .lint import lint_grid
from .palette import CHARSET, load_palette, parse_hex, srgb_to_lab, to_hex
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
from .vfx_ops import ephemeral_vfx_mask, extract_non_vfx_grid
from .visual_plan import verify_master_acceptance

QA_REPORT_SCHEMA = "pixelsmith-qa-report/1"

_TIER1_CODES = {
    "lock-invalidated",
    "layer-composite-mismatch",
    "frame0-ownership-mismatch",
    "frame0-layer-composite-mismatch",
    "composite-mismatch-f0",
    "provenance-unknown-opaque",
    "unowned-pixels",
    "unowned-segments",
    "missing-frame-parts",
    "palette-too-large",
    "palette-exceeds-255",
    "empty",
    "empty-sprite",
    "empty-composite",
    "deform-hole-created",
}

_TIER2_CODES = {
    "material-color-violation",
    "scene-palette-violation",
    "scene-component-missing",
    "structural-attachment-broken",
    "material-deform-violation",
    "deform-connectivity-broken",
    "motion-layer-collision",
    "motion-out-of-bounds",
    "grip-contact-insufficient",
    "repair-scope-violation",
    "downstream-base-regression",
    "joint-disconnected",
    "joint-contact-insufficient",
    "joint-gap",
    "wrong-contact-zone",
    "forbidden-contact",
    "pin-violation",
    "underpaint-gap",
    "underpaint-coverage-gap",
    "motion-coverage-tear",
    "underpaint-incomplete",
    "underpaint-overwrites-visible",
    "underpaint-outside-occluder",
    "underpaint-exceeds-expected-coverage",
    "unrestored-hole",
    "new-part-hole",
    "area-drift",
    "part-area-drift",
    "part-split",
    "part-disconnected",
    "topology-change",
    "wrong-parent",
    "left-behind",
    "mirror-asymmetry",
    "seam-break",
    "segment-seam-gap",
    "ownership-swap-anomaly",
    "dynamic-detail-unanimated",
    "static-detail-drift",
    "frozen-torso-in-active-motion",
    "single-limb-only-motion",
    "excessive-deform-role-ratio",
    "part-missing",
    "weapon-limb-length-drift",
    "uncontrolled-calm-shimmer",
}

# v1.6.0 Era-1 structural & Era-2 anti-stiffness thresholds
_ERA1_PART_MISSING_MIN_F0_AREA_PX = 4
_ERA1_WEAPON_NAME_TOKENS = frozenset({
    "sword", "blade", "axe", "spear", "staff", "weapon", "bow", "shield",
    "dagger", "hammer", "mace", "club", "wand", "scythe", "lance", "halberd",
    "claw", "gun",
})
_ERA1_WEAPON_SUFFIX_SUBSTRS: Tuple[str, ...] = (
    "sword", "blade", "axe", "spear", "staff", "weapon", "shield",
    "dagger", "hammer", "mace", "wand", "scythe", "lance", "halberd", "claw", "gun",
)
_ERA1_WEAPON_RIGID_SURFACE_CLASSES = frozenset({"metal", "bone"})
_ERA1_WEAPON_MIN_F0_SPAN_PX = 6.0
_ERA1_WEAPON_LENGTH_DRIFT_MAX = 0.25
_ERA1_WEAPON_FORESHORTEN_DEG = 35.0
_ERA1_LEGACY_STRIKE_DRIFT_MAX = 0.35
_ERA1_LEGACY_STRIKE_AREA_DRIFT_MAX = 0.15

_ERA1_CALM_SHIMMER_MIN_FRAMES = 4
_ERA1_CALM_SHIMMER_FRAME_RATIO_MIN = 0.80

_ERA2_DYNAMIC_ACTION_TOKENS = frozenset({
    "run", "gallop", "sprint", "jump", "leap", "attack", "slash", "swipe",
    "strike", "swing", "finisher", "combo", "special", "lunge", "pounce",
    "slam", "bite", "claw", "death", "die",
})
_ERA2_MELEE_ACTION_TOKENS = frozenset({
    "attack", "slash", "swipe", "strike", "swing", "finisher", "combo",
    "special", "claw", "bite", "slam", "lunge",
})
_ERA2_NON_MELEE_TOKENS = frozenset({
    "thrust", "jab", "projectile", "cast", "ranged", "shoot", "bow", "magic", "beam",
})
_ERA2_MIN_FRAMES = 10
_ERA2_MIN_CANVAS_DIM = 48
_ERA2_SPINE_CURVATURE_MULTI_MIN_DEG = 8.0
_ERA2_SPINE_CURVATURE_SINGLE_MIN_DEG = 6.0
_ERA2_SPINE_JITTER_NEIGHBOR_RATIO = 0.40
_ERA2_SPINE_TOKEN_HINTS = frozenset({
    "torso", "trunk", "core", "chest", "pelvis", "spine", "abdomen", "waist",
    "upper", "lower", "shoulders", "carapace", "thorax", "sternum", "hip", "hips", "back",
})
_ERA2_SPINE_SEGMENT_TOKENS = frozenset({
    "torso", "trunk", "core", "chest", "pelvis", "spine", "abdomen", "waist",
    "shoulders_carapace", "carapace", "upper_torso", "lower_torso", "upper_body", "lower_body", "body",
})
_ERA2_STRIKE_LIMB_TOKENS = _ERA1_WEAPON_NAME_TOKENS | frozenset({
    "arm", "hand", "fist", "paw", "jaw", "mouth", "tail", "tentacle", "horn", "wing",
})
_ERA2_SMEAR_PROXIMITY_RADIUS_PX = 4
_ERA2_SMEAR_MIN_PIXELS = 8
_ERA2_SMEAR_DISCONNECTED_RATIO_MIN = 0.60
_ERA2_ANTICIPATION_REVERSE_RATIO_MIN = 0.03
_ERA2_ANTICIPATION_AR_CHANGE_MIN = 0.05
_ERA2_ANTICIPATION_DECLARED_MOTION_PX = 2.0
_ERA2_IMPACT_AR_CHANGE_MIN = 0.06
_ERA2_IMPACT_LUNGE_MIN_PX = 4.0
_ERA2_IMPACT_HOLD_DURATION_MULT = 1.4
_ERA2_IMPACT_HOLD_MOTION_MIN_PX = 3.0

_POLISH_DEFORM_CMDS = frozenset({
    "ground_squash",
    "exaggerate_part",
    "limb_smear",
    "sculpt_ribbon",
    "sculpt_contour",
})
_POLISH_RECOLOR_CMDS = frozenset({"relight_clusters", "pixel_craft_clean"})
_POLISH_DEFORM_OP_KINDS = frozenset(f"polish:{c}" for c in _POLISH_DEFORM_CMDS)
_PATCH_CMD_FLAG_KEYS: Tuple[str, ...] = (
    "has_polish_deform",
    "has_polish_recolor",
    "has_raw_paint",
    "has_raw_recolor",
    "has_raw_deform",
)
_RE_AT_BODY_ROW = re.compile(r"^[0-9a-zA-Z.~]+$")
_RE_PATCH_LAYER = re.compile(r"^layer\s+(\S+)(.*)$")
_RE_PATCH_OWN = re.compile(r"^own\s+([A-Za-z0-9_.\-]+)(.*)$")
_RE_PATCH_SET = re.compile(r"^set\s+-?\d+\s*,\s*-?\d+\s+(\S)(.*)$")
_RE_PATCH_FILL = re.compile(r"^fill\s+-?\d+\s*,\s*-?\d+\s*,\s*-?\d+\s*,\s*-?\d+\s+(\S)(.*)$")
_RE_PATCH_REPLACE = re.compile(r"^replace\s+(\S)\s+(\S)(.*)$")
_RE_PATCH_AT = re.compile(r"^at\s+-?\d+\s*,\s*-?\d+(.*)$")


def _spec_ephemeral_targets(spec: AnimSpec) -> Tuple[Set[str], Set[str], Set[Tuple[str, str]]]:
    """Return `(ephemeral_layers, ephemeral_parts, ephemeral_part_layers)` declared on `spec`."""
    eph_layers: Set[str] = set()
    eph_parts: Set[str] = set()
    eph_part_layers: Set[Tuple[str, str]] = set()
    anat = getattr(spec, "anatomy_spec", None)
    if anat is not None:
        for pname, pdef in anat.parts.items():
            if getattr(pdef, "ephemeral_vfx", False):
                eph_parts.add(pname)
    lspec = getattr(spec, "layers_spec", None)
    if lspec is not None:
        for ldef in lspec.layers:
            lid_low = ldef.id.lower()
            segs_on_l = [s for s in lspec.segments.values() if s.layer == ldef.id]
            if ("vfx" in lid_low) or ("smear" in lid_low) or (segs_on_l and all(s.ephemeral_vfx for s in segs_on_l)):
                eph_layers.add(ldef.id)
        for sdef in lspec.segments.values():
            if sdef.ephemeral_vfx:
                eph_part_layers.add((sdef.part, sdef.layer))
    return eph_layers, eph_parts, eph_part_layers


def _is_ephemeral_cursor(
    active_layer: Optional[str],
    active_own: Optional[str],
    ephemeral_layers: Set[str],
    ephemeral_parts: Set[str],
    ephemeral_part_layers: Set[Tuple[str, str]],
) -> bool:
    """Match runtime VFX classification in `layers.py`/`anatomy.py` for active `layer`/`own` cursor."""
    if active_layer is not None:
        lid_low = active_layer.lower()
        if ("vfx" in lid_low) or ("smear" in lid_low) or (active_layer in ephemeral_layers):
            return True
    if active_own is not None and active_own in ephemeral_parts:
        return True
    if active_layer is not None and active_own is not None and (active_own, active_layer) in ephemeral_part_layers:
        return True
    return False


def _scan_patch_cmd_flags(
    text: str,
    *,
    ephemeral_layers: Optional[Set[str]] = None,
    ephemeral_parts: Optional[Set[str]] = None,
    ephemeral_part_layers: Optional[Set[Tuple[str, str]]] = None,
) -> Dict[str, bool]:
    """Classify patch/override_patch commands cleanly, ignoring comments, `.` clears, and VFX writes."""
    flags = {k: False for k in _PATCH_CMD_FLAG_KEYS}
    eph_l = ephemeral_layers if ephemeral_layers is not None else set()
    eph_p = ephemeral_parts if ephemeral_parts is not None else set()
    eph_pl = ephemeral_part_layers if ephemeral_part_layers is not None else set()

    active_layer: Optional[str] = None
    active_own: Optional[str] = None
    in_at_block = False
    at_is_deform = False
    at_is_vfx = False

    for raw_ln in text.splitlines():
        code_ln = raw_ln.split("#", 1)[0].strip()
        if not code_ln:
            in_at_block = False
            continue
        toks = code_ln.split()
        cmd0 = toks[0]
        if in_at_block and len(toks) == 1 and _RE_AT_BODY_ROW.fullmatch(cmd0):
            if (not at_is_deform) and (not at_is_vfx) and any(ch not in (".", "~") for ch in cmd0):
                flags["has_raw_paint"] = True
                flags["has_raw_recolor"] = True
            continue
        in_at_block = False

        m_layer = _RE_PATCH_LAYER.match(code_ln)
        if m_layer:
            lid_arg = m_layer.group(1)
            active_layer = None if lid_arg == "-" else lid_arg
            continue
        m_own = _RE_PATCH_OWN.match(code_ln)
        if m_own:
            pid_arg = m_own.group(1)
            active_own = None if pid_arg == "-" else pid_arg
            continue

        cur_is_vfx = _is_ephemeral_cursor(active_layer, active_own, eph_l, eph_p, eph_pl)

        if cmd0 in _POLISH_DEFORM_CMDS:
            flags["has_polish_deform"] = True
            continue
        if cmd0 in _POLISH_RECOLOR_CMDS:
            flags["has_polish_recolor"] = True
            continue
        if cmd0 == "deform_clear":
            flags["has_raw_deform"] = True
            continue

        m_set = _RE_PATCH_SET.match(code_ln)
        if m_set:
            ch_t, rest_t = m_set.group(1), m_set.group(2)
            if ch_t == "." or cur_is_vfx:
                continue
            if "--deform" in rest_t.split():
                flags["has_raw_deform"] = True
            else:
                flags["has_raw_paint"] = True
                flags["has_raw_recolor"] = True
            continue

        m_fill = _RE_PATCH_FILL.match(code_ln)
        if m_fill:
            ch_t, rest_t = m_fill.group(1), m_fill.group(2)
            if ch_t == "." or cur_is_vfx:
                continue
            if "--deform" in rest_t.split():
                flags["has_raw_deform"] = True
            else:
                flags["has_raw_paint"] = True
                flags["has_raw_recolor"] = True
            continue

        m_rep = _RE_PATCH_REPLACE.match(code_ln)
        if m_rep:
            cb_t = m_rep.group(2)
            if cb_t != ".":
                flags["has_raw_recolor"] = True
            continue

        m_at = _RE_PATCH_AT.match(code_ln)
        if m_at:
            in_at_block = True
            at_is_vfx = cur_is_vfx
            at_is_deform = ("--deform" in m_at.group(1).split()) and (not cur_is_vfx)
            if at_is_deform:
                flags["has_raw_deform"] = True
            continue

        if cmd0 == "copy" and not cur_is_vfx:
            flags["has_raw_paint"] = True
    return flags


def _frame_own_patch_flags(spec: AnimSpec, rf: ResolvedFrame) -> Dict[str, bool]:
    """Scan only `rf`'s own `patch` and `override_patch` files (no ancestor propagation)."""
    merged = {k: False for k in _PATCH_CMD_FLAG_KEYS}
    eph_l, eph_p, eph_pl = _spec_ephemeral_targets(spec)
    for rel in (rf.spec.patch, rf.spec.override_patch):
        if not rel:
            continue
        p = spec.dir / rel
        if not p.is_file():
            continue
        f_sub = _scan_patch_cmd_flags(
            p.read_text(encoding="utf-8", errors="ignore"),
            ephemeral_layers=eph_l,
            ephemeral_parts=eph_p,
            ephemeral_part_layers=eph_pl,
        )
        for k, v in f_sub.items():
            if v:
                merged[k] = True
    return merged


def _frame_chain_patch_flags(
    spec: AnimSpec,
    rf: ResolvedFrame,
    frames_by_id: Mapping[str, ResolvedFrame],
    f0_id: str,
) -> Dict[str, bool]:
    """Aggregate patch/override_patch command flags along `rf`'s non-master base chain."""
    merged = {k: False for k in _PATCH_CMD_FLAG_KEYS}
    visited: Set[str] = set()
    cur: Optional[ResolvedFrame] = rf
    while cur is not None and cur.spec.id not in visited:
        visited.add(cur.spec.id)
        f_cur = _frame_own_patch_flags(spec, cur)
        for k, v in f_cur.items():
            if v:
                merged[k] = True
        base_id = cur.spec.base
        if not base_id or base_id == "master" or base_id == f0_id:
            break
        cur = frames_by_id.get(base_id)
    return merged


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


def _matched_flat_f0_orphan_coords(
    g0_data: np.ndarray,
    g_data: np.ndarray,
    f0_orph: np.ndarray,
    cand_pts: Sequence[Tuple[int, int]],
    *,
    lin: Optional[Any],
    anatomy_spec: Optional[Any],
    consumed_f0: Set[Tuple[int, int]],
) -> Set[Tuple[int, int]]:
    """Match translated Frame-0 1px features (e.g. hand-drawn eyes/nose) 1-to-1 on flat clips."""
    if anatomy_spec is not None or not f0_orph.any() or not cand_pts:
        return set()
    h, w = g_data.shape
    f0_ys, f0_xs = np.nonzero(f0_orph)
    f0_pts = [
        (int(rx), int(ry))
        for ry, rx in zip(f0_ys.tolist(), f0_xs.tolist())
        if (int(rx), int(ry)) not in consumed_f0
    ]
    if not f0_pts or len(f0_pts) > 64 or len(cand_pts) > 64:
        return set()

    # Keep only Frame-0 orphans embedded in a non-uniform textured feature patch (>=2 neighbor colors)
    textured_f0: List[Tuple[int, int]] = []
    for rx, ry in f0_pts:
        nbr_colors: Set[int] = set()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                ox, oy = rx + dx, ry + dy
                nbr_colors.add(int(g0_data[oy, ox]) if (0 <= ox < w and 0 <= oy < h) else -1)
        if len(nbr_colors) >= 2:
            textured_f0.append((rx, ry))
    if not textured_f0:
        return set()

    pairs: List[Tuple[int, int, int, int, int, int]] = []
    for px, py in cand_pts:
        if lin is not None and int(lin.lineage_class[py, px]) == LINEAGE_MASTER_DISPLACED:
            continue
        col = int(g_data[py, px])
        for rx, ry in textured_f0:
            dx_c = px - rx
            dy_c = py - ry
            if abs(dx_c) > 3 or abs(dy_c) > 3 or col != int(g0_data[ry, rx]):
                continue
            nbr_matches = 0
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dy == 0 and dx == 0:
                        continue
                    nx, ny = px + dx, py + dy
                    ox, oy = rx + dx, ry + dy
                    c_cur = int(g_data[ny, nx]) if (0 <= nx < w and 0 <= ny < h) else -1
                    c_f0 = int(g0_data[oy, ox]) if (0 <= ox < w and 0 <= oy < h) else -1
                    if c_cur == c_f0:
                        nbr_matches += 1
            if nbr_matches >= 6:
                pairs.append((-nbr_matches, abs(dx_c) + abs(dy_c), py, px, ry, rx))

    pairs.sort()
    used_cur: Set[Tuple[int, int]] = set()
    used_f0: Set[Tuple[int, int]] = set()
    for _, _, py, px, ry, rx in pairs:
        if (px, py) in used_cur or (rx, ry) in used_f0:
            continue
        used_cur.add((px, py))
        used_f0.add((rx, ry))
    return used_cur


def _intentional_1px_set(
    visual_plan: Optional[Dict[str, Any]],
    *,
    grid_shape: Optional[Tuple[int, int]] = None,
    part_grid: Optional[np.ndarray] = None,
    part_names: Optional[Sequence[str]] = None,
) -> Set[Tuple[int, int]]:
    out: Set[Tuple[int, int]] = set()
    if not visual_plan:
        return out
    pg = visual_plan.get("pixel_grammar") or {}
    for item in pg.get("intentional_1px") or []:
        for pt in item.get("coords") or []:
            out.add((int(pt[0]), int(pt[1])))
    for item in pg.get("intentional_clusters") or []:
        if item.get("kind") == "negative_space":
            continue
        for pt in item.get("coords") or []:
            out.add((int(pt[0]), int(pt[1])))
        if item.get("mask") is not None and grid_shape is not None:
            from .masks import build_mask_from_spec
            mh, mw = grid_shape
            m = build_mask_from_spec(item["mask"], mw, mh) > 0
            ys, xs = np.nonzero(m)
            for py, px in zip(ys.tolist(), xs.tolist()):
                out.add((int(px), int(py)))
        if item.get("part") and part_grid is not None and part_names is not None:
            name_to_idx = {n: i for i, n in enumerate(part_names)}
            pidx = name_to_idx.get(str(item["part"]))
            if pidx is not None:
                ys, xs = np.nonzero(part_grid == pidx)
                for py, px in zip(ys.tolist(), xs.tolist()):
                    out.add((int(px), int(py)))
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
            "qa_stage": "QA-4",
            "enforcement_class": "detect",
            "disposition": "review_required",
            "severity": "low",
            "confidence": "medium",
            "category": "spatial_coherence",
            "detection_method": "detail_hierarchy_scale_coverage",
            "canvas": [int(canvas_w), int(canvas_h)],
            "scales": sorted(scales),
            "evidence": {"canvas": [int(canvas_w), int(canvas_h)], "declared_scales": sorted(scales)},
            "message": (
                f"visual_plan.detail_hierarchy on {canvas_w}x{canvas_h} asset declares only 'primary' scale; "
                "consider adding secondary/tertiary/micro structural details where appropriate."
            ),
            "recommended_action": "Add secondary/tertiary/micro detail entries or set pixel_grammar.minimal_style=true for intentionally minimalist art.",
        }]
    return []


def _emissive_or_vfx_chars(
    visual_plan: Optional[Dict[str, Any]],
    palette: Optional[Sequence[Tuple[int, int, int]]] = None,
) -> Set[int]:
    chars: Set[int] = set()
    if not visual_plan:
        return chars
    rgb_to_idx = {tuple(int(c) for c in col): idx for idx, col in enumerate(palette)} if palette else {}
    for mdef in (visual_plan.get("materials") or {}).values():
        lr = mdef.get("lighting_response")
        is_em = mdef.get("surface_class") in ("emissive", "vfx") or (isinstance(lr, dict) and bool(lr.get("emissive")))
        if is_em:
            for ch in mdef.get("palette_chars") or []:
                pos = CHARSET.find(ch)
                if pos >= 0:
                    chars.add(pos)
            for hx in mdef.get("palette_hex") or []:
                try:
                    rgb = parse_hex(hx)
                    if rgb in rgb_to_idx:
                        chars.add(rgb_to_idx[rgb])
                except ValueError:
                    pass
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

    # Build part -> union of allowed palette indices (supporting both palette_chars and palette_hex)
    rgb_to_grid_idx = {tuple(int(c) for c in col): idx for idx, col in enumerate(grid.palette)}

    def _mat_allowed_indices(mdef: Dict[str, Any]) -> Set[int]:
        out_idx = {CHARSET.find(ch) for ch in (mdef.get("palette_chars") or []) if CHARSET.find(ch) >= 0}
        for hx in mdef.get("palette_hex") or []:
            rgb = parse_hex(hx)
            if rgb in rgb_to_grid_idx:
                out_idx.add(rgb_to_grid_idx[rgb])
        return out_idx

    part_allowed: Dict[str, Set[int]] = {}
    for _mid, mdef in mats.items():
        allowed_idx = _mat_allowed_indices(mdef)
        for pname in mdef.get("assigned_parts") or []:
            part_allowed.setdefault(pname, set()).update(allowed_idx)

    if not part_allowed:
        # Global union check when no per-part material assignment exists
        all_allowed: Set[int] = set()
        for mdef in mats.values():
            all_allowed.update(_mat_allowed_indices(mdef))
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
    if grip_contracts is None:
        return [], [{"check": "grip-contact-insufficient", "tier": "tier2_contracts", "reason": "no grip_contracts declared"}]
    if len(grip_contracts) == 0:
        return [], []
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
    exempt = _intentional_1px_set(
        visual_plan, grid_shape=grid.data.shape, part_grid=part_grid, part_names=part_names
    )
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
    emissive = _emissive_or_vfx_chars(visual_plan, palette=grid.palette)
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
    part_grid: Optional[np.ndarray] = None,
    part_names: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Tier-3: Pixel cluster coherence (lone-pixel / checkerboard density) and 1x silhouette readability."""
    op = grid.data >= 0
    n_op = int(op.sum())
    if n_op == 0:
        return [], {"opaque_px": 0, "lone_ratio": 0.0, "checker_2x2": 0, "fill_ratio": 0.0}

    exempt = _intentional_1px_set(
        visual_plan, grid_shape=grid.data.shape, part_grid=part_grid, part_names=part_names
    )
    orph = _orphan_mask_8conn(grid.data)
    if exempt or (lin is not None):
        oys, oxs = np.nonzero(orph)
        for py, px in zip(oys.tolist(), oxs.tolist()):
            if (lin is not None and int(lin.lineage_class[py, px]) == LINEAGE_VFX_SMEAR) or _is_exempt_micro_or_pulse_pixel(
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


def _populate_post_filter_evidence(
    final_findings: Sequence[Dict[str, Any]],
    evidence_store: Optional[Dict[int, Dict[str, Any]]],
    raw_ev_by_id: Dict[int, Dict[str, Any]],
    *,
    default_frame: Any = 0,
) -> None:
    """Populate caller's opt-in `evidence_store` strictly from post-filter finding indices."""
    if evidence_store is None:
        return
    evidence_store.clear()
    for idx, f in enumerate(final_findings):
        raw = raw_ev_by_id.get(id(f))
        if raw is not None and "per_frame" in raw:
            evidence_store[idx] = raw
            continue
        frame_k = f.get("frame", default_frame)
        if raw is not None:
            evidence_store[idx] = {"per_frame": {frame_k: raw}}
        else:
            coords_pt = [(int(pt[0]), int(pt[1])) for pt in (f.get("coords") or [])]
            bb = f.get("bbox")
            if bb is None and coords_pt:
                bb = _coords_bbox(coords_pt)
            evidence_store[idx] = {
                "per_frame": {
                    frame_k: {
                        "frame": frame_k,
                        "bbox": list(bb) if bb is not None else None,
                        "coords": coords_pt,
                        "layer": f.get("layer"),
                    }
                }
            }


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
    evidence_store: Optional[Dict[int, Dict[str, Any]]] = None,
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
    findings.extend(
        check_receding_limb_contrast(
            grid,
            anatomy_spec=anatomy_spec,
            layers_spec=layers_spec,
            frame_id="master",
        )
    )
    cl_f, cl_metrics = check_cluster_and_silhouette(grid, visual_plan, frame_id="master")
    findings.extend(cl_f)
    findings.extend(
        check_low_detail_large_parts(
            grid,
            anatomy_spec=anatomy_spec,
            layers_spec=layers_spec,
            visual_plan=visual_plan,
            frame_id="master",
            is_static=True,
        )
    )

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
    raw_ev_by_id: Dict[int, Dict[str, Any]] = {}
    if evidence_store is not None:
        for f in findings:
            coords_pt = [(int(pt[0]), int(pt[1])) for pt in (f.get("coords") or [])]
            bb = f.get("bbox")
            if bb is None and coords_pt:
                bb = _coords_bbox(coords_pt)
            raw_ev_by_id[id(f)] = {
                "frame": f.get("frame", "master"),
                "bbox": list(bb) if bb is not None else None,
                "coords": coords_pt,
                "layer": f.get("layer"),
            }
    findings = _filter_ignored_tier3(findings, ignored_codes)
    _populate_post_filter_evidence(findings, evidence_store, raw_ev_by_id, default_frame="master")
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
    evidence_store: Optional[Dict[int, Dict[str, Any]]] = None,
    strict_anti_stiffness: bool = False,
) -> Dict[str, Any]:
    """Run four-tier epistemic QA across a resolved animation (with provenance when available)."""
    findings: List[Dict[str, Any]] = []
    indeterminate: List[Dict[str, Any]] = []
    anim_raw_ev_by_id: Dict[int, Dict[str, Any]] = {}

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
                if (lin_o is not None and int(lin_o.lineage_class[py, px]) == LINEAGE_VFX_SMEAR) or _is_exempt_micro_or_pulse_pixel(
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
    f0_nv_op = extract_non_vfx_grid(f0, spec).data >= 0
    f0_comps = len(connected_components_mask(f0_nv_op, 8))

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
                rf.m2_state.layer_colors,
                rf.m2_state.layer_parts,
                spec.layers_spec,
                z_override=rf.m2_state.layer_z_override,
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
            consumed_f0_orphs: Set[Tuple[int, int]] = set()
            unmatched_orphs: List[Tuple[int, int]] = []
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
                        consumed_f0_orphs.add((rx, ry))
                elif bool(f0_orph[py, px]) and int(g.data[py, px]) == int(g0.data[py, px]):
                    was_f0_orph = True
                    consumed_f0_orphs.add((px, py))
                if was_f0_orph:
                    continue
                unmatched_orphs.append((px, py))

            shifted_f0_orphs = _matched_flat_f0_orphan_coords(
                g0.data,
                g.data,
                f0_orph,
                unmatched_orphs,
                lin=lin,
                anatomy_spec=spec.anatomy_spec,
                consumed_f0=consumed_f0_orphs,
            )
            for px, py in unmatched_orphs:
                if (px, py) in shifted_f0_orphs:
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
                _po_rec = {
                    "level": "warn",
                    "tier": "tier3_heuristics",
                    "code": "part-local-orphan",
                    "frame": fid,
                    "coords": part_orphs[:32],
                    "count": len(part_orphs),
                    "message": f"frame ({fid}): {len(part_orphs)} new 1px orphan pixel(s) not present in master (e.g. {part_orphs[:6]}).",
                }
                findings.append(_po_rec)
                if evidence_store is not None:
                    _pts = [(int(p[0]), int(p[1])) for p in part_orphs]
                    anim_raw_ev_by_id[id(_po_rec)] = {"frame": fid, "bbox": _coords_bbox(_pts), "coords": _pts, "layer": None}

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
            # Excludes ephemeral VFX, explicit `--deform` (`LINEAGE_LOCAL_DEFORM = 10`), and `polish:*` / `mold:*`.
            eph_mask_cur = ephemeral_vfx_mask(rf, spec)
            paint_mask = (
                op
                & ((cls == LINEAGE_PATCH_PAINT) | (cls == LINEAGE_PATCH_COPY))
                & (cls != LINEAGE_LOCAL_DEFORM)
                & (~eph_mask_cur)
            )
            if has_rig_or_disp and paint_mask.any():
                if op_table is not None:
                    pys_p, pxs_p = np.nonzero(paint_mask)
                    for py, px in zip(pys_p.tolist(), pxs_p.tolist()):
                        rec_p = op_table.get(int(lin.op_id_grid[py, px]))
                        if rec_p is not None and str(rec_p.op_kind).startswith(("polish:", "mold:")):
                            paint_mask[py, px] = False
                else:
                    c_flags = _frame_chain_patch_flags(spec, rf, by_fid, f0.spec.id)
                    if (c_flags["has_polish_deform"] or c_flags["has_polish_recolor"]) and not c_flags["has_raw_paint"]:
                        paint_mask[:, :] = False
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

            # 2) Isolated stationary erase (erased by standard set/fill/replace, NOT by move/move_part/shift,
            # vfx_clear on VFX pixels, or explicit deform_clear / fill:deform segment swap clears)
            erased = (~op) & (base_rf.grid.data >= 0)
            if has_rig_or_disp and erased.any() and op_table is not None:
                base_lin = _frame_composite_lineage(base_rf)
                base_eph = ephemeral_vfx_mask(base_rf, spec)
                eys, exs = np.nonzero(erased)
                stat_erases: List[Tuple[int, int]] = []
                for py, px in zip(eys.tolist(), exs.tolist()):
                    if bool(base_eph[py, px]) or (base_lin is not None and int(base_lin.lineage_class[py, px]) == LINEAGE_VFX_SMEAR):
                        continue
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

            # 3) Isolated in-place recolor on stationary pixels (exempting motion:*, polish:*, and mold:* ops)
            recol = op & (cls == LINEAGE_PATCH_RECOLOR)
            if has_rig_or_disp and recol.any():
                rys, rxs = np.nonzero(recol)
                rcoords: List[Tuple[int, int]] = []
                if op_table is not None:
                    for py, px in zip(rys.tolist(), rxs.tolist()):
                        oid_r = int(lin.op_id_grid[py, px])
                        rec_r = op_table.get(oid_r)
                        if rec_r is not None and (
                            rec_r.motion_op_id is not None
                            or str(rec_r.op_kind).startswith(("motion:", "polish:", "mold:"))
                        ):
                            continue
                        rcoords.append((int(px), int(py)))
                else:
                    # Condition C5 (op_table=None parity): exempt Polish/motion recolor frames without raw set/replace
                    c_flags = _frame_chain_patch_flags(spec, rf, by_fid, f0.spec.id)
                    eff_motion = (
                        getattr(spec, "motion_plan_spec", None) is not None
                        or motion_plan is not None
                        or motion_ctx is not None
                    )
                    pure_polish_recolor = c_flags["has_polish_recolor"] and not c_flags["has_raw_recolor"]
                    pure_motion_recolor = eff_motion and not c_flags["has_raw_recolor"]
                    if not (pure_polish_recolor or pure_motion_recolor):
                        rcoords = [(int(px), int(py)) for py, px in zip(rys.tolist(), rxs.tolist())]
                max_recol_total = max(24, int(0.15 * max(1, int(op.sum()))))
                if 1 <= len(rcoords) <= max_recol_total:
                    oid0 = int(lin.op_id_grid[rcoords[0][1], rcoords[0][0]])
                    rec0 = op_table.get(oid0) if op_table else None
                    op_ref = f"{rec0.source_file}:{rec0.line_no}" if rec0 else f"op:{oid0}"
                    _rc_rec = {
                        "level": "warn",
                        "tier": "tier3_heuristics",
                        "code": "pixel-conservation-anomaly",
                        "subcode": "stationary-recolor",
                        "frame": fid,
                        "coords": rcoords[:64],
                        "op_ref": op_ref,
                        "count": len(rcoords),
                        "message": f"frame ({fid}): {len(rcoords)} localized in-place recolor pixel(s) at {rcoords[:6]} via {op_ref}.",
                    }
                    findings.append(_rc_rec)
                    if evidence_store is not None:
                        _rpts = [(int(p[0]), int(p[1])) for p in rcoords]
                        anim_raw_ev_by_id[id(_rc_rec)] = {"frame": fid, "bbox": _coords_bbox(_rpts), "coords": _rpts, "layer": None}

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

        # D. VFX-aware detached-part / stray-fragments check (layer-aware recomposite for M2)
        non_vfx_op = extract_non_vfx_grid(rf, spec).data >= 0
        cur_comps = connected_components_mask(non_vfx_op, 8)
        extra_big = [c for c in cur_comps if len(c) >= 3]
        f0_big = [c for c in connected_components_mask(f0_nv_op, 8) if len(c) >= 3]
        if len(extra_big) > len(f0_big):
            # Identify smallest extra component(s) as stray fragments
            by_sz = sorted(extra_big, key=len)
            stray = by_sz[0]
            _st_rec = {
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
            }
            findings.append(_st_rec)
            if evidence_store is not None:
                _spts = [(int(p[0]), int(p[1])) for p in stray]
                anim_raw_ev_by_id[id(_st_rec)] = {"frame": fid, "bbox": _coords_bbox(_spts), "coords": _spts, "layer": None}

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
    eff_choreo = _resolve_anim_choreo(spec, choreo, frames)
    if eff_plan is not None or motion_ctx is not None:
        m_f, m_ind = _evaluate_motion_qa(
            spec,
            frames,
            motion_plan=eff_plan,
            motion_ctx=motion_ctx,
            visual_plan=visual_plan,
            choreo=eff_choreo,
            exempt_1px=exempt_1px,
            op_table=op_table,
        )
        findings.extend(m_f)
        indeterminate.extend(m_ind)

    # 2c. Whole-Body Anti-Stiffness, High-Frame Static Inflation, Attack VFX/Arc & Receding Limb Depth QA
    findings.extend(
        evaluate_whole_body_and_action_qa(
            spec,
            frames,
            choreo=eff_choreo,
            op_table=op_table,
        )
    )
    findings.extend(
        _evaluate_high_frame_static_inflation(
            spec,
            frames,
            choreo=eff_choreo,
        )
    )
    if frames:
        findings.extend(
            check_receding_limb_contrast(
                frames[0].grid,
                anatomy_spec=spec.anatomy_spec,
                layers_spec=spec.layers_spec,
                m1_state=frames[0].m1_state,
                m2_state=frames[0].m2_state,
                frame_id=frames[0].spec.id,
            )
        )
        findings.extend(
            _evaluate_v151_craft_anim_qa(
                spec,
                frames,
                existing_findings=findings,
                visual_plan=visual_plan,
                choreo=eff_choreo,
                op_table=op_table,
            )
        )
        findings.extend(
            _check_excessive_deform_role_ratio(
                spec,
                frames,
                choreo=eff_choreo,
            )
        )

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

    # 4. Overridden check audit + Era-1/Era-2 intent & anti-stiffness checks + Tier-3 ignore filtering
    overridden = audit_overridden_checks(spec, ignored_codes=ignored_codes)
    if frames:
        v16_findings, v16_overridden = _evaluate_v160_intent_and_antistiffness_qa(
            spec,
            frames,
            existing_findings=findings,
            visual_plan=visual_plan,
            motion_plan=eff_plan,
            choreo=eff_choreo,
            op_table=op_table,
            strict_anti_stiffness=strict_anti_stiffness,
        )
        findings.extend(v16_findings)
        overridden.extend(v16_overridden)
    findings = _filter_ignored_tier3(findings, ignored_codes)
    _populate_post_filter_evidence(findings, evidence_store, anim_raw_ev_by_id, default_frame=(frames[0].spec.id if frames else 0))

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
        veto_f, veto_ind = check_rigid_material_vetoes(motion_plan, visual_plan, spec=spec)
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


# ---------------------------------------------------------------------------
# Task 7: Whole-Body Anti-Stiffness, Static Inflation, Attack & Limb Depth QA
# ---------------------------------------------------------------------------

_TORSO_CORE_TOKENS = frozenset({"torso", "trunk", "core", "chest", "pelvis", "spine", "abdomen", "waist"})
_IDLE_ACTION_TOKENS = frozenset({"idle", "breathe", "breath", "blink", "rest", "stand", "wait", "stoic"})
_ACTIVE_ACTION_TOKENS = frozenset({
    "walk", "run", "sprint", "trot", "gallop", "jump", "leap", "hop", "attack", "slash", "strike", "swipe",
    "finisher", "combo", "special", "claw", "thrust", "lunge", "pounce", "slam", "bite", "punch", "kick",
    "hurt", "hit", "damage", "death", "die", "fall", "power", "cast", "shoot", "fire", "swing", "dash",
    "dodge", "roll", "climb", "swim",
})


def _is_idle_action_clip(spec: AnimSpec, choreo: Optional[Dict[str, Any]] = None) -> bool:
    """Return True if choreography or spec name/dir classifies the clip as idle-like."""
    if choreo is not None:
        ac = str(choreo.get("action_class", "")).lower()
        if ac:
            return ac in ("idle", "stoic_cast")
    name_toks = set(re.split(r"[_\-\s]+", spec.name.lower()))
    dir_toks = set(re.split(r"[_\-\s]+", spec.dir.name.lower()))
    if name_toks & (_IDLE_ACTION_TOKENS | _ACTIVE_ACTION_TOKENS):
        return bool(name_toks & _IDLE_ACTION_TOKENS) and not bool(name_toks & _ACTIVE_ACTION_TOKENS)
    return bool(dir_toks & _IDLE_ACTION_TOKENS) and not bool(dir_toks & _ACTIVE_ACTION_TOKENS)


def _check_excessive_deform_role_ratio(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    choreo: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Tier-2 anti-gaming guard: reject excessive or idle deform-role declarations."""
    n = len(frames)
    if n == 0:
        return []
    deform_frames = [
        rf.spec.id
        for rf in frames
        if getattr(rf.spec, "role", None) in _DEFORM_FRAME_ROLES
    ]
    deform_cnt = len(deform_frames)
    if deform_cnt == 0:
        return []
    is_idle = _is_idle_action_clip(spec, choreo)
    ratio = deform_cnt / float(n)
    if is_idle or (n >= 4 and ratio > 0.40):
        reason = (
            f"idle clip declares {deform_cnt}/{n} deform-role frame(s) ({deform_frames})"
            if is_idle
            else f"{deform_cnt}/{n} frames ({ratio:.0%} > 40%) declare deform roles ({deform_frames})"
        )
        return [{
            "level": "fail",
            "tier": "tier2_contracts",
            "code": "excessive-deform-role-ratio",
            "frame": deform_frames[0],
            "deform_frames": deform_frames,
            "deform_count": deform_cnt,
            "frame_count": n,
            "deform_ratio": round(ratio, 4),
            "is_idle": is_idle,
            "message": f"{spec.name!r}: excessive deform-role ratio: {reason}.",
        }]
    return []


def _resolve_anim_choreo(
    spec: AnimSpec,
    choreo: Optional[Dict[str, Any]],
    frames: Sequence[ResolvedFrame],
) -> Optional[Dict[str, Any]]:
    if choreo is not None:
        return choreo
    ch_rel = getattr(spec, "choreography", None)
    if not ch_rel:
        return None
    ch_p = spec.dir / str(ch_rel)
    if not ch_p.is_file():
        return None
    try:
        from .choreo import load_choreography

        return load_choreography(
            str(ch_p),
            anatomy_spec=spec.anatomy_spec,
            valid_frame_ids={rf.spec.id for rf in frames},
        )
    except (OSError, SpecError):
        return None


def _part_mask_on_resolved_frame(rf: ResolvedFrame, part_idx: int, spec: AnimSpec) -> np.ndarray:
    if rf.m2_state is not None and spec.layers_spec is not None:
        m = np.zeros((rf.grid.height, rf.grid.width), dtype=bool)
        for ld in spec.layers_spec.vis_layers_desc:
            m |= (rf.m2_state.layer_parts[ld.id] == part_idx) & (rf.m2_state.layer_colors[ld.id] >= 0)
        return m
    if rf.m1_state is not None:
        return (rf.m1_state.part_grid == part_idx) & (rf.grid.data >= 0)
    return np.zeros((rf.grid.height, rf.grid.width), dtype=bool)


def _is_torso_or_core_part(pname: str, anat: AnatomySpec) -> bool:
    low = pname.lower()
    toks = set(re.split(r"[_\-\s]+", low))
    if toks & _TORSO_CORE_TOKENS:
        return True
    if low in ("body", "upper_body", "lower_body"):
        return True
    pdef = anat.parts.get(pname)
    return bool(
        pdef is not None
        and pdef.parent is None
        and not pdef.is_attachment_unit
        and not pdef.ephemeral_vfx
        and "vfx" not in toks
    )


def _is_leg_part(pname: str) -> bool:
    toks = set(re.split(r"[_\-\s]+", pname.lower()))
    return bool(toks & {"leg", "legs", "foot", "feet", "boot", "boots", "hoof", "hooves", "paw", "paws", "thigh", "shin"})


def _part_chain_root(pname: str, anat: AnatomySpec) -> str:
    if _is_torso_or_core_part(pname, anat):
        return "__core__"
    cur = pname
    seen: Set[str] = {cur}
    while cur in anat.parts:
        parent = anat.parts[cur].parent
        if parent is None or _is_torso_or_core_part(parent, anat) or parent in seen:
            break
        seen.add(parent)
        cur = parent
    return cur


def _part_rotation_deg(rf: ResolvedFrame, pname: str, spec: AnimSpec) -> float:
    st = rf.m2_state if rf.m2_state is not None else rf.m1_state
    if st is None:
        return 0.0
    rots = getattr(st, "rotations", None) or {}
    best = 0.0
    if pname in rots:
        best = max(best, abs(float(rots[pname].theta_deg)))
    if rf.m2_state is not None and spec.layers_spec is not None:
        for sdef in spec.layers_spec.segments.values():
            if sdef.part == pname:
                for key in (sdef.id, f"segment:{sdef.id}"):
                    if key in rots:
                        best = max(best, abs(float(rots[key].theta_deg)))
    return best


def _did_part_articulate(
    pname: str,
    f0: ResolvedFrame,
    active_frames: Sequence[ResolvedFrame],
    spec: AnimSpec,
    anat: AnatomySpec,
) -> Tuple[bool, float, float]:
    """Return `(moved, max_disp_px, total_travel_px)` for a part across frames."""
    pidx = anat.part_to_idx[pname]
    m0 = _part_mask_on_resolved_frame(f0, pidx, spec)
    area0 = int(m0.sum())
    if area0 == 0:
        return False, 0.0, 0.0
    ys0, xs0 = np.nonzero(m0)
    c0 = (float(xs0.mean()), float(ys0.mean()))
    tr0 = (
        f0.m2_state.transforms.get(pname)
        if f0.m2_state is not None
        else (f0.m1_state.transforms.get(pname) if f0.m1_state is not None else None)
    )
    rot0 = _part_rotation_deg(f0, pname, spec)

    moved = False
    max_disp = 0.0
    pts: List[Tuple[float, float]] = [c0]
    for rf in active_frames:
        tr_k = (
            rf.m2_state.transforms.get(pname)
            if rf.m2_state is not None
            else (rf.m1_state.transforms.get(pname) if rf.m1_state is not None else None)
        )
        if tr0 is not None and tr_k is not None and tr_k != tr0:
            moved = True
        if abs(_part_rotation_deg(rf, pname, spec) - rot0) >= 1.5:
            moved = True
        mk = _part_mask_on_resolved_frame(rf, pidx, spec)
        if mk.any():
            ysk, xsk = np.nonzero(mk)
            ck = (float(xsk.mean()), float(ysk.mean()))
            pts.append(ck)
            disp = math.hypot(ck[0] - c0[0], ck[1] - c0[1])
            max_disp = max(max_disp, disp)
            if disp >= 0.4:
                moved = True
        if int((m0 ^ mk).sum()) >= max(4, int(area0 * 0.03)):
            moved = True
        if rf.m2_state is not None and f0.m2_state is not None and spec.layers_spec is not None:
            internal_diff = 0
            for ld in spec.layers_spec.vis_layers_desc:
                inter_l = (
                    (f0.m2_state.layer_parts[ld.id] == pidx)
                    & (rf.m2_state.layer_parts[ld.id] == pidx)
                    & (f0.m2_state.layer_colors[ld.id] >= 0)
                    & (rf.m2_state.layer_colors[ld.id] >= 0)
                )
                if inter_l.any():
                    internal_diff += int(
                        (rf.m2_state.layer_colors[ld.id][inter_l] != f0.m2_state.layer_colors[ld.id][inter_l]).sum()
                    )
        else:
            inter = m0 & mk
            internal_diff = int((rf.grid.data[inter] != f0.grid.data[inter]).sum()) if inter.any() else 0
        if internal_diff >= max(4, int(area0 * 0.04)):
            moved = True

    total_travel = sum(
        math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        for i in range(len(pts) - 1)
    )
    return moved, max_disp, total_travel


def _expand_choreo_ref(ref: str, anat: AnatomySpec) -> List[str]:
    if ref.startswith("group:"):
        gname = ref[6:]
        return list(anat.groups.get(gname, ()))
    return [ref] if ref in anat.part_to_idx else []


def _bbox_span_px(grids: Sequence[Grid]) -> int:
    bbs = [g.bbox() for g in grids]
    valid = [b for b in bbs if b is not None]
    if len(valid) < 2:
        return 0
    return max(
        max(b[0] for b in valid) - min(b[0] for b in valid),
        max(b[1] for b in valid) - min(b[1] for b in valid),
        max(b[2] for b in valid) - min(b[2] for b in valid),
        max(b[3] for b in valid) - min(b[3] for b in valid),
    )


def evaluate_whole_body_and_action_qa(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    choreo: Optional[Dict[str, Any]] = None,
    op_table: Optional[BuildOpTable] = None,
) -> List[Dict[str, Any]]:
    """Shared Task 7 whole-body participation (Tier-2) and attack VFX/arc (Tier-3) checks."""
    if len(frames) < 2:
        return []
    findings: List[Dict[str, Any]] = []
    f0 = frames[0]
    anat = spec.anatomy_spec

    # 1. Whole-body anti-stiffness checks (`frozen-torso-in-active-motion` & `single-limb-only-motion`)
    if anat is not None:
        if choreo is not None:
            mc = choreo.get("motion_contract") or {}
            action_class = str(choreo.get("action_class", "")).lower()
            body_min = float(mc.get("body_participation_min", 0.0))
            part_roles = choreo.get("part_roles") or {}
            quiet_parts: Set[str] = set()
            part_to_role_group: Dict[str, str] = {}
            for pref, role in part_roles.items():
                expanded = _expand_choreo_ref(str(pref), anat)
                for pname in expanded:
                    if role in ("quiet", "pinned_anchor"):
                        quiet_parts.add(pname)
                    elif str(pref).startswith("group:"):
                        part_to_role_group[pname] = str(pref)
            for qref in mc.get("off_action_quiet_parts") or []:
                quiet_parts.update(_expand_choreo_ref(str(qref), anat))
            rf_by_id = {rf.spec.id: rf for rf in frames}
            active_frames = [
                rf_by_id[b["frame_id"]]
                for b in (choreo.get("beats") or [])
                if b.get("phase") != "neutral" and b.get("frame_id") in rf_by_id
            ] or list(frames[1:])
        else:
            name_toks = set(re.split(r"[_\-\s]+", spec.name.lower()))
            is_idle_like = bool(name_toks & _IDLE_ACTION_TOKENS) and not bool(name_toks & _ACTIVE_ACTION_TOKENS)
            if len(frames) < 8 or is_idle_like:
                body_min = 0.0
            else:
                body_min = 0.4
            action_class = spec.name
            quiet_parts = set()
            part_to_role_group = {}
            active_frames = list(frames[1:])

        non_vfx_parts = [
            pname
            for pname, pdef in anat.parts.items()
            if not pdef.ephemeral_vfx and _part_mask_on_resolved_frame(f0, anat.part_to_idx[pname], spec).any()
        ]
        if body_min > 0.0 and non_vfx_parts:
            part_motion: Dict[str, Tuple[bool, float, float]] = {
                pname: _did_part_articulate(pname, f0, active_frames, spec, anat)
                for pname in non_vfx_parts
            }
            moved_parts = {p for p, (mv, _, _) in part_motion.items() if mv}
            torso_parts = [p for p in non_vfx_parts if _is_torso_or_core_part(p, anat)]
            active_torso = [p for p in torso_parts if p not in quiet_parts]
            if active_torso and not any(p in moved_parts for p in active_torso):
                findings.append({
                    "level": "fail",
                    "tier": "tier2_contracts",
                    "code": "frozen-torso-in-active-motion",
                    "parts": active_torso,
                    "body_participation_min": body_min,
                    "message": (
                        f"active {action_class or 'rigged'} motion leaves torso/core part(s) {active_torso} frozen "
                        f"(body_participation_min={body_min:.2f}; animate torso shift/bob/yaw or declare torso 'quiet' / body_participation_min=0.0)."
                    ),
                })

            movable_non_quiet = [p for p in non_vfx_parts if p not in quiet_parts]

            def _unit_key(p: str) -> str:
                if _is_torso_or_core_part(p, anat):
                    return "__core__"
                if p in part_to_role_group:
                    return part_to_role_group[p]
                return f"chain:{_part_chain_root(p, anat)}"

            all_units = {_unit_key(p) for p in movable_non_quiet}
            moved_non_quiet = [p for p in movable_non_quiet if p in moved_parts]
            moved_units = {_unit_key(p) for p in moved_non_quiet}
            non_leg_movable = [p for p in movable_non_quiet if not _is_leg_part(p)]
            all_leg_only = bool(moved_non_quiet) and all(_is_leg_part(p) for p in moved_non_quiet) and bool(non_leg_movable) and not any(
                p in moved_parts for p in non_leg_movable
            )
            if len(all_units) >= 2 and ((0 < len(moved_units) <= 1) or all_leg_only):
                findings.append({
                    "level": "fail",
                    "tier": "tier2_contracts",
                    "code": "single-limb-only-motion",
                    "moved_parts": sorted(moved_non_quiet),
                    "moved_units": sorted(moved_units),
                    "available_units": sorted(all_units),
                    "message": (
                        f"active {action_class or 'rigged'} motion animates only {sorted(moved_units)} "
                        f"while torso and other limbs {sorted(all_units - moved_units)} remain frozen."
                    ),
                })

    # 2. Attack missing VFX or arc (`attack-missing-vfx-or-arc`, Tier-3)
    if choreo is not None:
        ac = str(choreo.get("action_class", "")).lower()
        is_attack_arc = ac.startswith("attack") or ac in ("slash", "claw_swipe")
    else:
        toks_a = set(re.split(r"[_\-\s]+", spec.name.lower()))
        if not (toks_a & {"attack", "slash", "swipe", "claw", "strike", "thrust"}):
            toks_a |= set(re.split(r"[_\-\s]+", spec.dir.name.lower()))
        is_attack_arc = bool(toks_a & {"attack", "slash", "swipe", "claw", "strike"}) and ("thrust" not in toks_a)

    if is_attack_arc:
        vfx_layers = list(((choreo or {}).get("motion_contract") or {}).get("vfx_layers") or [])
        has_vfx = False
        if vfx_layers:
            if spec.layers_spec is not None:
                has_vfx = any(
                    rf.m2_state is not None and lid in rf.m2_state.layer_colors and bool((rf.m2_state.layer_colors[lid] >= 0).any())
                    for rf in frames
                    for lid in vfx_layers
                )
            else:
                has_vfx = True
        if not has_vfx:
            for rf in frames:
                lin_r = _frame_composite_lineage(rf)
                if lin_r is not None and bool((lin_r.lineage_class == LINEAGE_VFX_SMEAR).any()):
                    has_vfx = True
                    break
                if bool(ephemeral_vfx_mask(rf, spec).any()):
                    has_vfx = True
                    break
        if not has_vfx and op_table is not None:
            has_vfx = any(rec.op_kind == "vfx_smear" for rec in op_table.ops)

        has_arc = False
        if anat is not None:
            non_core_non_vfx = [
                pname
                for pname, pdef in anat.parts.items()
                if not pdef.ephemeral_vfx and not _is_torso_or_core_part(pname, anat)
            ]
            for pname in non_core_non_vfx:
                rot_vals = [_part_rotation_deg(rf, pname, spec) for rf in frames]
                if rot_vals and (max(rot_vals) - min(rot_vals)) >= 12.0:
                    has_arc = True
                    break
                _, disp, travel = _did_part_articulate(pname, f0, frames[1:], spec, anat)
                if disp >= 5.0 and travel >= 6.0:
                    has_arc = True
                    break
        else:
            nv_grids = [extract_non_vfx_grid(rf, spec) for rf in frames]
            op0 = max(1, int((nv_grids[0].data >= 0).sum()))
            max_vs_f0 = max((int((g.data != nv_grids[0].data).sum()) for g in nv_grids[1:]), default=0)
            if _bbox_span_px(nv_grids) >= 4 or max_vs_f0 >= max(16, int(0.10 * op0)):
                has_arc = True

        if not has_vfx and not has_arc:
            findings.append({
                "level": "warn",
                "tier": "tier3_heuristics",
                "code": "attack-missing-vfx-or-arc",
                "message": (
                    f"{spec.name!r}: attack animation lacks both declared VFX/smear pixels (`vfx_smear_arc`/`vfx_layers`) "
                    "and significant weapon/limb arc rotation or swing."
                ),
            })

    return findings


def _evaluate_high_frame_static_inflation(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    choreo: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Detect high-frame active non-idle specs masquerading as animated via <=2px static flicker."""
    if len(frames) < 8:
        return []
    if choreo is not None:
        ac = str(choreo.get("action_class", "")).lower()
        if ac in ("idle", "stoic_cast"):
            return []
    else:
        name_toks = set(re.split(r"[_\-\s]+", spec.name.lower()))
        dir_toks = set(re.split(r"[_\-\s]+", spec.dir.name.lower()))
        if name_toks & (_IDLE_ACTION_TOKENS | _ACTIVE_ACTION_TOKENS):
            if (name_toks & _IDLE_ACTION_TOKENS) and not (name_toks & _ACTIVE_ACTION_TOKENS):
                return []
        elif (dir_toks & _IDLE_ACTION_TOKENS) and not (dir_toks & _ACTIVE_ACTION_TOKENS):
            return []

    nv_grids = [extract_non_vfx_grid(rf, spec) for rf in frames]
    op0 = int((nv_grids[0].data >= 0).sum())
    if op0 == 0:
        return []
    bb0 = nv_grids[0].bbox()
    bbox_changed = any(g.bbox() != bb0 for g in nv_grids[1:])
    max_step_px = max((int((nv_grids[i].data != nv_grids[i - 1].data).sum()) for i in range(1, len(nv_grids))), default=0)
    max_vs_f0_px = max((int((nv_grids[i].data != nv_grids[0].data).sum()) for i in range(1, len(nv_grids))), default=0)
    px_floor = max(4, int(0.015 * op0))
    if (not bbox_changed) and max_vs_f0_px < px_floor:
        return [{
            "level": "warn",
            "tier": "tier3_heuristics",
            "code": "high-frame-static-inflation",
            "frames": len(frames),
            "max_step_changed_px": max_step_px,
            "max_vs_f0_changed_px": max_vs_f0_px,
            "opaque_px": op0,
            "threshold_px": px_floor,
            "message": (
                f"{spec.name!r}: {len(frames)}-frame non-idle animation has zero silhouette bbox change "
                f"and trivial net pixel displacement (max_vs_f0={max_vs_f0_px}px < floor {px_floor}px over {op0}px sprite; max_step={max_step_px}px)."
            ),
        }]
    return []


_EXCLUDED_MELEE_TOKENS = frozenset({"thrust", "jab", "projectile", "cast", "ranged", "shoot", "bow", "magic", "stoic"})
_TELEPORT_EVENTS = frozenset({"teleport", "blink", "dash_blink"})
_DISSOLVE_EVENTS = frozenset({"dissolve", "evaporate", "fade", "vanish"})
_EXEMPT_DETAIL_SURFACES = frozenset({"vfx", "emissive", "liquid", "slime"})


def _is_slime_context(name: str, visual_plan: Optional[Dict[str, Any]]) -> bool:
    if "slime" in name.lower():
        return True
    if isinstance(visual_plan, dict):
        subj = str(visual_plan.get("subject") or "").lower()
        if "slime" in subj:
            return True
    return False


def _part_surface_class(part_name: str, visual_plan: Optional[Dict[str, Any]]) -> Optional[str]:
    if not isinstance(visual_plan, dict):
        return None
    mats = visual_plan.get("materials")
    if not isinstance(mats, dict):
        return None
    for mdef in mats.values():
        if not isinstance(mdef, dict):
            continue
        assigned = mdef.get("assigned_parts") or []
        if part_name in assigned:
            sc = mdef.get("surface_class")
            return str(sc).lower() if sc is not None else None
    return None


def _mask_bbox_xyxy(mask: np.ndarray) -> Optional[Tuple[int, int, int, int]]:
    if not mask.any():
        return None
    ys, xs = np.nonzero(mask)
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))


def check_low_detail_large_parts(
    grid: Grid,
    *,
    anatomy_spec: Optional[AnatomySpec] = None,
    layers_spec: Optional[LayersSpec] = None,
    m1_state: Optional[Any] = None,
    m2_state: Optional[Any] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    frame_id: str = "f0",
    style: Optional[str] = None,
    spec_name: str = "",
    is_static: bool = False,
) -> List[Dict[str, Any]]:
    """Detect flat/low-poly large parts (`n_int >= 80px`) strictly on `op4` x top-most visible non-VFX composite owner."""
    if anatomy_spec is None:
        return []
    max_dim = max(grid.width, grid.height)
    if max_dim < 48:
        return []
    if style in ("sketch", "limited"):
        return []
    if isinstance(visual_plan, dict):
        form_m = str(((visual_plan.get("form") or {}).get("mode") or "")).lower()
        if form_m == "flat_cel":
            return []
    if _is_slime_context(spec_name, visual_plan):
        return []

    h, w = grid.height, grid.width
    if m2_state is not None:
        comp_part = m2_state.stack.comp_part
    elif m1_state is not None:
        comp_part = m1_state.part_grid
    elif layers_spec is not None:
        from .layers import init_m2_frame0

        comp_part = init_m2_frame0(layers_spec).stack.comp_part
    else:
        comp_part = anatomy_spec.parts_grid

    ephem_pidxs = {
        anatomy_spec.part_to_idx[pname]
        for pname, pdef in anatomy_spec.parts.items()
        if pdef.ephemeral_vfx
    }
    ephem_m = np.isin(comp_part, list(ephem_pidxs)) if ephem_pidxs else np.zeros((h, w), dtype=bool)
    op = (grid.data >= 0) & (~ephem_m)
    if not op.any() or h < 3 or w < 3:
        return []

    op4 = np.zeros((h, w), dtype=bool)
    op4[1:-1, 1:-1] = (
        op[1:-1, 1:-1]
        & op[:-2, 1:-1]
        & op[2:, 1:-1]
        & op[1:-1, :-2]
        & op[1:-1, 2:]
    )

    tier = "tier2_contracts" if max_dim >= 64 else "tier3_heuristics"
    level = "fail" if tier == "tier2_contracts" else "warn"

    out: List[Dict[str, Any]] = []
    for pname, pdef in anatomy_spec.parts.items():
        if pdef.ephemeral_vfx:
            continue
        sc = _part_surface_class(pname, visual_plan)
        if sc in _EXEMPT_DETAIL_SURFACES:
            continue
        pidx = anatomy_spec.part_to_idx[pname]
        int_mask = op4 & (comp_part == pidx)
        n_int = int(int_mask.sum())
        if n_int < 80:
            continue

        uniq_vals = [int(v) for v in np.unique(grid.data[int_mask]).tolist() if int(v) >= 0]
        n_vals = len(uniq_vals)
        max_cc = 0
        cl_ge2 = 0
        for col in uniq_vals:
            cm = int_mask & (grid.data == col)
            for comp in connected_components_mask(cm, 4):
                sz = len(comp)
                if sz > max_cc:
                    max_cc = sz
                if sz >= 2:
                    cl_ge2 += 1
        max_cc_ratio = max_cc / float(n_int)
        cl_ge2_per_100 = 100.0 * cl_ge2 / float(n_int)

        failed = (
            n_vals < 3
            or max_cc_ratio >= 0.75
            or (n_int >= 120 and cl_ge2_per_100 < 2.0)
            or (max_cc_ratio >= 0.58 and cl_ge2_per_100 < 4.5)
        )
        if failed:
            bb = _mask_bbox_xyxy(int_mask)
            out.append({
                "level": level,
                "tier": tier,
                "code": "low-detail-large-part",
                "frame": frame_id,
                "part": pname,
                "bbox": list(bb) if bb is not None else None,
                "interior_px": n_int,
                "interior_values": n_vals,
                "max_cc_ratio": round(max_cc_ratio, 4),
                "clusters_ge2_per_100px": round(cl_ge2_per_100, 2),
                "message": (
                    f"{frame_id} part {pname!r} ({n_int}px interior): low pixel detail density "
                    f"(vals={n_vals}, max_cc={max_cc_ratio:.2f}, cl>=2={cl_ge2_per_100:.2f}/100px; "
                    f"add >=3 tonal values and coherent >=2px surface clusters/AO/rim, see VR-007)."
                ),
            })
    return out


def _evaluate_v151_craft_anim_qa(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    existing_findings: Sequence[Dict[str, Any]],
    visual_plan: Optional[Dict[str, Any]] = None,
    choreo: Optional[Dict[str, Any]] = None,
    op_table: Optional[BuildOpTable] = None,
) -> List[Dict[str, Any]]:
    """Empirically calibrated v1.5.1 production craft QA checks (detail, attack crunch, seams, shimmer, mass, pad)."""
    n = len(frames)
    if n < 2:
        return []
    out: List[Dict[str, Any]] = []
    f0 = frames[0]
    g0 = f0.grid
    h, w = g0.height, g0.width
    max_dim = max(w, h)
    min_dim = min(w, h)
    anat = spec.anatomy_spec

    # Action classification helpers
    is_idle = _is_idle_action_clip(spec, choreo)
    if choreo is not None:
        ac_low = str(choreo.get("action_class", "")).lower()
        is_melee_attack = (
            (ac_low.startswith("attack") or ac_low in ("slash", "claw_swipe"))
            and not any(tok in ac_low for tok in _EXCLUDED_MELEE_TOKENS)
        )
    else:
        toks_name = set(re.split(r"[_\-\s]+", spec.name.lower()))
        toks_dir = set(re.split(r"[_\-\s]+", spec.dir.name.lower()))
        toks_all = toks_name | toks_dir
        is_melee_attack = (
            bool(toks_all & {"attack", "slash", "swipe", "claw", "strike"})
            and not bool(toks_all & _EXCLUDED_MELEE_TOKENS)
        )

    # Precompute non-VFX grids and VFX masks per frame
    nv_grids = [extract_non_vfx_grid(rf, spec).data for rf in frames]
    nv_masks = [arr >= 0 for arr in nv_grids]
    f0_nv_area = int(nv_masks[0].sum())
    f0_bb = _mask_bbox_xyxy(nv_masks[0])

    vfx_masks = _collect_attack_vfx_masks(spec, frames, choreo)

    # 1. `low-detail-large-part` (rigged >= 10f)
    if anat is not None and n >= 10:
        out.extend(
            check_low_detail_large_parts(
                g0,
                anatomy_spec=anat,
                layers_spec=spec.layers_spec,
                m1_state=f0.m1_state,
                m2_state=f0.m2_state,
                visual_plan=visual_plan,
                frame_id=f0.spec.id,
                style=spec.style,
                spec_name=spec.name,
            )
        )

    # 2, 3, 4. Crunchy melee attack checks (`>= 10f`, `>= 48px`)
    if is_melee_attack and n >= 10 and max_dim >= 48 and f0_bb is not None:
        f0_x0, f0_y0, f0_x1, f0_y1 = f0_bb
        f0_bw = max(1, f0_x1 - f0_x0 + 1)
        f0_bh = max(1, f0_y1 - f0_y0 + 1)

        vfx_counts = [int(vm.sum()) for vm in vfx_masks]
        peak_vfx_idx = int(np.argmax(vfx_counts))
        peak_vfx_px = vfx_counts[peak_vfx_idx]
        req_vfx_px = max(12, int(round(0.025 * f0_nv_area)))

        if peak_vfx_px < req_vfx_px:
            out.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "attack-missing-smear-trail",
                "peak_vfx_px": peak_vfx_px,
                "required_vfx_px": req_vfx_px,
                "message": (
                    f"{spec.name!r}: {n}-frame melee attack has peak smear/VFX area {peak_vfx_px}px "
                    f"< required {req_vfx_px}px (add bold vfx_smear_fan / vfx_smear_arc trail on strike frame, see VR-006)."
                ),
            })

        req_ext = max(3, int(math.ceil(0.06 * f0_bw)))
        max_outward_ext = 0
        for idx_f in range(1, n):
            comb_m = nv_masks[idx_f] | vfx_masks[idx_f]
            bb_k = _mask_bbox_xyxy(comb_m)
            if bb_k is not None:
                ext_k = max(0, f0_x0 - bb_k[0], bb_k[2] - f0_x1, f0_y0 - bb_k[1], bb_k[3] - f0_y1)
                if ext_k > max_outward_ext:
                    max_outward_ext = ext_k

        trapped_ratio = 0.0
        if peak_vfx_px >= 12:
            pv_m = vfx_masks[peak_vfx_idx]
            in_box = int(pv_m[f0_y0 : f0_y1 + 1, f0_x0 : f0_x1 + 1].sum())
            trapped_ratio = in_box / float(peak_vfx_px)

        ext_failed = max_outward_ext < req_ext
        trap_failed = peak_vfx_px >= 12 and trapped_ratio > 0.75
        if ext_failed or trap_failed:
            reasons: List[str] = []
            if ext_failed:
                reasons.append(f"outward_ext={max_outward_ext}px < {req_ext}px")
            if trap_failed:
                reasons.append(f"{trapped_ratio:.0%} of peak smear trapped inside f0 bbox")
            out.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "attack-cramped-reach",
                "max_outward_ext_px": max_outward_ext,
                "required_ext_px": req_ext,
                "trapped_vfx_ratio": round(trapped_ratio, 3),
                "message": f"{spec.name!r}: melee attack reach is cramped ({'; '.join(reasons)}).",
            })

        # 4. High-to-low elevation contrast (T3, rigged melee attacks)
        if anat is not None:
            part_roles = (choreo or {}).get("part_roles") or {}
            cand_parts: List[str] = []
            for pref, role in part_roles.items():
                if role == "primary_driver":
                    for pn in _expand_choreo_ref(str(pref), anat):
                        if pn in anat.parts and not anat.parts[pn].ephemeral_vfx:
                            cand_parts.append(pn)
            if not cand_parts:
                cand_parts = [
                    pn for pn, pd in anat.parts.items()
                    if not pd.ephemeral_vfx and not _is_torso_or_core_part(pn, anat) and not _is_leg_part(pn)
                ]
            if not cand_parts:
                cand_parts = [
                    pn for pn, pd in anat.parts.items()
                    if not pd.ephemeral_vfx and not _is_torso_or_core_part(pn, anat)
                ]
            max_y_span = 0.0
            for pn in cand_parts:
                pidx = anat.part_to_idx[pn]
                cy_vals: List[float] = []
                for rf in frames:
                    pm = _part_mask_on_resolved_frame(rf, pidx, spec)
                    if pm.any():
                        pys, _ = np.nonzero(pm)
                        cy_vals.append(float(pys.mean()))
                if len(cy_vals) >= 2:
                    span_p = max(cy_vals) - min(cy_vals)
                    if span_p > max_y_span:
                        max_y_span = span_p
            if cand_parts and max_y_span < 0.14 * f0_bh:
                out.append({
                    "level": "warn",
                    "tier": "tier3_heuristics",
                    "code": "attack-weak-elevation-contrast",
                    "strike_y_span_px": round(max_y_span, 2),
                    "min_y_span_px": round(0.14 * f0_bh, 2),
                    "message": (
                        f"{spec.name!r}: primary strike limb vertical sweep is flat "
                        f"({max_y_span:.1f}px < 14% of {f0_bh}px height; raise windup high and cleave low, see VR-006)."
                    ),
                })

    # 5. `torso-teleport-spike` (T2 rigged >= 6f OR unrigged >= 32px & >= 8f)
    check_teleport = (anat is not None and n >= 6) or (anat is None and max_dim >= 32 and n >= 8)
    if check_teleport:
        torso_thresh = max(6.5, 0.085 * min_dim)
        whole_thresh = max(4.0, 0.05 * min_dim)
        torso_pidxs = (
            [anat.part_to_idx[pn] for pn, pd in anat.parts.items() if not pd.ephemeral_vfx and _is_torso_or_core_part(pn, anat)]
            if anat is not None
            else []
        )
        for i in range(1, n):
            evs_step = {str(e).lower() for e in (list(frames[i - 1].spec.events) + list(frames[i].spec.events))}
            if evs_step & _TELEPORT_EVENTS:
                continue
            spiked_msg: Optional[str] = None
            if torso_pidxs:
                m_t0 = np.zeros((h, w), dtype=bool)
                m_t1 = np.zeros((h, w), dtype=bool)
                for tp in torso_pidxs:
                    m_t0 |= _part_mask_on_resolved_frame(frames[i - 1], tp, spec)
                    m_t1 |= _part_mask_on_resolved_frame(frames[i], tp, spec)
                if m_t0.any() and m_t1.any():
                    y0s, x0s = np.nonzero(m_t0)
                    y1s, x1s = np.nonzero(m_t1)
                    d_t = math.hypot(float(x1s.mean() - x0s.mean()), float(y1s.mean() - y0s.mean()))
                    if d_t > torso_thresh:
                        spiked_msg = (
                            f"step {frames[i - 1].spec.id}->{frames[i].spec.id}: torso centroid jumped "
                            f"{d_t:.2f}px (> {torso_thresh:.2f}px budget)."
                        )
            if spiked_msg is None and nv_masks[i - 1].any() and nv_masks[i].any():
                inter = int((nv_masks[i - 1] & nv_masks[i]).sum())
                union = max(1, int((nv_masks[i - 1] | nv_masks[i]).sum()))
                sil_diff = 1.0 - (inter / float(union))
                y0s, x0s = np.nonzero(nv_masks[i - 1])
                y1s, x1s = np.nonzero(nv_masks[i])
                d_w = math.hypot(float(x1s.mean() - x0s.mean()), float(y1s.mean() - y0s.mean()))
                if sil_diff > 0.72 and d_w > whole_thresh:
                    spiked_msg = (
                        f"step {frames[i - 1].spec.id}->{frames[i].spec.id}: silhouette teleport "
                        f"(1-IoU={sil_diff:.2f} > 0.72 and centroid jump {d_w:.2f}px > {whole_thresh:.2f}px)."
                    )
            if spiked_msg is not None:
                out.append({
                    "level": "fail",
                    "tier": "tier2_contracts",
                    "code": "torso-teleport-spike",
                    "frame": frames[i].spec.id,
                    "message": f"{spec.name!r}: {spiked_msg}",
                })
                break

    # 6. `loop-seam-exceeds-step` (T2 forward cyclic >= 10f)
    if spec.cyclic and n >= 10:
        diffs_step: List[int] = []
        rates_step: List[float] = []
        for i in range(n):
            a = nv_grids[i]
            b = nv_grids[(i + 1) % n]
            u = max(1, int(((a >= 0) | (b >= 0)).sum()))
            d = int((a != b).sum())
            diffs_step.append(d)
            rates_step.append(d / float(u))
        int_rates = rates_step[:-1]
        int_diffs = diffs_step[:-1]
        max_int_rate = max(int_rates)
        med_int_rate = float(np.median(int_rates))
        max_int_px = max(int_diffs)
        seam_rate = rates_step[-1]
        seam_px = diffs_step[-1]
        if (seam_rate > max_int_rate + 0.01) or (
            med_int_rate >= 0.02 and seam_rate > 1.35 * med_int_rate and seam_px > max_int_px + 6
        ):
            out.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "loop-seam-exceeds-step",
                "frame": frames[-1].spec.id,
                "seam_rate": round(seam_rate, 4),
                "max_internal_rate": round(max_int_rate, 4),
                "median_internal_rate": round(med_int_rate, 4),
                "seam_px": seam_px,
                "max_internal_px": max_int_px,
                "message": (
                    f"{spec.name!r}: forward loop wrap seam {frames[-1].spec.id}->{frames[0].spec.id} "
                    f"jumps {seam_rate:.1%} ({seam_px}px) vs internal max {max_int_rate:.1%} ({max_int_px}px)."
                ),
            })

    # 7. `deform-shimmer-budget` (T2 rigged/M2 >= 10f, style not in sketch/limited)
    # Specifically targets full-body pixel-redraw deform churn (`deform_clear`, `at/set/fill --deform`, `direct_grid`),
    # NEVER falsely flagging pure rigid `move_segment` / `rotate_segment method rotsprite` articulated rigs!
    if anat is not None and n >= 10 and spec.style not in ("sketch", "limited"):
        fl_cnt = sum(1 for f in existing_findings if f.get("code") == "flicker")
        po_cnt = sum(1 for f in existing_findings if f.get("code") == "part-local-orphan")
        rd_cnt = sum(1 for f in existing_findings if f.get("code") == "redraw-suspected")
        shimmer_rate = (fl_cnt + po_cnt) / float(n)

        deform_op_ids_by_frame: Dict[str, set[int]] = {}
        frames_by_id_c = {rf.spec.id: rf for rf in frames}
        if op_table is not None:
            for rec in op_table.ops:
                ok = str(rec.op_kind or "")
                fid_r = str(rec.frame_id)
                rf_r = frames_by_id_c.get(fid_r)
                is_decl_def = rf_r is not None and getattr(rf_r.spec, "role", None) in _DEFORM_FRAME_ROLES
                if ok.startswith("mold:"):
                    continue
                if ok.startswith("polish:"):
                    if (not is_decl_def) and ok in _POLISH_DEFORM_OP_KINDS:
                        deform_op_ids_by_frame.setdefault(fid_r, set()).add(int(rec.op_id))
                elif ok in ("deform_clear", "direct_grid") or ":deform" in ok or ok.startswith("deform"):
                    deform_op_ids_by_frame.setdefault(fid_r, set()).add(int(rec.op_id))

        deform_redraw_frames = 0
        deform_heavy_frames = 0
        if f0_nv_area > 0:
            for idx_f in range(1, n):
                rf = frames[idx_f]
                lin_r = _frame_composite_lineage(rf)
                frame_has_deform_op = rf.spec.grid is not None
                def_px = int(nv_masks[idx_f].sum()) if rf.spec.grid is not None else 0
                f_def_ids = deform_op_ids_by_frame.get(rf.spec.id)
                if lin_r is not None and f_def_ids:
                    def_ids_arr = np.array(sorted(f_def_ids), dtype=np.int32)
                    def_mask = nv_masks[idx_f] & np.isin(lin_r.op_id_grid, def_ids_arr)
                    traced_px = int(def_mask.sum())
                    if traced_px > 0:
                        frame_has_deform_op = True
                        def_px = max(def_px, traced_px)
                elif op_table is None and not frame_has_deform_op and (rf.spec.patch or rf.spec.override_patch):
                    own_flags = _frame_own_patch_flags(spec, rf)
                    is_decl_def_f = getattr(rf.spec, "role", None) in _DEFORM_FRAME_ROLES
                    has_deform_cmd = own_flags["has_raw_deform"] or (
                        (not is_decl_def_f) and own_flags["has_polish_deform"]
                    )
                    if has_deform_cmd:
                        frame_has_deform_op = True
                        if lin_r is not None and not is_decl_def_f and spec.mold_spec is None:
                            def_px = int((nv_masks[idx_f] & (lin_r.lineage_class == LINEAGE_LOCAL_DEFORM)).sum())
                        else:
                            chg = int((nv_grids[idx_f] != nv_grids[idx_f - 1]).sum())
                            if chg >= int(0.35 * f0_nv_area):
                                def_px = int(0.75 * f0_nv_area)
                if frame_has_deform_op:
                    deform_redraw_frames += 1
                    if is_idle and def_px >= int(0.70 * f0_nv_area):
                        deform_heavy_frames += 1

        has_deform_churn = deform_redraw_frames >= max(4, math.ceil(0.40 * (n - 1)))
        trip_general = has_deform_churn and shimmer_rate >= 1.35 and rd_cnt >= max(4, math.ceil(0.40 * n))
        trip_idle = is_idle and deform_heavy_frames >= math.ceil(0.50 * (n - 1)) and shimmer_rate >= 1.35
        if trip_general or trip_idle:
            out.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "deform-shimmer-budget",
                "flicker_frames": fl_cnt,
                "part_local_orphan_frames": po_cnt,
                "redraw_suspected_frames": rd_cnt,
                "deform_redraw_frames": deform_redraw_frames,
                "shimmer_per_frame": round(shimmer_rate, 3),
                "deform_heavy_idle_frames": deform_heavy_frames,
                "message": (
                    f"{spec.name!r}: excessive deform shimmer/redraw churn "
                    f"((flicker={fl_cnt}+part_orphan={po_cnt})/{n}={shimmer_rate:.2f} >= 1.35, "
                    f"redraw_suspected={rd_cnt}, deform_frames={deform_redraw_frames}, idle_deform_heavy={deform_heavy_frames})."
                ),
            })

    # 8. `collapse-mass-loss` (T2 >= 10f, exempting slime/liquid and dissolve/fade/vanish events)
    if n >= 10 and f0_nv_area > 0:
        has_dissolve_ev = any(
            str(ev).lower() in _DISSOLVE_EVENTS
            for rf in frames
            for ev in rf.spec.events
        )
        has_slime_mat = _is_slime_context(spec.name, visual_plan)
        if not has_slime_mat and isinstance(visual_plan, dict):
            mats = visual_plan.get("materials") or {}
            if isinstance(mats, dict) and any(
                isinstance(md, dict) and str(md.get("surface_class", "")).lower() in ("slime", "liquid")
                for md in mats.values()
            ):
                has_slime_mat = True
        if not has_dissolve_ev and not has_slime_mat:
            areas = [int(m.sum()) for m in nv_masks]
            min_idx = 1 + int(np.argmin(areas[1:]))
            min_area = areas[min_idx]
            ratio = min_area / float(f0_nv_area)
            if ratio < 0.78:
                out.append({
                    "level": "fail",
                    "tier": "tier2_contracts",
                    "code": "collapse-mass-loss",
                    "frame": frames[min_idx].spec.id,
                    "min_area_px": min_area,
                    "f0_area_px": f0_nv_area,
                    "mass_ratio": round(ratio, 3),
                    "message": (
                        f"{spec.name!r}: non-VFX silhouette mass collapsed to {ratio:.1%} of f0 "
                        f"on {frames[min_idx].spec.id} ({min_area}px vs {f0_nv_area}px < 78% floor)."
                    ),
                })

    # 9. `trailing-static-pad` (strictly non-looping `not spec.loop`, non-idle >= 10f, style not sketch/limited)
    if (not spec.loop) and (not is_idle) and n >= 10 and spec.style not in ("sketch", "limited"):
        def _trailing_run(rate_cap: float) -> int:
            run = 0
            for i in range(n - 1, 0, -1):
                bb_p = _mask_bbox_xyxy(nv_masks[i - 1])
                bb_c = _mask_bbox_xyxy(nv_masks[i])
                if bb_p is None or bb_c is None:
                    break
                b_linf = max(abs(a - b) for a, b in zip(bb_p, bb_c))
                if b_linf > 1:
                    break
                u = max(1, int((nv_masks[i - 1] | nv_masks[i]).sum()))
                r_step = int((nv_grids[i] != nv_grids[i - 1]).sum()) / float(u)
                if r_step < rate_cap:
                    run += 1
                else:
                    break
            return run

        run_35 = _trailing_run(0.035)
        run_40 = _trailing_run(0.040)
        run_60 = _trailing_run(0.060)
        if run_35 >= 5 or run_40 >= math.ceil(0.25 * n):
            out.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "trailing-static-pad",
                "trailing_steps_3_5pct": run_35,
                "trailing_steps_4pct": run_40,
                "message": (
                    f"{spec.name!r}: non-looping clip ends with {max(run_35, run_40)} static-padded trailing step(s) "
                    f"(bbox shift <=1px; replace duplicate padding with a single longer hold duration_ms)."
                ),
            })
        elif run_60 >= 4:
            out.append({
                "level": "warn",
                "tier": "tier3_heuristics",
                "code": "trailing-static-pad",
                "trailing_steps_6pct": run_60,
                "message": (
                    f"{spec.name!r}: non-looping clip ends with {run_60} near-static trailing step(s) (<6% pixel delta, bbox shift <=1px)."
                ),
            })

    return out


# ---------------------------------------------------------------------------
# Task 7b (v1.6.0): Era-1 Structural & Era-2 Anti-Stiffness QA Detectors
# ---------------------------------------------------------------------------


def _wrap_angle_deg(deg: float) -> float:
    """Wrap an angle difference into `[-180.0, 180.0]` degrees."""
    return ((deg + 180.0) % 360.0) - 180.0


def _part_has_active_occlusion(
    anat: AnatomySpec,
    rf: ResolvedFrame,
    pname: str,
    spec: AnimSpec,
    *,
    complete_only: bool = False,
) -> bool:
    """Return True if an `anat.occlusions` rule covers `pname` on `rf` with present occluder."""
    fid = rf.spec.id
    m2_st = getattr(rf, "m2_state", None)
    st = m2_st if m2_st is not None else getattr(rf, "m1_state", None)
    for occ in anat.occlusions:
        if complete_only and not occ.complete_occlusion:
            continue
        occ_part = st.inv_sigma(occ.part) if st is not None else occ.part
        if occ_part != pname:
            continue
        if occ.frames != "all" and fid not in occ.frames:
            continue
        occ_by = st.inv_sigma(occ.occluded_by) if st is not None else occ.occluded_by
        occ_idx = anat.part_to_idx.get(occ_by)
        if occ_idx is not None and _part_mask_on_resolved_frame(rf, occ_idx, spec).any():
            return True
    return False


def _is_weapon_or_rigid_prop(
    pname: str,
    spec: AnimSpec,
    visual_plan: Optional[Dict[str, Any]],
) -> bool:
    """Identify rigid weapons/props, metal surfaces, or Mold `rigid_prop` bones."""
    low = pname.lower()
    toks = set(re.split(r"[_\-\s]+", low))
    if toks & _ERA1_WEAPON_NAME_TOKENS:
        return True
    if any(sub in tok for tok in toks for sub in _ERA1_WEAPON_SUFFIX_SUBSTRS):
        return True
    if _part_surface_class(pname, visual_plan) == "metal":
        return True
    mold = getattr(spec, "mold_spec", None)
    if mold is not None:
        bones = (
            (mold.get("rig") or {}).get("bones")
            if isinstance(mold, dict)
            else getattr(getattr(mold, "rig", None), "bones", None)
        )
        if isinstance(bones, dict):
            for bdef in bones.values():
                if isinstance(bdef, dict):
                    bpart = bdef.get("part")
                    bkind = bdef.get("kind")
                else:
                    bpart = getattr(bdef, "part", None)
                    bkind = getattr(bdef, "kind", None)
                if bpart == pname and bkind == "rigid_prop":
                    return True
    return False


def _is_rigid_weapon_or_bone_part(
    pname: str,
    spec: AnimSpec,
    visual_plan: Optional[Dict[str, Any]],
) -> bool:
    """Identify declared rigid weapon/prop or metal/bone parts without false substring collisions."""
    if _is_weapon_or_rigid_prop(pname, spec, visual_plan):
        return True
    return _part_surface_class(pname, visual_plan) in _ERA1_WEAPON_RIGID_SURFACE_CLASSES


def _pca_major_span_px(mask: np.ndarray) -> float:
    """Return oriented major-axis span (in pixels, inclusive) of foreground coordinates."""
    ys, xs = np.nonzero(mask)
    cnt = int(len(xs))
    if cnt == 0:
        return 0.0
    if cnt == 1:
        return 1.0
    pts = np.column_stack([xs.astype(np.float64), ys.astype(np.float64)])
    pts_c = pts - pts.mean(axis=0)
    cov = np.cov(pts_c, rowvar=False)
    eigvals, eigvecs = np.linalg.eigh(cov)
    major = eigvecs[:, int(np.argmax(eigvals))]
    proj = pts_c @ major
    return float(proj.max() - proj.min()) + 1.0


def _part_mold_is_foreshortened(rf: ResolvedFrame, pname: str) -> bool:
    """Return True if `rf.mold_blueprint` tilts `pname` beyond the foreshortening threshold."""
    bp = getattr(rf, "mold_blueprint", None)
    if bp is None:
        return False
    pt_map = getattr(bp, "part_transforms", None) or {}
    cands: List[Dict[str, Any]] = []
    if pname in pt_map and isinstance(pt_map[pname], dict):
        cands.append(pt_map[pname])
    for xf in pt_map.values():
        if isinstance(xf, dict) and xf.get("part") == pname:
            cands.append(xf)
    for xf in cands:
        yaw = abs(float(xf.get("yaw_deg", 0.0)))
        pitch = abs(float(xf.get("pitch_deg", 0.0)))
        if yaw > _ERA1_WEAPON_FORESHORTEN_DEG or pitch > _ERA1_WEAPON_FORESHORTEN_DEG:
            return True
    return False


def _micro_motion_exempt_for_frame(
    px: int,
    py: int,
    *,
    rf: ResolvedFrame,
    spec: AnimSpec,
    exempt_1px: Set[Tuple[int, int]],
    lin: Optional[Any],
    op_table: Optional[BuildOpTable],
    motion_plan: Optional[Dict[str, Any]],
) -> bool:
    """Check `intentional_1px` and `micro_motion`/`pixel_pulse` exemptions with `op_table=None` parity."""
    w, h = rf.grid.width, rf.grid.height
    if _is_exempt_micro_or_pulse_pixel(
        px, py, w=w, h=h, exempt_1px=exempt_1px, lin=lin, op_table=op_table
    ):
        return True
    if not isinstance(motion_plan, dict):
        return False
    fid = rf.spec.id
    anat = spec.anatomy_spec
    p_grid = (
        rf.m2_state.stack.comp_part
        if rf.m2_state is not None
        else (rf.m1_state.part_grid if rf.m1_state is not None else None)
    )
    rx, ry = (px, py)
    if lin is not None:
        lx, ly = int(lin.root_origin_xy[py, px, 0]), int(lin.root_origin_xy[py, px, 1])
        if 0 <= lx < w and 0 <= ly < h:
            rx, ry = lx, ly
    for op in motion_plan.get("operators") or []:
        if not isinstance(op, dict):
            continue
        okind = str(op.get("kind") or "").lower()
        omode = str(op.get("mode") or "").lower()
        if okind not in ("micro_motion", "pixel_pulse") and omode != "pixel_pulse":
            continue
        o_frames = op.get("frames")
        if isinstance(o_frames, (list, tuple)) and fid not in o_frames:
            continue
        matched_target = True
        o_coords = op.get("coords")
        o_reg = op.get("region")
        o_part = op.get("part") or op.get("target_part")
        if o_coords is not None:
            coord_set = {(int(pt[0]), int(pt[1])) for pt in o_coords}
            matched_target = ((px, py) in coord_set) or ((rx, ry) in coord_set)
        elif o_reg is not None and len(o_reg) == 4:
            x0, y0, rw, rh = (int(v) for v in o_reg)
            in_cur = x0 <= px < x0 + rw and y0 <= py < y0 + rh
            in_root = x0 <= rx < x0 + rw and y0 <= ry < y0 + rh
            matched_target = in_cur or in_root
        elif o_part and anat is not None and p_grid is not None and str(o_part) in anat.part_to_idx:
            matched_target = int(p_grid[py, px]) == anat.part_to_idx[str(o_part)]
        if matched_target:
            return True
    return False


def _extract_flicker_frame_idx(f: Dict[str, Any], frames_by_id: Mapping[str, int], n_frames: int) -> Optional[int]:
    """Resolve finding's target frame index (handles `animlint` `flicker` where `frame=None`)."""
    fid = f.get("frame")
    if isinstance(fid, str) and fid in frames_by_id:
        return frames_by_id[fid]
    msg = str(f.get("message") or "")
    m = re.match(r"^frame\s+(\d+)\s+\(([^)]+)\):", msg)
    if m:
        idx_i = int(m.group(1))
        fid_m = m.group(2)
        if fid_m in frames_by_id:
            return frames_by_id[fid_m]
        if 0 <= idx_i < n_frames:
            return idx_i
    return None


def _principal_axis_vector(
    mask: np.ndarray,
    ref_vec: Optional[np.ndarray] = None,
    *,
    continuous_ref: bool = False,
) -> Optional[np.ndarray]:
    """Return unit eigenvector of foreground mask, consistently oriented with `ref_vec`."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 2:
        return None
    pts = np.column_stack([xs.astype(np.float64), ys.astype(np.float64)])
    pts_c = pts - pts.mean(axis=0)
    cov = np.cov(pts_c, rowvar=False)
    eigvals, eigvecs = np.linalg.eigh(cov)
    if continuous_ref and ref_vec is not None:
        dots = [abs(float(np.dot(eigvecs[:, j], ref_vec))) for j in (0, 1)]
        j_best = 0 if dots[0] >= dots[1] else 1
    else:
        j_best = int(np.argmax(eigvals))
    vec = eigvecs[:, j_best]
    norm = float(np.linalg.norm(vec))
    if norm < 1e-9:
        return None
    vec = vec / norm
    if ref_vec is not None and float(np.dot(vec, ref_vec)) < 0.0:
        vec = -vec
    elif ref_vec is None and vec[1] > 0.0:
        vec = -vec
    return vec


def _measure_signed_spine_angles(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    anat: AnatomySpec,
) -> Tuple[List[float], float, str]:
    """Return `(signed_angles_deg, curvature_threshold_deg, method_name)` from mold or pixel torso."""
    n = len(frames)
    if all(getattr(rf, "mold_blueprint", None) is not None for rf in frames):
        bps = [rf.mold_blueprint for rf in frames]
        if all(
            all(k in bp.landmarks_2d for k in ("spine:pelvis", "spine:mid", "spine:chest"))
            for bp in bps
        ):
            angles: List[float] = []
            for bp in bps:
                p0 = bp.landmarks_2d["spine:pelvis"]
                p1 = bp.landmarks_2d["spine:mid"]
                p2 = bp.landmarks_2d["spine:chest"]
                v1x, v1y = float(p1[0] - p0[0]), float(p1[1] - p0[1])
                v2x, v2y = float(p2[0] - p1[0]), float(p2[1] - p1[1])
                if math.hypot(v1x, v1y) > 1e-9 and math.hypot(v2x, v2y) > 1e-9:
                    angles.append(_wrap_angle_deg(math.degrees(math.atan2(v2y, v2x) - math.atan2(v1y, v1x))))
                else:
                    angles.append(0.0)
            return angles, _ERA2_SPINE_CURVATURE_MULTI_MIN_DEG, "mold_blueprint_spine"
        if any("spine" in (bp.part_transforms or {}) for bp in bps):
            angles = []
            for bp in bps:
                sp_xf = (bp.part_transforms or {}).get("spine") or {}
                angles.append(float(sp_xf.get("chest_pitch_deg", 0.0)) - float(sp_xf.get("pelvis_pitch_deg", 0.0)))
            return angles, _ERA2_SPINE_CURVATURE_MULTI_MIN_DEG, "mold_spine_pitch_delta"

    # Source 2: Multi-part distinct spine/torso segments (>= 2 parts with >= 6px on f0)
    spine_parts: List[Tuple[float, str]] = []
    f0 = frames[0]
    for pn, pd in anat.parts.items():
        if pd.ephemeral_vfx:
            continue
        low_toks = set(re.split(r"[_\-\s]+", pn.lower()))
        if not (_is_torso_or_core_part(pn, anat) or (low_toks & _ERA2_SPINE_TOKEN_HINTS)):
            continue
        if not (low_toks & _ERA2_SPINE_SEGMENT_TOKENS or pn.lower() in _ERA2_SPINE_SEGMENT_TOKENS):
            continue
        m0 = _part_mask_on_resolved_frame(f0, anat.part_to_idx[pn], spec)
        if int(m0.sum()) >= 6:
            ys0, _ = np.nonzero(m0)
            spine_parts.append((float(ys0.mean()), pn))
    if len(spine_parts) >= 2:
        spine_parts.sort(key=lambda item: -item[0])
        p_low, p_up = spine_parts[0][1], spine_parts[-1][1]
        idx_low, idx_up = anat.part_to_idx[p_low], anat.part_to_idx[p_up]
        ref_low: Optional[np.ndarray] = None
        ref_up: Optional[np.ndarray] = None
        angles = []
        for rf in frames:
            v_low = _principal_axis_vector(_part_mask_on_resolved_frame(rf, idx_low, spec), ref_low)
            v_up = _principal_axis_vector(_part_mask_on_resolved_frame(rf, idx_up, spec), ref_up)
            if v_low is not None:
                ref_low = v_low
            if v_up is not None:
                ref_up = v_up
            if v_low is not None and v_up is not None:
                angles.append(_wrap_angle_deg(math.degrees(math.atan2(v_up[1], v_up[0]) - math.atan2(v_low[1], v_low[0]))))
            else:
                angles.append(angles[-1] if angles else 0.0)
        return angles, _ERA2_SPINE_CURVATURE_MULTI_MIN_DEG, "multi_part_spine"

    # Source 3: 1-part undivided torso rotation-invariant 3-band curvature fallback
    torso_cands = [pn for pn, pd in anat.parts.items() if not pd.ephemeral_vfx and _is_torso_or_core_part(pn, anat)]
    if torso_cands:
        t_idx = anat.part_to_idx[torso_cands[0]]
        angles = []
        ref_u: Optional[np.ndarray] = None
        for rf in frames:
            tm = _part_mask_on_resolved_frame(rf, t_idx, spec)
            ys, xs = np.nonzero(tm)
            if len(xs) < 16 or (int(ys.max()) - int(ys.min()) + 1) < 4:
                angles.append(0.0)
                continue
            u = _principal_axis_vector(tm, ref_u, continuous_ref=True)
            if u is None:
                angles.append(0.0)
                continue
            ref_u = u
            v = np.array([-u[1], u[0]], dtype=np.float64)
            pts = np.column_stack([xs.astype(np.float64), ys.astype(np.float64)])
            pts_c = pts - pts.mean(axis=0)
            pu = pts_c @ u
            pv = pts_c @ v
            u0, u1 = float(pu.min()), float(pu.max())
            if u1 - u0 < 4.0:
                angles.append(0.0)
                continue
            q1 = u0 + (u1 - u0) / 3.0
            q2 = u0 + 2.0 * (u1 - u0) / 3.0
            b1 = pu <= q1
            b2 = (pu > q1) & (pu <= q2)
            b3 = pu > q2
            if not (b1.any() and b2.any() and b3.any()):
                angles.append(0.0)
                continue
            p1 = (float(pu[b1].mean()), float(pv[b1].mean()))
            p2 = (float(pu[b2].mean()), float(pv[b2].mean()))
            p3 = (float(pu[b3].mean()), float(pv[b3].mean()))
            ang = math.degrees(math.atan2(p3[1] - p2[1], p3[0] - p2[0]) - math.atan2(p2[1] - p1[1], p2[0] - p1[0]))
            angles.append(_wrap_angle_deg(ang))
        return angles, _ERA2_SPINE_CURVATURE_SINGLE_MIN_DEG, "single_torso_pixel_curvature"

    return [0.0] * n, _ERA2_SPINE_CURVATURE_SINGLE_MIN_DEG, "none"


def _coherent_spine_arc_peak_deg(angles_deg: Sequence[float], thresh_deg: float) -> Tuple[float, List[int]]:
    """Measure peak coherent monotonic-arc bend delta vs f0 (rejecting alternating frame-to-frame jitter)."""
    n = len(angles_deg)
    if n < 2:
        return 0.0, []
    b = [_wrap_angle_deg(float(angles_deg[k]) - float(angles_deg[0])) for k in range(n)]
    coherent_frames: List[int] = []
    peak = 0.0
    nbr_min = _ERA2_SPINE_JITTER_NEIGHBOR_RATIO * thresh_deg
    for k in range(1, n):
        bk = b[k]
        if abs(bk) < thresh_deg:
            continue
        has_same_sign_nbr = any(
            1 <= nbr < n and (bk * b[nbr] > 0.0) and abs(b[nbr]) >= nbr_min
            for nbr in (k - 1, k + 1)
        )
        has_monotonic_build = (
            k >= 2
            and ((b[k] - b[k - 1]) * (b[k - 1] - b[k - 2]) > 0.0)
            and ((b[k] - b[k - 1]) * bk > 0.0)
            and (b[k - 1] * bk >= 0.0)
        )
        if has_same_sign_nbr or has_monotonic_build:
            coherent_frames.append(k)
            if abs(bk) > peak:
                peak = abs(bk)
    return peak, coherent_frames


def _collect_attack_vfx_masks(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    choreo: Optional[Dict[str, Any]],
) -> List[np.ndarray]:
    """Build per-frame bool VFX/smear masks from ephemeral layers/parts, lineage, and `vfx_layers`."""
    vfx_layers = list(((choreo or {}).get("motion_contract") or {}).get("vfx_layers") or [])
    vfx_masks: List[np.ndarray] = []
    for rf in frames:
        vm = ephemeral_vfx_mask(rf, spec).copy()
        lin_r = _frame_composite_lineage(rf)
        if lin_r is not None:
            vm |= (lin_r.lineage_class == LINEAGE_VFX_SMEAR) & (rf.grid.data >= 0)
        if vfx_layers and rf.m2_state is not None:
            for vlid in vfx_layers:
                if vlid in rf.m2_state.layer_colors:
                    vm |= rf.m2_state.layer_colors[vlid] >= 0
        vfx_masks.append(vm)
    return vfx_masks


def _check_era1_part_missing(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    anat: AnatomySpec,
) -> List[Dict[str, Any]]:
    """Emit Tier-2 `part-missing` when a non-VFX part on f0 vanishes to 0px without complete occlusion."""
    out: List[Dict[str, Any]] = []
    f0 = frames[0]
    for pname, pdef in anat.parts.items():
        if pdef.ephemeral_vfx:
            continue
        pidx = anat.part_to_idx[pname]
        a0 = int(_part_mask_on_resolved_frame(f0, pidx, spec).sum())
        if a0 < _ERA1_PART_MISSING_MIN_F0_AREA_PX:
            continue
        missing_fids = [
            rf.spec.id
            for rf in frames[1:]
            if int(_part_mask_on_resolved_frame(rf, pidx, spec).sum()) == 0
            and not _part_has_active_occlusion(anat, rf, pname, spec, complete_only=True)
        ]
        if missing_fids:
            out.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "part-missing",
                "frame": missing_fids[0],
                "part": pname,
                "missing_frames": missing_fids,
                "f0_area_px": a0,
                "message": (
                    f"{spec.name!r}: non-VFX part {pname!r} ({a0}px in {f0.spec.id}) vanished to 0px on "
                    f"frame(s) {missing_fids} without an active complete_occlusion contract."
                ),
            })
    return out


def _check_era1_weapon_limb_length_drift(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    anat: AnatomySpec,
    *,
    visual_plan: Optional[Dict[str, Any]],
    beat_phase: Mapping[str, str],
) -> List[Dict[str, Any]]:
    """Emit Tier-2 `weapon-limb-length-drift` when rigid props/weapons drift >25% without foreshortening."""
    out: List[Dict[str, Any]] = []
    f0 = frames[0]
    is_legacy_hand_2d = (getattr(spec, "mold_spec", None) is None) and not any(
        getattr(rf.spec, "role", None) is not None for rf in frames
    )
    for pname, pdef in anat.parts.items():
        if pdef.ephemeral_vfx or not _is_rigid_weapon_or_bone_part(pname, spec, visual_plan):
            continue
        is_weapon_rigid = _is_weapon_or_rigid_prop(pname, spec, visual_plan)
        pidx = anat.part_to_idx[pname]
        m0 = _part_mask_on_resolved_frame(f0, pidx, spec)
        area0 = int(m0.sum())
        span0 = _pca_major_span_px(m0)
        if area0 < _ERA1_PART_MISSING_MIN_F0_AREA_PX or span0 < _ERA1_WEAPON_MIN_F0_SPAN_PX:
            continue
        worst_drift = 0.0
        worst_fid: Optional[str] = None
        worst_span = span0
        for rf in frames[1:]:
            rf_role = getattr(rf.spec, "role", None)
            if rf_role == "breakdown_smear" or ((not is_weapon_rigid) and rf_role in _DEFORM_FRAME_ROLES):
                continue
            mk = _part_mask_on_resolved_frame(rf, pidx, spec)
            area_k = int(mk.sum())
            if area_k == 0 or _part_has_active_occlusion(anat, rf, pname, spec, complete_only=False):
                continue
            if _part_mold_is_foreshortened(rf, pname):
                continue
            span_k = _pca_major_span_px(mk)
            drift = abs(span_k - span0) / span0
            if is_legacy_hand_2d:
                evs = {str(e).lower() for e in rf.spec.events}
                is_strike_or_ft = bool(evs & {"swing", "hit", "slash", "strike"}) or (
                    beat_phase.get(rf.spec.id) in ("strike", "follow_through", "contact")
                )
                area_drift = abs(area_k - area0) / float(area0)
                if (
                    is_strike_or_ft
                    and area_drift <= _ERA1_LEGACY_STRIKE_AREA_DRIFT_MAX
                    and drift <= _ERA1_LEGACY_STRIKE_DRIFT_MAX
                ):
                    continue
            if drift > _ERA1_WEAPON_LENGTH_DRIFT_MAX and drift > worst_drift:
                worst_drift = drift
                worst_fid = rf.spec.id
                worst_span = span_k
        if worst_fid is not None:
            out.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "weapon-limb-length-drift",
                "frame": worst_fid,
                "part": pname,
                "f0_span_px": round(span0, 2),
                "frame_span_px": round(worst_span, 2),
                "drift_ratio": round(worst_drift, 4),
                "message": (
                    f"frame ({worst_fid}): rigid part {pname!r} principal-axis span drifted {worst_drift:.1%} "
                    f"({span0:.1f}px -> {worst_span:.1f}px > 25% cap on non-smear, non-foreshortened frame)."
                ),
            })
    return out


def _check_era1_uncontrolled_calm_shimmer(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    existing_findings: Sequence[Dict[str, Any]],
    frames_by_id: Mapping[str, int],
    visual_plan: Optional[Dict[str, Any]],
    motion_plan: Optional[Dict[str, Any]],
    choreo: Optional[Dict[str, Any]],
    op_table: Optional[BuildOpTable],
) -> List[Dict[str, Any]]:
    """Emit Tier-2 `uncontrolled-calm-shimmer` when >=80% of calm frames exhibit unexempted shimmer."""
    if spec.style in ("sketch", "limited"):
        return []
    n = len(frames)
    if _is_idle_action_clip(spec, choreo):
        if n < _ERA1_CALM_SHIMMER_MIN_FRAMES:
            return []
        calm_indices = list(range(1, n))
    elif n >= 6:
        deform_adj_blocks: Set[int] = set()
        for idx_k, rf in enumerate(frames):
            if getattr(rf.spec, "role", None) in ("breakdown_smear", "impact_squash"):
                deform_adj_blocks.update((idx_k - 1, idx_k, idx_k + 1))
        calm_indices = [
            idx_k
            for idx_k, rf in enumerate(frames)
            if idx_k >= 1 and getattr(rf.spec, "role", None) == "neutral" and idx_k not in deform_adj_blocks
        ]
        if len(calm_indices) < _ERA1_CALM_SHIMMER_MIN_FRAMES - 1:
            return []
    else:
        return []

    from .animlint import _flicker_pixels

    h, w = frames[0].grid.height, frames[0].grid.width
    calm_set = set(calm_indices)
    exempt_1px = _intentional_1px_set(visual_plan)
    nv_grids = [extract_non_vfx_grid(rf, spec).data for rf in frames]
    shimmer_frames: Set[int] = set()
    flicker_frames: Set[int] = set()

    for f in existing_findings:
        code_f = f.get("code")
        if code_f not in ("part-local-orphan", "flicker"):
            continue
        idx_f = _extract_flicker_frame_idx(f, frames_by_id, n)
        if idx_f is None or idx_f not in calm_set:
            continue
        rf_f = frames[idx_f]
        lin_f = _frame_composite_lineage(rf_f)
        if code_f == "part-local-orphan":
            coords_f = f.get("coords") or []
            if not coords_f:
                shimmer_frames.add(idx_f)
                continue
            eph_f = ephemeral_vfx_mask(rf_f, spec)
            cand_pts = [
                (int(pt[0]), int(pt[1]))
                for pt in coords_f
                if not (0 <= int(pt[1]) < h and 0 <= int(pt[0]) < w and bool(eph_f[int(pt[1]), int(pt[0])]))
            ]
        else:
            if not (1 <= idx_f < n - 1):
                continue
            cand_pts = _flicker_pixels(nv_grids[idx_f - 1], nv_grids[idx_f], nv_grids[idx_f + 1])
        for px, py in cand_pts:
            if not _micro_motion_exempt_for_frame(
                px, py, rf=rf_f, spec=spec, exempt_1px=exempt_1px,
                lin=lin_f, op_table=op_table, motion_plan=motion_plan,
            ):
                shimmer_frames.add(idx_f)
                if code_f == "flicker":
                    flicker_frames.add(idx_f)
                break

    shimmer_cnt = len(shimmer_frames)
    calm_denom = len(calm_indices)
    shimmer_ratio = shimmer_cnt / float(calm_denom)
    interior_calm = [i for i in calm_indices if 1 <= i < n - 1]
    if flicker_frames and len(interior_calm) >= max(2, len(calm_indices) - 1):
        fl_ratio = len(flicker_frames) / float(len(interior_calm))
        if fl_ratio > shimmer_ratio:
            shimmer_cnt = len(flicker_frames)
            calm_denom = len(interior_calm)
            shimmer_ratio = fl_ratio
    if shimmer_ratio < _ERA1_CALM_SHIMMER_FRAME_RATIO_MIN:
        return []
    return [{
        "level": "fail",
        "tier": "tier2_contracts",
        "code": "uncontrolled-calm-shimmer",
        "calm_frames": calm_denom,
        "shimmer_frames": sorted(frames[i].spec.id for i in shimmer_frames),
        "shimmer_ratio": round(shimmer_ratio, 4),
        "message": (
            f"{spec.name!r}: uncontrolled calm shimmer affects {shimmer_cnt}/{calm_denom} "
            f"calm frame(s) ({shimmer_ratio:.0%} >= 80% outside micro_motion/intentional_1px/ephemeral_vfx)."
        ),
    }]


def _check_era2_rigid_spine(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    anat: AnatomySpec,
    *,
    part_roles: Mapping[str, Any],
    ac_str: str,
    era2_tier: str,
    era2_level: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Check coherent spine flexion with audited `choreo.part_roles` stoic-rig opt-out."""
    core_part_names = {
        pn for pn, pd in anat.parts.items() if not pd.ephemeral_vfx and _is_torso_or_core_part(pn, anat)
    }
    stoic_opt_out: Optional[Tuple[str, str]] = None
    for pref, rval in part_roles.items():
        if rval not in ("quiet", "pinned_anchor"):
            continue
        pref_s = str(pref)
        expanded = _expand_choreo_ref(pref_s, anat)
        if not expanded and pref_s in _TORSO_CORE_TOKENS:
            stoic_opt_out = (pref_s, str(rval))
            break
        for ep in expanded:
            if ep in core_part_names or ep in _TORSO_CORE_TOKENS:
                stoic_opt_out = (ep, str(rval))
                break
        if stoic_opt_out is not None:
            break

    if stoic_opt_out is not None:
        sp_part, sp_role = stoic_opt_out
        return [], [{
            "check": "rigid-spine-in-dynamic-motion",
            "key": "rigid-spine-in-dynamic-motion",
            "value": f"{sp_part}={sp_role}",
            "source": "choreography.part_roles",
            "part": sp_part,
            "role": sp_role,
            "reason": (
                f"choreography.part_roles[{sp_part!r}]={sp_role!r} opts torso/spine out of dynamic spine flexion check"
            ),
            "message": f"choreography.part_roles[{sp_part!r}]={sp_role!r} opts out rigid-spine-in-dynamic-motion",
        }]

    spine_angles, spine_thresh, spine_method = _measure_signed_spine_angles(spec, frames, anat)
    coherent_peak, coherent_idxs = _coherent_spine_arc_peak_deg(spine_angles, spine_thresh)
    if coherent_peak >= spine_thresh:
        return [], []
    raw_peak = max((abs(_wrap_angle_deg(spine_angles[k] - spine_angles[0])) for k in range(1, len(frames))), default=0.0)
    jitter_note = (
        f" (raw peak {raw_peak:.1f}deg rejected as alternating non-coherent jitter)"
        if raw_peak >= spine_thresh
        else ""
    )
    return [{
        "level": era2_level,
        "tier": era2_tier,
        "code": "rigid-spine-in-dynamic-motion",
        "spine_method": spine_method,
        "coherent_peak_deg": round(coherent_peak, 2),
        "raw_peak_deg": round(raw_peak, 2),
        "threshold_deg": spine_thresh,
        "coherent_frames": [frames[i].spec.id for i in coherent_idxs],
        "message": (
            f"{spec.name!r}: dynamic {ac_str} lacks coherent spine flexion ({coherent_peak:.1f}deg < {spine_thresh:.1f}deg "
            f"via {spine_method}{jitter_note}; animate coherent spine bend >= {spine_thresh:.0f}deg or declare torso 'quiet' in choreography.part_roles)."
        ),
    }], []


def _check_era2_disconnected_attack_smear(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    anat: AnatomySpec,
    *,
    vfx_masks: Sequence[np.ndarray],
    peak_vfx_idx: int,
    peak_vfx_px: int,
    part_roles: Mapping[str, Any],
    visual_plan: Optional[Dict[str, Any]],
    era2_tier: str,
    era2_level: str,
) -> List[Dict[str, Any]]:
    """Flag melee attack smears whose pixels sit mostly >4px away from swept strike limbs."""
    if peak_vfx_px < _ERA2_SMEAR_MIN_PIXELS or peak_vfx_idx < 1:
        return []
    from .cage25d import compute_swept_smear_mask

    n = len(frames)
    h, w = frames[0].grid.height, frames[0].grid.width
    non_core_parts = [
        pn for pn, pd in anat.parts.items() if not pd.ephemeral_vfx and not _is_torso_or_core_part(pn, anat)
    ]
    driver_parts: Set[str] = {
        p
        for pref, rval in part_roles.items()
        if rval == "primary_driver"
        for p in _expand_choreo_ref(str(pref), anat)
        if p in non_core_parts
    }

    part_disps: List[Tuple[float, str]] = []
    k_prev = peak_vfx_idx - 1
    for pn in non_core_parts:
        pidx = anat.part_to_idx[pn]
        mp = _part_mask_on_resolved_frame(frames[k_prev], pidx, spec)
        mc = _part_mask_on_resolved_frame(frames[peak_vfx_idx], pidx, spec)
        disp_max = 0.0
        if mp.any() and mc.any():
            pys, pxs = np.nonzero(mp)
            cys, cxs = np.nonzero(mc)
            disp_max = math.hypot(float(cxs.mean() - pxs.mean()), float(cys.mean() - pys.mean()))
        if peak_vfx_idx + 1 < n and mc.any():
            mn = _part_mask_on_resolved_frame(frames[peak_vfx_idx + 1], pidx, spec)
            if mn.any():
                cys, cxs = np.nonzero(mc)
                nys, nxs = np.nonzero(mn)
                disp_max = max(disp_max, math.hypot(float(nxs.mean() - cxs.mean()), float(nys.mean() - cys.mean())))
        part_disps.append((disp_max, pn))
    max_pdisp = max((d for d, _ in part_disps), default=0.0)

    strike_parts: List[str] = list(driver_parts)
    for d, pn in part_disps:
        toks_p = set(re.split(r"[_\-\s]+", pn.lower()))
        is_named = bool(toks_p & _ERA2_STRIKE_LIMB_TOKENS) or _is_rigid_weapon_or_bone_part(pn, spec, visual_plan)
        if pn not in strike_parts and ((max_pdisp >= 1.0 and d >= 0.5 * max_pdisp) or (d >= 1.0 and is_named)):
            strike_parts.append(pn)
    if not strike_parts:
        strike_parts = [
            pn for pn in non_core_parts
            if (set(re.split(r"[_\-\s]+", pn.lower())) & _ERA2_STRIKE_LIMB_TOKENS)
            or _is_rigid_weapon_or_bone_part(pn, spec, visual_plan)
        ] or list(non_core_parts)

    traj = np.zeros((h, w), dtype=bool)
    for pn in strike_parts:
        pidx = anat.part_to_idx[pn]
        mp = _part_mask_on_resolved_frame(frames[k_prev], pidx, spec)
        mc = _part_mask_on_resolved_frame(frames[peak_vfx_idx], pidx, spec)
        traj |= mp | mc
        if mp.any() and mc.any():
            pys, pxs = np.nonzero(mp)
            cys, cxs = np.nonzero(mc)
            traj |= compute_swept_smear_mask(mp, mc, (float(cxs.mean() - pxs.mean()), float(cys.mean() - pys.mean())))
    if not traj.any():
        return []

    near_traj = _dilate_8(traj, _ERA2_SMEAR_PROXIMITY_RADIUS_PX)
    near_ratio = float((vfx_masks[peak_vfx_idx] & near_traj).sum()) / float(peak_vfx_px)
    far_ratio = 1.0 - near_ratio
    if far_ratio < _ERA2_SMEAR_DISCONNECTED_RATIO_MIN:
        return []
    return [{
        "level": era2_level,
        "tier": era2_tier,
        "code": "disconnected-attack-smear",
        "frame": frames[peak_vfx_idx].spec.id,
        "peak_vfx_px": peak_vfx_px,
        "near_trajectory_ratio": round(near_ratio, 4),
        "far_ratio": round(far_ratio, 4),
        "strike_parts": sorted(strike_parts),
        "message": (
            f"frame ({frames[peak_vfx_idx].spec.id}): {far_ratio:.0%} of peak attack smear ({peak_vfx_px}px) "
            f"floats > {_ERA2_SMEAR_PROXIMITY_RADIUS_PX}px away from swept strike trajectory of {sorted(strike_parts)}."
        ),
    }]


def _check_era2_weak_attack_anticipation_or_impact(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    anat: AnatomySpec,
    *,
    peak_vfx_idx: int,
    peak_vfx_px: int,
    beat_phase: Mapping[str, str],
    part_roles: Mapping[str, Any],
    era2_tier: str,
    era2_level: str,
) -> List[Dict[str, Any]]:
    """Flag >=10f >=48px melee attacks lacking pre-strike anticipation coil or post-strike impact."""
    n = len(frames)
    nv_masks = [extract_non_vfx_grid(rf, spec).data >= 0 for rf in frames]
    f0_bb = _mask_bbox_xyxy(nv_masks[0])
    if f0_bb is None:
        return []

    f0_bw = max(1, f0_bb[2] - f0_bb[0] + 1)
    f0_bh = max(1, f0_bb[3] - f0_bb[1] + 1)
    f0_diag = max(1.0, math.hypot(float(f0_bw), float(f0_bh)))
    centroids: List[Tuple[float, float]] = []
    ars: List[float] = []
    for nm in nv_masks:
        bb_k = _mask_bbox_xyxy(nm)
        if bb_k is not None:
            ys_k, xs_k = np.nonzero(nm)
            centroids.append((float(xs_k.mean()), float(ys_k.mean())))
            ars.append(float(bb_k[2] - bb_k[0] + 1) / float(max(1, bb_k[3] - bb_k[1] + 1)))
        else:
            centroids.append(centroids[-1] if centroids else (0.0, 0.0))
            ars.append(ars[-1] if ars else 1.0)

    strike_cands = [k for k in range(1, n - 1) if getattr(frames[k].spec, "role", None) == "breakdown_smear"]
    if strike_cands:
        k_strike = strike_cands[0]
    elif peak_vfx_px >= _ERA2_SMEAR_MIN_PIXELS and 1 <= peak_vfx_idx < n - 1:
        k_strike = peak_vfx_idx
    else:
        beat_strikes = [k for k in range(1, n - 1) if beat_phase.get(frames[k].spec.id) == "strike"]
        if beat_strikes:
            k_strike = beat_strikes[0]
        else:
            k_strike = max(
                range(1, n - 1),
                key=lambda k: math.hypot(centroids[k][0] - centroids[k - 1][0], centroids[k][1] - centroids[k - 1][1]),
            )

    s_dx = centroids[k_strike][0] - centroids[0][0]
    s_dy = centroids[k_strike][1] - centroids[0][1]
    s_norm = math.hypot(s_dx, s_dy)
    if s_norm < 1e-6:
        for dp in [
            p for pref, rval in part_roles.items() if rval == "primary_driver" for p in _expand_choreo_ref(str(pref), anat)
        ]:
            pidx = anat.part_to_idx[dp]
            m_d0 = _part_mask_on_resolved_frame(frames[0], pidx, spec)
            m_dk = _part_mask_on_resolved_frame(frames[k_strike], pidx, spec)
            if m_d0.any() and m_dk.any():
                d0y, d0x = np.nonzero(m_d0)
                dky, dkx = np.nonzero(m_dk)
                s_dx = float(dkx.mean() - d0x.mean())
                s_dy = float(dky.mean() - d0y.mean())
                s_norm = math.hypot(s_dx, s_dy)
                if s_norm >= 1e-6:
                    break
    u_sx, u_sy = (s_dx / s_norm, s_dy / s_norm) if s_norm >= 1e-6 else (1.0, 0.0)

    has_anticipation = False
    for k in range(1, k_strike):
        dx_k = centroids[k][0] - centroids[0][0]
        dy_k = centroids[k][1] - centroids[0][1]
        rev_proj = -(dx_k * u_sx + dy_k * u_sy)
        ar_coil = abs(ars[k] - ars[0]) / max(1e-6, ars[0])
        disp_k = math.hypot(dx_k, dy_k)
        is_decl_anti = getattr(frames[k].spec, "role", None) == "anticipation"
        if (
            rev_proj >= _ERA2_ANTICIPATION_REVERSE_RATIO_MIN * f0_diag
            or rev_proj >= _ERA2_ANTICIPATION_REVERSE_RATIO_MIN * float(f0_bw)
            or ar_coil >= _ERA2_ANTICIPATION_AR_CHANGE_MIN
            or (is_decl_anti and disp_k >= _ERA2_ANTICIPATION_DECLARED_MOTION_PX)
        ):
            has_anticipation = True
            break

    has_impact = False
    pre_dur = float(frames[k_strike].spec.duration_ms)
    if k_strike >= 1 and frames[k_strike - 1].spec.duration_ms > 0:
        pre_dur = min(pre_dur, float(frames[k_strike - 1].spec.duration_ms))
    ar_ref = max(1e-6, ars[0])
    ar_strike = max(1e-6, ars[k_strike])
    for k in range(k_strike, n):
        dx_k = centroids[k][0] - centroids[0][0]
        dy_k = centroids[k][1] - centroids[0][1]
        lunge_k = math.hypot(dx_k, dy_k)
        ar_diff = max(abs(ars[k] - ars[0]) / ar_ref, abs(ars[k] - ars[k_strike]) / ar_strike)
        role_k = getattr(frames[k].spec, "role", None)
        phase_k = beat_phase.get(frames[k].spec.id, "")
        is_imp_frame = (
            role_k in ("impact_squash", "overshoot", "follow_through")
            or phase_k in ("contact", "follow_through", "strike")
            or ("hit" in {str(e).lower() for e in frames[k].spec.events})
        )
        is_hold = (
            is_imp_frame
            and float(frames[k].spec.duration_ms) >= _ERA2_IMPACT_HOLD_DURATION_MULT * pre_dur
            and lunge_k >= _ERA2_IMPACT_HOLD_MOTION_MIN_PX
        )
        if ar_diff >= _ERA2_IMPACT_AR_CHANGE_MIN or lunge_k >= _ERA2_IMPACT_LUNGE_MIN_PX or is_hold:
            has_impact = True
            break

    if has_anticipation and has_impact:
        return []
    missing_parts: List[str] = []
    if not has_anticipation:
        missing_parts.append("anticipation coil")
    if not has_impact:
        missing_parts.append("impact compression/lunge/hold")
    return [{
        "level": era2_level,
        "tier": era2_tier,
        "code": "weak-attack-anticipation-or-impact",
        "strike_frame": frames[k_strike].spec.id,
        "has_anticipation": has_anticipation,
        "has_impact": has_impact,
        "message": (
            f"{spec.name!r}: melee attack around {frames[k_strike].spec.id} is missing {' and '.join(missing_parts)} "
            "(add >=3% reverse anticipation windup or >=5% coil before strike, and >=6% squash / >=4px lunge / >=1.4x hit-stop hold on/after strike)."
        ),
    }]


def _evaluate_v160_intent_and_antistiffness_qa(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    existing_findings: Sequence[Dict[str, Any]],
    visual_plan: Optional[Dict[str, Any]] = None,
    motion_plan: Optional[Dict[str, Any]] = None,
    choreo: Optional[Dict[str, Any]] = None,
    op_table: Optional[BuildOpTable] = None,
    strict_anti_stiffness: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Run v1.6.0 Era-1 structural contracts (T2) and Era-2 anti-stiffness checks (T3 or strict T2)."""
    n = len(frames)
    if n < 2:
        return [], []
    out: List[Dict[str, Any]] = []
    overridden: List[Dict[str, Any]] = []

    anat = spec.anatomy_spec
    frames_by_id = {rf.spec.id: idx for idx, rf in enumerate(frames)}
    beat_phase: Dict[str, str] = {
        str(b["frame_id"]): str(b.get("phase") or "").lower()
        for b in ((choreo or {}).get("beats") or [])
        if isinstance(b, dict) and b.get("frame_id")
    }

    if anat is not None:
        out.extend(_check_era1_part_missing(spec, frames, anat))
        out.extend(
            _check_era1_weapon_limb_length_drift(
                spec, frames, anat, visual_plan=visual_plan, beat_phase=beat_phase
            )
        )
    out.extend(
        _check_era1_uncontrolled_calm_shimmer(
            spec,
            frames,
            existing_findings=existing_findings,
            frames_by_id=frames_by_id,
            visual_plan=visual_plan,
            motion_plan=motion_plan,
            choreo=choreo,
            op_table=op_table,
        )
    )

    if choreo is not None and str(choreo.get("action_class") or "").strip():
        ac_str = str(choreo.get("action_class") or "").lower()
    else:
        ac_str = str(spec.name).lower()
    ac_toks = set(re.split(r"[_\-\s]+", ac_str))
    is_dynamic_action = (
        bool(ac_toks & _ERA2_DYNAMIC_ACTION_TOKENS)
        and not _is_idle_action_clip(spec, choreo)
    )
    max_dim = max(frames[0].grid.width, frames[0].grid.height)
    if (
        anat is None
        or n < _ERA2_MIN_FRAMES
        or max_dim < _ERA2_MIN_CANVAS_DIM
        or spec.style in ("sketch", "limited")
        or not is_dynamic_action
    ):
        return out, overridden

    era2_tier = "tier2_contracts" if strict_anti_stiffness else "tier3_heuristics"
    era2_level = "fail" if strict_anti_stiffness else "warn"
    part_roles = (choreo or {}).get("part_roles") or {}

    spine_f, spine_ov = _check_era2_rigid_spine(
        spec, frames, anat, part_roles=part_roles, ac_str=ac_str, era2_tier=era2_tier, era2_level=era2_level
    )
    out.extend(spine_f)
    overridden.extend(spine_ov)

    is_melee_attack = bool(ac_toks & _ERA2_MELEE_ACTION_TOKENS) and not bool(ac_toks & _ERA2_NON_MELEE_TOKENS)
    if not is_melee_attack:
        return out, overridden

    vfx_masks = _collect_attack_vfx_masks(spec, frames, choreo)
    vfx_counts = [int(vm.sum()) for vm in vfx_masks]
    peak_vfx_idx = int(np.argmax(vfx_counts))
    peak_vfx_px = vfx_counts[peak_vfx_idx]

    out.extend(
        _check_era2_disconnected_attack_smear(
            spec,
            frames,
            anat,
            vfx_masks=vfx_masks,
            peak_vfx_idx=peak_vfx_idx,
            peak_vfx_px=peak_vfx_px,
            part_roles=part_roles,
            visual_plan=visual_plan,
            era2_tier=era2_tier,
            era2_level=era2_level,
        )
    )
    out.extend(
        _check_era2_weak_attack_anticipation_or_impact(
            spec,
            frames,
            anat,
            peak_vfx_idx=peak_vfx_idx,
            peak_vfx_px=peak_vfx_px,
            beat_phase=beat_phase,
            part_roles=part_roles,
            era2_tier=era2_tier,
            era2_level=era2_level,
        )
    )
    return out, overridden


def _paired_limb_base(name: str) -> Optional[Tuple[str, str]]:
    """Return `(side, canonical_base)` for front/back/left/right limb naming conventions."""
    low = name.lower()
    patterns = (
        (r"^front_(.+)$", "fg"), (r"^fg_(.+)$", "fg"), (r"^(.+)_front$", "fg"), (r"^(.+)_fg$", "fg"),
        (r"^back_(.+)$", "bg"), (r"^bg_(.+)$", "bg"), (r"^(.+)_back$", "bg"), (r"^(.+)_bg$", "bg"),
        (r"^left_(.+)$", "l"), (r"^(.+)_left$", "l"), (r"^(.+)_l$", "l"),
        (r"^right_(.+)$", "r"), (r"^(.+)_right$", "r"), (r"^(.+)_r$", "r"),
        (r"^(.+)_fl$", "fg"), (r"^(.+)_fr$", "fg"), (r"^(.+)_bl$", "bg"), (r"^(.+)_br$", "bg"),
    )
    for pat, side in patterns:
        m = re.match(pat, low)
        if m:
            return side, m.group(1)
    return None


def _bboxes_overlap(a: Optional[List[int]], b: Optional[List[int]]) -> bool:
    if a is None or b is None:
        return False
    return not (a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1])


def check_receding_limb_contrast(
    grid: Grid,
    *,
    anatomy_spec: Optional[AnatomySpec],
    layers_spec: Optional[LayersSpec] = None,
    m1_state: Optional[Any] = None,
    m2_state: Optional[Any] = None,
    frame_id: str = "master",
) -> List[Dict[str, Any]]:
    """Tier-3: Flag overlapping/mirrored FG vs BG limbs with |ΔL*| < 3.0 flatness."""
    if anatomy_spec is None or not grid.palette:
        return []
    pal_lab = srgb_to_lab(np.array(grid.palette, dtype=np.uint8))
    pgrid = (
        m2_state.stack.comp_part
        if m2_state is not None
        else (m1_state.part_grid if m1_state is not None else anatomy_spec.parts_grid)
    )
    if pgrid is None:
        return []

    findings: List[Dict[str, Any]] = []
    seen_pairs: Set[Tuple[str, str]] = set()
    non_vfx = [p for p, pd in anatomy_spec.parts.items() if not pd.ephemeral_vfx]

    candidate_pairs: List[Tuple[str, str]] = []
    for pname in non_vfx:
        m_of = anatomy_spec.parts[pname].mirror_of
        if m_of and m_of in anatomy_spec.part_to_idx and m_of != pname:
            pair = (min(pname, m_of), max(pname, m_of))
            if pair not in candidate_pairs:
                candidate_pairs.append(pair)
    by_base: Dict[str, List[Tuple[str, str]]] = {}
    for pname in non_vfx:
        parsed = _paired_limb_base(pname)
        if parsed is not None:
            by_base.setdefault(parsed[1], []).append((parsed[0], pname))
    for grp in by_base.values():
        if len(grp) == 2 and grp[0][0] != grp[1][0]:
            pair = (min(grp[0][1], grp[1][1]), max(grp[0][1], grp[1][1]))
            if pair not in candidate_pairs:
                candidate_pairs.append(pair)

    for pa, pb in candidate_pairs:
        key = (min(pa, pb), max(pa, pb))
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        ia, ib = anatomy_spec.part_to_idx[pa], anatomy_spec.part_to_idx[pb]

        vals_a: Optional[np.ndarray] = None
        vals_b: Optional[np.ndarray] = None
        related = False

        if m2_state is not None and layers_spec is not None:
            z_ovr = getattr(m2_state, "layer_z_override", None)
            la_entries = []
            lb_entries = []
            for ld in layers_spec.vis_layers_desc:
                lp = m2_state.layer_parts[ld.id]
                lc = m2_state.layer_colors[ld.id]
                ma_l = (lp == ia) & (lc >= 0)
                mb_l = (lp == ib) & (lc >= 0)
                ez = _eff_z(layers_spec, ld.id, z_ovr)
                if ma_l.any():
                    la_entries.append((ez, ld, ma_l, lc))
                if mb_l.any():
                    lb_entries.append((ez, ld, mb_l, lc))
            if la_entries and lb_entries:
                # Pick highest-z occurrence of pa vs lowest-z occurrence of pb (or vice versa)
                la_entries.sort(key=lambda t: (t[0], t[1].index), reverse=True)
                lb_entries.sort(key=lambda t: (t[0], t[1].index))
                ez_a, _ld_a, ma_l, lc_a = la_entries[0]
                ez_b, _ld_b, mb_l, lc_b = lb_entries[0]
                if ez_a != ez_b:
                    if (_dilate_8(ma_l, 2) & mb_l).any() or _bboxes_overlap(_mask_bbox(ma_l), _mask_bbox(mb_l)):
                        related = True
                elif (_dilate_8(ma_l, 1) & mb_l).any() or _bboxes_overlap(_mask_bbox(ma_l), _mask_bbox(mb_l)):
                    related = True
                if related:
                    vals_a = pal_lab[lc_a[ma_l], 0]
                    vals_b = pal_lab[lc_b[mb_l], 0]
        else:
            ma = (pgrid == ia) & (grid.data >= 0)
            mb = (pgrid == ib) & (grid.data >= 0)
            if ma.any() and mb.any():
                if (_dilate_8(ma, 1) & mb).any() or _bboxes_overlap(_mask_bbox(ma), _mask_bbox(mb)):
                    related = True
                    vals_a = pal_lab[grid.data[ma], 0]
                    vals_b = pal_lab[grid.data[mb], 0]

        if related and vals_a is not None and vals_b is not None and len(vals_a) and len(vals_b):
            dl = abs(float(vals_a.mean()) - float(vals_b.mean()))
            if dl < 3.0:
                findings.append({
                    "level": "warn",
                    "tier": "tier3_heuristics",
                    "code": "receding-limb-contrast-flat",
                    "frame": frame_id,
                    "parts": [pa, pb],
                    "delta_l_lab": round(dl, 2),
                    "message": (
                        f"{frame_id}: overlapping/mirrored limbs {pa!r} and {pb!r} have near-identical "
                        f"lightness (|ΔL*|={dl:.2f} < 3.0); shift receding limb darker/cooler for 3D depth separation."
                    ),
                })

    # Fallback: explicit M2 front/fg vs back/bg limb layers without mirror_of pairs
    if not findings and m2_state is not None and layers_spec is not None:
        z_ovr = getattr(m2_state, "layer_z_override", None)
        fg_layers = [
            ld for ld in layers_spec.vis_layers_desc
            if any(k in ld.id.lower() for k in ("limbs_front", "front_limb", "front_arm", "front_leg", "fg_limb"))
        ]
        bg_layers = [
            ld for ld in layers_spec.vis_layers_desc
            if any(k in ld.id.lower() for k in ("limbs_back", "back_limb", "bg_limb"))
        ]
        for l_fg in fg_layers:
            cfg = m2_state.layer_colors[l_fg.id]
            mfg = cfg >= 0
            if not mfg.any():
                continue
            ez_fg = _eff_z(layers_spec, l_fg.id, z_ovr)
            for l_bg in bg_layers:
                if _eff_z(layers_spec, l_bg.id, z_ovr) >= ez_fg:
                    continue
                cbg = m2_state.layer_colors[l_bg.id]
                mbg = cbg >= 0
                if not mbg.any():
                    continue
                if (_dilate_8(mfg, 2) & mbg).any() or _bboxes_overlap(_mask_bbox(mfg), _mask_bbox(mbg)):
                    dl = abs(float(pal_lab[cfg[mfg], 0].mean()) - float(pal_lab[cbg[mbg], 0].mean()))
                    if dl < 3.0:
                        findings.append({
                            "level": "warn",
                            "tier": "tier3_heuristics",
                            "code": "receding-limb-contrast-flat",
                            "frame": frame_id,
                            "layers": [l_fg.id, l_bg.id],
                            "delta_l_lab": round(dl, 2),
                            "message": (
                                f"{frame_id}: overlapping limb layers {l_fg.id!r} and {l_bg.id!r} share near-identical "
                                f"lightness (|ΔL*|={dl:.2f} < 3.0)."
                            ),
                        })
                        break

    return findings


def _normalize_detail_op_signature(ops: Sequence[Dict[str, Any]]) -> str:
    """Canonical operator signature for `uniform-detail-motion`, excluding per-detail spatial `pivot` coords."""
    cleaned: List[Dict[str, Any]] = []
    for op in ops:
        entry = {k: v for k, v in sorted(op.items()) if k != "pivot"}
        cleaned.append(entry)
    return json.dumps(cleaned, sort_keys=True, separators=(",", ":"))


_DISCRETE_SCENE_KINDS = frozenset({"pgrid", "image", "sprite", "solid", "promoted_detail"})
_NON_LIGHT_CHECK_ROLES = frozenset({"sky", "cloud", "atmosphere", "water", "vfx", "emissive"})
_NON_LIGHT_CHECK_SURFACES = frozenset({"emissive", "vfx", "cloud", "atmosphere", "liquid"})
_SCATTER_CATEGORIES = frozenset({"vegetation", "vfx", "sky", "cloud", "atmosphere"})
_LIGHT_DIR_VECTORS: Dict[str, Tuple[float, float]] = {
    "top-left": (-0.707, -0.707),
    "top-right": (0.707, -0.707),
    "top": (0.0, -1.0),
    "bottom": (0.0, 1.0),
    "side-left": (-1.0, 0.0),
    "side-right": (1.0, 0.0),
}


def _pack_rgb_u32(rgba: np.ndarray) -> np.ndarray:
    """Pack opaque RGB pixels into int32 `(r<<16)|(g<<8)|b`; transparent (`a==0`) becomes `-1`."""
    arr = np.asarray(rgba, dtype=np.uint8)
    op = arr[..., 3] > 0
    rgb = arr[..., :3].astype(np.int32)
    packed = (rgb[..., 0] << 16) | (rgb[..., 1] << 8) | rgb[..., 2]
    return np.where(op, packed, -1)


def _pack_rgb_tuple(rgb: Tuple[int, int, int]) -> int:
    return (int(rgb[0]) << 16) | (int(rgb[1]) << 8) | int(rgb[2])


def _unpack_rgb_hex(val: int) -> str:
    return f"#{(val >> 16) & 0xFF:02x}{(val >> 8) & 0xFF:02x}{val & 0xFF:02x}"


def _coords_bbox(coords: Sequence[Tuple[int, int]]) -> Optional[List[int]]:
    if not coords:
        return None
    xs = [int(p[0]) for p in coords]
    ys = [int(p[1]) for p in coords]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    return [x0, y0, x1 - x0 + 1, y1 - y0 + 1]


def _mask_bbox(mask: np.ndarray) -> Optional[List[int]]:
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return None
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    return [x0, y0, x1 - x0 + 1, y1 - y0 + 1]


def _dilate_8(mask: np.ndarray, steps: int) -> np.ndarray:
    out = np.asarray(mask, dtype=bool).copy()
    if steps <= 0 or not out.any():
        return out
    h, w = out.shape
    for _ in range(steps):
        pad = np.pad(out, 1, constant_values=False)
        nxt = out.copy()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                nxt |= pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w]
        out = nxt
    return out


def _make_scene_diagnostic(
    *,
    code: str,
    tier: str,
    level: str,
    qa_stage: str,
    enforcement_class: str,
    disposition: str,
    severity: str,
    confidence: str,
    category: str,
    message: str,
    detection_method: str,
    recommended_action: str,
    layer: Optional[str] = None,
    component: Optional[str] = None,
    coords: Optional[Sequence[Tuple[int, int]]] = None,
    bbox: Optional[List[int]] = None,
    evidence: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Construct a structured finding compatible with `pixelsmith-qa-report/1`."""
    rec: Dict[str, Any] = {
        "level": level,
        "tier": tier,
        "code": code,
        "qa_stage": qa_stage,
        "enforcement_class": enforcement_class,
        "disposition": disposition,
        "severity": severity,
        "confidence": confidence,
        "category": category,
        "detection_method": detection_method,
        "message": message,
        "recommended_action": recommended_action,
    }
    if layer is not None:
        rec["layer"] = layer
    if component is not None:
        rec["component"] = component
    if coords is not None:
        rec["coords"] = [[int(x), int(y)] for x, y in list(coords)[:16]]
        rec["count"] = len(coords)
        if bbox is None:
            bbox = _coords_bbox(coords)
    if bbox is not None:
        rec["bbox"] = [int(v) for v in bbox]
    if evidence is not None:
        rec["evidence"] = evidence
    return rec


def _resolve_plan_palette_rgb(
    spec: Dict[str, Any],
    visual_plan: Optional[Dict[str, Any]],
    *,
    base_dir: Optional[Path] = None,
    plan_dir: Optional[Path] = None,
) -> Optional[List[Tuple[int, int, int]]]:
    if spec.get("_resolved_palette"):
        return [tuple(int(c) for c in col) for col in spec["_resolved_palette"]]
    if not visual_plan:
        return None
    psrc = str((visual_plan.get("palette_light") or {}).get("palette_source", "") or "")
    if not psrc or psrc.lower().startswith("extract:"):
        return None
    from .grid import load_grid

    for root in (plan_dir, base_dir, Path(".")):
        if root is None:
            continue
        cand = Path(psrc) if Path(psrc).is_absolute() else (root / psrc)
        if cand.is_file() and cand.suffix.lower() in (".pgrid", ".txt"):
            try:
                return [tuple(int(c) for c in col) for col in load_grid(str(cand)).palette]
            except Exception:
                pass
    try:
        return [tuple(int(c) for c in col) for col in load_palette(psrc)]
    except Exception:
        return None


def _resolve_scene_materials(
    spec: Dict[str, Any],
    visual_plan: Optional[Dict[str, Any]],
    *,
    base_dir: Optional[Path] = None,
    plan_dir: Optional[Path] = None,
) -> Tuple[Dict[str, Set[int]], Dict[str, Dict[str, Any]], Set[int]]:
    """Resolve `visual_plan.materials` into packed 24-bit RGB sets and surface metadata."""
    mat_rgbs: Dict[str, Set[int]] = {}
    mat_defs: Dict[str, Dict[str, Any]] = {}
    emissive_rgbs: Set[int] = set()
    if not visual_plan or not isinstance(visual_plan.get("materials"), dict):
        return mat_rgbs, mat_defs, emissive_rgbs
    pal = _resolve_plan_palette_rgb(spec, visual_plan, base_dir=base_dir, plan_dir=plan_dir)
    for mid, mdef in visual_plan["materials"].items():
        mat_defs[mid] = mdef
        allowed: Set[int] = set()
        for hx in mdef.get("palette_hex") or []:
            try:
                allowed.add(_pack_rgb_tuple(parse_hex(hx)))
            except ValueError:
                pass
        if pal is not None:
            for ch in mdef.get("palette_chars") or []:
                pos = CHARSET.find(ch)
                if 0 <= pos < len(pal):
                    allowed.add(_pack_rgb_tuple(pal[pos]))
        mat_rgbs[mid] = allowed
        lr = mdef.get("lighting_response")
        is_em = mdef.get("surface_class") in ("emissive", "vfx") or (
            isinstance(lr, dict) and bool(lr.get("emissive"))
        )
        if is_em:
            emissive_rgbs.update(allowed)
    return mat_rgbs, mat_defs, emissive_rgbs


SCENE_QA_DETECTOR_VERSION = "scene-qa-v3"


def _array_digest(arr: np.ndarray) -> str:
    """Canonical blake2b digest covering array shape, dtype, and contiguous bytes."""
    c = np.ascontiguousarray(arr)
    return blake2b(f"{c.shape}:{c.dtype}:".encode("ascii") + c.tobytes(), digest_size=16).hexdigest()


def _canon_cache_val(v: Any) -> Any:
    if isinstance(v, bool) or v is None or isinstance(v, (int, str)):
        return v
    if isinstance(v, float):
        r = round(float(v), 12)
        return 0.0 if r == 0.0 else r
    if isinstance(v, (list, tuple)):
        return [_canon_cache_val(x) for x in v]
    if isinstance(v, set):
        return sorted(_canon_cache_val(x) for x in v)
    if isinstance(v, dict):
        return {str(k): _canon_cache_val(val) for k, val in sorted(v.items(), key=lambda kv: str(kv[0]))}
    return str(v)


def _cache_digest(namespace: str, payload: Any) -> str:
    """Deterministic canonical JSON cache key digest."""
    encoded = json.dumps(_canon_cache_val(payload), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return blake2b(namespace.encode("ascii") + b":" + encoded, digest_size=16).hexdigest()


def _mul_un8_scalar(a: int, b: int) -> int:
    """Exact Aseprite integer un8 multiply parity matching `compositor.py:64-65`."""
    return ((int(a) * int(b) + 0x80) * 257) >> 16


def _derive_detail_nearest_root(spec: Dict[str, Any]) -> Dict[str, str]:
    """Derive `detail_id -> nearest_emission_root` from `spec['layers']` (exact parity with `scene.py:2449-2454`)."""
    out: Dict[str, str] = {}
    for ld in spec.get("layers") or []:
        lid = str(ld["id"])
        details = list(ld.get("details") or [])
        by_id: Dict[str, Dict[str, Any]] = {str(d["id"]): d for d in details}
        # Depth-first pre-order matching scene.py
        children: Dict[str, List[Dict[str, Any]]] = {lid: []}
        for d in details:
            children.setdefault(str(d["id"]), [])
        for di, d in enumerate(details):
            pid = str(d.get("parent_id") or lid)
            children.setdefault(pid, []).append((int(d.get("z_sub", di)), di, d))
        root_map: Dict[str, str] = {lid: lid}

        def _walk(pid_cur: str) -> None:
            kids = sorted(children.get(pid_cur, []), key=lambda t: (t[0], t[1]))
            for _, _, dspec in kids:
                did = str(dspec["id"])
                if bool(dspec.get("promote_to_layer", False)):
                    root_map[did] = did
                else:
                    root_map[did] = root_map.get(pid_cur, lid)
                out[did] = root_map[did]
                _walk(did)

        _walk(lid)
    return out


def _find_sealed_alpha_holes_8conn(op: np.ndarray, max_area: int = 8) -> List[List[Tuple[int, int]]]:
    """Exact 1px-rim BFS reduction finding all 8-sealed interior transparent cavities (`1 <= area <= max_area`).

    Zero arbitrary minimum opaque-pixel cutoff: a minimal 3x3 ring (8 opaque pixels around a 1px cavity)
    is always detected and matches full `connected_components_mask(~op, 8)` bit-for-bit.
    """
    assert 1 <= max_area <= 8
    h, w = op.shape
    if h < 3 or w < 3 or (not op.any()) or op.all():
        return []
    trans = ~op
    cand = trans & _dilate_8(op, 1)
    if not cand.any():
        return []
    deep_trans = trans & (~cand)
    deep_dil = _dilate_8(deep_trans, 1) if deep_trans.any() else np.zeros((h, w), dtype=bool)
    tcomps = connected_components_mask(cand, 8)
    pinholes: List[List[Tuple[int, int]]] = []
    for tc in tcomps:
        if 1 <= len(tc) <= max_area:
            if any(x <= 0 or y <= 0 or x >= w - 1 or y >= h - 1 for x, y in tc):
                continue
            if any(deep_dil[y, x] for x, y in tc):
                continue
            pinholes.append(tc)
    return pinholes


def _find_tiny_islands_and_main_masses_8conn(
    op: np.ndarray,
    all8_op: np.ndarray,
    disc_ex: np.ndarray,
    *,
    max_island: int = 3,
    min_main: int = 20,
) -> Tuple[List[List[Tuple[int, int]]], int]:
    """Exact 1px-rim BFS reduction for unexempted tiny islands (`<= max_island`) + cropped main-mass count."""
    assert 1 <= max_island <= 8
    n_op = int(op.sum())
    if n_op < min_main:
        return [], 0
    core = op & all8_op
    if not core.any():
        # Cannot have a 20px mass without or with no all8? Actually thin snake >= 20px can have zero all8!
        # Fall back cleanly on bbox-cropped `op` when core is empty (safe and rare).
        bb = _mask_bbox(op)
        if bb is None:
            return [], 0
        x0, y0, bw, bh = bb
        ocomps_raw = connected_components_mask(op[y0 : y0 + bh, x0 : x0 + bw], 8)
        ocomps = [[(cx + x0, cy + y0) for cx, cy in c] for c in ocomps_raw]
        big_comps = [c for c in ocomps if len(c) >= min_main]
        if not big_comps:
            return [], 0
        tiny = [c for c in ocomps if len(c) <= max_island and not all(disc_ex[y, x] for x, y in c)]
        return tiny, len(big_comps)

    rim = op & (~all8_op)
    if not rim.any():
        return [], 1
    core_dil = _dilate_8(core, 1)
    rim_comps = connected_components_mask(rim, 8)
    tiny_islands = [
        c
        for c in rim_comps
        if len(c) <= max_island
        and (not any(core_dil[y, x] for x, y in c))
        and (not all(disc_ex[y, x] for x, y in c))
    ]
    if not (1 <= len(tiny_islands) <= 8) or sum(len(c) for c in tiny_islands) >= max(6, int(0.05 * n_op)):
        return tiny_islands, 0
    bb = _mask_bbox(op)
    if bb is None:
        return [], 0
    x0, y0, bw, bh = bb
    crop_comps = connected_components_mask(op[y0 : y0 + bh, x0 : x0 + bw], 8)
    big_cnt = sum(1 for c in crop_comps if len(c) >= min_main)
    return tiny_islands, big_cnt


def _op_alters_color(op: Dict[str, Any]) -> bool:
    """True for operators that modify pixel RGB values/appearance (kept for compatibility & detail parent modulation)."""
    kind = str(op.get("kind", ""))
    if kind in ("brightness_pulse", "opacity_pulse", "dither_pulse", "palette_cycle", "ramp_shift"):
        return True
    if kind == "pixel_pulse" and str(op.get("mode", "brightness")) in ("brightness", "ramp"):
        return True
    return False


def _op_alters_continuous_palette(op: Dict[str, Any]) -> bool:
    """True ONLY for operators whose continuous/unpaletted RGB math leaves declared discrete palette membership."""
    kind = str(op.get("kind", ""))
    if kind == "brightness_pulse":
        return True
    if kind == "dither_pulse" and not op.get("palette"):
        return True
    if kind == "pixel_pulse" and str(op.get("mode", "brightness")) == "brightness":
        return True
    return False


def _op_alters_alpha_partial(op: Dict[str, Any]) -> bool:
    kind = str(op.get("kind", ""))
    if kind == "opacity_pulse":
        return True
    if kind == "dither_pulse" and bool(op.get("dither_alpha", False)):
        return True
    return False


def _build_scene_exemptions(
    visual_plan: Optional[Dict[str, Any]],
    w: int,
    h: int,
    *,
    mask_base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Build strictly isolated exemption masks from `pixel_grammar` and `detail_hierarchy(scale='micro')`.

    - `mat_ex`: ONLY `pixel_grammar.intentional_1px`
    - `pg_cluster_ex`: `pixel_grammar.intentional_1px` + `pixel_grammar.intentional_clusters(kind != 'negative_space')`
      (eligible for both orphan-color & disconnected-cluster)
    - `detail_orph_ex`: `detail_hierarchy(scale='micro')` (eligible ONLY for orphan-color/broken-contour;
      NEVER feeds `layer_disc_ex`!)
    - `explicit_holes_ex`: `pixel_grammar.allowed_holes` + `pixel_grammar.intentional_clusters(kind == 'negative_space')`
    Zero legacy `semantic_components` loop remains here: component/detail connectivity & hole ownership are
    resolved explicitly per frame in `evaluate_scene_qa`.
    """
    from .masks import build_mask_from_spec

    mat_g = np.zeros((h, w), dtype=bool)
    mat_l: Dict[str, np.ndarray] = {}
    pg_cluster_g = np.zeros((h, w), dtype=bool)
    pg_cluster_l: Dict[str, np.ndarray] = {}
    detail_orph_g = np.zeros((h, w), dtype=bool)
    detail_orph_l: Dict[str, np.ndarray] = {}
    holes_g = np.zeros((h, w), dtype=bool)
    holes_l: Dict[str, np.ndarray] = {}

    if not visual_plan:
        return {
            "mat_g": mat_g, "mat_l": mat_l,
            "pg_cluster_g": pg_cluster_g, "pg_cluster_l": pg_cluster_l,
            "detail_orph_g": detail_orph_g, "detail_orph_l": detail_orph_l,
            "holes_g": holes_g, "holes_l": holes_l,
        }

    def _target(mapping: Dict[str, np.ndarray], fallback: np.ndarray, lid: Optional[str]) -> np.ndarray:
        if lid:
            if lid not in mapping:
                mapping[lid] = np.zeros((h, w), dtype=bool)
            return mapping[lid]
        return fallback

    pg = visual_plan.get("pixel_grammar") or {}
    for item in pg.get("intentional_1px") or []:
        lid = item.get("layer_id")
        mt = _target(mat_l, mat_g, lid)
        pt_t = _target(pg_cluster_l, pg_cluster_g, lid)
        for pt in item.get("coords") or []:
            x, y = int(pt[0]), int(pt[1])
            if 0 <= x < w and 0 <= y < h:
                mt[y, x] = True
                pt_t[y, x] = True

    for item in pg.get("intentional_clusters") or []:
        lid = item.get("layer_id")
        is_neg = item.get("kind") == "negative_space"
        tgt = _target(holes_l if is_neg else pg_cluster_l, holes_g if is_neg else pg_cluster_g, lid)
        has_geo = False
        if item.get("coords"):
            has_geo = True
            for pt in item["coords"]:
                x, y = int(pt[0]), int(pt[1])
                if 0 <= x < w and 0 <= y < h:
                    tgt[y, x] = True
        if item.get("mask") is not None:
            has_geo = True
            tgt |= build_mask_from_spec(item["mask"], w, h, base_dir=mask_base_dir) > 0
        if not has_geo and lid:
            tgt[:, :] = True

    for item in pg.get("allowed_holes") or []:
        lid = item.get("layer_id")
        tgt = _target(holes_l, holes_g, lid)
        has_geo = False
        if item.get("bbox"):
            has_geo = True
            bx, by, bw, bh = (int(v) for v in item["bbox"])
            x0, y0 = max(0, bx), max(0, by)
            x1, y1 = min(w, bx + bw), min(h, by + bh)
            if x1 > x0 and y1 > y0:
                tgt[y0:y1, x0:x1] = True
        if item.get("mask") is not None:
            has_geo = True
            tgt |= build_mask_from_spec(item["mask"], w, h, base_dir=mask_base_dir) > 0
        if not has_geo and lid:
            tgt[:, :] = True

    for dh in visual_plan.get("detail_hierarchy") or []:
        if dh.get("scale") == "micro":
            tgt = _target(detail_orph_l, detail_orph_g, dh.get("layer_id"))
            for pt in dh.get("coords") or []:
                x, y = int(pt[0]), int(pt[1])
                if 0 <= x < w and 0 <= y < h:
                    tgt[y, x] = True
            if dh.get("mask") is not None:
                tgt |= build_mask_from_spec(dh["mask"], w, h, base_dir=mask_base_dir) > 0

    return {
        "mat_g": mat_g, "mat_l": mat_l,
        "pg_cluster_g": pg_cluster_g, "pg_cluster_l": pg_cluster_l,
        "detail_orph_g": detail_orph_g, "detail_orph_l": detail_orph_l,
        "holes_g": holes_g, "holes_l": holes_l,
    }


def _eval_region_material_and_contamination(
    *,
    arr: np.ndarray,
    packed: np.ndarray,
    region_mask: np.ndarray,
    assigned_mats: Set[str],
    allowed_mats_for_union: Set[str],
    mat_rgbs: Dict[str, Set[int]],
    mat_defs: Dict[str, Dict[str, Any]],
    mat_exempt_mask: np.ndarray,
    layer_id: Optional[str],
    component_id: Optional[str],
    entity_label: str,
    comp_masks: Optional[Dict[str, np.ndarray]] = None,
    comp_assigned_mats: Optional[Dict[str, Set[str]]] = None,
) -> List[Dict[str, Any]]:
    """Shared QA-2 material-color & cross-material color-contamination evaluator for layers, components, and details."""
    allowed_rgb: Set[int] = set()
    for mid in allowed_mats_for_union:
        allowed_rgb.update(mat_rgbs.get(mid, set()))
    if not allowed_rgb:
        return []
    allowed_arr = np.fromiter(allowed_rgb, dtype=np.int32)
    bad_mask = region_mask & (arr[..., 3] == 255) & (~np.isin(packed, allowed_arr)) & (~mat_exempt_mask)
    if not bad_mask.any():
        return []

    out: List[Dict[str, Any]] = []
    bys, bxs = np.nonzero(bad_mask)
    bpts = [(int(x), int(y)) for y, x in zip(bys.tolist(), bxs.tolist())]
    bad_vals = [int(v) for v in np.unique(packed[bad_mask]).tolist()]
    bad_hexes = sorted({_unpack_rgb_hex(v) for v in bad_vals})[:8]

    foreign_hits: Dict[str, List[str]] = {}
    for omid, orgbs in mat_rgbs.items():
        if omid in allowed_mats_for_union:
            continue
        ov_vals = [v for v in bad_vals if v in orgbs]
        if ov_vals:
            foreign_hits[omid] = sorted({_unpack_rgb_hex(v) for v in ov_vals})

    is_strict = any(bool(mat_defs.get(mid, {}).get("strict_palette", False)) for mid in assigned_mats)
    method = "component_material_ramp_membership" if component_id else "material_ramp_membership"
    if is_strict:
        out.append(_make_scene_diagnostic(
            code="material-color-violation",
            tier="tier2_contracts",
            level="fail",
            qa_stage="QA-2",
            enforcement_class="enforce",
            disposition="confirmed_violation",
            severity="high",
            confidence="high",
            category="color_integrity",
            layer=layer_id,
            component=component_id,
            coords=bpts,
            detection_method=method,
            evidence={
                "assigned_materials": sorted(assigned_mats),
                "offending_colors": bad_hexes,
                "foreign_material_matches": foreign_hits,
            },
            message=f"{entity_label} (materials={sorted(assigned_mats)}): {len(bpts)} pixel(s) violate strict material palette ({', '.join(bad_hexes[:4])}).",
            recommended_action="Recolor pixels into the assigned material ramp or assign the proper component material.",
        ))
    else:
        disp = "review_required" if len(bpts) <= 6 else "suspected_defect"
        out.append(_make_scene_diagnostic(
            code="material-color-mismatch",
            tier="tier3_heuristics",
            level="warn",
            qa_stage="QA-2",
            enforcement_class="detect",
            disposition=disp,
            severity="medium" if len(bpts) > 6 else "low",
            confidence="medium",
            category="color_integrity",
            layer=layer_id,
            component=component_id,
            coords=bpts,
            detection_method=method,
            evidence={
                "assigned_materials": sorted(assigned_mats),
                "offending_colors": bad_hexes,
                "foreign_material_matches": foreign_hits,
            },
            message=f"{entity_label} (materials={sorted(assigned_mats)}): {len(bpts)} pixel(s) outside declared material colors ({', '.join(bad_hexes[:4])}).",
            recommended_action="Visually review whether pixels are intentional accents/reflections or material color mismatches.",
        ))

    if foreign_hits:
        foreign_rgb_set: Set[int] = set()
        for omid in foreign_hits:
            foreign_rgb_set.update(mat_rgbs.get(omid, set()) - allowed_rgb)
        if foreign_rgb_set:
            f_arr = np.fromiter(foreign_rgb_set, dtype=np.int32)
            contam_mask = bad_mask & np.isin(packed, f_arr)
            if contam_mask.any():
                cys, cxs = np.nonzero(contam_mask)
                cpts = [(int(x), int(y)) for y, x in zip(cys.tolist(), cxs.tolist())]
                near_foreign = False
                if comp_masks and comp_assigned_mats:
                    for ocid, ocmask in comp_masks.items():
                        if ocid == component_id:
                            continue
                        if comp_assigned_mats.get(ocid, set()) & set(foreign_hits.keys()):
                            if bool((contam_mask & _dilate_8(ocmask, 3)).any()):
                                near_foreign = True
                                break
                ev: Dict[str, Any] = {
                    "target_materials": sorted(assigned_mats),
                    "foreign_materials": foreign_hits,
                    "contaminated_px": len(cpts),
                }
                if comp_masks and comp_assigned_mats and component_id:
                    ev["near_foreign_boundary"] = near_foreign
                out.append(_make_scene_diagnostic(
                    code="color-contamination",
                    tier="tier3_heuristics",
                    level="warn",
                    qa_stage="QA-2",
                    enforcement_class="detect",
                    disposition="suspected_defect",
                    severity="medium",
                    confidence="high" if (near_foreign or len(cpts) <= 32) else "medium",
                    category="color_integrity",
                    layer=layer_id,
                    component=component_id,
                    coords=cpts,
                    detection_method="component_boundary_color_leak" if component_id else "cross_material_color_leak",
                    evidence=ev,
                    message=(
                        f"{entity_label}: {len(cpts)} pixel(s) match foreign material(s) {sorted(foreign_hits.keys())}"
                        + (" along component boundary." if near_foreign else " (potential color contamination).")
                    ),
                    recommended_action="Inspect whether foreign material colors bled across component boundaries or represent intentional details (e.g., moss or reflected light).",
                ))
    return out


def _evaluate_layer_holes_and_classify(
    *,
    lid: str,
    kind: str,
    h: int,
    w: int,
    op: np.ndarray,
    arr_alpha_digest: str,
    bm: str,
    base_op: int,
    layer_allow_holes: Optional[bool],
    explicit_allowed_holes: np.ndarray,
    allow_holes_regions_fi: Sequence[Dict[str, Any]],
    dither_alpha_declared: bool,
    dither_prov_valid: bool,
    dither_prov_reason: Optional[str],
    dither_prov_fi: Optional[Dict[str, Any]],
    effective_dither_ex_mask: np.ndarray,
    hole_cache: Dict[str, Dict[str, Any]],
    force_full_scan: bool = False,
) -> Tuple[str, Dict[str, Any], bool]:
    """Domain 2a (`layer_hole_cache`): 1px-rim / full-BFS detection + 4-stage classification (strictly orthogonal to connectivity_policy)."""
    regions_sig = [
        (
            r["entity_kind"],
            r["owner_id"],
            r["parent_id"],
            bool(r["is_colors_filtered"]),
            bool(r["has_decl_mask"]),
            r["decl_mask_hash"],
            r["op_footprint_hash"],
            bool(r["allow_holes"]),
        )
        for r in allow_holes_regions_fi
    ]
    if dither_prov_fi is not None:
        prov_for_hash = {k: v for k, v in dither_prov_fi.items() if k != "frame_idx"}
    else:
        prov_for_hash = {
            "valid": False,
            "dither_alpha_declared": dither_alpha_declared,
            "reason": dither_prov_reason if dither_alpha_declared else None,
            "final_alpha_digest": arr_alpha_digest,
        }
    hole_key = _cache_digest(
        "layer_hole",
        {
            "detector_version": SCENE_QA_DETECTOR_VERSION,
            "layer_id": lid,
            "kind": kind,
            "canvas_shape": [h, w],
            "dither_alpha_declared": dither_alpha_declared,
            "dither_alpha_prov_valid": dither_prov_valid,
            "dither_alpha_prov_reason": dither_prov_reason if dither_alpha_declared else None,
            "dither_alpha_exemption_mask_hash": _array_digest(effective_dither_ex_mask),
            "dither_alpha_provenance_digest": _cache_digest("dither_prov", prov_for_hash),
            "blend_mode": bm,
            "base_opacity": base_op,
            "op_hash": _array_digest(op),
            "allow_holes": layer_allow_holes,
            "explicit_allowed_holes_hash": _array_digest(explicit_allowed_holes),
            "allow_holes_regions_digest": regions_sig,
        },
    )
    if hole_key in hole_cache:
        return hole_key, hole_cache[hole_key], True

    confirmed: List[List[Tuple[int, int]]] = []
    ambiguous_ownership: List[List[Tuple[int, int]]] = []
    unverified_dither: List[List[Tuple[int, int]]] = []
    cand_owners: Set[str] = set()
    partial_dither_counts = {"confirmed": 0, "ambiguous_ownership": 0, "unverified_dither_provenance": 0}

    has_child_forbid = any(r["allow_holes"] is False for r in allow_holes_regions_fi)
    layer_fully_allows_holes = (layer_allow_holes is True) and (not has_child_forbid)

    if kind in ("pgrid", "image", "sprite", "promoted_detail") and (not layer_fully_allows_holes) and h >= 3 and w >= 3 and op.any() and (~op).any():
        if force_full_scan:
            tcomps = connected_components_mask(~op, 8)
            raw_holes = [
                tc
                for tc in tcomps
                if 1 <= len(tc) <= 8 and not any(x <= 0 or y <= 0 or x >= w - 1 or y >= h - 1 for x, y in tc)
            ]
        else:
            raw_holes = _find_sealed_alpha_holes_8conn(op, max_area=8)

        forbid_regs = [r for r in allow_holes_regions_fi if r["allow_holes"] is False]
        allow_regs = [r for r in allow_holes_regions_fi if r["allow_holes"] is True]

        for tc in raw_holes:
            # Step 1: Explicit pixel_grammar.allowed_holes / negative_space
            if all(explicit_allowed_holes[y, x] for x, y in tc):
                continue

            # Step 2: Exact per-frame pixel-provenance alpha-dither exemption
            partial_dither_here = False
            if dither_prov_valid:
                if all(effective_dither_ex_mask[y, x] for x, y in tc):
                    continue
                if any(effective_dither_ex_mask[y, x] for x, y in tc):
                    partial_dither_here = True

            # Compute B_8(tc) lazily only if needed by boundary-owned regions
            b8_tc: Optional[List[Tuple[int, int]]] = None
            tc_set: Optional[Set[Tuple[int, int]]] = None

            def _reg_match(reg: Dict[str, Any]) -> Tuple[bool, bool]:
                nonlocal b8_tc, tc_set
                if reg["has_decl_mask"] and not reg["is_colors_filtered"]:
                    dm = reg["decl_mask"]
                    if dm is None:
                        return False, False
                    full_m = all(dm[y, x] for x, y in tc)
                    part_m = (not full_m) and any(dm[y, x] for x, y in tc)
                    return full_m, part_m
                op_e = reg["op_footprint"]
                if op_e is None:
                    return False, False
                if b8_tc is None:
                    tc_set = set(tc)
                    b8_pts: Set[Tuple[int, int]] = set()
                    for cx, cy in tc:
                        for dy in (-1, 0, 1):
                            for dx in (-1, 0, 1):
                                if dy == 0 and dx == 0:
                                    continue
                                nx, ny = cx + dx, cy + dy
                                if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in tc_set:
                                    b8_pts.add((nx, ny))
                    b8_tc = sorted(b8_pts)
                if not b8_tc:
                    return False, False
                full_m = all(op_e[y, x] for x, y in b8_tc)
                part_m = (not full_m) and any(op_e[y, x] for x, y in b8_tc)
                return full_m, part_m

            forbid_matches = [(_reg_match(r), r) for r in forbid_regs]
            allow_matches = [(_reg_match(r), r) for r in allow_regs]

            forbid_full = any(fm[0] for fm, _ in forbid_matches)
            forbid_partial = any(fm[1] for fm, _ in forbid_matches)
            allow_full_owners = [r["owner_id"] for fm, r in allow_matches if fm[0]]
            allow_part_owners = [r["owner_id"] for fm, r in allow_matches if fm[1]]

            # Step 3: Semantic allow_holes precedence 1..6 (with nested allow_holes=False straddle protection)
            if forbid_full:
                if dither_alpha_declared and not dither_prov_valid:
                    unverified_dither.append(tc)
                    if partial_dither_here:
                        partial_dither_counts["unverified_dither_provenance"] += 1
                else:
                    confirmed.append(tc)
                    if partial_dither_here:
                        partial_dither_counts["confirmed"] += 1
            elif (layer_allow_holes is True or bool(allow_full_owners)) and forbid_partial:
                ambiguous_ownership.append(tc)
                if partial_dither_here:
                    partial_dither_counts["ambiguous_ownership"] += 1
                for oid in allow_full_owners:
                    cand_owners.add(oid)
                if layer_allow_holes is True:
                    cand_owners.add(lid)
            elif layer_allow_holes is True:
                continue
            elif allow_full_owners:
                continue
            elif allow_part_owners:
                ambiguous_ownership.append(tc)
                if partial_dither_here:
                    partial_dither_counts["ambiguous_ownership"] += 1
                for oid in allow_part_owners:
                    cand_owners.add(oid)
            else:
                if dither_alpha_declared and not dither_prov_valid:
                    unverified_dither.append(tc)
                    if partial_dither_here:
                        partial_dither_counts["unverified_dither_provenance"] += 1
                else:
                    confirmed.append(tc)
                    if partial_dither_here:
                        partial_dither_counts["confirmed"] += 1

    res = {
        "confirmed_pinholes": confirmed,
        "ambiguous_ownership_pinholes": ambiguous_ownership,
        "unverified_dither_alpha_pinholes": unverified_dither,
        "cand_owners": sorted(cand_owners),
        "partial_dither_counts": partial_dither_counts,
        "dither_prov_valid": dither_prov_valid,
        "dither_alpha_declared": dither_alpha_declared,
        "dither_prov_reason": dither_prov_reason if (dither_alpha_declared and not dither_prov_valid) else None,
        "blend_mode": bm,
        "base_opacity": base_op,
    }
    hole_cache[hole_key] = res
    return hole_key, res, False


def _evaluate_layer_islands_cached(
    *,
    lid: str,
    kind: str,
    h: int,
    w: int,
    op: np.ndarray,
    all8_op: np.ndarray,
    disc_ex: np.ndarray,
    connectivity_policy: Optional[str],
    allow_disconnected: Optional[bool],
    island_cache: Dict[str, Dict[str, Any]],
    force_full_scan: bool = False,
) -> Tuple[str, Dict[str, Any], bool]:
    """Domain 2b (`layer_island_cache`): strictly orthogonal to allow_holes and isolated from detail_orph_ex."""
    island_key = _cache_digest(
        "layer_island",
        {
            "detector_version": SCENE_QA_DETECTOR_VERSION,
            "layer_id": lid,
            "kind": kind,
            "canvas_shape": [h, w],
            "op_hash": _array_digest(op),
            "disc_ex_hash": _array_digest(disc_ex),
            "connectivity_policy": connectivity_policy,
            "allow_disconnected": allow_disconnected,
        },
    )
    if island_key in island_cache:
        return island_key, island_cache[island_key], True

    is_scatter = (connectivity_policy == "scatter") or (connectivity_policy is None and allow_disconnected is True)
    n_op = int(op.sum())
    tiny_islands: List[List[Tuple[int, int]]] = []
    big_cnt = 0
    if kind in ("pgrid", "image", "sprite", "promoted_detail") and (not is_scatter) and n_op >= 20:
        if force_full_scan:
            ocomps = connected_components_mask(op, 8)
            big_comps = [c for c in ocomps if len(c) >= 20]
            if big_comps:
                tiny = [c for c in ocomps if len(c) <= 3 and not all(disc_ex[y, x] for x, y in c)]
                if 1 <= len(tiny) <= 8 and sum(len(c) for c in tiny) < max(6, int(0.05 * n_op)):
                    tiny_islands = tiny
                    big_cnt = len(big_comps)
        else:
            tiny, big_c = _find_tiny_islands_and_main_masses_8conn(op, all8_op, disc_ex, max_island=3, min_main=20)
            if big_c >= 1 and 1 <= len(tiny) <= 8 and sum(len(c) for c in tiny) < max(6, int(0.05 * n_op)):
                tiny_islands = tiny
                big_cnt = big_c

    res = {"tiny_islands": tiny_islands, "big_cnt": big_cnt}
    island_cache[island_key] = res
    return island_key, res, False


def _evaluate_orphan_pixels_delta_or_full(
    *,
    lid: str,
    h: int,
    w: int,
    arr: np.ndarray,
    op: np.ndarray,
    packed: np.ndarray,
    orph_mask: np.ndarray,
    all8_op: np.ndarray,
    nbr_op_cnt: np.ndarray,
    cand_orph: np.ndarray,
    layer_orph_ex: np.ndarray,
    appear_pal_ex: np.ndarray,
    layer_allowed_rgb: Optional[Set[int]],
    rgb_to_mats: Dict[int, Set[str]],
    cfg_sig: str,
    prev_state: Optional[Dict[str, Any]],
    force_full_scan: bool = False,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any], bool]:
    """R=1 exact delta rescan vs full-layer evaluation for `orphan-color-pixel`."""
    uniq_p = np.unique(packed[op]) if op.any() else np.empty((0,), dtype=np.int32)
    if len(uniq_p):
        uniq_rgb = np.stack([(uniq_p >> 16) & 0xFF, (uniq_p >> 8) & 0xFF, uniq_p & 0xFF], axis=-1).astype(np.uint8)
        uniq_lab = srgb_to_lab(uniq_rgb)
        col_to_lab = {int(v): uniq_lab[i] for i, v in enumerate(uniq_p.tolist())}
    else:
        col_to_lab = {}

    def _eval_pixel(py: int, px: int) -> Tuple[Optional[Tuple[float, float, bool, int]], Optional[Tuple[float, float, int]]]:
        cv = int(packed[py, px])
        clab = col_to_lab[cv]
        nvals = [
            int(packed[py + dy, px + dx])
            for dy in (-1, 0, 1)
            for dx in (-1, 0, 1)
            if not (dy == 0 and dx == 0)
            and 0 <= py + dy < h
            and 0 <= px + dx < w
            and int(packed[py + dy, px + dx]) >= 0
        ]
        if not nvals:
            return None, None
        min_de = 999.0
        min_dab = 999.0
        min_hue_jump = 999.0
        c_pix = float(np.hypot(clab[1], clab[2]))
        h_pix = float(np.arctan2(clab[2], clab[1]))
        for nv in set(nvals):
            nlab = col_to_lab[nv]
            de = float(np.linalg.norm(clab - nlab))
            dab = float(np.hypot(clab[1] - nlab[1], clab[2] - nlab[2]))
            c_nb = float(np.hypot(nlab[1], nlab[2]))
            if c_pix >= 10.0 and c_nb >= 10.0:
                dh_ang = abs(h_pix - float(np.arctan2(nlab[2], nlab[1])))
                if dh_ang > np.pi:
                    dh_ang = 2.0 * float(np.pi) - dh_ang
                hue_jump = float(2.0 * np.sqrt(c_pix * c_nb) * np.sin(0.5 * dh_ang))
            else:
                hue_jump = dab
            if de < min_de:
                min_de = de
            if dab < min_dab:
                min_dab = dab
            if hue_jump < min_hue_jump:
                min_hue_jump = hue_jump
        is_foreign = layer_allowed_rgb is not None and cv not in layer_allowed_rgb
        cv_mats = rgb_to_mats.get(cv)
        if not is_foreign and cv_mats:
            if any(bool(cv_mats & rgb_to_mats.get(nv, set())) for nv in set(nvals)):
                return None, None
        is_interior = bool(all8_op[py, px])
        uniform_surround = len(set(nvals)) == 1
        if is_interior:
            is_susp = is_foreign or min_dab >= 22.0 or (uniform_surround and min_de >= 45.0)
        else:
            is_susp = is_foreign or (min_dab >= 30.0 and min_hue_jump >= 24.0)
        if is_susp:
            return (min_de, min_dab, is_foreign, cv), None
        if is_interior and (not rgb_to_mats) and min_de >= 15.0:
            return None, (min_de, min_dab, cv)
        return None, None

    used_delta = False
    susp_records: Dict[Tuple[int, int], Tuple[float, float, bool, int]] = {}
    dense_records: Dict[Tuple[int, int], Tuple[float, float, int]] = {}

    if (not force_full_scan) and prev_state is not None and prev_state["cfg"] == cfg_sig:
        diff = (
            np.any(arr != prev_state["arr"], axis=-1)
            | (layer_orph_ex != prev_state["orph_ex"])
            | (appear_pal_ex != prev_state["pal_ex"])
        )
        rescan = _dilate_8(diff, 1)
        if float(rescan.mean()) < 0.60:
            used_delta = True
            susp_records = {k: v for k, v in prev_state["susp_records"].items() if not rescan[k[0], k[1]]}
            dense_records = {k: v for k, v in prev_state["dense_records"].items() if not rescan[k[0], k[1]]}
            scan_mask = cand_orph & rescan
            if scan_mask.any():
                oys, oxs = np.nonzero(scan_mask)
                for py, px in zip(oys.tolist(), oxs.tolist()):
                    sr, dr = _eval_pixel(py, px)
                    if sr is not None:
                        susp_records[(py, px)] = sr
                    elif dr is not None:
                        dense_records[(py, px)] = dr

    if not used_delta:
        if cand_orph.any():
            oys, oxs = np.nonzero(cand_orph)
            for py, px in zip(oys.tolist(), oxs.tolist()):
                sr, dr = _eval_pixel(py, px)
                if sr is not None:
                    susp_records[(py, px)] = sr
                elif dr is not None:
                    dense_records[(py, px)] = dr

    new_state = {
        "cfg": cfg_sig,
        "arr": arr,
        "orph_ex": layer_orph_ex,
        "pal_ex": appear_pal_ex,
        "susp_records": dict(susp_records),
        "dense_records": dict(dense_records),
    }

    sorted_susp = sorted(susp_records.items(), key=lambda kv: kv[0])
    sorted_dense = sorted(dense_records.items(), key=lambda kv: kv[0])

    n_interior = int(all8_op.sum())
    total_int_orph = int((cand_orph & all8_op).sum())
    uncoherent_orph_cnt = len(sorted_susp) + len(sorted_dense)
    high_density_noise = uncoherent_orph_cnt >= 12 and (uncoherent_orph_cnt / float(max(1, n_interior))) > 0.03

    finding: Optional[Dict[str, Any]] = None
    if sorted_susp or high_density_noise:
        rep_pts: List[Tuple[int, int]] = []
        max_min_dab = 0.0
        max_min_de = 0.0
        foreign_count = 0
        sample_ev: List[Dict[str, Any]] = []
        if sorted_susp:
            for (py, px), (mde, mdab, is_f, cv) in sorted_susp:
                rep_pts.append((px, py))
                max_min_dab = max(max_min_dab, mdab)
                max_min_de = max(max_min_de, mde)
                if is_f:
                    foreign_count += 1
                if len(sample_ev) < 5:
                    sample_ev.append({
                        "coord": [px, py],
                        "color": _unpack_rgb_hex(cv),
                        "min_neighbor_delta_e": round(mde, 1),
                        "min_neighbor_delta_ab": round(mdab, 1),
                        "outside_material": is_f,
                    })
        elif sorted_dense:
            for (py, px), (mde, mdab, cv) in sorted_dense:
                rep_pts.append((px, py))
                max_min_de = max(max_min_de, mde)
                max_min_dab = max(max_min_dab, mdab)
                if len(sample_ev) < 5:
                    sample_ev.append({
                        "coord": [px, py],
                        "color": _unpack_rgb_hex(cv),
                        "min_neighbor_delta_e": round(mde, 1),
                        "min_neighbor_delta_ab": round(mdab, 1),
                        "outside_material": False,
                    })
        disp = "suspected_defect" if (foreign_count > 0 or max_min_dab >= 30.0 or high_density_noise) else "review_required"
        finding = _make_scene_diagnostic(
            code="orphan-color-pixel",
            tier="tier3_heuristics",
            level="warn",
            qa_stage="QA-2",
            enforcement_class="detect",
            disposition=disp,
            severity="medium" if disp == "suspected_defect" else "low",
            confidence="high" if foreign_count > 0 else "medium",
            category="color_integrity",
            layer=lid,
            coords=rep_pts,
            detection_method="8conn_color_orphan_lab_scan",
            evidence={
                "suspicious_px": len(rep_pts),
                "total_interior_orphans": total_int_orph,
                "foreign_material_orphans": foreign_count,
                "max_min_delta_ab": round(max_min_dab, 1),
                "max_min_delta_e": round(max_min_de, 1),
                "samples": sample_ev,
            },
            message=(
                f"layer {lid!r}: {len(rep_pts)} suspicious isolated color pixel(s) "
                f"(max chroma delta_ab={max_min_dab:.1f}, first at {rep_pts[0]})."
            ),
            recommended_action="Review in material/lighting context; never auto-erase intentional glints, accents, or moss—declare valid 1px accents in intentional_1px.",
        )
        finding["_full_coords"] = rep_pts
    return finding, new_state, used_delta


def _cluster_seam_points(pts: Sequence[Tuple[int, int]], radius: int = 12) -> List[Dict[str, Any]]:
    """Deterministic `radius`-px spatial clustering for `composite-boundary-artifact` evidence."""
    if not pts:
        return []
    pts_s = sorted(set((int(x), int(y)) for x, y in pts), key=lambda p: (p[1], p[0]))
    visited = [False] * len(pts_s)
    clusters: List[Dict[str, Any]] = []
    for i in range(len(pts_s)):
        if visited[i]:
            continue
        q = [i]
        visited[i] = True
        cpts: List[Tuple[int, int]] = []
        while q:
            cur = q.pop(0)
            cx, cy = pts_s[cur]
            cpts.append((cx, cy))
            for j in range(len(pts_s)):
                if not visited[j]:
                    nx, ny = pts_s[j]
                    if max(abs(nx - cx), abs(ny - cy)) <= radius:
                        visited[j] = True
                        q.append(j)
        cpts.sort(key=lambda p: (p[1], p[0]))
        clusters.append({
            "bbox": _coords_bbox(cpts),
            "count": len(cpts),
            "coords": [[x, y] for x, y in cpts[:8]],
        })
    clusters.sort(key=lambda c: (c["bbox"][1], c["bbox"][0]))
    return clusters


def _evaluate_composite_boundary_delta_or_full(
    *,
    h: int,
    w: int,
    comp_fi: np.ndarray,
    active_stack: Sequence[Dict[str, Any]],
    union_orph_ex_fi: np.ndarray,
    dither_forbidden_map: Dict[str, bool],
    ordered_dither_active_map: Dict[str, bool],
    layer_offsets: Dict[str, Tuple[int, int]],
    comp_cache: Dict[str, Tuple[List[Dict[str, Any]], bool]],
    prev_comp_state: Optional[Dict[str, Any]],
    force_full_scan: bool = False,
) -> Tuple[str, List[Dict[str, Any]], bool, Optional[Dict[str, Any]], bool]:
    """Domain 6 (`composite_qa_cache`) + exact R=3 delta rescan for `composite-boundary-artifact`."""
    stack_cache_sig = [
        (
            a["id"],
            a["stack_idx"],
            a["kind"],
            a["blend_mode"],
            a["eff_opacity"],
            _array_digest(a["arr"]),
            _canon_cache_val(a["dither"]),
            bool(dither_forbidden_map.get(a["id"], False)),
            bool(ordered_dither_active_map.get(a["id"], False)),
            bool(a["allow_hard_overlay_edges"]),
        )
        for a in active_stack
    ]
    any_vis_nz = len(active_stack) > 0
    comp_key = _cache_digest(
        "composite_qa",
        {
            "detector_version": SCENE_QA_DETECTOR_VERSION,
            "canvas_shape": [h, w],
            "comp_rgba_hash": _array_digest(comp_fi),
            "any_visible_nonzero_opacity_fi": any_vis_nz,
            "stack_digest": stack_cache_sig,
            "union_orph_ex_hash": _array_digest(union_orph_ex_fi),
        },
    )
    if comp_key in comp_cache:
        findings_c, used_d = comp_cache[comp_key]
        return comp_key, findings_c, True, prev_comp_state, False

    if len(active_stack) < 2:
        comp_cache[comp_key] = ([], False)
        return comp_key, [], False, prev_comp_state, False

    # Pass 1: Compositor-parity stack decomposition (zero blanket kind exclusions!)
    top_opaque_stack = np.full((h, w), -1, dtype=np.int32)
    opaque_overlap_cnt = np.zeros((h, w), dtype=np.int16)
    discrete_comp_packed = np.full((h, w), -1, dtype=np.int32)
    per_layer_is_op: List[np.ndarray] = []
    per_layer_is_tr: List[np.ndarray] = []
    per_layer_packed: List[np.ndarray] = []

    for pos, a in enumerate(active_stack):
        arr_L = a["arr"]
        eff_op = int(a["eff_opacity"])
        is_op = (arr_L[..., 3] == 255) if (a["blend_mode"] == "normal" and eff_op == 255) else np.zeros((h, w), dtype=bool)
        is_tr = (arr_L[..., 3] > 0) & (~is_op)
        packed_L = _pack_rgb_u32(arr_L)
        per_layer_is_op.append(is_op)
        per_layer_is_tr.append(is_tr)
        per_layer_packed.append(packed_L)
        if is_op.any():
            top_opaque_stack = np.where(is_op, pos, top_opaque_stack)
            opaque_overlap_cnt += is_op.astype(np.int16)
            discrete_comp_packed = np.where(is_op, packed_L, discrete_comp_packed)

    # Pass 2: Stack-bounded visibility against final top_opaque_stack
    orig_layer_orphan = np.zeros((h, w), dtype=bool)
    translucent_above_mask = np.zeros((h, w), dtype=bool)
    hard_translucent_edge_mask = np.zeros((h, w), dtype=bool)
    for pos, a in enumerate(active_stack):
        arr_L = a["arr"]
        eff_op = int(a["eff_opacity"])
        is_tr = per_layer_is_tr[pos]
        packed_L = per_layer_packed[pos]
        l_orph = _orphan_mask_8conn(packed_L)
        orig_layer_orphan |= l_orph & (arr_L[..., 3] > 0) & (pos >= top_opaque_stack)
        translucent_above_mask |= is_tr & (pos > top_opaque_stack)
        if not a["allow_hard_overlay_edges"] and is_tr.any():
            ea = (arr_L[..., 3].astype(np.int32) * eff_op + 127) // 255
            ea_pad = np.pad(ea, 1, mode="edge")
            max_grad = np.maximum(
                np.maximum(np.abs(ea - ea_pad[:-2, 1:-1]), np.abs(ea - ea_pad[2:, 1:-1])),
                np.maximum(np.abs(ea - ea_pad[1:-1, :-2]), np.abs(ea - ea_pad[1:-1, 2:])),
            )
            hard_translucent_edge_mask |= is_tr & (max_grad >= 64) & (pos > top_opaque_stack)

    comp_op = comp_fi[..., 3] > 0
    comp_packed = _pack_rgb_u32(comp_fi)
    comp_orph = _orphan_mask_8conn(comp_packed)
    cop_pad = np.pad(comp_op, 1, constant_values=False)
    comp_all8 = comp_op.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            comp_all8 &= cop_pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w]

    seam_zone = _dilate_8(opaque_overlap_cnt >= 2, 1) | hard_translucent_edge_mask
    cand_seam = comp_orph & comp_all8 & seam_zone & (~orig_layer_orphan) & (~union_orph_ex_fi)

    # Color Lab tables for composite & discrete stack
    u_c = np.unique(comp_packed[comp_op]) if comp_op.any() else np.empty((0,), dtype=np.int32)
    if len(u_c):
        u_rgb = np.stack([(u_c >> 16) & 0xFF, (u_c >> 8) & 0xFF, u_c & 0xFF], axis=-1).astype(np.uint8)
        u_lab = srgb_to_lab(u_rgb)
        c2l = {int(v): u_lab[i] for i, v in enumerate(u_c.tolist())}
    else:
        c2l = {}

    disc_op = discrete_comp_packed >= 0
    u_dc = np.unique(discrete_comp_packed[disc_op]) if disc_op.any() else np.empty((0,), dtype=np.int32)
    if len(u_dc):
        ud_rgb = np.stack([(u_dc >> 16) & 0xFF, (u_dc >> 8) & 0xFF, u_dc & 0xFF], axis=-1).astype(np.uint8)
        ud_lab = srgb_to_lab(ud_rgb)
        dc2l = {int(v): ud_lab[i] for i, v in enumerate(u_dc.tolist())}
    else:
        dc2l = {}

    disc_orph_mask = _orphan_mask_8conn(discrete_comp_packed)
    dop_pad = np.pad(disc_op, 1, constant_values=False)
    disc_all8 = disc_op.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            disc_all8 &= dop_pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w]

    def _eval_seam_pixel(py: int, px: int) -> Optional[Tuple[Optional[str], str, str]]:
        vis_pos = int(top_opaque_stack[py, px])
        vis_lid = active_stack[vis_pos]["id"] if vis_pos >= 0 else None

        # Higher-stack opaque neighbors occluding 8-neighbors of (px, py)
        higher_occ: List[Tuple[int, int]] = []
        best_occ_pos = -1
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                nx, ny = px + dx, py + dy
                if 0 <= nx < w and 0 <= ny < h:
                    occ_here_pos = -1
                    for hp in range(len(active_stack) - 1, max(-1, vis_pos), -1):
                        if per_layer_is_op[hp][ny, nx]:
                            occ_here_pos = hp
                            break
                    if occ_here_pos > vis_pos:
                        higher_occ.append((dx, dy))
                        if occ_here_pos > best_occ_pos:
                            best_occ_pos = occ_here_pos

        def _is_check_a_dither_fp() -> bool:
            # Rule 1: never suppress 8-surrounded pinhole peeks!
            if len(higher_occ) == 8 or vis_pos < 0 or len(higher_occ) == 0:
                return False
            vlid = active_stack[vis_pos]["id"]
            if dither_forbidden_map.get(vlid, False):
                return False
            d_eligible = (
                active_stack[vis_pos]["dither"] is not None
                or ordered_dither_active_map.get(vlid, False)
                or active_stack[vis_pos]["kind"] == "gradient"
            )
            if not d_eligible:
                return False
            v_packed = per_layer_packed[vis_pos]
            v_op = v_packed >= 0
            c_val = int(v_packed[py, px])
            if c_val < 0:
                return False
            stride2 = 0
            for sx, sy in ((-2, -2), (-2, 0), (-2, 2), (0, -2), (0, 2), (2, -2), (2, 0), (2, 2)):
                tx, ty = px + sx, py + sy
                if 0 <= tx < w and 0 <= ty < h and int(v_packed[ty, tx]) == c_val:
                    stride2 += 1
            if stride2 < 2:
                return False
            for dx, dy in higher_occ:
                nx, ny = px + dx, py + dy
                if not bool(v_op[ny, nx]):
                    continue
                if int(v_packed[ny, nx]) == c_val:
                    return True
                # Shared 2x2 Bayer quad on V containing both (px, py) and (nx, ny) has >=2 pixels of c_val
                qx0 = min(px, nx)
                qx1 = max(px, nx)
                qy0 = min(py, ny)
                qy1 = max(py, ny)
                for ox_q in range(max(0, qx1 - 1), min(w - 1, qx0 + 1)):
                    for oy_q in range(max(0, qy1 - 1), min(h - 1, qy0 + 1)):
                        if ox_q <= px <= ox_q + 1 and oy_q <= py <= oy_q + 1 and ox_q <= nx <= ox_q + 1 and oy_q <= ny <= oy_q + 1:
                            block = v_packed[oy_q : oy_q + 2, ox_q : ox_q + 2]
                            if int((block == c_val).sum()) >= 2:
                                return True
            return False

        if not translucent_above_mask[py, px]:
            if not higher_occ:
                return None
            cv = int(comp_packed[py, px])
            cl = c2l[cv]
            nvals = {
                int(comp_packed[py + dy, px + dx])
                for dy in (-1, 0, 1)
                for dx in (-1, 0, 1)
                if not (dy == 0 and dx == 0)
            }
            if -1 in nvals or not nvals:
                return None
            min_dab = min(float(np.hypot(cl[1] - c2l[nv][1], cl[2] - c2l[nv][2])) for nv in nvals)
            if min_dab < 22.0 or _is_check_a_dither_fp():
                return None
            occ_lid = active_stack[best_occ_pos]["id"]
            return (vis_lid, occ_lid, "discrete_overlap")

        # Case 2: translucent_above_mask[py, px] is True
        if higher_occ and disc_orph_mask[py, px] and disc_all8[py, px]:
            dcv = int(discrete_comp_packed[py, px])
            dcl = dc2l[dcv]
            dnvals = {
                int(discrete_comp_packed[py + dy, px + dx])
                for dy in (-1, 0, 1)
                for dx in (-1, 0, 1)
                if not (dy == 0 and dx == 0)
            }
            if -1 not in dnvals and dnvals:
                min_ddab = min(float(np.hypot(dcl[1] - dc2l[nv][1], dcl[2] - dc2l[nv][2])) for nv in dnvals)
                if min_ddab >= 22.0 and not _is_check_a_dither_fp():
                    occ_lid = active_stack[best_occ_pos]["id"]
                    return (vis_lid, occ_lid, "discrete_under_translucent")

        if hard_translucent_edge_mask[py, px]:
            cv = int(comp_packed[py, px])
            cl = c2l[cv]
            nvals = {
                int(comp_packed[py + dy, px + dx])
                for dy in (-1, 0, 1)
                for dx in (-1, 0, 1)
                if not (dy == 0 and dx == 0)
            }
            if -1 not in nvals and nvals:
                min_dab = min(float(np.hypot(cl[1] - c2l[nv][1], cl[2] - c2l[nv][2])) for nv in nvals)
                if min_dab >= 22.0:
                    # Top active translucent layer covering (py, px) above vis_pos
                    top_tr_pos = -1
                    for tp in range(len(active_stack) - 1, max(-1, vis_pos), -1):
                        if per_layer_is_tr[tp][py, px]:
                            top_tr_pos = tp
                            break
                    occ_lid = active_stack[top_tr_pos]["id"] if top_tr_pos >= 0 else (
                        active_stack[best_occ_pos]["id"] if best_occ_pos >= 0 else active_stack[-1]["id"]
                    )
                    return (vis_lid, occ_lid, "uncertain_translucent_blend")
        return None

    stack_cfg_sig = [
        (
            a["id"],
            a["stack_idx"],
            a["kind"],
            a["blend_mode"],
            _canon_cache_val(a["dither"]),
            bool(dither_forbidden_map.get(a["id"], False)),
            bool(ordered_dither_active_map.get(a["id"], False)),
            bool(a["allow_hard_overlay_edges"]),
        )
        for a in active_stack
    ]
    used_delta = False
    seam_records: Dict[Tuple[int, int], Tuple[Optional[str], str, str]] = {}

    if (
        (not force_full_scan)
        and prev_comp_state is not None
        and prev_comp_state["stack_cfg_sig"] == stack_cfg_sig
    ):
        comp_diff = np.any(comp_fi != prev_comp_state["comp"], axis=-1) | (union_orph_ex_fi != prev_comp_state["union_orph_ex"])
        for a, prev_a in zip(active_stack, prev_comp_state["layers"]):
            comp_diff |= np.any(a["arr"] != prev_a["arr"], axis=-1)
            if int(a["eff_opacity"]) != int(prev_a["eff_opacity"]):
                comp_diff |= (a["arr"][..., 3] > 0) | (prev_a["arr"][..., 3] > 0)
        rescan = _dilate_8(comp_diff, 3)
        if float(rescan.mean()) < 0.60:
            used_delta = True
            seam_records = {k: v for k, v in prev_comp_state["seam_records"].items() if not rescan[k[0], k[1]]}
            scan_m = cand_seam & rescan
            if scan_m.any():
                eys, exs = np.nonzero(scan_m)
                for py, px in zip(eys.tolist(), exs.tolist()):
                    rec_s = _eval_seam_pixel(py, px)
                    if rec_s is not None:
                        seam_records[(py, px)] = rec_s

    if not used_delta:
        if cand_seam.any():
            eys, exs = np.nonzero(cand_seam)
            for py, px in zip(eys.tolist(), exs.tolist()):
                rec_s = _eval_seam_pixel(py, px)
                if rec_s is not None:
                    seam_records[(py, px)] = rec_s

    new_comp_state = {
        "stack_cfg_sig": stack_cfg_sig,
        "comp": comp_fi,
        "union_orph_ex": union_orph_ex_fi,
        "layers": [{"arr": a["arr"], "eff_opacity": a["eff_opacity"]} for a in active_stack],
        "seam_records": dict(seam_records),
    }

    # Deterministic grouping by (visible_layer, occluding_layer, attribution)
    grouped: Dict[Tuple[Optional[str], str, str], List[Tuple[int, int]]] = {}
    for (py, px), grp_key in sorted(seam_records.items(), key=lambda kv: kv[0]):
        grouped.setdefault(grp_key, []).append((px, py))

    out_findings: List[Dict[str, Any]] = []
    for (vis_lid, occ_lid, attribution), pts in sorted(grouped.items(), key=lambda kv: ((kv[0][0] or ""), kv[0][1], kv[0][2])):
        ref_lid = vis_lid or occ_lid
        ox, oy = layer_offsets.get(ref_lid, (0, 0))
        local_coords = [[px - ox, py - oy] for px, py in pts[:16]]
        clusters = _cluster_seam_points(pts, radius=12)
        overlap_layers = sorted({l for l in (vis_lid, occ_lid) if l})
        disp = "review_required"
        conf = "low" if attribution == "uncertain_translucent_blend" else "medium"
        rec = _make_scene_diagnostic(
            code="composite-boundary-artifact",
            tier="tier3_heuristics",
            level="warn",
            qa_stage="QA-6",
            enforcement_class="detect",
            disposition=disp,
            severity="low",
            confidence=conf,
            category="compositing_integrity",
            layer=vis_lid,
            coords=pts,
            detection_method="post_composite_emergent_orphan_seam",
            evidence={
                "visible_layer": vis_lid,
                "occluding_layer": occ_lid,
                "overlapping_layers": overlap_layers,
                "attribution": attribution,
                "emergent_seam_px": len(pts),
                "local_coords": local_coords,
                "clusters": clusters,
            },
            message=(
                f"composite ({attribution}: {vis_lid or 'background'} -> {occ_lid}): "
                f"{len(pts)} emergent high-contrast 1px seam pixel(s) (first at {pts[0]})."
            ),
            recommended_action="Inspect layer overlap or overlay edge boundaries in the final composite to confirm clean occlusion and no leftover peeking pixels.",
        )
        rec["_full_coords"] = list(pts)
        out_findings.append(rec)

    comp_cache[comp_key] = (out_findings, used_delta)
    return comp_key, out_findings, False, new_comp_state, used_delta


def _coords_to_8conn_clusters(pts: Sequence[Tuple[int, int]], w: int, h: int) -> List[frozenset]:
    if not pts:
        return []
    m = np.zeros((h, w), dtype=bool)
    for x, y in pts:
        if 0 <= x < w and 0 <= y < h:
            m[y, x] = True
    return [frozenset(c) for c in connected_components_mask(m, 8)]


def _has_1to1_cluster_bijection(
    c_fi: Sequence[frozenset],
    c_pred: Sequence[frozenset],
) -> bool:
    n = len(c_fi)
    if n != len(c_pred):
        return False
    if n == 0:
        return True
    adj = [[j for j in range(n) if len(c_fi[i] & c_pred[j]) > 0] for i in range(n)]
    if any(not lst for lst in adj):
        return False
    match_r = [-1] * n

    def _dfs(u: int, seen: List[bool]) -> bool:
        for v in adj[u]:
            if seen[v]:
                continue
            seen[v] = True
            if match_r[v] < 0 or _dfs(match_r[v], seen):
                match_r[v] = u
                return True
        return False

    for u in range(n):
        if not _dfs(u, [False] * n):
            return False
    return True


def _aggregate_cross_frame_findings(
    per_frame_raw: List[Tuple[int, Dict[str, Any], Dict[str, Any]]],
    *,
    w: int,
    h: int,
    meta_by_id: Dict[str, Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Identity-based cross-frame aggregation (zero proximity tolerance; full per_frame retention)."""
    tracks: List[Dict[str, Any]] = []

    def _offending_sig(f: Dict[str, Any]) -> Any:
        code = str(f.get("code", ""))
        ev = f.get("evidence") or {}
        if code in ("scene-palette-violation", "scene-palette-drift", "material-color-violation", "material-color-mismatch"):
            return tuple(sorted(str(c) for c in (ev.get("offending_colors") or ())))
        if code == "color-contamination":
            fm = ev.get("foreign_materials") or {}
            return tuple((str(k), tuple(sorted(fm[k]))) for k in sorted(fm.keys()))
        if code == "unexpected-alpha-hole":
            return (
                int(ev.get("hole_count", 0)),
                tuple(ev.get("hole_areas") or ()),
                str(ev.get("hole_bucket_kind", "confirmed")),
            )
        if code == "disconnected-cluster":
            return (int(ev.get("island_count", 0)), tuple(ev.get("island_sizes") or ()))
        if code == "composite-boundary-artifact":
            return (ev.get("visible_layer"), ev.get("occluding_layer"), ev.get("attribution"))
        if code == "structural-attachment-broken":
            return str(ev.get("relation", ""))
        return ""

    def _occlusion_sig(f: Dict[str, Any]) -> Any:
        if f.get("code") != "unexpected-alpha-hole":
            return None
        ev = f.get("evidence") or {}
        return (
            ev.get("composite_visibility_status"),
            int(ev.get("self_eff_opacity", 255)) == 0,
            bool(ev.get("visible_in_composite", True)),
            int(ev.get("visible_hole_count", 0)),
            int(ev.get("occluded_hole_count", 0)),
            tuple(ev.get("occluding_layers") or ()),
        )

    for fi, rf, fev in per_frame_raw:
        f_clean = dict(rf)
        full_coords = f_clean.pop("_full_coords", None)
        if full_coords is None:
            full_coords = list(fev.get("coords") or [])
        source_cache_key = f_clean.pop("_source_cache_key", None)

        agg_key = (
            f_clean.get("code"),
            f_clean.get("tier"),
            f_clean.get("layer"),
            f_clean.get("component"),
            f_clean.get("severity"),
            f_clean.get("disposition"),
            _offending_sig(f_clean),
            _occlusion_sig(f_clean),
        )

        p_fi = frozenset((int(x), int(y)) for x, y in full_coords)
        c_fi = _coords_to_8conn_clusters(full_coords, w, h) if p_fi else []
        b_fi = tuple(fev["bbox"]) if fev.get("bbox") is not None else None

        lid = f_clean.get("layer")
        lmeta = meta_by_id.get(str(lid)) if lid is not None else None
        fshifts = lmeta.get("frame_shifts") if lmeta is not None else None
        has_wrap = bool(lmeta.get("has_wrap_op", False)) if lmeta is not None else False
        off = tuple(lmeta.get("offset") or [0, 0]) if lmeta is not None else (0, 0)
        lsize = tuple(lmeta.get("local_size") or [w, h]) if lmeta is not None else (w, h)

        matched_track: Optional[Dict[str, Any]] = None
        corr_kind = ""
        coords_changed = False

        # Search matching tracks in reverse creation order
        for tr in reversed(tracks):
            if tr["agg_key"] != agg_key:
                continue
            prev_fi = tr["frames"][-1]
            if prev_fi >= fi:
                continue
            p_prev = tr["last_p"]
            c_prev = tr["last_c"]
            b_prev = tr["last_b"]

            if fshifts is not None and prev_fi < len(fshifts) and fi < len(fshifts):
                dx = int(fshifts[fi][0]) - int(fshifts[prev_fi][0])
                dy = int(fshifts[fi][1]) - int(fshifts[prev_fi][1])
                ox, oy = int(off[0]), int(off[1])
                lw_t, lh_t = max(1, int(lsize[0])), max(1, int(lsize[1]))

                def _tx_pt(pt: Tuple[int, int]) -> Optional[Tuple[int, int]]:
                    px0, py0 = pt
                    if has_wrap:
                        nx = ox + ((px0 - ox + dx) % lw_t)
                        ny = oy + ((py0 - oy + dy) % lh_t)
                    else:
                        nx = px0 + dx
                        ny = py0 + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        return (nx, ny)
                    return None

                if p_fi and p_prev:
                    p_pred = frozenset(np_pt for pt in p_prev for np_pt in [_tx_pt(pt)] if np_pt is not None)
                    c_pred = [
                        frozenset(np_pt for pt in comp for np_pt in [_tx_pt(pt)] if np_pt is not None)
                        for comp in c_prev
                    ]
                    c_pred = [cp for cp in c_pred if cp]
                    union_n = len(p_fi | p_pred)
                    iou = (len(p_fi & p_pred) / float(union_n)) if union_n > 0 else 0.0
                    if _has_1to1_cluster_bijection(c_fi, c_pred) and iou >= 0.5:
                        matched_track = tr
                        corr_kind = "exact_static" if (dx == 0 and dy == 0) else "transform_exact"
                        coords_changed = bool(dx != 0 or dy != 0)
                        break
                elif (not p_fi) and (not p_prev) and b_fi is not None and b_prev is not None:
                    bx, by, bw, bh = b_prev
                    if has_wrap:
                        rx0, ry0 = _tx_pt((bx, by)) or (bx + dx, by + dy)
                        b_pred = (rx0, ry0, bw, bh)
                        ix0 = max(b_fi[0], b_pred[0])
                        iy0 = max(b_fi[1], b_pred[1])
                        ix1 = min(b_fi[0] + b_fi[2], b_pred[0] + b_pred[2])
                        iy1 = min(b_fi[1] + b_fi[3], b_pred[1] + b_pred[3])
                        inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
                        uni = b_fi[2] * b_fi[3] + b_pred[2] * b_pred[3] - inter
                        ok_b = (uni > 0 and (inter / float(uni)) >= 0.8) or (b_pred == b_fi)
                    else:
                        b_pred = (bx + dx, by + dy, bw, bh)
                        ok_b = (b_pred == b_fi)
                    if ok_b:
                        matched_track = tr
                        corr_kind = "exact_static" if (dx == 0 and dy == 0) else "transform_exact"
                        coords_changed = bool(dx != 0 or dy != 0)
                        break
            else:
                same_cache = source_cache_key is not None and tr["last_cache_key"] == source_cache_key
                same_pixels = bool(p_fi and p_prev and p_fi == p_prev)
                if (prev_fi == fi - 1) or same_pixels or same_cache:
                    if p_fi and p_prev:
                        union_n = len(p_fi | p_prev)
                        iou = (len(p_fi & p_prev) / float(union_n)) if union_n > 0 else 0.0
                        if _has_1to1_cluster_bijection(c_fi, c_prev) and iou >= 0.5:
                            matched_track = tr
                            corr_kind = "exact_pixel_identity" if (same_pixels or same_cache) else "contiguous_mask_overlap"
                            coords_changed = p_fi != p_prev
                            break
                    elif (not p_fi) and (not p_prev) and b_fi is not None and b_prev is not None and b_fi == b_prev:
                        matched_track = tr
                        corr_kind = "exact_pixel_identity" if same_cache else "contiguous_mask_overlap"
                        coords_changed = False
                        break

        if matched_track is not None:
            matched_track["frames"].append(fi)
            matched_track["per_frame"][fi] = fev
            matched_track["last_p"] = p_fi
            matched_track["last_c"] = c_fi
            matched_track["last_b"] = b_fi
            matched_track["last_cache_key"] = source_cache_key
            if coords_changed:
                matched_track["frame_coords_changed"] = True
            if matched_track["correspondence"] in ("exact_static", "exact_pixel_identity") and corr_kind in ("transform_exact", "contiguous_mask_overlap"):
                matched_track["correspondence"] = corr_kind
        else:
            f_clean["frame"] = fi
            f_clean["frames"] = [fi]
            tracks.append({
                "agg_key": agg_key,
                "finding": f_clean,
                "frames": [fi],
                "per_frame": {fi: fev},
                "last_p": p_fi,
                "last_c": c_fi,
                "last_b": b_fi,
                "last_cache_key": source_cache_key,
                "correspondence": "exact_static",
                "frame_coords_changed": False,
            })

    final_findings: List[Dict[str, Any]] = []
    final_per_frame: List[Dict[str, Any]] = []
    for tr in tracks:
        f_out = tr["finding"]
        f_out["frame"] = tr["frames"][0]
        f_out["frames"] = list(tr["frames"])
        ev = dict(f_out.get("evidence") or {})
        ev["frames_detected"] = list(tr["frames"])
        if len(tr["frames"]) >= 2:
            ev["correspondence"] = tr["correspondence"]
            ev["frame_coords_changed"] = tr["frame_coords_changed"]
        f_out["evidence"] = ev
        final_findings.append(f_out)
        final_per_frame.append({"per_frame": tr["per_frame"]})
    return final_findings, final_per_frame


def _evaluate_scene_multiframe_core(
    spec: Dict[str, Any],
    composite_frames: Sequence[np.ndarray],
    *,
    layer_frames: Optional[Dict[str, Sequence[np.ndarray]]] = None,
    layer_meta: Optional[Sequence[Dict[str, Any]]] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    detail_telemetry: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path] = None,
    plan_dir: Optional[Path] = None,
    frame_indices: Optional[Sequence[int]] = None,
    _force_full_scan: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]:
    """Adaptive Exhaustive QA-1..QA-6 engine over every distinct frame & layer state."""
    from .masks import build_mask_from_spec
    from .output_package import _expand_to_canvas_rgba
    from .scene import _warp_mask_through_detail_chain

    total_n_frames = len(composite_frames)
    if total_n_frames == 0:
        return [], [], [], {"layers_inspected": 0, "layer_metrics": {}, "static_findings": 0}, {"strategy": "adaptive_exhaustive", "detector_version": SCENE_QA_DETECTOR_VERSION, "total_frames": 0, "frames_inspected": [], "layers": {}}

    eval_frames = list(frame_indices) if frame_indices is not None else list(range(total_n_frames))
    comp0 = np.asarray(composite_frames[eval_frames[0]], dtype=np.uint8)
    h, w = comp0.shape[:2]
    mask_dir = plan_dir or base_dir

    def _get_f(flist: Sequence[Any], fi: int) -> Any:
        return flist[fi] if fi < len(flist) else flist[0]

    # Build normalized, tri-state, compositor-stack-sorted layer metadata
    spec_layers_by_id = {str(ld["id"]): ld for ld in (spec.get("layers") or [])}
    detail_owner_layer: Dict[str, str] = {}
    detail_spec_by_id: Dict[str, Dict[str, Any]] = {}
    for ld in spec.get("layers") or []:
        lid_own = str(ld["id"])
        for dd in ld.get("details") or []:
            did = str(dd["id"])
            detail_owner_layer[did] = lid_own
            detail_spec_by_id[did] = dd

    meta_list_raw: List[Dict[str, Any]] = []
    if layer_meta:
        for idx_m, m in enumerate(layer_meta):
            lid = str(m["id"])
            sl = spec_layers_by_id.get(lid) or detail_spec_by_id.get(lid) or {}
            own_sl = spec_layers_by_id.get(detail_owner_layer.get(lid, ""), sl)
            merged = dict(m)
            merged.setdefault("z", int(own_sl.get("z", idx_m)))
            merged.setdefault("visible", bool(sl.get("visible", True)))
            merged.setdefault("opacity", int(sl.get("opacity", 255)))
            merged.setdefault("blend_mode", str(sl.get("blend_mode", "normal")))
            merged.setdefault("offset", list(own_sl.get("offset", [0, 0])))
            merged.setdefault("cel_opacities", [255] * total_n_frames)
            merged.setdefault("operators_raw", copy.deepcopy(sl.get("operators") or []))
            merged.setdefault("material", sl.get("material"))
            merged.setdefault("semantic_role", sl.get("semantic_role"))
            merged.setdefault("connectivity_policy", sl.get("connectivity_policy"))
            if "allow_disconnected" not in merged:
                merged["allow_disconnected"] = sl.get("allow_disconnected")
            if "allow_holes" not in merged:
                merged["allow_holes"] = sl.get("allow_holes")
            merged.setdefault("allow_hard_overlay_edges", bool(own_sl.get("allow_hard_overlay_edges", False)))
            merged.setdefault("strict_palette", own_sl.get("strict_palette"))
            merged.setdefault("mask_feathered", bool(isinstance(sl.get("mask"), dict) and int(sl["mask"].get("feather", 0) or 0) > 0))
            merged.setdefault("has_wrap_op", False)
            merged.setdefault("frame_shifts", None)
            meta_list_raw.append(merged)
    elif layer_frames:
        for idx_m, lid in enumerate(layer_frames):
            sl = spec_layers_by_id.get(lid) or {}
            ops_sl = list(sl.get("operators") or [])
            meta_list_raw.append({
                "id": lid,
                "kind": str(sl.get("kind", "image")),
                "z": int(sl.get("z", idx_m)),
                "visible": bool(sl.get("visible", True)),
                "opacity": int(sl.get("opacity", 255)),
                "cel_opacities": [255] * total_n_frames,
                "blend_mode": str(sl.get("blend_mode", "normal")),
                "offset": list(sl.get("offset", [0, 0])),
                "local_size": [w, h],
                "dither": sl.get("dither"),
                "operators": [op.get("kind") for op in ops_sl],
                "operators_raw": ops_sl,
                "has_wrap_op": False,
                "frame_shifts": None,
                "material": sl.get("material"),
                "semantic_role": sl.get("semantic_role"),
                "connectivity_policy": sl.get("connectivity_policy"),
                "allow_disconnected": sl.get("allow_disconnected"),
                "allow_holes": sl.get("allow_holes"),
                "allow_hard_overlay_edges": bool(sl.get("allow_hard_overlay_edges", False)),
                "strict_palette": sl.get("strict_palette"),
                "mask_feathered": bool(isinstance(sl.get("mask"), dict) and int(sl["mask"].get("feather", 0) or 0) > 0),
            })

    meta_list: List[Dict[str, Any]] = [
        m for _, m in sorted(enumerate(meta_list_raw), key=lambda t: (int(t[1].get("z", t[0])), t[0]))
    ]
    meta_by_id: Dict[str, Dict[str, Any]] = {str(m["id"]): m for m in meta_list}
    layer_offsets: Dict[str, Tuple[int, int]] = {
        str(m["id"]): (int((m.get("offset") or [0, 0])[0]), int((m.get("offset") or [0, 0])[1]))
        for m in meta_list
    }

    known_layer_ids = {str(m["id"]) for m in meta_list} | set(spec_layers_by_id.keys())
    detail_meta_map: Dict[str, Dict[str, Any]] = (detail_telemetry or {}).get("detail_meta") or {}
    known_detail_ids = set(detail_spec_by_id.keys()) | set(detail_meta_map.keys())

    # Exact `detail_nearest_root` routing (with spec-walk fallback for `detail_telemetry=None`)
    spec_nearest_root = _derive_detail_nearest_root(spec)
    telem_nearest_root = (detail_telemetry or {}).get("detail_nearest_root") or {}
    detail_nearest_root: Dict[str, str] = {}
    for did in known_detail_ids:
        detail_nearest_root[did] = str(telem_nearest_root.get(did) or spec_nearest_root.get(did) or detail_owner_layer.get(did, ""))

    # Expand world_detail_frames cleanly for all frames
    world_details_all: Dict[str, List[np.ndarray]] = {}
    for did, flist in ((detail_telemetry or {}).get("world_detail_frames") or {}).items():
        if not flist:
            continue
        owner_lid = detail_owner_layer.get(did)
        owner_ld = spec_layers_by_id.get(owner_lid or "") or {}
        off_raw = owner_ld.get("offset", [0, 0])
        off = (int(off_raw[0]), int(off_raw[1]))
        world_details_all[did] = [_expand_to_canvas_rgba(np.asarray(fa, dtype=np.uint8), w, h, off) for fa in flist]

    world_detail_envelopes: Dict[str, List[np.ndarray]] = (detail_telemetry or {}).get("world_detail_envelopes") or {}
    detail_warp_ctx: Dict[str, Dict[str, Any]] = (detail_telemetry or {}).get("detail_warp_ctx") or {}
    bright_masks_map: Dict[str, List[np.ndarray]] = (detail_telemetry or {}).get("pixel_pulse_brightness_masks") or {}
    dither_masks_map: Dict[str, List[np.ndarray]] = (detail_telemetry or {}).get("dither_alpha_exemption_masks") or {}
    dither_prov_map: Dict[str, List[Dict[str, Any]]] = (detail_telemetry or {}).get("dither_alpha_provenance") or {}
    detail_cops_map: Dict[str, Optional[List[int]]] = (detail_telemetry or {}).get("detail_cel_opacities") or {}

    # -----------------------------------------------------------------------
    # Phase 0: Frame-Independent Setup, Materials, Exemptions & QA-1 References
    # -----------------------------------------------------------------------
    mat_rgbs, mat_defs, emissive_rgbs = _resolve_scene_materials(spec, visual_plan, base_dir=base_dir, plan_dir=plan_dir)
    rgb_to_mats: Dict[int, Set[str]] = {}
    for mid, rgb_set in mat_rgbs.items():
        for rv in rgb_set:
            rgb_to_mats.setdefault(rv, set()).add(mid)
    global_mat_rgbs_digest = _cache_digest("global_mats", {mid: sorted(rgbs) for mid, rgbs in mat_rgbs.items()})
    emissive_rgbs_digest = _cache_digest("emissives", sorted(emissive_rgbs))

    ex_sets = _build_scene_exemptions(visual_plan, w, h, mask_base_dir=mask_dir)
    mat_ex_global: np.ndarray = ex_sets["mat_g"]
    mat_ex_by_layer: Dict[str, np.ndarray] = ex_sets["mat_l"]
    pg_cluster_g: np.ndarray = ex_sets["pg_cluster_g"]
    pg_cluster_l: Dict[str, np.ndarray] = ex_sets["pg_cluster_l"]
    detail_orph_g: np.ndarray = ex_sets["detail_orph_g"]
    detail_orph_l: Dict[str, np.ndarray] = ex_sets["detail_orph_l"]
    holes_global: np.ndarray = ex_sets["holes_g"]
    holes_by_layer: Dict[str, np.ndarray] = ex_sets["holes_l"]

    # Layer role, dither policy & form flags from visual_plan
    vp_planes = (visual_plan or {}).get("planes") or {}
    vp_layer_roles: Dict[str, str] = dict(vp_planes.get("layer_roles") or {})
    vp_pg = (visual_plan or {}).get("pixel_grammar") or {}
    vp_dither_policy = str(vp_pg.get("dither_policy", "none"))
    vp_dither_layers = set(vp_pg.get("dither_layers") or [])
    vp_no_dither_layers = set(vp_pg.get("no_dither_layers") or [])
    vp_pl = (visual_plan or {}).get("palette_light") or {}
    vp_strict_palette = bool(vp_pl.get("strict_palette", False))
    vp_outline_mode = str(vp_pl.get("outline_mode", ""))
    vp_form_mode = str(((visual_plan or {}).get("form") or {}).get("mode", ""))
    vp_minimal = bool(vp_pg.get("minimal_style", False))

    scene_pal_rgb: Optional[Set[int]] = None
    if spec.get("_resolved_palette"):
        scene_pal_rgb = {_pack_rgb_tuple(tuple(int(c) for c in col)) for col in spec["_resolved_palette"]}
    scene_pal_digest = _cache_digest("scene_pal", sorted(scene_pal_rgb)) if scene_pal_rgb is not None else None

    # Pre-resolve primary & secondary lighting
    primary_light_dir: Optional[str] = None
    primary_light_vec: Optional[Tuple[float, float]] = None
    primary_light_pos: Optional[Tuple[float, float]] = None
    secondary_sources: List[Dict[str, Any]] = []
    if visual_plan:
        ld_str = str(vp_pl.get("light_dir", "none"))
        if ld_str in _LIGHT_DIR_VECTORS:
            primary_light_dir = ld_str
            primary_light_vec = _LIGHT_DIR_VECTORS[ld_str]
        l_cfg = vp_pl.get("lighting")
        if isinstance(l_cfg, dict):
            srcs = list(l_cfg.get("sources") or [])
            has_explicit_primary = any(s.get("role") == "primary" and s.get("kind") == "directional" for s in srcs)
            used_implicit_primary = False
            for src in srcs:
                srole = src.get("role")
                skind = src.get("kind")
                is_primary_dir = (skind == "directional") and (
                    srole == "primary" or (not has_explicit_primary and srole is None and not used_implicit_primary)
                )
                if is_primary_dir:
                    used_implicit_primary = True
                    sdir = src.get("direction")
                    if isinstance(sdir, str) and sdir in _LIGHT_DIR_VECTORS:
                        primary_light_dir = sdir
                        primary_light_vec = _LIGHT_DIR_VECTORS[sdir]
                    elif isinstance(sdir, list) and len(sdir) == 2:
                        mag = float(np.hypot(float(sdir[0]), float(sdir[1])))
                        if mag > 0:
                            primary_light_dir = f"[{sdir[0]},{sdir[1]}]"
                            primary_light_vec = (float(sdir[0]) / mag, float(sdir[1]) / mag)
                    elif isinstance(src.get("position"), list) and len(src["position"]) == 2:
                        primary_light_pos = (float(src["position"][0]), float(src["position"][1]))
                        primary_light_dir = f"pos({primary_light_pos[0]:.0f},{primary_light_pos[1]:.0f})"
                elif srole in ("secondary", "local", "accent") or skind in ("point", "emissive", "reflected", "area"):
                    secondary_sources.append(src)

    # Resolve materials, component registry, static detail exemptions (pixels), and Phase 0 QA-1 checks
    dh_by_id: Dict[str, Dict[str, Any]] = {}
    comp_by_id: Dict[str, Dict[str, Any]] = {}
    layer_assigned_mats: Dict[str, Set[str]] = {}
    layer_sub_mats: Dict[str, Set[str]] = {}
    detail_assigned_mats: Dict[str, Set[str]] = {}
    comp_assigned_mats: Dict[str, Set[str]] = {}

    for m in meta_list:
        if m.get("material"):
            layer_assigned_mats.setdefault(str(m["id"]), set()).add(str(m["material"]))
    for ld in spec.get("layers") or []:
        lid = str(ld["id"])
        for dd in ld.get("details") or []:
            did = str(dd["id"])
            tgt = detail_nearest_root.get(did, lid)
            if dd.get("material"):
                detail_assigned_mats.setdefault(did, set()).add(str(dd["material"]))
                layer_sub_mats.setdefault(lid, set()).add(str(dd["material"]))
                layer_sub_mats.setdefault(tgt, set()).add(str(dd["material"]))
            if dd.get("pixels"):
                # ONLY enters detail_orph_l (NEVER disc_ex!)
                ox_d, oy_d = int((ld.get("offset") or [0, 0])[0]), int((ld.get("offset") or [0, 0])[1])
                tgt_m = detail_orph_l.setdefault(tgt, np.zeros((h, w), dtype=bool))
                for pt in dd["pixels"]:
                    px_d, py_d = int(pt[0]) + ox_d, int(pt[1]) + oy_d
                    if 0 <= px_d < w and 0 <= py_d < h:
                        tgt_m[py_d, px_d] = True

    if visual_plan:
        for mid, mdef in (visual_plan.get("materials") or {}).items():
            for lid in mdef.get("assigned_layers") or []:
                layer_assigned_mats.setdefault(str(lid), set()).add(mid)
            for did in mdef.get("assigned_details") or []:
                detail_assigned_mats.setdefault(str(did), set()).add(mid)
                own_l = detail_owner_layer.get(str(did))
                if own_l:
                    layer_sub_mats.setdefault(own_l, set()).add(mid)
                if str(did) in detail_nearest_root:
                    layer_sub_mats.setdefault(detail_nearest_root[str(did)], set()).add(mid)
            for cid in mdef.get("assigned_components") or []:
                comp_assigned_mats.setdefault(str(cid), set()).add(mid)
        for dh in visual_plan.get("detail_hierarchy") or []:
            dh_by_id[str(dh["id"])] = dh
            if dh.get("material"):
                mid = str(dh["material"])
                if dh.get("layer_id"):
                    layer_sub_mats.setdefault(str(dh["layer_id"]), set()).add(mid)
        for sc in visual_plan.get("semantic_components") or []:
            cid = str(sc["id"])
            comp_by_id[cid] = sc
            if sc.get("material"):
                comp_assigned_mats.setdefault(cid, set()).add(str(sc["material"]))
                if sc.get("layer_id"):
                    layer_sub_mats.setdefault(str(sc["layer_id"]), set()).add(str(sc["material"]))

    indeterminate: List[Dict[str, Any]] = []
    frame0_static_findings: List[Dict[str, Any]] = []
    frame0_static_per_frame: List[Dict[str, Any]] = []
    all_frames_list = list(range(total_n_frames))

    def _emit_phase0_finding(rec: Dict[str, Any]) -> None:
        rec["frame"] = 0
        rec["frames"] = list(all_frames_list)
        ev = dict(rec.get("evidence") or {})
        ev["frames_detected"] = list(all_frames_list)
        rec["evidence"] = ev
        coords_pt = [(int(p[0]), int(p[1])) for p in (rec.get("coords") or [])]
        bb = rec.get("bbox") or (_coords_bbox(coords_pt) if coords_pt else None)
        pf = {
            fi_p: {
                "frame": fi_p,
                "bbox": list(bb) if bb is not None else None,
                "coords": list(coords_pt),
                "layer": rec.get("layer"),
            }
            for fi_p in eval_frames
        }
        frame0_static_findings.append(rec)
        frame0_static_per_frame.append({"per_frame": pf})

    if visual_plan:
        ref_layers: List[Tuple[str, str]] = []
        ref_details: List[Tuple[str, str]] = []
        for mid, mdef in (visual_plan.get("materials") or {}).items():
            for lid in mdef.get("assigned_layers") or []:
                ref_layers.append((f"materials.{mid}.assigned_layers", str(lid)))
            for did in mdef.get("assigned_details") or []:
                ref_details.append((f"materials.{mid}.assigned_details", str(did)))
        for sc in visual_plan.get("semantic_components") or []:
            if sc.get("layer_id"):
                ref_layers.append((f"semantic_components.{sc['id']}", str(sc["layer_id"])))
            if sc.get("detail_id"):
                ref_details.append((f"semantic_components.{sc['id']}", str(sc["detail_id"])))
        for dh in visual_plan.get("detail_hierarchy") or []:
            if dh.get("layer_id"):
                ref_layers.append((f"detail_hierarchy.{dh['id']}", str(dh["layer_id"])))
        for lid in vp_dither_layers:
            ref_layers.append(("pixel_grammar.dither_layers", str(lid)))
        for lid in vp_no_dither_layers:
            ref_layers.append(("pixel_grammar.no_dither_layers", str(lid)))
        for lid in vp_layer_roles:
            ref_layers.append(("planes.layer_roles", str(lid)))
        if isinstance(vp_pl.get("lighting"), dict):
            for src in vp_pl["lighting"].get("sources") or []:
                for lid in src.get("affects_layers") or []:
                    ref_layers.append((f"lighting.sources.{src['id']}.affects_layers", str(lid)))

        reported_missing: Set[Tuple[str, str]] = set()
        for src_label, lid in ref_layers:
            if lid not in known_layer_ids and (src_label, lid) not in reported_missing:
                reported_missing.add((src_label, lid))
                _emit_phase0_finding(_make_scene_diagnostic(
                    code="scene-component-missing",
                    tier="tier2_contracts",
                    level="fail",
                    qa_stage="QA-1",
                    enforcement_class="enforce",
                    disposition="confirmed_violation",
                    severity="high",
                    confidence="high",
                    category="structural_integrity",
                    layer=lid,
                    component=src_label,
                    detection_method="layer_id_cross_reference",
                    evidence={"source": src_label, "missing_layer_id": lid, "available_layers": sorted(known_layer_ids)},
                    message=f"{src_label} references unknown scene layer {lid!r}.",
                    recommended_action="Align layer_id in visual_plan.json with scene.json layers[].id.",
                ))
        for src_label, did in ref_details:
            if did not in known_detail_ids and (src_label, did) not in reported_missing:
                reported_missing.add((src_label, did))
                _emit_phase0_finding(_make_scene_diagnostic(
                    code="scene-component-missing",
                    tier="tier2_contracts",
                    level="fail",
                    qa_stage="QA-1",
                    enforcement_class="enforce",
                    disposition="confirmed_violation",
                    severity="high",
                    confidence="high",
                    category="structural_integrity",
                    component=src_label,
                    detection_method="detail_id_cross_reference",
                    evidence={"source": src_label, "missing_detail_id": did, "available_details": sorted(known_detail_ids)},
                    message=f"{src_label} references unknown scene detail {did!r}.",
                    recommended_action="Align detail_id / assigned_details in visual_plan.json with scene.json details[].id.",
                ))

    # Effective detail policies, dynamic eligibility & cross-file `invalid-connectivity-policy`
    detail_eff_dynamic: Dict[str, bool] = {}
    detail_eff_cpol: Dict[str, Optional[str]] = {}
    detail_eff_aholes: Dict[str, Optional[bool]] = {}
    detail_parent_mod_color: Dict[str, bool] = {}
    detail_self_exempt_color: Dict[str, bool] = {}
    detail_parent_mod_alpha: Dict[str, bool] = {}
    detail_alters_dither_only: Dict[str, bool] = {}

    for did, dd in sorted(detail_spec_by_id.items()):
        dh = dh_by_id.get(did)
        eff_role = dd.get("motion_role") if dd.get("motion_role") is not None else (dh.get("motion_role") if dh else None)
        eff_cond_active = dd.get("condition_active") if dd.get("condition_active") is not None else (dh.get("condition_active") if dh else None)
        is_dyn = (eff_role == "dynamic") or (eff_role == "conditional" and eff_cond_active is True)
        detail_eff_dynamic[did] = is_dyn

        eff_cpol = dd.get("connectivity_policy") if dd.get("connectivity_policy") is not None else (dh.get("connectivity_policy") if dh else None)
        if eff_cpol is None and dd.get("allow_disconnected") is True:
            eff_cpol = "scatter"
        elif eff_cpol is None and dd.get("allow_disconnected") is False:
            eff_cpol = "connected"
        detail_eff_cpol[did] = eff_cpol
        detail_eff_aholes[did] = dd.get("allow_holes")

        if dh and dh.get("connectivity_policy") == "allow_animated_fragments" and (not is_dyn):
            _emit_phase0_finding(_make_scene_diagnostic(
                code="invalid-connectivity-policy",
                tier="tier2_contracts",
                level="fail",
                qa_stage="QA-1",
                enforcement_class="enforce",
                disposition="confirmed_violation",
                severity="high",
                confidence="high",
                category="structural_integrity",
                layer=detail_owner_layer.get(did),
                component=did,
                detection_method="cross_file_connectivity_policy_check",
                evidence={"source": f"detail_hierarchy.{did}", "motion_role": eff_role, "condition_active": eff_cond_active},
                message=f"detail_hierarchy.{did} declares connectivity_policy='allow_animated_fragments' on non-dynamic detail {did!r}.",
                recommended_action="Set motion_role='dynamic' (or active conditional) on the detail, or use 'connected' / explicit intentional_clusters.",
            ))

        d_ops = dd.get("operators") or []
        d_dither = dd.get("dither")
        has_cont_color = any(_op_alters_continuous_palette(o) for o in d_ops) or (d_dither is not None and not d_dither.get("palette"))
        detail_self_exempt_color[did] = has_cont_color
        detail_parent_mod_color[did] = (
            has_cont_color
            or str(dd.get("blend_mode", "normal")) != "normal"
            or int(dd.get("opacity", 255)) < 255
            or any(_op_alters_alpha_partial(o) for o in d_ops)
        )
        detail_parent_mod_alpha[did] = (
            str(dd.get("blend_mode", "normal")) != "normal"
            or int(dd.get("opacity", 255)) < 255
            or any(_op_alters_alpha_partial(o) for o in d_ops)
            or bool((d_dither or {}).get("dither_alpha"))
        )
        detail_alters_dither_only[did] = (d_dither is not None) or any(o.get("kind") == "dither_pulse" for o in d_ops)

    # Pre-validate semantic_components cross-file connectivity policies & under-specified allow_holes
    sc_static_masks: Dict[str, Optional[np.ndarray]] = {}
    for cid, sc in sorted(comp_by_id.items()):
        lid_sc = sc.get("layer_id")
        did_sc = sc.get("detail_id")
        if sc.get("mask") is not None:
            sc_static_masks[cid] = build_mask_from_spec(sc["mask"], w, h, base_dir=mask_dir) > 0
        else:
            sc_static_masks[cid] = None
        if sc.get("connectivity_policy") == "allow_animated_fragments":
            if did_sc and did_sc in known_detail_ids and (not detail_eff_dynamic.get(did_sc, False)):
                _emit_phase0_finding(_make_scene_diagnostic(
                    code="invalid-connectivity-policy",
                    tier="tier2_contracts",
                    level="fail",
                    qa_stage="QA-1",
                    enforcement_class="enforce",
                    disposition="confirmed_violation",
                    severity="high",
                    confidence="high",
                    category="structural_integrity",
                    layer=detail_nearest_root.get(did_sc, lid_sc),
                    component=cid,
                    detection_method="cross_file_connectivity_policy_check",
                    evidence={"source": f"semantic_components.{cid}", "detail_id": did_sc},
                    message=f"semantic_component {cid!r} declares connectivity_policy='allow_animated_fragments' for non-dynamic detail {did_sc!r}.",
                    recommended_action="Set motion_role='dynamic' (or active conditional) on detail_id or change connectivity_policy.",
                ))
        if sc.get("allow_holes") is True and sc.get("mask") is None and not did_sc:
            indeterminate.append({
                "check": "allow-holes-scope-ambiguous",
                "tier": "tier3_heuristics",
                "component": cid,
                "layer": lid_sc,
                "reason": (
                    f"semantic_component {cid!r} sets allow_holes=true without 'mask' or 'detail_id'; "
                    "cannot scope exemption safely to component interior without broad layer bypass."
                ),
            })

    # Precompute static chain visibility/opacity info for details (used for Phase 1 routing & dither active check)
    def _detail_static_chain_active(did: str) -> bool:
        own_lid = detail_owner_layer.get(did)
        if not own_lid:
            return True
        by_id_own = {str(d["id"]): d for d in (spec_layers_by_id.get(own_lid, {}).get("details") or [])}
        cur: Optional[str] = did
        while cur is not None and cur != own_lid:
            dnode = by_id_own.get(cur)
            if dnode is None:
                break
            if not bool(dnode.get("visible", True)) or int(dnode.get("opacity", 255)) == 0:
                return False
            if bool(dnode.get("promote_to_layer", False)):
                break
            cur = dnode.get("parent_id")
        return True

    # Initialize Orthogonal Caches + Frame Coverage Telemetry
    layer_qa_cache: Dict[str, Tuple[List[Dict[str, Any]], Dict[str, Any]]] = {}
    layer_hole_cache: Dict[str, Dict[str, Any]] = {}
    layer_island_cache: Dict[str, Dict[str, Any]] = {}
    hole_occlusion_cache: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = {}
    region_mat_cache: Dict[str, List[Dict[str, Any]]] = {}
    attach_cache: Dict[str, Optional[Dict[str, Any]]] = {}
    composite_qa_cache: Dict[str, Tuple[List[Dict[str, Any]], bool]] = {}

    prev_orph_state: Dict[str, Dict[str, Any]] = {}
    prev_comp_state: Optional[Dict[str, Any]] = None

    dither_unavail_seen: Set[Tuple[str, str]] = set()
    dither_unavail_frames: Dict[Tuple[str, str], List[int]] = {}

    per_layer_stats: Dict[str, Dict[str, Any]] = {}
    for m in meta_list:
        lid = str(m["id"])
        per_layer_stats[lid] = {
            "qa_keys": set(),
            "hole_keys": set(),
            "island_keys": set(),
            "cache_hits": 0,
            "cache_misses": 0,
            "hole_cache_hits": 0,
            "hole_cache_misses": 0,
            "island_cache_hits": 0,
            "island_cache_misses": 0,
            "delta_rescans": 0,
            "full_scans": 0,
        }

    comp_cache_hits = 0
    comp_cache_misses = 0
    comp_delta_rescans = 0
    comp_full_scans = 0
    hole_occ_hits = 0
    hole_occ_misses = 0
    region_mat_hits = 0
    region_mat_misses = 0
    attach_hits = 0
    attach_misses = 0
    static_layer_metrics_f0: Dict[str, Dict[str, Any]] = {}

    per_frame_raw: List[Tuple[int, Dict[str, Any], Dict[str, Any]]] = []

    def _record_raw(fi_r: int, rec: Dict[str, Any], full_pts: Optional[Sequence[Tuple[int, int]]] = None, *, src_key: Optional[str] = None) -> None:
        pts_list = list(full_pts) if full_pts is not None else [(int(p[0]), int(p[1])) for p in (rec.get("_full_coords") or rec.get("coords") or [])]
        bb = rec.get("bbox") or (_coords_bbox(pts_list) if pts_list else None)
        fev = {
            "frame": fi_r,
            "bbox": list(bb) if bb is not None else None,
            "coords": pts_list,
            "layer": rec.get("layer"),
        }
        if "_vis_coords" in rec:
            fev["visible_coords"] = list(rec.pop("_vis_coords"))
        if "_occ_coords" in rec:
            fev["occluded_coords"] = list(rec.pop("_occ_coords"))
        if rec.get("code") == "unexpected-alpha-hole":
            fev["composite_visibility_status"] = (rec.get("evidence") or {}).get("composite_visibility_status")
        if src_key is not None:
            rec["_source_cache_key"] = src_key
        per_frame_raw.append((fi_r, rec, fev))

    # -----------------------------------------------------------------------
    # Frame-by-Frame Adaptive Exhaustive Evaluation (0..N-1)
    # -----------------------------------------------------------------------
    for fi in eval_frames:
        comp_fi = np.asarray(composite_frames[fi], dtype=np.uint8)

        # Resolve per-frame detail rasters & detail-derived exemption masks
        world_details_fi: Dict[str, np.ndarray] = {}
        for did, flist in world_details_all.items():
            world_details_fi[did] = _get_f(flist, fi)

        detail_orph_fi_by_layer: Dict[str, np.ndarray] = {}
        disc_ex_fi_by_layer: Dict[str, np.ndarray] = {}
        appear_pal_fi_by_layer: Dict[str, np.ndarray] = {}
        appear_alpha_fi_by_layer: Dict[str, np.ndarray] = {}
        allow_holes_regions_by_layer: Dict[str, List[Dict[str, Any]]] = {}
        dither_alpha_from_children: Dict[str, bool] = {}

        # Promoted layers whose own connectivity_policy == "allow_animated_fragments" add their own world_details_fi[rid]
        for m in meta_list:
            lid_m = str(m["id"])
            if m.get("kind") == "promoted_detail" and m.get("connectivity_policy") == "allow_animated_fragments":
                if detail_eff_dynamic.get(lid_m, False) and lid_m in world_details_fi:
                    dop_p = world_details_fi[lid_m][..., 3] > 0
                    if dop_p.any():
                        disc_ex_fi_by_layer.setdefault(lid_m, np.zeros((h, w), dtype=bool))
                        disc_ex_fi_by_layer[lid_m] |= dop_p

        # Route detail masks to detail_nearest_root[did]
        for did, dd in sorted(detail_spec_by_id.items()):
            tgt_lid = detail_nearest_root.get(did, detail_owner_layer.get(did, ""))
            is_promoted = bool(dd.get("promote_to_layer", False))

            # Track active non-promoted dither_alpha contributions (independently of detail_telemetry)
            if not is_promoted:
                d_ops = dd.get("operators") or []
                d_has_da = bool((dd.get("dither") or {}).get("dither_alpha")) or any(
                    o.get("kind") == "dither_pulse" and bool(o.get("dither_alpha", False)) for o in d_ops
                )
                if d_has_da and _detail_static_chain_active(did):
                    cops_d = detail_cops_map.get(did)
                    cop_ok = True if (cops_d is None or fi >= len(cops_d) or int(cops_d[fi]) > 0) else False
                    if cop_ok:
                        dither_alpha_from_children[tgt_lid] = True

            d_op = (world_details_fi[did][..., 3] > 0) if did in world_details_fi else None
            if d_op is not None and d_op.any():
                # 1. orphan-only mask (NEVER feeds layer_disc_ex!)
                if dd.get("colors") or dd.get("scale") == "micro":
                    om = detail_orph_fi_by_layer.setdefault(tgt_lid, np.zeros((h, w), dtype=bool))
                    om |= d_op
                # 2. explicit-only connectivity_policy exemptions
                eff_cpol = detail_eff_cpol.get(did)
                if eff_cpol == "scatter" or (eff_cpol == "allow_animated_fragments" and detail_eff_dynamic.get(did, False)):
                    dm = disc_ex_fi_by_layer.setdefault(tgt_lid, np.zeros((h, w), dtype=bool))
                    dm |= d_op
                # 3. appearance/alpha modulation on PARENT layer (not when detail is its own promoted root!)
                if not is_promoted:
                    if detail_parent_mod_color.get(did, False):
                        am = appear_pal_fi_by_layer.setdefault(tgt_lid, np.zeros((h, w), dtype=bool))
                        am |= d_op
                    if detail_parent_mod_alpha.get(did, False):
                        aa = appear_alpha_fi_by_layer.setdefault(tgt_lid, np.zeros((h, w), dtype=bool))
                        aa |= d_op

            # 4. Semantic allow_holes regions on tgt_lid (exact decl_mask vs B_8(tc) ownership!)
            if dd.get("allow_holes") is not None:
                is_cf = bool(dd.get("colors"))
                has_dm = (dd.get("mask") is not None) and (not is_cf)
                if has_dm:
                    if did in world_detail_envelopes:
                        decl_m_fi = _get_f(world_detail_envelopes[did], fi)
                    else:
                        own_lid_m = detail_owner_layer.get(did, tgt_lid)
                        own_meta = meta_by_id.get(own_lid_m) or meta_by_id.get(tgt_lid) or {}
                        lsize_t = own_meta.get("local_size") or [w, h]
                        lw_t, lh_t = max(1, int(lsize_t[0])), max(1, int(lsize_t[1]))
                        lox_t, loy_t = (int(v) for v in (own_meta.get("offset") or [0, 0]))
                        raw_dm = build_mask_from_spec(dd["mask"], lw_t, lh_t, base_dir=base_dir) > 0
                        decl_m_fi = np.zeros((h, w), dtype=bool)
                        sx0_m, sy0_m = max(0, -lox_t), max(0, -loy_t)
                        dx0_m, dy0_m = max(0, lox_t), max(0, loy_t)
                        cw_m = min(lw_t - sx0_m, w - dx0_m)
                        ch_m = min(lh_t - sy0_m, h - dy0_m)
                        if cw_m > 0 and ch_m > 0:
                            decl_m_fi[dy0_m : dy0_m + ch_m, dx0_m : dx0_m + cw_m] = raw_dm[sy0_m : sy0_m + ch_m, sx0_m : sx0_m + cw_m]
                else:
                    decl_m_fi = None
                op_foot_fi = d_op
                allow_holes_regions_by_layer.setdefault(tgt_lid, []).append({
                    "entity_kind": "detail",
                    "owner_id": did,
                    "parent_id": str(dd.get("parent_id") or detail_owner_layer.get(did, "")),
                    "is_colors_filtered": is_cf,
                    "has_decl_mask": has_dm,
                    "decl_mask": decl_m_fi,
                    "decl_mask_hash": _array_digest(decl_m_fi) if decl_m_fi is not None else None,
                    "op_footprint": op_foot_fi,
                    "op_footprint_hash": _array_digest(op_foot_fi) if op_foot_fi is not None else None,
                    "allow_holes": bool(dd["allow_holes"]),
                })

        # Add whole-layer / promoted pixel_pulse(mode="brightness") masks
        for lid_b, b_flist in bright_masks_map.items():
            bm_fi = _get_f(b_flist, fi)
            if bm_fi.any():
                am = appear_pal_fi_by_layer.setdefault(lid_b, np.zeros((h, w), dtype=bool))
                am |= bm_fi

        # Semantic components: warp moving masks & register frame exemptions + allow_holes regions + Phase 2 masks
        comp_masks_fi: Dict[str, np.ndarray] = {}
        for cid, sc in sorted(comp_by_id.items()):
            lid_sc = sc.get("layer_id")
            did_sc = sc.get("detail_id")
            if lid_sc and lid_sc not in known_layer_ids:
                continue
            if did_sc and did_sc not in known_detail_ids:
                continue
            comp_tgt_lid = detail_nearest_root[did_sc] if (did_sc and did_sc in detail_nearest_root) else (lid_sc or "")

            warped_sc_mask: Optional[np.ndarray] = sc_static_masks.get(cid)
            if warped_sc_mask is not None and did_sc and did_sc in detail_warp_ctx:
                warped_sc_mask = _warp_mask_through_detail_chain(
                    warped_sc_mask,
                    warp_ctx=detail_warp_ctx[did_sc],
                    fi=fi,
                    canvas_w=w,
                    canvas_h=h,
                )

            base_op_fi: Optional[np.ndarray] = None
            if did_sc and did_sc in world_details_fi:
                base_op_fi = world_details_fi[did_sc][..., 3] > 0
            elif lid_sc and layer_frames and lid_sc in layer_frames and layer_frames[lid_sc]:
                base_op_fi = np.asarray(_get_f(layer_frames[lid_sc], fi), dtype=np.uint8)[..., 3] > 0

            if warped_sc_mask is not None:
                cmask_fi = (warped_sc_mask & base_op_fi) if base_op_fi is not None else warped_sc_mask
                comp_masks_fi[cid] = cmask_fi
                if base_op_fi is not None and (not cmask_fi.any()):
                    _record_raw(fi, _make_scene_diagnostic(
                        code="component-mask-empty",
                        tier="tier3_heuristics",
                        level="warn",
                        qa_stage="QA-1",
                        enforcement_class="detect",
                        disposition="suspected_defect",
                        severity="medium",
                        confidence="high",
                        category="structural_integrity",
                        layer=lid_sc,
                        component=cid,
                        bbox=_mask_bbox(warped_sc_mask),
                        detection_method="component_mask_opacity_intersection",
                        evidence={"mask_px": int(warped_sc_mask.sum()), "opaque_overlap_px": 0},
                        message=f"semantic component {cid!r} mask on layer {lid_sc!r} covers 0 opaque pixels.",
                        recommended_action="Verify component mask coordinates or check whether artwork shifted outside the declared region.",
                    ))
            elif base_op_fi is not None:
                comp_masks_fi[cid] = base_op_fi

            # Explicit connectivity_policy exemption for semantic_component
            sc_pol = sc.get("connectivity_policy")
            if sc_pol is None and sc.get("allow_disconnected") is True:
                sc_pol = "scatter"
            sc_exempt_here = False
            if sc_pol == "scatter":
                sc_exempt_here = True
            elif sc_pol == "allow_animated_fragments" and did_sc and detail_eff_dynamic.get(did_sc, False):
                sc_exempt_here = True
            if sc_exempt_here and comp_tgt_lid:
                dt_m = disc_ex_fi_by_layer.setdefault(comp_tgt_lid, np.zeros((h, w), dtype=bool))
                if cid in comp_masks_fi:
                    dt_m |= comp_masks_fi[cid]
                elif warped_sc_mask is not None:
                    dt_m |= warped_sc_mask
                elif not sc.get("mask") and not did_sc:
                    dt_m[:, :] = True

            # Explicit allow_holes scope registration for semantic_component
            if sc.get("allow_holes") is not None and comp_tgt_lid:
                if warped_sc_mask is not None:
                    decl_sc = warped_sc_mask
                    if did_sc and did_sc in world_detail_envelopes:
                        decl_sc = decl_sc & _get_f(world_detail_envelopes[did_sc], fi)
                    allow_holes_regions_by_layer.setdefault(comp_tgt_lid, []).append({
                        "entity_kind": "semantic_component",
                        "owner_id": cid,
                        "parent_id": comp_tgt_lid,
                        "is_colors_filtered": False,
                        "has_decl_mask": True,
                        "decl_mask": decl_sc,
                        "decl_mask_hash": _array_digest(decl_sc),
                        "op_footprint": None,
                        "op_footprint_hash": None,
                        "allow_holes": bool(sc["allow_holes"]),
                    })
                elif did_sc:
                    allow_holes_regions_by_layer.setdefault(comp_tgt_lid, []).append({
                        "entity_kind": "semantic_component",
                        "owner_id": cid,
                        "parent_id": comp_tgt_lid,
                        "is_colors_filtered": False,
                        "has_decl_mask": False,
                        "decl_mask": None,
                        "decl_mask_hash": None,
                        "op_footprint": base_op_fi,
                        "op_footprint_hash": _array_digest(base_op_fi) if base_op_fi is not None else None,
                        "allow_holes": bool(sc["allow_holes"]),
                    })

        # Build compositor stack list for Frame `fi`
        visible_stack_fi: List[Dict[str, Any]] = []
        active_stack_fi: List[Dict[str, Any]] = []
        discrete_layer_frames_fi: Dict[str, np.ndarray] = {}
        layer_hole_results_fi: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        dither_forbidden_map: Dict[str, bool] = {}
        ordered_dither_active_map: Dict[str, bool] = {}

        if layer_frames:
            for meta in meta_list:
                lid = str(meta["id"])
                kind = str(meta.get("kind", "image"))
                if not bool(meta.get("visible", True)) or lid not in layer_frames or not layer_frames[lid]:
                    continue
                arr = np.asarray(_get_f(layer_frames[lid], fi), dtype=np.uint8)
                base_op = int(meta.get("opacity", 255))
                cops = meta.get("cel_opacities") or [255] * total_n_frames
                cel_op_fi = int(_get_f(cops, fi))
                eff_op_fi = _mul_un8_scalar(base_op, cel_op_fi)
                bm = str(meta.get("blend_mode", "normal"))

                entry_st = {
                    "id": lid,
                    "meta": meta,
                    "kind": kind,
                    "stack_idx": len(visible_stack_fi),
                    "arr": arr,
                    "blend_mode": bm,
                    "base_opacity": base_op,
                    "cel_opacity": cel_op_fi,
                    "eff_opacity": eff_op_fi,
                    "dither": meta.get("dither"),
                    "allow_hard_overlay_edges": bool(meta.get("allow_hard_overlay_edges", False)),
                }
                visible_stack_fi.append(entry_st)
                if eff_op_fi > 0:
                    entry_act = dict(entry_st)
                    entry_act["stack_idx"] = len(active_stack_fi)
                    active_stack_fi.append(entry_act)

                if kind not in _DISCRETE_SCENE_KINDS:
                    continue
                discrete_layer_frames_fi[lid] = arr
                op = arr[..., 3] > 0
                n_op = int(op.sum())
                if n_op == 0:
                    continue

                is_layer_raster_normal_full = (bm == "normal" and base_op == 255)
                ops_raw = list(meta.get("operators_raw") or [])
                ops_set = set(meta.get("operators") or [])
                role_s = str(meta.get("semantic_role") or vp_layer_roles.get(lid, "")).lower()

                layer_mats = layer_assigned_mats.get(lid, set())
                tex_mats = layer_mats | layer_sub_mats.get(lid, set())
                mat_dither_allowed: Optional[bool] = None
                mat_rep_allowed = False
                for mid in tex_mats:
                    tc_cfg = (mat_defs.get(mid) or {}).get("texture_conventions")
                    if isinstance(tc_cfg, dict):
                        if tc_cfg.get("dither_allowed") is True:
                            mat_dither_allowed = True
                        elif tc_cfg.get("dither_allowed") is False and mat_dither_allowed is None:
                            mat_dither_allowed = False
                        if tc_cfg.get("allow_repetition") is True:
                            mat_rep_allowed = True
                has_dither_cfg_or_op = (
                    meta.get("dither") is not None
                    or "dither_pulse" in ops_set
                    or lid in vp_dither_layers
                )
                dither_forbidden = (lid in vp_no_dither_layers) or (mat_dither_allowed is False)
                dither_exempt = (not dither_forbidden) and (has_dither_cfg_or_op or (mat_dither_allowed is True))
                ordered_dither_active = (vp_dither_policy == "ordered") and (not dither_forbidden)
                dither_forbidden_map[lid] = dither_forbidden
                ordered_dither_active_map[lid] = ordered_dither_active

                # Domain 2a & 2b: Exact Alpha Holes + Disconnected Clusters (evaluated independently of layer_qa_cache!)
                arr_alpha_digest = _array_digest(arr[..., 3])
                prov_list_l = dither_prov_map.get(lid)
                mask_list_l = dither_masks_map.get(lid)
                prov_fi = _get_f(prov_list_l, fi) if prov_list_l else None
                dmask_fi = _get_f(mask_list_l, fi) if mask_list_l else None
                layer_own_dither_alpha = bool((meta.get("dither") or {}).get("dither_alpha")) or any(
                    o.get("kind") == "dither_pulse" and bool(o.get("dither_alpha", False)) for o in ops_raw
                )
                dither_alpha_declared = (
                    layer_own_dither_alpha
                    or bool(dither_alpha_from_children.get(lid, False))
                    or bool(prov_fi and prov_fi.get("dither_alpha_declared", False))
                )
                dither_prov_valid = (
                    prov_fi is not None
                    and prov_fi.get("valid") is True
                    and prov_fi.get("final_alpha_digest") == arr_alpha_digest
                    and dmask_fi is not None
                    and dmask_fi.shape == (h, w)
                )
                if dither_alpha_declared and (not dither_prov_valid):
                    if prov_fi is not None and prov_fi.get("valid") is False:
                        prov_reason = str(prov_fi.get("reason") or "invalid_dither_alpha_provenance")
                    elif prov_fi is not None and prov_fi.get("final_alpha_digest") != arr_alpha_digest:
                        prov_reason = "raster_alpha_mismatch_post_render"
                    else:
                        prov_reason = "missing_dither_alpha_telemetry"
                    effective_dither_ex_mask = np.zeros((h, w), dtype=bool)
                    ukey = (lid, prov_reason)
                    dither_unavail_seen.add(ukey)
                    dither_unavail_frames.setdefault(ukey, []).append(fi)
                elif dither_alpha_declared and dither_prov_valid and dmask_fi is not None:
                    prov_reason = None
                    effective_dither_ex_mask = dmask_fi
                else:
                    prov_reason = None
                    effective_dither_ex_mask = np.zeros((h, w), dtype=bool)

                explicit_allowed_holes = holes_global | holes_by_layer.get(lid, np.zeros((h, w), dtype=bool))
                regions_l_fi = allow_holes_regions_by_layer.get(lid, [])
                hole_key, hole_res, hole_hit = _evaluate_layer_holes_and_classify(
                    lid=lid,
                    kind=kind,
                    h=h,
                    w=w,
                    op=op,
                    arr_alpha_digest=arr_alpha_digest,
                    bm=bm,
                    base_op=base_op,
                    layer_allow_holes=meta.get("allow_holes"),
                    explicit_allowed_holes=explicit_allowed_holes,
                    allow_holes_regions_fi=regions_l_fi,
                    dither_alpha_declared=dither_alpha_declared,
                    dither_prov_valid=dither_prov_valid,
                    dither_prov_reason=prov_reason,
                    dither_prov_fi=prov_fi,
                    effective_dither_ex_mask=effective_dither_ex_mask,
                    hole_cache=layer_hole_cache,
                    force_full_scan=_force_full_scan,
                )
                per_layer_stats[lid]["hole_keys"].add(hole_key)
                if hole_hit:
                    per_layer_stats[lid]["hole_cache_hits"] += 1
                else:
                    per_layer_stats[lid]["hole_cache_misses"] += 1
                layer_hole_results_fi[lid] = (hole_key, hole_res)

                op_pad = np.pad(op, 1, constant_values=False)
                nbr_op_cnt = np.zeros((h, w), dtype=np.int8)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dy == 0 and dx == 0:
                            continue
                        nbr_op_cnt += op_pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w].astype(np.int8)
                all8_op = op & (nbr_op_cnt == 8)

                pg_ex_l = pg_cluster_g | pg_cluster_l.get(lid, np.zeros((h, w), dtype=bool))
                detail_orph_ex_l = (
                    detail_orph_g
                    | detail_orph_l.get(lid, np.zeros((h, w), dtype=bool))
                    | detail_orph_fi_by_layer.get(lid, np.zeros((h, w), dtype=bool))
                )
                layer_orph_ex = pg_ex_l | detail_orph_ex_l
                # Isolated from detail_orph_ex! Only explicit pg_cluster + explicit scatter / allow_animated_fragments!
                layer_disc_ex = pg_ex_l | disc_ex_fi_by_layer.get(lid, np.zeros((h, w), dtype=bool))

                island_key, island_res, island_hit = _evaluate_layer_islands_cached(
                    lid=lid,
                    kind=kind,
                    h=h,
                    w=w,
                    op=op,
                    all8_op=all8_op,
                    disc_ex=layer_disc_ex,
                    connectivity_policy=meta.get("connectivity_policy"),
                    allow_disconnected=meta.get("allow_disconnected"),
                    island_cache=layer_island_cache,
                    force_full_scan=_force_full_scan,
                )
                per_layer_stats[lid]["island_keys"].add(island_key)
                if island_hit:
                    per_layer_stats[lid]["island_cache_hits"] += 1
                else:
                    per_layer_stats[lid]["island_cache_misses"] += 1
                if island_res["tiny_islands"]:
                    tiny_islands = island_res["tiny_islands"]
                    all_tpts = [pt for c in tiny_islands for pt in c]
                    _record_raw(
                        fi,
                        _make_scene_diagnostic(
                            code="disconnected-cluster",
                            tier="tier3_heuristics",
                            level="warn",
                            qa_stage="QA-2",
                            enforcement_class="detect",
                            disposition="suspected_defect",
                            severity="medium",
                            confidence="medium",
                            category="pixel_connectivity",
                            layer=lid,
                            coords=all_tpts,
                            detection_method="8conn_small_island_scan",
                            evidence={"island_count": len(tiny_islands), "island_sizes": [len(c) for c in tiny_islands], "main_components": island_res["big_cnt"]},
                            message=(
                                f"layer {lid!r}: {len(tiny_islands)} disconnected 1-3px opaque fragment(s) "
                                f"beside {island_res['big_cnt']} main mass(es) (first at {tiny_islands[0][0]})."
                            ),
                            recommended_action="Verify whether fragments are intentional accents/foliage tips (declare in intentional_clusters or explicit connectivity_policy) or stray floating pixels.",
                        ),
                        full_pts=all_tpts,
                        src_key=island_key,
                    )

                # Domain 1 (`layer_qa_cache`) covering QA-2a/c, QA-3, QA-4, QA-5
                layer_mat_ex = mat_ex_global | mat_ex_by_layer.get(lid, np.zeros((h, w), dtype=bool))
                appear_pal_ex = appear_pal_fi_by_layer.get(lid, np.zeros((h, w), dtype=bool))
                appear_alpha_ex = appear_alpha_fi_by_layer.get(lid, np.zeros((h, w), dtype=bool))
                if (meta.get("dither") or {}).get("dither_alpha") or any(o.get("kind") == "dither_pulse" and bool(o.get("dither_alpha", False)) for o in ops_raw):
                    # Partial alpha caused by dither_alpha on layer
                    appear_alpha_ex = appear_alpha_ex | ((arr[..., 3] > 0) & (arr[..., 3] < 255))
                if not is_layer_raster_normal_full:
                    appear_alpha_ex = appear_alpha_ex | ((arr[..., 3] > 0) & (arr[..., 3] < 255))
                appear_dither_ex = np.zeros((h, w), dtype=bool)
                for did_d, dm_d in detail_spec_by_id.items():
                    if detail_nearest_root.get(did_d) == lid and detail_alters_dither_only.get(did_d, False) and did_d in world_details_fi:
                        appear_dither_ex |= (world_details_fi[did_d][..., 3] > 0)

                mat_ex_eff = layer_mat_ex | appear_pal_ex
                layer_comp_ids = sorted(cid for cid, sc in comp_by_id.items() if sc.get("layer_id") == lid)
                scoped_sec = [
                    s for s in secondary_sources
                    if lid in (s.get("affects_layers") or []) or bool(set(layer_comp_ids) & set(s.get("affects_components") or []))
                ]
                unscoped_sec = [s for s in secondary_sources if not s.get("affects_layers") and not s.get("affects_components")]

                mat_strict_map = {mid: bool((mat_defs.get(mid) or {}).get("strict_palette", False)) for mid in sorted(tex_mats | set(mat_defs.keys()))}
                mat_tex_conv = {mid: (mat_defs.get(mid) or {}).get("texture_conventions") for mid in sorted(tex_mats)}
                mat_light_flags = {mid: (mat_defs.get(mid) or {}).get("surface_class") for mid in sorted(layer_mats)}
                strict_here = bool(
                    spec.get("color_mode") == "indexed"
                    or vp_strict_palette
                    or meta.get("strict_palette") is True
                )
                lqa_key = _cache_digest(
                    "layer_qa",
                    {
                        "detector_version": SCENE_QA_DETECTOR_VERSION,
                        "layer_id": lid,
                        "kind": kind,
                        "canvas_shape": [h, w],
                        "offset": list(meta.get("offset") or [0, 0]),
                        "blend_mode": bm,
                        "base_opacity": base_op,
                        "dither_cfg": meta.get("dither"),
                        "mask_feathered": bool(meta.get("mask_feathered")),
                        "operators_raw": ops_raw,
                        "raster_hash": _array_digest(arr),
                        "semantic_role": role_s,
                        "palette_cfg": {
                            "scene_pal_digest": scene_pal_digest,
                            "strict_here": strict_here,
                            "color_mode": spec.get("color_mode"),
                        },
                        "materials_cfg": {
                            "assigned_mats": sorted(layer_mats),
                            "sub_mats": sorted(layer_sub_mats.get(lid, set())),
                            "global_mat_rgbs_digest": global_mat_rgbs_digest,
                            "emissive_rgbs_digest": emissive_rgbs_digest,
                            "mat_strict_map": mat_strict_map,
                            "mat_tex_conventions": mat_tex_conv,
                            "mat_light_flags": mat_light_flags,
                        },
                        "exempt_hashes": {
                            "mat_ex": _array_digest(layer_mat_ex),
                            "layer_orph_ex": _array_digest(layer_orph_ex),
                            "appear_palette_ex": _array_digest(appear_pal_ex),
                            "appear_alpha_ex": _array_digest(appear_alpha_ex),
                            "appear_dither_ex": _array_digest(appear_dither_ex),
                        },
                        "rule_cfg": {
                            "outline_mode": vp_outline_mode,
                            "dither_policy": vp_dither_policy,
                            "in_dither_layers": lid in vp_dither_layers,
                            "in_no_dither_layers": lid in vp_no_dither_layers,
                            "form_mode": vp_form_mode,
                            "minimal_style": vp_minimal,
                            "primary_light_cfg": [primary_light_dir, primary_light_vec, primary_light_pos],
                            "layer_comp_ids": layer_comp_ids,
                            "scoped_secondary_sources_cfg": scoped_sec,
                            "unscoped_secondary_sources_cfg": unscoped_sec,
                        },
                    },
                )
                per_layer_stats[lid]["qa_keys"].add(lqa_key)

                if lqa_key in layer_qa_cache:
                    per_layer_stats[lid]["cache_hits"] += 1
                    cached_f, cached_m = layer_qa_cache[lqa_key]
                    if fi == eval_frames[0]:
                        static_layer_metrics_f0[lid] = dict(cached_m)
                    for cf in cached_f:
                        _record_raw(fi, copy.deepcopy(cf), src_key=lqa_key)
                    continue

                per_layer_stats[lid]["cache_misses"] += 1
                packed = _pack_rgb_u32(arr)
                orph_mask = _orphan_mask_8conn(packed)
                c00, c01, c10, c11 = packed[:-1, :-1], packed[:-1, 1:], packed[1:, :-1], packed[1:, 1:]
                chk_grid = (c00 >= 0) & (c01 >= 0) & (c00 == c11) & (c01 == c10) & (c00 != c01)
                chk_cnt = int(chk_grid.sum())

                l_metrics_fi = {
                    "kind": kind,
                    "opaque_px": n_op,
                    "orphans_8": int(orph_mask.sum()),
                    "interior_orphans_8": int((orph_mask & all8_op).sum()),
                    "checker_2x2": chk_cnt,
                }
                if fi == eval_frames[0]:
                    static_layer_metrics_f0[lid] = dict(l_metrics_fi)

                lqa_findings: List[Dict[str, Any]] = []
                # Continuous whole-layer color modulation exemption (discrete remaps & explicit-palette dither are NOT exempt!)
                has_whole_cont_appear = any(_op_alters_continuous_palette(o) for o in ops_raw if o.get("kind") != "pixel_pulse") or (
                    meta.get("dither") is not None and not (meta.get("dither") or {}).get("palette")
                )

                # QA-2a: Palette Integrity
                if scene_pal_rgb is not None and is_layer_raster_normal_full and (not has_whole_cont_appear):
                    opaque_255 = (arr[..., 3] == 255) & (~appear_pal_ex)
                    if opaque_255.any():
                        pal_arr = np.fromiter(scene_pal_rgb, dtype=np.int32)
                        off_mask = opaque_255 & (~np.isin(packed, pal_arr))
                        if off_mask.any():
                            oys, oxs = np.nonzero(off_mask)
                            bad_pts = [(int(x), int(y)) for y, x in zip(oys.tolist(), oxs.tolist())]
                            bad_hexes = sorted({_unpack_rgb_hex(int(v)) for v in np.unique(packed[off_mask]).tolist()})[:8]
                            rec_p = _make_scene_diagnostic(
                                code="scene-palette-violation" if strict_here else "scene-palette-drift",
                                tier="tier2_contracts" if strict_here else "tier3_heuristics",
                                level="fail" if strict_here else "warn",
                                qa_stage="QA-2",
                                enforcement_class="enforce" if strict_here else "detect",
                                disposition="confirmed_violation" if strict_here else "suspected_defect",
                                severity="high" if strict_here else "medium",
                                confidence="high",
                                category="palette_integrity",
                                layer=lid,
                                coords=bad_pts,
                                detection_method="exact_rgb_palette_membership",
                                evidence={"off_palette_px": len(bad_pts), "offending_colors": bad_hexes},
                                message=(
                                    f"layer {lid!r}: {len(bad_pts)} opaque pixel(s) "
                                    + ("outside declared strict scene palette " if strict_here else "drift outside scene.palette ")
                                    + f"({', '.join(bad_hexes[:4])})."
                                ),
                                recommended_action=(
                                    "Remap off-palette pixels onto the declared scene palette or expand the palette explicitly."
                                    if strict_here
                                    else "Inspect whether off-palette colors are intentional RGBA grading or accidental quantization drift."
                                ),
                            )
                            rec_p["_full_coords"] = bad_pts
                            lqa_findings.append(rec_p)

                # Partial Alpha Integrity
                has_whole_alpha_op = "opacity_pulse" in ops_set or bool((meta.get("dither") or {}).get("dither_alpha")) or any(
                    o.get("kind") == "dither_pulse" and bool(o.get("dither_alpha", False)) for o in ops_raw
                )
                if (
                    kind in ("pgrid", "image", "sprite", "promoted_detail")
                    and is_layer_raster_normal_full
                    and (not bool(meta.get("mask_feathered")))
                    and (not has_whole_alpha_op)
                ):
                    part_a = (arr[..., 3] > 0) & (arr[..., 3] < 255) & (~appear_alpha_ex)
                    if part_a.any():
                        pys, pxs = np.nonzero(part_a)
                        ppts = [(int(x), int(y)) for y, x in zip(pys.tolist(), pxs.tolist())]
                        rec_pa = _make_scene_diagnostic(
                            code="unexpected-partial-alpha",
                            tier="tier3_heuristics",
                            level="warn",
                            qa_stage="QA-2",
                            enforcement_class="detect",
                            disposition="suspected_defect",
                            severity="medium",
                            confidence="high",
                            category="pixel_connectivity",
                            layer=lid,
                            coords=ppts,
                            detection_method="crisp_layer_alpha_scan",
                            evidence={"partial_alpha_px": len(ppts), "alpha_min": int(arr[..., 3][part_a].min()), "alpha_max": int(arr[..., 3][part_a].max())},
                            message=f"layer {lid!r}: {len(ppts)} semi-transparent pixel(s) (alpha 1..254) on crisp pixel-art layer.",
                            recommended_action="Confirm whether soft alpha is intended; otherwise snap layer edges to crisp 0/255 alpha.",
                        )
                        rec_pa["_full_coords"] = ppts
                        lqa_findings.append(rec_pa)

                # Broken single-color outer contour check
                if vp_outline_mode == "single_color" and kind in ("pgrid", "image", "sprite") and n_op >= 24:
                    ext_adj = op & (
                        (~op_pad[:-2, 1:-1]) | (~op_pad[2:, 1:-1]) | (~op_pad[1:-1, :-2]) | (~op_pad[1:-1, 2:])
                    )
                    if ext_adj.any():
                        border_vals, border_cnts = np.unique(packed[ext_adj], return_counts=True)
                        dom_idx = int(np.argmax(border_cnts))
                        dom_col = int(border_vals[dom_idx])
                        dom_share = float(border_cnts[dom_idx]) / float(ext_adj.sum())
                        if dom_share >= 0.70 and int(border_cnts[dom_idx]) >= 12:
                            is_out = packed == dom_col
                            out_pad = np.pad(is_out, 1, constant_values=False)
                            flanked_h = out_pad[1:-1, :-2] & out_pad[1:-1, 2:]
                            flanked_v = out_pad[:-2, 1:-1] & out_pad[2:, 1:-1]
                            gap_mask = ext_adj & (~is_out) & (flanked_h | flanked_v) & (~layer_orph_ex)
                            if gap_mask.any():
                                gys, gxs = np.nonzero(gap_mask)
                                gpts = [(int(x), int(y)) for y, x in zip(gys.tolist(), gxs.tolist())]
                                rec_bc = _make_scene_diagnostic(
                                    code="broken-contour",
                                    tier="tier3_heuristics",
                                    level="warn",
                                    qa_stage="QA-2",
                                    enforcement_class="detect",
                                    disposition="suspected_defect",
                                    severity="medium",
                                    confidence="medium",
                                    category="pixel_connectivity",
                                    layer=lid,
                                    coords=gpts,
                                    detection_method="single_color_outline_continuity",
                                    evidence={"outline_color": _unpack_rgb_hex(dom_col), "outline_coverage": round(dom_share, 3), "gap_px": len(gpts)},
                                    message=f"layer {lid!r}: {len(gpts)} 1px gap(s) in single-color outline {_unpack_rgb_hex(dom_col)} (first at {gpts[0]}).",
                                    recommended_action="Close accidental contour breaks or switch outline_mode to 'selective' if open highlights are intentional.",
                                )
                                rec_bc["_full_coords"] = gpts
                                lqa_findings.append(rec_bc)

                # QA-2c: Material-color & contamination on layer
                layer_allowed_rgb: Optional[Set[int]] = None
                if layer_mats:
                    allowed_union: Set[int] = set()
                    for mid in layer_mats | layer_sub_mats.get(lid, set()):
                        allowed_union.update(mat_rgbs.get(mid, set()))
                    if allowed_union:
                        layer_allowed_rgb = allowed_union

                if layer_mats and is_layer_raster_normal_full and (not has_whole_cont_appear):
                    for mf in _eval_region_material_and_contamination(
                        arr=arr,
                        packed=packed,
                        region_mask=op,
                        assigned_mats=layer_mats,
                        allowed_mats_for_union=layer_mats | layer_sub_mats.get(lid, set()),
                        mat_rgbs=mat_rgbs,
                        mat_defs=mat_defs,
                        mat_exempt_mask=mat_ex_eff,
                        layer_id=lid,
                        component_id=None,
                        entity_label=f"layer {lid!r}",
                    ):
                        lqa_findings.append(mf)

                # Orphan Color Pixel detection (exact R=1 delta rescan)
                if (
                    kind in ("pgrid", "image", "sprite", "promoted_detail")
                    and is_layer_raster_normal_full
                    and (not dither_exempt)
                    and (not ordered_dither_active)
                    and role_s not in ("sky", "vfx")
                ):
                    cand_orph = orph_mask & (nbr_op_cnt >= 3) & (~layer_orph_ex) & (~appear_pal_ex)
                    orph_cfg_sig = _cache_digest(
                        "orph_cfg",
                        {
                            "allowed": sorted(layer_allowed_rgb) if layer_allowed_rgb is not None else None,
                            "global_mats": global_mat_rgbs_digest,
                        },
                    )
                    orph_f, new_orph_st, used_d_orph = _evaluate_orphan_pixels_delta_or_full(
                        lid=lid,
                        h=h,
                        w=w,
                        arr=arr,
                        op=op,
                        packed=packed,
                        orph_mask=orph_mask,
                        all8_op=all8_op,
                        nbr_op_cnt=nbr_op_cnt,
                        cand_orph=cand_orph,
                        layer_orph_ex=layer_orph_ex,
                        appear_pal_ex=appear_pal_ex,
                        layer_allowed_rgb=layer_allowed_rgb,
                        rgb_to_mats=rgb_to_mats,
                        cfg_sig=orph_cfg_sig,
                        prev_state=prev_orph_state.get(lid),
                        force_full_scan=_force_full_scan,
                    )
                    prev_orph_state[lid] = new_orph_st
                    if used_d_orph:
                        per_layer_stats[lid]["delta_rescans"] += 1
                    else:
                        per_layer_stats[lid]["full_scans"] += 1
                    if orph_f is not None:
                        lqa_findings.append(orph_f)
                else:
                    per_layer_stats[lid]["full_scans"] += 1

                # QA-3: Checkerboard & Periodic Repetition
                chk_dither_exempt = dither_exempt or has_dither_cfg_or_op
                if kind in ("pgrid", "image", "sprite", "promoted_detail") and is_layer_raster_normal_full and (dither_forbidden or (not chk_dither_exempt)) and chk_cnt > 0:
                    chk_grid_eff = chk_grid
                    if appear_dither_ex.any():
                        ad_tile = appear_dither_ex[:-1, :-1] & appear_dither_ex[:-1, 1:] & appear_dither_ex[1:, :-1] & appear_dither_ex[1:, 1:]
                        chk_grid_eff = chk_grid & (~ad_tile)
                    eff_chk_cnt = int(chk_grid_eff.sum())
                    trigger_chk = False
                    chk_disp = "suspected_defect"
                    chk_reason = ""
                    if dither_forbidden and eff_chk_cnt >= 12:
                        trigger_chk = True
                        chk_reason = "no_dither_layers / material forbids dithering"
                    elif vp_dither_policy == "none" and eff_chk_cnt >= max(16, int(n_op * 0.08)):
                        trigger_chk = True
                        chk_reason = "dither_policy='none'"
                    elif vp_dither_policy == "selective":
                        chk_comps = connected_components_mask(chk_grid_eff, 8)
                        biggest_2d = 0
                        for cc in chk_comps:
                            cbb = _coords_bbox(cc)
                            if cbb and (cbb[2] + 1) >= 4 and (cbb[3] + 1) >= 4:
                                biggest_2d = max(biggest_2d, len(cc))
                        if biggest_2d >= 32 and (biggest_2d >= 128 or (biggest_2d / float(max(1, n_op))) >= 0.12):
                            trigger_chk = True
                            chk_disp = "review_required"
                            chk_reason = f"large 2D checkerboard patch ({biggest_2d} tiles) under dither_policy='selective'"
                    if trigger_chk:
                        cys, cxs = np.nonzero(chk_grid_eff)
                        cpts = [(int(x), int(y)) for y, x in zip(cys.tolist(), cxs.tolist())]
                        raw_bb = _coords_bbox(cpts)
                        chk_bb = [raw_bb[0], raw_bb[1], raw_bb[2] + 1, raw_bb[3] + 1] if raw_bb else None
                        rec_chk = _make_scene_diagnostic(
                            code="excessive-checkerboard",
                            tier="tier3_heuristics",
                            level="warn",
                            qa_stage="QA-3",
                            enforcement_class="detect",
                            disposition=chk_disp,
                            severity="medium",
                            confidence="high" if dither_forbidden else "medium",
                            category="texture_dithering",
                            layer=lid,
                            coords=cpts,
                            bbox=chk_bb,
                            detection_method="2x2_checkerboard_density",
                            evidence={"checker_2x2_tiles": eff_chk_cnt, "opaque_px": n_op, "ratio": round(eff_chk_cnt / float(n_op), 4), "policy": vp_dither_policy, "reason": chk_reason},
                            message=f"layer {lid!r}: {eff_chk_cnt} 2x2 checkerboard tiles detected ({chk_reason}).",
                            recommended_action="Replace unintended checkerboard fill with form-following pixel clusters, or declare intentional dithering via layer dither / visual_plan.pixel_grammar.dither_layers.",
                        )
                        rec_chk["_full_coords"] = cpts
                        lqa_findings.append(rec_chk)

                if kind in ("pgrid", "image", "sprite") and is_layer_raster_normal_full and (not dither_exempt) and (not ordered_dither_active) and (not mat_rep_allowed) and n_op >= 128:
                    lbb = _mask_bbox(op)
                    n_uniq_cols = int(len(np.unique(packed[op])))
                    if lbb and lbb[2] >= 16 and lbb[3] >= 16 and n_uniq_cols >= 2:
                        h_diff = np.zeros((h, w), dtype=bool)
                        h_diff[:, :-1] |= op[:, :-1] & op[:, 1:] & (packed[:, :-1] != packed[:, 1:])
                        h_diff[:, 1:] |= h_diff[:, :-1]
                        v_diff = np.zeros((h, w), dtype=bool)
                        v_diff[:-1, :] |= op[:-1, :] & op[1:, :] & (packed[:-1, :] != packed[1:, :])
                        v_diff[1:, :] |= v_diff[:-1, :]
                        chk_full = np.zeros((h, w), dtype=bool)
                        chk_full[:-1, :-1] |= chk_grid
                        chk_full[:-1, 1:] |= chk_grid
                        chk_full[1:, :-1] |= chk_grid
                        chk_full[1:, 1:] |= chk_grid
                        tex_edge = all8_op & (h_diff | v_diff) & (~chk_full)
                        tbb = _mask_bbox(tex_edge)
                        if tbb and tbb[2] >= 6 and tbb[3] >= 6 and int(tex_edge.sum()) >= 48:
                            best_match = 0.0
                            best_shift: Optional[Tuple[int, int]] = None
                            best_overlap = 0
                            for dx, dy in ((2, 0), (3, 0), (4, 0), (0, 2), (0, 3), (0, 4), (2, 2), (3, 3), (4, 4)):
                                a_p = packed[: h - dy, : w - dx]
                                b_p = packed[dy:, dx:]
                                a_e = tex_edge[: h - dy, : w - dx]
                                b_e = tex_edge[dy:, dx:]
                                if dx > 0 and dy == 0:
                                    axis_var = h_diff[: h - dy, : w - dx]
                                elif dy > 0 and dx == 0:
                                    axis_var = v_diff[: h - dy, : w - dx]
                                else:
                                    axis_var = h_diff[: h - dy, : w - dx] & v_diff[: h - dy, : w - dx]
                                ov = a_e & b_e & axis_var
                                ov_n = int(ov.sum())
                                if ov_n < 48:
                                    continue
                                ratio = float((a_p[ov] == b_p[ov]).sum()) / float(ov_n)
                                if ratio > best_match:
                                    best_match = ratio
                                    best_shift = (dx, dy)
                                    best_overlap = ov_n
                            if best_shift is not None and best_match >= 0.85:
                                lqa_findings.append(_make_scene_diagnostic(
                                    code="repetitive-texture-pattern",
                                    tier="tier3_heuristics",
                                    level="warn",
                                    qa_stage="QA-3",
                                    enforcement_class="detect",
                                    disposition="review_required",
                                    severity="low",
                                    confidence="medium",
                                    category="texture_dithering",
                                    layer=lid,
                                    bbox=tbb,
                                    detection_method="periodic_shift_self_similarity",
                                    evidence={"period_dx_dy": list(best_shift), "match_ratio": round(best_match, 3), "compared_edge_px": best_overlap},
                                    message=(
                                        f"layer {lid!r}: high periodic texture self-similarity ({best_match:.0%} at shift {best_shift}) "
                                        f"across {best_overlap} interior texture pixel(s)."
                                    ),
                                    recommended_action="Visually review whether the repeating motif is intentional architectural/material structure (set texture_conventions.allow_repetition=true) or mechanical stamp noise.",
                                ))

                # QA-4: Spatial Detail Distribution
                if (
                    kind in ("pgrid", "image", "sprite")
                    and is_layer_raster_normal_full
                    and role_s not in ("sky", "cloud", "atmosphere")
                    and vp_form_mode != "flat_cel"
                    and (not vp_minimal)
                    and (not dither_exempt)
                    and (not ordered_dither_active)
                    and n_op >= 256
                ):
                    cell = 16 if (w >= 128 and h >= 128) else 8
                    cell_densities: Dict[Tuple[int, int], float] = {}
                    for cy in range(0, h - cell + 1, cell):
                        for cx in range(0, w - cell + 1, cell):
                            sub_op = op[cy : cy + cell, cx : cx + cell]
                            if int(sub_op.sum()) < int(0.75 * cell * cell):
                                continue
                            sub_p = packed[cy : cy + cell, cx : cx + cell]
                            eh_v = sub_op[:, :-1] & sub_op[:, 1:]
                            ev_v = sub_op[:-1, :] & sub_op[1:, :]
                            denom = int(eh_v.sum()) + int(ev_v.sum())
                            if denom <= 0:
                                continue
                            diffs = int((eh_v & (sub_p[:, :-1] != sub_p[:, 1:])).sum()) + int((ev_v & (sub_p[:-1, :] != sub_p[1:, :])).sum())
                            cell_densities[(cx // cell, cy // cell)] = diffs / float(denom)

                    if len(cell_densities) >= 6:
                        zero_cells = [k for k, v in cell_densities.items() if v <= 0.01]
                        dense_cells = [k for k, v in cell_densities.items() if v >= 0.35]
                        if len(zero_cells) >= 2 and len(dense_cells) >= 2:
                            max_adj_jump = 0.0
                            for (gx, gy), dv in cell_densities.items():
                                for nx_c, ny_c in ((gx + 1, gy), (gx, gy + 1)):
                                    if (nx_c, ny_c) in cell_densities:
                                        max_adj_jump = max(max_adj_jump, abs(dv - cell_densities[(nx_c, ny_c)]))
                            flat_share = len(zero_cells) / float(len(cell_densities))
                            if max_adj_jump >= 0.35 or flat_share >= 0.25:
                                z_pts = [(gx * cell, gy * cell) for gx, gy in zero_cells]
                                d_pts = [(gx * cell, gy * cell) for gx, gy in dense_cells]
                                z_bb = [min(p[0] for p in z_pts), min(p[1] for p in z_pts), max(p[0] for p in z_pts) - min(p[0] for p in z_pts) + cell, max(p[1] for p in z_pts) - min(p[1] for p in z_pts) + cell]
                                d_bb = [min(p[0] for p in d_pts), min(p[1] for p in d_pts), max(p[0] for p in d_pts) - min(p[0] for p in d_pts) + cell, max(p[1] for p in d_pts) - min(p[1] for p in d_pts) + cell]
                                lqa_findings.append(_make_scene_diagnostic(
                                    code="uneven-detail-distribution",
                                    tier="tier3_heuristics",
                                    level="warn",
                                    qa_stage="QA-4",
                                    enforcement_class="detect",
                                    disposition="review_required",
                                    severity="low",
                                    confidence="low",
                                    category="spatial_coherence",
                                    layer=lid,
                                    bbox=z_bb,
                                    detection_method="regional_edge_density_variance",
                                    evidence={
                                        "cell_px": cell,
                                        "evaluated_cells": len(cell_densities),
                                        "flat_cells": len(zero_cells),
                                        "dense_cells": len(dense_cells),
                                        "max_adjacent_jump": round(max_adj_jump, 3),
                                        "flat_region_bbox": z_bb,
                                        "dense_region_bbox": d_bb,
                                    },
                                    message=(
                                        f"layer {lid!r}: stark detail-density contrast within same plane "
                                        f"({len(zero_cells)} flat vs {len(dense_cells)} dense {cell}x{cell} cells; max adjacent jump={max_adj_jump:.2f})."
                                    ),
                                    recommended_action="Visually confirm whether the low-detail region is intentional negative space or an underdeveloped area needing terrain/form detail.",
                                ))

                # QA-5: Global Lighting Direction Diagnostic (uses scoped & unscoped secondary lights cleanly)
                eff_light_vec = primary_light_vec
                if (
                    (eff_light_vec is not None or primary_light_pos is not None)
                    and kind in ("pgrid", "image", "sprite")
                    and role_s not in _NON_LIGHT_CHECK_ROLES
                    and not any((mat_defs.get(mid) or {}).get("surface_class") in _NON_LIGHT_CHECK_SURFACES for mid in layer_mats)
                ):
                    if not scoped_sec:
                        interior_l = all8_op.copy()
                        if emissive_rgbs:
                            em_arr = np.fromiter(emissive_rgbs, dtype=np.int32)
                            interior_l &= ~np.isin(packed, em_arr)
                        if int(interior_l.sum()) >= 64:
                            ys_l, xs_l = np.nonzero(interior_l)
                            rgb_l = arr[ys_l, xs_l, :3].astype(np.float64)
                            lumas = 0.2126 * rgb_l[:, 0] + 0.7152 * rgb_l[:, 1] + 0.0722 * rgb_l[:, 2]
                            if float(np.std(lumas)) >= 12.0:
                                cx_l, cy_l = float(xs_l.mean()), float(ys_l.mean())
                                if eff_light_vec is None and primary_light_pos is not None:
                                    dxp, dyp = primary_light_pos[0] - cx_l, primary_light_pos[1] - cy_l
                                    magp = float(np.hypot(dxp, dyp))
                                    if magp > 1e-6:
                                        eff_light_vec = (dxp / magp, dyp / magp)
                                if eff_light_vec is not None:
                                    lx, ly = eff_light_vec
                                    proj = (xs_l.astype(np.float64) - cx_l) * lx + (ys_l.astype(np.float64) - cy_l) * ly
                                    q_hi = float(np.percentile(proj, 70))
                                    q_lo = float(np.percentile(proj, 30))
                                    lit_m = proj >= q_hi
                                    shd_m = proj <= q_lo
                                    lit_luma = float(lumas[lit_m].mean()) if lit_m.any() else float(lumas.mean())
                                    shd_luma = float(lumas[shd_m].mean()) if shd_m.any() else float(lumas.mean())
                                    if lit_luma + 28.0 < shd_luma:
                                        shd_cx = float(xs_l[shd_m].mean()) if shd_m.any() else cx_l
                                        shd_cy = float(ys_l[shd_m].mean()) if shd_m.any() else cy_l
                                        ibb = _mask_bbox(interior_l) or [0, 0, w, h]
                                        max_prox = float(max(ibb[2], ibb[3])) * 1.5
                                        explained_by_local = False
                                        for src in unscoped_sec:
                                            pos_s = src.get("position")
                                            if isinstance(pos_s, list) and len(pos_s) == 2:
                                                sx, sy = float(pos_s[0]), float(pos_s[1])
                                                d_shd = float(np.hypot(sx - shd_cx, sy - shd_cy))
                                                d_lit = float(np.hypot(sx - cx_l, sy - cy_l))
                                                if d_shd <= d_lit and d_shd <= max_prox:
                                                    explained_by_local = True
                                                    break
                                            sdir = src.get("direction")
                                            sec_vec: Optional[Tuple[float, float]] = None
                                            if isinstance(sdir, str) and sdir in _LIGHT_DIR_VECTORS:
                                                sec_vec = _LIGHT_DIR_VECTORS[sdir]
                                            elif isinstance(sdir, list) and len(sdir) == 2:
                                                smag = float(np.hypot(float(sdir[0]), float(sdir[1])))
                                                if smag > 0:
                                                    sec_vec = (float(sdir[0]) / smag, float(sdir[1]) / smag)
                                            if sec_vec is not None and (sec_vec[0] * lx + sec_vec[1] * ly) < 0.0:
                                                explained_by_local = True
                                                break
                                        if not explained_by_local:
                                            lqa_findings.append(_make_scene_diagnostic(
                                                code="lighting-direction-mismatch",
                                                tier="tier3_heuristics",
                                                level="warn",
                                                qa_stage="QA-5",
                                                enforcement_class="detect",
                                                disposition="review_required",
                                                severity="medium",
                                                confidence="medium",
                                                category="lighting_integrity",
                                                layer=lid,
                                                bbox=ibb,
                                                detection_method="primary_light_luminance_projection",
                                                evidence={
                                                    "primary_light_dir": primary_light_dir,
                                                    "lit_side_mean_luma": round(lit_luma, 1),
                                                    "shadow_side_mean_luma": round(shd_luma, 1),
                                                },
                                                message=(
                                                    f"layer {lid!r}: volumetric luminance opposes primary light_dir={primary_light_dir!r} "
                                                    f"(lit_side={lit_luma:.1f} vs shadow_side={shd_luma:.1f})."
                                                ),
                                                recommended_action="Re-align highlight/shadow clusters with the scene lighting contract or declare any intentional secondary/emissive light source in palette_light.lighting.sources.",
                                            ))

                layer_qa_cache[lqa_key] = (copy.deepcopy(lqa_findings), l_metrics_fi)
                for lqf in lqa_findings:
                    _record_raw(fi, copy.deepcopy(lqf), src_key=lqa_key)

        # -------------------------------------------------------------------
        # Phase 2: Component, Detail & Attachment QA on Frame `fi` (Domains 4 & 5)
        # -------------------------------------------------------------------
        if visual_plan and comp_by_id:
            foreign_boundary_digest = _cache_digest(
                "foreign_bnds",
                [
                    (ocid, sorted(comp_assigned_mats.get(ocid, set())), _array_digest(om))
                    for ocid, om in sorted(comp_masks_fi.items())
                    if comp_assigned_mats.get(ocid)
                ],
            )
            for cid, sc in sorted(comp_by_id.items()):
                cmats = comp_assigned_mats.get(cid, set())
                lid = sc.get("layer_id")
                did = sc.get("detail_id")
                cmask = comp_masks_fi.get(cid)
                if not cmats or cmask is None or (not cmask.any()):
                    continue
                arr_c: Optional[np.ndarray] = None
                eff_lid = lid
                if did and did in world_details_fi:
                    arr_c = world_details_fi[did]
                    eff_lid = eff_lid or detail_nearest_root.get(did) or detail_owner_layer.get(did)
                    is_comp_exempt = bool(detail_self_exempt_color.get(did, False))
                elif lid and lid in discrete_layer_frames_fi:
                    arr_c = discrete_layer_frames_fi[lid]
                    is_comp_exempt = bool(
                        appear_pal_fi_by_layer.get(lid, np.zeros((h, w), dtype=bool)).any()
                        and False  # whole-layer modulation handled per-pixel via mat_ex; continuous whole-layer ops exempt below
                    )
                    lmeta_c = meta_by_id.get(lid) or {}
                    is_comp_exempt = bool(
                        any(_op_alters_continuous_palette(o) for o in (lmeta_c.get("operators_raw") or []) if o.get("kind") != "pixel_pulse")
                        or (lmeta_c.get("dither") is not None and not (lmeta_c.get("dither") or {}).get("palette"))
                    )
                else:
                    is_comp_exempt = False

                if arr_c is None:
                    continue
                c_mat_ex = mat_ex_global | (mat_ex_by_layer.get(eff_lid, np.zeros((h, w), dtype=bool)) if eff_lid else np.zeros((h, w), dtype=bool))
                if eff_lid and eff_lid in appear_pal_fi_by_layer:
                    c_mat_ex = c_mat_ex | appear_pal_fi_by_layer[eff_lid]

                c_reg_key = _cache_digest(
                    "region_mat",
                    {
                        "detector_version": SCENE_QA_DETECTOR_VERSION,
                        "entity_kind": "component",
                        "entity_id": cid,
                        "layer_id": eff_lid,
                        "detail_id": did,
                        "region_mask_hash": _array_digest(cmask),
                        "source_raster_hash": _array_digest(arr_c),
                        "assigned_mats_cfg": [sorted(cmats), [bool((mat_defs.get(mid) or {}).get("strict_palette", False)) for mid in sorted(cmats)]],
                        "global_mat_rgbs_digest": global_mat_rgbs_digest,
                        "mat_ex_hash": _array_digest(c_mat_ex),
                        "foreign_boundary_digest": foreign_boundary_digest,
                        "exempt_palette_flag": is_comp_exempt,
                    },
                )
                if c_reg_key in region_mat_cache:
                    region_mat_hits += 1
                    rm_res = region_mat_cache[c_reg_key]
                else:
                    region_mat_misses += 1
                    if is_comp_exempt:
                        rm_res = []
                    else:
                        rm_res = _eval_region_material_and_contamination(
                            arr=arr_c,
                            packed=_pack_rgb_u32(arr_c),
                            region_mask=cmask,
                            assigned_mats=cmats,
                            allowed_mats_for_union=cmats,
                            mat_rgbs=mat_rgbs,
                            mat_defs=mat_defs,
                            mat_exempt_mask=c_mat_ex,
                            layer_id=eff_lid,
                            component_id=cid,
                            entity_label=f"component {cid!r}",
                            comp_masks=comp_masks_fi,
                            comp_assigned_mats=comp_assigned_mats,
                        )
                    region_mat_cache[c_reg_key] = copy.deepcopy(rm_res)
                for rmf in rm_res:
                    _record_raw(fi, copy.deepcopy(rmf), src_key=c_reg_key)

        if visual_plan and detail_assigned_mats and world_details_fi:
            for did, dmats in sorted(detail_assigned_mats.items()):
                if not dmats or did not in world_details_fi:
                    continue
                d_arr = world_details_fi[did]
                d_op = d_arr[..., 3] > 0
                if not d_op.any():
                    continue
                owner_lid = detail_nearest_root.get(did) or detail_owner_layer.get(did)
                d_mat_ex = mat_ex_global | mat_ex_by_layer.get(did, np.zeros((h, w), dtype=bool))
                if owner_lid and owner_lid in mat_ex_by_layer:
                    d_mat_ex = d_mat_ex | mat_ex_by_layer[owner_lid]
                is_det_exempt = bool(detail_self_exempt_color.get(did, False))
                d_reg_key = _cache_digest(
                    "region_mat",
                    {
                        "detector_version": SCENE_QA_DETECTOR_VERSION,
                        "entity_kind": "detail",
                        "entity_id": did,
                        "layer_id": owner_lid,
                        "detail_id": did,
                        "region_mask_hash": _array_digest(d_op),
                        "source_raster_hash": _array_digest(d_arr),
                        "assigned_mats_cfg": [sorted(dmats), [bool((mat_defs.get(mid) or {}).get("strict_palette", False)) for mid in sorted(dmats)]],
                        "global_mat_rgbs_digest": global_mat_rgbs_digest,
                        "mat_ex_hash": _array_digest(d_mat_ex),
                        "foreign_boundary_digest": None,
                        "exempt_palette_flag": is_det_exempt,
                    },
                )
                if d_reg_key in region_mat_cache:
                    region_mat_hits += 1
                    drm_res = region_mat_cache[d_reg_key]
                else:
                    region_mat_misses += 1
                    if is_det_exempt:
                        drm_res = []
                    else:
                        drm_res = _eval_region_material_and_contamination(
                            arr=d_arr,
                            packed=_pack_rgb_u32(d_arr),
                            region_mask=d_op,
                            assigned_mats=dmats,
                            allowed_mats_for_union=dmats,
                            mat_rgbs=mat_rgbs,
                            mat_defs=mat_defs,
                            mat_exempt_mask=d_mat_ex,
                            layer_id=owner_lid,
                            component_id=did,
                            entity_label=f"detail {did!r}",
                        )
                    region_mat_cache[d_reg_key] = copy.deepcopy(drm_res)
                for drf in drm_res:
                    _record_raw(fi, copy.deepcopy(drf), src_key=d_reg_key)

        if visual_plan:
            def _resolve_entity_mask_fi(ent_id: str) -> Optional[np.ndarray]:
                if ent_id in comp_masks_fi:
                    return comp_masks_fi[ent_id]
                if ent_id in world_details_fi:
                    return world_details_fi[ent_id][..., 3] > 0
                if layer_frames and ent_id in layer_frames and layer_frames[ent_id]:
                    return np.asarray(_get_f(layer_frames[ent_id], fi), dtype=np.uint8)[..., 3] > 0
                return None

            for att in visual_plan.get("structural_attachments") or []:
                aid = str(att["id"])
                ch_id = str(att["child"])
                pa_id = str(att["parent"])
                rel = str(att.get("relation", "attached_to"))
                min_c = int(att.get("min_contact_px", 1))
                max_g = int(att.get("max_gap_px", 1))
                cm = _resolve_entity_mask_fi(ch_id)
                pm = _resolve_entity_mask_fi(pa_id)
                a_key = _cache_digest(
                    "attach",
                    {
                        "detector_version": SCENE_QA_DETECTOR_VERSION,
                        "attach_id": aid,
                        "child_id": ch_id,
                        "parent_id": pa_id,
                        "relation": rel,
                        "min_contact_px": min_c,
                        "max_gap_px": max_g,
                        "child_mask_hash": _array_digest(cm) if cm is not None else None,
                        "parent_mask_hash": _array_digest(pm) if pm is not None else None,
                    },
                )
                if a_key in attach_cache:
                    attach_hits += 1
                    att_f = attach_cache[a_key]
                else:
                    attach_misses += 1
                    att_f = None
                    if cm is None or pm is None or (not cm.any()) or (not pm.any()):
                        att_f = _make_scene_diagnostic(
                            code="structural-attachment-broken",
                            tier="tier2_contracts",
                            level="fail",
                            qa_stage="QA-1",
                            enforcement_class="enforce",
                            disposition="confirmed_violation",
                            severity="high",
                            confidence="high",
                            category="structural_integrity",
                            component=aid,
                            bbox=_mask_bbox(cm) if (cm is not None and cm.any()) else (_mask_bbox(pm) if (pm is not None and pm.any()) else None),
                            detection_method="structural_mask_contact",
                            evidence={
                                "child": ch_id,
                                "parent": pa_id,
                                "relation": rel,
                                "child_px": int(cm.sum()) if cm is not None else 0,
                                "parent_px": int(pm.sum()) if pm is not None else 0,
                            },
                            message=f"attachment {aid!r} ({ch_id} {rel} {pa_id}): missing or empty component pixels.",
                            recommended_action="Ensure both attached components exist and contain opaque pixels in the scene.",
                        )
                    else:
                        dil = _dilate_8(pm, max_g + 1)
                        contact_mask = cm & dil
                        contact_px = int(contact_mask.sum())
                        if contact_px < min_c:
                            att_f = _make_scene_diagnostic(
                                code="structural-attachment-broken",
                                tier="tier2_contracts",
                                level="fail",
                                qa_stage="QA-1",
                                enforcement_class="enforce",
                                disposition="confirmed_violation",
                                severity="high",
                                confidence="high",
                                category="structural_integrity",
                                component=aid,
                                bbox=_mask_bbox(cm),
                                detection_method="structural_mask_contact",
                                evidence={
                                    "child": ch_id,
                                    "parent": pa_id,
                                    "relation": rel,
                                    "contact_px": contact_px,
                                    "min_contact_px": min_c,
                                    "max_gap_px": max_g,
                                    "child_bbox": _mask_bbox(cm),
                                    "parent_bbox": _mask_bbox(pm),
                                },
                                message=(
                                    f"attachment {aid!r} ({ch_id} {rel} {pa_id}): found {contact_px} contact px "
                                    f"within gap<={max_g}px (required >= {min_c}px)."
                                ),
                                recommended_action="Reconnect the floating or misaligned child structure to its supporting parent or adjust grounding contact.",
                            )
                    attach_cache[a_key] = copy.deepcopy(att_f) if att_f is not None else None
                if att_f is not None:
                    _record_raw(fi, copy.deepcopy(att_f), src_key=a_key)

        # -------------------------------------------------------------------
        # Phase 3: Hole Composite-Occlusion Annotation (Domain 3) + QA-6 Compositing
        # -------------------------------------------------------------------
        # Higher-stack opaque masks (normal blend & eff_opacity_fi == 255 & alpha == 255)
        higher_opaque_info: List[Tuple[str, int, str, str, int, np.ndarray, np.ndarray]] = [
            (
                v["id"],
                v["stack_idx"],
                v["kind"],
                v["blend_mode"],
                v["eff_opacity"],
                v["arr"][..., 3] > 0,
                (v["arr"][..., 3] == 255) if (v["blend_mode"] == "normal" and v["eff_opacity"] == 255) else np.zeros((h, w), dtype=bool),
            )
            for v in visible_stack_fi
            if v["eff_opacity"] > 0
        ]

        for v in visible_stack_fi:
            lid = v["id"]
            if lid not in layer_hole_results_fi:
                continue
            hole_key, hole_res = layer_hole_results_fi[lid]
            confirmed = hole_res["confirmed_pinholes"]
            ambig_own = hole_res["ambiguous_ownership_pinholes"]
            unver_dither = hole_res["unverified_dither_alpha_pinholes"]
            if (not confirmed) and (not ambig_own) and (not unver_dither):
                continue

            self_sidx = v["stack_idx"]
            self_eff_op = int(v["eff_opacity"])
            higher_items = [it for it in higher_opaque_info if it[1] > self_sidx]
            higher_sig = [
                (it[0], it[1], it[2], it[3], it[4], _array_digest(it[5]), _array_digest(it[6]))
                for it in higher_items
            ]
            hocc_key = _cache_digest(
                "hole_occ",
                {
                    "detector_version": SCENE_QA_DETECTOR_VERSION,
                    "layer_id": lid,
                    "layer_hole_key": hole_key,
                    "self_eff_opacity_fi": self_eff_op,
                    "higher_stack_occlusion_digest": higher_sig,
                },
            )
            if hocc_key in hole_occlusion_cache:
                hole_occ_hits += 1
                cached_occ = hole_occlusion_cache[hocc_key]
                for rec_c, fev_extra in cached_occ:
                    rc = copy.deepcopy(rec_c)
                    rc["_vis_coords"] = list(fev_extra["vis"])
                    rc["_occ_coords"] = list(fev_extra["occ"])
                    _record_raw(fi, rc, full_pts=fev_extra["all"], src_key=hocc_key)
                continue

            hole_occ_misses += 1
            higher_opaque = np.zeros((h, w), dtype=bool)
            for it in higher_items:
                higher_opaque |= it[6]

            is_translucent_or_non_normal = (hole_res["blend_mode"] != "normal") or (int(hole_res["base_opacity"]) < 255)
            bucket_defs = [
                ("confirmed", confirmed),
                ("ambiguous_ownership", ambig_own),
                ("unverified_dither_provenance", unver_dither),
            ]
            emitted_cache_list: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
            for bkind, bholes in bucket_defs:
                if not bholes:
                    continue
                unoccluded_holes: List[List[Tuple[int, int]]] = []
                occluded_holes: List[List[Tuple[int, int]]] = []
                exposed_pts: List[Tuple[int, int]] = []
                occluded_pts: List[Tuple[int, int]] = []
                occ_layers_set: Set[str] = set()

                for tc in bholes:
                    has_exp = False
                    for x, y in tc:
                        is_cov = (self_eff_op == 0) or bool(higher_opaque[y, x])
                        if is_cov:
                            occluded_pts.append((x, y))
                            for h_id, _, _, _, _, _, h_op255 in higher_items:
                                if h_op255[y, x]:
                                    occ_layers_set.add(h_id)
                        else:
                            has_exp = True
                            exposed_pts.append((x, y))
                    if has_exp and self_eff_op > 0:
                        unoccluded_holes.append(tc)
                    else:
                        occluded_holes.append(tc)

                if self_eff_op == 0:
                    vis_status = "layer_transparent_on_frame"
                    vis_in_comp = False
                    vis_hole_cnt = 0
                    occ_hole_cnt = len(bholes)
                    vis_px = 0
                    occ_px = len(occluded_pts)
                    vis_coords_rep: List[Tuple[int, int]] = []
                    occ_coords_rep = list(occluded_pts[:16])
                    full_vis_pts: List[Tuple[int, int]] = []
                    full_occ_pts = list(occluded_pts)
                elif unoccluded_holes:
                    vis_status = "visible"
                    vis_in_comp = True
                    vis_hole_cnt = len(unoccluded_holes)
                    occ_hole_cnt = len(occluded_holes)
                    vis_px = len(exposed_pts)
                    occ_px = len(occluded_pts)
                    vis_coords_rep = list(exposed_pts[:16])
                    occ_coords_rep = list(occluded_pts[:16])
                    full_vis_pts = list(exposed_pts)
                    full_occ_pts = list(occluded_pts)
                else:
                    vis_status = "occluded_by_higher_layers"
                    vis_in_comp = False
                    vis_hole_cnt = 0
                    occ_hole_cnt = len(bholes)
                    vis_px = 0
                    occ_px = len(occluded_pts)
                    vis_coords_rep = []
                    occ_coords_rep = list(occluded_pts[:16])
                    full_vis_pts = []
                    full_occ_pts = list(occluded_pts)

                all_pts_ordered = full_vis_pts + full_occ_pts
                area1_cnt = sum(1 for tc in bholes if len(tc) == 1)
                non1_cnt = len(bholes) - area1_cnt
                likely_stipple = (
                    bkind == "confirmed"
                    and is_translucent_or_non_normal
                    and len(bholes) >= 32
                    and (area1_cnt / float(len(bholes))) >= 0.85
                )

                ev_h: Dict[str, Any] = {
                    "hole_count": len(bholes),
                    "hole_areas": [len(tc) for tc in bholes[:8]],
                    "hole_bucket_kind": bkind,
                    "composite_visibility_status": vis_status,
                    "self_eff_opacity": self_eff_op,
                    "visible_in_composite": vis_in_comp,
                    "visible_hole_count": vis_hole_cnt,
                    "occluded_hole_count": occ_hole_cnt,
                    "visible_px": vis_px,
                    "occluded_px": occ_px,
                    "visible_coords": [[x, y] for x, y in vis_coords_rep],
                    "occluded_coords": [[x, y] for x, y in occ_coords_rep],
                    "occluding_layers": sorted(occ_layers_set),
                    "layer_blend_mode": hole_res["blend_mode"],
                    "layer_base_opacity": int(hole_res["base_opacity"]),
                    "is_translucent_or_non_normal_layer": is_translucent_or_non_normal,
                    "non_1px_hole_count": non1_cnt,
                }
                if likely_stipple:
                    ev_h["likely_alpha_stipple"] = True
                p_ovr = int(hole_res["partial_dither_counts"].get(bkind, 0))
                if p_ovr > 0:
                    ev_h["partial_dither_alpha_overlap_holes"] = p_ovr

                if bkind == "ambiguous_ownership":
                    disp_h, sev_h, conf_h = "review_required", "low", "low"
                    ev_h["ambiguous_hole_ownership"] = True
                    ev_h["candidate_allow_holes_owners"] = list(hole_res["cand_owners"])
                    if hole_res["dither_alpha_declared"] and (not hole_res["dither_prov_valid"]):
                        ev_h["dither_alpha_provenance_valid"] = False
                        ev_h["dither_alpha_provenance_reason"] = hole_res["dither_prov_reason"]
                elif bkind == "unverified_dither_provenance":
                    disp_h, sev_h, conf_h = "review_required", "low", "low"
                    ev_h["dither_alpha_provenance_valid"] = False
                    ev_h["dither_alpha_provenance_reason"] = hole_res["dither_prov_reason"]
                    ev_h["ambiguous_dither_alpha_provenance"] = True
                else:
                    if likely_stipple or (not vis_in_comp):
                        disp_h = "review_required"
                        sev_h = "low"
                        conf_h = "low" if likely_stipple else "medium"
                    else:
                        min_vis = min(len(tc) for tc in unoccluded_holes)
                        disp_h = "suspected_defect"
                        sev_h = "medium" if min_vis <= 2 else "low"
                        conf_h = "high" if min_vis <= 2 else "medium"

                rec_h = _make_scene_diagnostic(
                    code="unexpected-alpha-hole",
                    tier="tier3_heuristics",
                    level="warn",
                    qa_stage="QA-2",
                    enforcement_class="detect",
                    disposition=disp_h,
                    severity=sev_h,
                    confidence=conf_h,
                    category="pixel_connectivity",
                    layer=lid,
                    coords=all_pts_ordered,
                    detection_method="8conn_sealed_alpha_cavity",
                    evidence=ev_h,
                    message=(
                        f"layer {lid!r} ({bkind}, {vis_status}): {len(bholes)} small 8-sealed transparent cavity/hole(s) "
                        f"(areas {[len(tc) for tc in bholes[:6]]}; first at {bholes[0][0]})."
                    ),
                    recommended_action="Inspect cavity at native & 8x scale; fill accidental pinholes or declare intentional negative space in visual_plan.pixel_grammar.allowed_holes / explicit allow_holes.",
                )
                emitted_cache_list.append((
                    rec_h,
                    {"all": all_pts_ordered, "vis": full_vis_pts, "occ": full_occ_pts},
                ))
            hole_occlusion_cache[hocc_key] = copy.deepcopy(emitted_cache_list)
            for rec_c, fev_extra in emitted_cache_list:
                rc = copy.deepcopy(rec_c)
                rc["_vis_coords"] = list(fev_extra["vis"])
                rc["_occ_coords"] = list(fev_extra["occ"])
                _record_raw(fi, rc, full_pts=fev_extra["all"], src_key=hocc_key)

        # QA-6 Tier-1 empty composite check
        any_visible_nonzero = len(active_stack_fi) > 0 if meta_list else True
        if any_visible_nonzero and not (comp_fi[..., 3] > 0).any():
            _record_raw(
                fi,
                _make_scene_diagnostic(
                    code="empty-composite",
                    tier="tier1_invariants",
                    level="fail",
                    qa_stage="QA-6",
                    enforcement_class="enforce",
                    disposition="confirmed_violation",
                    severity="critical",
                    confidence="high",
                    category="compositing_integrity",
                    detection_method="composite_alpha_nonzero",
                    evidence={"canvas": [w, h], "opaque_px": 0},
                    message=f"scene Frame {fi} composite has 0 visible opaque pixels.",
                    recommended_action="Verify layer sources, visibility, opacity, and masks so the scene renders visible pixels.",
                ),
            )

        # QA-6 `composite-boundary-artifact` (Domain 6 + exact R=3 delta rescan)
        union_orph_ex_fi = pg_cluster_g | detail_orph_g
        for lkey in set(pg_cluster_l.keys()) | set(detail_orph_l.keys()) | set(detail_orph_fi_by_layer.keys()):
            if lkey in pg_cluster_l:
                union_orph_ex_fi = union_orph_ex_fi | pg_cluster_l[lkey]
            if lkey in detail_orph_l:
                union_orph_ex_fi = union_orph_ex_fi | detail_orph_l[lkey]
            if lkey in detail_orph_fi_by_layer:
                union_orph_ex_fi = union_orph_ex_fi | detail_orph_fi_by_layer[lkey]

        comp_k, comp_f_list, c_hit, prev_comp_state, c_delta = _evaluate_composite_boundary_delta_or_full(
            h=h,
            w=w,
            comp_fi=comp_fi,
            active_stack=active_stack_fi,
            union_orph_ex_fi=union_orph_ex_fi,
            dither_forbidden_map=dither_forbidden_map,
            ordered_dither_active_map=ordered_dither_active_map,
            layer_offsets=layer_offsets,
            comp_cache=composite_qa_cache,
            prev_comp_state=prev_comp_state,
            force_full_scan=_force_full_scan,
        )
        if c_hit:
            comp_cache_hits += 1
        else:
            comp_cache_misses += 1
            if c_delta:
                comp_delta_rescans += 1
            else:
                comp_full_scans += 1
        for cf in comp_f_list:
            _record_raw(fi, copy.deepcopy(cf), src_key=comp_k)

    # Emit aggregated indeterminate records for unverified alpha-dither provenance
    for (lid_u, reason_u), flist_u in sorted(dither_unavail_frames.items()):
        indeterminate.append({
            "check": "dither-alpha-provenance-unavailable",
            "tier": "tier3_heuristics",
            "layer": lid_u,
            "frames": sorted(set(flist_u)),
            "reason": f"layer {lid_u!r}: alpha-dither pixel provenance unavailable ({reason_u}) on frames {sorted(set(flist_u))}; no broad exemption granted.",
        })

    # -----------------------------------------------------------------------
    # Phase 4: Identity-Based Cross-Frame Finding Aggregation
    # -----------------------------------------------------------------------
    agg_findings, agg_per_frame = _aggregate_cross_frame_findings(
        per_frame_raw,
        w=w,
        h=h,
        meta_by_id=meta_by_id,
    )

    combined_findings = frame0_static_findings + agg_findings
    combined_per_frame = frame0_static_per_frame + agg_per_frame

    total_layer_hits = sum(st["cache_hits"] for st in per_layer_stats.values())
    total_layer_misses = sum(st["cache_misses"] for st in per_layer_stats.values())
    per_layer_cov: Dict[str, Dict[str, Any]] = {}
    for lid, st in per_layer_stats.items():
        d_cnt = len(st["qa_keys"])
        per_layer_cov[lid] = {
            "distinct_states": d_cnt,
            "cache_hits": st["cache_hits"],
            "cache_misses": st["cache_misses"],
            "hole_cache_hits": st["hole_cache_hits"],
            "hole_cache_misses": st["hole_cache_misses"],
            "island_cache_hits": st["island_cache_hits"],
            "island_cache_misses": st["island_cache_misses"],
            "is_static_content": d_cnt <= 1 and len(st["hole_keys"]) <= 1 and len(st["island_keys"]) <= 1,
            "delta_rescans": st["delta_rescans"],
            "full_scans": st["full_scans"],
        }

    frame_coverage = {
        "strategy": "adaptive_exhaustive",
        "detector_version": SCENE_QA_DETECTOR_VERSION,
        "total_frames": total_n_frames,
        "frames_inspected": list(eval_frames),
        "distinct_composite_states": len(composite_qa_cache),
        "composite_cache_hits": comp_cache_hits,
        "composite_cache_misses": comp_cache_misses,
        "composite_delta_rescans": comp_delta_rescans,
        "composite_full_scans": comp_full_scans,
        "layer_qa_cache_hits": total_layer_hits,
        "layer_qa_cache_misses": total_layer_misses,
        "hole_occlusion_cache_hits": hole_occ_hits,
        "hole_occlusion_cache_misses": hole_occ_misses,
        "region_mat_cache_hits": region_mat_hits,
        "region_mat_cache_misses": region_mat_misses,
        "attach_cache_hits": attach_hits,
        "attach_cache_misses": attach_misses,
        "layers": per_layer_cov,
    }
    static_summary = {
        "layers_inspected": len(static_layer_metrics_f0),
        "layer_metrics": static_layer_metrics_f0,
        "static_findings": len(combined_findings),
    }
    return combined_findings, combined_per_frame, indeterminate, static_summary, frame_coverage


def evaluate_scene_static_qa(
    spec: Dict[str, Any],
    composite_frame0: np.ndarray,
    *,
    layer_frames: Optional[Dict[str, Sequence[np.ndarray]]] = None,
    layer_meta: Optional[Sequence[Dict[str, Any]]] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    detail_telemetry: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path] = None,
    plan_dir: Optional[Path] = None,
    _force_full_scan: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Run Frame-0 static scene QA (QA-1..QA-6) over the shared scene QA core."""
    st_f, _pf, st_ind, static_summary, _cov = _evaluate_scene_multiframe_core(
        spec,
        [np.asarray(composite_frame0, dtype=np.uint8)],
        layer_frames=layer_frames,
        layer_meta=layer_meta,
        visual_plan=visual_plan,
        detail_telemetry=detail_telemetry,
        base_dir=base_dir,
        plan_dir=plan_dir,
        frame_indices=[0],
        _force_full_scan=_force_full_scan,
    )
    return st_f, st_ind, static_summary


# ---------------------------------------------------------------------------
# Wave 1: Motion Coverage Integrity & Unified Temporal Pixel Churn / A-B-A
# ---------------------------------------------------------------------------


def _coverage_erode_mask(mask: np.ndarray, kernel: str = "cross4", radius: int = 1) -> np.ndarray:
    """Deterministic morphological erosion for contour-reserve computation."""
    if radius <= 0:
        return np.asarray(mask, dtype=bool).copy()
    m = np.asarray(mask, dtype=bool)
    h, w = m.shape
    padded = np.pad(m, radius, mode="constant", constant_values=False)
    out = np.ones((h, w), dtype=bool)
    use_euclid = kernel in ("cross4", "euclidean")
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if use_euclid and (dx * dx + dy * dy) > radius * radius:
                continue
            out &= padded[radius + dy : radius + dy + h, radius + dx : radius + dx + w]
    return out


def evaluate_coverage_contract_frame(
    *,
    canonical_region_mask: np.ndarray,
    actual_layer_mask: np.ndarray,
    oracle_kind: str,
    expected_mask: Optional[np.ndarray],
    intentional_void_mask: Optional[np.ndarray] = None,
    linked_backing_masks: Optional[Dict[str, np.ndarray]] = None,
    unlinked_backdrop_mask: Optional[np.ndarray] = None,
    reserve_kernel: str = "cross4",
    contour_reserve_px: int = 1,
    min_retained_ratio: float = 0.15,
    min_retained_px: int = 4,
    layer_allow_holes: bool = False,
    explicit_protected_contract: bool = True,
) -> Dict[str, Any]:
    """Evaluate Motion Coverage Integrity for one frame under OD-17/21/22/25.

    - Rejects vacuous/over-eroded contour reserve as `INDETERMINATE` (never silent `PASS`).
    - Rejects missing/unsupported correspondence as `INDETERMINATE`.
    - Marks renderer-identical pointwise non-rigid transport `SELF_REFERENTIAL_DIAGNOSTIC_ONLY`
      (forbidden from emitting Tier 2 failures).
    - Counts ONLY explicitly linked `linked_backing_masks` as valid semantic backing
      (unrelated opaque sky/ground layers are tracked purely in `unrelated_backdrop_overlap_px`).
    - Explicit protected contracts override layer-level `allow_holes=True`.
    """
    base_mask = np.asarray(canonical_region_mask, dtype=bool)
    if intentional_void_mask is not None:
        base_mask = base_mask & (~np.asarray(intentional_void_mask, dtype=bool))
    orig_area = int(base_mask.sum())
    protected_rest = _coverage_erode_mask(base_mask, reserve_kernel, int(contour_reserve_px))
    if intentional_void_mask is not None:
        protected_rest = protected_rest & (~np.asarray(intentional_void_mask, dtype=bool))
    retained_area = int(protected_rest.sum())
    retained_ratio = round(retained_area / orig_area, 4) if orig_area > 0 else 0.0

    meta = {
        "oracle_kind": oracle_kind,
        "reserve_kernel": reserve_kernel,
        "contour_reserve_px": int(contour_reserve_px),
        "original_protected_area_px": orig_area,
        "retained_area_px": retained_area,
        "retained_area_ratio": retained_ratio,
        "layer_allow_holes": bool(layer_allow_holes),
        "explicit_protected_contract": bool(explicit_protected_contract),
    }

    if orig_area == 0 or retained_area == 0 or retained_area < int(min_retained_px) or retained_ratio < float(min_retained_ratio):
        return {
            **meta,
            "status": "INDETERMINATE",
            "tier": "indeterminate",
            "reason": "vacuous_or_over_eroded_protected_mask",
            "layer_missing_px": None,
            "backed_px": None,
            "unintended_exposure_px": None,
            "sample_coords": [],
        }

    if oracle_kind == "UNSUPPORTED" or expected_mask is None:
        return {
            **meta,
            "status": "INDETERMINATE",
            "tier": "indeterminate",
            "reason": "correspondence_unavailable",
            "layer_missing_px": None,
            "backed_px": None,
            "unintended_exposure_px": None,
            "sample_coords": [],
        }

    exp = np.asarray(expected_mask, dtype=bool)
    act = np.asarray(actual_layer_mask, dtype=bool)

    if oracle_kind == "SELF_REFERENTIAL":
        missing = exp & (~act)
        return {
            **meta,
            "status": "SELF_REFERENTIAL_DIAGNOSTIC_ONLY",
            "tier": "tier3_advisory_forbidden_for_tier2",
            "reason": "monotone_pointwise_warp_tautology",
            "layer_missing_px": int(missing.sum()),
            "backed_px": 0,
            "unintended_exposure_px": int(missing.sum()),
            "sample_coords": [],
        }

    layer_missing = exp & (~act)
    layer_missing_px = int(layer_missing.sum())

    backing_union = np.zeros_like(layer_missing, dtype=bool)
    backing_attribution: Dict[str, int] = {}
    if linked_backing_masks:
        for bname, bmask in linked_backing_masks.items():
            covered = layer_missing & np.asarray(bmask, dtype=bool)
            cnt = int(covered.sum())
            if cnt > 0:
                backing_attribution[str(bname)] = cnt
            backing_union |= covered

    backed_px = int((layer_missing & backing_union).sum())
    unintended = layer_missing & (~backing_union)
    unintended_px = int(unintended.sum())

    unrelated_backdrop_overlap_px = (
        int((unintended & np.asarray(unlinked_backdrop_mask, dtype=bool)).sum())
        if unlinked_backdrop_mask is not None
        else 0
    )

    ys, xs = np.nonzero(unintended)
    sample_coords = [[int(x), int(y)] for x, y in zip(xs[:32].tolist(), ys[:32].tolist())]
    bbox = (
        [int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]
        if len(xs) > 0
        else None
    )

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
        "bbox": bbox,
        "sample_coords": sample_coords,
    }


def evaluate_scene_motion_coverage(
    spec: Dict[str, Any],
    *,
    layer_frames: Optional[Dict[str, List[np.ndarray]]],
    layer_meta: Optional[Sequence[Dict[str, Any]]],
    detail_telemetry: Optional[Dict[str, Any]] = None,
    base_dir: Optional[str | Path] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Evaluate declared `coverage_contract` blocks across scene frames (Wave 1 W1-6)."""
    if not layer_frames or not layer_meta:
        return [], [], {}
    from .masks import build_mask_from_spec
    from .scene import _expand_bool_mask_to_canvas, _warp_bool_mask_rigid

    w = int(spec["canvas"]["width"])
    h = int(spec["canvas"]["height"])
    n_frames = int(spec.get("frames", 1))
    bdir = Path(base_dir).resolve() if base_dir is not None else None

    m_total_map = (detail_telemetry or {}).get("layer_m_total") or {}
    has_nr_map = (detail_telemetry or {}).get("layer_has_non_rigid") or {}
    rest_mask0_map = (detail_telemetry or {}).get("layer_rest_mask0_canvas") or {}

    # Map owner layer -> promoted child layers (for multi-part assembly union coverage)
    promoted_children_by_owner: Dict[str, List[str]] = {}
    meta_by_id: Dict[str, Dict[str, Any]] = {}
    for meta in layer_meta:
        lid = str(meta["id"])
        meta_by_id[lid] = meta
        owner = meta.get("promoted_from_layer")
        if owner:
            promoted_children_by_owner.setdefault(str(owner), []).append(lid)

    findings: List[Dict[str, Any]] = []
    indeterminate: List[Dict[str, Any]] = []
    summary_by_layer: Dict[str, Any] = {}

    for meta in layer_meta:
        cc = meta.get("coverage_contract")
        if not cc:
            continue
        lid = str(meta["id"])
        if lid not in layer_frames or not layer_frames[lid]:
            continue

        ox, oy = int(meta.get("offset", [0, 0])[0]), int(meta.get("offset", [0, 0])[1])
        lw, lh = int(meta.get("local_size", [w, h])[0]), int(meta.get("local_size", [w, h])[1])
        child_ids = [cid for cid in promoted_children_by_owner.get(lid, []) if cid in layer_frames]

        # Canonical rest region (canvas-space): explicit protected_mask or united assembly rest-pose silhouette.
        # Prefer un-displaced rest-pose telemetry (`layer_rest_mask0_canvas`) over rendered frame 0 so
        # non-zero Frame-0 cyclic spring displacements cannot shift or double-warp the canonical silhouette.
        if cc.get("protected_mask") is not None:
            canon_mask = build_mask_from_spec(cc["protected_mask"], w, h, base_dir=bdir) > 0
        elif lid in rest_mask0_map and all(cid in rest_mask0_map for cid in child_ids):
            canon_mask = np.asarray(rest_mask0_map[lid], dtype=bool).copy()
            for cid in child_ids:
                canon_mask |= np.asarray(rest_mask0_map[cid], dtype=bool)
        else:
            canon_mask = np.asarray(layer_frames[lid][0][..., 3] > 0, dtype=bool).copy()
            for cid in child_ids:
                canon_mask |= np.asarray(layer_frames[cid][0][..., 3] > 0, dtype=bool)

        void_mask0: Optional[np.ndarray] = None
        if cc.get("intentional_void_mask") is not None:
            void_mask0 = build_mask_from_spec(cc["intentional_void_mask"], w, h, base_dir=bdir) > 0

        reserve_px = int(cc.get("contour_reserve_px", 1))
        reserve_kernel = str(cc.get("reserve_kernel", "cross4"))
        min_retained_ratio = float(cc.get("min_retained_ratio", 0.15))
        bulk_mode = str(cc.get("bulk_transform_mode", "common_ancestor"))
        backing_ids = [str(bid) for bid in (cc.get("backing_layers") or []) if str(bid) in layer_frames]
        backing_id_set = set(backing_ids) | {lid} | set(child_ids)

        # Build protected rest core BEFORE warping through independent bulk transform
        base_rest = canon_mask & (~void_mask0) if void_mask0 is not None else canon_mask
        prot_rest = _coverage_erode_mask(base_rest, reserve_kernel, reserve_px)
        if void_mask0 is not None:
            prot_rest = prot_rest & (~void_mask0)

        m_list = m_total_map.get(lid)
        is_non_rigid = bool(has_nr_map.get(lid, False))

        # Determine independent bulk oracle class
        if bulk_mode == "none":
            oracle_kind = "STATIC_ASSEMBLY_ORACLE"
        elif is_non_rigid and not child_ids:
            oracle_kind = "UNSUPPORTED"
        elif m_list is not None and len(m_list) >= n_frames:
            oracle_kind = "MULTI_PART_BULK_TRANSFORM" if child_ids else "RIGID_BULK_TRANSFORM"
        else:
            oracle_kind = "UNSUPPORTED"

        worst_unintended = 0
        worst_frame_res: Optional[Dict[str, Any]] = None
        worst_fi = 0
        ind_emitted = False
        per_frame_summary: List[Dict[str, Any]] = []

        for fi in range(n_frames):
            # Actual coverage = union of layer + promoted assembly children on frame fi
            act_mask = np.asarray(layer_frames[lid][fi][..., 3] > 0, dtype=bool).copy()
            for cid in child_ids:
                act_mask |= np.asarray(layer_frames[cid][fi][..., 3] > 0, dtype=bool)

            # Expected coverage from independent bulk oracle (NEVER child differential transforms!)
            exp_mask: Optional[np.ndarray] = None
            if oracle_kind == "STATIC_ASSEMBLY_ORACLE":
                exp_mask = prot_rest
            elif oracle_kind in ("RIGID_BULK_TRANSFORM", "MULTI_PART_BULK_TRANSFORM") and m_list is not None:
                # Crop canvas protected core into layer-local space, warp via validated rigid M, expand back
                local_prot = np.zeros((lh, lw), dtype=bool)
                sx0, sy0 = max(0, ox), max(0, oy)
                dx0, dy0 = max(0, -ox), max(0, -oy)
                cw, ch = min(w - sx0, lw - dx0), min(h - sy0, lh - dy0)
                if cw > 0 and ch > 0:
                    local_prot[dy0 : dy0 + ch, dx0 : dx0 + cw] = prot_rest[sy0 : sy0 + ch, sx0 : sx0 + cw]
                warped_loc = _warp_bool_mask_rigid(local_prot, m_list[fi], lw, lh)
                exp_mask = _expand_bool_mask_to_canvas(warped_loc, w, h, (ox, oy))

            linked_b = {
                bid: np.asarray(layer_frames[bid][fi][..., 3] > 0, dtype=bool)
                for bid in backing_ids
            }
            # Unrelated opaque backdrop (strictly excluded from valid backing!)
            unlinked = np.zeros((h, w), dtype=bool)
            for other_id, oframes in layer_frames.items():
                if other_id in backing_id_set or not oframes:
                    continue
                if meta_by_id.get(other_id, {}).get("visible", True):
                    unlinked |= np.asarray(oframes[fi][..., 3] > 0, dtype=bool)

            res = evaluate_coverage_contract_frame(
                canonical_region_mask=canon_mask,
                actual_layer_mask=act_mask,
                oracle_kind=oracle_kind,
                expected_mask=exp_mask,
                intentional_void_mask=void_mask0,
                linked_backing_masks=linked_b,
                unlinked_backdrop_mask=unlinked,
                reserve_kernel=reserve_kernel,
                contour_reserve_px=reserve_px,
                min_retained_ratio=min_retained_ratio,
                layer_allow_holes=bool(meta.get("allow_holes", False)),
                explicit_protected_contract=True,
            )
            per_frame_summary.append(
                {
                    "frame": fi,
                    "status": res["status"],
                    "layer_missing_px": res["layer_missing_px"],
                    "backed_px": res["backed_px"],
                    "unintended_exposure_px": res["unintended_exposure_px"],
                    "unrelated_backdrop_overlap_px": res.get("unrelated_backdrop_overlap_px", 0),
                }
            )
            if res["status"] == "INDETERMINATE" and not ind_emitted:
                ind_emitted = True
                indeterminate.append(
                    {
                        "check": "motion-coverage-integrity",
                        "tier": "tier2_contracts",
                        "layer": lid,
                        "reason": f"layer {lid!r}: {res['reason']} (retained_ratio={res['retained_area_ratio']}, oracle={oracle_kind}).",
                    }
                )
            elif (res.get("unintended_exposure_px") or 0) > worst_unintended:
                worst_unintended = int(res["unintended_exposure_px"])
                worst_frame_res = res
                worst_fi = fi

        summary_by_layer[lid] = {
            "oracle_kind": oracle_kind,
            "backing_layers": backing_ids,
            "worst_unintended_exposure_px": worst_unintended,
            "worst_frame": worst_fi,
            "status": (
                "INDETERMINATE"
                if ind_emitted
                else ("TIER2_FAIL" if worst_unintended > 0 else per_frame_summary[0]["status"])
            ),
            "per_frame": per_frame_summary,
        }

        if worst_frame_res is not None and worst_unintended > 0:
            rec = _make_scene_diagnostic(
                code="motion-coverage-tear",
                tier="tier2_contracts",
                level="fail",
                qa_stage="QA-7",
                enforcement_class="enforce",
                disposition="confirmed_violation",
                severity="high",
                confidence="high",
                category="temporal_integrity",
                layer=lid,
                bbox=worst_frame_res.get("bbox"),
                coords=worst_frame_res.get("sample_coords"),
                detection_method="motion_coverage_integrity_independent_oracle",
                evidence={
                    "frame": worst_fi,
                    "oracle_kind": oracle_kind,
                    "layer_missing_px": worst_frame_res["layer_missing_px"],
                    "backed_px": worst_frame_res["backed_px"],
                    "backing_attribution": worst_frame_res.get("backing_attribution", {}),
                    "unintended_exposure_px": worst_unintended,
                    "unrelated_backdrop_overlap_px": worst_frame_res.get("unrelated_backdrop_overlap_px", 0),
                    "layer_allow_holes": bool(meta.get("allow_holes", False)),
                },
                message=(
                    f"layer {lid!r} frame {worst_fi}: protected motion coverage tear of {worst_unintended} px "
                    f"(missing={worst_frame_res['layer_missing_px']}, backed={worst_frame_res['backed_px']}, "
                    f"unrelated_backdrop_overlap={worst_frame_res.get('unrelated_backdrop_overlap_px', 0)})."
                ),
                recommended_action=(
                    "Add explicit underpainting linked via coverage_contract.backing_layers or unify moving part motion so interior coverage never opens."
                ),
            )
            rec["frame"] = worst_fi
            findings.append(rec)

    return findings, indeterminate, summary_by_layer


def evaluate_temporal_metrics_sequence(
    frames_rgba: Sequence[np.ndarray],
    *,
    effect_class: str = "generic",
    alpha_eps: int = 0,
    alpha_thresh: int = 0,
    color_thresh: int = 0,
    include_seam: bool = True,
    cel_opacities: Optional[Sequence[int]] = None,
    validated_rigid_shifts: Optional[Sequence[Tuple[int, int]]] = None,
    is_wrap: bool = False,
) -> Dict[str, Any]:
    """Unified visible-state Temporal Pixel Churn & A-B-A report (Wave 1 W1-7, OD-18/23).

    Uses exact compositor `_mul_un8` integer premultiplication without mutating input buffers.
    Report-only diagnostics: never applies universal churn fail thresholds.
    """
    from .compositor import _mul_un8

    n = len(frames_rgba)
    if n == 0:
        return {"report_only": True, "frames": 0}
    arr = np.stack([np.asarray(f, dtype=np.uint8) for f in frames_rgba], axis=0)
    h, w = arr.shape[1], arr.shape[2]
    steps = list(range(n)) if (include_seam and n >= 2) else list(range(max(0, n - 1)))

    # Canonical non-mutating visible-state premultiplication via exact compositor `_mul_un8`
    a = arr[..., 3]
    vis = a > int(alpha_eps)
    vis_a = np.where(vis, a, np.uint8(0)).astype(np.uint8)
    pm_rgb = _mul_un8(arr[..., :3].astype(np.int32), vis_a[..., None].astype(np.int32)).astype(np.uint8)
    pm_rgb = np.where(vis[..., None], pm_rgb, np.uint8(0))

    raw_p = (
        arr[..., 0].astype(np.uint32)
        | (arr[..., 1].astype(np.uint32) << 8)
        | (arr[..., 2].astype(np.uint32) << 16)
        | (arr[..., 3].astype(np.uint32) << 24)
    )
    vis_state = (
        pm_rgb[..., 0].astype(np.uint32)
        | (pm_rgb[..., 1].astype(np.uint32) << 8)
        | (pm_rgb[..., 2].astype(np.uint32) << 16)
        | (vis_a.astype(np.uint32) << 24)
    )
    pm_only = (
        pm_rgb[..., 0].astype(np.uint32)
        | (pm_rgb[..., 1].astype(np.uint32) << 8)
        | (pm_rgb[..., 2].astype(np.uint32) << 16)
    )

    ever_op = int((vis_a > 0).any(axis=0).sum())
    canvas_px = int(h * w)

    raw_steps: List[int] = []
    a_steps: List[int] = []
    c_steps: List[int] = []
    comb_steps: List[int] = []
    pu_denoms: List[int] = []
    for i in steps:
        j = (i + 1) % n
        raw_steps.append(int((raw_p[i] != raw_p[j]).sum()))
        pu = (vis_a[i] > 0) | (vis_a[j] > 0)
        pu_denoms.append(int(pu.sum()))
        ad = np.abs(vis_a[i].astype(np.int16) - vis_a[j].astype(np.int16)) > int(alpha_thresh)
        cd = (np.abs(pm_rgb[i].astype(np.int16) - pm_rgb[j].astype(np.int16)).max(axis=-1) > int(color_thresh)) & pu
        a_steps.append(int(ad.sum()))
        c_steps.append(int(cd.sum()))
        comb_steps.append(int((ad | cd).sum()))

    def _aba_counts(packed: np.ndarray) -> Dict[str, int]:
        if n < 3:
            return {"event_occurrences": 0, "unique_coords": 0}
        if include_seam:
            p_prev = np.roll(packed, 1, axis=0)
            p_curr = packed
            p_next = np.roll(packed, -1, axis=0)
        else:
            p_prev = packed[:-2]
            p_curr = packed[1:-1]
            p_next = packed[2:]
        m = (p_curr != p_prev) & (p_prev == p_next)
        per_px = m.sum(axis=0)
        return {"event_occurrences": int(per_px.sum()), "unique_coords": int((per_px > 0).sum())}

    def _mean(xs: Sequence[int]) -> float:
        return round(float(sum(xs)) / float(len(xs)), 2) if xs else 0.0

    cel_ops = list(cel_opacities) if cel_opacities is not None else [255] * n
    cel_op_changes = sum(1 for i in steps if int(cel_ops[i]) != int(cel_ops[(i + 1) % n]))

    # Motion-compensated residual churn & object-space A-B-A ONLY with validated rigid shifts
    if validated_rigid_shifts is not None and len(validated_rigid_shifts) == n and n >= 2:
        unshifted_list: List[np.ndarray] = []
        for i in range(n):
            dx, dy = int(validated_rigid_shifts[i][0]), int(validated_rigid_shifts[i][1])
            if is_wrap:
                inv = np.roll(np.roll(vis_state[i], -dx, axis=1), -dy, axis=0)
            else:
                inv = np.zeros_like(vis_state[i])
                sx0, sy0 = max(0, dx), max(0, dy)
                dx0, dy0 = max(0, -dx), max(0, -dy)
                cw, ch = min(w - sx0, w - dx0), min(h - sy0, h - dy0)
                if cw > 0 and ch > 0:
                    inv[dy0 : dy0 + ch, dx0 : dx0 + cw] = vis_state[i, sy0 : sy0 + ch, sx0 : sx0 + cw]
            unshifted_list.append(inv)
        unshifted_arr = np.stack(unshifted_list, axis=0)
        mc_steps = [int((unshifted_arr[i] != unshifted_arr[(i + 1) % n]).sum()) for i in steps]
        mc_info: Dict[str, Any] = {
            "status": "VALIDATED_RIGID_CORRESPONDENCE",
            "is_wrap": bool(is_wrap),
            "residual_churn_mean_px": _mean(mc_steps),
            "object_space_aba": _aba_counts(unshifted_arr),
        }
    else:
        mc_info = {
            "status": "INDETERMINATE",
            "reason": "no_validated_source_pixel_correspondence",
            "residual_churn_mean_px": None,
            "object_space_aba": {"status": "INDETERMINATE", "reason": "no_validated_source_pixel_correspondence"},
        }

    raw_mean = _mean(raw_steps)
    return {
        "effect_class": effect_class,
        "report_only": True,
        "contract": {
            "alpha_eps": int(alpha_eps),
            "alpha_thresh": int(alpha_thresh),
            "color_thresh": int(color_thresh),
            "color_representation": "integer_premultiplied_mul_un8",
            "include_seam": bool(include_seam),
            "canvas_px": canvas_px,
            "ever_opaque_union_px": ever_op,
            "pair_union_mean_px": _mean(pu_denoms),
        },
        "screen_space_churn": {
            "legacy_raw_rgba_mean_px": raw_mean,
            "legacy_raw_rgba_ever_opaque_pct": round(100.0 * raw_mean / ever_op, 2) if ever_op > 0 else 0.0,
            "alpha_churn_mean_px": _mean(a_steps),
            "visible_premul_color_churn_mean_px": _mean(c_steps),
            "visible_combined_churn_mean_px": _mean(comb_steps),
            "per_step_visible_combined_px": comb_steps,
        },
        "cel_opacity_step_changes": int(cel_op_changes),
        "screen_space_aba": {
            "legacy_raw_rgba": _aba_counts(raw_p),
            "visible_combined": _aba_counts(vis_state),
            "visible_alpha_only": _aba_counts(vis_a.astype(np.uint32)),
            "visible_premul_rgb_only": _aba_counts(pm_only),
        },
        "motion_compensation": mc_info,
    }


def evaluate_scene_temporal_metrics(
    spec: Dict[str, Any],
    composite_frames: Sequence[np.ndarray],
    *,
    layer_frames: Optional[Dict[str, List[np.ndarray]]] = None,
    layer_meta: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Compute scene-wide report-only temporal churn & A-B-A metrics (composite + per-layer)."""
    n_frames = len(composite_frames)
    if n_frames < 2:
        return {}, {}
    direction = str(spec.get("direction", "forward"))
    include_seam = bool(spec.get("loop", True)) and direction != "pingpong"

    comp_rep = evaluate_temporal_metrics_sequence(
        composite_frames,
        effect_class="composite",
        include_seam=include_seam,
    )
    churn_out: Dict[str, Any] = {
        "report_only": True,
        "include_seam": include_seam,
        "composite": {
            "contract": comp_rep["contract"],
            "screen_space_churn": comp_rep["screen_space_churn"],
        },
        "layers": {},
    }
    aba_out: Dict[str, Any] = {
        "report_only": True,
        "include_seam": include_seam,
        "composite": comp_rep["screen_space_aba"],
        "layers": {},
    }

    if layer_frames and layer_meta:
        for meta in layer_meta:
            lid = str(meta["id"])
            lframes = layer_frames.get(lid)
            if not lframes or len(lframes) < 2:
                continue
            eff_cls = str(meta.get("semantic_role") or meta.get("kind") or "generic")
            fshifts = meta.get("frame_shifts")
            is_wrap = bool(meta.get("has_wrap_op", False))
            lrep = evaluate_temporal_metrics_sequence(
                lframes,
                effect_class=eff_cls,
                include_seam=include_seam,
                cel_opacities=meta.get("cel_opacities"),
                validated_rigid_shifts=fshifts if (isinstance(fshifts, list) and len(fshifts) == len(lframes)) else None,
                is_wrap=is_wrap,
            )
            churn_out["layers"][lid] = {
                "effect_class": eff_cls,
                "contract": lrep["contract"],
                "screen_space_churn": lrep["screen_space_churn"],
                "cel_opacity_step_changes": lrep["cel_opacity_step_changes"],
                "motion_compensation": {
                    "status": lrep["motion_compensation"]["status"],
                    "residual_churn_mean_px": lrep["motion_compensation"]["residual_churn_mean_px"],
                },
            }
            aba_out["layers"][lid] = {
                "effect_class": eff_cls,
                "screen_space_aba": lrep["screen_space_aba"],
                "motion_compensation_status": lrep["motion_compensation"]["status"],
                "object_space_aba": lrep["motion_compensation"]["object_space_aba"],
            }

    return churn_out, aba_out


def evaluate_scene_patch_diagnostics(
    spec: Dict[str, Any],
    *,
    layer_meta: Optional[Sequence[Dict[str, Any]]] = None,
    base_dir: Optional[str | Path] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Wave 3 (Rev 1.4.2 §8.3): Calibrated Tier-3 advisory `oversized-continuous-patch`.

    Considers continuous scene role, repeated per-frame patch edits, total & per-frame patch
    volume, and explicit `allow_manual_continuous_patches` exemption. Never hard-fails solely
    on a raw line count.
    """
    _continuous_roles = frozenset({"sky", "water", "atmosphere", "vfx", "lighting", "particles", "fog", "clouds", "sunlight"})
    findings: List[Dict[str, Any]] = []
    exempt_audit: List[Dict[str, Any]] = []
    stats_by_layer: Dict[str, Any] = {}
    if not layer_meta or base_dir is None:
        return findings, exempt_audit, stats_by_layer

    bdir = Path(base_dir).resolve()
    for meta in layer_meta:
        if meta.get("kind") != "sprite":
            continue
        src_rel = meta.get("source")
        if not isinstance(src_rel, str) or not src_rel.lower().endswith(".json"):
            continue
        lid = str(meta["id"])
        role = str(meta.get("semantic_role") or "").lower().strip()
        is_continuous = role in _continuous_roles
        spec_p = (bdir / src_rel).resolve()
        if not spec_p.is_file():
            continue
        try:
            aspec = json.loads(spec_p.read_text(encoding="utf-8"))
        except Exception:
            continue
        aframes = aspec.get("frames") or []
        patch_lines = 0
        patch_bytes = 0
        patched_frames = 0
        for fr in aframes:
            prel = fr.get("patch") if isinstance(fr, dict) else None
            if not prel:
                continue
            pp = (spec_p.parent / str(prel)).resolve()
            if pp.is_file():
                txt = pp.read_text(encoding="utf-8", errors="replace")
                lcnt = sum(1 for ln in txt.splitlines() if ln.strip() and not ln.strip().startswith("#"))
                if lcnt > 0:
                    patched_frames += 1
                    patch_lines += lcnt
                    patch_bytes += pp.stat().st_size

        mean_lines = round(patch_lines / float(max(1, patched_frames)), 1)
        stats_by_layer[lid] = {
            "semantic_role": role or "unspecified",
            "is_continuous_role": is_continuous,
            "patched_frames": patched_frames,
            "total_patch_lines": patch_lines,
            "mean_lines_per_patched_frame": mean_lines,
            "total_patch_bytes": patch_bytes,
            "exempt": bool(meta.get("allow_manual_continuous_patches", False)),
        }
        # Trigger ONLY when ALL conditions hold: continuous role + repeated frames (>=4) + heavy patch volume
        triggers = is_continuous and patched_frames >= 4 and (patch_lines >= 4000 or mean_lines >= 400.0)
        if not triggers:
            continue
        if bool(meta.get("allow_manual_continuous_patches", False)):
            exempt_audit.append(
                {
                    "source": f"scene.layers[{lid}].allow_manual_continuous_patches",
                    "key": "oversized-continuous-patch",
                    "value": "exempt",
                    "message": f"layer {lid!r} exempted from oversized-continuous-patch ({patch_lines} lines / {patched_frames} frames).",
                }
            )
            continue
        rec = _make_scene_diagnostic(
            code="oversized-continuous-patch",
            tier="tier3_heuristics",
            level="warn",
            qa_stage="QA-7",
            enforcement_class="detect",
            disposition="review_required",
            severity="medium",
            confidence="medium",
            category="temporal_integrity",
            layer=lid,
            detection_method="continuous_role_patch_volume_heuristic",
            evidence=stats_by_layer[lid],
            message=(
                f"layer {lid!r} (role={role!r}) uses {patch_lines} patch lines across {patched_frames} frames "
                f"(mean {mean_lines}/frame); consider procedural scene operators (fields, wrap_drift, sunlight, planar_reflection) "
                "or set allow_manual_continuous_patches=true if hand-animated frames are intentional."
            ),
            recommended_action="Replace repetitive continuous environmental patch dumps with declarative scene operators or declare allow_manual_continuous_patches=true.",
        )
        findings.append(rec)
    return findings, exempt_audit, stats_by_layer


def evaluate_motion_hierarchy_diagnostics(
    visual_plan: Optional[Dict[str, Any]],
    temporal_churn: Dict[str, Any],
    *,
    layer_meta: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Wave 3 (Rev 1.4.2 §8.2): Evaluate declared `visual_plan.motion.motion_hierarchy`."""
    if not visual_plan or not isinstance(visual_plan.get("motion"), dict):
        return [], [], {}
    mh = visual_plan["motion"].get("motion_hierarchy")
    if not isinstance(mh, dict):
        return [], [], {}

    findings: List[Dict[str, Any]] = []
    indeterminate: List[Dict[str, Any]] = []
    known_ids = {str(m["id"]) for m in (layer_meta or [])}
    churn_layers = temporal_churn.get("layers") or {}
    exempt = set(mh.get("exempt_layers") or [])

    for grp in ("focal_layers", "primary_movers", "secondary_movers", "ambient_movers", "quiet_layers"):
        for lid in (mh.get(grp) or []):
            if lid not in known_ids:
                indeterminate.append(
                    {
                        "check": "motion-hierarchy-reference",
                        "tier": "tier3_heuristics",
                        "layer": lid,
                        "reason": f"motion_hierarchy.{grp} references layer {lid!r} not found in rendered scene layers.",
                    }
                )

    quiet_violations: List[str] = []
    for ql in (mh.get("quiet_layers") or []):
        if ql in exempt or ql not in churn_layers:
            continue
        vchurn = float(churn_layers[ql]["screen_space_churn"]["visible_combined_churn_mean_px"])
        cel_ch = int(churn_layers[ql].get("cel_opacity_step_changes", 0))
        if vchurn > 0.0 or cel_ch > 0:
            quiet_violations.append(ql)
            findings.append(
                _make_scene_diagnostic(
                    code="quiet-layer-unexpected-motion",
                    tier="tier3_heuristics",
                    level="warn",
                    qa_stage="QA-7",
                    enforcement_class="detect",
                    disposition="review_required",
                    severity="low",
                    confidence="high",
                    category="temporal_integrity",
                    layer=ql,
                    detection_method="motion_hierarchy_quiet_zone_check",
                    evidence={"visible_churn_mean_px": vchurn, "cel_opacity_step_changes": cel_ch},
                    message=f"layer {ql!r} declared in motion_hierarchy.quiet_layers exhibits motion (churn={vchurn} px/f, cel_steps={cel_ch}).",
                    recommended_action="Keep quiet_layers static to preserve focal clarity, or move layer to ambient_movers / exempt_layers.",
                )
            )

    focal_ids = [lid for lid in (mh.get("focal_layers") or []) if lid in churn_layers]
    focal_churn = sum(float(churn_layers[lid]["screen_space_churn"]["visible_combined_churn_mean_px"]) for lid in focal_ids)
    ambient_ids = [lid for lid in churn_layers if lid not in set(focal_ids)]
    ambient_churn = sum(float(churn_layers[lid]["screen_space_churn"]["visible_combined_churn_mean_px"]) for lid in ambient_ids)
    summary = {
        "focal_layers": list(mh.get("focal_layers") or []),
        "quiet_layers": list(mh.get("quiet_layers") or []),
        "quiet_violations": quiet_violations,
        "focal_visible_churn_mean_px": round(focal_churn, 2),
        "non_focal_visible_churn_mean_px": round(ambient_churn, 2),
        "non_focal_to_focal_ratio": round(ambient_churn / max(0.01, focal_churn), 2) if focal_ids else None,
    }
    return findings, indeterminate, summary


def _layer_luminance_contrast(arr: np.ndarray) -> Tuple[float, float, int]:
    """Return `(luma_std_100, edge_contrast_100, opaque_px)` for an RGBA layer array."""
    a = np.asarray(arr, dtype=np.uint8)
    op = a[..., 3] > 0
    n_op = int(op.sum())
    if n_op < 16:
        return 0.0, 0.0, n_op
    rgb = a[..., :3].astype(np.float64)
    luma = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]) / 2.55
    l_std = float(np.std(luma[op]))
    eh = op[:, :-1] & op[:, 1:]
    ev = op[:-1, :] & op[1:, :]
    tot = int(eh.sum()) + int(ev.sum())
    if tot <= 0:
        return l_std, 0.0, n_op
    dh = np.abs(luma[:, :-1] - luma[:, 1:])[eh]
    dv = np.abs(luma[:-1, :] - luma[1:, :])[ev]
    edge_c = float(dh.sum() + dv.sum()) / float(tot)
    return l_std, edge_c, n_op


def _evaluate_scene_depth_and_ground_qa(
    spec: Dict[str, Any],
    composite_frames: Sequence[np.ndarray],
    *,
    layer_frames: Optional[Dict[str, Sequence[np.ndarray]]] = None,
    layer_meta: Optional[Sequence[Dict[str, Any]]] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    detail_telemetry: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path] = None,
    plan_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Tier-3 scene/background 3D depth-plane compression & ground-contact shadow checks."""
    from .masks import build_mask_from_spec
    from .output_package import _expand_to_canvas_rgba

    if not composite_frames:
        return []
    comp0 = np.asarray(composite_frames[0], dtype=np.uint8)
    h, w = comp0.shape[:2]
    mask_dir = plan_dir or base_dir
    findings: List[Dict[str, Any]] = []

    meta_list = list(layer_meta or [])
    if not meta_list and layer_frames:
        meta_list = [
            {
                "id": ld.get("id", lid),
                "kind": ld.get("kind", "image"),
                "z": int(ld.get("z", idx)),
                "visible": bool(ld.get("visible", True)),
                "blend_mode": str(ld.get("blend_mode", "normal")),
                "semantic_role": ld.get("semantic_role"),
                "source_layers": list(ld.get("source_layers") or []),
            }
            for idx, (lid, ld) in enumerate(
                (str(l["id"]), l) for l in (spec.get("layers") or [])
            )
            if lid in layer_frames
        ]
    meta_by_id = {str(m["id"]): m for m in meta_list}
    spec_layers_by_id = {str(ld["id"]): ld for ld in (spec.get("layers") or [])}

    vp_planes = (visual_plan or {}).get("planes") or {}
    vp_roles = {str(k): str(v).lower() for k, v in (vp_planes.get("layer_roles") or {}).items()}
    comp_depth_by_layer: Dict[str, Set[str]] = {}
    for sc in (visual_plan or {}).get("semantic_components") or []:
        if sc.get("layer_id") and sc.get("depth_plane"):
            comp_depth_by_layer.setdefault(str(sc["layer_id"]), set()).add(str(sc["depth_plane"]).lower())

    # 1. `bg-flat-depth-planes`: BG plane luminance/edge contrast exceeding FG plane contrast
    bg_stats: List[Tuple[str, int, float, float]] = []
    fg_stats: List[Tuple[str, int, float, float]] = []
    other_discrete: List[Tuple[str, int, float, float]] = []

    for m in meta_list:
        lid = str(m["id"])
        sl = spec_layers_by_id.get(lid) or {}
        kind = str(m.get("kind", sl.get("kind", "image")))
        if kind not in _DISCRETE_SCENE_KINDS:
            continue
        if not bool(m.get("visible", sl.get("visible", True))):
            continue
        if str(m.get("blend_mode", sl.get("blend_mode", "normal"))) != "normal":
            continue
        if not layer_frames or lid not in layer_frames or not layer_frames[lid]:
            continue
        role_s = str(m.get("semantic_role") or sl.get("semantic_role") or vp_roles.get(lid, "")).lower()
        if role_s in ("sky", "atmosphere", "vfx", "emissive", "lighting", "cloud", "water"):
            continue

        arr0 = np.asarray(layer_frames[lid][0], dtype=np.uint8)
        l_std, edge_c, n_op = _layer_luminance_contrast(arr0)
        if n_op < 16:
            continue

        z_val = int(m.get("z", sl.get("z", 0)))
        toks = set(re.split(r"[_\-\s]+", lid.lower()))
        dplanes = comp_depth_by_layer.get(lid, set())
        is_bg = (
            role_s in ("background", "bg", "far_bg", "distant_bg", "backdrop")
            or "background" in dplanes
            or (bool(toks & {"bg", "background", "far", "distant", "backdrop"}) and not (toks & {"sky", "cloud", "sun", "water", "fg", "foreground"}))
        )
        is_fg = (
            role_s in ("foreground", "fg", "near_fg", "focal", "hero", "character")
            or "foreground" in dplanes
            or (bool(toks & {"fg", "foreground", "near", "hero", "character"}) and not (toks & {"bg", "background", "far", "distant"}))
        )
        if is_bg and not is_fg:
            bg_stats.append((lid, z_val, l_std, edge_c))
        elif is_fg and not is_bg:
            fg_stats.append((lid, z_val, l_std, edge_c))
        else:
            other_discrete.append((lid, z_val, l_std, edge_c))

    if (not bg_stats or not fg_stats) and vp_planes.get("mode") == "parallax" and vp_planes.get("depth_order"):
        order_ids = [str(x) for x in vp_planes["depth_order"]]
        stat_by_id = {lid: (lid, z_v, ls, ec) for lid, z_v, ls, ec in (bg_stats + fg_stats + other_discrete)}
        ordered_disc = [stat_by_id[lid] for lid in order_ids if lid in stat_by_id]
        if len(ordered_disc) >= 2:
            if not bg_stats:
                bg_stats = [ordered_disc[0]]
            if not fg_stats:
                fg_stats = [ordered_disc[-1]]

    if bg_stats and fg_stats:
        best_bg = max(bg_stats, key=lambda t: (t[2], t[3]))
        nearer_fg = [t for t in fg_stats if t[1] > best_bg[1]] or fg_stats
        fg_max_std = max(t[2] for t in nearer_fg)
        fg_max_edge = max(t[3] for t in nearer_fg)
        if best_bg[2] > fg_max_std + 2.0 and best_bg[3] > fg_max_edge + 0.5:
            findings.append(_make_scene_diagnostic(
                code="bg-flat-depth-planes",
                tier="tier3_heuristics",
                level="warn",
                qa_stage="QA-4",
                enforcement_class="detect",
                disposition="suspected_defect",
                severity="medium",
                confidence="high",
                category="spatial_coherence",
                layer=best_bg[0],
                detection_method="depth_plane_contrast_comparison",
                evidence={
                    "bg_layer": best_bg[0],
                    "bg_luma_std": round(best_bg[2], 2),
                    "bg_edge_contrast": round(best_bg[3], 2),
                    "fg_max_luma_std": round(fg_max_std, 2),
                    "fg_max_edge_contrast": round(fg_max_edge, 2),
                },
                message=(
                    f"background plane {best_bg[0]!r} contrast (std={best_bg[2]:.1f}, edge={best_bg[3]:.1f}) "
                    f"exceeds foreground contrast (std={fg_max_std:.1f}, edge={fg_max_edge:.1f}); "
                    "compress BG value range with atmospheric perspective."
                ),
                recommended_action="Lower background luminance/edge contrast and shift far planes toward atmospheric mist/horizon tint.",
            ))

    # 2. `bg-missing-ground-contact`: declared grounded attachments/objects lacking contact or shadow/contact band
    if visual_plan:
        world_details_f0: Dict[str, np.ndarray] = {}
        for did, flist in ((detail_telemetry or {}).get("world_detail_frames") or {}).items():
            if flist:
                # Find owner layer offset if available
                off = (0, 0)
                for ld in spec.get("layers") or []:
                    for dd in ld.get("details") or []:
                        if str(dd.get("id")) == str(did):
                            raw_o = ld.get("offset") or [0, 0]
                            off = (int(raw_o[0]), int(raw_o[1]))
                world_details_f0[str(did)] = _expand_to_canvas_rgba(np.asarray(flist[0], dtype=np.uint8), w, h, off)

        comp_masks_f0: Dict[str, np.ndarray] = {}
        comp_layer_by_id: Dict[str, Optional[str]] = {}
        for sc in visual_plan.get("semantic_components") or []:
            cid = str(sc["id"])
            lid_sc = sc.get("layer_id")
            did_sc = sc.get("detail_id")
            comp_layer_by_id[cid] = str(lid_sc) if lid_sc else None
            base_op: Optional[np.ndarray] = None
            if did_sc and str(did_sc) in world_details_f0:
                base_op = world_details_f0[str(did_sc)][..., 3] > 0
            elif lid_sc and layer_frames and str(lid_sc) in layer_frames and layer_frames[str(lid_sc)]:
                base_op = np.asarray(layer_frames[str(lid_sc)][0], dtype=np.uint8)[..., 3] > 0
            if sc.get("mask") is not None:
                m_sc = build_mask_from_spec(sc["mask"], w, h, base_dir=mask_dir) > 0
                comp_masks_f0[cid] = (m_sc & base_op) if base_op is not None else m_sc
            elif base_op is not None:
                comp_masks_f0[cid] = base_op

        def _resolve_f0_mask(ent_id: str) -> Optional[np.ndarray]:
            if ent_id in comp_masks_f0:
                return comp_masks_f0[ent_id]
            if ent_id in world_details_f0:
                return world_details_f0[ent_id][..., 3] > 0
            if layer_frames and ent_id in layer_frames and layer_frames[ent_id]:
                return np.asarray(layer_frames[ent_id][0], dtype=np.uint8)[..., 3] > 0
            return None

        vp_pl = visual_plan.get("palette_light") or {}
        l_cfg = vp_pl.get("lighting") if isinstance(vp_pl.get("lighting"), dict) else {}
        ld_str = str(vp_pl.get("light_dir", "none"))
        has_dir_light = ld_str in _LIGHT_DIR_VECTORS or any(
            s.get("kind") == "directional" for s in (l_cfg.get("sources") or []) if isinstance(s, dict)
        )
        cast_sh_en = bool((l_cfg.get("cast_shadows") or {}).get("enabled", False))
        cont_sh_cfg = l_cfg.get("contact_shadows") or {}
        cont_sh_en = bool(cont_sh_cfg.get("enabled", False))
        expected_on = {str(x) for x in (cont_sh_cfg.get("expected_on") or [])}

        grounded_pairs: List[Tuple[str, str, str]] = []
        seen_ground_keys: Set[Tuple[str, str]] = set()
        for att in visual_plan.get("structural_attachments") or []:
            if str(att.get("relation", "attached_to")) == "grounded_on":
                ch_id, pa_id = str(att["child"]), str(att["parent"])
                if (ch_id, pa_id) not in seen_ground_keys:
                    seen_ground_keys.add((ch_id, pa_id))
                    grounded_pairs.append((str(att["id"]), ch_id, pa_id))
        for sc in visual_plan.get("semantic_components") or []:
            if sc.get("grounded_on"):
                ch_id, pa_id = str(sc["id"]), str(sc["grounded_on"])
                if (ch_id, pa_id) not in seen_ground_keys:
                    seen_ground_keys.add((ch_id, pa_id))
                    grounded_pairs.append((ch_id, ch_id, pa_id))

        # Collect active cast_shadow / shadow masks
        shadow_masks: List[Tuple[Set[str], np.ndarray]] = []
        if layer_frames:
            for m in meta_list:
                lid_s = str(m["id"])
                sl_s = spec_layers_by_id.get(lid_s) or {}
                k_s = str(m.get("kind", sl_s.get("kind", "")))
                r_s = str(m.get("semantic_role") or sl_s.get("semantic_role") or "").lower()
                if (k_s == "cast_shadow" or "shadow" in lid_s.lower() or "shadow" in r_s) and lid_s in layer_frames and layer_frames[lid_s]:
                    sm = np.asarray(layer_frames[lid_s][0], dtype=np.uint8)[..., 3] > 0
                    if sm.any():
                        srcs = {str(x) for x in (m.get("source_layers") or sl_s.get("source_layers") or [])}
                        shadow_masks.append((srcs, sm))

        comp_rgb = comp0[..., :3].astype(np.float64)
        comp_luma = (0.2126 * comp_rgb[..., 0] + 0.7152 * comp_rgb[..., 1] + 0.0722 * comp_rgb[..., 2]) / 2.55

        for aid, ch_id, pa_id in grounded_pairs:
            cm = _resolve_f0_mask(ch_id)
            gm = _resolve_f0_mask(pa_id)
            if cm is None or gm is None or not cm.any() or not gm.any():
                findings.append(_make_scene_diagnostic(
                    code="bg-missing-ground-contact",
                    tier="tier3_heuristics",
                    level="warn",
                    qa_stage="QA-5",
                    enforcement_class="detect",
                    disposition="suspected_defect",
                    severity="medium",
                    confidence="high",
                    category="lighting_integrity",
                    component=aid,
                    detection_method="ground_contact_and_shadow_check",
                    evidence={"child": ch_id, "ground": pa_id, "reason": "missing_or_empty_mask"},
                    message=f"grounded attachment {aid!r} ({ch_id} on {pa_id}) is missing visible contact geometry.",
                    recommended_action="Ensure the grounded object and ground surface both exist and overlap/contact cleanly.",
                ))
                continue

            if not (_dilate_8(cm, 1) & gm).any():
                findings.append(_make_scene_diagnostic(
                    code="bg-missing-ground-contact",
                    tier="tier3_heuristics",
                    level="warn",
                    qa_stage="QA-5",
                    enforcement_class="detect",
                    disposition="suspected_defect",
                    severity="medium",
                    confidence="high",
                    category="lighting_integrity",
                    component=aid,
                    bbox=_mask_bbox(cm),
                    detection_method="ground_contact_and_shadow_check",
                    evidence={"child": ch_id, "ground": pa_id, "contact_px": 0},
                    message=f"grounded attachment {aid!r} ({ch_id} on {pa_id}) floats with 0 ground contact pixels.",
                    recommended_action="Anchor the object directly onto its ground plane with a contact shadow band.",
                ))
                continue

            shadow_expected = has_dir_light or cast_sh_en or cont_sh_en or (ch_id in expected_on) or (pa_id in expected_on)
            if not shadow_expected:
                continue

            ch_layer = comp_layer_by_id.get(ch_id) or ch_id
            near_ch = _dilate_8(cm, 3)
            has_shadow_layer = any(
                (not srcs or ch_id in srcs or ch_layer in srcs) and bool((sm & near_ch).any())
                for srcs, sm in shadow_masks
            )

            ys_c, _ = np.nonzero(cm)
            y_bot = int(ys_c.max())
            base_cm = cm.copy()
            base_cm[: max(0, y_bot - 1), :] = False
            band = _dilate_8(base_cm, 2) & gm & (~cm)
            rest_g = gm & (~cm) & (~band)
            has_contact_band = False
            if band.any() and rest_g.any():
                band_vals = comp_luma[band]
                rest_mean = float(comp_luma[rest_g].mean())
                if float(band_vals.mean()) <= rest_mean - 3.0 or float(band_vals.min()) <= rest_mean - 6.0:
                    has_contact_band = True

            if not has_shadow_layer and not has_contact_band:
                findings.append(_make_scene_diagnostic(
                    code="bg-missing-ground-contact",
                    tier="tier3_heuristics",
                    level="warn",
                    qa_stage="QA-5",
                    enforcement_class="detect",
                    disposition="suspected_defect",
                    severity="medium",
                    confidence="medium",
                    category="lighting_integrity",
                    component=aid,
                    bbox=_mask_bbox(cm),
                    detection_method="ground_contact_and_shadow_check",
                    evidence={"child": ch_id, "ground": pa_id, "has_shadow_layer": False, "has_contact_band": False},
                    message=(
                        f"grounded object {ch_id!r} on {pa_id!r} lacks both a cast shadow and a dark ground contact band "
                        "under directional/shadow lighting."
                    ),
                    recommended_action="Add a cast_shadow layer or darken a 1-2px contact occlusion band where the base meets the ground.",
                ))

    return findings


def evaluate_scene_qa(
    spec: Dict[str, Any],
    composite_frames: Sequence[np.ndarray],
    *,
    layer_frames: Optional[Dict[str, Sequence[np.ndarray]]] = None,
    layer_meta: Optional[Sequence[Dict[str, Any]]] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    detail_telemetry: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path] = None,
    plan_dir: Optional[Path] = None,
    ignored_codes: Sequence[str] = (),
    evidence_store: Optional[Dict[int, Dict[str, Any]]] = None,
    _force_full_scan: bool = False,
) -> Dict[str, Any]:
    """Unified Adaptive Exhaustive QA-1..QA-6 & Temporal QA-7 scene validator emitting `pixelsmith-qa-report/1`."""
    findings: List[Dict[str, Any]] = []
    indeterminate: List[Dict[str, Any]] = []
    n_frames = len(composite_frames)
    is_loop = bool(spec.get("loop", True))
    canvas_w = int((spec.get("canvas") or {}).get("width", composite_frames[0].shape[1] if n_frames else 0))
    canvas_h = int((spec.get("canvas") or {}).get("height", composite_frames[0].shape[0] if n_frames else 0))

    # 1. Adaptive Exhaustive Multi-Frame QA (QA-1..QA-6 across all distinct layer & composite states)
    static_metrics: Dict[str, Any] = {"layers_inspected": 0, "layer_metrics": {}, "static_findings": 0}
    frame_coverage: Dict[str, Any] = {
        "strategy": "adaptive_exhaustive",
        "detector_version": SCENE_QA_DETECTOR_VERSION,
        "total_frames": n_frames,
        "frames_inspected": [],
        "layers": {},
    }
    raw_ev_by_id: Dict[int, Dict[str, Any]] = {}
    if n_frames >= 1:
        st_f, st_pf, st_ind, static_metrics, frame_coverage = _evaluate_scene_multiframe_core(
            spec,
            composite_frames,
            layer_frames=layer_frames,
            layer_meta=layer_meta,
            visual_plan=visual_plan,
            detail_telemetry=detail_telemetry,
            base_dir=base_dir,
            plan_dir=plan_dir,
            _force_full_scan=_force_full_scan,
        )
        for f_rec, pf_rec in zip(st_f, st_pf):
            findings.append(f_rec)
            if evidence_store is not None:
                raw_ev_by_id[id(f_rec)] = pf_rec
        indeterminate.extend(st_ind)

    qa7_start_idx = len(findings)

    # 2. Temporal Scene QA (QA-7) — runs only when animated (n_frames >= 2)
    def _mean_delta(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())

    seam_metrics: Dict[str, Any] = {}
    direction = str(spec.get("direction", "forward"))
    if is_loop and direction != "pingpong" and n_frames >= 3:
        steps = [_mean_delta(composite_frames[i + 1], composite_frames[i]) for i in range(n_frames - 1)]
        seam = _mean_delta(composite_frames[0], composite_frames[-1])
        avg_step = sum(steps) / float(len(steps))
        seam_metrics["composite_avg_step"] = round(avg_step, 4)
        seam_metrics["composite_seam"] = round(seam, 4)
        if seam > max(2.2 * avg_step, avg_step + 4.0) and seam > 1.0:
            rec = _make_scene_diagnostic(
                code="loop-seam-continuity",
                tier="tier3_heuristics",
                level="warn",
                qa_stage="QA-7",
                enforcement_class="detect",
                disposition="suspected_defect",
                severity="medium",
                confidence="high",
                category="temporal_integrity",
                layer="composite",
                detection_method="loop_seam_delta_ratio",
                evidence={"seam_delta": round(seam, 4), "avg_step_delta": round(avg_step, 4)},
                message=(
                    f"composite loop seam jump {seam:.2f} exceeds average step {avg_step:.2f}; "
                    "use integer wrap_drift multiples of canvas size or harmonic cycles_per_loop."
                ),
                recommended_action="Align wrap_drift distance or harmonic cycles_per_loop so frame N-1 transitions smoothly to frame 0.",
            )
            rec["seam_delta"] = round(seam, 4)
            rec["avg_step_delta"] = round(avg_step, 4)
            findings.append(rec)

        if layer_frames:
            for lid, lframes in layer_frames.items():
                if len(lframes) < 3:
                    continue
                l_steps = [_mean_delta(lframes[i + 1], lframes[i]) for i in range(len(lframes) - 1)]
                l_seam = _mean_delta(lframes[0], lframes[-1])
                l_avg = sum(l_steps) / float(len(l_steps))
                if l_seam > max(2.2 * l_avg, l_avg + 4.0) and l_seam > 1.0:
                    rec = _make_scene_diagnostic(
                        code="loop-seam-continuity",
                        tier="tier3_heuristics",
                        level="warn",
                        qa_stage="QA-7",
                        enforcement_class="detect",
                        disposition="suspected_defect",
                        severity="medium",
                        confidence="high",
                        category="temporal_integrity",
                        layer=lid,
                        detection_method="loop_seam_delta_ratio",
                        evidence={"seam_delta": round(l_seam, 4), "avg_step_delta": round(l_avg, 4)},
                        message=(
                            f"layer {lid!r} loop seam jump {l_seam:.2f} exceeds average step {l_avg:.2f}; "
                            "align drift or cycle frequency to the loop period."
                        ),
                        recommended_action="Align layer drift or cycle frequency with the scene loop period.",
                    )
                    rec["seam_delta"] = round(l_seam, 4)
                    rec["avg_step_delta"] = round(l_avg, 4)
                    findings.append(rec)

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
            dither_pairs = [(fi, fi + 1) for fi in range(len(lframes) - 1)]
            if is_loop and direction != "pingpong" and len(lframes) >= 2:
                dither_pairs.append((len(lframes) - 1, 0))
            for fi, fj in dither_pairs:
                dx = int(uv_shifts[fj][0]) - int(uv_shifts[fi][0])
                dy = int(uv_shifts[fj][1]) - int(uv_shifts[fi][1])
                if dx == 0 and dy == 0:
                    continue
                a = np.asarray(lframes[fi], dtype=np.uint8)
                b = np.asarray(lframes[fj], dtype=np.uint8)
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
            d_anchor_space = (meta.get("dither") or {}).get("anchor_space") if isinstance(meta.get("dither"), dict) else None
            if (
                "dither_pulse" not in (meta.get("operators") or [])
                and d_anchor_space != "plane"
                and worst_flip > 0.12
            ):
                rec = _make_scene_diagnostic(
                    code="dither-shimmer",
                    tier="tier3_heuristics",
                    level="warn",
                    qa_stage="QA-7",
                    enforcement_class="detect",
                    disposition="suspected_defect",
                    severity="medium",
                    confidence="high",
                    category="temporal_integrity",
                    layer=lid,
                    detection_method="motion_compensated_dither_flip_rate",
                    evidence={"flip_rate": round(worst_flip, 4), "threshold": 0.12},
                    message=(
                        f"layer {lid!r}: motion-compensated dither pixel flip rate {worst_flip:.1%} > 12%; "
                        "enable layer-anchored Bayer UVs (anchor_uv=true)."
                    ),
                    recommended_action="Set dither.anchor_uv=true on moving layers so the Bayer pattern moves cleanly with pixels.",
                )
                rec["flip_rate"] = round(worst_flip, 4)
                findings.append(rec)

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
                        rec = _make_scene_diagnostic(
                            code="static-detail-drift",
                            tier="tier2_contracts",
                            level="fail",
                            qa_stage="QA-7",
                            enforcement_class="enforce",
                            disposition="confirmed_violation",
                            severity="high",
                            confidence="high",
                            category="temporal_integrity",
                            layer=dm.get("layer_id"),
                            component=did,
                            bbox=dm.get("bbox"),
                            detection_method="detail_contract_f_static_check",
                            evidence={"detail_id": did, "local_changed": local_changed, "world_changed": world_changed},
                            message=f"detail {did!r} declared motion_role='static' drifted across frames.",
                            recommended_action="Remove unintended operators on static detail or change motion_role to 'dynamic'.",
                        )
                        rec["detail_id"] = did
                        findings.append(rec)
                elif role == "dynamic":
                    if not satisfied:
                        rec = _make_scene_diagnostic(
                            code="dynamic-detail-unanimated",
                            tier="tier2_contracts",
                            level="fail",
                            qa_stage="QA-7",
                            enforcement_class="enforce",
                            disposition="confirmed_violation",
                            severity="high",
                            confidence="high",
                            category="temporal_integrity",
                            layer=dm.get("layer_id"),
                            component=did,
                            bbox=dm.get("bbox"),
                            detection_method="detail_contract_f_dynamic_check",
                            evidence={"detail_id": did, "motion_kind": mkind, "geom_changed": geom_changed, "appear_changed": appear_changed},
                            message=f"detail {did!r} declared motion_role='dynamic' (motion_kind={mkind!r}) exhibited zero local animation.",
                            recommended_action="Add or increase amplitude of a local motion/appearance operator exceeding discrete pixel deadband.",
                        )
                        rec["detail_id"] = did
                        rec["motion_kind"] = mkind
                        findings.append(rec)
                elif role == "conditional":
                    if cond_active is True:
                        if not satisfied:
                            rec = _make_scene_diagnostic(
                                code="dynamic-detail-unanimated",
                                tier="tier2_contracts",
                                level="fail",
                                qa_stage="QA-7",
                                enforcement_class="enforce",
                                disposition="confirmed_violation",
                                severity="high",
                                confidence="high",
                                category="temporal_integrity",
                                layer=dm.get("layer_id"),
                                component=did,
                                bbox=dm.get("bbox"),
                                detection_method="detail_contract_f_conditional_check",
                                evidence={"detail_id": did, "condition": cond_desc, "condition_active": True, "motion_kind": mkind},
                                message=f"conditional detail {did!r} (condition_active=true, motion_kind={mkind!r}) exhibited zero local animation.",
                                recommended_action="Animate active conditional detail or set condition_active=false.",
                            )
                            rec["detail_id"] = did
                            rec["motion_kind"] = mkind
                            findings.append(rec)
                    elif cond_active is False:
                        if local_changed or (anc_static and world_changed):
                            rec = _make_scene_diagnostic(
                                code="static-detail-drift",
                                tier="tier2_contracts",
                                level="fail",
                                qa_stage="QA-7",
                                enforcement_class="enforce",
                                disposition="confirmed_violation",
                                severity="high",
                                confidence="high",
                                category="temporal_integrity",
                                layer=dm.get("layer_id"),
                                component=did,
                                bbox=dm.get("bbox"),
                                detection_method="detail_contract_f_conditional_check",
                                evidence={"detail_id": did, "condition": cond_desc, "condition_active": False},
                                message=f"conditional detail {did!r} (condition_active=false) drifted while inactive.",
                                recommended_action="Disable animation on inactive conditional detail.",
                            )
                            rec["detail_id"] = did
                            findings.append(rec)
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
                    rec = _make_scene_diagnostic(
                        code="uniform-detail-motion",
                        tier="tier3_heuristics",
                        level="warn",
                        qa_stage="QA-7",
                        enforcement_class="detect",
                        disposition="review_required",
                        severity="low",
                        confidence="medium",
                        category="temporal_integrity",
                        layer=lid_k,
                        component=pid_k,
                        detection_method="sibling_operator_signature_match",
                        evidence={"parent_id": pid_k, "detail_ids": list(dids)},
                        message=(
                            f"parent {pid_k!r} has {len(dids)} dynamic sibling details ({', '.join(dids)}) sharing identical "
                            "operator parameters without synchronized=true; vary phase, amplitude, or timing for natural motion."
                        ),
                        recommended_action="Stagger phase_rad, amplitude, or curves across siblings, or set synchronized=true if unison motion is intentional.",
                    )
                    rec["parent_id"] = pid_k
                    rec["detail_ids"] = list(dids)
                    findings.append(rec)

    # Wave 1 (W1-6): Contract-driven Motion Coverage Integrity (opt-in via coverage_contract)
    cov_findings, cov_ind, cov_metrics = evaluate_scene_motion_coverage(
        spec,
        layer_frames=layer_frames,
        layer_meta=layer_meta,
        detail_telemetry=detail_telemetry,
        base_dir=base_dir,
    )
    findings.extend(cov_findings)
    indeterminate.extend(cov_ind)

    # Wave 1 (W1-7): Unified visible-state Temporal Pixel Churn & A-B-A diagnostics (report-only)
    temporal_churn_metrics, temporal_aba_metrics = evaluate_scene_temporal_metrics(
        spec,
        composite_frames,
        layer_frames=layer_frames,
        layer_meta=layer_meta,
    )

    # Wave 3 (Rev 1.4.2 §8.2 & §8.3): Calibrated oversized-continuous-patch & motion_hierarchy diagnostics
    patch_findings, patch_exempt_audit, patch_diag_metrics = evaluate_scene_patch_diagnostics(
        spec,
        layer_meta=layer_meta,
        base_dir=base_dir,
    )
    findings.extend(patch_findings)

    mh_findings, mh_ind, mh_metrics = evaluate_motion_hierarchy_diagnostics(
        visual_plan,
        temporal_churn_metrics,
        layer_meta=layer_meta,
    )
    findings.extend(mh_findings)
    indeterminate.extend(mh_ind)

    # Task 7: Scene 3D Depth Planes & Ground-Contact Shadow/Attachment QA (Tier-3)
    findings.extend(
        _evaluate_scene_depth_and_ground_qa(
            spec,
            composite_frames,
            layer_frames=layer_frames,
            layer_meta=layer_meta,
            visual_plan=visual_plan,
            detail_telemetry=detail_telemetry,
            base_dir=base_dir,
            plan_dir=plan_dir,
        )
    )

    # Additive frame metadata on whole-loop QA-7 findings + paired evidence records
    all_scene_frames = list(range(n_frames))
    for qa7_rec in findings[qa7_start_idx:]:
        qa7_rec.setdefault("frame", 0)
        qa7_rec.setdefault("frames", list(all_scene_frames))
        if evidence_store is not None:
            coords_pt = [(int(p[0]), int(p[1])) for p in (qa7_rec.get("coords") or [])]
            bb = qa7_rec.get("bbox") or (_coords_bbox(coords_pt) if coords_pt else None)
            raw_ev_by_id[id(qa7_rec)] = {
                "per_frame": {
                    0: {
                        "frame": 0,
                        "bbox": list(bb) if bb is not None else None,
                        "coords": coords_pt,
                        "layer": qa7_rec.get("layer"),
                    }
                }
            }

    overridden = [
        {"source": "cli.--ignore", "key": c, "value": "ignored", "message": f"CLI ignored {c!r}"}
        for c in sorted(set(ignored_codes))
    ] + patch_exempt_audit
    findings = _filter_ignored_tier3(findings, ignored_codes)
    _populate_post_filter_evidence(findings, evidence_store, raw_ev_by_id, default_frame=0)

    tier4 = {
        "state": "PENDING_HUMAN_REVIEW",
        "code": "pending-human-review",
        "message": (
            "Automated scene QA enforces deterministic contracts and detects visual anomalies across QA-1..QA-7; "
            "AI semantic review and human artistic acceptance are required for Tier-4 sign-off."
        ),
    }
    return _build_four_tier_report(
        subject=str(spec.get("name", "scene")),
        findings=findings,
        indeterminate=indeterminate,
        overridden=overridden,
        tier4_record=tier4,
        metrics={
            "frames": n_frames,
            "asset_kind": "animated" if n_frames >= 2 else "static",
            "static_qa": static_metrics,
            "frame_coverage": frame_coverage,
            "seam": seam_metrics,
            "dither_shimmer": shimmer_metrics,
            "motion_coverage_integrity": cov_metrics,
            "temporal_churn": temporal_churn_metrics,
            "temporal_aba": temporal_aba_metrics,
            "motion_hierarchy": mh_metrics,
            "patch_diagnostics": patch_diag_metrics,
            "qa_stages": {
                "QA-1_structural": "evaluated",
                "QA-2_pixel_color": "evaluated",
                "QA-3_material_texture": "evaluated",
                "QA-4_spatial": "evaluated",
                "QA-5_lighting": "evaluated" if visual_plan else "limited_no_visual_plan",
                "QA-6_compositing": "evaluated",
                "QA-7_temporal": "evaluated" if n_frames >= 2 else "not_applicable_static",
            },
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
        if f.get("qa_stage") and f.get("severity"):
            disp_s = f"|{f['disposition']}" if f.get("disposition") else ""
            lines.append(f"{tag} [{tier_s}:{f['code']}|{f['qa_stage']}|{f['severity']}{disp_s}] {f['message']}")
        else:
            lines.append(f"{tag} [{tier_s}:{f['code']}] {f['message']}")
    if t4["state"] == "PENDING_HUMAN_REVIEW":
        lines.append(f"T4 [{t4['code']}] {t4['message']}")
    return "\n".join(lines)
