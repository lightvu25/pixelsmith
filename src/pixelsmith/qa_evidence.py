"""Pure Pillow/NumPy visual diagnostic evidence exporter for Pixelsmith QA reports.

Consumes `pixelsmith-qa-report/1`, rendered frame buffers, and opt-in post-filter
per-frame `evidence_store` payloads to emit:
  - `evidence_index.json`
  - `overview_f{fi}.png` (Frame-`fi` composite with all active finding bboxes)
  - `finding_{idx:03d}_f{fi:03d}_c{ci:02d}.png` (nearest-neighbor zoomed crop(s))

Never duplicates QA detection logic and never mutates source artwork.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import blake2b
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw

from .anatomy import connected_components_mask

_SEVERITY_HEX: Dict[str, str] = {
    "critical": "#ff1e1e",
    "high": "#ff4d2e",
    "medium": "#ffb020",
    "low": "#e040fb",
}
_REVIEW_HEX = "#00d4ff"
_HOLE_VISIBLE_HEX = "#ff2a6d"
_HOLE_OCCLUDED_HEX = "#00d4ff"


def _hex_to_rgba(hx: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    h = hx.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(alpha))


def _array_digest(arr: Optional[np.ndarray]) -> str:
    if arr is None:
        return "none"
    c = np.ascontiguousarray(arr)
    return blake2b(f"{c.shape}:{c.dtype}:".encode("ascii") + c.tobytes(), digest_size=16).hexdigest()


def _finding_color_hex(f: Dict[str, Any]) -> str:
    if str(f.get("disposition", "")) == "review_required":
        return _REVIEW_HEX
    return _SEVERITY_HEX.get(str(f.get("severity", "medium")), "#ffb020")


def _coords_bbox(coords: Sequence[Tuple[int, int]]) -> List[int]:
    xs = [int(p[0]) for p in coords]
    ys = [int(p[1]) for p in coords]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    return [x0, y0, x1 - x0 + 1, y1 - y0 + 1]


def _clamp_bbox(bb: Sequence[int], w: int, h: int) -> List[int]:
    x0 = max(0, min(w - 1, int(bb[0])))
    y0 = max(0, min(h - 1, int(bb[1])))
    bw = max(1, min(w - x0, int(bb[2])))
    bh = max(1, min(h - y0, int(bb[3])))
    return [x0, y0, bw, bh]


@dataclass
class _Cluster:
    coords: List[Tuple[int, int]]
    vis: List[Tuple[int, int]]
    occ: List[Tuple[int, int]]
    bbox: List[int]


@dataclass
class _Occurrence:
    frame: int
    frames_represented: List[int]
    clusters: List[_Cluster]
    bbox: List[int]
    vis_status: Optional[str]
    sig: Any


def _partition_clusters(
    coords: Sequence[Tuple[int, int]],
    vis_coords: Sequence[Tuple[int, int]],
    occ_coords: Sequence[Tuple[int, int]],
    fallback_bbox: Optional[Sequence[int]],
    w: int,
    h: int,
    cluster_gap_px: int = 16,
) -> Tuple[List[_Cluster], List[int]]:
    pts = sorted({(int(x), int(y)) for x, y in coords if 0 <= int(x) < w and 0 <= int(y) < h}, key=lambda p: (p[1], p[0]))
    vis_set: Set[Tuple[int, int]] = {(int(x), int(y)) for x, y in vis_coords}
    occ_set: Set[Tuple[int, int]] = {(int(x), int(y)) for x, y in occ_coords}

    if not pts:
        bb = _clamp_bbox(fallback_bbox, w, h) if fallback_bbox is not None else [0, 0, w, h]
        return [_Cluster(coords=[], vis=[], occ=[], bbox=bb)], bb

    mask = np.zeros((h, w), dtype=bool)
    for x, y in pts:
        mask[y, x] = True
    raw_comps = connected_components_mask(mask, 8)
    comp_bbs = [_coords_bbox(c) for c in raw_comps]

    n_c = len(raw_comps)
    visited = [False] * n_c
    clusters: List[_Cluster] = []

    def _bb_gap(a: List[int], b: List[int]) -> int:
        dx = max(0, max(a[0], b[0]) - min(a[0] + a[2] - 1, b[0] + b[2] - 1))
        dy = max(0, max(a[1], b[1]) - min(a[1] + a[3] - 1, b[1] + b[3] - 1))
        return max(dx, dy)

    for i in range(n_c):
        if visited[i]:
            continue
        q = [i]
        visited[i] = True
        merged_pts: List[Tuple[int, int]] = []
        while q:
            cur = q.pop(0)
            merged_pts.extend(raw_comps[cur])
            cur_pts = raw_comps[cur]
            for j in range(n_c):
                if visited[j]:
                    continue
                if _bb_gap(comp_bbs[cur], comp_bbs[j]) <= cluster_gap_px:
                    # Exact minimum Chebyshev point distance check between components
                    near = any(
                        max(abs(ax - bx), abs(ay - by)) <= cluster_gap_px
                        for ax, ay in cur_pts
                        for bx, by in raw_comps[j]
                    )
                    if near:
                        visited[j] = True
                        q.append(j)
        merged_pts.sort(key=lambda p: (p[1], p[0]))
        c_vis = [p for p in merged_pts if p in vis_set]
        c_occ = [p for p in merged_pts if p in occ_set]
        c_bb = _coords_bbox(merged_pts)
        clusters.append(_Cluster(coords=merged_pts, vis=c_vis, occ=c_occ, bbox=c_bb))

    clusters.sort(key=lambda c: (0 if c.vis else 1, c.bbox[1], c.bbox[0]))
    full_bb = _clamp_bbox(fallback_bbox, w, h) if fallback_bbox is not None else _coords_bbox(pts)
    return clusters, full_bb


def _alpha_checker_image(cw: int, ch: int, scale: int) -> Image.Image:
    cell_px = max(4, scale)
    arr = np.empty((ch * scale, cw * scale, 4), dtype=np.uint8)
    yy = np.arange(ch * scale)[:, None] // cell_px
    xx = np.arange(cw * scale)[None, :] // cell_px
    even = ((xx + yy) & 1) == 0
    arr[even] = (38, 41, 50, 255)
    arr[~even] = (50, 54, 66, 255)
    return Image.fromarray(arr, mode="RGBA")


def _draw_outside_pixel_outline(
    draw: ImageDraw.ImageDraw,
    px: int,
    py: int,
    cx0: int,
    cy0: int,
    scale: int,
    panel_w: int,
    panel_h: int,
    rgba: Tuple[int, int, int, int],
) -> None:
    x0 = max(0, (px - cx0) * scale - 1)
    y0 = max(0, (py - cy0) * scale - 1)
    x1 = min(panel_w - 1, (px - cx0 + 1) * scale)
    y1 = min(panel_h - 1, (py - cy0 + 1) * scale)
    draw.rectangle([x0, y0, x1, y1], outline=rgba, width=1)


def _draw_outside_bbox_rect(
    draw: ImageDraw.ImageDraw,
    bbox: Sequence[int],
    cx0: int,
    cy0: int,
    scale: int,
    panel_w: int,
    panel_h: int,
    rgba: Tuple[int, int, int, int],
) -> None:
    bx, by, bw, bh = int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])
    x0 = max(0, (bx - cx0) * scale - 1)
    y0 = max(0, (by - cy0) * scale - 1)
    x1 = min(panel_w - 1, (bx - cx0 + bw) * scale)
    y1 = min(panel_h - 1, (by - cy0 + bh) * scale)
    draw.rectangle([x0, y0, x1, y1], outline=rgba, width=1)


def _render_annotated_panel(
    src_rgba: np.ndarray,
    *,
    cx0: int,
    cy0: int,
    cw: int,
    ch: int,
    scale: int,
    on_checker: bool,
    finding: Dict[str, Any],
    cluster: _Cluster,
    annotate: bool = True,
) -> Image.Image:
    sub = np.asarray(src_rgba[cy0 : cy0 + ch, cx0 : cx0 + cw], dtype=np.uint8)
    zoom = Image.fromarray(sub, mode="RGBA").resize((cw * scale, ch * scale), Image.Resampling.NEAREST)
    if on_checker:
        panel = _alpha_checker_image(cw, ch, scale)
        panel.alpha_composite(zoom)
    else:
        panel = Image.new("RGBA", (cw * scale, ch * scale), (18, 20, 26, 255))
        panel.alpha_composite(zoom)

    if not annotate:
        return panel

    pw, ph = panel.size
    draw = ImageDraw.Draw(panel, "RGBA")
    base_rgba = _hex_to_rgba(_finding_color_hex(finding))

    if finding.get("code") == "unexpected-alpha-hole" and cluster.coords:
        vis_set = set(cluster.vis)
        occ_set = set(cluster.occ)
        for px, py in cluster.coords:
            if px in range(cx0, cx0 + cw) and py in range(cy0, cy0 + ch):
                if (px, py) in vis_set:
                    col = _hex_to_rgba(_HOLE_VISIBLE_HEX)
                elif (px, py) in occ_set:
                    col = _hex_to_rgba(_HOLE_OCCLUDED_HEX)
                else:
                    col = _hex_to_rgba(_HOLE_OCCLUDED_HEX)
                _draw_outside_pixel_outline(draw, px, py, cx0, cy0, scale, pw, ph, col)
    elif cluster.coords and len(cluster.coords) <= 256:
        for px, py in cluster.coords:
            if cx0 <= px < cx0 + cw and cy0 <= py < cy0 + ch:
                _draw_outside_pixel_outline(draw, px, py, cx0, cy0, scale, pw, ph, base_rgba)

    _draw_outside_bbox_rect(draw, cluster.bbox, cx0, cy0, scale, pw, ph, base_rgba)
    return panel


def export_qa_evidence(
    report: Dict[str, Any],
    *,
    out_dir: str | Path,
    comp_frames: Sequence[np.ndarray],
    layer_frames: Optional[Dict[str, Sequence[np.ndarray]]] = None,
    frame_id_to_index: Optional[Dict[Any, int]] = None,
    evidence_store: Optional[Dict[int, Dict[str, Any]]] = None,
    scale: int = 6,
    max_clusters: int = 0,
) -> Dict[str, Any]:
    """Export visual diagnostic evidence (`evidence_index.json`, `overview_f*.png`, crops)."""
    scale_req = int(scale)
    max_cl = int(max_clusters)
    if scale_req < 1:
        raise ValueError(f"--evidence-scale must be >= 1 (got {scale})")
    if max_cl < 0:
        raise ValueError(f"--evidence-max-clusters must be >= 0 (got {max_clusters})")
    if not comp_frames:
        raise ValueError("export_qa_evidence requires at least 1 frame in comp_frames")

    n_frames = len(comp_frames)
    comp0 = np.asarray(comp_frames[0], dtype=np.uint8)
    h, w = comp0.shape[:2]

    def _resolve_fidx(fid: Any) -> int:
        if frame_id_to_index is not None and fid in frame_id_to_index:
            idx = int(frame_id_to_index[fid])
            return max(0, min(n_frames - 1, idx))
        if isinstance(fid, int) and not isinstance(fid, bool):
            return max(0, min(n_frames - 1, fid))
        return 0

    def _get_f(flist: Sequence[np.ndarray], fi: int) -> np.ndarray:
        return np.asarray(flist[fi] if fi < len(flist) else flist[0], dtype=np.uint8)

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    findings = list(report.get("findings") or [])
    findings_manifest: List[Dict[str, Any]] = []
    exported_crops: List[Dict[str, Any]] = []
    active_bboxes_by_frame: Dict[int, List[Tuple[int, Dict[str, Any], List[int]]]] = {}
    frames_with_crops: Set[int] = set()

    pad_px = 12

    for idx, f in enumerate(findings):
        store_entry = (evidence_store or {}).get(idx) if evidence_store is not None else None
        per_frame_raw: Dict[Any, Dict[str, Any]] = {}
        if store_entry and isinstance(store_entry.get("per_frame"), dict) and store_entry["per_frame"]:
            per_frame_raw = store_entry["per_frame"]
        else:
            fid_f = f.get("frame", 0)
            pts_f = [(int(p[0]), int(p[1])) for p in (f.get("coords") or [])]
            per_frame_raw = {
                fid_f: {
                    "frame": fid_f,
                    "bbox": f.get("bbox"),
                    "coords": pts_f,
                    "layer": f.get("layer"),
                }
            }

        # Normalize per-frame entries keyed by resolved integer frame index
        resolved_pf: Dict[int, Dict[str, Any]] = {}
        for fk, fev in per_frame_raw.items():
            fi = _resolve_fidx(fev.get("frame", fk))
            resolved_pf[fi] = fev

        distinct_occs: List[_Occurrence] = []
        sig_to_occ: Dict[Any, _Occurrence] = {}

        for fi in sorted(resolved_pf.keys()):
            fev = resolved_pf[fi]
            coords_fi = [(int(p[0]), int(p[1])) for p in (fev.get("coords") or [])]
            vis_fi = [(int(p[0]), int(p[1])) for p in (fev.get("visible_coords") or [])]
            occ_fi = [(int(p[0]), int(p[1])) for p in (fev.get("occluded_coords") or [])]
            clusters_fi, full_bb = _partition_clusters(coords_fi, vis_fi, occ_fi, fev.get("bbox"), w, h)

            active_bboxes_by_frame.setdefault(fi, []).append((idx, f, full_bb))

            layer_name = fev.get("layer", f.get("layer"))
            has_layer_buf = bool(
                layer_name is not None
                and layer_frames is not None
                and layer_name in layer_frames
                and len(layer_frames[layer_name]) > 0
            )
            comp_arr_fi = _get_f(comp_frames, fi)
            layer_arr_fi = _get_f(layer_frames[layer_name], fi) if has_layer_buf else None

            def _crop_rect(bb: List[int]) -> Tuple[int, int, int, int]:
                cx0 = max(0, bb[0] - pad_px)
                cy0 = max(0, bb[1] - pad_px)
                cx1 = min(w, bb[0] + bb[2] + pad_px)
                cy1 = min(h, bb[1] + bb[3] + pad_px)
                return cx0, cy0, max(1, cx1 - cx0), max(1, cy1 - cy0)

            sig_items = []
            for c in clusters_fi:
                cx0, cy0, cw, ch = _crop_rect(c.bbox)
                comp_crop = comp_arr_fi[cy0 : cy0 + ch, cx0 : cx0 + cw]
                lay_crop = layer_arr_fi[cy0 : cy0 + ch, cx0 : cx0 + cw] if layer_arr_fi is not None else None
                sig_items.append((
                    tuple(sorted(c.coords)),
                    tuple(sorted(c.vis)),
                    tuple(sorted(c.occ)),
                    _array_digest(lay_crop),
                    _array_digest(comp_crop),
                ))
            frame_occ_sig = tuple(sig_items)

            if frame_occ_sig in sig_to_occ:
                sig_to_occ[frame_occ_sig].frames_represented.append(fi)
            else:
                occ_obj = _Occurrence(
                    frame=fi,
                    frames_represented=[fi],
                    clusters=clusters_fi,
                    bbox=full_bb,
                    vis_status=fev.get("composite_visibility_status"),
                    sig=frame_occ_sig,
                )
                sig_to_occ[frame_occ_sig] = occ_obj
                distinct_occs.append(occ_obj)

        clusters_total = sum(len(o.clusters) for o in distinct_occs)
        frame_occs_total = len(distinct_occs)

        # Two-pass selection under max_clusters
        selected: Set[Tuple[int, int]] = set()
        if max_cl == 0:
            for oi, o in enumerate(distinct_occs):
                for ci in range(len(o.clusters)):
                    selected.add((oi, ci))
        elif distinct_occs:
            priority_occs: List[int] = [0]
            if len(distinct_occs) > 1:
                priority_occs.append(len(distinct_occs) - 1)
            for oi in range(1, len(distinct_occs)):
                if distinct_occs[oi].vis_status != distinct_occs[oi - 1].vis_status:
                    if oi not in priority_occs:
                        priority_occs.append(oi)
            # Keep priority order unique: first, last, then visibility transitions
            seen_po: List[int] = []
            for po in priority_occs:
                if po not in seen_po:
                    seen_po.append(po)

            # Pass 1: breadth (cluster 0 of each priority occurrence)
            for oi in seen_po:
                if len(selected) >= max_cl:
                    break
                if distinct_occs[oi].clusters:
                    selected.add((oi, 0))

            # Pass 2: remaining clusters of priority occurrences, then chronological remainder
            for oi in seen_po:
                if len(selected) >= max_cl:
                    break
                for ci in range(len(distinct_occs[oi].clusters)):
                    if len(selected) >= max_cl:
                        break
                    selected.add((oi, ci))
            for oi in range(len(distinct_occs)):
                if len(selected) >= max_cl:
                    break
                for ci in range(len(distinct_occs[oi].clusters)):
                    if len(selected) >= max_cl:
                        break
                    selected.add((oi, ci))

        omitted_cluster_bboxes: List[Dict[str, Any]] = []
        omitted_frame_occs: List[Dict[str, Any]] = []
        f_crops_manifest: List[Dict[str, Any]] = []
        occs_exported = 0
        occs_omitted = 0

        for oi, occ_obj in enumerate(distinct_occs):
            fi = occ_obj.frame
            fev = resolved_pf[fi]
            layer_name = fev.get("layer", f.get("layer"))
            has_layer_buf = bool(
                layer_name is not None
                and layer_frames is not None
                and layer_name in layer_frames
                and len(layer_frames[layer_name]) > 0
            )
            comp_arr_fi = _get_f(comp_frames, fi)
            layer_arr_fi = _get_f(layer_frames[layer_name], fi) if has_layer_buf else None

            occ_has_export = False
            for ci, clust in enumerate(occ_obj.clusters):
                if (oi, ci) not in selected:
                    omitted_cluster_bboxes.append({"frame": fi, "bbox": list(clust.bbox)})
                    continue
                occ_has_export = True
                frames_with_crops.add(fi)
                cx0 = max(0, clust.bbox[0] - pad_px)
                cy0 = max(0, clust.bbox[1] - pad_px)
                cx1 = min(w, clust.bbox[0] + clust.bbox[2] + pad_px)
                cy1 = min(h, clust.bbox[1] + clust.bbox[3] + pad_px)
                cw, ch = max(1, cx1 - cx0), max(1, cy1 - cy0)
                eff_scale = 1
                for s_cand in range(scale_req, 0, -1):
                    if cw * s_cand <= 1200 and ch * s_cand <= 1200:
                        eff_scale = s_cand
                        break

                right_panel = _render_annotated_panel(
                    comp_arr_fi,
                    cx0=cx0,
                    cy0=cy0,
                    cw=cw,
                    ch=ch,
                    scale=eff_scale,
                    on_checker=False,
                    finding=f,
                    cluster=clust,
                    annotate=True,
                )
                if layer_arr_fi is not None:
                    left_panel = _render_annotated_panel(
                        layer_arr_fi,
                        cx0=cx0,
                        cy0=cy0,
                        cw=cw,
                        ch=ch,
                        scale=eff_scale,
                        on_checker=True,
                        finding=f,
                        cluster=clust,
                        annotate=True,
                    )
                    mode_label = "isolated_and_composite"
                else:
                    left_panel = right_panel
                    right_panel = _render_annotated_panel(
                        comp_arr_fi,
                        cx0=cx0,
                        cy0=cy0,
                        cw=cw,
                        ch=ch,
                        scale=eff_scale,
                        on_checker=False,
                        finding=f,
                        cluster=clust,
                        annotate=False,
                    )
                    mode_label = "annotated_and_clean_composite"

                pw, ph = left_panel.size
                gap = 4
                sheet = Image.new("RGBA", (pw * 2 + gap, ph), (20, 22, 28, 255))
                sheet.paste(left_panel, (0, 0))
                sheet.paste(right_panel, (pw + gap, 0))
                fname = f"finding_{idx:03d}_f{fi:03d}_c{ci:02d}.png"
                sheet.save(out_path / fname)

                crop_rec = {
                    "file": fname,
                    "finding_index": idx,
                    "code": f.get("code"),
                    "severity": f.get("severity"),
                    "disposition": f.get("disposition"),
                    "layer": layer_name,
                    "frame": fi,
                    "frames_represented": list(occ_obj.frames_represented),
                    "cluster_index": ci,
                    "bbox": list(clust.bbox),
                    "crop_rect": [cx0, cy0, cw, ch],
                    "scale": eff_scale,
                    "mode": mode_label,
                    "coords": [[x, y] for x, y in clust.coords],
                    "visible_coords": [[x, y] for x, y in clust.vis],
                    "occluded_coords": [[x, y] for x, y in clust.occ],
                }
                f_crops_manifest.append(crop_rec)
                exported_crops.append(crop_rec)

            if occ_has_export:
                occs_exported += 1
            else:
                occs_omitted += 1
                omitted_frame_occs.append({
                    "frame": fi,
                    "bbox": list(occ_obj.bbox),
                    "clusters_in_frame": len(occ_obj.clusters),
                })

        clusters_exp = len(f_crops_manifest)
        clusters_om = clusters_total - clusters_exp
        findings_manifest.append({
            "index": idx,
            "code": f.get("code"),
            "qa_stage": f.get("qa_stage"),
            "severity": f.get("severity"),
            "disposition": f.get("disposition"),
            "layer": f.get("layer"),
            "frames": list(f.get("frames") or [ _resolve_fidx(f.get("frame", 0)) ]),
            "clusters_total": clusters_total,
            "clusters_exported": clusters_exp,
            "clusters_omitted": clusters_om,
            "omitted_cluster_bboxes": omitted_cluster_bboxes,
            "frame_occurrences_total": frame_occs_total,
            "frame_occurrences_exported": occs_exported,
            "frame_occurrences_omitted": occs_omitted,
            "omitted_frame_occurrences": omitted_frame_occs,
            "crops": f_crops_manifest,
        })

    # Render overview_f{fi}.png for every frame with at least one exported crop (plus f0 when empty)
    overview_frames = sorted(frames_with_crops) if frames_with_crops else [0]
    overviews: List[Dict[str, Any]] = []
    ov_scale = 1
    for s_cand in range(scale_req, 0, -1):
        if w * s_cand <= 1200 and h * s_cand <= 1200:
            ov_scale = s_cand
            break

    for fi in overview_frames:
        comp_arr_fi = _get_f(comp_frames, fi)
        ov_img = _alpha_checker_image(w, h, ov_scale)
        zoom_c = Image.fromarray(comp_arr_fi, mode="RGBA").resize((w * ov_scale, h * ov_scale), Image.Resampling.NEAREST)
        ov_img.alpha_composite(zoom_c)
        pw, ph = ov_img.size
        draw = ImageDraw.Draw(ov_img, "RGBA")
        active_list = active_bboxes_by_frame.get(fi, [])
        for f_idx, f_rec, bb_fi in active_list:
            col = _hex_to_rgba(_finding_color_hex(f_rec))
            _draw_outside_bbox_rect(draw, bb_fi, 0, 0, ov_scale, pw, ph, col)
        ov_name = f"overview_f{fi}.png"
        ov_img.save(out_path / ov_name)
        overviews.append({
            "file": ov_name,
            "frame": fi,
            "scale": ov_scale,
            "active_findings": len(active_list),
        })

    index_payload = {
        "schema": "pixelsmith-qa-evidence/1",
        "subject": report.get("subject"),
        "out_dir": str(out_path.resolve()),
        "scale_requested": scale_req,
        "max_clusters": max_cl,
        "canvas": [w, h],
        "frames": n_frames,
        "overview_count": len(overviews),
        "crop_count": len(exported_crops),
        "overviews": overviews,
        "findings": findings_manifest,
    }
    (out_path / "evidence_index.json").write_text(
        json.dumps(index_payload, indent=2) + "\n",
        encoding="utf-8",
    )
    return index_payload
