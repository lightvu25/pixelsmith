"""Landmark-Anchored Pass-3 2D Creative Polish DSL (`polish2d`).

Executes 7 creative 2D pixel-art polish directives (`ground_squash`, `exaggerate_part`,
`limb_smear`, `sculpt_ribbon`, `sculpt_contour`, `relight_clusters`, `pixel_craft_clean`)
cleanly alongside standard patch/VFX commands inside `FrameSpec.override_patch` across M2,
M1, and flat `Grid` states with exact `line N` `PatchError` diagnostics and full provenance.
"""
from __future__ import annotations

import copy
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .anatomy import (
    PART_NONE,
    PART_UNKNOWN,
    PROV_DISPLACED,
    PROV_EMPTY,
    PROV_NEWLY_PAINTED,
    AnatomySpec,
    PatchError,
    apply_m1_patch,
    connected_components_mask,
)
from .cage25d import (
    _apply_forward_dark_outline_priority,
    _colors_luminance,
    _palette_luminance,
    _synthesize_part_dome_normals,
    synthesize_mold_normals,
)
from .grid import TRANSPARENT, Grid
from .layers import (
    PROV_BASE_STATIONARY,
    SEG_NONE,
    SEG_UNKNOWN,
    LayersSpec,
    M2FrameState,
    apply_m2_patch,
    evaluate_m2_rigid_for_part,
    sigma_seg_id,
)
from .mold import MoldFrameBlueprint, _squash_matrix_2x2
from .palette import CHARSET
from .patch import apply_patch
from .provenance import (
    LINEAGE_EMPTY,
    LINEAGE_LOCAL_DEFORM,
    LINEAGE_PATCH_PAINT,
    LINEAGE_PATCH_RECOLOR,
    LINEAGE_VFX_SMEAR,
    BuildOpTable,
    PixelLineageLayer,
    compute_m2_composite_lineage,
)
from .qa import _intentional_1px_set

POLISH_CMD_NAMES: Tuple[str, ...] = (
    "ground_squash",
    "exaggerate_part",
    "limb_smear",
    "sculpt_ribbon",
    "sculpt_contour",
    "relight_clusters",
    "pixel_craft_clean",
)

_POLISH_CMD_SET = frozenset(POLISH_CMD_NAMES)
_LIGHT_DIRS: Dict[str, Tuple[float, float, float]] = {
    "top-left": (-0.60, 0.60, 0.52915026),
    "top-right": (0.60, 0.60, 0.52915026),
    "top": (0.0, 0.78, 0.6257795),
    "front": (0.0, 0.0, 1.0),
}
_RE_ROW = re.compile(r"^[0-9a-zA-Z.~]+$")
_RE_AT_HDR = re.compile(r"^at\s+(-?\d+)\s*,\s*(-?\d+)(?:\s+(.*))?$")
_RE_OWN_HDR = re.compile(r"^own\s+([A-Za-z0-9_.\-]+)(.*)$")
_RE_LAYER_HDR = re.compile(r"^layer\s+(\S+)(.*)$")


def is_polish_command(cmd: str) -> bool:
    """Return True iff the first non-comment token of `cmd` is in `POLISH_CMD_NAMES`."""
    if not cmd:
        return False
    stripped = cmd.split("#", 1)[0].strip()
    if not stripped:
        return False
    return stripped.split(None, 1)[0] in _POLISH_CMD_SET


def _perr(lineno: int, detail: str, code: str = "invalid-patch-syntax") -> PatchError:
    return PatchError(f"line {lineno}: {detail}", code=code)


def _r_half_away(v: float) -> int:
    return int(math.floor(v + 0.5)) if v >= 0.0 else -int(math.floor(-v + 0.5))


def _tokenize_polish(cmd: str) -> List[str]:
    norm = re.sub(r"\s*,\s*", ",", cmd.strip())
    return norm.split()


def _parse_float(tok: str, lineno: int, label: str) -> float:
    try:
        val = float(tok)
    except ValueError as exc:
        raise _perr(lineno, f"expected numeric {label}, got {tok!r}") from exc
    if not math.isfinite(val):
        raise _perr(lineno, f"{label} must be finite, got {tok!r}")
    return val


def _parse_color_char(ch: str, n_pal: int, lineno: int, *, allow_transparent: bool = False) -> int:
    if allow_transparent and ch == ".":
        return TRANSPARENT
    if len(ch) != 1:
        raise _perr(lineno, f"{ch!r} is not a palette color char")
    pos = CHARSET.find(ch)
    if pos < 0 or pos >= n_pal:
        raise _perr(
            lineno,
            f"{ch!r} is not a palette color (palette has {n_pal}: {CHARSET[:n_pal]!r})",
        )
    return pos


def _parse_color_list(tok: str, n_pal: int, lineno: int) -> List[int]:
    items = tok.split(",")
    if not items or any(not it for it in items):
        raise _perr(lineno, f"invalid color list {tok!r}")
    return [_parse_color_char(it, n_pal, lineno) for it in items]


def _resolve_landmark(tok: str, bp: Optional[MoldFrameBlueprint], lineno: int) -> Tuple[float, float]:
    name = tok[1:]
    if not name or bp is None or name not in bp.landmarks_2d:
        raise _perr(lineno, f"unknown landmark {tok!r}", code="unknown-reference-id")
    pt = bp.landmarks_2d[name]
    return float(pt[0]), float(pt[1])


def _parse_point_or_landmark(tok: str, bp: Optional[MoldFrameBlueprint], lineno: int, label: str = "point") -> Tuple[float, float]:
    if tok.startswith("@"):
        return _resolve_landmark(tok, bp, lineno)
    parts = tok.split(",")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise _perr(lineno, f"invalid {label} {tok!r}; expected X,Y or @landmark")
    return _parse_float(parts[0], lineno, f"{label}.x"), _parse_float(parts[1], lineno, f"{label}.y")


def _parse_pair_floats(tok: str, lineno: int, label: str) -> Tuple[float, float]:
    parts = tok.split(",")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise _perr(lineno, f"invalid {label} {tok!r}; expected A,B")
    return _parse_float(parts[0], lineno, f"{label}[0]"), _parse_float(parts[1], lineno, f"{label}[1]")


def _clone_m2_state(src: M2FrameState, lspec: LayersSpec, *, init_lineage: bool) -> M2FrameState:
    layer_lin: Optional[Dict[str, PixelLineageLayer]] = None
    if src.layer_lineage is not None:
        layer_lin = {lid: ll.copy() for lid, ll in src.layer_lineage.items()}
    elif init_lineage:
        layer_lin = {
            ld.id: PixelLineageLayer.init_master(src.layer_colors[ld.id], part_grid=src.layer_parts[ld.id], layer_idx=idx)
            for idx, ld in enumerate(lspec.layers)
        }
    return M2FrameState(
        layer_colors={k: v.copy() for k, v in src.layer_colors.items()},
        layer_parts={k: v.copy() for k, v in src.layer_parts.items()},
        layer_segments={k: v.copy() for k, v in src.layer_segments.items()},
        layer_prov={k: v.copy() for k, v in src.layer_prov.items()},
        layer_origin={k: v.copy() for k, v in src.layer_origin.items()},
        transforms=dict(src.transforms),
        sigma=dict(src.sigma),
        rigid=dict(src.rigid),
        s_canvas=src.s_canvas,
        grid=src.grid.copy(),
        stack=src.stack,
        base_id=src.base_id,
        patch_warnings=list(src.patch_warnings),
        layer_lineage=layer_lin,
        lineage=(src.lineage.copy() if src.lineage is not None else None),
        rotations={k: v.copy() for k, v in src.rotations.items()},
        layer_z_override=(dict(src.layer_z_override) if src.layer_z_override is not None else None),
    )


def _clone_m1_state(src: Any, *, init_lineage: bool) -> Any:
    st = copy.copy(src)
    st.grid = src.grid.copy()
    st.part_grid = src.part_grid.copy()
    st.prov = src.prov.copy()
    st.origin_coord = src.origin_coord.copy()
    st.color_rev = {k: v.copy() for k, v in src.color_rev.items()}
    st.transforms = dict(src.transforms)
    st.sigma = dict(src.sigma)
    st.rigid = dict(src.rigid)
    st.history_under = {k: list(v) for k, v in src.history_under.items()}
    st.vacated_coords = set(src.vacated_coords)
    st.vacated_exposed = set(src.vacated_exposed)
    st.patch_warnings = list(src.patch_warnings)
    st.rotations = {k: v.copy() for k, v in src.rotations.items()}
    if src.lineage is not None:
        st.lineage = src.lineage.copy()
    elif init_lineage:
        st.lineage = PixelLineageLayer.init_master(src.grid.data, part_grid=src.part_grid)
    return st


def _mark_m2_rot_dirty(st: M2FrameState, lspec: LayersSpec, anat: AnatomySpec, part_name: Optional[str]) -> None:
    if not part_name:
        return
    if part_name in st.rotations:
        st.rotations[part_name].canonical_base_dirty = True
    for sdef in lspec.segments.values():
        if sdef.part == part_name:
            skey = f"segment:{sdef.id}" if sdef.id in anat.part_to_idx else sdef.id
            if skey in st.rotations:
                st.rotations[skey].canonical_base_dirty = True


def _touched_part_names(
    mask: np.ndarray,
    p_arr: Optional[np.ndarray],
    anat: Optional[AnatomySpec],
) -> Set[str]:
    if p_arr is None or anat is None or not mask.any():
        return set()
    out: Set[str] = set()
    for pv in np.unique(p_arr[mask]).tolist():
        pi = int(pv)
        if 0 <= pi < len(anat.part_names):
            out.add(anat.part_names[pi])
    return out


def _material_allowed_for_part(
    visual_plan: Optional[Dict[str, Any]],
    palette: Sequence[Tuple[int, int, int]],
    part_name: Optional[str],
) -> Optional[Set[int]]:
    if not visual_plan or part_name is None:
        return None
    mats = visual_plan.get("materials") or {}
    if not mats:
        return None
    rgb_map = {tuple(int(v) for v in col): idx for idx, col in enumerate(palette)}
    allowed: Set[int] = set()
    found = False
    for mdef in mats.values():
        assigned = mdef.get("assigned_parts") or []
        if part_name not in assigned:
            continue
        found = True
        for ch in mdef.get("palette_chars") or []:
            pos = CHARSET.find(ch)
            if 0 <= pos < len(palette):
                allowed.add(pos)
        for hx in mdef.get("palette_hex") or []:
            s = str(hx).strip().lstrip("#")
            if len(s) == 6:
                rgb = (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
                if rgb in rgb_map:
                    allowed.add(rgb_map[rgb])
    return allowed if found else None


def _infer_part_ramp(
    c_arr: np.ndarray,
    part_mask: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    *,
    visual_plan: Optional[Dict[str, Any]],
    part_name: Optional[str],
) -> List[int]:
    """Infer non-outline color ramp ordered darkest->brightest from part pixels + materials."""
    pal_lum = _palette_luminance(palette)
    pm = part_mask & (c_arr >= 0)
    if not pm.any():
        return []
    obs_cols = [int(v) for v in np.unique(c_arr[pm]).tolist() if 0 <= int(v) < len(palette)]
    allowed = _material_allowed_for_part(visual_plan, palette, part_name)
    cand_cols = sorted(set(obs_cols) | (allowed or set()), key=lambda idx: (float(pal_lum[idx]), idx))
    if allowed is not None:
        filtered = [c for c in cand_cols if c in allowed]
        if filtered:
            cand_cols = filtered
    if len(cand_cols) <= 1:
        return cand_cols

    # Detect outer contour outline color (darkest color predominantly sitting on silhouette boundary)
    darkest = cand_cols[0]
    if len(cand_cols) >= 3:
        pad = np.pad(pm, 1, mode="constant", constant_values=False)
        interior_4 = pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
        boundary = pm & (~interior_4)
        dark_mask = pm & (c_arr == darkest)
        if dark_mask.any():
            on_bnd = float((dark_mask & boundary).sum()) / float(dark_mask.sum())
            bnd_cov = float((dark_mask & boundary).sum()) / float(max(1, int(boundary.sum())))
            if on_bnd >= 0.55 and bnd_cov >= 0.35:
                return cand_cols[1:]
        elif allowed is not None:
            # Darkest color in material ramp not present inside interior may be outline
            return cand_cols[1:]
    return cand_cols


def _affine_warp_mask(
    c_arr: np.ndarray,
    src_mask: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    mat: np.ndarray,
    inv_mat: np.ndarray,
    anchor_xy: Tuple[float, float],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, int, int]:
    """Contour-preserving 2D inverse+forward-outline-priority warp inside clipped dst bbox."""
    h, w = c_arr.shape
    if not src_mask.any():
        return np.zeros((0, 0), dtype=bool), np.zeros((0, 0), dtype=np.int64), np.zeros((0, 0), dtype=np.int64), 0, 0
    sy_m, sx_m = np.nonzero(src_mask)
    ax, ay = float(anchor_xy[0]), float(anchor_xy[1])
    dx_s = sx_m.astype(np.float64) - ax
    dy_s = sy_m.astype(np.float64) - ay
    fx_m = ax + mat[0, 0] * dx_s + mat[0, 1] * dy_s
    fy_m = ay + mat[1, 0] * dx_s + mat[1, 1] * dy_s

    dx0 = max(0, int(math.floor(float(fx_m.min()))) - 1)
    dx1 = min(w - 1, int(math.ceil(float(fx_m.max()))) + 1)
    dy0 = max(0, int(math.floor(float(fy_m.min()))) - 1)
    dy1 = min(h - 1, int(math.ceil(float(fy_m.max()))) + 1)
    if dx1 < dx0 or dy1 < dy0:
        return np.zeros((0, 0), dtype=bool), np.zeros((0, 0), dtype=np.int64), np.zeros((0, 0), dtype=np.int64), 0, 0

    gy, gx = np.mgrid[dy0 : dy1 + 1, dx0 : dx1 + 1]
    bh, bw = gy.shape
    rx = gx.astype(np.float64) - ax
    ry = gy.astype(np.float64) - ay
    fx_inv = ax + inv_mat[0, 0] * rx + inv_mat[0, 1] * ry
    fy_inv = ay + inv_mat[1, 0] * rx + inv_mat[1, 1] * ry
    sx_nn = np.floor(fx_inv + 0.5 + 1e-9).astype(np.int64)
    sy_nn = np.floor(fy_inv + 0.5 + 1e-9).astype(np.int64)
    valid = (sx_nn >= 0) & (sx_nn < w) & (sy_nn >= 0) & (sy_nn < h)
    hit = np.zeros((bh, bw), dtype=bool)
    hit[valid] = src_mask[sy_nn[valid], sx_nn[valid]]
    sx_pick = np.where(hit, sx_nn, -1)
    sy_pick = np.where(hit, sy_nn, -1)

    pal_lum = _palette_luminance(palette)
    src_lum_full = _colors_luminance(c_arr, pal_lum)
    _apply_forward_dark_outline_priority(
        hit,
        sx_pick,
        sy_pick,
        dx0=dx0,
        dy0=dy0,
        fx_m=fx_m,
        fy_m=fy_m,
        sx_m=sx_m,
        sy_m=sy_m,
        lum_m=src_lum_full[sy_m, sx_m],
        src_lum_full=src_lum_full,
    )
    return hit, sx_pick, sy_pick, dx0, dy0


def _stamp_warped_lineage(
    lin: PixelLineageLayer,
    src_lin: PixelLineageLayer,
    lifted_mask: np.ndarray,
    dst_mask: np.ndarray,
    dst_src_xy: np.ndarray,
    *,
    oid: int,
    pidx: int,
    layer_idx: int,
    lineage_code: int,
    p_pre: Optional[np.ndarray] = None,
) -> None:
    """Update `PixelLineageLayer` for warped pixels while enforcing valid `root_origin_part`."""
    oid_u = np.uint32(oid)
    if lifted_mask.any():
        lin.op_id_grid[lifted_mask] = oid_u
        lin.lineage_class[lifted_mask] = np.uint8(LINEAGE_EMPTY)
        lin.root_origin_xy[lifted_mask] = (-1, -1)
        lin.root_origin_part[lifted_mask] = -1
        lin.root_origin_layer[lifted_mask] = -1
        lin.hop_count[lifted_mask] = 0
        lin.revealed_by_op_id[lifted_mask] = 0
    if not dst_mask.any():
        return
    dys, dxs = np.nonzero(dst_mask)
    sxs = dst_src_xy[dys, dxs, 0]
    sys = dst_src_xy[dys, dxs, 1]
    lin.op_id_grid[dys, dxs] = oid_u
    lin.lineage_class[dys, dxs] = np.uint8(lineage_code)
    lin.revealed_by_op_id[dys, dxs] = 0
    if pidx >= 0:
        lin.root_origin_part[dys, dxs] = np.int16(pidx)
    elif p_pre is not None:
        src_p = p_pre[sys, sxs]
        pre_rp = src_lin.root_origin_part[sys, sxs]
        lin.root_origin_part[dys, dxs] = np.where(src_p >= 0, src_p, pre_rp).astype(np.int16)
    else:
        lin.root_origin_part[dys, dxs] = np.int16(PART_NONE)
    if layer_idx >= 0:
        lin.root_origin_layer[dys, dxs] = np.int16(layer_idx)
    rox = src_lin.root_origin_xy[sys, sxs, 0]
    roy = src_lin.root_origin_xy[sys, sxs, 1]
    valid_r = rox >= 0
    lin.root_origin_xy[dys, dxs, 0] = np.where(valid_r, rox, sxs).astype(np.int16)
    lin.root_origin_xy[dys, dxs, 1] = np.where(valid_r, roy, sys).astype(np.int16)
    lin.hop_count[dys, dxs] = src_lin.hop_count[sys, sxs]


def _anchor_origin_for_part(
    part_mask: np.ndarray,
    lin: Optional[PixelLineageLayer],
) -> Tuple[int, int]:
    """Return a valid Frame-0 `(rx, ry)` inside `part_mask` (fallback to part centroid pixel)."""
    if not part_mask.any():
        return (-1, -1)
    ys, xs = np.nonzero(part_mask)
    if lin is not None:
        rox = lin.root_origin_xy[ys, xs, 0]
        roy = lin.root_origin_xy[ys, xs, 1]
        valid = (rox >= 0) & (roy >= 0)
        if valid.any():
            v_xs = rox[valid]
            v_ys = roy[valid]
            mid = len(v_xs) // 2
            return int(v_xs[mid]), int(v_ys[mid])
    return int(round(float(xs.mean()))), int(round(float(ys.mean())))


def _find_joint_contact_anchor(
    p_mask: np.ndarray,
    c_mask: np.ndarray,
) -> Tuple[float, float]:
    """Compute attachment centroid between parent `p_mask` and child `c_mask`."""
    if not p_mask.any() or not c_mask.any():
        if c_mask.any():
            ys, xs = np.nonzero(c_mask)
            return float(xs.mean()), float(ys.mean())
        return (0.0, 0.0)
    pad_c = np.pad(c_mask, 1, mode="constant", constant_values=False)
    adj_c = np.zeros_like(p_mask)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx != 0 or dy != 0:
                adj_c |= pad_c[1 + dy : 1 + dy + p_mask.shape[0], 1 + dx : 1 + dx + p_mask.shape[1]]
    contact = p_mask & adj_c
    if contact.any():
        ys, xs = np.nonzero(contact)
        return float(xs.mean()), float(ys.mean())
    cys, cxs = np.nonzero(c_mask)
    pys, pxs = np.nonzero(p_mask)
    cy_c, cx_c = float(cys.mean()), float(cxs.mean())
    d2 = (pxs.astype(np.float64) - cx_c) ** 2 + (pys.astype(np.float64) - cy_c) ** 2
    idx = int(np.argmin(d2))
    return float(pxs[idx]), float(pys[idx])


def _require_anatomy_part(
    part_tok: str,
    anat: Optional[AnatomySpec],
    lineno: int,
    *,
    allow_all: bool = False,
) -> Optional[int]:
    if allow_all and part_tok == "all":
        return None
    if anat is None:
        raise _perr(
            lineno,
            f"part {part_tok!r} requires anatomy/layers (no anatomy loaded; use 'all' in flat mode)",
            code="unknown-part-in-patch",
        )
    if part_tok not in anat.part_to_idx:
        raise _perr(lineno, f"unknown part {part_tok!r}", code="unknown-part-in-patch")
    return anat.part_to_idx[part_tok]


def _compute_descendant_shifts(
    root_part: str,
    anat: AnatomySpec,
    part_masks_union: Dict[str, np.ndarray],
    mat: np.ndarray,
    anchor_xy: Tuple[float, float],
    bp: Optional[MoldFrameBlueprint],
) -> Dict[str, Tuple[int, int]]:
    """Compute rigid translation `(dx, dy)` for all non-VFX descendants of `root_part`."""
    shifts: Dict[str, Tuple[int, int]] = {}
    ax, ay = float(anchor_xy[0]), float(anchor_xy[1])
    queue: List[Tuple[str, Optional[Tuple[int, int]]]] = [(ch, None) for ch in anat.children_by_part.get(root_part, ())]
    seen: Set[str] = {root_part}
    while queue:
        ch, inherited_shift = queue.pop(0)
        if ch in seen:
            continue
        seen.add(ch)
        if anat.parts[ch].ephemeral_vfx:
            continue
        if inherited_shift is not None:
            ch_shift = inherited_shift
        else:
            p_mask = part_masks_union.get(root_part)
            c_mask = part_masks_union.get(ch)
            if p_mask is not None and c_mask is not None and p_mask.any() and c_mask.any():
                att_x, att_y = _find_joint_contact_anchor(p_mask, c_mask)
            elif bp is not None and ch in bp.part_transforms:
                xf = bp.part_transforms[ch]
                sxy = xf.get("socket_xy") or xf.get("parent_attach_xy") or xf.get("pivot_xy") or (ax, ay)
                att_x, att_y = float(sxy[0]), float(sxy[1])
            else:
                att_x, att_y = ax, ay
            nx = ax + float(mat[0, 0]) * (att_x - ax) + float(mat[0, 1]) * (att_y - ay)
            ny = ay + float(mat[1, 0]) * (att_x - ax) + float(mat[1, 1]) * (att_y - ay)
            ch_shift = (_r_half_away(nx - att_x), _r_half_away(ny - att_y))
        shifts[ch] = ch_shift
        for grand in anat.children_by_part.get(ch, ()):
            queue.append((grand, ch_shift))
    return shifts


def _apply_part_warp_m2(
    st: M2FrameState,
    lspec: LayersSpec,
    part_name: Optional[str],
    pidx: Optional[int],
    mat: np.ndarray,
    inv_mat: np.ndarray,
    anchor_xy: Tuple[float, float],
    *,
    over: bool,
    child_shifts: Dict[str, Tuple[int, int]],
    op_table: Optional[BuildOpTable],
    frame_id: str,
    source_file: str,
    lineno: int,
    op_kind: str,
    canonical_cmd: str,
    hidden_layers: Set[str],
) -> Tuple[int, Set[str]]:
    anat = lspec.anatomy_spec
    palette = anat.master_grid.palette
    h, w = st.height, st.width
    affected_parts_all: Set[str] = set()
    if part_name:
        affected_parts_all.add(part_name)
    affected_parts_all.update(child_shifts.keys())

    # Plan warped/translated layers before mutating any state (atomic error safety)
    layer_plans: List[Tuple[int, str, np.ndarray, Dict[int, Tuple[np.ndarray, np.ndarray, np.ndarray]]]] = []
    total_written = 0

    for l_idx, ldef in enumerate(lspec.layers):
        lid = ldef.id
        if lid in hidden_layers:
            continue
        c_l = st.layer_colors[lid]
        p_l = st.layer_parts[lid]
        s_l = st.layer_segments[lid]
        o_l = st.layer_origin[lid]

        # Lift mask on this layer for `part_name` + moved `child_shifts`
        lifted_mask = np.zeros((h, w), dtype=bool)
        if pidx is not None:
            lifted_mask |= (p_l == pidx) & (c_l >= 0)
        elif part_name is None:
            lifted_mask |= c_l >= 0
        for ch_name in child_shifts:
            ch_idx = anat.part_to_idx[ch_name]
            lifted_mask |= (p_l == ch_idx) & (c_l >= 0)
        if not lifted_mask.any():
            continue
        if pidx is None:
            affected_parts_all.update(_touched_part_names(lifted_mask, p_l, anat))

        non_lifted_occ = (c_l >= 0) & (~lifted_mask)
        # Destination data per target part index: (dst_mask, dst_src_xy, dst_colors/segs/orig)
        per_part_writes: Dict[int, Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}

        # 1. Warp main part (if present on this layer)
        main_mask = ((p_l == pidx) & (c_l >= 0)) if pidx is not None else (c_l >= 0)
        if main_mask.any():
            hit, sx_pick, sy_pick, dx0, dy0 = _affine_warp_mask(c_l, main_mask, palette, mat, inv_mat, anchor_xy)
            dst_m = np.zeros((h, w), dtype=bool)
            dst_src = np.full((h, w, 2), -1, dtype=np.int32)
            if hit.any():
                bys, bxs = np.nonzero(hit)
                dys, dxs = bys + dy0, bxs + dx0
                if non_lifted_occ[dys, dxs].any():
                    if not over:
                        bad_i = int(np.nonzero(non_lifted_occ[dys, dxs])[0][0])
                        raise _perr(
                            lineno,
                            f"{op_kind} collides with stationary pixel at ({int(dxs[bad_i])},{int(dys[bad_i])}) on layer {lid!r}; pass --over",
                            code="move-part-collision",
                        )
                    overwritten = np.zeros((h, w), dtype=bool)
                    overwritten[dys, dxs] = non_lifted_occ[dys, dxs]
                    affected_parts_all.update(_touched_part_names(overwritten, p_l, anat))
                dst_m[dys, dxs] = True
                dst_src[dys, dxs, 0] = sx_pick[bys, bxs]
                dst_src[dys, dxs, 1] = sy_pick[bys, bxs]
                total_written += int(len(dys))
            target_pidx = pidx if pidx is not None else PART_NONE
            per_part_writes[target_pidx] = (dst_m, dst_src, main_mask)

        # 2. Translate child parts rigidly on this layer
        for ch_name, (cdx, cdy) in child_shifts.items():
            ch_idx = anat.part_to_idx[ch_name]
            ch_mask = (p_l == ch_idx) & (c_l >= 0)
            if not ch_mask.any():
                continue
            ys_c, xs_c = np.nonzero(ch_mask)
            nys_c = ys_c + cdy
            nxs_c = xs_c + cdx
            in_b = (nys_c >= 0) & (nys_c < h) & (nxs_c >= 0) & (nxs_c < w)
            dst_m = np.zeros((h, w), dtype=bool)
            dst_src = np.full((h, w, 2), -1, dtype=np.int32)
            if in_b.any():
                vy, vx = nys_c[in_b], nxs_c[in_b]
                sy_v, sx_v = ys_c[in_b], xs_c[in_b]
                if non_lifted_occ[vy, vx].any():
                    if not over:
                        bad_i = int(np.nonzero(non_lifted_occ[vy, vx])[0][0])
                        raise _perr(
                            lineno,
                            f"{op_kind} child {ch_name!r} collides at ({int(vx[bad_i])},{int(vy[bad_i])}) on layer {lid!r}; pass --over",
                            code="move-part-collision",
                        )
                    overwritten_c = np.zeros((h, w), dtype=bool)
                    overwritten_c[vy, vx] = non_lifted_occ[vy, vx]
                    affected_parts_all.update(_touched_part_names(overwritten_c, p_l, anat))
                dst_m[vy, vx] = True
                dst_src[vy, vx, 0] = sx_v
                dst_src[vy, vx, 1] = sy_v
                total_written += int(len(vy))
            per_part_writes[ch_idx] = (dst_m, dst_src, ch_mask)

        layer_plans.append((l_idx, lid, lifted_mask, per_part_writes))

    oid = 0
    if op_table is not None:
        oid = op_table.record(
            frame_id=frame_id,
            source_file=source_file,
            line_no=lineno,
            op_kind=op_kind,
            canonical_cmd=canonical_cmd,
            part=part_name,
            affected_px=total_written,
        )

    for l_idx, lid, lifted_mask, per_part_writes in layer_plans:
        c_pre = st.layer_colors[lid].copy()
        p_pre = st.layer_parts[lid].copy()
        s_pre = st.layer_segments[lid].copy()
        o_pre = st.layer_origin[lid].copy()
        ll = st.layer_lineage[lid] if st.layer_lineage is not None else None
        src_ll = ll.copy() if ll is not None else None

        st.layer_colors[lid][lifted_mask] = TRANSPARENT
        st.layer_parts[lid][lifted_mask] = PART_NONE
        st.layer_segments[lid][lifted_mask] = SEG_NONE
        st.layer_prov[lid][lifted_mask] = PROV_EMPTY
        st.layer_origin[lid][lifted_mask] = (-1, -1)

        if ll is not None:
            ll.op_id_grid[lifted_mask] = np.uint32(oid)
            ll.lineage_class[lifted_mask] = np.uint8(LINEAGE_EMPTY)
            ll.root_origin_xy[lifted_mask] = (-1, -1)
            ll.root_origin_part[lifted_mask] = -1
            ll.root_origin_layer[lifted_mask] = -1
            ll.hop_count[lifted_mask] = 0
            ll.revealed_by_op_id[lifted_mask] = 0

        # Stamp parent first, then children so child joints win cleanly on 1px overlap
        order_keys = sorted(per_part_writes.keys(), key=lambda k: (0 if k == (pidx if pidx is not None else PART_NONE) else 1, k))
        for wpidx in order_keys:
            dst_m, dst_src, _src_m = per_part_writes[wpidx]
            if not dst_m.any():
                continue
            dys, dxs = np.nonzero(dst_m)
            sxs = dst_src[dys, dxs, 0]
            sys = dst_src[dys, dxs, 1]
            st.layer_colors[lid][dys, dxs] = c_pre[sys, sxs]
            st.layer_parts[lid][dys, dxs] = p_pre[sys, sxs]
            st.layer_segments[lid][dys, dxs] = s_pre[sys, sxs]
            st.layer_prov[lid][dys, dxs] = PROV_DISPLACED
            ox_p = o_pre[sys, sxs, 0]
            oy_p = o_pre[sys, sxs, 1]
            valid_o = ox_p >= 0
            st.layer_origin[lid][dys, dxs, 0] = np.where(valid_o, ox_p, sxs)
            st.layer_origin[lid][dys, dxs, 1] = np.where(valid_o, oy_p, sys)
            if ll is not None and src_ll is not None:
                _stamp_warped_lineage(
                    ll,
                    src_ll,
                    np.zeros((h, w), dtype=bool),
                    dst_m,
                    dst_src,
                    oid=oid,
                    pidx=wpidx,
                    layer_idx=l_idx,
                    lineage_code=LINEAGE_LOCAL_DEFORM,
                    p_pre=p_pre,
                )

    for ap in affected_parts_all:
        if pidx is not None and ap in child_shifts and ap != part_name:
            cdx, cdy = child_shifts[ap]
            if ap in st.transforms:
                st.transforms[ap] = st.transforms[ap].translate(cdx, cdy)
            if ap in st.rotations:
                st.rotations[ap] = st.rotations[ap].translate(cdx, cdy)
            st.rigid[ap] = evaluate_m2_rigid_for_part(
                ap,
                v_src=ap,
                rigid_pre=st.rigid,
                direct_non_bijective=False,
                transforms=st.transforms,
                sigma=st.sigma,
                s_canvas=st.s_canvas,
                layer_parts=st.layer_parts,
                layer_segs=st.layer_segments,
                lspec=lspec,
            )
        else:
            st.rigid[ap] = False
            _mark_m2_rot_dirty(st, lspec, anat, ap)
    return oid, affected_parts_all


def _apply_part_warp_m1_or_flat(
    c_arr: np.ndarray,
    p_arr: Optional[np.ndarray],
    prov_arr: Optional[np.ndarray],
    orig_arr: Optional[np.ndarray],
    lin: Optional[PixelLineageLayer],
    palette: Sequence[Tuple[int, int, int]],
    part_name: Optional[str],
    pidx: Optional[int],
    mat: np.ndarray,
    inv_mat: np.ndarray,
    anchor_xy: Tuple[float, float],
    *,
    over: bool,
    child_shifts: Dict[str, Tuple[int, int]],
    anat: Optional[AnatomySpec],
    op_table: Optional[BuildOpTable],
    frame_id: str,
    source_file: str,
    lineno: int,
    op_kind: str,
    canonical_cmd: str,
) -> Tuple[int, Set[str]]:
    h, w = c_arr.shape
    lifted_mask = np.zeros((h, w), dtype=bool)
    if p_arr is not None and pidx is not None:
        lifted_mask |= (p_arr == pidx) & (c_arr >= 0)
    else:
        lifted_mask |= c_arr >= 0
    if anat is not None and p_arr is not None:
        for ch_name in child_shifts:
            lifted_mask |= (p_arr == anat.part_to_idx[ch_name]) & (c_arr >= 0)
    touched_parts: Set[str] = _touched_part_names(lifted_mask, p_arr, anat)
    if part_name:
        touched_parts.add(part_name)
    touched_parts.update(child_shifts.keys())

    if not lifted_mask.any():
        if op_table is not None:
            oid_0 = op_table.record(
                frame_id=frame_id, source_file=source_file, line_no=lineno,
                op_kind=op_kind, canonical_cmd=canonical_cmd, part=part_name, affected_px=0,
            )
            return oid_0, set()
        return 0, set()

    non_lifted_occ = (c_arr >= 0) & (~lifted_mask)
    main_mask = ((p_arr == pidx) & (c_arr >= 0)) if (p_arr is not None and pidx is not None) else (c_arr >= 0)
    per_writes: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}
    total_written = 0

    if main_mask.any():
        hit, sx_pick, sy_pick, dx0, dy0 = _affine_warp_mask(c_arr, main_mask, palette, mat, inv_mat, anchor_xy)
        dst_m = np.zeros((h, w), dtype=bool)
        dst_src = np.full((h, w, 2), -1, dtype=np.int32)
        if hit.any():
            bys, bxs = np.nonzero(hit)
            dys, dxs = bys + dy0, bxs + dx0
            if non_lifted_occ[dys, dxs].any():
                if not over:
                    bad_i = int(np.nonzero(non_lifted_occ[dys, dxs])[0][0])
                    raise _perr(
                        lineno,
                        f"{op_kind} collides at ({int(dxs[bad_i])},{int(dys[bad_i])}); pass --over",
                        code="move-part-collision",
                    )
                overwritten = np.zeros((h, w), dtype=bool)
                overwritten[dys, dxs] = non_lifted_occ[dys, dxs]
                touched_parts.update(_touched_part_names(overwritten, p_arr, anat))
            dst_m[dys, dxs] = True
            dst_src[dys, dxs, 0] = sx_pick[bys, bxs]
            dst_src[dys, dxs, 1] = sy_pick[bys, bxs]
            total_written += int(len(dys))
        per_writes[pidx if pidx is not None else PART_NONE] = (dst_m, dst_src)

    if anat is not None and p_arr is not None:
        for ch_name, (cdx, cdy) in child_shifts.items():
            ch_idx = anat.part_to_idx[ch_name]
            ch_m = (p_arr == ch_idx) & (c_arr >= 0)
            if not ch_m.any():
                continue
            ys_c, xs_c = np.nonzero(ch_m)
            nys_c, nxs_c = ys_c + cdy, xs_c + cdx
            in_b = (nys_c >= 0) & (nys_c < h) & (nxs_c >= 0) & (nxs_c < w)
            dst_m = np.zeros((h, w), dtype=bool)
            dst_src = np.full((h, w, 2), -1, dtype=np.int32)
            if in_b.any():
                vy, vx = nys_c[in_b], nxs_c[in_b]
                if non_lifted_occ[vy, vx].any():
                    if not over:
                        bad_i = int(np.nonzero(non_lifted_occ[vy, vx])[0][0])
                        raise _perr(
                            lineno,
                            f"{op_kind} child {ch_name!r} collides at ({int(vx[bad_i])},{int(vy[bad_i])}); pass --over",
                            code="move-part-collision",
                        )
                    overwritten_c = np.zeros((h, w), dtype=bool)
                    overwritten_c[vy, vx] = non_lifted_occ[vy, vx]
                    touched_parts.update(_touched_part_names(overwritten_c, p_arr, anat))
                dst_m[vy, vx] = True
                dst_src[vy, vx, 0] = xs_c[in_b]
                dst_src[vy, vx, 1] = ys_c[in_b]
                total_written += int(len(vy))
            per_writes[ch_idx] = (dst_m, dst_src)

    oid = 0
    if op_table is not None:
        oid = op_table.record(
            frame_id=frame_id, source_file=source_file, line_no=lineno,
            op_kind=op_kind, canonical_cmd=canonical_cmd, part=part_name, affected_px=total_written,
        )

    c_pre = c_arr.copy()
    p_pre = p_arr.copy() if p_arr is not None else None
    o_pre = orig_arr.copy() if orig_arr is not None else None
    src_lin = lin.copy() if lin is not None else None

    c_arr[lifted_mask] = TRANSPARENT
    if p_arr is not None:
        p_arr[lifted_mask] = PART_NONE
    if prov_arr is not None:
        prov_arr[lifted_mask] = PROV_EMPTY
    if orig_arr is not None:
        orig_arr[lifted_mask] = (-1, -1)
    if lin is not None:
        lin.op_id_grid[lifted_mask] = np.uint32(oid)
        lin.lineage_class[lifted_mask] = np.uint8(LINEAGE_EMPTY)
        lin.root_origin_xy[lifted_mask] = (-1, -1)
        lin.root_origin_part[lifted_mask] = -1
        lin.root_origin_layer[lifted_mask] = -1
        lin.hop_count[lifted_mask] = 0
        lin.revealed_by_op_id[lifted_mask] = 0

    order_keys = sorted(per_writes.keys(), key=lambda k: (0 if k == (pidx if pidx is not None else PART_NONE) else 1, k))
    for wpidx in order_keys:
        dst_m, dst_src = per_writes[wpidx]
        if not dst_m.any():
            continue
        dys, dxs = np.nonzero(dst_m)
        sxs = dst_src[dys, dxs, 0]
        sys = dst_src[dys, dxs, 1]
        c_arr[dys, dxs] = c_pre[sys, sxs]
        if p_arr is not None and p_pre is not None:
            p_arr[dys, dxs] = p_pre[sys, sxs]
        if prov_arr is not None:
            prov_arr[dys, dxs] = PROV_DISPLACED
        if orig_arr is not None and o_pre is not None:
            ox_p = o_pre[sys, sxs, 0]
            oy_p = o_pre[sys, sxs, 1]
            valid_o = ox_p >= 0
            orig_arr[dys, dxs, 0] = np.where(valid_o, ox_p, sxs)
            orig_arr[dys, dxs, 1] = np.where(valid_o, oy_p, sys)
        if lin is not None and src_lin is not None:
            _stamp_warped_lineage(
                lin, src_lin, np.zeros((h, w), dtype=bool), dst_m, dst_src,
                oid=oid, pidx=wpidx, layer_idx=-1, lineage_code=LINEAGE_LOCAL_DEFORM, p_pre=p_pre,
            )
    return oid, touched_parts


def _bresenham_pts(x0: int, y0: int, x1: int, y1: int) -> List[Tuple[int, int]]:
    pts: List[Tuple[int, int]] = []
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    cx, cy = x0, y0
    while True:
        pts.append((cx, cy))
        if cx == x1 and cy == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            cx += sx
        if e2 < dx:
            err += dx
            cy += sy
    return pts


def _rasterize_sculpt_ribbon(
    w: int,
    h: int,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    w0: float,
    w1: float,
    c0: int,
    c1: Optional[int],
) -> np.ndarray:
    """Rasterize a pixel-snapped tapered quadratic Bezier ribbon with optional outer rim `c1`."""
    out = np.full((h, w), TRANSPARENT, dtype=np.int16)
    mask = np.zeros((h, w), dtype=bool)
    spine_mask = np.zeros((h, w), dtype=bool)
    est_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1]) + math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    steps = max(48, int(math.ceil(max(est_len, 1.0) * 6.0)))
    prev_sp: Optional[Tuple[int, int]] = None

    for i in range(steps + 1):
        t = i / float(steps)
        mt = 1.0 - t
        bx = mt * mt * p0[0] + 2.0 * mt * t * p1[0] + t * t * p2[0]
        by = mt * mt * p0[1] + 2.0 * mt * t * p1[1] + t * t * p2[1]
        wt = (1.0 - t) * w0 + t * w1
        spx, spy = _r_half_away(bx), _r_half_away(by)
        if wt > 0.05:
            if prev_sp is not None and max(abs(spx - prev_sp[0]), abs(spy - prev_sp[1])) > 1:
                for lx, ly in _bresenham_pts(prev_sp[0], prev_sp[1], spx, spy):
                    if 0 <= lx < w and 0 <= ly < h:
                        mask[ly, lx] = True
                        spine_mask[ly, lx] = True
            elif 0 <= spx < w and 0 <= spy < h:
                mask[spy, spx] = True
                spine_mask[spy, spx] = True
        prev_sp = (spx, spy)

        rad = max(0.0, 0.5 * (wt - 0.8))
        if rad > 1e-6:
            ir = int(math.ceil(rad + 0.5))
            r2 = rad * rad
            for oy in range(-ir, ir + 1):
                py = _r_half_away(by + oy)
                if not (0 <= py < h):
                    continue
                for ox in range(-ir, ir + 1):
                    px = _r_half_away(bx + ox)
                    if not (0 <= px < w):
                        continue
                    if (px - bx) ** 2 + (py - by) ** 2 <= r2:
                        mask[py, px] = True

    if not mask.any():
        return out
    out[mask] = np.int16(c0)
    if c1 is not None:
        pad = np.pad(mask, 1, mode="constant", constant_values=False)
        interior_4 = pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
        rim = mask & (~interior_4)
        # Keep 1px thin tip segments as core color C0 when no interior core exists locally
        pad_int = np.pad(interior_4, 1, mode="constant", constant_values=False)
        near_core = (
            pad_int[:-2, 1:-1]
            | pad_int[2:, 1:-1]
            | pad_int[1:-1, :-2]
            | pad_int[1:-1, 2:]
        )
        edge_rim = rim & (~(spine_mask & (~near_core)))
        out[edge_rim] = np.int16(c1)
    return out


def _apply_sculpt_contour_arrays(
    c_arr: np.ndarray,
    src_mask: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    push_xy: Tuple[float, float],
    radius: float,
    center_xy: Tuple[float, float],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, int, int]:
    """Localized cosine-falloff silhouette push returning `(hit, sx_pick, sy_pick, dx0, dy0)`."""
    h, w = c_arr.shape
    if not src_mask.any():
        return np.zeros((0, 0), dtype=bool), np.zeros((0, 0), dtype=np.int64), np.zeros((0, 0), dtype=np.int64), 0, 0
    pdx, pdy = float(push_xy[0]), float(push_xy[1])
    cx, cy = float(center_xy[0]), float(center_xy[1])
    r = float(radius)

    sy_m, sx_m = np.nonzero(src_mask)
    d_m = np.hypot(sx_m.astype(np.float64) - cx, sy_m.astype(np.float64) - cy)
    w_m = np.where(d_m < r, 0.5 * (1.0 + np.cos(math.pi * np.clip(d_m / r, 0.0, 1.0))), 0.0)
    fx_m = sx_m.astype(np.float64) + w_m * pdx
    fy_m = sy_m.astype(np.float64) + w_m * pdy

    dx0 = max(0, int(math.floor(float(fx_m.min()))) - 1)
    dx1 = min(w - 1, int(math.ceil(float(fx_m.max()))) + 1)
    dy0 = max(0, int(math.floor(float(fy_m.min()))) - 1)
    dy1 = min(h - 1, int(math.ceil(float(fy_m.max()))) + 1)
    if dx1 < dx0 or dy1 < dy0:
        return np.zeros((0, 0), dtype=bool), np.zeros((0, 0), dtype=np.int64), np.zeros((0, 0), dtype=np.int64), 0, 0

    gy, gx = np.mgrid[dy0 : dy1 + 1, dx0 : dx1 + 1]
    bh, bw = gy.shape
    est_x = gx.astype(np.float64)
    est_y = gy.astype(np.float64)
    for _ in range(4):
        d_est = np.hypot(est_x - cx, est_y - cy)
        w_est = np.where(d_est < r, 0.5 * (1.0 + np.cos(math.pi * np.clip(d_est / r, 0.0, 1.0))), 0.0)
        est_x = gx.astype(np.float64) - w_est * pdx
        est_y = gy.astype(np.float64) - w_est * pdy

    sx_nn = np.floor(est_x + 0.5 + 1e-9).astype(np.int64)
    sy_nn = np.floor(est_y + 0.5 + 1e-9).astype(np.int64)
    valid = (sx_nn >= 0) & (sx_nn < w) & (sy_nn >= 0) & (sy_nn < h)
    hit = np.zeros((bh, bw), dtype=bool)
    hit[valid] = src_mask[sy_nn[valid], sx_nn[valid]]
    sx_pick = np.where(hit, sx_nn, -1)
    sy_pick = np.where(hit, sy_nn, -1)

    pal_lum = _palette_luminance(palette)
    src_lum_full = _colors_luminance(c_arr, pal_lum)
    _apply_forward_dark_outline_priority(
        hit,
        sx_pick,
        sy_pick,
        dx0=dx0,
        dy0=dy0,
        fx_m=fx_m,
        fy_m=fy_m,
        sx_m=sx_m,
        sy_m=sy_m,
        lum_m=src_lum_full[sy_m, sx_m],
        src_lum_full=src_lum_full,
    )
    return hit, sx_pick, sy_pick, dx0, dy0


def _relight_region(
    c_arr: np.ndarray,
    part_mask: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    *,
    strength: float,
    light_vec: Tuple[float, float, float],
    ramp: List[int],
    normals: Optional[np.ndarray],
) -> np.ndarray:
    """Shift pixels of `c_arr` inside `part_mask & isin(ramp)` along `ramp` conserving every ramp bucket."""
    if len(ramp) < 2 or strength <= 0.0 or not part_mask.any():
        return c_arr.copy()

    h, w = c_arr.shape
    pm = part_mask & (c_arr >= 0)
    ramp_mask = pm & np.isin(c_arr, ramp)
    if not ramp_mask.any():
        return c_arr.copy()

    ys, xs = np.nonzero(pm)
    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())
    sub_pm = pm[y0 : y1 + 1, x0 : x1 + 1]

    pal_lum = _palette_luminance(palette)
    sub_lum = _colors_luminance(c_arr[y0 : y1 + 1, x0 : x1 + 1], pal_lum)
    fb_nx, fb_ny, fb_nz = _synthesize_part_dome_normals(sub_pm, sub_lum, micro_strength=0.15)

    if normals is not None:
        sub_n = np.asarray(normals[y0 : y1 + 1, x0 : x1 + 1], dtype=np.float32)
        n_mag = np.linalg.norm(sub_n, axis=-1)
        use_bp = (n_mag > 0.1) & sub_pm
        nx = np.where(use_bp, sub_n[..., 0], fb_nx)
        ny = np.where(use_bp, sub_n[..., 1], fb_ny)
        nz = np.where(use_bp, sub_n[..., 2], fb_nz)
    else:
        nx, ny, nz = fb_nx, fb_ny, fb_nz

    lx, ly, lz = light_vec
    ndotl = nx * lx + ny * ly + nz * lz

    # 3x3 intra-part mean filter produces coherent cluster shifts instead of 1px noise
    bh, bw = sub_pm.shape
    nd_sum = np.zeros((bh, bw), dtype=np.float64)
    nd_cnt = np.zeros((bh, bw), dtype=np.float64)
    nd_p = np.pad(np.where(sub_pm, ndotl, 0.0), 1, mode="constant", constant_values=0.0)
    pm_p = np.pad(sub_pm.astype(np.float64), 1, mode="constant", constant_values=0.0)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            nd_sum += nd_p[1 + dy : 1 + dy + bh, 1 + dx : 1 + dx + bw]
            nd_cnt += pm_p[1 + dy : 1 + dy + bh, 1 + dx : 1 + dx + bw]
    nd_smooth = np.where(nd_cnt > 0.0, nd_sum / np.maximum(1.0, nd_cnt), ndotl)

    sub_rm = ramp_mask[y0 : y1 + 1, x0 : x1 + 1]
    vals = nd_smooth[sub_rm]
    nd_mid = float(np.median(vals))
    scale = max(0.12, float(np.max(np.abs(vals - nd_mid))))
    u_rel = np.clip((nd_smooth - nd_mid) / scale, -1.0, 1.0)

    ramp_pos = {c_i: idx for idx, c_i in enumerate(ramp)}
    max_step = max(1, len(ramp) - 1)
    out = c_arr.copy()
    rys, rxs = np.nonzero(sub_rm)
    orig_buckets: Dict[int, List[Tuple[int, int, float]]] = {}

    for sy, sx in zip(rys.tolist(), rxs.tolist()):
        gy_i, gx_i = y0 + sy, x0 + sx
        c_old = int(c_arr[gy_i, gx_i])
        idx_old = ramp_pos[c_old]
        u_val = float(u_rel[sy, sx])
        orig_buckets.setdefault(c_old, []).append((gx_i, gy_i, u_val))
        shift_f = strength * u_val * float(max_step)
        step_i = _r_half_away(shift_f)
        idx_new = max(0, min(len(ramp) - 1, idx_old + step_i))
        out[gy_i, gx_i] = np.int16(ramp[idx_new])

    # NB2 material-color-conservation guard: never wipe out an existing ramp bucket to 0px
    for c_orig, entries in orig_buckets.items():
        if int((out[ramp_mask] == c_orig).sum()) > 0:
            continue
        keep_n = max(1, min(len(entries), len(entries) // 10))
        entries_sorted = sorted(entries, key=lambda item: (abs(item[2]), item[1], item[0]))
        for gx_i, gy_i, _ in entries_sorted[:keep_n]:
            out[gy_i, gx_i] = np.int16(c_orig)

    return out


def _clean_craft_arrays(
    c_arr: np.ndarray,
    p_arr: Optional[np.ndarray],
    target_mask: np.ndarray,
    *,
    clean_orphans: bool,
    clean_jaggies: bool,
    exempt_1px: Set[Tuple[int, int]],
    lin: Optional[PixelLineageLayer],
) -> Tuple[np.ndarray, List[Tuple[int, int, int]]]:
    """Clean stray 1px orphans & jaggies while strictly protecting `exempt_1px` & thin `width <= 2` endpoints."""
    h, w = c_arr.shape
    out = c_arr.copy()
    writes: List[Tuple[int, int, int]] = []

    def _is_protected(px: int, py: int) -> bool:
        if (px, py) in exempt_1px:
            return True
        if lin is not None:
            rx, ry = int(lin.root_origin_xy[py, px, 0]), int(lin.root_origin_xy[py, px, 1])
            if (rx, ry) in exempt_1px:
                return True
        return False

    def _same_part(x1: int, y1: int, pidx_ref: int) -> bool:
        if not (0 <= x1 < w and 0 <= y1 < h) or int(out[y1, x1]) < 0:
            return False
        if p_arr is None:
            return True
        return int(p_arr[y1, x1]) == pidx_ref

    def _touches_other_part(px: int, py: int, pidx_ref: int) -> bool:
        if p_arr is None:
            return False
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                nx, ny = px + dx, py + dy
                if 0 <= nx < w and 0 <= ny < h and int(out[ny, nx]) >= 0:
                    if int(p_arr[ny, nx]) != pidx_ref:
                        return True
        return False

    ys, xs = np.nonzero(target_mask & (out >= 0))
    coords = sorted([(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())], key=lambda t: (t[1], t[0]))

    if clean_orphans:
        for px, py in coords:
            if int(out[py, px]) < 0 or _is_protected(px, py):
                continue
            c_cur = int(out[py, px])
            pidx_ref = int(p_arr[py, px]) if p_arr is not None else -1
            same_part_nbrs: List[int] = []
            same_col_8 = 0
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx, ny = px + dx, py + dy
                    if 0 <= nx < w and 0 <= ny < h and int(out[ny, nx]) >= 0:
                        if int(out[ny, nx]) == c_cur:
                            same_col_8 += 1
                        if _same_part(nx, ny, pidx_ref):
                            same_part_nbrs.append(int(out[ny, nx]))
            if not same_part_nbrs and not _touches_other_part(px, py, pidx_ref):
                out[py, px] = TRANSPARENT
                writes.append((px, py, TRANSPARENT))
            elif same_col_8 == 0 and len(same_part_nbrs) >= 5:
                maj_col = Counter(same_part_nbrs).most_common(1)[0][0]
                if maj_col != c_cur:
                    out[py, px] = np.int16(maj_col)
                    writes.append((px, py, maj_col))

    if clean_jaggies:
        for px, py in coords:
            if int(out[py, px]) < 0 or _is_protected(px, py):
                continue
            c_cur = int(out[py, px])
            pidx_ref = int(p_arr[py, px]) if p_arr is not None else -1
            nbrs4 = [(0, -1), (0, 1), (-1, 0), (1, 0)]
            sp4 = [(dx, dy) for dx, dy in nbrs4 if _same_part(px + dx, py + dy, pidx_ref)]
            sp8_cnt = sum(
                1
                for dy in (-1, 0, 1)
                for dx in (-1, 0, 1)
                if (dx != 0 or dy != 0) and _same_part(px + dx, py + dy, pidx_ref)
            )

            # 1. Silhouette 1px pimple/pinch protruding off a wide (>=3px) straight wall
            if len(sp4) == 1 and sp8_cnt <= 3 and not _touches_other_part(px, py, pidx_ref):
                ndx, ndy = sp4[0]
                nx, ny = px + ndx, py + ndy
                # Perpendicular flanking pixels on both sides of neighbor (nx, ny) must be same-part opaque
                flank1 = _same_part(nx - ndy, ny + ndx, pidx_ref)
                flank2 = _same_part(nx + ndy, ny - ndx, pidx_ref)
                behind_thick = _same_part(nx + ndx, ny + ndy, pidx_ref)
                if flank1 and flank2 and behind_thick:
                    out[py, px] = TRANSPARENT
                    writes.append((px, py, TRANSPARENT))
                    continue

            # 2. Interior 1px color spur/pinch surrounded on >=3 orthogonal sides by another color
            same_col_8 = sum(
                1
                for dy in (-1, 0, 1)
                for dx in (-1, 0, 1)
                if (dx != 0 or dy != 0)
                and 0 <= px + dx < w
                and 0 <= py + dy < h
                and int(out[py + dy, px + dx]) == c_cur
            )
            if same_col_8 <= 1 and len(sp4) >= 3:
                other_cols4 = [
                    int(out[py + dy, px + dx])
                    for dx, dy in sp4
                    if int(out[py + dy, px + dx]) != c_cur
                ]
                if len(other_cols4) >= 3:
                    top_col, top_cnt = Counter(other_cols4).most_common(1)[0]
                    if top_cnt >= 3:
                        out[py, px] = np.int16(top_col)
                        writes.append((px, py, top_col))

    return out, writes


def apply_polish_patch(
    state_or_grid: Any,
    text: str,
    *,
    bp: Optional[MoldFrameBlueprint] = None,
    lspec: Optional[LayersSpec] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    op_table: Optional[BuildOpTable] = None,
    frame_id: str = "f0",
    source_file: str = "override_patch",
    f0_state: Optional[Any] = None,
    line_offset: int = 0,
    anat: Optional[AnatomySpec] = None,
    base_lineage: Optional[PixelLineageLayer] = None,
    by_id_m1: Optional[Dict[str, Any]] = None,
    m0_masks: Optional[Dict[str, np.ndarray]] = None,
    hidden_layers: Sequence[str] = (),
) -> Dict[str, Any]:
    """Execute mixed Pass-3 Polish DSL and standard patch commands with stateful cursor and provenance."""
    is_m2 = hasattr(state_or_grid, "layer_colors")
    is_m1 = (not is_m2) and hasattr(state_or_grid, "part_grid") and hasattr(state_or_grid, "grid")
    is_flat = isinstance(state_or_grid, Grid)

    if not (is_m2 or is_m1 or is_flat):
        raise PatchError(f"unsupported state type {type(state_or_grid).__name__!r} for apply_polish_patch")

    if is_m2:
        if lspec is None:
            raise PatchError("apply_polish_patch on M2FrameState requires lspec", code="invalid-spec-field")
        anat = lspec.anatomy_spec
        st = _clone_m2_state(state_or_grid, lspec, init_lineage=(op_table is not None))
        base_grid_ref = state_or_grid.grid
        palette = anat.master_grid.palette
        h, w = lspec.height, lspec.width
    elif is_m1:
        if anat is None:
            raise PatchError("apply_polish_patch on M1FrameState requires anat", code="invalid-spec-field")
        st = _clone_m1_state(state_or_grid, init_lineage=(op_table is not None))
        base_grid_ref = state_or_grid.grid
        palette = st.grid.palette
        h, w = st.height, st.width
    else:
        st = state_or_grid.copy()
        base_grid_ref = state_or_grid
        palette = st.palette
        h, w = st.height, st.width
        flat_lin: Optional[PixelLineageLayer] = None
        if op_table is not None:
            flat_lin = base_lineage.copy() if base_lineage is not None else PixelLineageLayer.init_master(st.data)
        elif base_lineage is not None:
            flat_lin = base_lineage.copy()

    n_pal = len(palette)
    hidden_set = set(hidden_layers)
    layer_idx_by_id = {ld.id: idx for idx, ld in enumerate(lspec.layers)} if lspec is not None else {}

    active_layer: Optional[str] = None
    active_own: Optional[str] = None
    active_reown = False
    active_allow_reserve = False

    commands = 0
    op_ids: List[int] = []
    affected_parts: Set[str] = set()
    composite_dirty = False
    normals_dirty = False

    def _validate_m2_seg(part_name: str, lid: str, allow_reserve: bool, lineno: int) -> Any:
        assert lspec is not None
        sdef = lspec.seg_by_part_layer.get((part_name, lid))
        if sdef is None:
            raise _perr(lineno, f"part {part_name!r} has no segment on layer {lid!r}", code="part-not-on-layer")
        canon_sid = sigma_seg_id(sdef.id, st.s_canvas, lspec)
        if lspec.segments[canon_sid].flip_reserve and not allow_reserve:
            raise _perr(
                lineno,
                f"segment {sdef.id!r} on layer {lid!r} is an inactive flip-reserve at s_canvas={st.s_canvas:+d}; pass --allow-reserve",
                code="inactive-flip-reserve-segment",
            )
        return sdef

    def _flush_standard_chunk(chunk_items: List[Tuple[int, str]]) -> None:
        nonlocal st, flat_lin, commands, composite_dirty, normals_dirty
        if not chunk_items:
            return
        cursor_lines: List[str] = []
        if is_m2 and active_layer is not None:
            cursor_lines.append(f"layer {active_layer}")
        if (is_m2 or is_m1) and active_own is not None:
            own_s = f"own {active_own}"
            if active_reown:
                own_s += " --reown"
            if active_allow_reserve:
                own_s += " --allow-reserve"
            cursor_lines.append(own_s)

        first_ln = chunk_items[0][0]
        last_ln = chunk_items[-1][0]
        if first_ln > len(cursor_lines):
            buf = [""] * last_ln
            for idx_c, cl in enumerate(cursor_lines):
                buf[idx_c] = cl
            for ln, raw_ln in chunk_items:
                buf[ln - 1] = raw_ln
            chunk_txt = "\n".join(buf)
            ln_shift = 0
        else:
            chunk_txt = "\n".join(cursor_lines + [raw_ln for _, raw_ln in chunk_items])
            ln_shift = first_ln - 1 - len(cursor_lines)

        pre_op_len = len(op_table.ops) if op_table is not None else 0
        try:
            if is_m2:
                assert lspec is not None
                pre_c = {lid: arr.copy() for lid, arr in st.layer_colors.items()}
                pre_p = {lid: arr.copy() for lid, arr in st.layer_parts.items()}
                pre_s = {lid: arr.copy() for lid, arr in st.layer_segments.items()}
                pre_prov = {lid: arr.copy() for lid, arr in st.layer_prov.items()}
                pre_orig = {lid: arr.copy() for lid, arr in st.layer_origin.items()}
                pre_oid = {lid: ll.op_id_grid.copy() for lid, ll in st.layer_lineage.items()} if st.layer_lineage else {}
                pre_hop = {lid: ll.hop_count.copy() for lid, ll in st.layer_lineage.items()} if st.layer_lineage else {}

                m2r = apply_m2_patch(
                    st, chunk_txt, lspec, frame_id,
                    op_table=op_table, source_file=source_file, f0_state=f0_state,
                )
                st = m2r.state
                commands += m2r.commands
                for ldef in lspec.layers:
                    lid = ldef.id
                    same_mask = (
                        (st.layer_colors[lid] == pre_c[lid])
                        & (st.layer_parts[lid] == pre_p[lid])
                        & (st.layer_segments[lid] == pre_s[lid])
                        & (st.layer_prov[lid] == PROV_BASE_STATIONARY)
                    )
                    if same_mask.any():
                        st.layer_prov[lid][same_mask] = pre_prov[lid][same_mask]
                        st.layer_origin[lid][same_mask] = pre_orig[lid][same_mask]
                    if st.layer_lineage is not None and lid in pre_oid:
                        ll_cur = st.layer_lineage[lid]
                        unwritten = ll_cur.op_id_grid == pre_oid[lid]
                        if unwritten.any():
                            ll_cur.hop_count[unwritten] = pre_hop[lid][unwritten]
                    if bool((st.layer_colors[lid] != pre_c[lid]).any()):
                        composite_dirty = True
                    if bool(((st.layer_colors[lid] >= 0) != (pre_c[lid] >= 0)).any()):
                        normals_dirty = True
            elif is_m1:
                assert anat is not None
                pre_c1 = st.grid.data.copy()
                pre_p1 = st.part_grid.copy()
                pre_prov1 = st.prov.copy()
                pre_orig1 = st.origin_coord.copy()
                pre_oid1 = st.lineage.op_id_grid.copy() if st.lineage is not None else None
                pre_hop1 = st.lineage.hop_count.copy() if st.lineage is not None else None

                m1_states = by_id_m1 if by_id_m1 is not None else {"master": st}
                m1r = apply_m1_patch(
                    st, chunk_txt, anat, m1_states, frame_id,
                    m0_masks=m0_masks, op_table=op_table, source_file=source_file,
                )
                st = m1r.state
                commands += m1r.commands
                same_m1 = (st.grid.data == pre_c1) & (st.part_grid == pre_p1) & (st.prov == 1)
                if same_m1.any():
                    st.prov[same_m1] = pre_prov1[same_m1]
                    st.origin_coord[same_m1] = pre_orig1[same_m1]
                if st.lineage is not None and pre_oid1 is not None and pre_hop1 is not None:
                    unw1 = st.lineage.op_id_grid == pre_oid1
                    if unw1.any():
                        st.lineage.hop_count[unw1] = pre_hop1[unw1]
            else:
                pre_oid_f = flat_lin.op_id_grid.copy() if flat_lin is not None else None
                pre_hop_f = flat_lin.hop_count.copy() if flat_lin is not None else None
                res_f = apply_patch(
                    st, chunk_txt,
                    base_lineage=flat_lin, op_table=op_table, frame_id=frame_id, source_file=source_file,
                )
                st = res_f.grid
                flat_lin = res_f.lineage
                commands += res_f.commands
                if flat_lin is not None and pre_oid_f is not None and pre_hop_f is not None:
                    unwf = flat_lin.op_id_grid == pre_oid_f
                    if unwf.any():
                        flat_lin.hop_count[unwf] = pre_hop_f[unwf]
        except PatchError as exc:
            if ln_shift != 0:
                msg = str(exc)
                m_ln = re.match(r"^line (\d+)\b(.*)$", msg, flags=re.DOTALL)
                if m_ln:
                    fixed_ln = int(m_ln.group(1)) + ln_shift
                    raise PatchError(f"line {fixed_ln}{m_ln.group(2)}", code=exc.code) from exc
            raise
        if op_table is not None:
            for rec in op_table.ops[pre_op_len:]:
                if ln_shift != 0:
                    rec.line_no = int(rec.line_no) + ln_shift
                op_ids.append(rec.op_id)

    def _run_ground_squash(toks: List[str], cmd_str: str, lineno: int) -> None:
        nonlocal composite_dirty, normals_dirty
        if len(toks) < 6:
            raise _perr(lineno, "ground_squash syntax: ground_squash PART factor S anchor_y Y [children] [--over]")
        part_tok = toks[1]
        pidx = _require_anatomy_part(part_tok, anat, lineno, allow_all=True)
        factor_val: Optional[float] = None
        anchor_y_val: Optional[float] = None
        do_children = False
        over = False
        idx = 2
        while idx < len(toks):
            tk = toks[idx]
            if tk == "factor" and idx + 1 < len(toks):
                if factor_val is not None:
                    raise _perr(lineno, "duplicate 'factor' on ground_squash")
                factor_val = _parse_float(toks[idx + 1], lineno, "factor")
                idx += 2
            elif tk == "anchor_y" and idx + 1 < len(toks):
                if anchor_y_val is not None:
                    raise _perr(lineno, "duplicate 'anchor_y' on ground_squash")
                anchor_y_val = _parse_float(toks[idx + 1], lineno, "anchor_y")
                idx += 2
            elif tk == "children":
                do_children = True
                idx += 1
            elif tk == "--over":
                over = True
                idx += 1
            else:
                raise _perr(lineno, f"unexpected token {tk!r} on ground_squash")
        if factor_val is None or anchor_y_val is None or factor_val <= 0.0:
            raise _perr(lineno, "ground_squash requires positive 'factor S' and 'anchor_y Y'")

        sx = 1.0 / factor_val
        sy = factor_val
        mat = np.array([[sx, 0.0], [0.0, sy]], dtype=np.float64)
        inv_mat = np.array([[sy, 0.0], [0.0, sx]], dtype=np.float64)

        if is_m2:
            assert lspec is not None and anat is not None
            part_masks_u: Dict[str, np.ndarray] = {}
            for pn, pdef in anat.parts.items():
                um = np.zeros((h, w), dtype=bool)
                for ldef in lspec.layers:
                    if ldef.id not in hidden_set:
                        um |= (st.layer_parts[ldef.id] == pdef.index) & (st.layer_colors[ldef.id] >= 0)
                part_masks_u[pn] = um
            root_mask = part_masks_u[part_tok] if pidx is not None else np.logical_or.reduce(list(part_masks_u.values()))
            if not root_mask.any():
                if op_table is not None:
                    op_ids.append(op_table.record(
                        frame_id=frame_id, source_file=source_file, line_no=lineno,
                        op_kind="polish:ground_squash", canonical_cmd=cmd_str, part=part_tok, affected_px=0,
                    ))
                return
            _, rxs = np.nonzero(root_mask)
            ax = 0.5 * float(int(rxs.min()) + int(rxs.max()))
            anchor_xy = (ax, anchor_y_val)
            ch_shifts = (
                _compute_descendant_shifts(part_tok, anat, part_masks_u, mat, anchor_xy, bp)
                if (do_children and pidx is not None)
                else {}
            )
            oid, touched_gs = _apply_part_warp_m2(
                st, lspec, (part_tok if pidx is not None else None), pidx,
                mat, inv_mat, anchor_xy, over=over, child_shifts=ch_shifts,
                op_table=op_table, frame_id=frame_id, source_file=source_file,
                lineno=lineno, op_kind="polish:ground_squash", canonical_cmd=cmd_str, hidden_layers=hidden_set,
            )
            if oid:
                op_ids.append(oid)
            affected_parts.update(touched_gs)
            composite_dirty = True
            normals_dirty = True
        elif is_m1:
            assert anat is not None
            part_masks_1 = {pn: (st.part_grid == pi) & (st.grid.data >= 0) for pn, pi in anat.part_to_idx.items()}
            root_mask = part_masks_1[part_tok] if pidx is not None else (st.grid.data >= 0)
            if root_mask.any():
                _, rxs = np.nonzero(root_mask)
                anchor_xy = (0.5 * float(int(rxs.min()) + int(rxs.max())), anchor_y_val)
                ch_shifts = (
                    _compute_descendant_shifts(part_tok, anat, part_masks_1, mat, anchor_xy, bp)
                    if (do_children and pidx is not None)
                    else {}
                )
                oid, touched_gs = _apply_part_warp_m1_or_flat(
                    st.grid.data, st.part_grid, st.prov, st.origin_coord, st.lineage, palette,
                    (part_tok if pidx is not None else None), pidx, mat, inv_mat, anchor_xy,
                    over=over, child_shifts=ch_shifts, anat=anat, op_table=op_table,
                    frame_id=frame_id, source_file=source_file, lineno=lineno,
                    op_kind="polish:ground_squash", canonical_cmd=cmd_str,
                )
                if oid:
                    op_ids.append(oid)
                for tp in touched_gs:
                    st.rigid[tp] = False
                    affected_parts.add(tp)
        else:
            root_mask = st.data >= 0
            if root_mask.any():
                _, rxs = np.nonzero(root_mask)
                anchor_xy = (0.5 * float(int(rxs.min()) + int(rxs.max())), anchor_y_val)
                oid, _ = _apply_part_warp_m1_or_flat(
                    st.data, None, None, None, flat_lin, palette,
                    None, None, mat, inv_mat, anchor_xy,
                    over=over, child_shifts={}, anat=None, op_table=op_table,
                    frame_id=frame_id, source_file=source_file, lineno=lineno,
                    op_kind="polish:ground_squash", canonical_cmd=cmd_str,
                )
                if oid:
                    op_ids.append(oid)

    def _run_exaggerate_part(toks: List[str], cmd_str: str, lineno: int) -> None:
        nonlocal composite_dirty, normals_dirty
        if len(toks) < 6:
            raise _perr(lineno, "exaggerate_part syntax: exaggerate_part PART toward @LANDMARK|DX,DY stretch S [--over]")
        part_tok = toks[1]
        pidx = _require_anatomy_part(part_tok, anat, lineno, allow_all=True)
        toward_tok: Optional[str] = None
        stretch_val: Optional[float] = None
        over = False
        idx = 2
        while idx < len(toks):
            tk = toks[idx]
            if tk == "toward" and idx + 1 < len(toks):
                if toward_tok is not None:
                    raise _perr(lineno, "duplicate 'toward' on exaggerate_part")
                toward_tok = toks[idx + 1]
                idx += 2
            elif tk == "stretch" and idx + 1 < len(toks):
                if stretch_val is not None:
                    raise _perr(lineno, "duplicate 'stretch' on exaggerate_part")
                stretch_val = _parse_float(toks[idx + 1], lineno, "stretch")
                idx += 2
            elif tk == "--over":
                over = True
                idx += 1
            else:
                raise _perr(lineno, f"unexpected token {tk!r} on exaggerate_part")
        if toward_tok is None or stretch_val is None or stretch_val <= 0.0:
            raise _perr(lineno, "exaggerate_part requires 'toward ...' and positive 'stretch S'")

        # Collect current mask of target part
        if is_m2:
            assert lspec is not None and anat is not None
            part_mask = np.zeros((h, w), dtype=bool)
            for ldef in lspec.layers:
                if ldef.id not in hidden_set:
                    part_mask |= ((st.layer_parts[ldef.id] == pidx) if pidx is not None else (st.layer_colors[ldef.id] >= 0)) & (st.layer_colors[ldef.id] >= 0)
        elif is_m1:
            part_mask = ((st.part_grid == pidx) if pidx is not None else (st.grid.data >= 0)) & (st.grid.data >= 0)
        else:
            part_mask = st.data >= 0

        # Resolve anchor socket/centroid
        anchor_xy: Optional[Tuple[float, float]] = None
        if bp is not None and pidx is not None:
            xf = bp.part_transforms.get(part_tok)
            if xf is None:
                for cand in bp.part_transforms.values():
                    if cand.get("part") == part_tok:
                        xf = cand
                        break
            if xf is not None:
                piv = xf.get("socket_xy") or xf.get("pivot_xy")
                if piv is not None:
                    anchor_xy = (float(piv[0]), float(piv[1]))
        if anchor_xy is None and anat is not None and pidx is not None and anat.parts[part_tok].parent:
            par_name = anat.parts[part_tok].parent
            if par_name is not None and par_name in anat.part_to_idx:
                par_idx = anat.part_to_idx[par_name]
                if is_m2 and lspec is not None:
                    par_m = np.zeros((h, w), dtype=bool)
                    for ldef in lspec.layers:
                        if ldef.id not in hidden_set:
                            par_m |= (st.layer_parts[ldef.id] == par_idx) & (st.layer_colors[ldef.id] >= 0)
                else:
                    par_m = (st.part_grid == par_idx) & (st.grid.data >= 0)
                if par_m.any() and part_mask.any():
                    anchor_xy = _find_joint_contact_anchor(par_m, part_mask)
        if anchor_xy is None:
            if part_mask.any():
                pys, pxs = np.nonzero(part_mask)
                anchor_xy = (float(pxs.mean()), float(pys.mean()))
            else:
                anchor_xy = (0.5 * w, 0.5 * h)

        if toward_tok.startswith("@"):
            tx, ty = _resolve_landmark(toward_tok, bp, lineno)
            vx, vy = tx - anchor_xy[0], ty - anchor_xy[1]
            if math.hypot(vx, vy) <= 1e-6 and part_mask.any():
                pys, pxs = np.nonzero(part_mask)
                vx, vy = tx - float(pxs.mean()), ty - float(pys.mean())
            if math.hypot(vx, vy) <= 1e-6:
                vx, vy = 1.0, 0.0
        else:
            vx, vy = _parse_pair_floats(toward_tok, lineno, "toward vector")
            if math.hypot(vx, vy) <= 1e-9:
                raise _perr(lineno, "exaggerate_part direction vector cannot be zero")

        theta_deg = math.degrees(math.atan2(vy, vx))
        mat = _squash_matrix_2x2(theta_deg, stretch_val)
        inv_mat = _squash_matrix_2x2(theta_deg, 1.0 / stretch_val)

        if is_m2:
            assert lspec is not None
            oid, touched_ex = _apply_part_warp_m2(
                st, lspec, (part_tok if pidx is not None else None), pidx,
                mat, inv_mat, anchor_xy, over=over, child_shifts={},
                op_table=op_table, frame_id=frame_id, source_file=source_file,
                lineno=lineno, op_kind="polish:exaggerate_part", canonical_cmd=cmd_str, hidden_layers=hidden_set,
            )
            if oid:
                op_ids.append(oid)
            affected_parts.update(touched_ex)
            composite_dirty = True
            normals_dirty = True
        elif is_m1:
            oid, touched_ex = _apply_part_warp_m1_or_flat(
                st.grid.data, st.part_grid, st.prov, st.origin_coord, st.lineage, palette,
                (part_tok if pidx is not None else None), pidx, mat, inv_mat, anchor_xy,
                over=over, child_shifts={}, anat=anat, op_table=op_table,
                frame_id=frame_id, source_file=source_file, lineno=lineno,
                op_kind="polish:exaggerate_part", canonical_cmd=cmd_str,
            )
            if oid:
                op_ids.append(oid)
            for tp in touched_ex:
                st.rigid[tp] = False
                affected_parts.add(tp)
        else:
            oid, _ = _apply_part_warp_m1_or_flat(
                st.data, None, None, None, flat_lin, palette,
                None, None, mat, inv_mat, anchor_xy,
                over=over, child_shifts={}, anat=None, op_table=op_table,
                frame_id=frame_id, source_file=source_file, lineno=lineno,
                op_kind="polish:exaggerate_part", canonical_cmd=cmd_str,
            )
            if oid:
                op_ids.append(oid)

    def _run_limb_smear(toks: List[str], cmd_str: str, lineno: int) -> None:
        nonlocal composite_dirty, normals_dirty
        if len(toks) < 4:
            raise _perr(lineno, "limb_smear syntax: limb_smear PART style serrated|streaked|solid [edge C] [colors C0,...] [--over]")
        part_tok = toks[1]
        pidx = _require_anatomy_part(part_tok, anat, lineno, allow_all=False)
        assert pidx is not None and anat is not None
        style_val: Optional[str] = None
        edge_col: Optional[int] = None
        explicit_cols: Optional[List[int]] = None
        over = False
        idx = 2
        while idx < len(toks):
            tk = toks[idx]
            if tk == "style" and idx + 1 < len(toks):
                if style_val is not None:
                    raise _perr(lineno, "duplicate 'style' on limb_smear")
                style_val = toks[idx + 1]
                idx += 2
            elif tk == "edge" and idx + 1 < len(toks):
                if edge_col is not None:
                    raise _perr(lineno, "duplicate 'edge' on limb_smear")
                edge_col = _parse_color_char(toks[idx + 1], n_pal, lineno)
                idx += 2
            elif tk == "colors" and idx + 1 < len(toks):
                if explicit_cols is not None:
                    raise _perr(lineno, "duplicate 'colors' on limb_smear")
                explicit_cols = _parse_color_list(toks[idx + 1], n_pal, lineno)
                idx += 2
            elif tk == "--over":
                over = True
                idx += 1
            else:
                raise _perr(lineno, f"unexpected token {tk!r} on limb_smear")
        if style_val not in ("serrated", "streaked", "solid"):
            raise _perr(lineno, f"limb_smear style must be serrated|streaked|solid, got {style_val!r}")
        if bp is None:
            raise _perr(lineno, "limb_smear requires a MoldFrameBlueprint (mold.json)")

        smear_mask = bp.smear_masks.get(part_tok)
        if smear_mask is None or not np.any(smear_mask):
            if op_table is not None:
                op_ids.append(op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="polish:limb_smear", canonical_cmd=cmd_str,
                    layer=active_layer, part=part_tok, affected_px=0,
                ))
            return

        # Resolve target layer (M2) and current part mask
        target_lid: Optional[str] = None
        target_seg: Any = None
        if is_m2:
            assert lspec is not None
            if active_layer is not None and (part_tok, active_layer) in lspec.seg_by_part_layer:
                target_lid = active_layer
            else:
                for ldef in lspec.vis_layers_desc:
                    if ((st.layer_parts[ldef.id] == pidx) & (st.layer_colors[ldef.id] >= 0)).any():
                        target_lid = ldef.id
                        break
                if target_lid is None:
                    for sdef in lspec.segments.values():
                        if sdef.part == part_tok and not sdef.flip_reserve:
                            target_lid = sdef.layer
                            break
            if target_lid is None:
                raise _perr(lineno, f"part {part_tok!r} has no target layer in layers.json", code="part-not-on-layer")
            if target_lid in hidden_set:
                return
            target_seg = _validate_m2_seg(part_tok, target_lid, active_allow_reserve, lineno)
            c_target = st.layer_colors[target_lid]
            p_target = st.layer_parts[target_lid]
            ll_target = st.layer_lineage[target_lid] if st.layer_lineage is not None else None
            l_idx = layer_idx_by_id[target_lid]
        else:
            c_target = st.grid.data
            p_target = st.part_grid
            ll_target = st.lineage
            l_idx = -1

        part_mask = (p_target == pidx) & (c_target >= 0)
        if explicit_cols is not None:
            ramp = list(explicit_cols)
        else:
            ramp = _infer_part_ramp(c_target, part_mask, palette, visual_plan=visual_plan, part_name=part_tok)
            if not ramp:
                ramp = [0]
        pal_lum = _palette_luminance(palette)
        ramp_sorted = sorted(ramp, key=lambda idx_c: (-float(pal_lum[idx_c]), idx_c))  # brightest first -> index 0

        # Velocity vector for trailing/leading alignment
        vx, vy = bp.part_velocities_2d.get(part_tok, (0.0, 0.0))
        if math.hypot(vx, vy) < 1e-4 and part_mask.any():
            pys, pxs = np.nonzero(part_mask)
            sys_m, sxs_m = np.nonzero(smear_mask)
            vx = float(pxs.mean()) - float(sxs_m.mean())
            vy = float(pys.mean()) - float(sys_m.mean())
        vlen = math.hypot(vx, vy)
        ux, uy = (vx / vlen, vy / vlen) if vlen > 1e-6 else (1.0, 0.0)

        sm_m = np.asarray(smear_mask, dtype=bool)
        sys_m, sxs_m = np.nonzero(sm_m)
        proj = sxs_m.astype(np.float64) * ux + sys_m.astype(np.float64) * uy
        perp = sxs_m.astype(np.float64) * (-uy) + sys_m.astype(np.float64) * ux
        p_min, p_max = float(proj.min()), float(proj.max())
        p_span = max(1e-6, p_max - p_min)
        t_vel_grid = np.zeros((h, w), dtype=np.float64)
        perp_grid = np.zeros((h, w), dtype=np.float64)
        t_vel_grid[sys_m, sxs_m] = (proj - p_min) / p_span
        perp_grid[sys_m, sxs_m] = perp - float(perp.min())

        trail = sm_m & (~part_mask)
        if style_val == "solid":
            keep_trail = trail.copy()
        elif style_val == "serrated":
            phase = (perp_grid * 0.45) % 1.0
            tooth = 1.0 - np.abs(2.0 * phase - 1.0)
            keep_trail = trail & ((t_vel_grid >= 0.28 * tooth) | (t_vel_grid >= 0.40))
        else:  # streaked
            band = np.floor(perp_grid).astype(np.int64)
            keep_trail = trail & (~((band % 3 == 1) & (t_vel_grid < 0.48)))

        # Filter trail pixels to 8-connected components attached to `part_mask` so zero detached fragments occur
        if part_mask.any() and keep_trail.any():
            union_kt = part_mask | keep_trail
            kept_clean = np.zeros((h, w), dtype=bool)
            for comp in connected_components_mask(union_kt, 8):
                if any(bool(part_mask[py, px]) for px, py in comp):
                    for px, py in comp:
                        if bool(keep_trail[py, px]):
                            kept_clean[py, px] = True
            keep_trail = kept_clean

        if not over:
            foreign = (c_target >= 0) & (p_target != pidx)
            keep_trail &= ~foreign

        combined = part_mask | keep_trail
        lead_rim = np.zeros((h, w), dtype=bool)
        if edge_col is not None and combined.any():
            dx_s = _r_half_away(ux)
            dy_s = _r_half_away(uy)
            if dx_s == 0 and dy_s == 0:
                dx_s = 1
            cys, cxs = np.nonzero(combined)
            for py, px in zip(cys.tolist(), cxs.tolist()):
                nx, ny = px + dx_s, py + dy_s
                at_front_edge = (not (0 <= nx < w and 0 <= ny < h)) or (not bool(combined[ny, nx]))
                if at_front_edge and float(t_vel_grid[py, px]) >= 0.65:
                    lead_rim[py, px] = True
            if not over:
                lead_rim &= ~((c_target >= 0) & (p_target != pidx))

        body_writes = keep_trail & (~lead_rim)
        edge_writes = lead_rim
        n_affected = int(body_writes.sum()) + int(edge_writes.sum())

        oid = 0
        if op_table is not None:
            oid = op_table.record(
                frame_id=frame_id,
                source_file=source_file,
                line_no=lineno,
                op_kind="polish:limb_smear",
                canonical_cmd=cmd_str,
                layer=target_lid,
                part=part_tok,
                affected_px=n_affected,
                params={"style": style_val, "edge": (CHARSET[edge_col] if edge_col is not None else None)},
            )
            op_ids.append(oid)

        if n_affected == 0:
            return

        anchor_orig = _anchor_origin_for_part(part_mask, ll_target)
        affected_other_parts: Set[str] = set()

        def _write_smear_cell(px: int, py: int, col: int, *, is_edge: bool) -> None:
            p_old = int(p_target[py, px])
            if int(c_target[py, px]) >= 0 and p_old >= 0 and p_old != pidx:
                affected_other_parts.add(anat.part_names[p_old])
            c_target[py, px] = np.int16(col)
            p_target[py, px] = np.int16(pidx)
            if is_m2:
                assert target_seg is not None
                st.layer_segments[target_lid][py, px] = np.int16(target_seg.index)
                st.layer_prov[target_lid][py, px] = PROV_NEWLY_PAINTED
                st.layer_origin[target_lid][py, px] = (-1, -1)
            else:
                st.prov[py, px] = PROV_NEWLY_PAINTED
                st.origin_coord[py, px] = (-1, -1)
            if ll_target is not None:
                ll_target.op_id_grid[py, px] = np.uint32(oid)
                ll_target.lineage_class[py, px] = np.uint8(LINEAGE_VFX_SMEAR if is_edge else LINEAGE_LOCAL_DEFORM)
                ll_target.root_origin_part[py, px] = np.int16(pidx)
                if l_idx >= 0:
                    ll_target.root_origin_layer[py, px] = np.int16(l_idx)
                if is_edge:
                    ll_target.root_origin_xy[py, px] = (-1, -1)
                else:
                    ll_target.root_origin_xy[py, px] = (anchor_orig[0], anchor_orig[1])
                ll_target.hop_count[py, px] = 0
                ll_target.revealed_by_op_id[py, px] = 0

        if body_writes.any():
            bys, bxs = np.nonzero(body_writes)
            n_cols = len(ramp_sorted)
            for py, px in zip(bys.tolist(), bxs.tolist()):
                # Brighter toward leading front (t_vel -> 1), darker toward trailing tail (t_vel -> 0)
                score = max(0.0, min(1.0, 1.0 - float(t_vel_grid[py, px])))
                c_idx = min(n_cols - 1, max(0, int(score * n_cols - 1e-9)))
                _write_smear_cell(px, py, ramp_sorted[c_idx], is_edge=False)

        if edge_writes.any() and edge_col is not None:
            eys, exs = np.nonzero(edge_writes)
            for py, px in zip(eys.tolist(), exs.tolist()):
                _write_smear_cell(px, py, edge_col, is_edge=True)

        if is_m2:
            assert lspec is not None
            st.rigid[part_tok] = False
            _mark_m2_rot_dirty(st, lspec, anat, part_tok)
            for op_n in affected_other_parts:
                st.rigid[op_n] = False
                _mark_m2_rot_dirty(st, lspec, anat, op_n)
        else:
            st.rigid[part_tok] = False
            for op_n in affected_other_parts:
                st.rigid[op_n] = False
        affected_parts.add(part_tok)
        affected_parts.update(affected_other_parts)
        composite_dirty = True
        normals_dirty = True

    def _run_sculpt_ribbon(toks: List[str], cmd_str: str, lineno: int) -> None:
        nonlocal composite_dirty, normals_dirty
        if len(toks) < 10:
            raise _perr(
                lineno,
                "sculpt_ribbon syntax: sculpt_ribbon X0,Y0 ctrl CX,CY to X1,Y1 width W0,W1 colors C0[,C1] [layer L] [part P] [--over]",
            )
        p0 = _parse_point_or_landmark(toks[1], bp, lineno, "p0")
        if toks[2] != "ctrl":
            raise _perr(lineno, f"expected 'ctrl' in sculpt_ribbon, got {toks[2]!r}")
        p1 = _parse_point_or_landmark(toks[3], bp, lineno, "ctrl")
        if toks[4] != "to":
            raise _perr(lineno, f"expected 'to' in sculpt_ribbon, got {toks[4]!r}")
        p2 = _parse_point_or_landmark(toks[5], bp, lineno, "p2")

        w0: Optional[float] = None
        w1: Optional[float] = None
        cols: Optional[List[int]] = None
        exp_layer: Optional[str] = None
        exp_part: Optional[str] = None
        over = False
        idx = 6
        while idx < len(toks):
            tk = toks[idx]
            if tk == "width" and idx + 1 < len(toks):
                if w0 is not None:
                    raise _perr(lineno, "duplicate 'width' on sculpt_ribbon")
                w0, w1 = _parse_pair_floats(toks[idx + 1], lineno, "width")
                idx += 2
            elif tk == "colors" and idx + 1 < len(toks):
                if cols is not None:
                    raise _perr(lineno, "duplicate 'colors' on sculpt_ribbon")
                cols = _parse_color_list(toks[idx + 1], n_pal, lineno)
                idx += 2
            elif tk == "layer" and idx + 1 < len(toks):
                if exp_layer is not None:
                    raise _perr(lineno, "duplicate 'layer' on sculpt_ribbon")
                exp_layer = toks[idx + 1]
                idx += 2
            elif tk == "part" and idx + 1 < len(toks):
                if exp_part is not None:
                    raise _perr(lineno, "duplicate 'part' on sculpt_ribbon")
                exp_part = toks[idx + 1]
                idx += 2
            elif tk == "--over":
                over = True
                idx += 1
            else:
                raise _perr(lineno, f"unexpected token {tk!r} on sculpt_ribbon")

        if w0 is None or w1 is None or w0 <= 0.0 or w1 < 0.0:
            raise _perr(lineno, "sculpt_ribbon requires 'width W0,W1' with W0 > 0 and W1 >= 0")
        if cols is None or not (1 <= len(cols) <= 2):
            raise _perr(lineno, "sculpt_ribbon requires 'colors C0[,C1]' with 1 or 2 palette colors")

        c0_col = cols[0]
        c1_col = cols[1] if len(cols) == 2 else None

        if is_flat:
            if exp_layer is not None or exp_part is not None:
                raise _perr(lineno, "sculpt_ribbon 'layer'/'part' requires anatomy/layers spec")
            rib = _rasterize_sculpt_ribbon(w, h, p0, p1, p2, w0, w1, c0_col, c1_col)
            write_m = (rib >= 0) if over else ((rib >= 0) & (st.data < 0))
            rys, rxs = np.nonzero(write_m)
            pre_op = st.data >= 0
            if len(rys):
                st.data[rys, rxs] = rib[rys, rxs]
            if flat_lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="polish:sculpt_ribbon", canonical_cmd=cmd_str, affected_px=int(len(rys)),
                )
                op_ids.append(oid)
                writes = [(int(px), int(py), int(rib[py, px]), -1, bool(pre_op[py, px])) for py, px in zip(rys.tolist(), rxs.tolist())]
                flat_lin.apply_paint_cells(writes, oid, local_deform=True)
            return

        if is_m1:
            assert anat is not None
            if exp_layer is not None:
                raise _perr(lineno, "'layer' is only valid in M2 layers.json mode", code="layer-directive-in-flat-mode")
            tpart = exp_part if exp_part is not None else active_own
            tpidx = _require_anatomy_part(tpart, anat, lineno) if tpart is not None else PART_UNKNOWN
            is_eph = bool(tpart is not None and anat.parts[tpart].ephemeral_vfx)
            rib = _rasterize_sculpt_ribbon(w, h, p0, p1, p2, w0, w1, c0_col, c1_col)
            write_m = (rib >= 0) if over else ((rib >= 0) & ((st.grid.data < 0) | ((tpidx >= 0) & (st.part_grid == tpidx))))
            rys, rxs = np.nonzero(write_m)
            oid = 0
            if op_table is not None:
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="polish:sculpt_ribbon", canonical_cmd=cmd_str,
                    part=tpart, affected_px=int(len(rys)),
                )
                op_ids.append(oid)
            anchor_orig = _anchor_origin_for_part((st.part_grid == tpidx), st.lineage) if tpidx >= 0 else (-1, -1)
            for py, px in zip(rys.tolist(), rxs.tolist()):
                col_w = int(rib[py, px])
                p_old = int(st.part_grid[py, px])
                if int(st.grid.data[py, px]) >= 0 and p_old >= 0 and p_old != tpidx:
                    st.rigid[anat.part_names[p_old]] = False
                st.grid.data[py, px] = np.int16(col_w)
                st.part_grid[py, px] = np.int16(tpidx)
                st.prov[py, px] = PROV_NEWLY_PAINTED
                st.origin_coord[py, px] = (-1, -1)
                if st.lineage is not None:
                    st.lineage.op_id_grid[py, px] = np.uint32(oid)
                    st.lineage.lineage_class[py, px] = np.uint8(
                        LINEAGE_VFX_SMEAR if is_eph else (LINEAGE_LOCAL_DEFORM if tpidx >= 0 else LINEAGE_PATCH_PAINT)
                    )
                    st.lineage.root_origin_part[py, px] = np.int16(tpidx)
                    st.lineage.root_origin_xy[py, px] = (-1, -1) if (is_eph or tpidx < 0) else anchor_orig
                    st.lineage.hop_count[py, px] = 0
            if tpart is not None:
                st.rigid[tpart] = False
                affected_parts.add(tpart)
            return

        # M2 mode
        assert lspec is not None and anat is not None
        if exp_layer is not None and exp_layer not in lspec.layers_by_id:
            raise _perr(lineno, f"unknown layer {exp_layer!r}", code="unknown-layer-in-patch")
        tpart = exp_part if exp_part is not None else active_own
        if tpart is not None and tpart not in anat.part_to_idx:
            raise _perr(lineno, f"unknown part {tpart!r}", code="unknown-part-in-patch")

        tlid = exp_layer if exp_layer is not None else active_layer
        if tlid is None and tpart is not None:
            cands = [s.layer for s in lspec.segments.values() if s.part == tpart and not s.flip_reserve]
            if len(set(cands)) == 1:
                tlid = cands[0]
        if tlid is None:
            raise _perr(lineno, "sculpt_ribbon requires active 'layer <id>' or explicit 'layer <id>' in M2 mode", code="unscoped-coord-op-in-multilayer")
        if tlid in hidden_set:
            return

        sdef = _validate_m2_seg(tpart, tlid, active_allow_reserve, lineno) if tpart is not None else None
        tpidx = anat.part_to_idx[tpart] if tpart is not None else PART_UNKNOWN
        tsidx = sdef.index if sdef is not None else SEG_UNKNOWN
        is_eph = bool(
            (sdef is not None and sdef.ephemeral_vfx)
            or (tpart is not None and anat.parts[tpart].ephemeral_vfx)
            or (tpart is None and ("vfx" in tlid.lower() or "smear" in tlid.lower()))
        )

        rib = _rasterize_sculpt_ribbon(w, h, p0, p1, p2, w0, w1, c0_col, c1_col)
        c_l = st.layer_colors[tlid]
        p_l = st.layer_parts[tlid]
        write_m = (rib >= 0) if over else ((rib >= 0) & ((c_l < 0) | ((tpidx >= 0) & (p_l == tpidx))))
        rys, rxs = np.nonzero(write_m)

        oid = 0
        if op_table is not None:
            oid = op_table.record(
                frame_id=frame_id, source_file=source_file, line_no=lineno,
                op_kind="polish:sculpt_ribbon", canonical_cmd=cmd_str,
                layer=tlid, part=tpart, affected_px=int(len(rys)),
            )
            op_ids.append(oid)

        ll_l = st.layer_lineage[tlid] if st.layer_lineage is not None else None
        l_idx = layer_idx_by_id[tlid]
        anchor_orig = _anchor_origin_for_part((p_l == tpidx) & (c_l >= 0), ll_l) if tpidx >= 0 else (-1, -1)
        other_parts: Set[str] = set()
        for py, px in zip(rys.tolist(), rxs.tolist()):
            col_w = int(rib[py, px])
            p_old = int(p_l[py, px])
            if int(c_l[py, px]) >= 0 and p_old >= 0 and p_old != tpidx:
                other_parts.add(anat.part_names[p_old])
            c_l[py, px] = np.int16(col_w)
            p_l[py, px] = np.int16(tpidx)
            st.layer_segments[tlid][py, px] = np.int16(tsidx)
            st.layer_prov[tlid][py, px] = PROV_NEWLY_PAINTED
            st.layer_origin[tlid][py, px] = (-1, -1)
            if ll_l is not None:
                ll_l.op_id_grid[py, px] = np.uint32(oid)
                ll_l.lineage_class[py, px] = np.uint8(
                    LINEAGE_VFX_SMEAR if is_eph else (LINEAGE_LOCAL_DEFORM if tpidx >= 0 else LINEAGE_PATCH_PAINT)
                )
                ll_l.root_origin_part[py, px] = np.int16(tpidx)
                ll_l.root_origin_layer[py, px] = np.int16(l_idx)
                ll_l.root_origin_xy[py, px] = (-1, -1) if (is_eph or tpidx < 0) else anchor_orig
                ll_l.hop_count[py, px] = 0
                ll_l.revealed_by_op_id[py, px] = 0

        if tpart is not None:
            st.rigid[tpart] = False
            _mark_m2_rot_dirty(st, lspec, anat, tpart)
            affected_parts.add(tpart)
        for op_n in other_parts:
            st.rigid[op_n] = False
            _mark_m2_rot_dirty(st, lspec, anat, op_n)
            affected_parts.add(op_n)
        if len(rys):
            composite_dirty = True
            normals_dirty = True

    def _run_sculpt_contour(toks: List[str], cmd_str: str, lineno: int) -> None:
        nonlocal composite_dirty, normals_dirty
        if len(toks) < 6:
            raise _perr(lineno, "sculpt_contour syntax: sculpt_contour PART push DX,DY radius R [at @LANDMARK|X,Y] [--over]")
        part_tok = toks[1]
        pidx = _require_anatomy_part(part_tok, anat, lineno, allow_all=True)
        push_vec: Optional[Tuple[float, float]] = None
        rad_val: Optional[float] = None
        at_pt: Optional[Tuple[float, float]] = None
        over = False
        idx = 2
        while idx < len(toks):
            tk = toks[idx]
            if tk == "push" and idx + 1 < len(toks):
                if push_vec is not None:
                    raise _perr(lineno, "duplicate 'push' on sculpt_contour")
                push_vec = _parse_pair_floats(toks[idx + 1], lineno, "push")
                idx += 2
            elif tk == "radius" and idx + 1 < len(toks):
                if rad_val is not None:
                    raise _perr(lineno, "duplicate 'radius' on sculpt_contour")
                rad_val = _parse_float(toks[idx + 1], lineno, "radius")
                idx += 2
            elif tk == "at" and idx + 1 < len(toks):
                if at_pt is not None:
                    raise _perr(lineno, "duplicate 'at' on sculpt_contour")
                at_pt = _parse_point_or_landmark(toks[idx + 1], bp, lineno, "at")
                idx += 2
            elif tk == "--over":
                over = True
                idx += 1
            else:
                raise _perr(lineno, f"unexpected token {tk!r} on sculpt_contour")
        if push_vec is None or rad_val is None or rad_val <= 0.0:
            raise _perr(lineno, "sculpt_contour requires 'push DX,DY' and positive 'radius R'")
        if math.hypot(push_vec[0], push_vec[1]) <= 1e-9:
            raise _perr(lineno, "sculpt_contour push vector cannot be zero")

        def _resolve_at_for_mask(pmask: np.ndarray) -> Tuple[float, float]:
            if at_pt is not None:
                return at_pt
            pys, pxs = np.nonzero(pmask)
            cx_m, cy_m = float(pxs.mean()), float(pys.mean())
            pad = np.pad(pmask, 1, mode="constant", constant_values=False)
            interior_4 = pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
            bnd = pmask & (~interior_4)
            bys, bxs = np.nonzero(bnd if bnd.any() else pmask)
            dots = (bxs.astype(np.float64) - cx_m) * push_vec[0] + (bys.astype(np.float64) - cy_m) * push_vec[1]
            bi = int(np.argmax(dots))
            return float(bxs[bi]), float(bys[bi])

        def _apply_contour_on_arrays(
            c_arr: np.ndarray,
            p_arr: Optional[np.ndarray],
            s_arr: Optional[np.ndarray],
            prov_arr: Optional[np.ndarray],
            orig_arr: Optional[np.ndarray],
            ll_arr: Optional[PixelLineageLayer],
            layer_idx_val: int,
            oid_val: int,
        ) -> Tuple[int, Set[str]]:
            src_m = ((p_arr == pidx) & (c_arr >= 0)) if (p_arr is not None and pidx is not None) else (c_arr >= 0)
            if not src_m.any():
                return 0, set()
            touched_c: Set[str] = _touched_part_names(src_m, p_arr, anat)
            center = _resolve_at_for_mask(src_m)
            hit, sx_pick, sy_pick, dx0, dy0 = _apply_sculpt_contour_arrays(
                c_arr, src_m, palette, push_vec, rad_val, center
            )
            dst_m = np.zeros((h, w), dtype=bool)
            dst_src = np.full((h, w, 2), -1, dtype=np.int32)
            non_lifted = (c_arr >= 0) & (~src_m)
            if hit.any():
                bys, bxs = np.nonzero(hit)
                dys, dxs = bys + dy0, bxs + dx0
                if non_lifted[dys, dxs].any():
                    if not over:
                        bad_i = int(np.nonzero(non_lifted[dys, dxs])[0][0])
                        raise _perr(
                            lineno,
                            f"sculpt_contour collides at ({int(dxs[bad_i])},{int(dys[bad_i])}); pass --over",
                            code="move-part-collision",
                        )
                    overwritten_c = np.zeros((h, w), dtype=bool)
                    overwritten_c[dys, dxs] = non_lifted[dys, dxs]
                    touched_c.update(_touched_part_names(overwritten_c, p_arr, anat))
                dst_m[dys, dxs] = True
                dst_src[dys, dxs, 0] = sx_pick[bys, bxs]
                dst_src[dys, dxs, 1] = sy_pick[bys, bxs]

            c_pre = c_arr.copy()
            p_pre = p_arr.copy() if p_arr is not None else None
            s_pre = s_arr.copy() if s_arr is not None else None
            o_pre = orig_arr.copy() if orig_arr is not None else None
            src_ll = ll_arr.copy() if ll_arr is not None else None

            c_arr[src_m] = TRANSPARENT
            if p_arr is not None:
                p_arr[src_m] = PART_NONE
            if s_arr is not None:
                s_arr[src_m] = SEG_NONE
            if prov_arr is not None:
                prov_arr[src_m] = PROV_EMPTY
            if orig_arr is not None:
                orig_arr[src_m] = (-1, -1)

            dys, dxs = np.nonzero(dst_m)
            if len(dys):
                sxs = dst_src[dys, dxs, 0]
                sys = dst_src[dys, dxs, 1]
                c_arr[dys, dxs] = c_pre[sys, sxs]
                if p_arr is not None and p_pre is not None:
                    p_arr[dys, dxs] = p_pre[sys, sxs]
                if s_arr is not None and s_pre is not None:
                    s_arr[dys, dxs] = s_pre[sys, sxs]
                if prov_arr is not None:
                    prov_arr[dys, dxs] = PROV_DISPLACED
                if orig_arr is not None and o_pre is not None:
                    ox_p = o_pre[sys, sxs, 0]
                    oy_p = o_pre[sys, sxs, 1]
                    vo = ox_p >= 0
                    orig_arr[dys, dxs, 0] = np.where(vo, ox_p, sxs)
                    orig_arr[dys, dxs, 1] = np.where(vo, oy_p, sys)
            if ll_arr is not None and src_ll is not None:
                _stamp_warped_lineage(
                    ll_arr, src_ll, src_m, dst_m, dst_src,
                    oid=oid_val, pidx=(pidx if pidx is not None else PART_NONE),
                    layer_idx=layer_idx_val, lineage_code=LINEAGE_LOCAL_DEFORM, p_pre=p_pre,
                )
            return int(len(dys)), touched_c

        if is_m2:
            assert lspec is not None and anat is not None
            oid = op_table.record(
                frame_id=frame_id, source_file=source_file, line_no=lineno,
                op_kind="polish:sculpt_contour", canonical_cmd=cmd_str, part=(part_tok if pidx is not None else None), affected_px=0,
            ) if op_table is not None else 0
            tot_w = 0
            touched_sc: Set[str] = {part_tok} if pidx is not None else set()
            for l_idx, ldef in enumerate(lspec.layers):
                lid = ldef.id
                if lid in hidden_set:
                    continue
                cnt_sc, tc_l = _apply_contour_on_arrays(
                    st.layer_colors[lid], st.layer_parts[lid], st.layer_segments[lid],
                    st.layer_prov[lid], st.layer_origin[lid],
                    (st.layer_lineage[lid] if st.layer_lineage is not None else None),
                    l_idx, oid,
                )
                tot_w += cnt_sc
                touched_sc.update(tc_l)
            if op_table is not None:
                op_table.get(oid).affected_px = tot_w  # type: ignore[union-attr]
                op_ids.append(oid)
            for tp in touched_sc:
                st.rigid[tp] = False
                _mark_m2_rot_dirty(st, lspec, anat, tp)
                affected_parts.add(tp)
            composite_dirty = True
            normals_dirty = True
        elif is_m1:
            oid = op_table.record(
                frame_id=frame_id, source_file=source_file, line_no=lineno,
                op_kind="polish:sculpt_contour", canonical_cmd=cmd_str, part=(part_tok if pidx is not None else None), affected_px=0,
            ) if op_table is not None else 0
            tot_w, touched_sc = _apply_contour_on_arrays(
                st.grid.data, st.part_grid, None, st.prov, st.origin_coord, st.lineage, -1, oid
            )
            if pidx is not None:
                touched_sc.add(part_tok)
            if op_table is not None:
                op_table.get(oid).affected_px = tot_w  # type: ignore[union-attr]
                op_ids.append(oid)
            for tp in touched_sc:
                st.rigid[tp] = False
                affected_parts.add(tp)
        else:
            oid = op_table.record(
                frame_id=frame_id, source_file=source_file, line_no=lineno,
                op_kind="polish:sculpt_contour", canonical_cmd=cmd_str, affected_px=0,
            ) if op_table is not None else 0
            tot_w, _ = _apply_contour_on_arrays(st.data, None, None, None, None, flat_lin, -1, oid)
            if op_table is not None:
                op_table.get(oid).affected_px = tot_w  # type: ignore[union-attr]
                op_ids.append(oid)

    def _run_relight_clusters(toks: List[str], cmd_str: str, lineno: int) -> None:
        nonlocal composite_dirty, normals_dirty
        if len(toks) < 4:
            raise _perr(lineno, "relight_clusters syntax: relight_clusters PART strength R [light_dir ...] [ramp C0,C1,...]")
        part_tok = toks[1]
        pidx = _require_anatomy_part(part_tok, anat, lineno, allow_all=True)
        strength_val: Optional[float] = None
        light_dir_val: Optional[str] = None
        ramp_cols: Optional[List[int]] = None
        idx = 2
        while idx < len(toks):
            tk = toks[idx]
            if tk == "strength" and idx + 1 < len(toks):
                if strength_val is not None:
                    raise _perr(lineno, "duplicate 'strength' on relight_clusters")
                strength_val = _parse_float(toks[idx + 1], lineno, "strength")
                idx += 2
            elif tk == "light_dir" and idx + 1 < len(toks):
                if light_dir_val is not None:
                    raise _perr(lineno, "duplicate 'light_dir' on relight_clusters")
                light_dir_val = toks[idx + 1]
                idx += 2
            elif tk == "ramp" and idx + 1 < len(toks):
                if ramp_cols is not None:
                    raise _perr(lineno, "duplicate 'ramp' on relight_clusters")
                ramp_cols = _parse_color_list(toks[idx + 1], n_pal, lineno)
                idx += 2
            else:
                raise _perr(lineno, f"unexpected token {tk!r} on relight_clusters")
        if strength_val is None or not (0.0 <= strength_val <= 1.0):
            raise _perr(lineno, "relight_clusters requires 'strength R' in [0.0, 1.0]")

        if light_dir_val is None:
            vp_ld = str(((visual_plan or {}).get("palette_light") or {}).get("light_dir", "top-left")).strip().lower().replace("_", "-")
            light_dir_val = vp_ld if vp_ld in _LIGHT_DIRS else "top-left"
        if light_dir_val not in _LIGHT_DIRS:
            raise _perr(lineno, f"invalid light_dir {light_dir_val!r}; expected {tuple(_LIGHT_DIRS)}")
        light_vec = _LIGHT_DIRS[light_dir_val]

        if is_m2:
            assert lspec is not None
            if composite_dirty:
                st.recompute_composite(lspec)
                composite_dirty = False
            if normals_dirty and bp is not None and bp.analytic_normals is not None:
                bp.analytic_normals = synthesize_mold_normals(st, lspec, bp)
                normals_dirty = False

        pal_lum = _palette_luminance(palette)
        norms = bp.analytic_normals if bp is not None else None

        def _relight_layer(
            c_arr: np.ndarray,
            p_arr: Optional[np.ndarray],
            ll_arr: Optional[PixelLineageLayer],
            oid_val: int,
        ) -> Tuple[int, Set[str]]:
            pm = ((p_arr == pidx) & (c_arr >= 0)) if (p_arr is not None and pidx is not None) else (c_arr >= 0)
            if not pm.any():
                return 0, set()
            if ramp_cols is not None:
                eff_ramp = sorted(ramp_cols, key=lambda idx_c: (float(pal_lum[idx_c]), idx_c))
            else:
                eff_ramp = _infer_part_ramp(
                    c_arr, pm, palette, visual_plan=visual_plan, part_name=(part_tok if pidx is not None else None)
                )
            new_c = _relight_region(
                c_arr, pm, palette, strength=strength_val, light_vec=light_vec, ramp=eff_ramp, normals=norms
            )
            diff_m = new_c != c_arr
            if not diff_m.any():
                return 0, set()
            touched_rel = _touched_part_names(diff_m, p_arr, anat)
            c_arr[diff_m] = new_c[diff_m]
            if ll_arr is not None:
                dys, dxs = np.nonzero(diff_m)
                ll_arr.op_id_grid[dys, dxs] = np.uint32(oid_val)
                ll_arr.lineage_class[dys, dxs] = np.uint8(LINEAGE_PATCH_RECOLOR)
                if p_arr is not None:
                    ll_arr.root_origin_part[dys, dxs] = p_arr[dys, dxs]
            return int(diff_m.sum()), touched_rel

        oid = op_table.record(
            frame_id=frame_id, source_file=source_file, line_no=lineno,
            op_kind="polish:relight_clusters", canonical_cmd=cmd_str,
            part=(part_tok if pidx is not None else None), affected_px=0,
        ) if op_table is not None else 0

        tot_c = 0
        relit_parts: Set[str] = {part_tok} if pidx is not None else set()
        if is_m2:
            assert lspec is not None and anat is not None
            for ldef in lspec.layers:
                lid = ldef.id
                if lid in hidden_set:
                    continue
                cnt_r, tp_r = _relight_layer(
                    st.layer_colors[lid], st.layer_parts[lid],
                    (st.layer_lineage[lid] if st.layer_lineage is not None else None), oid,
                )
                tot_c += cnt_r
                relit_parts.update(tp_r)
            if tot_c > 0:
                composite_dirty = True
                for tp in relit_parts:
                    _mark_m2_rot_dirty(st, lspec, anat, tp)
        elif is_m1:
            tot_c, tp_r = _relight_layer(st.grid.data, st.part_grid, st.lineage, oid)
            relit_parts.update(tp_r)
        else:
            tot_c, _ = _relight_layer(st.data, None, flat_lin, oid)

        if op_table is not None:
            op_table.get(oid).affected_px = tot_c  # type: ignore[union-attr]
            op_ids.append(oid)
        if tot_c > 0 or pidx is not None:
            affected_parts.update(relit_parts)

    def _run_pixel_craft_clean(toks: List[str], cmd_str: str, lineno: int) -> None:
        nonlocal composite_dirty, normals_dirty
        rest = toks[1:]
        target_part = "all"
        if rest and rest[0] not in ("jaggies", "orphans"):
            target_part = rest[0]
            rest = rest[1:]
        pidx = _require_anatomy_part(target_part, anat, lineno, allow_all=True)

        do_jaggies = False
        do_orphans = False
        for flag in rest:
            if flag == "jaggies":
                do_jaggies = True
            elif flag == "orphans":
                do_orphans = True
            else:
                raise _perr(lineno, f"unexpected token {flag!r} on pixel_craft_clean")
        if not do_jaggies and not do_orphans:
            do_jaggies = True
            do_orphans = True

        if is_m2 and composite_dirty:
            assert lspec is not None
            st.recompute_composite(lspec)
            composite_dirty = False

        exempt_1px = _intentional_1px_set(
            visual_plan,
            grid_shape=(h, w),
            part_grid=(st.stack.comp_part if is_m2 else (st.part_grid if is_m1 else None)),
            part_names=(anat.part_names if anat is not None else None),
        )

        oid = op_table.record(
            frame_id=frame_id, source_file=source_file, line_no=lineno,
            op_kind="polish:pixel_craft_clean", canonical_cmd=cmd_str,
            part=(target_part if pidx is not None else None), affected_px=0,
        ) if op_table is not None else 0

        def _clean_layer(
            c_arr: np.ndarray,
            p_arr: Optional[np.ndarray],
            s_arr: Optional[np.ndarray],
            prov_arr: Optional[np.ndarray],
            orig_arr: Optional[np.ndarray],
            ll_arr: Optional[PixelLineageLayer],
            l_idx: int,
        ) -> Tuple[int, bool, Set[str]]:
            tmask = ((p_arr == pidx) & (c_arr >= 0)) if (p_arr is not None and pidx is not None) else (c_arr >= 0)
            if not tmask.any():
                return 0, False, set()
            new_c, writes = _clean_craft_arrays(
                c_arr, p_arr, tmask, clean_orphans=do_orphans, clean_jaggies=do_jaggies,
                exempt_1px=exempt_1px, lin=ll_arr,
            )
            if not writes:
                return 0, False, set()
            c_arr[...] = new_c
            erased_any = False
            mod_parts: Set[str] = set()
            for px, py, col in writes:
                if p_arr is not None and anat is not None:
                    old_p = int(p_arr[py, px])
                    if 0 <= old_p < len(anat.part_names):
                        mod_parts.add(anat.part_names[old_p])
                if col == TRANSPARENT:
                    erased_any = True
                    if p_arr is not None:
                        p_arr[py, px] = PART_NONE
                    if s_arr is not None:
                        s_arr[py, px] = SEG_NONE
                    if prov_arr is not None:
                        prov_arr[py, px] = PROV_EMPTY
                    if orig_arr is not None:
                        orig_arr[py, px] = (-1, -1)
                    if ll_arr is not None:
                        ll_arr.op_id_grid[py, px] = np.uint32(oid)
                        ll_arr.lineage_class[py, px] = np.uint8(LINEAGE_EMPTY)
                        ll_arr.root_origin_xy[py, px] = (-1, -1)
                        ll_arr.root_origin_part[py, px] = -1
                        ll_arr.root_origin_layer[py, px] = -1
                        ll_arr.hop_count[py, px] = 0
                else:
                    if ll_arr is not None:
                        ll_arr.op_id_grid[py, px] = np.uint32(oid)
                        ll_arr.lineage_class[py, px] = np.uint8(LINEAGE_PATCH_RECOLOR)
                        if p_arr is not None:
                            ll_arr.root_origin_part[py, px] = p_arr[py, px]
                        if l_idx >= 0:
                            ll_arr.root_origin_layer[py, px] = np.int16(l_idx)
            return len(writes), erased_any, mod_parts

        tot_clean = 0
        touched_clean: Set[str] = {target_part} if pidx is not None else set()
        if is_m2:
            assert lspec is not None and anat is not None
            for l_idx, ldef in enumerate(lspec.layers):
                lid = ldef.id
                if lid in hidden_set:
                    continue
                cnt_l, erased_l, mp_l = _clean_layer(
                    st.layer_colors[lid], st.layer_parts[lid], st.layer_segments[lid],
                    st.layer_prov[lid], st.layer_origin[lid],
                    (st.layer_lineage[lid] if st.layer_lineage is not None else None), l_idx,
                )
                tot_clean += cnt_l
                if cnt_l > 0:
                    composite_dirty = True
                    mod_targets = mp_l if pidx is None else ({target_part} | mp_l)
                    touched_clean.update(mod_targets)
                    for tp in mod_targets:
                        st.rigid[tp] = False
                        _mark_m2_rot_dirty(st, lspec, anat, tp)
                if erased_l:
                    normals_dirty = True
        elif is_m1:
            tot_clean, _erased_m1, mp_m1 = _clean_layer(
                st.grid.data, st.part_grid, None, st.prov, st.origin_coord, st.lineage, -1
            )
            if tot_clean > 0:
                mod_targets = mp_m1 if pidx is None else ({target_part} | mp_m1)
                touched_clean.update(mod_targets)
                for tp in mod_targets:
                    st.rigid[tp] = False
        else:
            tot_clean, _, _ = _clean_layer(st.data, None, None, None, None, flat_lin, -1)

        if op_table is not None:
            op_table.get(oid).affected_px = tot_clean  # type: ignore[union-attr]
            op_ids.append(oid)
        if tot_clean > 0 or pidx is not None:
            affected_parts.update(touched_clean)

    _DISPATCH = {
        "ground_squash": _run_ground_squash,
        "exaggerate_part": _run_exaggerate_part,
        "limb_smear": _run_limb_smear,
        "sculpt_ribbon": _run_sculpt_ribbon,
        "sculpt_contour": _run_sculpt_contour,
        "relight_clusters": _run_relight_clusters,
        "pixel_craft_clean": _run_pixel_craft_clean,
    }

    lines = text.split("\n")
    std_chunk: List[Tuple[int, str]] = []
    i = 0
    while i < len(lines):
        lineno = line_offset + i + 1
        raw_line = lines[i].rstrip("\r")
        cmd = raw_line.split("#", 1)[0].strip()
        i += 1
        if not cmd:
            continue

        # 1. Stateful layer / own cursor updates
        m_layer = _RE_LAYER_HDR.match(cmd)
        if m_layer:
            _flush_standard_chunk(std_chunk)
            std_chunk.clear()
            if is_flat:
                raise _perr(lineno, "'layer' directive requires layers.json")
            if is_m1:
                raise _perr(lineno, "'layer' directive is only valid when layers.json is configured", code="layer-directive-in-flat-mode")
            assert lspec is not None
            lid_arg = m_layer.group(1)
            if m_layer.group(2).strip():
                raise _perr(lineno, f"unexpected tokens on 'layer': {m_layer.group(2).strip()!r}")
            if lid_arg == "-":
                active_layer = None
            else:
                if lid_arg not in lspec.layers_by_id:
                    raise _perr(lineno, f"unknown layer {lid_arg!r}", code="unknown-layer-in-patch")
                active_layer = lid_arg
                if active_own is not None:
                    _validate_m2_seg(active_own, active_layer, active_allow_reserve, lineno)
            commands += 1
            continue

        m_own = _RE_OWN_HDR.match(cmd)
        if m_own:
            _flush_standard_chunk(std_chunk)
            std_chunk.clear()
            if is_flat:
                raise _perr(lineno, "'own' requires an anatomy/layers spec")
            assert anat is not None
            pid = m_own.group(1)
            flags = m_own.group(2).strip().split() if m_own.group(2).strip() else []
            if pid == "-":
                if flags:
                    raise _perr(lineno, "'own -' takes no flags")
                active_own = None
                active_reown = False
                active_allow_reserve = False
                commands += 1
                continue
            if pid not in anat.part_to_idx:
                raise _perr(lineno, f"unknown part {pid!r}", code="unknown-part-in-patch")
            bad = set(flags) - {"--reown", "--allow-reserve"}
            if bad:
                raise _perr(lineno, f"invalid flags on 'own': {sorted(bad)}")
            want_reserve = "--allow-reserve" in flags
            if is_m2 and active_layer is not None:
                _validate_m2_seg(pid, active_layer, want_reserve, lineno)
            active_own = pid
            active_reown = "--reown" in flags
            active_allow_reserve = want_reserve
            commands += 1
            continue

        # 2. Polish DSL commands
        if is_polish_command(cmd):
            _flush_standard_chunk(std_chunk)
            std_chunk.clear()
            toks = _tokenize_polish(cmd)
            _DISPATCH[toks[0]](toks, cmd, lineno)
            commands += 1
            continue

        # 3. Standard patch / VFX command (plus trailing pixel rows if `at X,Y`)
        std_chunk.append((lineno, raw_line))
        if _RE_AT_HDR.match(cmd):
            while i < len(lines):
                r_ln = line_offset + i + 1
                r_raw = lines[i].rstrip("\r")
                r_strip = r_raw.strip()
                if not r_strip:
                    i += 1
                    break
                if r_strip.startswith("#"):
                    std_chunk.append((r_ln, r_raw))
                    i += 1
                    continue
                if not _RE_ROW.match(r_strip):
                    break
                std_chunk.append((r_ln, r_raw))
                i += 1

    _flush_standard_chunk(std_chunk)
    std_chunk.clear()

    # Condition C5: Recompute composite & refresh M2 composite lineage; Condition C3: sync analytic_normals
    if is_m2:
        assert lspec is not None
        st.recompute_composite(lspec)
        if st.layer_lineage is not None:
            st.lineage = compute_m2_composite_lineage(
                st.layer_lineage,
                st.stack,
                lspec,
                f0_stack=(f0_state.stack if f0_state is not None else None),
                base_stack=(None if (f0_state is None and frame_id == "f0") else state_or_grid.stack),
                z_override=st.layer_z_override,
                ref_z_override=(f0_state.layer_z_override if f0_state is not None else state_or_grid.layer_z_override),
            )
        if bp is not None and bp.analytic_normals is not None and normals_dirty:
            bp.analytic_normals = synthesize_mold_normals(st, lspec, bp)
        out_grid = st.grid
        out_lin = st.lineage
    elif is_m1:
        out_grid = st.grid
        out_lin = st.lineage
    else:
        out_grid = st
        out_lin = flat_lin

    changed_pixels = int((out_grid.data != base_grid_ref.data).sum())
    return {
        "state": st,
        "grid": out_grid,
        "changed_pixels": changed_pixels,
        "commands": commands,
        "lineage": out_lin,
        "affected_parts": sorted(affected_parts),
        "op_ids": op_ids,
        "active_layer": active_layer,
        "active_own": active_own,
    }
