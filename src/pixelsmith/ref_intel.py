"""Wave 5 — Reference Intelligence & Confidence-Gated Reference-Assisted Authoring.

Wraps `clean.py` without replacing it. Emits inspectable `pixelsmith-ref-analysis/1`
hypotheses with explicit per-field and per-pixel confidence scores (`0.0..1.0`):
  - Any field with `confidence < 0.85` MUST set `review_required: true`.
  - Any pixel with assignment confidence `< 0.70` MUST map to `?` (`PART_UNKNOWN`)
    in draft `master.parts` so `anatomy check --strict` refuses to lock until reviewed.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .anatomy import PART_NONE, PART_UNKNOWN, SpecError, connected_components_mask, format_parts_grid
from .clean import clean_image, detect_scale, extract_palette, quantize_to_indices
from .grid import TRANSPARENT, Grid, load_grid
from .palette import CHARSET, RGB, load_palette, srgb_to_lab, to_hex
from .qa import _orphan_mask_8conn
from .visual_plan import new_visual_plan, save_visual_plan

REF_ANALYSIS_SCHEMA = "pixelsmith-ref-analysis/1"


class RefIntelError(SpecError):
    """Reference intelligence analysis or conversion error."""


def _conf_band(score: float) -> str:
    if score >= 0.85:
        return "high"
    if score >= 0.70:
        return "medium"
    return "low"


def _conf_entry(value: Any, confidence: float, evidence: str) -> Dict[str, Any]:
    c = round(max(0.0, min(1.0, float(confidence))), 3)
    return {
        "value": value,
        "confidence": c,
        "band": _conf_band(c),
        "review_required": c < 0.85,
        "evidence": evidence,
    }


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ingestion_diagnostics(
    img: Image.Image,
    explicit_size: Optional[Tuple[int, int]],
    palette: Optional[Sequence[RGB]] = None,
    colors: int = 16,
) -> Dict[str, Any]:
    rgba = np.asarray(img.convert("RGBA"))
    h, w = rgba.shape[:2]
    alpha = rgba[..., 3]
    non_empty = alpha > 0
    semi_alpha = (alpha > 0) & (alpha < 255)
    halo_ratio = float(semi_alpha.sum()) / float(max(1, int(non_empty.sum())))

    # Corner background agreement
    corners = np.array([rgba[0, 0, :3], rgba[0, w - 1, :3], rgba[h - 1, 0, :3], rgba[h - 1, w - 1, :3]], dtype=np.float64)
    corner_alpha = np.array([rgba[0, 0, 3], rgba[0, w - 1, 3], rgba[h - 1, 0, 3], rgba[h - 1, w - 1, 3]], dtype=np.float64)
    corner_spread = float(np.max(np.linalg.norm(corners - corners.mean(axis=0), axis=1)))
    bg_transparent = bool((corner_alpha < 128).all())
    bg_agree = 1.0 if bg_transparent else max(0.0, min(1.0, 1.0 - corner_spread / 120.0))

    # Color count inflation & scale detection
    rgb_op = rgba[alpha >= 128, :3]
    unique_colors = int(len(np.unique(rgb_op, axis=0))) if len(rgb_op) else 0
    pal_probe: List[RGB] = list(palette) if palette else (extract_palette(img.convert("RGBA"), colors) if len(rgb_op) else [(0, 0, 0)])
    idx_probe = quantize_to_indices(img.convert("RGBA"), pal_probe)
    det_scale = detect_scale(idx_probe, len(pal_probe))
    scale_purity = 0.0
    if det_scale is not None and det_scale >= 2 and (w % det_scale == 0) and (h % det_scale == 0):
        # Measure intra-block std to assess how crisp/pixel-pure the source grid is
        blocks = rgba[..., :3].reshape(h // det_scale, det_scale, w // det_scale, det_scale, 3)
        block_std = float(blocks.std(axis=(1, 3)).mean())
        scale_purity = max(0.0, min(1.0, 1.0 - block_std / 35.0))
    elif w <= 128 and h <= 128 and halo_ratio < 0.02 and unique_colors <= 62:
        scale_purity = 0.95

    if halo_ratio > 0.25 and scale_purity < 0.4 and explicit_size is None:
        verdict = "poor_reference_warn"
    elif not bg_transparent and bg_agree < 0.65:
        verdict = "noisy_bg_review"
    elif explicit_size is None and (det_scale is None or scale_purity < 0.65):
        verdict = "needs_explicit_size"
    else:
        verdict = "clean_ready"

    return {
        "source_size": [w, h],
        "unique_colors": unique_colors,
        "semi_alpha_halo_ratio": round(halo_ratio, 4),
        "bg_transparent": bg_transparent,
        "corner_bg_agreement": round(bg_agree, 3),
        "detected_scale": det_scale,
        "scale_purity": round(scale_purity, 3),
        "ingestion_verdict": verdict,
    }


def _compute_pixel_confidence_map(
    src_rgba: np.ndarray,
    grid: Grid,
    halo_ratio: float,
    scale_purity: float,
) -> np.ndarray:
    """Estimate per-pixel confidence (0..1) on the snapped target grid from source block variance, alpha halo, and color-boundary mixing."""
    sh, sw = src_rgba.shape[:2]
    gh, gw = grid.height, grid.width
    conf = np.zeros((gh, gw), dtype=np.float32)
    op = grid.data >= 0
    if not op.any():
        return conf

    # Map each target pixel (x, y) to its source block in src_rgba
    bh = max(1.0, sh / float(gh))
    bw = max(1.0, sw / float(gw))
    pal_lab = srgb_to_lab(np.array(grid.palette, dtype=np.uint8)) if grid.palette else np.zeros((0, 3))

    for gy in range(gh):
        y0 = int(round(gy * bh))
        y1 = max(y0 + 1, min(sh, int(round((gy + 1) * bh))))
        for gx in range(gw):
            if not op[gy, gx]:
                continue
            x0 = int(round(gx * bw))
            x1 = max(x0 + 1, min(sw, int(round((gx + 1) * bw))))
            blk = src_rgba[y0:y1, x0:x1]
            blk_a = blk[..., 3]
            semi = float(((blk_a > 0) & (blk_a < 255)).mean())
            rgb_std = float(blk[..., :3].astype(np.float64).std(axis=(0, 1)).mean())
            # High block variance or semi-transparent halo sharply reduces pixel confidence
            c_val = 1.0 - min(0.55, rgb_std / 60.0) - min(0.45, semi * 0.85)
            # Distance from quantized palette color
            if len(pal_lab) > 0:
                mean_rgb = blk[..., :3].mean(axis=(0, 1)).astype(np.uint8).reshape(1, 3)
                d_lab = float(np.linalg.norm(srgb_to_lab(mean_rgb)[0] - pal_lab[int(grid.data[gy, gx])]))
                c_val -= min(0.30, max(0.0, d_lab - 6.0) / 60.0)
            conf[gy, gx] = float(max(0.05, min(1.0, c_val)))

    # Penalize isolated 1px orphans (often quantization noise/bleed)
    orph = _orphan_mask_8conn(grid.data)
    conf[orph] = np.minimum(conf[orph], 0.55)

    # Penalize thin 1px bridges between distinct color ramps when source wasn't pixel-pure
    if scale_purity < 0.85 or halo_ratio > 0.05:
        d = grid.data
        pad = np.pad(d, 1, constant_values=-1)
        # Count distinct neighbor colors around each pixel
        for gy in range(gh):
            for gx in range(gw):
                if not op[gy, gx]:
                    continue
                nbrs = {int(pad[gy + 1 + dy, gx + 1 + dx]) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dx, dy) != (0, 0)}
                nbrs.discard(-1)
                if len(nbrs) >= 4:
                    conf[gy, gx] = min(float(conf[gy, gx]), 0.62)
    return conf


def _cluster_palette_ramps(grid: Grid) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Group used palette entries into CIE Lab material ramps and detect near-duplicate colors."""
    used = sorted({int(v) for v in np.unique(grid.data) if v >= 0})
    if not used:
        return [], []
    rgb_arr = np.array([grid.palette[i] for i in used], dtype=np.uint8)
    lab_arr = srgb_to_lab(rgb_arr)

    near_dups: List[Dict[str, Any]] = []
    for i in range(len(used)):
        for j in range(i + 1, len(used)):
            de = float(np.linalg.norm(lab_arr[i] - lab_arr[j]))
            if de < 6.0:
                near_dups.append({
                    "chars": [CHARSET[used[i]], CHARSET[used[j]]],
                    "delta_e": round(de, 2),
                })

    # Partition colors by chroma/hue angle (neutral/outline vs warm vs cool vs green)
    groups: Dict[str, List[int]] = {}
    for k, cidx in enumerate(used):
        L, a, b = float(lab_arr[k, 0]), float(lab_arr[k, 1]), float(lab_arr[k, 2])
        chroma = math.hypot(a, b)
        if L < 22.0 or chroma < 10.0:
            key = "neutral_outline"
        else:
            ang = math.degrees(math.atan2(b, a)) % 360.0
            if ang < 95.0 or ang >= 315.0:
                key = "warm_ramp"
            elif 95.0 <= ang < 190.0:
                key = "foliage_green"
            else:
                key = "cool_ramp"
        groups.setdefault(key, []).append(cidx)

    ramps: List[Dict[str, Any]] = []
    for idx_r, (gname, c_list) in enumerate(sorted(groups.items())):
        px_cnt = sum(int((grid.data == ci).sum()) for ci in c_list)
        conf = 0.88 if len(c_list) <= 5 and not near_dups else 0.72
        ramps.append({
            "id": f"mat_{idx_r}_{gname}",
            "ramp_family": gname,
            "palette_chars": [CHARSET[ci] for ci in c_list],
            "pixel_count": px_cnt,
            "confidence": round(conf, 3),
            "band": _conf_band(conf),
            "review_required": conf < 0.85,
        })
    return ramps, near_dups


def _propose_part_hypotheses(
    grid: Grid,
    ramps: Sequence[Dict[str, Any]],
    conf_map: np.ndarray,
) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
    """Generate draft candidate part grid (`cand_0..`) marking pixels with confidence < 0.70 as PART_UNKNOWN."""
    h, w = grid.height, grid.width
    op = grid.data >= 0
    draft_parts = np.full((h, w), PART_NONE, dtype=np.int16)
    char_to_ramp: Dict[int, int] = {}
    for r_i, r in enumerate(ramps):
        for ch in r["palette_chars"]:
            char_to_ramp[CHARSET.find(ch)] = r_i

    # Build connected regions per non-neutral ramp; merge tiny (<6px) fragments into largest neighbor
    region_grid = np.full((h, w), -1, dtype=np.int32)
    next_id = 0
    for r_i, r in enumerate(ramps):
        if r["ramp_family"] == "neutral_outline":
            continue
        rmask = np.zeros((h, w), dtype=bool)
        for ch in r["palette_chars"]:
            rmask |= (grid.data == CHARSET.find(ch))
        for comp in connected_components_mask(rmask, 8):
            if len(comp) >= 4:
                for px, py in comp:
                    region_grid[py, px] = next_id
                next_id += 1

    # Fallback if sprite is monochromatic/neutral-only
    if next_id == 0 and op.any():
        for comp in connected_components_mask(op, 8):
            for px, py in comp:
                region_grid[py, px] = next_id
            next_id += 1

    # Flood-assign remaining opaque pixels (outlines & tiny flecks) to nearest labeled region
    unassigned = op & (region_grid < 0)
    if unassigned.any() and next_id > 0:
        for _ in range(max(h, w)):
            ys, xs = np.nonzero(unassigned)
            if len(ys) == 0:
                break
            progressed = False
            for py, px in zip(ys.tolist(), xs.tolist()):
                nbrs = []
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = py + dy, px + dx
                        if 0 <= ny < h and 0 <= nx < w and region_grid[ny, nx] >= 0:
                            nbrs.append(int(region_grid[ny, nx]))
                if nbrs:
                    region_grid[py, px] = max(set(nbrs), key=nbrs.count)
                    unassigned[py, px] = False
                    progressed = True
            if not progressed:
                region_grid[unassigned] = 0
                break

    # Cap to top 12 largest candidate parts; fold micro-regions into largest touching region
    counts = {rid: int((region_grid == rid).sum()) for rid in range(next_id) if (region_grid == rid).any()}
    ordered_ids = sorted(counts.keys(), key=lambda r: -counts[r])[:12]
    remap = {old_id: new_i for new_i, old_id in enumerate(ordered_ids)}

    for py in range(h):
        for px in range(w):
            if not op[py, px]:
                continue
            if float(conf_map[py, px]) < 0.70:
                draft_parts[py, px] = PART_UNKNOWN
            else:
                rid = int(region_grid[py, px])
                draft_parts[py, px] = remap.get(rid, 0)

    # Compact surviving positive part indices to 0..K-1 (some regions may have become all PART_UNKNOWN)
    surviving = sorted({int(v) for v in np.unique(draft_parts) if v >= 0})
    compact = {old_v: ci for ci, old_v in enumerate(surviving)}
    if surviving:
        remapped = draft_parts.copy()
        for old_v, ci in compact.items():
            remapped[draft_parts == old_v] = ci
        draft_parts = remapped

    # Compute adjacency & per-candidate stats
    part_hyps: List[Dict[str, Any]] = []
    for new_i in range(len(surviving)):
        pmask = draft_parts == new_i
        cnt = int(pmask.sum())
        if cnt == 0:
            continue
        mean_c = float(conf_map[pmask].mean())
        # Adjacency via 1px dilation
        pad = np.pad(pmask, 1, constant_values=False)
        dil = pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:]
        adj_vals = sorted({int(v) for v in np.unique(draft_parts[dil & (~pmask)]) if v >= 0})
        part_hyps.append({
            "id": f"cand_{new_i}",
            "pixel_count": cnt,
            "adjacent_to": [f"cand_{a}" for a in adj_vals],
            "confidence": round(mean_c, 3),
            "band": _conf_band(mean_c),
            "review_required": True,  # Candidate semantic parts ALWAYS require human/agent naming & review!
        })

    return draft_parts, part_hyps


def _estimate_lighting(grid: Grid) -> Dict[str, Any]:
    op = grid.data >= 0
    if int(op.sum()) < 20 or not grid.palette:
        return _conf_entry("none", 0.30, "insufficient interior pixels for directional lighting estimate")
    pad = np.pad(op, 1, constant_values=False)
    interior = op & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    if int(interior.sum()) < 12:
        return _conf_entry("none", 0.35, "too few interior pixels after excluding 1px contour")
    pal = np.array(grid.palette, dtype=np.float64)
    luma = 0.2126 * pal[:, 0] + 0.7152 * pal[:, 1] + 0.0722 * pal[:, 2]
    ys, xs = np.nonzero(interior)
    lv = luma[grid.data[ys, xs]]
    if float(np.std(lv)) < 8.0:
        return _conf_entry("ambient", 0.60, "flat-cel uniform interior luminance")
    cx, cy = float(xs.mean()), float(ys.mean())
    dx = xs.astype(np.float64) - cx
    dy = ys.astype(np.float64) - cy
    w_l = lv - float(lv.mean())
    gx = float((dx * w_l).mean())
    gy = float((dy * w_l).mean())
    mag = math.hypot(gx, gy)
    if mag < 1.0:
        return _conf_entry("ambient", 0.45, "weak or symmetric luminance gradient")
    ang = math.degrees(math.atan2(gy, gx))
    # Map angle to canonical light_dir
    if -157.5 <= ang < -112.5:
        ldir = "top-left"
    elif -112.5 <= ang < -67.5:
        ldir = "top"
    elif -67.5 <= ang < -22.5:
        ldir = "top-right"
    elif -22.5 <= ang < 22.5:
        ldir = "side-right"
    elif 22.5 <= ang < 157.5:
        ldir = "bottom"
    else:
        ldir = "side-left"
    conf = min(0.84, 0.45 + min(0.39, mag / 120.0))  # Always review_required (<0.85) as heuristic
    return _conf_entry(ldir, conf, f"luminance gradient ({gx:+.1f}, {gy:+.1f}) -> {ldir}")


def render_ref_analysis_preview(
    src_img: Image.Image,
    grid: Grid,
    conf_map: np.ndarray,
    draft_parts: np.ndarray,
    out_path: str | Path,
) -> Path:
    """Render 4-panel preview: (1) Input Ref, (2) Snapped Grid, (3) Confidence Heatmap, (4) Candidate Parts + `?`."""
    scale = max(2, min(8, 192 // max(grid.width, grid.height)))
    pw, ph = grid.width * scale, grid.height * scale
    pad, label_h = 8, 16
    W = 4 * pw + 5 * pad
    H = ph + label_h + 2 * pad
    canvas = Image.new("RGBA", (W, H), (236, 236, 242, 255))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    # Panel 1: Original reference resized nearest/thumbnail into (pw, ph)
    p1 = src_img.convert("RGBA").resize((pw, ph), Image.Resampling.NEAREST)
    # Panel 2: Snapped grid
    p2 = grid.to_image(scale)
    # Panel 3: Confidence heatmap (green >= 0.85, amber 0.70..0.85, red < 0.70)
    hm = np.zeros((grid.height, grid.width, 4), dtype=np.uint8)
    op = grid.data >= 0
    hm[op & (conf_map >= 0.85)] = (56, 183, 100, 255)
    hm[op & (conf_map >= 0.70) & (conf_map < 0.85)] = (255, 205, 117, 255)
    hm[op & (conf_map < 0.70)] = (220, 48, 70, 255)
    p3 = Image.fromarray(hm, "RGBA").resize((pw, ph), Image.Resampling.NEAREST)
    # Panel 4: Candidate parts colored distinctly, with bright magenta for `?` (PART_UNKNOWN)
    part_colors = [
        (65, 166, 246), (239, 125, 87), (167, 240, 112), (255, 205, 117),
        (177, 62, 83), (115, 239, 247), (148, 176, 194), (93, 39, 93),
        (56, 183, 100), (59, 93, 201), (37, 113, 121), (86, 108, 134),
    ]
    ov = np.zeros((grid.height, grid.width, 4), dtype=np.uint8)
    for gy in range(grid.height):
        for gx in range(grid.width):
            pv = int(draft_parts[gy, gx])
            if pv == PART_UNKNOWN:
                ov[gy, gx] = (255, 0, 255, 255)
            elif pv >= 0:
                r, g_c, b = part_colors[pv % len(part_colors)]
                ov[gy, gx] = (r, g_c, b, 255)
    p4 = Image.fromarray(ov, "RGBA").resize((pw, ph), Image.Resampling.NEAREST)

    titles = ["1: Input Reference", "2: Snapped Grid", "3: Confidence Heatmap", "4: Candidate Parts (?=pink)"]
    for i, (title, im) in enumerate(zip(titles, (p1, p2, p3, p4))):
        cx = pad + i * (pw + pad)
        draw.text((cx, pad), title, fill=(30, 30, 45, 255), font=font)
        canvas.alpha_composite(im, (cx, pad + label_h))

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(out_p), format="PNG")
    return out_p


def analyze_reference(
    image_path: str | Path,
    out_dir: str | Path,
    *,
    palette: Optional[Sequence[RGB]] = None,
    palette_source: Optional[str] = None,
    colors: int = 16,
    size: Optional[Tuple[int, int]] = None,
    scale: Optional[int] = None,
    remove_bg: bool = False,
) -> Dict[str, Any]:
    """Run WP5.1 + WP5.2 reference diagnostics, decomposition, confidence scoring, and 4-panel preview."""
    img_p = Path(image_path)
    if not img_p.is_file():
        raise RefIntelError(f"reference image not found: {img_p}", code="missing-referenced-file")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    with Image.open(img_p) as raw_im:
        src_img = raw_im.copy()
    src_rgba = np.asarray(src_img.convert("RGBA"))

    ing = _ingestion_diagnostics(src_img, explicit_size=size, palette=palette, colors=colors)
    grid, clean_rep = clean_image(
        src_img,
        palette=palette,
        colors=colors,
        size=size,
        scale=scale,
        despeckle=False,
        remove_bg=remove_bg,
    )

    conf_map = _compute_pixel_confidence_map(src_rgba, grid, ing["semi_alpha_halo_ratio"], ing["scale_purity"])
    ramps, near_dups = _cluster_palette_ramps(grid)
    draft_parts, part_hyps = _propose_part_hypotheses(grid, ramps, conf_map)
    lighting = _estimate_lighting(grid)

    # Silhouette & symmetry metrics
    op = grid.data >= 0
    bb = grid.bbox()
    sym_score = 0.0
    if bb is not None:
        sub = op[bb[1] : bb[3] + 1, bb[0] : bb[2] + 1]
        sym_score = float((sub == sub[:, ::-1]).mean())
    sil_conf = max(0.35, min(0.98, 1.0 - ing["semi_alpha_halo_ratio"] * 1.4 - (0.0 if ing["bg_transparent"] else (1.0 - ing["corner_bg_agreement"]) * 0.5)))

    low_conf_px = int((op & (conf_map < 0.70)).sum())
    orph = _orphan_mask_8conn(grid.data)
    orph_coords = [(int(x), int(y)) for y, x in zip(*np.nonzero(orph))]

    # Save working snapped grid, confidence array, draft parts, and 4-panel preview
    snapped_p = out / "snapped.pgrid"
    grid.save(str(snapped_p))
    conf_p = out / "confidence_map.npy"
    np.save(str(conf_p), conf_map)
    preview_p = render_ref_analysis_preview(src_img, grid, conf_map, draft_parts, out / "ref_analysis_4panel.png")

    part_names = [p["id"] for p in part_hyps] or ["cand_0"]
    draft_parts_p = out / "draft_master.parts"
    draft_parts_p.write_text(format_parts_grid(draft_parts, part_names), encoding="utf-8")

    analysis: Dict[str, Any] = {
        "schema": REF_ANALYSIS_SCHEMA,
        "source_image": str(img_p),
        "source_sha256": _file_sha256(img_p),
        "palette_source": palette_source or ",".join(to_hex(c) for c in grid.palette),
        "ingestion": ing,
        "ingestion_verdict": ing["ingestion_verdict"],
        "output_size": [grid.width, grid.height],
        "clean_method": clean_rep["method"],
        "silhouette": {
            "bbox": [bb[0], bb[1], bb[2] - bb[0] + 1, bb[3] - bb[1] + 1] if bb else None,
            "opaque_px": int(op.sum()),
            "symmetry": round(sym_score, 3),
            "confidence": round(sil_conf, 3),
            "band": _conf_band(sil_conf),
            "review_required": sil_conf < 0.85,
        },
        "lighting": lighting,
        "materials": ramps,
        "near_duplicate_colors": near_dups,
        "part_hypotheses": part_hyps,
        "low_confidence_pixels": low_conf_px,
        "orphan_candidates": orph_coords[:64],
        "artifacts": {
            "snapped_pgrid": snapped_p.name,
            "draft_parts": draft_parts_p.name,
            "confidence_map": conf_p.name,
            "preview_4panel": preview_p.name,
        },
    }
    json_p = out / "ref_analysis.json"
    json_p.write_text(json.dumps(analysis, indent=2) + "\n", encoding="utf-8")
    return analysis


def convert_ref_analysis(
    analysis_path: str | Path,
    out_dir: str | Path,
    *,
    subject: Optional[str] = None,
) -> Dict[str, Any]:
    """Convert reviewed `ref_analysis.json` into editable `.pgrid`, draft `visual_plan.json`, `?`-marked `master.parts`, and `repair_todo.json`."""
    ap = Path(analysis_path)
    if ap.is_dir():
        ap = ap / "ref_analysis.json"
    if not ap.is_file():
        raise RefIntelError(f"ref_analysis.json not found: {ap}", code="missing-referenced-file")
    data = json.loads(ap.read_text(encoding="utf-8"))
    if data.get("schema") != REF_ANALYSIS_SCHEMA:
        raise RefIntelError(f"invalid ref_analysis schema {data.get('schema')!r}", code="invalid-spec-field")

    from .anatomy import resolve_contained_file

    src_dir = ap.parent.resolve(strict=True)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    # 1. Copy locked-palette master.pgrid (contained strictly inside src_dir)
    snapped_p = resolve_contained_file(
        src_dir, data["artifacts"]["snapped_pgrid"], src_dir, src_dir, max_leading_up=0, err_cls=RefIntelError
    )
    grid = load_grid(str(snapped_p))
    master_p = out / "master.pgrid"
    grid.save(str(master_p))

    # 2. Copy draft master.parts preserving explicit `?` (PART_UNKNOWN) on low-confidence (<0.70) pixels!
    draft_parts_src = resolve_contained_file(
        src_dir, data["artifacts"]["draft_parts"], src_dir, src_dir, max_leading_up=0, err_cls=RefIntelError
    )
    parts_p = out / "master.parts"
    parts_p.write_text(draft_parts_src.read_text(encoding="utf-8"), encoding="utf-8")

    # 3. Build editable draft visual_plan.json linked to source_ref_analysis
    mats: Dict[str, Dict[str, Any]] = {}
    surface_map = {
        "neutral_outline": "matte",
        "warm_ramp": "wood",
        "foliage_green": "foliage",
        "cool_ramp": "metal",
    }
    for m in data.get("materials") or []:
        mats[m["id"]] = {
            "palette_chars": list(m["palette_chars"]),
            "surface_class": surface_map.get(m.get("ramp_family", ""), "matte"),
            "notes": f"draft from ref_analysis (confidence={m['confidence']}, review_required={m['review_required']})",
        }
    ldir = data.get("lighting", {}).get("value", "none")
    if ldir not in ("top-left", "top-right", "top", "front", "side-left", "side-right", "bottom", "ambient", "none"):
        ldir = "none"
    vp = new_visual_plan(
        subject=subject or Path(data["source_image"]).stem,
        canvas=data["output_size"],
        palette_source="master.pgrid",
        light_dir=ldir,
        anatomy_mode="semantic_parts",
        materials=mats,
    )
    vp["source_ref_analysis"] = ap.name
    vp["anatomy"]["parts_summary"] = [p["id"] for p in data.get("part_hypotheses") or []]
    vp_p = save_visual_plan(vp, out / "visual_plan.json")

    # 4. Build draft repair_todo.json feeding directly into Workflow D (Repair)
    todos: List[Dict[str, Any]] = []
    if data.get("low_confidence_pixels", 0) > 0:
        todos.append({
            "priority": "high",
            "category": "unresolved_part_ownership",
            "count": data["low_confidence_pixels"],
            "action": "Resolve '?' (PART_UNKNOWN) pixels in master.parts before running `pixelsmith anatomy check --strict`.",
        })
    if data.get("orphan_candidates"):
        todos.append({
            "priority": "medium",
            "category": "orphan_speck_review",
            "count": len(data["orphan_candidates"]),
            "coords": data["orphan_candidates"][:16],
            "action": "Either declare purposeful 1px glints/eyes in visual_plan.pixel_grammar.intentional_1px or patch noise away.",
        })
    if data.get("near_duplicate_colors"):
        todos.append({
            "priority": "medium",
            "category": "near_duplicate_palette",
            "pairs": data["near_duplicate_colors"],
            "action": "Review near-duplicate palette colors (delta_e < 6.0) and collapse if unintended.",
        })
    todo_p = out / "repair_todo.json"
    todo_p.write_text(json.dumps({"schema": "pixelsmith-repair-todo/1", "items": todos}, indent=2) + "\n", encoding="utf-8")

    return {
        "master_pgrid": str(master_p),
        "visual_plan": str(vp_p),
        "draft_parts": str(parts_p),
        "repair_todo": str(todo_p),
        "low_confidence_pixels": int(data.get("low_confidence_pixels", 0)),
        "todo_count": len(todos),
    }


# ---------------------------------------------------------------------------
# WP5.4: Task-Scoped Visual Reference Picker (`pixelsmith ref pick`)
# ---------------------------------------------------------------------------


def pick_visual_references(
    task: str,
    *,
    index_path: str | Path,
    max_results: int = 3,
) -> Dict[str, Any]:
    """Parse `visual-index.md` ## Catalog and return <= max_results relevant references."""
    p = Path(index_path)
    if not p.is_file():
        raise RefIntelError(f"visual index not found: {p}", code="missing-referenced-file")
    text = p.read_text(encoding="utf-8")
    m = re.search(r"^## Catalog\s*$", text, flags=re.M)
    if not m:
        return {"task": task, "status": "INDEX_EMPTY", "matches": []}
    rest = text[m.end() :]
    nxt = re.search(r"^## ", rest, flags=re.M)
    block = rest[: nxt.start()] if nxt else rest
    table = [ln.strip() for ln in block.splitlines() if ln.strip().startswith("|")]
    if len(table) < 3:
        return {"task": task, "status": "INDEX_EMPTY", "matches": []}

    split = lambda ln: [c.strip().replace(r"\|", "|") for c in re.split(r"(?<!\\)\|", ln.strip("|"))]
    headers = split(table[0])
    rows = [dict(zip(headers, split(ln))) for ln in table[2:] if len(split(ln)) == len(headers)]
    if not rows:
        return {"task": task, "status": "INDEX_EMPTY", "matches": []}

    terms = [t for t in re.findall(r"[a-z0-9]+", task.lower()) if len(t) >= 2]
    scored: List[Tuple[int, Dict[str, str]]] = []
    for row in rows:
        hay = " ".join([
            row.get("Category", ""),
            row.get("Applicable tasks", ""),
            row.get("Visual lessons", ""),
        ]).lower()
        score = sum(2 if t in row.get("Category", "").lower() else (1 if t in hay else 0) for t in terms)
        if score > 0 or not terms:
            scored.append((score, row))
    scored.sort(key=lambda x: (-x[0], x[1].get("ID", "")))
    cap = max(1, min(3, int(max_results)))
    picks = [
        {
            "id": r.get("ID"),
            "image": r.get("Image"),
            "category": r.get("Category"),
            "visual_lessons": r.get("Visual lessons"),
            "cautions": r.get("Cautions"),
            "redistribution": r.get("Redistribution"),
            "permission_evidence": r.get("Permission Evidence"),
        }
        for _sc, r in scored[:cap]
    ]
    return {"task": task, "status": "OK" if picks else "NO_MATCH", "matches": picks}


def _default_visual_index_path() -> Optional[Path]:
    pkg_cand = Path(__file__).resolve().parents[2] / "skills" / "pixelsmith" / "references" / "visual-index.md"
    if pkg_cand.is_file():
        return pkg_cand
    cwd = Path.cwd().resolve()
    for base in (cwd, *cwd.parents):
        cand = base / "skills" / "pixelsmith" / "references" / "visual-index.md"
        if cand.is_file():
            return cand
    return None


_L1_CATEGORY_RULES: Dict[str, Tuple[str, str]] = {
    "animation": ("animation-principles.md §Motion Hierarchy", "Lead with primary body mass before secondary cloth/hair follow-through; use ease-in/out spacing."),
    "secondary": ("visual-index.md §Animation Principles", "Keep attachment sockets locked while lagging flexible tips across 1-2px arcs; avoid rigid block motion."),
    "cloth": ("visual-index.md §Materials", "Soft cloth drapes and trails airflow with soft midtone folds; preserve value hierarchy and outline crispness."),
    "foliage": ("visual-index.md §Pixel Clusters Shading", "Animate coherent leaf clusters as grouped blobs rather than scattering 1px noise or checkerboard fizz."),
    "slime": ("visual-discipline.md §Silhouette & Outline", "Preserve continuous outer outline luminance during squash/stretch; never clip or wash away silhouette contours."),
    "metal": ("visual-index.md §Materials", "Hard rigid materials (metal, stone, bone, glass) translate/rotate rigidly with crisp specular edges; never rubber-bend."),
}


def build_reference_brief(
    task: str,
    *,
    index_path: Optional[str | Path] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    anatomy: Optional[Any] = None,
    acceptance_records: Optional[Sequence[Dict[str, Any]]] = None,
    max_refs: int = 3,
) -> Dict[str, Any]:
    """Build a 4-level epistemic `ReferenceBrief` (`L1..L4`) without fabricating unindexed visual claims.

    When `visual-index.md` ## Catalog has 0 rows (`INDEX_EMPTY`), `L2_curated_observations` stays `[]`
    and never scans `references/visual/` filenames directly.
    """
    idx_p = Path(index_path) if index_path is not None else _default_visual_index_path()
    if idx_p is not None and idx_p.is_file():
        picked = pick_visual_references(task, index_path=idx_p, max_results=max_refs)
    else:
        picked = {"task": task, "status": "INDEX_EMPTY", "matches": []}

    task_terms = set(re.findall(r"[a-z0-9]+", task.lower()))
    l1_rules: List[Dict[str, str]] = []
    for key, (cite, rule) in _L1_CATEGORY_RULES.items():
        if key in task_terms or key in ("animation", "secondary"):
            l1_rules.append({"source": cite, "rule": rule})

    l2_obs: List[Dict[str, Any]] = []
    l4_prec: List[Dict[str, Any]] = []
    if picked["status"] == "OK":
        for m in picked["matches"]:
            entry = {
                "id": m["id"],
                "image": m["image"],
                "category": m["category"],
                "visual_lessons": m["visual_lessons"],
                "cautions": m["cautions"],
                "inspected": True,
            }
            l2_obs.append(entry)
            if str(m.get("redistribution", "")).strip().lower() == "explicitly confirmed":
                l4_prec.append({"id": m["id"], "source": "visual-index.md", "category": m["category"]})

    if acceptance_records:
        for rec in acceptance_records:
            if isinstance(rec, dict) and rec.get("verdict") == "accepted":
                l4_prec.append({
                    "source": "acceptance.json",
                    "animation_name": rec.get("animation_name"),
                    "reviewer": rec.get("reviewer"),
                })

    l3_hypotheses: List[Dict[str, Any]] = []
    if isinstance(visual_plan, dict) and isinstance(visual_plan.get("materials"), dict):
        for mname, mdef in sorted(visual_plan["materials"].items()):
            if not isinstance(mdef, dict):
                continue
            scls = str(mdef.get("surface_class", "")).strip().lower()
            parts = list(mdef.get("assigned_parts") or [])
            if not parts:
                continue
            rigid_veto = scls in {"metal", "stone", "bone", "glass"}
            l3_hypotheses.append({
                "material": mname,
                "surface_class": scls,
                "parts": parts,
                "hypothesis": "rigid_veto_default" if rigid_veto else "material_shading_ramp_available",
                "review_required": True,
            })
    if anatomy is not None and hasattr(anatomy, "parts"):
        l3_hypotheses.append({
            "hypothesis": "pin_and_joint_hierarchy_loaded_from_anatomy",
            "part_count": len(anatomy.parts),
            "review_required": True,
        })

    return {
        "schema": "pixelsmith-reference-brief/1",
        "task": task,
        "index_status": picked["status"],
        "L1_documented_rules": l1_rules,
        "L2_curated_observations": l2_obs,
        "L3_motion_hypotheses": l3_hypotheses,
        "L4_approved_precedents": l4_prec,
    }
