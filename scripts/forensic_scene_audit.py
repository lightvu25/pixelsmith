#!/usr/bin/env python3
"""Deterministic Wave 0 Forensic Scene & Sequence Audit Tool.

Reproduces temporal, palette, occlusion, shadow, focal-energy, rotation,
spatial-phase, and container (GIF/APNG/Aseprite/OD-F) measurements for any
built `pixelsmith-scene/1` package, and emits machine-readable JSON plus
native-1x and nearest-neighbor enlarged visual forensic plates.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import math
import statistics
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.aseprite_io import read_aseprite_rgba
from pixelsmith.review_pack import escape_json_for_html_script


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
    """Pack (..., 4) uint8 RGBA into uint32 for fast exact equality tests."""
    a = arr.astype(np.uint32)
    return a[..., 0] | (a[..., 1] << 8) | (a[..., 2] << 16) | (a[..., 3] << 24)


def pack_rgb(arr: np.ndarray) -> np.ndarray:
    """Pack (..., >=3) uint8 RGB into uint32."""
    a = arr.astype(np.uint32)
    return a[..., 0] | (a[..., 1] << 8) | (a[..., 2] << 16)


def parse_hex_palette(hex_list: Sequence[str]) -> set[int]:
    out: set[int] = set()
    for hx in hex_list:
        s = hx.strip().lstrip("#")
        if len(s) >= 6:
            r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
            out.add(r | (g << 8) | (b << 16))
    return out


def compute_aba(packed_frames: np.ndarray) -> Dict[str, Any]:
    """Compute both non-cyclic (t=1..N-2) and cyclic (t=0..N-1 mod N) A-B-A stats.

    A-B-A at frame t means: F[t] != F[t-1] AND F[t-1] == F[t+1].
    """
    n, h, w = packed_frames.shape
    if n < 3:
        zero_map = np.zeros((h, w), dtype=np.int32)
        return {
            "non_cyclic": {"events": 0, "unique_pixels": 0, "pixels_ge3": 0, "max_per_pixel": 0},
            "cyclic": {"events": 0, "unique_pixels": 0, "pixels_ge3": 0, "max_per_pixel": 0},
            "_map_cyclic": zero_map,
            "_map_non_cyclic": zero_map,
        }

    # Non-cyclic: t in 1..N-2
    nc_prev = packed_frames[:-2]
    nc_curr = packed_frames[1:-1]
    nc_next = packed_frames[2:]
    nc_mask = (nc_curr != nc_prev) & (nc_prev == nc_next)
    nc_counts = nc_mask.sum(axis=0).astype(np.int32)

    # Cyclic: t in 0..N-1
    c_prev = np.roll(packed_frames, 1, axis=0)
    c_curr = packed_frames
    c_next = np.roll(packed_frames, -1, axis=0)
    c_mask = (c_curr != c_prev) & (c_prev == c_next)
    c_counts = c_mask.sum(axis=0).astype(np.int32)

    def _summarize(cnt: np.ndarray) -> Dict[str, int]:
        return {
            "events": int(cnt.sum()),
            "unique_pixels": int((cnt > 0).sum()),
            "pixels_ge3": int((cnt >= 3).sum()),
            "max_per_pixel": int(cnt.max()) if cnt.size else 0,
        }

    return {
        "non_cyclic": _summarize(nc_counts),
        "cyclic": _summarize(c_counts),
        "_map_cyclic": c_counts,
        "_map_non_cyclic": nc_counts,
    }


def compute_step_diffs(packed_frames: np.ndarray) -> Dict[str, Any]:
    """Compute changed pixel counts between consecutive frames (non-cyclic & cyclic)."""
    n = packed_frames.shape[0]
    if n < 2:
        return {
            "non_cyclic_series": [],
            "cyclic_series": [],
            "non_cyclic_stats": {},
            "cyclic_stats": {},
        }

    nc = [int((packed_frames[i + 1] != packed_frames[i]).sum()) for i in range(n - 1)]
    seam = int((packed_frames[0] != packed_frames[-1]).sum())
    cyc = nc + [seam]

    def _stats(series: List[int]) -> Dict[str, Any]:
        med = float(statistics.median(series))
        mx = max(series)
        mn = min(series)
        mean_v = float(statistics.mean(series))
        ratio = round(mx / med, 4) if med > 0 else (None if mx == 0 else float("inf"))
        return {
            "min": int(mn),
            "median": round(med, 2),
            "mean": round(mean_v, 2),
            "max": int(mx),
            "max_frame_idx": int(series.index(mx)),
            "max_to_median_ratio": ratio,
            "total_pixel_frame_changes": int(sum(series)),
        }

    nc_st = _stats(nc)
    cyc_st = _stats(cyc)
    med_nc = nc_st["median"]
    cyc_st["seam_diff"] = seam
    cyc_st["seam_to_median_nc_ratio"] = round(seam / med_nc, 4) if med_nc > 0 else (0.0 if seam == 0 else None)

    return {
        "non_cyclic_series": nc,
        "cyclic_series": cyc,
        "non_cyclic_stats": nc_st,
        "cyclic_stats": cyc_st,
    }


def ever_changing_mask(packed_frames: np.ndarray) -> np.ndarray:
    """Boolean (H, W) mask of pixels that take >=2 distinct values across frames."""
    if packed_frames.shape[0] <= 1:
        return np.zeros(packed_frames.shape[1:], dtype=bool)
    return (packed_frames != packed_frames[0:1]).any(axis=0)


def bbox_of_mask(mask: np.ndarray) -> Optional[List[int]]:
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


def count_8conn_components(mask: np.ndarray) -> Tuple[int, int]:
    """Return (total_components, single_pixel_islands) using 8-connectivity."""
    h, w = mask.shape
    visited = np.zeros((h, w), dtype=bool)
    ys, xs = np.nonzero(mask)
    total = 0
    singles = 0
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if visited[y0, x0]:
            continue
        total += 1
        stack = [(y0, x0)]
        visited[y0, x0] = True
        size = 0
        while stack:
            cy, cx = stack.pop()
            size += 1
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
        if size == 1:
            singles += 1
    return total, singles


def inspect_gif(gif_path: Path, ref_comp: Optional[np.ndarray] = None) -> Dict[str, Any]:
    if not gif_path.is_file():
        return {"exists": False}
    durations: List[int] = []
    disposals: List[Any] = []
    unique_colors_per_frame: List[int] = []
    max_diffs: List[int] = []
    diff_px_counts: List[int] = []
    with Image.open(gif_path) as im:
        n_frames = getattr(im, "n_frames", 1)
        size = list(im.size)
        loop = im.info.get("loop", None)
        mode = im.mode
        for fi in range(n_frames):
            im.seek(fi)
            durations.append(int(im.info.get("duration", 0)))
            disposals.append(getattr(im, "disposal_method", None))
            arr = np.asarray(im.convert("RGBA"), dtype=np.uint8)
            unique_colors_per_frame.append(int(np.unique(pack_rgb(arr)).size))
            if ref_comp is not None and fi < ref_comp.shape[0] and arr.shape == ref_comp[fi].shape:
                d = np.abs(arr.astype(np.int16) - ref_comp[fi].astype(np.int16))
                max_diffs.append(int(d.max()))
                diff_px_counts.append(int((d.max(axis=-1) > 0).sum()))
    total_ms = sum(durations)
    res: Dict[str, Any] = {
        "exists": True,
        "path": str(gif_path),
        "bytes": gif_path.stat().st_size,
        "sha256": sha256_file(gif_path),
        "size": size,
        "mode": mode,
        "n_frames": int(n_frames),
        "loop": loop,
        "durations_ms": durations,
        "unique_durations_ms": sorted(set(durations)),
        "total_duration_ms": int(total_ms),
        "effective_fps": round((n_frames * 1000.0) / total_ms, 4) if total_ms > 0 else None,
        "disposals": sorted({str(x) for x in disposals}),
        "unique_rgb_per_frame_min_max": [min(unique_colors_per_frame), max(unique_colors_per_frame)],
    }
    if max_diffs:
        total_px = ref_comp.shape[1] * ref_comp.shape[2]
        res["vs_composite_max_channel_diff"] = max(max_diffs)
        res["vs_composite_mean_diff_px"] = round(statistics.mean(diff_px_counts), 1)
        res["vs_composite_mean_diff_pct"] = round(100.0 * statistics.mean(diff_px_counts) / total_px, 2)
    return res


def inspect_apng(apng_path: Path, ref_comp: Optional[np.ndarray] = None) -> Dict[str, Any]:
    if not apng_path.is_file():
        return {"exists": False}
    durations: List[int] = []
    max_diffs: List[int] = []
    diff_px_counts: List[int] = []
    with Image.open(apng_path) as im:
        n_frames = getattr(im, "n_frames", 1)
        size = list(im.size)
        loop = im.info.get("loop", None)
        for fi in range(n_frames):
            im.seek(fi)
            durations.append(int(im.info.get("duration", 0)))
            arr = np.asarray(im.convert("RGBA"), dtype=np.uint8)
            if ref_comp is not None and fi < ref_comp.shape[0] and arr.shape == ref_comp[fi].shape:
                d = np.abs(arr.astype(np.int16) - ref_comp[fi].astype(np.int16))
                max_diffs.append(int(d.max()))
                diff_px_counts.append(int((d.max(axis=-1) > 0).sum()))
    total_ms = sum(durations)
    res: Dict[str, Any] = {
        "exists": True,
        "path": str(apng_path),
        "bytes": apng_path.stat().st_size,
        "sha256": sha256_file(apng_path),
        "size": size,
        "n_frames": int(n_frames),
        "loop": loop,
        "durations_ms": durations,
        "unique_durations_ms": sorted(set(durations)),
        "total_duration_ms": int(total_ms),
        "effective_fps": round((n_frames * 1000.0) / total_ms, 4) if total_ms > 0 else None,
    }
    if max_diffs:
        res["vs_composite_max_channel_diff"] = max(max_diffs)
        res["vs_composite_total_diff_px"] = int(sum(diff_px_counts))
    return res


def inspect_aseprite(ase_path: Path, ref_comp: Optional[np.ndarray] = None) -> Dict[str, Any]:
    if not ase_path.is_file():
        return {"exists": False}
    doc = read_aseprite_rgba(ase_path)
    max_diff = 0
    diff_px = 0
    if ref_comp is not None:
        for fi in range(min(len(doc.composite_rgba), ref_comp.shape[0])):
            d = np.abs(doc.composite_rgba[fi].astype(np.int16) - ref_comp[fi].astype(np.int16))
            max_diff = max(max_diff, int(d.max()))
            diff_px += int((d.max(axis=-1) > 0).sum())
    return {
        "exists": True,
        "path": str(ase_path),
        "bytes": ase_path.stat().st_size,
        "sha256": sha256_file(ase_path),
        "size": [doc.width, doc.height],
        "color_depth": doc.color_depth,
        "n_frames": len(doc.composite_rgba),
        "durations_ms": list(doc.frame_durations_ms),
        "total_duration_ms": int(sum(doc.frame_durations_ms)),
        "n_layers": len(doc.layers),
        "layers": [
            {
                "name": l.name,
                "blend_mode": l.blend_mode,
                "opacity": l.opacity,
                "visible": l.visible,
            }
            for l in doc.layers
        ],
        "tags": [
            {
                "name": t.name,
                "from_frame": t.from_frame,
                "to_frame": t.to_frame,
                "direction": t.direction,
                "repeat": t.repeat,
            }
            for t in doc.tags
        ],
        "vs_composite_max_channel_diff": max_diff,
        "vs_composite_total_diff_px": diff_px,
    }


def analyze_scene_details_spatial_phase(scene_path: Path) -> Dict[str, Any]:
    """Audit detail centroids vs declared phases in scene.json to test spatial coherence."""
    raw = json.loads(scene_path.read_text(encoding="utf-8"))
    bdir = scene_path.parent
    from pixelsmith.grid import load_grid

    results: Dict[str, Any] = {}
    for ld in raw.get("layers", []):
        lid = ld["id"]
        details = ld.get("details") or []
        if not details:
            continue
        lay_ox, lay_oy = ld.get("offset", [0, 0])
        items: List[Dict[str, Any]] = []
        for dd in details:
            ops = dd.get("operators") or []
            if not ops:
                continue
            cx = cy = None
            area = 0
            if dd.get("source"):
                g = load_grid(bdir / dd["source"])
                mask = g.data >= 0
                dox, doy = dd.get("offset", [0, 0])
                ys, xs = np.nonzero(mask)
                if len(xs):
                    cx = round(float(xs.mean()) + dox + lay_ox, 2)
                    cy = round(float(ys.mean()) + doy + lay_oy, 2)
                    area = int(len(xs))
            elif dd.get("mask") and isinstance(dd["mask"], list) and len(dd["mask"]) == 4:
                mx, my, mw, mh = dd["mask"]
                cx = round(mx + mw / 2.0 + lay_ox, 2)
                cy = round(my + mh / 2.0 + lay_oy, 2)
                area = mw * mh
            op0 = ops[0]
            items.append({
                "id": dd["id"],
                "cx": cx,
                "cy": cy,
                "area": area,
                "op_kind": op0.get("kind"),
                "phase_rad": float(op0.get("phase_rad", 0.0)),
                "cycles_per_loop": int(op0.get("cycles_per_loop", 1)),
                "amplitude_px": op0.get("amplitude_px", op0.get("amp_x", op0.get("angle_deg"))),
            })
        # Pearson correlation of cx vs phase_rad for items with cx
        valid = [it for it in items if it["cx"] is not None]
        corr_x = None
        if len(valid) >= 3:
            xs_v = np.array([it["cx"] for it in valid], dtype=np.float64)
            ph_v = np.array([it["phase_rad"] for it in valid], dtype=np.float64)
            if xs_v.std() > 0 and ph_v.std() > 0:
                corr_x = round(float(np.corrcoef(xs_v, ph_v)[0, 1]), 4)
        results[lid] = {
            "animated_detail_count": len(items),
            "op_kinds": sorted({it["op_kind"] for it in items}),
            "cycles_set": sorted({it["cycles_per_loop"] for it in items}),
            "pearson_cx_vs_phase_rad": corr_x,
            "details": items,
        }
    return results


def analyze_patch_bloat(scene_path: Path) -> Dict[str, Any]:
    raw = json.loads(scene_path.read_text(encoding="utf-8"))
    bdir = scene_path.parent
    out: Dict[str, Any] = {}
    total_bytes = 0
    total_lines = 0
    total_files = 0
    for ld in raw.get("layers", []):
        if ld.get("kind") == "sprite" and str(ld.get("source", "")).endswith(".json"):
            sp = bdir / ld["source"]
            if not sp.is_file():
                continue
            sraw = json.loads(sp.read_text(encoding="utf-8"))
            p_bytes: List[int] = []
            p_lines: List[int] = []
            for fr in sraw.get("frames", []):
                if fr.get("patch"):
                    pp = sp.parent / fr["patch"]
                    if pp.is_file():
                        txt = pp.read_text(encoding="utf-8")
                        p_bytes.append(pp.stat().st_size)
                        p_lines.append(len(txt.splitlines()))
            tb = sum(p_bytes)
            tl = sum(p_lines)
            total_bytes += tb
            total_lines += tl
            total_files += len(p_bytes)
            out[ld["id"]] = {
                "patch_files": len(p_bytes),
                "total_bytes": tb,
                "total_lines": tl,
                "min_lines": min(p_lines) if p_lines else 0,
                "median_lines": round(statistics.median(p_lines), 1) if p_lines else 0,
                "max_lines": max(p_lines) if p_lines else 0,
            }
    return {
        "total_patch_files": total_files,
        "total_bytes": total_bytes,
        "total_lines": total_lines,
        "by_layer": out,
    }


def save_heatmap_overlay(base_rgba: np.ndarray, counts: np.ndarray, out_path: Path, *, max_cap: int = 8) -> None:
    """Render composite dimmed to 35% + hot red/yellow/magenta A-B-A or motion heatmap."""
    h, w = base_rgba.shape[:2]
    vis = (base_rgba[..., :3].astype(np.float32) * 0.35).astype(np.uint8)
    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[..., :3] = vis
    out[..., 3] = 255

    m1 = (counts >= 1) & (counts < 3)
    m3 = (counts >= 3) & (counts < max_cap)
    mhi = counts >= max_cap
    out[m1, :3] = (255, 200, 40)   # yellow: 1-2 toggles
    out[m3, :3] = (255, 70, 30)    # orange-red: 3-7 toggles
    out[mhi, :3] = (255, 0, 220)   # magenta: >=8 toggles
    Image.fromarray(out, mode="RGBA").save(out_path)


def save_occlusion_overlay(
    comp0: np.ndarray,
    rays_alpha: np.ndarray,
    occluder_masks: Dict[str, np.ndarray],
    out_path: Path,
) -> None:
    """Highlight sunlight pixels drawn over foreground/midground solid occluders."""
    h, w = comp0.shape[:2]
    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[..., :3] = (comp0[..., :3].astype(np.float32) * 0.35).astype(np.uint8)
    out[..., 3] = 255
    # Show raw sun rays in dim yellow
    out[rays_alpha > 0, :3] = (140, 130, 40)
    colors = {
        "07_old_building_corner": (255, 40, 40),
        "08_cat_sitting": (255, 0, 255),
        "09_right_trees_trunks": (0, 220, 255),
        "10_right_trees_canopy": (50, 255, 90),
        "11_individual_leaves": (255, 140, 0),
    }
    for lid, col in colors.items():
        if lid in occluder_masks:
            ov = (rays_alpha > 0) & occluder_masks[lid]
            out[ov, :3] = col
    Image.fromarray(out, mode="RGBA").save(out_path)


def save_nearest_crop_strip(
    frames: np.ndarray,
    crop_box: Tuple[int, int, int, int],
    frame_indices: Sequence[int],
    scale: int,
    out_path: Path,
    *,
    label_prefix: str = "f",
) -> None:
    """Save a crisp nearest-neighbor zoomed multi-frame strip for visual inspection."""
    x0, y0, x1, y1 = crop_box
    cw, ch = x1 - x0, y1 - y0
    pad = 4
    header = 16
    sw, sh = cw * scale, ch * scale
    total_w = len(frame_indices) * sw + (len(frame_indices) + 1) * pad
    total_h = sh + header + 2 * pad
    canvas = Image.new("RGBA", (total_w, total_h), (20, 22, 30, 255))
    draw = ImageDraw.Draw(canvas)
    for i, fi in enumerate(frame_indices):
        crop = frames[fi, y0:y1, x0:x1]
        im = Image.fromarray(crop, mode="RGBA").resize((sw, sh), resample=Image.Resampling.NEAREST)
        px = pad + i * (sw + pad)
        py = pad + header
        canvas.paste(im, (px, py))
        draw.text((px + 2, pad + 1), f"{label_prefix}{fi:02d}", fill=(235, 240, 255, 255))
    canvas.save(out_path)


def audit_package(
    pkg_dir: Path,
    *,
    scene_path: Optional[Path] = None,
    visual_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    manifest_p = pkg_dir / "manifest.json"
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    name = manifest["name"]
    w, h = manifest["canvas_size"]
    n_frames = len(manifest["frames"])

    # Load declared palette
    declared_pal_hex: List[str] = manifest.get("palette") or []
    if not declared_pal_hex and scene_path is not None and scene_path.is_file():
        sraw = json.loads(scene_path.read_text(encoding="utf-8"))
        declared_pal_hex = sraw.get("palette") or []
    declared_pal_set = parse_hex_palette(declared_pal_hex)

    # Load authoritative composite frames
    comp_frames_list = []
    comp_hashes: Dict[str, str] = {}
    for fr in manifest["frames"]:
        cp = pkg_dir / fr["composite_png"]
        comp_frames_list.append(load_rgba(cp))
        comp_hashes[fr["composite_png"]] = sha256_file(cp)
    comp = np.stack(comp_frames_list, axis=0)  # (N, H, W, 4)
    comp_p_rgba = pack_rgba(comp)
    comp_p_rgb = pack_rgb(comp)

    # Composite A-B-A
    comp_aba_rgba = compute_aba(comp_p_rgba)
    comp_aba_rgb = compute_aba(comp_p_rgb)
    comp_steps = compute_step_diffs(comp_p_rgba)

    # Composite Palette Forensics
    per_frame_unique_rgb = [int(np.unique(comp_p_rgb[i]).size) for i in range(n_frames)]
    all_comp_rgb = np.unique(comp_p_rgb)
    in_pal_colors = [int(c) for c in all_comp_rgb if int(c) in declared_pal_set]
    off_pal_colors = [int(c) for c in all_comp_rgb if int(c) not in declared_pal_set]
    # Exact pixel share off-palette on Frame 0 and across all frames
    pal_arr = np.array(sorted(declared_pal_set), dtype=np.uint32)
    off_mask_all = ~np.isin(comp_p_rgb, pal_arr) if len(pal_arr) else np.zeros_like(comp_p_rgb, dtype=bool)
    comp_palette_info = {
        "declared_palette_count": len(declared_pal_set),
        "composite_union_unique_rgb": int(all_comp_rgb.size),
        "composite_frame0_unique_rgb": per_frame_unique_rgb[0],
        "composite_per_frame_unique_rgb_min": min(per_frame_unique_rgb),
        "composite_per_frame_unique_rgb_median": round(statistics.median(per_frame_unique_rgb), 1),
        "composite_per_frame_unique_rgb_max": max(per_frame_unique_rgb),
        "on_palette_unique_rgb": len(in_pal_colors),
        "off_palette_unique_rgb": len(off_pal_colors),
        "off_palette_pixel_share_pct_all_frames": round(100.0 * float(off_mask_all.mean()), 2),
        "off_palette_pixel_share_pct_frame0": round(100.0 * float(off_mask_all[0].mean()), 2),
    }

    # Load all Form B layers & analyze each
    layer_arrays: Dict[str, np.ndarray] = {}
    layer_reports: Dict[str, Any] = {}
    total_layer_pixel_frame_changes = 0

    for lmeta in manifest["layers"]:
        lid = lmeta["id"]
        folder_key = f"{int(lmeta['z']):02d}_{lid}"
        # Reconstruct full N frames for every layer
        l_frames_list: List[np.ndarray] = []
        if lmeta.get("static"):
            arr0 = load_rgba(pkg_dir / lmeta["image"])
            l_frames_list = [arr0] * n_frames
        else:
            for frel in lmeta["frames"]:
                fpath = frel["path"] if isinstance(frel, dict) else frel
                l_frames_list.append(load_rgba(pkg_dir / fpath))
        l_arr = np.stack(l_frames_list, axis=0)
        layer_arrays[folder_key] = l_arr

        l_p_rgba = pack_rgba(l_arr)
        l_p_rgb = pack_rgb(l_arr)
        l_aba_rgba = compute_aba(l_p_rgba)
        l_aba_rgb = compute_aba(l_p_rgb)
        l_steps = compute_step_diffs(l_p_rgba)
        ever_chg = ever_changing_mask(l_p_rgba)
        ever_chg_px = int(ever_chg.sum())
        total_layer_pixel_frame_changes += l_steps["cyclic_stats"].get("total_pixel_frame_changes", 0)

        # Palette & alpha checks for this layer
        alpha = l_arr[..., 3]
        non_empty = alpha > 0
        partial_alpha_px = int(((alpha > 0) & (alpha < 255)).sum())
        if non_empty.any():
            l_u_rgb = np.unique(l_p_rgb[non_empty])
            l_off_colors = int((~np.isin(l_u_rgb, pal_arr)).sum()) if len(pal_arr) else 0
            l_u_cnt = int(l_u_rgb.size)
        else:
            l_u_cnt = 0
            l_off_colors = 0

        opaque_counts = [int((l_arr[i, ..., 3] > 0).sum()) for i in range(n_frames)]
        entry: Dict[str, Any] = {
            "z": int(lmeta["z"]),
            "id": lid,
            "folder_key": folder_key,
            "static": bool(lmeta.get("static")),
            "blend_mode": lmeta.get("blend_mode", "normal"),
            "opacity": int(lmeta.get("opacity", 255)),
            "separability": lmeta.get("separability", "independent_layer"),
            "opaque_px_min_max": [min(opaque_counts), max(opaque_counts)],
            "opaque_bbox_f0": bbox_of_mask(l_arr[0, ..., 3] > 0),
            "ever_changing_px": ever_chg_px,
            "unique_rgb_non_transparent": l_u_cnt,
            "off_palette_rgb_count": l_off_colors,
            "partial_alpha_pixel_frames": partial_alpha_px,
            "aba_rgba": {
                "non_cyclic": l_aba_rgba["non_cyclic"],
                "cyclic": l_aba_rgba["cyclic"],
            },
            "aba_rgb": {
                "non_cyclic": l_aba_rgb["non_cyclic"],
                "cyclic": l_aba_rgb["cyclic"],
            },
            "step_diffs": l_steps,
        }

        # Special motion-compensated A-B-A for morning_city_mist (wrap_drift dx=48 / 24 = +2 px/frame)
        if lid == "morning_city_mist":
            # Undo +2*fi roll to map all frames back to Frame-0 object coordinates
            # NOTE: layer is masked by a fixed rect mask [110,174,495,40,f=6], so only interior
            # unclipped pixels are truly stationary in object space!
            mc_frames = np.stack([np.roll(l_p_rgba[i], -2 * i, axis=1) for i in range(n_frames)], axis=0)
            # Restrict to unmasked interior x in [120..590] rolled back
            mc_aba = compute_aba(mc_frames)
            # Also measure strictly inside interior intersection [150..550] on raw unrolled step pairs
            interior_flip_counts = []
            for i in range(n_frames):
                nxt = (i + 1) % n_frames
                a = l_arr[i, 180:208, 120:590]
                b = l_arr[nxt, 180:208, 122:592]  # shifted +2 px in X
                interior_flip_counts.append(int((pack_rgba(a) != pack_rgba(b)).sum()))
            entry["motion_compensated_wrap_dx2"] = {
                "full_canvas_unrolled_aba_cyclic": mc_aba["cyclic"],
                "interior_box_180_208_120_590_dx2_changed_px_per_step": interior_flip_counts,
                "interior_box_max_changed_px": max(interior_flip_counts),
            }

        # Special rotation/fragmentation check on individual_leaves & right_trees_canopy
        if lid in ("individual_leaves", "right_trees_canopy"):
            cc_counts = []
            island_counts = []
            for fi in range(n_frames):
                tot_c, s1 = count_8conn_components(l_arr[fi, ..., 3] > 0)
                cc_counts.append(tot_c)
                island_counts.append(s1)
            entry["topology_stability"] = {
                "components_min_max": [min(cc_counts), max(cc_counts)],
                "components_per_frame": cc_counts,
                "single_px_islands_min_max": [min(island_counts), max(island_counts)],
                "single_px_islands_per_frame": island_counts,
            }

        layer_reports[folder_key] = entry

    # Add motion energy share per layer
    for fk, rep in layer_reports.items():
        tot = rep["step_diffs"]["cyclic_stats"].get("total_pixel_frame_changes", 0)
        rep["layer_motion_energy_share_pct"] = (
            round(100.0 * tot / total_layer_pixel_frame_changes, 2)
            if total_layer_pixel_frame_changes > 0
            else 0.0
        )

    # Sunlight occlusion analysis (12_morning_sun_rays over lower-z solid layers)
    occlusion_report: Dict[str, Any] = {}
    if "12_morning_sun_rays" in layer_arrays:
        rays = layer_arrays["12_morning_sun_rays"]
        rays_on = rays[..., 3] > 0
        occluders = [
            "04_mid_city_and_park_edge",
            "07_old_building_corner",
            "08_cat_sitting",
            "09_right_trees_trunks",
            "10_right_trees_canopy",
            "11_individual_leaves",
        ]
        for occ_id in occluders:
            if occ_id in layer_arrays:
                occ_on = layer_arrays[occ_id][..., 3] > 0
                overlap = rays_on & occ_on
                per_frame_ov = [int(overlap[i].sum()) for i in range(n_frames)]
                occlusion_report[occ_id] = {
                    "overlap_px_frame0": per_frame_ov[0],
                    "overlap_px_mean": round(statistics.mean(per_frame_ov), 1),
                    "overlap_px_max": max(per_frame_ov),
                    "overlap_unique_px_union": int(overlap.any(axis=0).sum()),
                }

    # Canopy vs ground shadow coupling
    shadow_coupling = {}
    if "10_right_trees_canopy" in layer_reports and "05_park_ground_and_puddles" in layer_reports:
        shadow_coupling = {
            "canopy_ever_changing_px": layer_reports["10_right_trees_canopy"]["ever_changing_px"],
            "individual_leaves_ever_changing_px": layer_reports.get("11_individual_leaves", {}).get("ever_changing_px", 0),
            "ground_ever_changing_px": layer_reports["05_park_ground_and_puddles"]["ever_changing_px"],
            "moving_shadow_layer_present": False,
        }

    # Focal motion hierarchy (cat bbox vs rest of scene)
    focal_report: Dict[str, Any] = {}
    if "08_cat_sitting" in layer_arrays:
        cat_arr = layer_arrays["08_cat_sitting"]
        cat_union_mask = (cat_arr[..., 3] > 0).any(axis=0)
        cat_bbox = bbox_of_mask(cat_union_mask)
        if cat_bbox is not None:
            cx0, cy0, cx1, cy1 = cat_bbox
            # Composite pixel-frame changes inside cat_bbox vs outside
            comp_chg_steps = comp_p_rgba != np.roll(comp_p_rgba, -1, axis=0)
            cat_box_mask = np.zeros((h, w), dtype=bool)
            cat_box_mask[cy0 : cy1 + 1, cx0 : cx1 + 1] = True
            cat_mask_changes = int(comp_chg_steps[:, cat_union_mask].sum())
            cat_box_changes = int(comp_chg_steps[:, cat_box_mask].sum())
            total_comp_changes = int(comp_chg_steps.sum())
            cat_layer_changes = layer_reports["08_cat_sitting"]["step_diffs"]["cyclic_stats"]["total_pixel_frame_changes"]
            focal_report = {
                "cat_union_bbox": cat_bbox,
                "cat_union_area_px": int(cat_union_mask.sum()),
                "cat_layer_ever_changing_px": layer_reports["08_cat_sitting"]["ever_changing_px"],
                "cat_layer_total_pixel_frame_changes": cat_layer_changes,
                "cat_layer_share_of_all_layers_pct": layer_reports["08_cat_sitting"]["layer_motion_energy_share_pct"],
                "composite_total_pixel_frame_changes": total_comp_changes,
                "composite_changes_on_cat_pixels": cat_mask_changes,
                "composite_changes_in_cat_bbox": cat_box_changes,
                "composite_changes_outside_cat_bbox": total_comp_changes - cat_box_changes,
                "non_cat_to_cat_layer_energy_ratio": round(
                    (total_layer_pixel_frame_changes - cat_layer_changes) / max(1, cat_layer_changes), 2
                ),
                "non_cat_to_cat_composite_ratio": round(
                    (total_comp_changes - cat_mask_changes) / max(1, cat_mask_changes), 2
                ),
            }

    # Container forensics (GIF, APNG, Aseprite, previews)
    containers = {
        "gif": inspect_gif(pkg_dir / f"{name}.gif", ref_comp=comp),
        "apng": inspect_apng(pkg_dir / f"{name}.apng", ref_comp=comp),
        "aseprite": inspect_aseprite(pkg_dir / f"{name}.aseprite", ref_comp=comp),
        "poster_png": {
            "exists": (pkg_dir / f"{name}.png").is_file(),
            "bytes": (pkg_dir / f"{name}.png").stat().st_size if (pkg_dir / f"{name}.png").is_file() else 0,
            "sha256": sha256_file(pkg_dir / f"{name}.png") if (pkg_dir / f"{name}.png").is_file() else None,
        },
        "manifest_json": {
            "bytes": manifest_p.stat().st_size,
            "sha256": sha256_file(manifest_p),
        },
    }
    preview_2x_gif = pkg_dir.parent / "previews" / f"{name}_2x.gif"
    if preview_2x_gif.is_file():
        containers["preview_2x_gif"] = inspect_gif(preview_2x_gif)

    # Optional scene.json spatial phase & patch bloat audits
    spatial_phase = analyze_scene_details_spatial_phase(scene_path) if (scene_path and scene_path.is_file()) else {}
    patch_bloat = analyze_patch_bloat(scene_path) if (scene_path and scene_path.is_file()) else {}

    # Visual diagnostic plates
    visual_outputs: Dict[str, str] = {}
    if visual_dir is not None:
        visual_dir.mkdir(parents=True, exist_ok=True)
        # 1. Native 1x Frame 0 composite copy
        p_native = visual_dir / "native_1x_f00.png"
        Image.fromarray(comp[0], mode="RGBA").save(p_native)
        visual_outputs["native_1x_f00"] = str(p_native)

        # 2. Composite A-B-A cyclic heatmap
        p_aba = visual_dir / "aba_heatmap_composite_cyclic.png"
        save_heatmap_overlay(comp[0], comp_aba_rgba["_map_cyclic"], p_aba)
        visual_outputs["aba_heatmap_composite_cyclic"] = str(p_aba)

        # 3. Sunlight-over-occluder overlay
        if "12_morning_sun_rays" in layer_arrays:
            p_occ = visual_dir / "sunlight_occlusion_overlap_f00.png"
            occ_masks = {k: (v[0, ..., 3] > 0) for k, v in layer_arrays.items()}
            save_occlusion_overlay(comp[0], layer_arrays["12_morning_sun_rays"][0, ..., 3], occ_masks, p_occ)
            visual_outputs["sunlight_occlusion_overlap_f00"] = str(p_occ)

        # 4. Motion energy heatmap (ever-changing pixels per frame count)
        chg_cnt = (comp_p_rgba != np.roll(comp_p_rgba, -1, axis=0)).sum(axis=0).astype(np.int32)
        p_mot = visual_dir / "motion_energy_heatmap.png"
        save_heatmap_overlay(comp[0], chg_cnt, p_mot, max_cap=16)
        visual_outputs["motion_energy_heatmap"] = str(p_mot)

        # 5. Nearest-neighbor 4x crop strips (Frames 0, 4, 8, 12, 16, 20) for key inspection zones:
        #    (a) Hero cat on building corner
        if focal_report.get("cat_union_bbox"):
            x0, y0, x1, y1 = focal_report["cat_union_bbox"]
            box = (max(0, x0 - 12), max(0, y0 - 12), min(w, x1 + 12), min(h, y1 + 12))
            p_cat = visual_dir / "crop_4x_cat_strip.png"
            save_nearest_crop_strip(comp, box, [0, 4, 8, 12, 16, 20], 4, p_cat)
            visual_outputs["crop_4x_cat_strip"] = str(p_cat)

        #    (b) Overhanging individual leaves (6x) — top-right/mid-right canopy edge
        p_leaf = visual_dir / "crop_6x_leaves_strip.png"
        save_nearest_crop_strip(comp, (380, 90, 470, 170), [0, 1, 2, 3, 4, 5], 6, p_leaf)
        visual_outputs["crop_6x_leaves_strip"] = str(p_leaf)

        #    (c) Morning city mist Bayer dither strip (6x, consecutive frames 0..5)
        p_mist = visual_dir / "crop_6x_mist_strip.png"
        save_nearest_crop_strip(comp, (240, 172, 310, 212), [0, 1, 2, 3, 4, 5], 6, p_mist)
        visual_outputs["crop_6x_mist_strip"] = str(p_mist)

        #    (d) Main wet puddle reflections & ripples (4x)
        p_pud = visual_dir / "crop_4x_puddle_strip.png"
        save_nearest_crop_strip(comp, (235, 250, 385, 335), [0, 4, 8, 12, 16, 20], 4, p_pud)
        visual_outputs["crop_4x_puddle_strip"] = str(p_pud)

        #    (e) Clouds consecutive step frames around max jump
        max_cloud_f = layer_reports.get("01_sun_and_clouds", {}).get("step_diffs", {}).get("cyclic_stats", {}).get("max_frame_idx", 0)
        fseq = [(max_cloud_f - 1) % n_frames, max_cloud_f, (max_cloud_f + 1) % n_frames, (max_cloud_f + 2) % n_frames]
        p_cld = visual_dir / "crop_3x_clouds_jump.png"
        save_nearest_crop_strip(comp, (140, 15, 360, 130), fseq, 3, p_cld)
        visual_outputs["crop_3x_clouds_jump"] = str(p_cld)

    return {
        "schema": "pixelsmith-wave0-forensics/1",
        "package_dir": str(pkg_dir),
        "scene_name": name,
        "canvas": [w, h],
        "n_frames": n_frames,
        "frame_durations_ms": [int(fr["duration_ms"]) for fr in manifest["frames"]],
        "loop": bool(manifest.get("loop")),
        "direction": manifest.get("direction"),
        "color_mode": manifest.get("color_mode"),
        "composite": {
            "aba_rgba": {
                "non_cyclic": comp_aba_rgba["non_cyclic"],
                "cyclic": comp_aba_rgba["cyclic"],
            },
            "aba_rgb": {
                "non_cyclic": comp_aba_rgb["non_cyclic"],
                "cyclic": comp_aba_rgb["cyclic"],
            },
            "step_diffs": comp_steps,
            "palette": comp_palette_info,
            "frame_sha256": comp_hashes,
        },
        "layers": layer_reports,
        "sunlight_occlusion_overlap": occlusion_report,
        "canopy_shadow_coupling": shadow_coupling,
        "focal_motion_hierarchy": focal_report,
        "containers": containers,
        "spatial_phase_audit": spatial_phase,
        "patch_bloat_audit": patch_bloat,
        "visual_plates": visual_outputs,
    }


def _png_b64(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def write_wave0_html_review(
    pkg_dir: Path,
    report: Dict[str, Any],
    out_html: Path,
) -> Path:
    """Write a self-contained file://-openable native-1x / 2x baseline review pack."""
    manifest = json.loads((pkg_dir / "manifest.json").read_text(encoding="utf-8"))
    w, h = manifest["canvas_size"]
    frames_b64 = [_png_b64(pkg_dir / fr["composite_png"]) for fr in manifest["frames"]]
    durations_ms = [int(fr["duration_ms"]) for fr in manifest["frames"]]

    # Collect per-layer single-frame previews (frame 0) + metrics for inspection
    layer_rows_html = []
    for fk, rep in report["layers"].items():
        st = rep["step_diffs"]["cyclic_stats"]
        mx_med = st.get("max_to_median_ratio") or 0.0
        mn = st.get("min", 0)
        mx = st.get("max", 0)
        mx_min = round(mx / mn, 2) if mn > 0 else (0.0 if mx == 0 else 999.0)
        layer_rows_html.append(
            f"<tr><td>{rep['z']}</td><td><code>{html.escape(rep['id'])}</code></td>"
            f"<td>{html.escape(rep['blend_mode'])} / {rep['opacity']}</td>"
            f"<td>{'static' if rep['static'] else 'anim'}</td>"
            f"<td>{rep['ever_changing_px']:,}</td>"
            f"<td>{rep['aba_rgba']['cyclic']['events']:,}</td>"
            f"<td>{rep['unique_rgb_non_transparent']} ({rep['off_palette_rgb_count']} off)</td>"
            f"<td>{mx_med:.2f}x / {mx_min:.2f}x</td>"
            f"<td>{rep['layer_motion_energy_share_pct']:.2f}%</td></tr>"
        )

    plates_html = []
    for title, key in (
        ("Native 1x Frame 0", "native_1x_f00"),
        ("Composite Cyclic A-B-A Heatmap (yellow=1-2, red=3-7, magenta>=8)", "aba_heatmap_composite_cyclic"),
        ("Sunlight-over-Occluder Overlap Frame 0 (magenta=cat, red=brick, cyan=trunk, green=canopy)", "sunlight_occlusion_overlap_f00"),
        ("Motion Energy Heatmap (frames changed out of 24)", "motion_energy_heatmap"),
        ("4x Nearest-Neighbor Crop Strip: Hero Cat (f00, f04, f08, f12, f16, f20)", "crop_4x_cat_strip"),
        ("6x Nearest-Neighbor Crop Strip: Overhanging Leaves (f00..f05)", "crop_6x_leaves_strip"),
        ("6x Nearest-Neighbor Crop Strip: Horizon Mist & Sunbeam (f00..f05)", "crop_6x_mist_strip"),
        ("4x Nearest-Neighbor Crop Strip: Main Wet Puddle (f00, f04, f08, f12, f16, f20)", "crop_4x_puddle_strip"),
        ("3x Nearest-Neighbor Crop Strip: Cloud Peak Step Jump", "crop_3x_clouds_jump"),
    ):
        p_str = report.get("visual_plates", {}).get(key)
        if p_str and Path(p_str).is_file():
            b64 = _png_b64(Path(p_str))
            plates_html.append(
                f'<div class="panel"><h3>{html.escape(title)}</h3>'
                f'<img class="plate" src="{b64}" alt="{html.escape(title)}"></div>'
            )

    payload = {
        "name": report["scene_name"],
        "width": w,
        "height": h,
        "durations_ms": durations_ms,
        "frames": frames_b64,
    }
    c = report["composite"]
    fh = report.get("focal_motion_hierarchy", {})
    doc_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Wave 0 Frozen Baseline Review Pack — {html.escape(report['scene_name'])}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 16px; background: #12151e; color: #e8ecf5; }}
  h1, h2, h3 {{ margin: 8px 0; }}
  .panel {{ background: #1a1f2d; border: 1px solid #2c344a; border-radius: 8px; padding: 12px; margin-bottom: 14px; }}
  .controls button {{ padding: 6px 12px; margin-right: 6px; background: #31426b; color: #fff; border: 0; border-radius: 4px; cursor: pointer; }}
  .controls button:hover {{ background: #465d96; }}
  canvas {{ image-rendering: pixelated; border: 1px solid #445070; background: #000; display: block; }}
  .plate {{ max-width: 100%; image-rendering: pixelated; border: 1px solid #39425c; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ border-bottom: 1px solid #2b3246; padding: 5px 8px; text-align: left; }}
  th {{ background: #22293b; }}
  .kpi-row {{ display: flex; flex-wrap: wrap; gap: 12px; }}
  .kpi {{ background: #22283a; padding: 10px 14px; border-radius: 6px; min-width: 170px; }}
  .kpi .v {{ font-size: 20px; font-weight: 700; color: #ffcf66; }}
</style>
</head>
<body>
<h1>Wave 0 Frozen Baseline Review Pack: {html.escape(report['scene_name'])} ({w}x{h}, {len(frames_b64)}F @ 125ms)</h1>
<div class="panel kpi-row">
  <div class="kpi"><div>Composite Unique RGB</div><div class="v">{c['palette']['composite_union_unique_rgb']:,} / {c['palette']['declared_palette_count']}</div></div>
  <div class="kpi"><div>Composite A-B-A (Cyclic)</div><div class="v">{c['aba_rgba']['cyclic']['events']:,}</div></div>
  <div class="kpi"><div>A-B-A Pixels (&ge;3 toggles)</div><div class="v">{c['aba_rgba']['cyclic']['pixels_ge3']:,}</div></div>
  <div class="kpi"><div>Canopy Moving / Ground Shadow</div><div class="v">{report['canopy_shadow_coupling'].get('canopy_ever_changing_px', 0):,} / 0</div></div>
  <div class="kpi"><div>Non-Cat : Cat Motion Energy</div><div class="v">{fh.get('non_cat_to_cat_layer_energy_ratio', 0)}x</div></div>
  <div class="kpi"><div>GIF Duration Drift</div><div class="v">{report['containers']['gif'].get('total_duration_ms')}ms vs 3000ms</div></div>
</div>

<div class="panel">
  <h2>Live Lossless Playback (Authoritative Composite PNGs, Exact 125ms Timing)</h2>
  <div class="controls" style="margin-bottom:10px;">
    <button id="btnPlay">Pause</button>
    <button id="btnSlow">Speed: 1.0x</button>
    <button id="btnPrev">&lt; Prev</button>
    <button id="btnNext">Next &gt;</button>
    <button id="btnScale">Scale: 1x (Native 640x360)</button>
    <span id="frameLabel" style="margin-left:10px;font-weight:700;"></span>
  </div>
  <canvas id="stage" width="{w}" height="{h}"></canvas>
</div>

<div class="panel">
  <h2>Per-Layer Forensic Breakdown (16 Layers)</h2>
  <table>
    <thead><tr><th>z</th><th>Layer ID</th><th>Blend / Op</th><th>Kind</th><th>Ever Chg px</th><th>A-B-A (Cyc)</th><th>Unique RGB (Off-Pal)</th><th>Step Max/Med &amp; Max/Min</th><th>Motion Share</th></tr></thead>
    <tbody>{''.join(layer_rows_html)}</tbody>
  </table>
</div>

{''.join(plates_html)}

<script>
const DATA = {escape_json_for_html_script(payload)};
const cv = document.getElementById("stage");
const ctx = cv.getContext("2d");
const imgs = DATA.frames.map(src => {{ const im = new Image(); im.src = src; return im; }});
let idx = 0, playing = true, speed = 1.0, scale = 1, timer = null;
function applyScale() {{
  cv.width = DATA.width * scale;
  cv.height = DATA.height * scale;
  ctx.imageSmoothingEnabled = false;
  document.getElementById("btnScale").textContent = scale === 1
    ? `Scale: 1x (Native ${{DATA.width}}x${{DATA.height}})`
    : `Scale: ${{scale}}x (${{DATA.width*scale}}x${{DATA.height*scale}})`;
  render();
}}
function render() {{
  ctx.imageSmoothingEnabled = false;
  ctx.clearRect(0, 0, cv.width, cv.height);
  if (imgs[idx].complete) ctx.drawImage(imgs[idx], 0, 0, cv.width, cv.height);
  document.getElementById("frameLabel").textContent = `Frame ${{idx+1}}/${{DATA.frames.length}} (f${{String(idx).padStart(2,'0')}}) — ${{DATA.durations_ms[idx]}}ms`;
}}
function step() {{
  if (timer) clearTimeout(timer);
  if (!playing) return;
  const ms = Math.max(20, Math.round(DATA.durations_ms[idx] / speed));
  timer = setTimeout(() => {{ idx = (idx + 1) % DATA.frames.length; render(); step(); }}, ms);
}}
document.getElementById("btnPlay").onclick = (e) => {{ playing = !playing; e.target.textContent = playing ? "Pause" : "Play"; step(); }};
document.getElementById("btnSlow").onclick = (e) => {{ speed = speed === 1.0 ? 0.5 : (speed === 0.5 ? 0.25 : 1.0); e.target.textContent = `Speed: ${{speed}}x`; step(); }};
document.getElementById("btnPrev").onclick = () => {{ playing = false; document.getElementById("btnPlay").textContent = "Play"; idx = (idx - 1 + DATA.frames.length) % DATA.frames.length; render(); }};
document.getElementById("btnNext").onclick = () => {{ playing = false; document.getElementById("btnPlay").textContent = "Play"; idx = (idx + 1) % DATA.frames.length; render(); }};
document.getElementById("btnScale").onclick = () => {{ scale = scale === 1 ? 2 : (scale === 2 ? 3 : 1); applyScale(); }};
setTimeout(() => {{ applyScale(); step(); }}, 100);
</script>
</body>
</html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(doc_html, encoding="utf-8")
    return out_html


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 0 deterministic forensic audit for a built scene package.")
    parser.add_argument("package_dir", type=Path, help="Path to built OD-F scene package directory (containing manifest.json)")
    parser.add_argument("--scene", type=Path, default=None, help="Optional path to source scene.json for detail/patch audits")
    parser.add_argument("--json-out", type=Path, required=True, help="Path to write machine-readable JSON output")
    parser.add_argument("--visual-dir", type=Path, default=None, help="Optional directory to emit visual forensic PNG plates")
    parser.add_argument("--html-review", type=Path, default=None, help="Optional path to emit self-contained 1x/2x/3x HTML baseline review pack")
    args = parser.parse_args()

    report = audit_package(args.package_dir, scene_path=args.scene, visual_dir=args.visual_dir)
    if args.html_review is not None:
        html_p = write_wave0_html_review(args.package_dir, report, args.html_review)
        report["html_review_pack"] = str(html_p)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    # Compact console summary
    c = report["composite"]
    print(f"Audited: {report['package_dir']} ({report['canvas'][0]}x{report['canvas'][1]}, {report['n_frames']}F, {report['color_mode']})")
    print(f"  Composite unique RGB: {c['palette']['composite_union_unique_rgb']} (f0={c['palette']['composite_frame0_unique_rgb']}, declared={c['palette']['declared_palette_count']}, off-pal px={c['palette']['off_palette_pixel_share_pct_all_frames']}%)")
    print(f"  Composite A-B-A (RGBA): non_cyclic={c['aba_rgba']['non_cyclic']['events']} (ge3={c['aba_rgba']['non_cyclic']['pixels_ge3']}), cyclic={c['aba_rgba']['cyclic']['events']} (ge3={c['aba_rgba']['cyclic']['pixels_ge3']})")
    if "03_morning_city_mist" in report["layers"]:
        m = report["layers"]["03_morning_city_mist"]
        print(f"  03_morning_city_mist A-B-A: non_cyclic={m['aba_rgba']['non_cyclic']['events']}, cyclic={m['aba_rgba']['cyclic']['events']} | interior dx=+2 max_chg={m['motion_compensated_wrap_dx2']['interior_box_max_changed_px']}")
    if "11_individual_leaves" in report["layers"]:
        lv = report["layers"]["11_individual_leaves"]
        print(f"  11_individual_leaves A-B-A: non_cyclic={lv['aba_rgba']['non_cyclic']['events']}, cyclic={lv['aba_rgba']['cyclic']['events']} | 1px islands={lv['topology_stability']['single_px_islands_min_max']}")
    if "01_sun_and_clouds" in report["layers"]:
        cl = report["layers"]["01_sun_and_clouds"]["step_diffs"]
        print(f"  01_sun_and_clouds step max/med: non_cyclic={cl['non_cyclic_stats']['max_to_median_ratio']}x, cyclic={cl['cyclic_stats']['max_to_median_ratio']}x (seam={cl['cyclic_stats']['seam_diff']})")
    print(f"  Canopy ever-changing px: {report['canopy_shadow_coupling'].get('canopy_ever_changing_px')} | Ground ever-changing px: {report['canopy_shadow_coupling'].get('ground_ever_changing_px')}")
    if report["focal_motion_hierarchy"]:
        fh = report["focal_motion_hierarchy"]
        print(f"  Focal ratio (non-cat / cat): layers={fh['non_cat_to_cat_layer_energy_ratio']}x, composite={fh['non_cat_to_cat_composite_ratio']}x (cat share={fh['cat_layer_share_of_all_layers_pct']}%)")
    print(f"  GIF: {report['containers']['gif'].get('n_frames')}F, durations={report['containers']['gif'].get('unique_durations_ms')}ms, total={report['containers']['gif'].get('total_duration_ms')}ms, loop={report['containers']['gif'].get('loop')}, max_diff_vs_comp={report['containers']['gif'].get('vs_composite_max_channel_diff')}")
    print(f"  APNG: {report['containers']['apng'].get('n_frames')}F, durations={report['containers']['apng'].get('unique_durations_ms')}ms, total={report['containers']['apng'].get('total_duration_ms')}ms, max_diff_vs_comp={report['containers']['apng'].get('vs_composite_max_channel_diff')}")
    print(f"  Aseprite: {report['containers']['aseprite'].get('n_frames')}F, {report['containers']['aseprite'].get('n_layers')}L, depth={report['containers']['aseprite'].get('color_depth')}bpp, max_diff_vs_comp={report['containers']['aseprite'].get('vs_composite_max_channel_diff')}")
    print(f"Wrote JSON: {args.json_out}")


if __name__ == "__main__":
    main()
