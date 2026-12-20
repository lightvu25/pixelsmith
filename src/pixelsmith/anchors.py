"""Unified `pixelsmith-anchors/1` trajectory contract, token resolver, and Mode-1 frame extractor."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .anatomy import (
    SpecError,
    check_closed_keys,
    check_no_approval_keys,
    is_int_strict,
    is_num_strict,
)
from .vfx_ops import extract_non_vfx_grid

ANCHORS_SCHEMA = "pixelsmith-anchors/1"
ATTACHMENT_SHAPES: Tuple[str, ...] = ("blade", "staff", "shield", "cape", "horn", "pauldron")

_ANCHORS_TOP_REQ = {"schema", "source_backend", "canvas_size", "ground_y", "frames"}
_ANCHORS_FRAME_REQ = {"bbox", "points"}
_ANCHORS_PT_REQ = {"x", "y"}
_ANCHORS_PT_OPT = {"vx", "vy", "z_layer", "visible"}

_NUM_RE = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"
_SIGNED_NUM_RE = r"[+-](?:\d+(?:\.\d+)?|\.\d+)"
_IDENT_RE = r"[A-Za-z_][A-Za-z0-9_]*"

_RE_PLAIN_NUM = re.compile(rf"^{_NUM_RE}$")
_RE_SIGNED_ONLY_NUM = re.compile(rf"^{_SIGNED_NUM_RE}$")
_RE_ANCHOR_ONLY = re.compile(rf"^@({_IDENT_RE})$")
_RE_ANCHOR_WITH_SIGNED_OFFSET = re.compile(rf"^@({_IDENT_RE})({_SIGNED_NUM_RE})$")
_RE_ANCHOR_OPT_OFFSET = re.compile(rf"^@({_IDENT_RE})(?:({_SIGNED_NUM_RE}))?$")


def _check_finite_coord(val: Any, ctx: str) -> float:
    if not is_num_strict(val) or not math.isfinite(float(val)):
        raise SpecError(f"invalid-field-type: {ctx} must be a finite number, got {val!r}", code="invalid-field-type")
    return float(val)


def validate_anchors(raw: Any) -> Dict[str, Any]:
    """Validate and normalize a closed-schema `pixelsmith-anchors/1` document."""
    check_no_approval_keys(raw, err_cls=SpecError)
    check_closed_keys(raw, _ANCHORS_TOP_REQ, set(), "anchors.json", err_cls=SpecError)

    if raw["schema"] != ANCHORS_SCHEMA:
        raise SpecError(
            f"invalid-spec-field: anchors schema must be {ANCHORS_SCHEMA!r}, got {raw['schema']!r}",
            code="invalid-spec-field",
        )

    backend = raw["source_backend"]
    if not isinstance(backend, str) or not backend.strip():
        raise SpecError("invalid-field-type: anchors.source_backend must be a non-empty string", code="invalid-field-type")

    csize = raw["canvas_size"]
    if not isinstance(csize, (list, tuple)) or len(csize) != 2 or not all(is_int_strict(v) for v in csize):
        raise SpecError("invalid-field-type: anchors.canvas_size must be [width, height] integers", code="invalid-field-type")
    w_c, h_c = int(csize[0]), int(csize[1])
    if w_c < 1 or h_c < 1:
        raise SpecError(f"invalid-spec-field: anchors.canvas_size must be >= 1x1, got {[w_c, h_c]!r}", code="invalid-spec-field")

    gy_raw = raw["ground_y"]
    if not is_int_strict(gy_raw):
        raise SpecError(f"invalid-field-type: anchors.ground_y must be an integer, got {gy_raw!r}", code="invalid-field-type")
    gy = int(gy_raw)
    if gy < 0 or gy >= h_c:
        raise SpecError(
            f"invalid-spec-field: anchors.ground_y={gy} out of bounds for canvas height {h_c}",
            code="invalid-spec-field",
        )

    raw_frames = raw["frames"]
    if not isinstance(raw_frames, dict) or not raw_frames:
        raise SpecError("invalid-spec-field: anchors.frames must be a non-empty object", code="invalid-spec-field")

    norm_frames: Dict[str, Dict[str, Any]] = {}
    for fid, fobj in raw_frames.items():
        if not isinstance(fid, str) or not fid.strip():
            raise SpecError(f"invalid-field-type: anchors frame id must be non-empty string, got {fid!r}", code="invalid-field-type")
        fctx = f"anchors.frames.{fid}"
        check_closed_keys(fobj, _ANCHORS_FRAME_REQ, set(), fctx, err_cls=SpecError)

        raw_bb = fobj["bbox"]
        if not isinstance(raw_bb, (list, tuple)) or len(raw_bb) != 4 or not all(is_int_strict(v) for v in raw_bb):
            raise SpecError(f"invalid-field-type: {fctx}.bbox must be 4 integers", code="invalid-field-type")
        bb_norm = [int(v) for v in raw_bb]
        if any(v < 0 for v in bb_norm):
            raise SpecError(f"invalid-spec-field: {fctx}.bbox values must be >= 0, got {bb_norm!r}", code="invalid-spec-field")

        raw_pts = fobj["points"]
        if not isinstance(raw_pts, dict):
            raise SpecError(f"invalid-field-type: {fctx}.points must be an object", code="invalid-field-type")

        norm_pts: Dict[str, Dict[str, Any]] = {}
        for pname, pobj in raw_pts.items():
            if not isinstance(pname, str) or not pname.strip():
                raise SpecError(f"invalid-field-type: {fctx}.points key must be non-empty string", code="invalid-field-type")
            pctx = f"{fctx}.points.{pname}"
            check_closed_keys(pobj, _ANCHORS_PT_REQ, _ANCHORS_PT_OPT, pctx, err_cls=SpecError)
            pt_out: Dict[str, Any] = {
                "x": _check_finite_coord(pobj["x"], f"{pctx}.x"),
                "y": _check_finite_coord(pobj["y"], f"{pctx}.y"),
            }
            if "vx" in pobj:
                pt_out["vx"] = _check_finite_coord(pobj["vx"], f"{pctx}.vx")
            if "vy" in pobj:
                pt_out["vy"] = _check_finite_coord(pobj["vy"], f"{pctx}.vy")
            if "z_layer" in pobj:
                zl = pobj["z_layer"]
                if isinstance(zl, str) and zl.strip():
                    pt_out["z_layer"] = zl
                elif is_int_strict(zl):
                    pt_out["z_layer"] = int(zl)
                else:
                    raise SpecError(
                        f"invalid-field-type: {pctx}.z_layer must be non-empty string or int, got {zl!r}",
                        code="invalid-field-type",
                    )
            if "visible" in pobj:
                vis = pobj["visible"]
                if not isinstance(vis, bool):
                    raise SpecError(f"invalid-field-type: {pctx}.visible must be boolean", code="invalid-field-type")
                pt_out["visible"] = vis
            norm_pts[pname] = pt_out

        norm_frames[fid] = {
            "bbox": bb_norm,
            "points": norm_pts,
        }

    return {
        "schema": ANCHORS_SCHEMA,
        "source_backend": backend,
        "canvas_size": [w_c, h_c],
        "ground_y": gy,
        "frames": norm_frames,
    }


def load_anchors(path: str | Path) -> Dict[str, Any]:
    """Load and validate a `pixelsmith-anchors/1` JSON file."""
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise SpecError(f"missing-referenced-file: anchors file not found: {p}", code="missing-referenced-file")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SpecError(f"{p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    return validate_anchors(raw)


def save_anchors(path: str | Path, data: Dict[str, Any]) -> Path:
    """Validate and save a `pixelsmith-anchors/1` JSON file."""
    norm = validate_anchors(data)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(norm, indent=2) + "\n", encoding="utf-8", newline="\n")
    return p


def build_anchors_doc(
    *,
    source_backend: str,
    canvas_size: Tuple[int, int],
    ground_y: int,
    frame_points: Mapping[str, Mapping[str, Any]],
    frame_bboxes: Mapping[str, Sequence[int]],
) -> Dict[str, Any]:
    """Build a validated `pixelsmith-anchors/1` document with automatic finite-difference `(vx, vy)`."""
    if not isinstance(frame_points, Mapping) or not frame_points:
        raise SpecError("invalid-spec-field: frame_points must be a non-empty mapping", code="invalid-spec-field")
    if not isinstance(frame_bboxes, Mapping):
        raise SpecError("invalid-field-type: frame_bboxes must be a mapping", code="invalid-field-type")

    frames_out: Dict[str, Dict[str, Any]] = {}
    prev_xy: Dict[str, Tuple[float, float]] = {}

    for idx, (fid, pts_map) in enumerate(frame_points.items()):
        if fid not in frame_bboxes:
            raise SpecError(
                f"invalid-spec-field: frame_bboxes missing frame {fid!r}",
                code="invalid-spec-field",
            )
        if not isinstance(pts_map, Mapping):
            raise SpecError(f"invalid-field-type: frame_points[{fid!r}] must be a mapping", code="invalid-field-type")

        cur_xy: Dict[str, Tuple[float, float]] = {}
        cur_pts: Dict[str, Dict[str, Any]] = {}
        for pname, raw_pt in pts_map.items():
            if isinstance(raw_pt, Mapping):
                pt_dict: Dict[str, Any] = dict(raw_pt)
                if "x" not in pt_dict or "y" not in pt_dict:
                    raise SpecError(
                        f"invalid-spec-field: frame {fid!r} point {pname!r} missing x/y",
                        code="invalid-spec-field",
                    )
                px = _check_finite_coord(pt_dict["x"], f"frame_points.{fid}.{pname}.x")
                py = _check_finite_coord(pt_dict["y"], f"frame_points.{fid}.{pname}.y")
            elif isinstance(raw_pt, (tuple, list)) and len(raw_pt) == 2:
                px = _check_finite_coord(raw_pt[0], f"frame_points.{fid}.{pname}[0]")
                py = _check_finite_coord(raw_pt[1], f"frame_points.{fid}.{pname}[1]")
                pt_dict = {"x": px, "y": py}
            else:
                raise SpecError(
                    f"invalid-field-type: frame {fid!r} point {pname!r} must be object or (x, y) pair",
                    code="invalid-field-type",
                )

            if idx == 0 or pname not in prev_xy:
                vx, vy = 0.0, 0.0
            else:
                vx = round(px - prev_xy[pname][0], 6)
                vy = round(py - prev_xy[pname][1], 6)

            pt_dict["x"] = px
            pt_dict["y"] = py
            pt_dict["vx"] = vx
            pt_dict["vy"] = vy
            cur_pts[pname] = pt_dict
            cur_xy[pname] = (px, py)

        raw_bb = frame_bboxes[fid]
        bb_list = list(raw_bb) if isinstance(raw_bb, (list, tuple)) else raw_bb
        frames_out[fid] = {
            "bbox": bb_list,
            "points": cur_pts,
        }
        prev_xy = cur_xy

    extra_bb = set(frame_bboxes.keys()) - set(frame_points.keys())
    if extra_bb:
        raise SpecError(
            f"invalid-spec-field: frame_bboxes has extra frame(s) not in frame_points: {sorted(extra_bb)}",
            code="invalid-spec-field",
        )

    doc: Dict[str, Any] = {
        "schema": ANCHORS_SCHEMA,
        "source_backend": source_backend,
        "canvas_size": list(canvas_size) if isinstance(canvas_size, (list, tuple)) else canvas_size,
        "ground_y": ground_y,
        "frames": frames_out,
    }
    return validate_anchors(doc)


def _lookup_anchor_point(
    name: str,
    *,
    frame_id: str,
    anchors_data: Optional[Dict[str, Any]],
) -> Tuple[float, float]:
    if anchors_data is None or not isinstance(anchors_data, Mapping):
        raise SpecError(
            f"unknown-anchor-reference: anchor @{name} requires anchors_data (missing)",
            code="unknown-anchor-reference",
        )
    frames = anchors_data.get("frames")
    if not isinstance(frames, Mapping) or frame_id not in frames:
        raise SpecError(
            f"unknown-anchor-reference: frame {frame_id!r} not found in anchors_data for @{name}",
            code="unknown-anchor-reference",
        )
    pts = frames[frame_id].get("points") if isinstance(frames[frame_id], Mapping) else None
    if not isinstance(pts, Mapping) or name not in pts:
        raise SpecError(
            f"unknown-anchor-reference: unknown anchor @{name} on frame {frame_id!r}",
            code="unknown-anchor-reference",
        )
    pt = pts[name]
    return float(pt["x"]), float(pt["y"])


def resolve_anchor_token(
    token: str,
    *,
    frame_id: str,
    anchors_data: Optional[Dict[str, Any]],
    ground_y: Optional[int] = None,
) -> Tuple[float, float]:
    """Resolve an anchor/coordinate token into `(x, y)` floats.

    Supported forms:
      - `@weapon_tip` -> `(pt.x, pt.y)`
      - `@weapon_tip+2,-1` or `@foot_r-3,+1` -> `(pt.x + dx, pt.y + dy)`
      - `32,@ground_y` or `32,@ground_y-2` -> `(32.0, ground_y + dy)`
      - `@torso_center,@ground_y` or `@torso_center+2,@ground_y-1` -> `(pt.x + dx, ground_y + dy)`
      - `32,48` -> `(32.0, 48.0)`
    """
    if not isinstance(token, str) or not token.strip():
        raise SpecError(f"unknown-anchor-reference: invalid anchor token {token!r}", code="unknown-anchor-reference")
    tok = token.strip()
    if ground_y is not None and not is_int_strict(ground_y):
        raise SpecError(f"invalid-field-type: ground_y must be an integer, got {ground_y!r}", code="invalid-field-type")

    if "," not in tok:
        m = _RE_ANCHOR_ONLY.fullmatch(tok)
        if not m:
            raise SpecError(f"unknown-anchor-reference: malformed anchor token {token!r}", code="unknown-anchor-reference")
        name = m.group(1)
        if name == "ground_y":
            raise SpecError(
                "unknown-anchor-reference: @ground_y specifies only Y and must be paired as X,@ground_y",
                code="unknown-anchor-reference",
            )
        return _lookup_anchor_point(name, frame_id=frame_id, anchors_data=anchors_data)

    parts = tok.split(",")
    if len(parts) != 2:
        raise SpecError(f"unknown-anchor-reference: malformed coordinate token {token!r}", code="unknown-anchor-reference")
    left, right = parts[0].strip(), parts[1].strip()

    # Case 1: `@anchor+dx,dy` (single anchor with explicit signed dx and numeric dy offset)
    m_off = _RE_ANCHOR_WITH_SIGNED_OFFSET.fullmatch(left)
    if m_off and _RE_PLAIN_NUM.fullmatch(right):
        name, dx_s = m_off.group(1), m_off.group(2)
        if name == "ground_y":
            raise SpecError(
                f"unknown-anchor-reference: @ground_y cannot be used as X coordinate in {token!r}",
                code="unknown-anchor-reference",
            )
        ax, ay = _lookup_anchor_point(name, frame_id=frame_id, anchors_data=anchors_data)
        return (ax + float(dx_s), ay + float(right))

    # Case 1b: `@anchor,+dy` or `@anchor,-dy` (single anchor with explicit signed dy offset, dx=0)
    m_bare = _RE_ANCHOR_ONLY.fullmatch(left)
    if m_bare and _RE_SIGNED_ONLY_NUM.fullmatch(right):
        name = m_bare.group(1)
        if name == "ground_y":
            raise SpecError(
                f"unknown-anchor-reference: @ground_y cannot be used as X coordinate in {token!r}",
                code="unknown-anchor-reference",
            )
        ax, ay = _lookup_anchor_point(name, frame_id=frame_id, anchors_data=anchors_data)
        return (ax, ay + float(right))

    # Case 2: Independent X and Y expressions (`X_expr,Y_expr`)
    if _RE_PLAIN_NUM.fullmatch(left):
        x_val = float(left)
    else:
        mx = _RE_ANCHOR_OPT_OFFSET.fullmatch(left)
        if not mx or mx.group(1) == "ground_y":
            raise SpecError(f"unknown-anchor-reference: invalid X expression {left!r} in {token!r}", code="unknown-anchor-reference")
        ax, _ay = _lookup_anchor_point(mx.group(1), frame_id=frame_id, anchors_data=anchors_data)
        x_val = ax + (float(mx.group(2)) if mx.group(2) else 0.0)

    if _RE_PLAIN_NUM.fullmatch(right):
        y_val = float(right)
    else:
        my = _RE_ANCHOR_OPT_OFFSET.fullmatch(right)
        if not my:
            raise SpecError(f"unknown-anchor-reference: invalid Y expression {right!r} in {token!r}", code="unknown-anchor-reference")
        y_name, dy_s = my.group(1), my.group(2)
        dy_off = float(dy_s) if dy_s else 0.0
        if y_name == "ground_y":
            if ground_y is None:
                raise SpecError(
                    f"unknown-anchor-reference: @ground_y referenced in {token!r} but ground_y is None",
                    code="unknown-anchor-reference",
                )
            y_val = float(ground_y) + dy_off
        else:
            _bx, by = _lookup_anchor_point(y_name, frame_id=frame_id, anchors_data=anchors_data)
            y_val = by + dy_off

    return (x_val, y_val)


def _mask_bbox(mask: np.ndarray) -> List[int]:
    if not mask.any():
        return [0, 0, 0, 0]
    ys, xs = np.nonzero(mask)
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    return [x0, y0, x1 - x0 + 1, y1 - y0 + 1]


def _mask_centroid(mask: np.ndarray) -> Tuple[float, float]:
    ys, xs = np.nonzero(mask)
    return (round(float(xs.mean()), 2), round(float(ys.mean()), 2))


def _mask_farthest_from(mask: np.ndarray, origin_xy: Tuple[float, float]) -> Tuple[float, float]:
    ys, xs = np.nonzero(mask)
    dx = xs.astype(np.float64) - origin_xy[0]
    dy = ys.astype(np.float64) - origin_xy[1]
    idx = int(np.argmax(dx * dx + dy * dy))
    return (float(xs[idx]), float(ys[idx]))


def _mask_closest_to(mask: np.ndarray, origin_xy: Tuple[float, float]) -> Tuple[float, float]:
    ys, xs = np.nonzero(mask)
    dx = xs.astype(np.float64) - origin_xy[0]
    dy = ys.astype(np.float64) - origin_xy[1]
    idx = int(np.argmin(dx * dx + dy * dy))
    return (float(xs[idx]), float(ys[idx]))


def _mask_bottom_center(mask: np.ndarray) -> Tuple[float, float]:
    ys, xs = np.nonzero(mask)
    max_y = int(ys.max())
    row_xs = xs[ys == max_y]
    return (round(float(row_xs.mean()), 2), float(max_y))


def _find_matching_part(
    part_masks: Mapping[str, np.ndarray],
    *,
    exact: Sequence[str],
    substrings: Sequence[str],
    exclude: Sequence[str] = (),
) -> Optional[str]:
    excl = set(exclude)
    for name in exact:
        if name in part_masks and name not in excl and part_masks[name].any():
            return name
    for pname, m in part_masks.items():
        if pname in excl or not m.any():
            continue
        low = pname.lower()
        if any(sub in low for sub in substrings):
            return pname
    return None


def extract_anchors_from_frames(
    spec: Any,
    frames: Sequence[Any],
    *,
    ground_y: int,
    source_backend: str = "pure_2d",
) -> Dict[str, Any]:
    """Derive standard `pixelsmith-anchors/1` points per frame from flat, M1, or M2 resolved frames."""
    if not frames:
        raise SpecError("invalid-spec-field: extract_anchors_from_frames requires at least one frame", code="invalid-spec-field")

    g0 = frames[0].grid if hasattr(frames[0], "grid") else frames[0]
    w_c, h_c = int(g0.width), int(g0.height)
    anat = getattr(spec, "anatomy_spec", None)

    frame_points: Dict[str, Dict[str, Any]] = {}
    frame_bboxes: Dict[str, List[int]] = {}

    for idx, rf in enumerate(frames):
        fid = rf.spec.id if hasattr(rf, "spec") else f"f{idx}"
        nv_grid = extract_non_vfx_grid(rf, spec) if hasattr(rf, "grid") else rf
        body_mask = np.asarray(nv_grid.data >= 0, dtype=bool)
        bb = _mask_bbox(body_mask)
        frame_bboxes[fid] = bb

        if not body_mask.any():
            frame_points[fid] = {
                name: {"x": 0.0, "y": 0.0, "visible": False}
                for name in ("torso_center", "head", "weapon_tip", "foot_l", "foot_r")
            }
            continue

        x0, y0, bw, bh = bb
        x1 = x0 + max(0, bw - 1)
        y1 = y0 + max(0, bh - 1)
        body_cx, body_cy = _mask_centroid(body_mask)

        # Fallback silhouette-derived anchors (used directly for flat sprites or missing parts)
        fb_torso = (body_cx, body_cy)
        fb_head = (body_cx, round(y0 + 0.20 * max(1, y1 - y0), 2))
        fb_weapon_tip = (float(x1), round(y0 + 0.45 * max(1, y1 - y0), 2))
        fb_foot_l = (round(x0 + 0.25 * max(1, x1 - x0), 2), float(y1))
        fb_foot_r = (round(x0 + 0.75 * max(1, x1 - x0), 2), float(y1))

        pts: Dict[str, Dict[str, Any]] = {}
        if anat is not None:
            part_masks: Dict[str, np.ndarray] = {}
            part_layer: Dict[str, Optional[str]] = {}
            m2 = getattr(rf, "m2_state", None)
            m1 = getattr(rf, "m1_state", None)

            for pname, pdef in anat.parts.items():
                if pdef.ephemeral_vfx:
                    continue
                pidx = anat.part_to_idx[pname]
                if m2 is not None and isinstance(getattr(m2, "layer_parts", None), dict):
                    pm = np.zeros((h_c, w_c), dtype=bool)
                    best_lid: Optional[str] = None
                    best_cnt = 0
                    for lid, lp_arr in m2.layer_parts.items():
                        lc_arr = m2.layer_colors[lid]
                        lm = (lp_arr == pidx) & (lc_arr >= 0)
                        cnt = int(lm.sum())
                        if cnt > 0:
                            pm |= lm
                            if cnt > best_cnt:
                                best_cnt = cnt
                                best_lid = lid
                    part_masks[pname] = pm
                    part_layer[pname] = best_lid
                elif m1 is not None:
                    pm = (m1.part_grid == pidx) & (m1.grid.data >= 0)
                    part_masks[pname] = pm
                    part_layer[pname] = None

            def _mk_pt(xy: Tuple[float, float], pname: Optional[str] = None) -> Dict[str, Any]:
                out_p: Dict[str, Any] = {"x": float(xy[0]), "y": float(xy[1]), "visible": True}
                if pname is not None and part_layer.get(pname):
                    out_p["z_layer"] = str(part_layer[pname])
                return out_p

            root_candidates = [p for p, pd in anat.parts.items() if pd.parent is None and not pd.ephemeral_vfx]
            torso_p = _find_matching_part(
                part_masks,
                exact=("torso", "body", "trunk", *root_candidates),
                substrings=("torso", "body", "chest", "trunk"),
            )
            torso_xy = _mask_centroid(part_masks[torso_p]) if torso_p else fb_torso
            pts["torso_center"] = _mk_pt(torso_xy, torso_p)

            head_p = _find_matching_part(
                part_masks,
                exact=("head", "skull", "helmet", "jaw"),
                substrings=("head", "skull", "helm", "face", "jaw"),
            )
            head_xy = _mask_centroid(part_masks[head_p]) if head_p else fb_head
            pts["head"] = _mk_pt(head_xy, head_p)

            weapon_p = _find_matching_part(
                part_masks,
                exact=("weapon", "sword", "blade", "staff", "spear", "axe", "hammer", "wand", "dagger", "lance", "scythe"),
                substrings=("weapon", "sword", "blade", "staff", "spear", "axe", "hammer", "club", "wand", "bow", "dagger", "lance", "scythe", "claw"),
            )
            if weapon_p is not None:
                pts["weapon_base"] = _mk_pt(_mask_closest_to(part_masks[weapon_p], torso_xy), weapon_p)
                pts["weapon_tip"] = _mk_pt(_mask_farthest_from(part_masks[weapon_p], torso_xy), weapon_p)
            else:
                arm_r_p = _find_matching_part(
                    part_masks,
                    exact=("hand_r", "front_arm", "arm_r", "fore_r", "front_right", "pseudopod_r", "hand_l", "arm_l"),
                    substrings=("hand_r", "front_arm", "arm_r", "fore_r", "arm", "hand", "pseudopod"),
                )
                if arm_r_p is not None:
                    pts["weapon_tip"] = _mk_pt(_mask_farthest_from(part_masks[arm_r_p], torso_xy), arm_r_p)
                else:
                    pts["weapon_tip"] = _mk_pt(fb_weapon_tip)

            hand_r_p = _find_matching_part(
                part_masks,
                exact=("hand_r", "front_arm", "arm_r", "fore_r", "front_right"),
                substrings=("hand_r", "front_arm", "arm_r", "fore_r"),
            )
            if hand_r_p is not None:
                pts["hand_r"] = _mk_pt(_mask_farthest_from(part_masks[hand_r_p], torso_xy), hand_r_p)
            hand_l_p = _find_matching_part(
                part_masks,
                exact=("hand_l", "back_arm", "arm_l", "fore_l", "front_left"),
                substrings=("hand_l", "back_arm", "arm_l", "fore_l"),
                exclude=(hand_r_p,) if hand_r_p else (),
            )
            if hand_l_p is not None:
                pts["hand_l"] = _mk_pt(_mask_farthest_from(part_masks[hand_l_p], torso_xy), hand_l_p)

            foot_l_p = _find_matching_part(
                part_masks,
                exact=("foot_l", "leg_left", "leg_l", "hind_l", "hind_left", "rear_left_lower", "rear_left", "pseudopod_l"),
                substrings=("foot_l", "leg_l", "left_leg", "hind_l", "rear_l", "pseudopod_l"),
            )
            foot_r_p = _find_matching_part(
                part_masks,
                exact=("foot_r", "leg_right", "leg_r", "hind_r", "hind_right", "rear_right_lower", "rear_right", "front_right", "pseudopod_r"),
                substrings=("foot_r", "leg_r", "right_leg", "hind_r", "rear_r", "pseudopod_r"),
                exclude=(foot_l_p,) if foot_l_p else (),
            )
            pts["foot_l"] = _mk_pt(_mask_bottom_center(part_masks[foot_l_p]), foot_l_p) if foot_l_p else _mk_pt(fb_foot_l)
            pts["foot_r"] = _mk_pt(_mask_bottom_center(part_masks[foot_r_p]), foot_r_p) if foot_r_p else _mk_pt(fb_foot_r)
        else:
            pts["torso_center"] = {"x": fb_torso[0], "y": fb_torso[1], "visible": True}
            pts["head"] = {"x": fb_head[0], "y": fb_head[1], "visible": True}
            pts["weapon_tip"] = {"x": fb_weapon_tip[0], "y": fb_weapon_tip[1], "visible": True}
            pts["foot_l"] = {"x": fb_foot_l[0], "y": fb_foot_l[1], "visible": True}
            pts["foot_r"] = {"x": fb_foot_r[0], "y": fb_foot_r[1], "visible": True}

        frame_points[fid] = pts

    return build_anchors_doc(
        source_backend=source_backend,
        canvas_size=(w_c, h_c),
        ground_y=int(ground_y),
        frame_points=frame_points,
        frame_bboxes=frame_bboxes,
    )
