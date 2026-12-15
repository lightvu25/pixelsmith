"""Wave 6 (WP6.3) — Specialized Game-Art Workflows (Tileset, UI, Background, VFX).

Lightweight domain validators built on Pixelsmith's core 9-domain model, emitting
the standard 4-tier `pixelsmith-qa-report/1` JSON schema without bloating core
character/sprite authoring flows.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .anatomy import SpecError
from .anim import load_spec, resolve_frames
from .grid import Grid, load_grid
from .palette import srgb_to_lab
from .qa import QA_REPORT_SCHEMA, _layer_luminance_contrast, _orphan_mask_8conn


def _relative_luminance(rgb: Tuple[int, int, int]) -> float:
    def _lin(v: int) -> float:
        c = v / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _edge_wrap_metrics(edge_a: np.ndarray, edge_b: np.ndarray, pal_lab: np.ndarray) -> Tuple[float, float]:
    """Compare two 1D index edges (length N) returning (alpha_mismatch_ratio, mean_lab_delta_e)."""
    a_op = edge_a >= 0
    b_op = edge_b >= 0
    alpha_mismatch = float((a_op != b_op).mean()) if len(edge_a) else 0.0
    both = a_op & b_op
    if not both.any():
        return alpha_mismatch, 0.0
    la = pal_lab[edge_a[both]]
    lb = pal_lab[edge_b[both]]
    de = float(np.linalg.norm(la - lb, axis=-1).mean())
    return alpha_mismatch, de


def _make_report(
    kind: str,
    target: str,
    tier1: List[Dict[str, Any]],
    tier2: List[Dict[str, Any]],
    tier3: List[Dict[str, Any]],
    indeterminate: List[Dict[str, Any]],
    metrics: Dict[str, Any],
) -> Dict[str, Any]:
    norm_indet: List[Dict[str, Any]] = []
    for item in indeterminate:
        entry = dict(item)
        entry.setdefault("tier", "tier2_contracts")
        if "code" in entry and "check" not in entry:
            entry["check"] = entry["code"]
        elif "check" in entry and "code" not in entry:
            entry["code"] = entry["check"]
        norm_indet.append(entry)

    t1_ind = [x for x in norm_indet if x.get("tier") == "tier1_invariants"]
    t2_ind = [x for x in norm_indet if x.get("tier") == "tier2_contracts"]
    t3_ind = [x for x in norm_indet if x.get("tier") == "tier3_heuristics"]

    t1_state = "FAIL" if tier1 else ("INDETERMINATE" if t1_ind else "PASS")
    t2_state = "FAIL" if tier2 else ("INDETERMINATE" if t2_ind else "PASS")
    t3_state = "WARNING" if tier3 else ("INDETERMINATE" if t3_ind else "PASS")

    unified_findings: List[Dict[str, Any]] = []
    for f in tier1:
        unified_findings.append({"level": "fail", "tier": "tier1_invariants", **f})
    for f in tier2:
        unified_findings.append({"level": "fail", "tier": "tier2_contracts", **f})
    for f in tier3:
        unified_findings.append({"level": "warn", "tier": "tier3_heuristics", **f})

    return {
        "schema": QA_REPORT_SCHEMA,
        "subject": target,
        "kind": kind,
        "target": target,
        "summary": {
            "tier1_state": t1_state,
            "tier2_state": t2_state,
            "tier3_state": t3_state,
            "tier3_warnings": len(tier3),
            "tier4_artistic": "PENDING_HUMAN_REVIEW",
            "indeterminate_count": len(norm_indet),
            "overridden_count": 0,
        },
        "tier1_invariants": tier1,
        "tier2_contracts": tier2,
        "tier3_heuristics": tier3,
        "tier4_artistic": {
            "state": "PENDING_HUMAN_REVIEW",
            "code": "pending-human-review",
            "note": "Artistic quality cannot be auto-certified by deterministic domain checks.",
        },
        "indeterminate_checks": norm_indet,
        "overridden_checks": [],
        "findings": unified_findings,
        "metrics": metrics,
    }


# ---------------------------------------------------------------------------
# 1. Tileset Workflow (`pixelsmith tile check`, B27)
# ---------------------------------------------------------------------------


def check_tileset(
    grid: Grid,
    *,
    tile_size: Tuple[int, int] = (16, 16),
    seamless: bool = True,
    target_label: str = "tileset.pgrid",
) -> Dict[str, Any]:
    """Validate tile grid divisibility, seamless edge continuity, and repetition risks."""
    tw, th = int(tile_size[0]), int(tile_size[1])
    if tw <= 0 or th <= 0:
        raise SpecError(f"invalid tile size {tw}x{th}", code="invalid-spec-field")

    t1: List[Dict[str, Any]] = []
    t2: List[Dict[str, Any]] = []
    t3: List[Dict[str, Any]] = []
    indet: List[Dict[str, Any]] = []

    if grid.width % tw != 0 or grid.height % th != 0:
        t1.append({
            "code": "tile-grid-indivisible",
            "message": f"canvas {grid.width}x{grid.height} is not divisible by tile size {tw}x{th}",
        })
        return _make_report("tileset", target_label, t1, t2, t3, indet, {"tile_size": [tw, th]})

    cols = grid.width // tw
    rows = grid.height // th
    pal_lab = srgb_to_lab(np.array(grid.palette, dtype=np.uint8)) if grid.palette else np.zeros((0, 3))

    non_empty_tiles = 0
    seen_hashes: Dict[bytes, Tuple[int, int]] = {}
    duplicate_tiles: List[Tuple[Tuple[int, int], Tuple[int, int]]] = []
    seam_failures: List[Dict[str, Any]] = []
    max_h_de = 0.0
    max_v_de = 0.0

    for ry in range(rows):
        for rx in range(cols):
            sub = grid.data[ry * th : (ry + 1) * th, rx * tw : (rx + 1) * tw]
            if not (sub >= 0).any():
                continue
            non_empty_tiles += 1
            key = sub.tobytes()
            if key in seen_hashes:
                duplicate_tiles.append((seen_hashes[key], (rx, ry)))
            else:
                seen_hashes[key] = (rx, ry)

            # Check seamless wrap on each single tile (for 1x1 seamless tiles or per-tile wrap check)
            if seamless and (cols == 1 and rows == 1):
                h_am, h_de = _edge_wrap_metrics(sub[:, 0], sub[:, -1], pal_lab)
                v_am, v_de = _edge_wrap_metrics(sub[0, :], sub[-1, :], pal_lab)
                max_h_de = max(max_h_de, h_de)
                max_v_de = max(max_v_de, v_de)
                if h_am > 0.25 or h_de > 22.0:
                    seam_failures.append({"tile": [rx, ry], "axis": "horizontal", "alpha_mismatch": round(h_am, 3), "delta_e": round(h_de, 2)})
                if v_am > 0.25 or v_de > 22.0:
                    seam_failures.append({"tile": [rx, ry], "axis": "vertical", "alpha_mismatch": round(v_am, 3), "delta_e": round(v_de, 2)})

    # For multi-tile sheets when seamless=True, verify outer sheet wrap OR neighbor tile seam continuity
    if seamless and (cols > 1 or rows > 1):
        # Check horizontal adjacency across neighboring filled tiles in the sheet
        adj_checked = 0
        for ry in range(rows):
            for rx in range(cols - 1):
                left = grid.data[ry * th : (ry + 1) * th, rx * tw : (rx + 1) * tw]
                right = grid.data[ry * th : (ry + 1) * th, (rx + 1) * tw : (rx + 2) * tw]
                if (left >= 0).any() and (right >= 0).any():
                    adj_checked += 1
                    h_am, h_de = _edge_wrap_metrics(left[:, -1], right[:, 0], pal_lab)
                    max_h_de = max(max_h_de, h_de)
                    if h_am > 0.35 or h_de > 26.0:
                        seam_failures.append({"tiles": [[rx, ry], [rx + 1, ry]], "axis": "horizontal", "alpha_mismatch": round(h_am, 3), "delta_e": round(h_de, 2)})
        if adj_checked == 0:
            indet.append({"code": "tile-seam-mismatch", "reason": "no adjacent non-empty tile pairs to measure"})

    for sf in seam_failures:
        t2.append({
            "code": "tile-seam-mismatch",
            "message": f"seamless {sf['axis']} edge discontinuity (delta_e={sf['delta_e']}, alpha_mismatch={sf['alpha_mismatch']})",
            "detail": sf,
        })

    if duplicate_tiles:
        t3.append({
            "code": "tile-duplicate-warning",
            "message": f"{len(duplicate_tiles)} duplicate non-empty tile(s) found in {cols}x{rows} tileset",
            "duplicates": [[list(a), list(b)] for a, b in duplicate_tiles[:8]],
        })

    orph_count = int(_orphan_mask_8conn(grid.data).sum())
    if orph_count > max(4, int(0.03 * max(1, int((grid.data >= 0).sum())))):
        t3.append({
            "code": "tile-repetition-risk",
            "message": f"high 1px speckle count ({orph_count}px) may create visible tiling grid noise when repeated",
        })

    return _make_report(
        "tileset",
        target_label,
        t1,
        t2,
        t3,
        indet,
        {
            "tile_size": [tw, th],
            "grid_cells": [cols, rows],
            "non_empty_tiles": non_empty_tiles,
            "duplicate_tiles": len(duplicate_tiles),
            "max_horiz_seam_delta_e": round(max_h_de, 2),
            "max_vert_seam_delta_e": round(max_v_de, 2),
        },
    )


# ---------------------------------------------------------------------------
# 2. UI Sprite & 9-Slice Workflow (`pixelsmith ui check`, B28)
# ---------------------------------------------------------------------------


def check_ui_sprite(
    grid: Grid,
    *,
    nine_slice: Optional[Tuple[int, int, int, int]] = None,
    state_grids: Optional[Sequence[Tuple[str, Grid]]] = None,
    target_label: str = "ui.pgrid",
) -> Dict[str, Any]:
    """Validate 9-slice border stretch invariance, WCAG contrast ratio >= 3.0, and multi-state alignment."""
    t1: List[Dict[str, Any]] = []
    t2: List[Dict[str, Any]] = []
    t3: List[Dict[str, Any]] = []
    indet: List[Dict[str, Any]] = []

    if nine_slice is not None:
        l, r, top, bot = (int(v) for v in nine_slice)
        if l < 0 or r < 0 or top < 0 or bot < 0 or (l + r) >= grid.width or (top + bot) >= grid.height:
            t1.append({
                "code": "ui-nine-slice-bounds",
                "message": f"invalid 9-slice borders L={l},R={r},T={top},B={bot} for {grid.width}x{grid.height} sprite",
            })
        else:
            # Top & bottom stretchable strips [l : w-r] must be horizontally uniform per row
            corrupt_strips: List[str] = []
            if top > 0:
                strip_top = grid.data[:top, l : grid.width - r]
                if strip_top.shape[1] > 1 and not bool((strip_top == strip_top[:, :1]).all()):
                    corrupt_strips.append("top")
            if bot > 0:
                strip_bot = grid.data[grid.height - bot :, l : grid.width - r]
                if strip_bot.shape[1] > 1 and not bool((strip_bot == strip_bot[:, :1]).all()):
                    corrupt_strips.append("bottom")
            if l > 0:
                strip_l = grid.data[top : grid.height - bot, :l]
                if strip_l.shape[0] > 1 and not bool((strip_l == strip_l[:1, :]).all()):
                    corrupt_strips.append("left")
            if r > 0:
                strip_r = grid.data[top : grid.height - bot, grid.width - r :]
                if strip_r.shape[0] > 1 and not bool((strip_r == strip_r[:1, :]).all()):
                    corrupt_strips.append("right")
            if corrupt_strips:
                t2.append({
                    "code": "ui-nine-slice-stretch-corrupt",
                    "message": f"9-slice stretchable strip(s) {corrupt_strips} contain non-uniform pixels that will smear when scaled",
                    "strips": corrupt_strips,
                })
            # Check outer silhouette symmetry when symmetric borders declared
            if l == r and top == bot:
                op = grid.data >= 0
                if not bool((op == op[:, ::-1]).all()):
                    t3.append({
                        "code": "ui-border-asymmetry",
                        "message": "UI sprite silhouette is horizontally asymmetric despite symmetric L==R 9-slice borders",
                    })
    else:
        indet.append({"code": "ui-nine-slice-stretch-corrupt", "reason": "no --nine-slice borders specified"})

    # Luminance contrast ratio across used colors
    used = sorted({int(v) for v in np.unique(grid.data) if v >= 0})
    contrast_ratio = 1.0
    if len(used) >= 2:
        lums = [_relative_luminance(grid.palette[i]) for i in used]
        contrast_ratio = (max(lums) + 0.05) / (min(lums) + 0.05)
        if contrast_ratio < 3.0:
            t2.append({
                "code": "ui-contrast-insufficient",
                "message": f"UI contrast ratio {contrast_ratio:.2f}:1 is below 3.0:1 readability floor",
            })
    else:
        t2.append({
            "code": "ui-contrast-insufficient",
            "message": f"UI sprite uses {len(used)} color(s); cannot form >= 3.0:1 contrast hierarchy",
        })

    # Multi-state alignment (normal vs hover/pressed/disabled)
    base_pal_set = set(grid.palette)
    if state_grids:
        for sname, sg in state_grids:
            if (sg.width, sg.height) != (grid.width, grid.height):
                t1.append({
                    "code": "ui-state-dimension-mismatch",
                    "message": f"UI state {sname!r} size {sg.width}x{sg.height} != base {grid.width}x{grid.height}",
                })
            used_s = {sg.palette[int(v)] for v in np.unique(sg.data) if v >= 0}
            extra = used_s - base_pal_set
            if extra:
                t2.append({
                    "code": "ui-state-palette-drift",
                    "message": f"UI state {sname!r} introduces {len(extra)} off-palette color(s) not in base UI palette",
                })

    return _make_report(
        "ui",
        target_label,
        t1,
        t2,
        t3,
        indet,
        {
            "size": [grid.width, grid.height],
            "colors_used": len(used),
            "contrast_ratio": round(contrast_ratio, 2),
            "states_checked": len(state_grids or []),
        },
    )


# ---------------------------------------------------------------------------
# 3. Parallax Background Workflow (`pixelsmith bg check`, B30)
# ---------------------------------------------------------------------------


def check_background(
    layer_grids: Sequence[Tuple[str, Grid]],
    *,
    seamless_x: bool = True,
    target_label: str = "background",
) -> Dict[str, Any]:
    """Validate parallax depth-plane value/chroma separation and horizontal wrap continuity."""
    if not layer_grids:
        raise SpecError("at least one background layer .pgrid is required", code="invalid-spec-field")

    t1: List[Dict[str, Any]] = []
    t2: List[Dict[str, Any]] = []
    t3: List[Dict[str, Any]] = []
    indet: List[Dict[str, Any]] = []

    h0 = layer_grids[0][1].height
    plane_stats: List[Dict[str, Any]] = []
    for lname, g in layer_grids:
        if g.height != h0:
            t1.append({
                "code": "bg-layer-height-mismatch",
                "message": f"layer {lname!r} height {g.height} != first layer height {h0}",
            })
        op = g.data >= 0
        if not op.any():
            t1.append({"code": "bg-empty-layer", "message": f"background layer {lname!r} has 0 opaque pixels"})
            continue
        pal_lab = srgb_to_lab(np.array(g.palette, dtype=np.uint8))
        px_lab = pal_lab[g.data[op]]
        mean_l = float(px_lab[:, 0].mean())
        std_l = float(px_lab[:, 0].std())
        mean_c = float(np.hypot(px_lab[:, 1], px_lab[:, 2]).mean())
        _, edge_c, _ = _layer_luminance_contrast(np.asarray(g.to_image(1), dtype=np.uint8))

        seam_am, seam_de = (0.0, 0.0)
        if seamless_x:
            seam_am, seam_de = _edge_wrap_metrics(g.data[:, 0], g.data[:, -1], pal_lab)
            if seam_am > 0.20 or seam_de > 22.0:
                t2.append({
                    "code": "bg-horizontal-seam",
                    "message": f"layer {lname!r} horizontal wrap seam discontinuity (delta_e={seam_de:.1f}, alpha_mismatch={seam_am:.2f})",
                })

        orph = int(_orphan_mask_8conn(g.data).sum())
        if orph > max(8, int(0.04 * int(op.sum()))):
            t3.append({
                "code": "bg-high-frequency-clutter",
                "message": f"layer {lname!r} has {orph} isolated 1px pixels that may clutter foreground readability",
            })

        plane_stats.append({
            "layer": lname,
            "size": [g.width, g.height],
            "mean_l": round(mean_l, 2),
            "contrast_std_l": round(std_l, 2),
            "edge_contrast": round(edge_c, 2),
            "mean_chroma": round(mean_c, 2),
            "seam_delta_e": round(seam_de, 2),
        })

    # Check value/chroma separation between adjacent depth planes (farthest -> nearest)
    min_plane_sep: Optional[float] = None
    if len(plane_stats) >= 2:
        seps = []
        for i in range(len(plane_stats) - 1):
            a, b = plane_stats[i], plane_stats[i + 1]
            sep = math.hypot(a["mean_l"] - b["mean_l"], (a["mean_chroma"] - b["mean_chroma"]) * 0.7)
            seps.append(sep)
            if sep < 6.0:
                t2.append({
                    "code": "bg-depth-separation-weak",
                    "message": f"weak depth separation ({sep:.1f}) between {a['layer']!r} and {b['layer']!r} (< 6.0 Lab distance)",
                })
        min_plane_sep = round(min(seps), 2)
        bg_p, fg_p = plane_stats[0], plane_stats[-1]
        if (
            bg_p["contrast_std_l"] > fg_p["contrast_std_l"] + 2.0
            and bg_p["edge_contrast"] > fg_p["edge_contrast"] + 0.5
        ):
            t3.append({
                "code": "bg-flat-depth-planes",
                "bg_layer": bg_p["layer"],
                "fg_layer": fg_p["layer"],
                "message": (
                    f"background plane {bg_p['layer']!r} contrast (std_L*={bg_p['contrast_std_l']:.1f}, "
                    f"edge={bg_p['edge_contrast']:.1f}) exceeds foreground plane {fg_p['layer']!r} "
                    f"(std_L*={fg_p['contrast_std_l']:.1f}, edge={fg_p['edge_contrast']:.1f}); "
                    f"compress distant background contrast"
                ),
            })
    else:
        indet.append({"code": "bg-depth-separation-weak", "reason": "single layer provided; pass 2+ planes (BG MG FG) to check depth separation"})

    return _make_report(
        "background",
        target_label,
        t1,
        t2,
        t3,
        indet,
        {"planes": plane_stats, "min_plane_separation": min_plane_sep},
    )


# ---------------------------------------------------------------------------
# 4. VFX Workflow (`pixelsmith vfx check`, B29)
# ---------------------------------------------------------------------------


def check_vfx(
    target_path: str | Path,
    *,
    oneshot: bool = True,
    workspace_root: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate VFX emissive brightness hierarchy, one-shot dissipation, and loop contract."""
    p = Path(target_path)
    t1: List[Dict[str, Any]] = []
    t2: List[Dict[str, Any]] = []
    t3: List[Dict[str, Any]] = []
    indet: List[Dict[str, Any]] = []

    if p.suffix.lower() == ".pgrid":
        grids = [load_grid(str(p))]
        loop_flag = False
        is_anim = False
    else:
        spec = load_spec(str(p), workspace_root=workspace_root)
        rframes = resolve_frames(spec)
        grids = [rf.grid for rf in rframes]
        loop_flag = bool(spec.loop)
        is_anim = True

    if is_anim and oneshot and loop_flag:
        t2.append({
            "code": "vfx-oneshot-loop-flag",
            "message": "one-shot VFX spec declares loop=true (expected loop=false; pass --looping for persistent ambient VFX)",
        })

    areas: List[int] = []
    peak_luma = 0.0
    best_contrast = 0.0
    for fi, g in enumerate(grids):
        op = g.data >= 0
        area = int(op.sum())
        areas.append(area)
        if area == 0:
            continue
        pal_lab = srgb_to_lab(np.array(g.palette, dtype=np.uint8))
        l_vals = pal_lab[g.data[op], 0]
        f_max = float(l_vals.max())
        f_med = float(np.median(l_vals))
        peak_luma = max(peak_luma, f_max)
        best_contrast = max(best_contrast, f_max - f_med)

    if peak_luma < 72.0:
        t2.append({
            "code": "vfx-emissive-hierarchy",
            "message": f"VFX peak luminance L*={peak_luma:.1f} is below bright emissive threshold (72.0)",
        })
    elif best_contrast < 10.0:
        t2.append({
            "code": "vfx-emissive-hierarchy",
            "message": f"VFX core-to-falloff luminance span ({best_contrast:.1f}) is flat (< 10.0 L*)",
        })

    peak_area = max(areas) if areas else 0
    if is_anim and oneshot and len(areas) >= 3:
        if peak_area == 0:
            t1.append({"code": "vfx-empty-sequence", "message": "VFX animation has 0 opaque pixels across all frames"})
        elif areas[-1] >= int(peak_area * 0.85):
            t2.append({
                "code": "vfx-dissipation-missing",
                "message": f"one-shot VFX final frame area ({areas[-1]}px) does not dissipate from peak ({peak_area}px)",
            })
    elif not is_anim:
        indet.append({"code": "vfx-dissipation-missing", "reason": "static .pgrid provided; temporal dissipation requires spec.json"})

    return _make_report(
        "vfx",
        str(p),
        t1,
        t2,
        t3,
        indet,
        {
            "frames": len(grids),
            "peak_luma_lab": round(peak_luma, 2),
            "core_falloff_span_lab": round(best_contrast, 2),
            "peak_area_px": peak_area,
            "final_area_px": areas[-1] if areas else 0,
            "loop": loop_flag,
        },
    )
