"""Eased key-to-key in-between drafter (`pixelsmith anim draft`).

Populates unfilled ``kind == "inbetween"`` `.patch` stubs between resolved key
poses using eased ``retime.CURVES``, parabolic arc lift (``arc_lift_px``),
and optional ``choreography.json`` ``secondary_lag`` phase offsets while
preserving non-empty manual patches unless ``overwrite=True``.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .anatomy import (
    AnatomySpec,
    SpecError,
    _match_frame,
    apply_m1_patch,
    establish_trusted_workspace_root,
    is_symlink_or_junction,
    resolve_contained_file,
    verify_entry_contained,
)
from .anim import AnimSpec, FrameSpec, ResolvedFrame, load_spec, resolve_frames
from .choreo import load_choreography
from .layers import apply_m2_patch
from .patch import apply_patch
from .retime import CURVES
from .rotate import rotate_point


def _ease_progress(curve: str, t: float) -> float:
    """Map normalized linear progress ``t`` in [0, 1] through ``curve``."""
    tc = max(0.0, min(1.0, float(t)))
    if curve == "linear":
        return tc
    if curve == "ease-in":
        return tc * tc
    if curve == "ease-out":
        return 1.0 - (1.0 - tc) ** 2
    if curve == "ease-in-out":
        return 3.0 * tc * tc - 2.0 * tc * tc * tc
    raise ValueError(f"unknown curve {curve!r}; choose from: {', '.join(CURVES)}")


def _fmt_num(val: float, decimals: int = 4) -> str:
    """Format a float in fixed decimal notation compatible with patch `_NUM`."""
    s = f"{float(val):.{decimals}f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _is_patch_unfilled(text: str) -> bool:
    """Return True when a patch contains only blank lines and `#` comments."""
    for raw in text.splitlines():
        if raw.split("#", 1)[0].strip():
            return False
    return True


def _establish_root_with_standalone_fallback(
    entry_path: Path,
    workspace_root: Optional[str],
) -> Tuple[Path, bool]:
    """Establish trusted workspace root, falling back to `spec.dir` outside repos."""
    if workspace_root is not None:
        return establish_trusted_workspace_root(entry_path, workspace_root=workspace_root, err_cls=SpecError), False
    try:
        return establish_trusted_workspace_root(entry_path, err_cls=SpecError), False
    except SpecError as exc:
        if exc.code != "untrusted-workspace-root":
            raise
        entry_abs = Path(os.path.abspath(entry_path))
        if is_symlink_or_junction(entry_abs) or is_symlink_or_junction(entry_abs.parent):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction spec path {entry_path}",
                code="path-escapes-trusted-root",
            ) from exc
        if entry_abs.parent == entry_abs.parent.parent:
            raise SpecError(
                "untrusted-workspace-root: filesystem root is forbidden",
                code="untrusted-workspace-root",
            ) from exc
        return entry_abs.parent.resolve(strict=True), True


def _topo_parts(anat: AnatomySpec) -> List[str]:
    """Return `anat.part_names` ordered so every parent precedes its children."""
    ordered: List[str] = []
    visited: Set[str] = set()

    def _visit(pid: str) -> None:
        if pid in visited:
            return
        parent = anat.parts[pid].parent
        if parent is not None and parent in anat.parts:
            _visit(parent)
        visited.add(pid)
        ordered.append(pid)

    for pname in anat.part_names:
        _visit(pname)
    return ordered


def _expand_part_refs(refs: Sequence[str], anat: Optional[AnatomySpec]) -> Set[str]:
    out: Set[str] = set()
    for ref in refs:
        s = str(ref)
        if anat is not None and s.startswith("group:"):
            gname = s[6:]
            out.update(anat.groups.get(gname, ()))
        else:
            out.add(s)
    return out


def _part_mask(st: Any, anat: AnatomySpec, part_name: str, lspec: Optional[Any]) -> np.ndarray:
    pidx = anat.part_to_idx[part_name]
    if lspec is not None and hasattr(st, "layer_parts"):
        m = np.zeros((st.height, st.width), dtype=bool)
        for ld in lspec.layers:
            m |= st.layer_parts[ld.id] == pidx
        return m
    return st.part_grid == pidx


def _is_part_pinned(part_name: str, st: Any, anat: AnatomySpec, frame_id: str, pinned_parts: Set[str]) -> bool:
    if part_name in pinned_parts:
        return True
    canon = st.sigma.get(part_name, part_name)
    j = anat.joint_by_child.get(canon)
    if j is None or j.pin_policy.mode == "none":
        return False
    return _match_frame(j.pin_policy.frames, frame_id, False)


def _is_whole_unit_pinned(part_name: str, st: Any, anat: AnatomySpec, frame_id: str) -> bool:
    canon = st.sigma.get(part_name, part_name)
    j = anat.joint_by_child.get(canon)
    return j is not None and j.pin_policy.mode == "whole_unit" and _match_frame(j.pin_policy.frames, frame_id, False)


def _unpinned_descendants(
    root_part: str,
    st: Any,
    anat: AnatomySpec,
    frame_id: str,
) -> List[str]:
    """Parts lifted by `--with-children` on `root_part` (matching M1/M2 semantics)."""
    out = [root_part]

    def _walk(pid: str) -> None:
        for ch in anat.children_by_part.get(pid, ()):
            if _is_whole_unit_pinned(ch, st, anat, frame_id):
                continue
            out.append(ch)
            _walk(ch)

    _walk(root_part)
    return out


def _clamp_move_to_bounds(
    masks: Sequence[np.ndarray],
    offsets: Sequence[Tuple[int, int]],
    dx: int,
    dy: int,
    width: int,
    height: int,
) -> Tuple[int, int, bool]:
    min_x, max_x = width, -1
    min_y, max_y = height, -1
    for mask, (ox, oy) in zip(masks, offsets):
        if not mask.any():
            continue
        ys, xs = np.nonzero(mask)
        min_x = min(min_x, int(xs.min()) + ox)
        max_x = max(max_x, int(xs.max()) + ox)
        min_y = min(min_y, int(ys.min()) + oy)
        max_y = max(max_y, int(ys.max()) + oy)
    if max_x < min_x:
        return dx, dy, False
    cdx = max(-min_x, min(width - 1 - max_x, dx))
    cdy = max(-min_y, min(height - 1 - max_y, dy))
    return cdx, cdy, (cdx != dx or cdy != dy)


def _interpolated_pivot(
    r0: Optional[Any],
    r1: Optional[Any],
    tx0: int,
    ty0: int,
    tx1: int,
    ty1: int,
    live_tx: int,
    live_ty: int,
    u: float,
) -> Optional[Tuple[float, float]]:
    if r0 is not None and r1 is not None:
        lx0, ly0 = r0.pivot_xy[0] - tx0, r0.pivot_xy[1] - ty0
        lx1, ly1 = r1.pivot_xy[0] - tx1, r1.pivot_xy[1] - ty1
        lx = lx0 + u * (lx1 - lx0)
        ly = ly0 + u * (ly1 - ly0)
        return (live_tx + lx, live_ty + ly)
    if r1 is not None:
        return (live_tx + (r1.pivot_xy[0] - tx1), live_ty + (r1.pivot_xy[1] - ty1))
    if r0 is not None:
        return (live_tx + (r0.pivot_xy[0] - tx0), live_ty + (r0.pivot_xy[1] - ty0))
    return None


def _draft_rigged_commands(
    spec: AnimSpec,
    fs: FrameSpec,
    rf0: ResolvedFrame,
    rf1: ResolvedFrame,
    base_rf: ResolvedFrame,
    t: float,
    curve: str,
    arc_lift_px: int,
    lag_parts: Set[str],
    pinned_parts: Set[str],
    lag_offset: float,
    diagnostics: List[Dict[str, Any]],
) -> List[str]:
    anat = spec.anatomy_spec
    assert anat is not None
    lspec = spec.layers_spec
    st0 = rf0.m2_state if lspec is not None else rf0.m1_state
    st1 = rf1.m2_state if lspec is not None else rf1.m1_state
    base_st = base_rf.m2_state if lspec is not None else base_rf.m1_state
    assert st0 is not None and st1 is not None and base_st is not None

    topo = _topo_parts(anat)
    lift_y = int(round(-4.0 * t * (1.0 - t) * arc_lift_px)) if arc_lift_px != 0 else 0

    def _u_for(pname: str) -> float:
        tp = max(0.0, min(1.0, t - lag_offset)) if pname in lag_parts else t
        return _ease_progress(curve, tp)

    # Identify moving parts to scope parabolic arc lift safely without lifting stationary anchors
    any_translated = any(
        st1.transforms[p].tx != st0.transforms[p].tx or st1.transforms[p].ty != st0.transforms[p].ty
        for p in topo
    )
    desired_delta: Dict[str, Tuple[int, int]] = {}
    for p in topo:
        u_p = _u_for(p)
        tx0, ty0 = st0.transforms[p].tx, st0.transforms[p].ty
        tx1, ty1 = st1.transforms[p].tx, st1.transforms[p].ty
        th0 = st0.rotations[p].theta_deg if p in st0.rotations else 0.0
        th1 = st1.rotations[p].theta_deg if p in st1.rotations else 0.0
        pinned = _is_part_pinned(p, base_st, anat, fs.id, pinned_parts)
        moved = (tx1 != tx0) or (ty1 != ty0)
        rotated = abs(th1 - th0) > 1e-6
        apply_lift = (
            lift_y != 0
            and not pinned
            and (
                moved
                or (
                    not any_translated
                    and rotated
                    and (spec.anchor == "none" or spec.root_motion or anat.parts[p].parent is None)
                )
            )
        )
        t_tx = int(round(tx0 + u_p * (tx1 - tx0)))
        t_ty = int(round(ty0 + u_p * (ty1 - ty0))) + (lift_y if apply_lift else 0)
        desired_delta[p] = (t_tx - base_st.transforms[p].tx, t_ty - base_st.transforms[p].ty)

    cmds: List[str] = []
    cur_offset: Dict[str, List[int]] = {p: [0, 0] for p in topo}
    live_tx_ty: Dict[str, List[int]] = {p: [base_st.transforms[p].tx, base_st.transforms[p].ty] for p in topo}
    base_masks = {p: _part_mask(base_st, anat, p, lspec) for p in topo}

    for p in topo:
        rem_dx = desired_delta[p][0] - cur_offset[p][0]
        rem_dy = desired_delta[p][1] - cur_offset[p][1]
        if rem_dx == 0 and rem_dy == 0:
            continue
        direct_unpinned = [
            ch for ch in anat.children_by_part.get(p, ())
            if not _is_whole_unit_pinned(ch, base_st, anat, fs.id)
        ]
        use_wc = False
        if direct_unpinned:
            for ch in direct_unpinned:
                cdx = desired_delta[ch][0] - cur_offset[ch][0]
                cdy = desired_delta[ch][1] - cur_offset[ch][1]
                if (abs(cdx - rem_dx) + abs(cdy - rem_dy)) < (abs(cdx) + abs(cdy)):
                    use_wc = True
                    break
        lifted = _unpinned_descendants(p, base_st, anat, fs.id) if use_wc else [p]
        cdx, cdy, clamped = _clamp_move_to_bounds(
            [base_masks[lp] for lp in lifted],
            [(cur_offset[lp][0], cur_offset[lp][1]) for lp in lifted],
            rem_dx,
            rem_dy,
            base_st.width,
            base_st.height,
        )
        if clamped:
            diagnostics.append({
                "level": "warn",
                "code": "arc-lift-clamped",
                "frame": fs.id,
                "message": f"frame {fs.id!r}: clamped move_part {p!r} ({rem_dx},{rem_dy}) -> ({cdx},{cdy}) to stay in canvas bounds.",
            })
        if cdx != 0 or cdy != 0:
            wc_flag = "--with-children" if use_wc else "--self-only"
            cmds.append(f"move_part {p} by {cdx},{cdy} {wc_flag} --over")
            for lp in lifted:
                cur_offset[lp][0] += cdx
                cur_offset[lp][1] += cdy
                live_tx_ty[lp][0] += cdx
                live_tx_ty[lp][1] += cdy

    # Compute target rotations and pivots in live post-move coordinates
    target_th: Dict[str, float] = {}
    piv_cur: Dict[str, Optional[Tuple[float, float]]] = {}
    for p in topo:
        r0 = st0.rotations.get(p)
        r1 = st1.rotations.get(p)
        th0 = r0.theta_deg if r0 is not None else 0.0
        th1 = r1.theta_deg if r1 is not None else 0.0
        u_p = _u_for(p)
        target_th[p] = th0 + u_p * (th1 - th0)
        piv_cur[p] = _interpolated_pivot(
            r0,
            r1,
            st0.transforms[p].tx,
            st0.transforms[p].ty,
            st1.transforms[p].tx,
            st1.transforms[p].ty,
            live_tx_ty[p][0],
            live_tx_ty[p][1],
            u_p,
        )

    cur_th: Dict[str, float] = {
        p: (base_st.rotations[p].theta_deg if p in base_st.rotations else 0.0)
        for p in topo
    }
    for p in topo:
        d_deg = target_th[p] - cur_th[p]
        piv = piv_cur[p]
        if abs(d_deg) <= 1e-6 or piv is None:
            continue

        direct_unpinned = [
            ch for ch in anat.children_by_part.get(p, ())
            if not _is_whole_unit_pinned(ch, base_st, anat, fs.id)
        ]
        use_wc = False
        if direct_unpinned:
            r1_p = st1.rotations.get(p)
            for ch in direct_unpinned:
                ch_deg = target_th[ch] - cur_th[ch]
                ch_piv = piv_cur[ch]
                same_rot = (
                    abs(ch_deg - d_deg) <= 1e-6
                    and ch_piv is not None
                    and math.hypot(ch_piv[0] - piv[0], ch_piv[1] - piv[1]) <= 1e-3
                )
                r1_ch = st1.rotations.get(ch)
                chained_rot = (
                    r1_p is not None
                    and r1_ch is not None
                    and abs(r1_p.theta_deg) > 1e-6
                    and abs(getattr(r1_ch, "base_theta_deg", 0.0) - r1_p.theta_deg) <= 1e-4
                )
                if same_rot or chained_rot:
                    use_wc = True
                    break

        wc_flag = "--with-children" if use_wc else "--self-only"
        cmds.append(
            f"rotate_part {p} by {_fmt_num(d_deg)} around {_fmt_num(piv[0])},{_fmt_num(piv[1])} {wc_flag} --over"
        )
        if use_wc:
            desc_list = _unpinned_descendants(p, base_st, anat, fs.id)
            r1_p = st1.rotations.get(p)
            for dp in desc_list:
                cur_th[dp] += d_deg
                if dp != p and r1_p is not None and piv_cur[dp] is not None:
                    r1_dp = st1.rotations.get(dp)
                    if r1_dp is not None and abs(getattr(r1_dp, "base_theta_deg", 0.0) - r1_p.theta_deg) <= 1e-4:
                        # Map child joint pivot from post-parent k1 orientation to post-parent cur_th[p]
                        u_p = _u_for(p)
                        piv_p_k1 = _interpolated_pivot(
                            st0.rotations.get(p), r1_p,
                            st0.transforms[p].tx, st0.transforms[p].ty,
                            st1.transforms[p].tx, st1.transforms[p].ty,
                            st1.transforms[p].tx, st1.transforms[p].ty,
                            u_p,
                        )
                        if piv_p_k1 is not None:
                            unrot = rotate_point(piv_cur[dp][0], piv_cur[dp][1], -r1_p.theta_deg, piv_p_k1)
                            piv_cur[dp] = rotate_point(unrot[0], unrot[1], cur_th[p], piv)
        else:
            cur_th[p] += d_deg

    # M2 segment-level rotation records (if any)
    if lspec is not None:
        all_rot_keys = set(st0.rotations) | set(st1.rotations) | set(base_st.rotations)
        for rk in sorted(all_rot_keys):
            if rk in anat.part_to_idx:
                continue
            seg_id = rk[8:] if rk.startswith("segment:") else rk
            if seg_id not in lspec.segments:
                continue
            s_part = lspec.segments[seg_id].part
            r0 = st0.rotations.get(rk)
            r1 = st1.rotations.get(rk)
            rb = base_st.rotations.get(rk)
            th0 = r0.theta_deg if r0 is not None else 0.0
            th1 = r1.theta_deg if r1 is not None else 0.0
            th_b = rb.theta_deg if rb is not None else 0.0
            u_p = _u_for(s_part)
            d_deg = (th0 + u_p * (th1 - th0)) - th_b
            piv = _interpolated_pivot(
                r0,
                r1,
                st0.transforms[s_part].tx,
                st0.transforms[s_part].ty,
                st1.transforms[s_part].tx,
                st1.transforms[s_part].ty,
                live_tx_ty[s_part][0],
                live_tx_ty[s_part][1],
                u_p,
            )
            if abs(d_deg) > 1e-6 and piv is not None:
                cmds.append(
                    f"rotate_segment {seg_id} by {_fmt_num(d_deg)} around {_fmt_num(piv[0])},{_fmt_num(piv[1])} --over"
                )
    return cmds


def _draft_flat_commands(
    fs: FrameSpec,
    rf0: ResolvedFrame,
    rf1: ResolvedFrame,
    base_rf: ResolvedFrame,
    t: float,
    curve: str,
    arc_lift_px: int,
    diagnostics: List[Dict[str, Any]],
) -> List[str]:
    g0, g1, gb = rf0.grid, rf1.grid, base_rf.grid
    op_b = gb.data >= 0
    if not op_b.any():
        return []
    ys_b, xs_b = np.nonzero(op_b)
    bx, by = int(xs_b.min()), int(ys_b.min())
    bw, bh = int(xs_b.max()) - bx + 1, int(ys_b.max()) - by + 1

    op0 = g0.data >= 0
    op1 = g1.data >= 0
    if op0.any() and op1.any():
        ys0, xs0 = np.nonzero(op0)
        ys1, xs1 = np.nonzero(op1)
        tot_dx = float(xs1.mean() - xs0.mean())
        tot_dy = float(ys1.mean() - ys0.mean())
        base_dx = int(round(float(xs_b.mean() - xs0.mean())))
        base_dy = int(round(float(ys_b.mean() - ys0.mean())))
    else:
        tot_dx, tot_dy, base_dx, base_dy = 0.0, 0.0, 0, 0

    u = _ease_progress(curve, t)
    lift_y = int(round(-4.0 * t * (1.0 - t) * arc_lift_px)) if arc_lift_px != 0 else 0
    dx = int(round(u * tot_dx)) - base_dx
    dy = int(round(u * tot_dy)) + lift_y - base_dy

    cdx = max(-bx, min(gb.width - (bx + bw), dx))
    cdy = max(-by, min(gb.height - (by + bh), dy))
    if cdx != dx or cdy != dy:
        diagnostics.append({
            "level": "warn",
            "code": "arc-lift-clamped",
            "frame": fs.id,
            "message": f"frame {fs.id!r}: clamped flat move ({dx},{dy}) -> ({cdx},{cdy}) to stay in canvas bounds.",
        })
    if cdx == 0 and cdy == 0:
        return []
    return [f"move {bx},{by},{bw},{bh} by {cdx},{cdy}"]


def _resolve_single_frame_state(
    spec: AnimSpec,
    fs: FrameSpec,
    base_rf: ResolvedFrame,
    patch_text: str,
    *,
    f0_rf: Optional[ResolvedFrame] = None,
    prev_frame_ids: Sequence[str] = (),
) -> ResolvedFrame:
    from .vfx_ops import resolve_vfx_ground_context, sequential_prev_frame_ids

    anc_data = getattr(spec, "anchors_data", None)
    token_gy, clamp_gy = resolve_vfx_ground_context(spec, f0_rf if f0_rf is not None else base_rf)
    eff_prev = tuple(prev_frame_ids)
    if not eff_prev:
        for idx_f, cand in enumerate(spec.frames):
            if cand.id == fs.id:
                eff_prev = sequential_prev_frame_ids(spec, idx_f)
                break
    if spec.layers_spec is not None:
        assert base_rf.m2_state is not None
        res = apply_m2_patch(
            base_rf.m2_state,
            patch_text,
            spec.layers_spec,
            fs.id,
            source_file=fs.patch or fs.id,
            anchors_data=anc_data,
            ground_y=token_gy,
            clamp_ground_y=clamp_gy,
            prev_frame_ids=eff_prev,
        )
        st = res.state
        st.base_id = fs.base
        return ResolvedFrame(fs, st.grid, res.changed_pixels, res.commands == 0, m2_state=st)
    if spec.anatomy_spec is not None:
        assert base_rf.m1_state is not None
        anat = spec.anatomy_spec
        m0_masks = {name: (anat.parts_grid == idx) for name, idx in anat.part_to_idx.items()}
        res_m1 = apply_m1_patch(
            base_rf.m1_state,
            patch_text,
            anat,
            {fs.base or "master": base_rf.m1_state},
            fs.id,
            m0_masks=m0_masks,
            source_file=fs.patch or fs.id,
            anchors_data=anc_data,
            ground_y=token_gy,
            clamp_ground_y=clamp_gy,
            prev_frame_ids=eff_prev,
        )
        st_m1 = res_m1.state
        st_m1.base_id = fs.base
        return ResolvedFrame(fs, st_m1.grid, res_m1.changed_pixels, res_m1.commands == 0, m1_state=st_m1)
    res_f = apply_patch(
        base_rf.grid,
        patch_text,
        frame_id=fs.id,
        source_file=fs.patch or fs.id,
        anchors_data=anc_data,
        ground_y=token_gy,
        clamp_ground_y=clamp_gy,
        prev_frame_ids=eff_prev,
    )
    return ResolvedFrame(fs, res_f.grid, res_f.changed_pixels, res_f.commands == 0)


def draft_inbetweens(
    spec_path: str | Path,
    *,
    curve: str = "ease-in-out",
    arc_lift_px: int = 0,
    overwrite: bool = False,
    workspace_root: Optional[str] = None,
) -> Dict[str, Any]:
    """Populate unfilled in-between `.patch` stubs between resolved key poses.

    Returns a summary dict with `drafted_count`, `skipped_nonempty`, `curve`,
    `arc_lift_px`, `frames`, and `diagnostics`.
    """
    if curve not in CURVES:
        raise ValueError(f"unknown curve {curve!r}; choose from: {', '.join(CURVES)}")

    raw_p = Path(spec_path)
    if raw_p.is_dir():
        raw_p = raw_p / "spec.json"
    if not raw_p.exists():
        raise SpecError(f"spec not found: {raw_p}")

    w_root, standalone = _establish_root_with_standalone_fallback(raw_p, workspace_root)
    p_entry, res_dir = verify_entry_contained(raw_p, w_root, err_cls=SpecError)

    spec = load_spec(str(p_entry), workspace_root=workspace_root)

    # Contain every `.patch` path strictly inside `res_dir` and `w_root` (no `../`, no symlinks/junctions)
    patch_paths: Dict[str, Path] = {}
    for fs in spec.frames:
        if fs.patch is not None:
            patch_paths[fs.id] = resolve_contained_file(
                res_dir, fs.patch, res_dir, w_root, max_leading_up=0, err_cls=SpecError
            )

    # Optional choreography.json for secondary_lag / pinned_anchor hints
    choreo_obj: Optional[Dict[str, Any]] = None
    choreo_rel = spec.choreography or ("choreography.json" if (res_dir / "choreography.json").exists() else None)
    if choreo_rel is not None:
        bound_ch = spec.sprite_root if spec.sprite_root is not None else res_dir
        max_up_ch = 0 if standalone else 2
        if not standalone and not res_dir.is_relative_to(bound_ch):
            bound_ch = res_dir
        choreo_p = resolve_contained_file(res_dir, choreo_rel, bound_ch, w_root, max_leading_up=max_up_ch, err_cls=SpecError)
        choreo_obj = load_choreography(
            choreo_p,
            anatomy_spec=spec.anatomy_spec,
            valid_frame_ids={fs.id for fs in spec.frames},
        )

    resolved = resolve_frames(spec)
    rf_by_id: Dict[str, ResolvedFrame] = {rf.spec.id: rf for rf in resolved}

    # Check unfilled key status directly from patch content
    key_ids = [fs.id for fs in spec.frames if fs.kind == "key"]
    key_unfilled: Dict[str, bool] = {}
    for kid in key_ids:
        kfs = rf_by_id[kid].spec
        if kfs.patch is not None:
            key_unfilled[kid] = _is_patch_unfilled(patch_paths[kid].read_text(encoding="utf-8"))
        else:
            key_unfilled[kid] = False

    secondary_parts: Set[str] = set()
    pinned_parts: Set[str] = set()
    beat_secondary: Dict[str, Set[str]] = {}
    if choreo_obj is not None:
        for pref, role in choreo_obj["part_roles"].items():
            expanded = _expand_part_refs([pref], spec.anatomy_spec)
            if role == "secondary_lag":
                secondary_parts.update(expanded)
            elif role in ("pinned_anchor", "quiet"):
                pinned_parts.update(expanded)
        for beat in choreo_obj["beats"]:
            if beat.get("secondary_lag"):
                beat_secondary[beat["frame_id"]] = _expand_part_refs(beat["secondary_lag"], spec.anatomy_spec)

    diagnostics: List[Dict[str, Any]] = []
    # Map each inbetween frame to its flanking keys (k0_id, k1_id)
    gap_assign: Dict[str, Optional[Tuple[str, str]]] = {}
    gap_members: Dict[Tuple[str, str], List[str]] = {}
    for idx, fs in enumerate(spec.frames):
        if fs.kind != "inbetween":
            continue
        k0_id: Optional[str] = None
        k1_id: Optional[str] = None
        if fs.between is not None:
            if len(fs.between) != 2 or fs.between[0] not in rf_by_id or fs.between[1] not in rf_by_id:
                diagnostics.append({
                    "level": "warn",
                    "code": "invalid-between-ref",
                    "frame": fs.id,
                    "message": f"inbetween {fs.id!r} has invalid 'between' reference {fs.between!r}.",
                })
                gap_assign[fs.id] = None
                continue
            k0_id, k1_id = fs.between[0], fs.between[1]
        else:
            for j in range(idx - 1, -1, -1):
                if spec.frames[j].kind == "key":
                    k0_id = spec.frames[j].id
                    break
            for j in range(idx + 1, len(spec.frames)):
                if spec.frames[j].kind == "key":
                    k1_id = spec.frames[j].id
                    break
            if k1_id is None and spec.loop and spec.direction != "pingpong" and key_ids:
                k1_id = key_ids[0]
            if k0_id is None or k1_id is None:
                diagnostics.append({
                    "level": "warn",
                    "code": "unclosed-gap",
                    "frame": fs.id,
                    "message": f"inbetween {fs.id!r} has no closing key frame to interpolate toward.",
                })
                gap_assign[fs.id] = None
                continue
        pair = (k0_id, k1_id)
        gap_assign[fs.id] = pair
        gap_members.setdefault(pair, []).append(fs.id)

    # Cyclic loop closing checks
    if spec.loop and spec.direction != "pingpong":
        if len(key_ids) == 1 and any(fs.kind == "inbetween" for fs in spec.frames):
            diagnostics.append({
                "level": "warn",
                "code": "single-key-loop",
                "frame": key_ids[0],
                "message": f"cyclic spec has only 1 key ({key_ids[0]!r}); cannot compute closing gap motion.",
            })
        elif len(key_ids) >= 2:
            first_kid, last_kid = key_ids[0], key_ids[-1]
            if key_unfilled.get(last_kid, False):
                diagnostics.append({
                    "level": "warn",
                    "code": "unfilled-closing-key",
                    "frame": last_kid,
                    "message": f"cyclic spec closing key {last_kid!r} has an unfilled patch; closing gap cannot be drafted.",
                })
            elif (last_kid, first_kid) not in gap_members and not np.array_equal(
                rf_by_id[last_kid].grid.data, rf_by_id[first_kid].grid.data
            ):
                diagnostics.append({
                    "level": "warn",
                    "code": "missing-closing-gap",
                    "frame": last_kid,
                    "message": f"cyclic spec has an unhandled gap from closing key {last_kid!r} to {first_kid!r} with no closing in-between stubs.",
                })

    drafted_count = 0
    skipped_nonempty = 0
    frame_reports: List[Dict[str, Any]] = []
    warned_unfilled_keys: Set[str] = set()

    for fs in spec.frames:
        if fs.kind != "inbetween":
            continue
        pair = gap_assign.get(fs.id)
        if pair is None:
            frame_reports.append({
                "id": fs.id, "between": fs.between, "base": fs.base, "patch": fs.patch,
                "status": "skipped_diagnostic", "t": None, "u": None, "commands": [],
            })
            continue

        k0_id, k1_id = pair
        members = gap_members[pair]
        pos = members.index(fs.id)
        n_gap = len(members)
        t_val = (pos + 1) / float(n_gap + 1)
        u_val = _ease_progress(curve, t_val)

        if fs.patch is None:
            diagnostics.append({
                "level": "warn",
                "code": "missing-inbetween-patch",
                "frame": fs.id,
                "message": f"inbetween {fs.id!r} has no 'patch' path in spec.json.",
            })
            frame_reports.append({
                "id": fs.id, "between": [k0_id, k1_id], "base": fs.base, "patch": None,
                "status": "skipped_diagnostic", "t": round(t_val, 4), "u": round(u_val, 4), "commands": [],
            })
            continue

        target_p = patch_paths[fs.id]
        existing_txt = target_p.read_text(encoding="utf-8")
        if not overwrite and not _is_patch_unfilled(existing_txt):
            skipped_nonempty += 1
            frame_reports.append({
                "id": fs.id, "between": [k0_id, k1_id], "base": fs.base, "patch": fs.patch,
                "status": "skipped_nonempty", "t": round(t_val, 4), "u": round(u_val, 4), "commands": [],
            })
            continue

        if key_unfilled.get(k0_id, False) or key_unfilled.get(k1_id, False):
            bad_k = k1_id if key_unfilled.get(k1_id, False) else k0_id
            if bad_k not in warned_unfilled_keys and not (
                spec.loop and spec.direction != "pingpong" and len(key_ids) >= 2 and bad_k == key_ids[-1]
            ):
                diagnostics.append({
                    "level": "warn",
                    "code": "unfilled-flanking-key",
                    "frame": bad_k,
                    "message": f"flanking key {bad_k!r} has an unfilled patch; skipping inbetween {fs.id!r}.",
                })
                warned_unfilled_keys.add(bad_k)
            frame_reports.append({
                "id": fs.id, "between": [k0_id, k1_id], "base": fs.base, "patch": fs.patch,
                "status": "skipped_diagnostic", "t": round(t_val, 4), "u": round(u_val, 4), "commands": [],
            })
            continue

        if fs.base not in rf_by_id:
            diagnostics.append({
                "level": "warn",
                "code": "missing-base-frame",
                "frame": fs.id,
                "message": f"inbetween {fs.id!r} references missing base {fs.base!r}.",
            })
            frame_reports.append({
                "id": fs.id, "between": [k0_id, k1_id], "base": fs.base, "patch": fs.patch,
                "status": "skipped_diagnostic", "t": round(t_val, 4), "u": round(u_val, 4), "commands": [],
            })
            continue

        rf0, rf1, base_rf = rf_by_id[k0_id], rf_by_id[k1_id], rf_by_id[fs.base]
        if spec.anatomy_spec is not None:
            gap_lag = secondary_parts | beat_secondary.get(k0_id, set()) | beat_secondary.get(k1_id, set())
            lag_offset = min(0.2, 0.5 / float(n_gap + 1))
            cmds = _draft_rigged_commands(
                spec, fs, rf0, rf1, base_rf, t_val, curve, arc_lift_px,
                gap_lag, pinned_parts, lag_offset, diagnostics,
            )
        else:
            cmds = _draft_flat_commands(fs, rf0, rf1, base_rf, t_val, curve, arc_lift_px, diagnostics)

        if not cmds:
            diagnostics.append({
                "level": "warn",
                "code": "no-transform-delta",
                "frame": fs.id,
                "message": f"inbetween {fs.id!r} ({k0_id} -> {k1_id}) has zero interpolatable transform/move delta.",
            })
            frame_reports.append({
                "id": fs.id, "between": [k0_id, k1_id], "base": fs.base, "patch": fs.patch,
                "status": "skipped_diagnostic", "t": round(t_val, 4), "u": round(u_val, 4), "commands": [],
            })
            continue

        if is_symlink_or_junction(target_p):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction {target_p}",
                code="path-escapes-trusted-root",
            )
        header = (
            f"# drafted by pixelsmith anim draft (curve={curve}, t={_fmt_num(t_val)}, u={_fmt_num(u_val)}, arc_lift_px={arc_lift_px})\n"
            f"# between {k0_id} -> {k1_id} (base={fs.base})\n"
        )
        patch_text = header + "\n".join(cmds) + "\n"
        target_p.write_text(patch_text, encoding="utf-8")
        # Keep in-memory resolved state current so chained in-betweens (`base: f0_1`) compose accurately
        rf_by_id[fs.id] = _resolve_single_frame_state(
            spec,
            fs,
            base_rf,
            patch_text,
            f0_rf=resolved[0] if resolved else None,
        )
        drafted_count += 1
        frame_reports.append({
            "id": fs.id,
            "between": [k0_id, k1_id],
            "base": fs.base,
            "patch": fs.patch,
            "status": "drafted",
            "t": round(t_val, 4),
            "u": round(u_val, 4),
            "commands": cmds,
        })

    return {
        "spec": str(p_entry),
        "curve": curve,
        "arc_lift_px": int(arc_lift_px),
        "overwrite": bool(overwrite),
        "drafted_count": drafted_count,
        "skipped_nonempty": skipped_nonempty,
        "frames": frame_reports,
        "diagnostics": diagnostics,
    }
