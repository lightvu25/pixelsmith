#!/usr/bin/env python3
"""Part D1/D2 — Deterministic Reproduction & Localization of Morning Park v2 Frame-16 Canopy Exposure.

Loads exact rendered RGBA frames from `out/morning_park_v2/` (verified bit-identical to
`render_scene_layers` / `composite_scene_frames`), reconstructs the true Frame-0 rest-pose
silhouette vs rendered Frame-0 displaced silhouette, computes exact engine `_compute_op_rigid_series`
displacements for all 14 canopy details, localizes all 16 exposed coordinates and connected
components, checks all 24 frames + loop seam, and generates native 1x + 4x/8x annotated crops.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.grid import Grid
from pixelsmith.qa import _coverage_erode_mask, evaluate_scene_motion_coverage
from pixelsmith.scene import _compute_op_rigid_series, load_scene_spec

ROOT = Path("d:/pixelsmith")
V2_SRC = ROOT / "out" / "morning_park_v2_src" / "scene.json"
V2_PKG = ROOT / "out" / "morning_park_v2"
OUT_DIR = ROOT / "out" / "morning_park_v2_final" / "diagnostics_d1_repro"


def _connected_components_8(mask: np.ndarray) -> List[List[Tuple[int, int]]]:
    h, w = mask.shape
    seen = np.zeros((h, w), dtype=bool)
    comps: List[List[Tuple[int, int]]] = []
    ys, xs = np.nonzero(mask)
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if seen[sy, sx]:
            continue
        q = deque([(sx, sy)])
        seen[sy, sx] = True
        comp: List[Tuple[int, int]] = []
        while q:
            x, y = q.popleft()
            comp.append((x, y))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((nx, ny))
        comps.append(sorted(comp))
    return comps


def _boundary_side(x: int, y: int, mask: np.ndarray) -> List[str]:
    h, w = mask.shape
    sides: List[str] = []
    for name, (dx, dy) in (("upper", (0, -1)), ("lower", (0, 1)), ("left", (-1, 0)), ("right", (1, 0))):
        for d in range(1, 8):
            nx, ny = x + dx * d, y + dy * d
            if not (0 <= nx < w and 0 <= ny < h) or not mask[ny, nx]:
                sides.append(f"{name}@{d}px")
                break
    return sides


def _load_pkg_frames(pkg_dir: Path, spec: Dict[str, Any]) -> Tuple[List[np.ndarray], Dict[str, List[np.ndarray]], List[Dict[str, Any]]]:
    n_frames = int(spec["frames"])
    h, w = int(spec["canvas"]["height"]), int(spec["canvas"]["width"])
    comp_frames = [
        np.asarray(Image.open(pkg_dir / "composite_frames" / f"{fi:03d}.png").convert("RGBA"), dtype=np.uint8)
        for fi in range(n_frames)
    ]
    manifest = json.loads((pkg_dir / "manifest.json").read_text(encoding="utf-8"))
    spec_by_id = {str(l["id"]): l for l in spec["layers"]}

    layer_frames: Dict[str, List[np.ndarray]] = {}
    layer_meta: List[Dict[str, Any]] = []
    for lrec in manifest["layers"]:
        lid = str(lrec["id"])
        ox, oy = int(lrec.get("offset", [0, 0])[0]), int(lrec.get("offset", [0, 0])[1])
        frames_list: List[np.ndarray] = []
        if lrec.get("static"):
            img_path = pkg_dir / lrec["image"]
            arr = np.asarray(Image.open(img_path).convert("RGBA"), dtype=np.uint8)
            full = np.zeros((h, w, 4), dtype=np.uint8)
            full[oy : oy + arr.shape[0], ox : ox + arr.shape[1]] = arr
            frames_list = [full for _ in range(n_frames)]
        else:
            for fitem in lrec["frames"]:
                fpath = fitem["file"] if isinstance(fitem, dict) and "file" in fitem else (fitem["path"] if isinstance(fitem, dict) else fitem)
                arr = np.asarray(Image.open(pkg_dir / fpath).convert("RGBA"), dtype=np.uint8)
                full = np.zeros((h, w, 4), dtype=np.uint8)
                full[oy : oy + arr.shape[0], ox : ox + arr.shape[1]] = arr
                frames_list.append(full)
        layer_frames[lid] = frames_list
        s_ld = spec_by_id.get(lid, {})
        layer_meta.append({
            "id": lid,
            "z": int(lrec["z"]),
            "visible": bool(lrec.get("visible", True)),
            "offset": [ox, oy],
            "local_size": [w, h],
            "coverage_contract": s_ld.get("coverage_contract"),
            "allow_holes": bool(s_ld.get("allow_holes", False)),
        })
    return comp_frames, layer_frames, layer_meta


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    spec, base_dir = load_scene_spec(V2_SRC)
    comp_frames, layer_frames, layer_meta = _load_pkg_frames(V2_PKG, spec)

    cov_findings, cov_ind, cov_summary = evaluate_scene_motion_coverage(
        spec,
        layer_frames=layer_frames,
        layer_meta=layer_meta,
        detail_telemetry={},
        base_dir=base_dir,
    )

    h, w = int(spec["canvas"]["height"]), int(spec["canvas"]["width"])
    n_frames = int(spec["frames"])
    fields_by_id = {str(f["id"]): f for f in (spec.get("fields") or [])}
    frame_durations_ms = [int(d) for d in (spec.get("frame_durations_ms") or [125] * n_frames)]
    scene_loop = bool(spec.get("loop", True))

    # 1. Reconstruct TRUE Frame-0 rest-pose union silhouette (before any motion displacement)
    canopy_spec = next(l for l in spec["layers"] if l["id"] == "right_trees_canopy")
    base_g = Grid.from_text((base_dir / canopy_spec["source"]).read_text(encoding="utf-8"))
    ox_base, oy_base = int((canopy_spec.get("offset") or [0, 0])[0]), int((canopy_spec.get("offset") or [0, 0])[1])
    rest_union = np.zeros((h, w), dtype=bool)
    bm = base_g.opaque_mask()
    rest_union[oy_base : oy_base + bm.shape[0], ox_base : ox_base + bm.shape[1]] |= bm

    detail_rest_masks: Dict[str, np.ndarray] = {}
    clump_trajectories: Dict[str, Any] = {}
    for d in canopy_spec.get("details") or []:
        if not d.get("source"):
            continue
        did = str(d["id"])
        dg = Grid.from_text((base_dir / d["source"]).read_text(encoding="utf-8"))
        dm = dg.opaque_mask()
        rgba_d = np.asarray(dg.to_image(1).convert("RGBA"), dtype=np.uint8)
        dox, doy = int((d.get("offset") or [0, 0])[0]), int((d.get("offset") or [0, 0])[1])
        dx0, dy0 = ox_base + dox, oy_base + doy
        m_full = np.zeros((h, w), dtype=bool)
        sx0, sy0 = max(0, -dx0), max(0, -dy0)
        tx0, ty0 = max(0, dx0), max(0, dy0)
        cw, ch = min(dm.shape[1] - sx0, w - tx0), min(dm.shape[0] - sy0, h - ty0)
        if cw > 0 and ch > 0:
            m_full[ty0 : ty0 + ch, tx0 : tx0 + cw] = dm[sy0 : sy0 + ch, sx0 : sx0 + cw]
        detail_rest_masks[did] = m_full
        rest_union |= m_full

        op = (d.get("operators") or [{}])[0]
        r_series = _compute_op_rigid_series(
            op,
            n_frames=n_frames,
            rest_buf=rgba_d,
            fields_by_id=fields_by_id,
            frame_durations_ms=frame_durations_ms,
            scene_loop=scene_loop,
            layer_offset=(dx0, dy0),
            label=did,
        )
        txs = [int(round(r.tx)) for r in r_series]
        tys = [int(round(r.ty)) for r in r_series]
        ys_d, xs_d = np.nonzero(m_full)
        clump_trajectories[did] = {
            "rest_centroid": [round(float(xs_d.mean()), 2), round(float(ys_d.mean()), 2)],
            "bbox_xyxy": [int(xs_d.min()), int(ys_d.min()), int(xs_d.max()), int(ys_d.max())],
            "tx_all": txs,
            "ty_all": tys,
            "tx_f0": txs[0],
            "ty_f0": tys[0],
            "tx_f16": txs[16],
            "ty_f16": tys[16],
            "tx_min_max": [min(txs), max(txs)],
            "ty_min_max": [min(tys), max(tys)],
        }

    # 2. Rendered masks
    f0_mask = layer_frames["right_trees_canopy"][0][..., 3] > 0
    underpaint_mask = layer_frames["canopy_underpaint"][0][..., 3] > 0
    f16_mask = layer_frames["right_trees_canopy"][16][..., 3] > 0

    prot_from_f0 = _coverage_erode_mask(f0_mask, "box8", 3)
    prot_from_rest = _coverage_erode_mask(rest_union, "box8", 3)
    erode_rest_1 = _coverage_erode_mask(rest_union, "box8", 1)

    per_frame_a: List[Dict[str, Any]] = []
    per_frame_b: List[Dict[str, Any]] = []
    all_exposed_f16_a = prot_from_f0 & (~f16_mask) & (~underpaint_mask)
    all_exposed_f16_b = prot_from_rest & (~f16_mask) & (~underpaint_mask)

    for fi in range(n_frames):
        act = layer_frames["right_trees_canopy"][fi][..., 3] > 0
        up = layer_frames["canopy_underpaint"][fi][..., 3] > 0
        exp_a = prot_from_f0 & (~act) & (~up)
        exp_b = prot_from_rest & (~act) & (~up)
        per_frame_a.append({"frame": fi, "unintended_px": int(exp_a.sum()), "missing_from_canopy_px": int((prot_from_f0 & (~act)).sum())})
        per_frame_b.append({"frame": fi, "unintended_px": int(exp_b.sum()), "missing_from_canopy_px": int((prot_from_rest & (~act)).sum())})

    # 3. Inspect exact 16 coordinates on frame 16 + what layer is visible behind them!
    meta_by_id = {m["id"]: m for m in layer_meta}
    canopy_z = int(meta_by_id["right_trees_canopy"]["z"])
    below_layers = sorted(
        [m for m in layer_meta if m.get("visible", True) and int(m["z"]) < canopy_z and m["id"] != "canopy_underpaint"],
        key=lambda m: int(m["z"]),
        reverse=True,
    )

    ys, xs = np.nonzero(all_exposed_f16_a)
    exact_pixels: List[Dict[str, Any]] = []
    for y, x in sorted(zip(ys.tolist(), xs.tolist()), key=lambda p: (p[1], p[0])):
        top_behind = "transparent"
        behind_rgba = [0, 0, 0, 0]
        for bm_meta in below_layers:
            bid = bm_meta["id"]
            px_rgba = layer_frames[bid][16][y, x]
            if int(px_rgba[3]) > 0:
                top_behind = bid
                behind_rgba = [int(v) for v in px_rgba.tolist()]
                break
        rest_owners = [did for did, dm in detail_rest_masks.items() if dm[y, x]]
        if oy_base <= y < oy_base + bm.shape[0] and ox_base <= x < ox_base + bm.shape[1] and bm[y - oy_base, x - ox_base]:
            rest_owners.insert(0, "base_canopy")
        # Which clump(s) covered (x, y) on Frame 0 (after Frame-0 shift)?
        f0_owners = []
        for did, dm in detail_rest_masks.items():
            tx0_c = clump_trajectories[did]["tx_f0"]
            ty0_c = clump_trajectories[did]["ty_f0"]
            sx_c, sy_c = x - tx0_c, y - ty0_c
            if 0 <= sx_c < w and 0 <= sy_c < h and dm[sy_c, sx_c]:
                f0_owners.append(f"{did}(tx0={tx0_c:+d},ty0={ty0_c:+d},tx16={clump_trajectories[did]['tx_f16']:+d},ty16={clump_trajectories[did]['ty_f16']:+d})")
        exact_pixels.append({
            "x": x,
            "y": y,
            "in_rest_union": bool(rest_union[y, x]),
            "in_erode_rest_r1": bool(erode_rest_1[y, x]),
            "in_prot_from_rest_r3": bool(prot_from_rest[y, x]),
            "in_f0_mask": bool(f0_mask[y, x]),
            "in_prot_from_f0_r3": bool(prot_from_f0[y, x]),
            "in_underpaint": bool(underpaint_mask[y, x]),
            "in_f16_canopy": bool(f16_mask[y, x]),
            "boundary_vs_f0": _boundary_side(x, y, f0_mask),
            "boundary_vs_rest": _boundary_side(x, y, rest_union),
            "top_visible_layer_behind": top_behind,
            "behind_rgba": behind_rgba,
            "composite_f16_rgba": [int(v) for v in comp_frames[16][y, x].tolist()],
            "rest_owners": rest_owners,
            "f0_displaced_owners": f0_owners,
        })

    comps = _connected_components_8(all_exposed_f16_a)
    comp_records = []
    for idx, c in enumerate(comps):
        cxs = [p[0] for p in c]
        cys = [p[1] for p in c]
        comp_records.append({
            "component_id": idx,
            "pixel_count": len(c),
            "bbox_xyxy": [min(cxs), min(cys), max(cxs), max(cys)],
            "coords": [[x, y] for x, y in c],
        })

    f0_only = f0_mask & (~rest_union)
    rest_only = rest_union & (~f0_mask)
    prot_f0_outside_rest_erode1 = prot_from_f0 & (~erode_rest_1)

    report = {
        "scene": str(V2_SRC),
        "qa_cov_summary_right_trees_canopy": cov_summary.get("right_trees_canopy"),
        "f16_exposed_count_current_qa": int(all_exposed_f16_a.sum()),
        "f16_exposed_count_true_rest_pose": int(all_exposed_f16_b.sum()),
        "max_exposed_across_24f_current_qa": max(r["unintended_px"] for r in per_frame_a),
        "max_exposed_across_24f_true_rest_pose": max(r["unintended_px"] for r in per_frame_b),
        "frames_with_exposure_current_qa": [r for r in per_frame_a if r["unintended_px"] > 0],
        "frames_with_exposure_true_rest_pose": [r for r in per_frame_b if r["unintended_px"] > 0],
        "per_frame_current_qa": per_frame_a,
        "per_frame_true_rest_pose": per_frame_b,
        "f0_vs_rest_silhouette_diff": {
            "rest_union_px": int(rest_union.sum()),
            "f0_mask_px": int(f0_mask.sum()),
            "underpaint_mask_px": int(underpaint_mask.sum()),
            "underpaint_equals_erode_rest_r1": bool(np.array_equal(underpaint_mask, erode_rest_1)),
            "f0_only_outside_rest_px": int(f0_only.sum()),
            "rest_only_outside_f0_px": int(rest_only.sum()),
            "prot_from_f0_outside_underpaint_px": int((prot_from_f0 & (~underpaint_mask)).sum()),
            "prot_from_rest_outside_underpaint_px": int((prot_from_rest & (~underpaint_mask)).sum()),
            "prot_from_f0_outside_rest_erode1_px": int(prot_f0_outside_rest_erode1.sum()),
        },
        "connected_components_f16": comp_records,
        "exact_16_pixels_f16": exact_pixels,
        "clump_trajectories": clump_trajectories,
    }
    (OUT_DIR / "frame16_repro_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Visual diagnostic plates: native 1x + 4x + 8x annotated + f14..f18 & f23,f00 strip
    ex_xs = [p["x"] for p in exact_pixels] if exact_pixels else [450]
    ex_ys = [p["y"] for p in exact_pixels] if exact_pixels else [100]
    bx0 = max(0, min(ex_xs) - 20)
    by0 = max(0, min(ex_ys) - 20)
    bx1 = min(w, max(ex_xs) + 21)
    by1 = min(h, max(ex_ys) + 21)

    Image.fromarray(comp_frames[16][by0:by1, bx0:bx1], mode="RGBA").save(OUT_DIR / "native_1x_crop_f16.png")

    cw_c, ch_c = bx1 - bx0, by1 - by0
    overlay = comp_frames[16][by0:by1, bx0:bx1].copy()
    mask_vis = np.zeros((ch_c, cw_c, 4), dtype=np.uint8)
    mask_vis[..., 3] = 255
    ru_c = rest_union[by0:by1, bx0:bx1]
    f0_c = f0_mask[by0:by1, bx0:bx1]
    up_c = underpaint_mask[by0:by1, bx0:bx1]
    f16_c = f16_mask[by0:by1, bx0:bx1]
    ex_c = all_exposed_f16_a[by0:by1, bx0:bx1]

    mask_vis[ru_c] = (40, 120, 60, 255)
    mask_vis[f0_c & (~ru_c)] = (255, 220, 0, 255)
    mask_vis[up_c] = (50, 140, 210, 255)
    mask_vis[f16_c & (~up_c)] = (120, 200, 120, 255)
    mask_vis[ex_c] = (255, 20, 147, 255)
    overlay[ex_c] = (255, 20, 147, 255)

    for scale in (4, 8):
        p1 = Image.fromarray(comp_frames[16][by0:by1, bx0:bx1], mode="RGBA").resize((cw_c * scale, ch_c * scale), Image.NEAREST)
        p2 = Image.fromarray(overlay, mode="RGBA").resize((cw_c * scale, ch_c * scale), Image.NEAREST)
        p3 = Image.fromarray(mask_vis, mode="RGBA").resize((cw_c * scale, ch_c * scale), Image.NEAREST)
        pad = 12
        hdr = 28
        sheet = Image.new("RGBA", (cw_c * scale * 3 + pad * 4, ch_c * scale + hdr + pad * 2), (18, 22, 28, 255))
        sheet.paste(p1, (pad, hdr))
        sheet.paste(p2, (pad * 2 + cw_c * scale, hdr))
        sheet.paste(p3, (pad * 3 + cw_c * scale * 2, hdr))
        dr = ImageDraw.Draw(sheet)
        dr.text((pad, 6), f"f16 composite ({scale}x) bbox=[{bx0},{by0},{bx1},{by1}]", fill=(235, 240, 245, 255))
        dr.text((pad * 2 + cw_c * scale, 6), "Magenta = 16 QA-flagged exposed px", fill=(255, 130, 205, 255))
        dr.text((pad * 3 + cw_c * scale * 2, 6), "Blue=underpaint Yellow=f0-shift Magenta=16px", fill=(160, 220, 255, 255))
        sheet.save(OUT_DIR / f"annotated_{scale}x_f16.png")

    # Per-component 8x zoom crops too!
    for crec in comp_records:
        cx0, cy0, cx1, cy1 = crec["bbox_xyxy"]
        zx0, zy0 = max(0, cx0 - 12), max(0, cy0 - 12)
        zx1, zy1 = min(w, cx1 + 13), min(h, cy1 + 13)
        zw, zh = zx1 - zx0, zy1 - zy0
        s = 8
        c1 = Image.fromarray(comp_frames[16][zy0:zy1, zx0:zx1], mode="RGBA").resize((zw * s, zh * s), Image.NEAREST)
        ov_z = comp_frames[16][zy0:zy1, zx0:zx1].copy()
        ov_z[all_exposed_f16_a[zy0:zy1, zx0:zx1]] = (255, 20, 147, 255)
        c2 = Image.fromarray(ov_z, mode="RGBA").resize((zw * s, zh * s), Image.NEAREST)
        mv_z = np.zeros((zh, zw, 4), dtype=np.uint8)
        mv_z[..., 3] = 255
        mv_z[rest_union[zy0:zy1, zx0:zx1]] = (40, 120, 60, 255)
        mv_z[(f0_mask & (~rest_union))[zy0:zy1, zx0:zx1]] = (255, 220, 0, 255)
        mv_z[underpaint_mask[zy0:zy1, zx0:zx1]] = (50, 140, 210, 255)
        mv_z[(f16_mask & (~underpaint_mask))[zy0:zy1, zx0:zx1]] = (120, 200, 120, 255)
        mv_z[all_exposed_f16_a[zy0:zy1, zx0:zx1]] = (255, 20, 147, 255)
        c3 = Image.fromarray(mv_z, mode="RGBA").resize((zw * s, zh * s), Image.NEAREST)
        sh = Image.new("RGBA", (zw * s * 3 + 32, zh * s + 36), (18, 22, 28, 255))
        sh.paste(c1, (8, 28))
        sh.paste(c2, (16 + zw * s, 28))
        sh.paste(c3, (24 + zw * s * 2, 28))
        drz = ImageDraw.Draw(sh)
        drz.text((8, 6), f"Comp #{crec['component_id']} ({crec['pixel_count']}px) bbox={crec['bbox_xyxy']} 8x", fill=(235, 240, 245, 255))
        sh.save(OUT_DIR / f"comp_{crec['component_id']}_8x_f16.png")

    seq_frames = [14, 15, 16, 17, 18, 23, 0]
    scale_s = 3
    pad = 8
    hdr = 24
    strip = Image.new("RGBA", (len(seq_frames) * (cw_c * scale_s + pad) + pad, ch_c * scale_s + hdr + pad * 2), (18, 22, 28, 255))
    dr_s = ImageDraw.Draw(strip)
    for idx, fi in enumerate(seq_frames):
        sub = comp_frames[fi][by0:by1, bx0:bx1].copy()
        act = layer_frames["right_trees_canopy"][fi][..., 3] > 0
        up = layer_frames["canopy_underpaint"][fi][..., 3] > 0
        ef = (prot_from_f0 & (~act) & (~up))[by0:by1, bx0:bx1]
        sub[ef] = (255, 20, 147, 255)
        img_s = Image.fromarray(sub, mode="RGBA").resize((cw_c * scale_s, ch_c * scale_s), Image.NEAREST)
        x_pos = pad + idx * (cw_c * scale_s + pad)
        strip.paste(img_s, (x_pos, hdr))
        dr_s.text((x_pos, 4), f"f{fi:02d} ({int(ef.sum())}px)", fill=(255, 180, 220, 255) if ef.any() else (190, 230, 190, 255))
    strip.save(OUT_DIR / "sequence_strip_f14_f18_seam_3x.png")

    print(json.dumps({
        "f16_exposed_current_qa": report["f16_exposed_count_current_qa"],
        "f16_exposed_true_rest_pose": report["f16_exposed_count_true_rest_pose"],
        "max_24f_current_qa": report["max_exposed_across_24f_current_qa"],
        "max_24f_true_rest_pose": report["max_exposed_across_24f_true_rest_pose"],
        "f0_vs_rest_diff": report["f0_vs_rest_silhouette_diff"],
        "components": comp_records,
        "exact_pixels_summary": [
            {
                "xy": [p["x"], p["y"]],
                "in_rest": p["in_rest_union"],
                "in_prot_rest3": p["in_prot_from_rest_r3"],
                "in_f0": p["in_f0_mask"],
                "in_up": p["in_underpaint"],
                "behind": p["top_visible_layer_behind"],
                "side_rest": p["boundary_vs_rest"],
                "f0_owners": p["f0_displaced_owners"],
            }
            for p in exact_pixels
        ],
    }, indent=2))


if __name__ == "__main__":
    main()
