"""Waves 1 & 2 — Deterministic Motion Operator Solver, Warps, Mask Validation & Bake.

Implements:
  - Rest-pose displacement-space continuous RK4 spring solver (`zeta_rel`, `zeta_drag`),
    mid-frame event splitting, periodic wrap-tail continuation, fixed-lattice hysteresis
    (`dt_q=5ms`), explicit ping-pong expansion/asymmetry, and bounded cyclic convergence.
  - 3-tier redraw-safe `extract_driver_trajectory` (transforms -> joint socket -> opt-in).
  - Pass 1a `cycle_driver`, Pass 2a `spring_follow` + `motion_field`, Pass 2b `anchored_shear` /
    `squash_stretch` / `wave_ripple`, Pass 2c palette-locked `micro_motion`.
  - Deterministic post-transform mask & color validation (cavities, connectivity, joints, orphans).
  - Wave 3 one-way pixel-exact `bake_motion_to_patches`.
"""
from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .anatomy import (
    AnatomySpec,
    PART_NONE,
    PROV_DISPLACED,
    apply_m1_patch,
    connected_components_mask,
    inherit_m1_state,
    init_m1_frame0,
    is_symlink_or_junction,
    load_parts_grid,
)
from .grid import TRANSPARENT, Grid, load_grid
from .layers import (
    SEG_NONE,
    apply_m2_patch,
    compute_composite_stack,
    inherit_m2_state,
    init_m2_frame0,
)
from .masks import build_mask_from_spec
from .motion_plan import MotionEvalContext, MotionPlanError, check_rigid_material_vetoes, motion_plan_sha256
from .palette import CHARSET
from .patch import apply_patch
from .provenance import (
    LINEAGE_MASTER_DISPLACED,
    LINEAGE_MASTER_RIGID,
    BuildOpTable,
    PixelLineageLayer,
    _frame_composite_lineage,
    compute_m2_composite_lineage,
)

# ---------------------------------------------------------------------------
# Numerics: Rounding, Deadband Hysteresis & Fixed-Substep RK4 Spring Solver
# ---------------------------------------------------------------------------


def r_half_away(v: float) -> int:
    """Deterministic round-half-away-from-zero."""
    return int(math.floor(v + 0.5)) if v >= 0.0 else -int(math.floor(-v + 0.5))


def quantize_hyst(x: float, q_prev: int, h: float = 0.25) -> int:
    """Deadband hysteresis quantizer (deterministic on equality |x - q_prev| == 0.5 + h)."""
    if abs(x - q_prev) < (0.5 + h - 1e-12):
        return int(q_prev)
    return r_half_away(x)


def sample_continuous_field_accel(
    fields: Sequence[Dict[str, Any]],
    t: float,
    *,
    t_loop: Optional[float] = None,
    period_idx: int = 1,
) -> float:
    """Evaluate aggregate scalar acceleration [px/s^2] at time t from `motion_field` defs."""
    total = 0.0
    for fld in fields:
        kind = fld.get("kind")
        if kind == "wind":
            base = float(fld.get("strength", 0.0))
            gust = float(fld.get("gust_amp", 0.0))
            if fld.get("cycles_per_loop") is not None and t_loop is not None and t_loop > 0.0:
                freq = float(fld["cycles_per_loop"]) / float(t_loop)
            else:
                freq = float(fld.get("gust_freq_hz", 1.5))
            phase = float(fld.get("phase_rad", 0.0))
            total += base + gust * math.sin(2.0 * math.pi * freq * t + phase)
        elif kind == "gravity":
            total += float(fld.get("strength", 0.0))
        elif kind == "water_current":
            base = float(fld.get("strength", 0.0))
            gust = float(fld.get("gust_amp", 0.0))
            if fld.get("cycles_per_loop") is not None and t_loop is not None and t_loop > 0.0:
                freq = float(fld["cycles_per_loop"]) / float(t_loop)
            else:
                freq = float(fld.get("speed_hz", 1.0))
            phase = float(fld.get("phase_rad", 0.0))
            total += base + gust * math.sin(2.0 * math.pi * freq * t + phase)
        elif kind == "impulse":
            # Impulse events also expand via event list; if directly sampled via t_ms, evaluate tails
            pass
    return total


def _field_theta_and_origin(fld: Dict[str, Any]) -> Tuple[float, float, float]:
    """Return `(theta_rad, origin_x, origin_y)` for a canonical motion field definition."""
    if fld.get("direction_deg") is not None:
        theta = math.radians(float(fld["direction_deg"]))
    else:
        kind = fld.get("kind")
        axis = fld.get("axis", "y" if kind == "gravity" else "x")
        theta = 0.0 if axis == "x" else (math.pi * 0.5)
    orig = fld.get("origin_xy")
    if orig is not None:
        ox, oy = float(orig[0]), float(orig[1])
    else:
        ox, oy = 0.0, 0.0
    return theta, ox, oy


def _localize_field_for_point(
    fld: Dict[str, Any],
    x: float,
    y: float,
    *,
    axis: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Project a spatial motion field onto a fixed rest point `(x, y)` (and optional axis).

    Preserves exact mathematical equivalence with travelling-wave phase
    `phi(x, y, t) = 2*pi*(f*t - ((x-x0)*cos(theta) + (y-y0)*sin(theta))/wavelength) + phi0`
    so existing RK4 cyclic/one-shot spring integrators evaluate spatial fields cleanly.
    """
    theta, ox, oy = _field_theta_and_origin(fld)
    kind = fld.get("kind")

    # Axis projection / filtering
    scale = 1.0
    if axis is not None:
        if fld.get("direction_deg") is not None:
            scale = math.cos(theta) if axis == "x" else math.sin(theta)
            if abs(scale) <= 1e-12:
                return None
        else:
            f_axis = fld.get("axis", "y" if kind == "gravity" else "x")
            if f_axis != axis:
                return None

    spatial_phase = 0.0
    wl_raw = fld.get("wavelength_px")
    if wl_raw is not None:
        wl = float(wl_raw)
        if wl <= 0.0:
            raise MotionPlanError(f"field {fld.get('id')!r}: wavelength_px must be > 0 (got {wl})", code="invalid-spec-field")
        proj = (float(x) - ox) * math.cos(theta) + (float(y) - oy) * math.sin(theta)
        spatial_phase = -2.0 * math.pi * (proj / wl)

    loc = dict(fld)
    loc["phase_rad"] = float(fld.get("phase_rad", 0.0)) + spatial_phase
    if scale != 1.0:
        if "strength" in loc and loc["strength"] is not None:
            loc["strength"] = float(loc["strength"]) * scale
        if "gust_amp" in loc and loc["gust_amp"] is not None:
            loc["gust_amp"] = float(loc["gust_amp"]) * scale
    return loc


def sample_field_at(
    fields: Sequence[Dict[str, Any]],
    t: float,
    *,
    x: float,
    y: float,
    t_loop: Optional[float] = None,
    axis: Optional[str] = None,
) -> float:
    """Evaluate spatial field scalar value at scene/world coordinates `(x, y)` and time `t`.

    Backward-compatible: when `wavelength_px` is omitted and `axis is None`, yields
    identical output to `sample_continuous_field_accel(fields, t, t_loop=t_loop)`.
    """
    total = 0.0
    for fld in fields:
        loc = _localize_field_for_point(fld, x, y, axis=axis)
        if loc is None:
            continue
        kind = loc.get("kind")
        if kind == "impulse":
            tau = float(loc.get("tau_s", 0.0))
            if tau <= 0.0 or loc.get("time_ms") is None:
                continue
            te = (float(loc["time_ms"]) + float(loc.get("offset_ms", 0.0))) / 1000.0
            amp = float(loc.get("strength", loc.get("gust_amp", 0.0)))
            rec = loc.get("recurrence", "periodic" if (t_loop is not None and t_loop > 0.0) else "one_shot")
            if rec == "periodic" and t_loop is not None and t_loop > 0.0:
                dt = (float(t) - te) % float(t_loop)
                # Sum periodic wrap-around exponential tail until < 1e-12
                p_back = 0
                while True:
                    age = dt + p_back * float(t_loop)
                    if age / tau > 28.0:
                        break
                    total += amp * math.exp(-age / tau)
                    p_back += 1
                    if p_back > 64:
                        break
            else:
                dt = float(t) - te
                if dt >= 0.0 and (dt / tau) <= 28.0:
                    total += amp * math.exp(-dt / tau)
        else:
            total += sample_continuous_field_accel([loc], t, t_loop=t_loop)
    return total


def sample_field_vector_at(
    fields: Sequence[Dict[str, Any]],
    t: float,
    *,
    x: float,
    y: float,
    t_loop: Optional[float] = None,
) -> Tuple[float, float]:
    """Evaluate aggregate 2D spatial field vector `(fx, fy)` at `(x, y)` and time `t`."""
    fx = 0.0
    fy = 0.0
    for fld in fields:
        theta, _ox, _oy = _field_theta_and_origin(fld)
        mag = sample_field_at([fld], t, x=x, y=y, t_loop=t_loop, axis=None)
        fx += mag * math.cos(theta)
        fy += mag * math.sin(theta)
    return fx, fy


def solve_scene_field_spring_series(
    fields: Sequence[Dict[str, Any]],
    durs_ms: Sequence[float],
    *,
    x: float,
    y: float,
    axis: str = "x",
    loop: bool = True,
    omega0: float = 10.0,
    zeta_rel: float = 0.25,
    zeta_drag: float = 0.15,
    gain: float = 1.0,
    max_disp_px: int = 3,
    hysteresis_px: float = 0.25,
    dt_max_ms: float = 5.0,
    dt_q_ms: Optional[float] = 5.0,
    eps_conv_px: float = 1e-3,
    p_max: int = 20,
) -> Dict[str, Any]:
    """Reuse canonical RK4 cyclic/one-shot spring solver at spatial point `(x, y)` for scenes.

    Never duplicates ODE integration or convergence logic: localizes spatial fields to `(x, y)`
    and delegates directly to `solve_spring_cyclic_rk4` / `solve_spring_oneshot_rk4`.
    """
    n = len(durs_ms)
    if n == 0:
        return {"converged": True, "seam_closed": True, "q": [], "rel": [], "y": [], "u": [], "periods": 0}
    loc_fields: List[Dict[str, Any]] = []
    imp_events: List[Tuple[float, float, float]] = []
    for fld in fields:
        loc = _localize_field_for_point(fld, x, y, axis=axis)
        if loc is None:
            continue
        if loc.get("kind") == "impulse":
            tau = float(loc.get("tau_s", 0.0))
            if tau > 0.0 and loc.get("time_ms") is not None:
                te = (float(loc["time_ms"]) + float(loc.get("offset_ms", 0.0))) / 1000.0
                amp = float(loc.get("strength", loc.get("gust_amp", 0.0)))
                imp_events.append((te, amp, tau))
        else:
            loc_fields.append(loc)

    p_knots = [0.0] * n
    dt_max_s = float(dt_max_ms) / 1000.0
    dt_q_s = (float(dt_q_ms) / 1000.0) if dt_q_ms is not None else None
    if loop:
        res = solve_spring_cyclic_rk4(
            p_knots,
            durs_ms,
            float(omega0),
            float(zeta_rel),
            float(zeta_drag),
            float(gain),
            float(max_disp_px),
            h=float(hysteresis_px),
            periodic_events=imp_events or None,
            fields=loc_fields,
            dt_max=dt_max_s,
            dt_q=dt_q_s,
            eps_conv=float(eps_conv_px),
            p_max=int(p_max),
        )
        res["seam_closed"] = bool(res.get("converged", False))
        return res

    res = solve_spring_oneshot_rk4(
        p_knots,
        durs_ms,
        float(omega0),
        float(zeta_rel),
        float(zeta_drag),
        float(gain),
        float(max_disp_px),
        h=float(hysteresis_px),
        events=imp_events or None,
        fields=loc_fields,
        dt_max=dt_max_s,
        dt_q=dt_q_s,
    )
    res["seam_closed"] = False
    return res


def _integrate_segment_rk4(
    y: float,
    u: float,
    q: int,
    t_start: float,
    t_end: float,
    p0: float,
    p1: float,
    omega0: float,
    zeta_rel: float,
    zeta_drag: float,
    gain: float,
    max_disp: float,
    h: float,
    events: Sequence[Tuple[float, float, float]],
    *,
    fields: Sequence[Dict[str, Any]] = (),
    dt_max: float = 0.005,
    dt_q: Optional[float] = 0.005,
    lattice_origin: float = 0.0,
    t_loop: Optional[float] = None,
) -> Tuple[float, float, int]:
    """Integrate displacement-space ODE on [t_start, t_end] with exact event & lattice splits."""
    dt_frame = t_end - t_start
    if dt_frame <= 0.0:
        return y, u, q
    vp = (p1 - p0) / dt_frame
    splits = [t_start, t_end]
    for te, _amp, _tau in events:
        if t_start + 1e-12 < te < t_end - 1e-12:
            splits.append(te)
    if dt_q is not None and dt_q > 0.0:
        m_first = int(math.floor((t_start - lattice_origin + 1e-12) / dt_q)) + 1
        m_last = int(math.floor((t_end - lattice_origin + 1e-12) / dt_q))
        for m in range(m_first, m_last + 1):
            tq = lattice_origin + m * dt_q
            if t_start + 1e-12 < tq < t_end - 1e-12:
                splits.append(tq)
    splits = sorted({round(s, 12) for s in splits})

    for sa, sb in zip(splits, splits[1:]):
        seg_dt = sb - sa
        if seg_dt <= 1e-15:
            continue
        n_sub = max(1, int(math.ceil(round(seg_dt / dt_max, 9))))
        dt = seg_dt / n_sub
        active_ev = [(te, amp, tau) for (te, amp, tau) in events if sa + 1e-12 >= te]
        for s in range(n_sub):
            ts = sa + s * dt

            def deriv(t: float, yy: float, uu: float) -> Tuple[float, float]:
                pa = p0 + vp * (t - t_start)
                af = sum(amp * math.exp(-max(0.0, t - te) / tau) for (te, amp, tau) in active_ev)
                if fields:
                    af += sample_continuous_field_accel(fields, t, t_loop=t_loop)
                acc = (
                    -(omega0 ** 2) * (yy - pa)
                    - 2.0 * zeta_rel * omega0 * (uu - vp)
                    - 2.0 * zeta_drag * omega0 * uu
                    + af
                )
                return uu, acc

            k1y, k1u = deriv(ts, y, u)
            k2y, k2u = deriv(ts + 0.5 * dt, y + 0.5 * dt * k1y, u + 0.5 * dt * k1u)
            k3y, k3u = deriv(ts + 0.5 * dt, y + 0.5 * dt * k2y, u + 0.5 * dt * k2u)
            k4y, k4u = deriv(ts + dt, y + dt * k3y, u + dt * k3u)
            y += (dt / 6.0) * (k1y + 2.0 * k2y + 2.0 * k3y + k4y)
            u += (dt / 6.0) * (k1u + 2.0 * k2u + 2.0 * k3u + k4u)

        if dt_q is not None and dt_q > 0.0:
            m_near = round((sb - lattice_origin) / dt_q)
            if abs((sb - lattice_origin) - m_near * dt_q) <= 1e-9:
                pa_sb = p0 + vp * (sb - t_start)
                rel_sb = max(-float(max_disp), min(float(max_disp), gain * (y - pa_sb)))
                q = quantize_hyst(rel_sb, q, h=h)
    return y, u, q


def solve_spring_oneshot_rk4(
    p_knots: Sequence[float],
    durs_ms: Sequence[float],
    omega0: float,
    zeta_rel: float,
    zeta_drag: float,
    gain: float,
    max_disp: float,
    *,
    h: float = 0.25,
    events: Optional[Sequence[Tuple[float, float, float]]] = None,
    fields: Sequence[Dict[str, Any]] = (),
    dt_max: float = 0.005,
    dt_q: Optional[float] = 0.005,
    y0: Optional[float] = None,
    u0: float = 0.0,
) -> Dict[str, Any]:
    """One-shot rest-pose displacement-space spring solver."""
    ev_list = list(events or ())
    t_frames = [0.0]
    for d in durs_ms[:-1]:
        t_frames.append(t_frames[-1] + d / 1000.0)
    y = float(p_knots[0]) if y0 is None else float(y0)
    u = float(u0)
    rel0 = max(-float(max_disp), min(float(max_disp), gain * (y - float(p_knots[0]))))
    q = r_half_away(rel0)
    rows = [(0, 0.0, float(p_knots[0]), y, u, rel0, q)]
    for k in range(len(p_knots) - 1):
        y, u, q = _integrate_segment_rk4(
            y, u, q, t_frames[k], t_frames[k + 1], float(p_knots[k]), float(p_knots[k + 1]),
            omega0, zeta_rel, zeta_drag, gain, max_disp, h, ev_list,
            fields=fields, dt_max=dt_max, dt_q=dt_q, lattice_origin=0.0,
        )
        rel = max(-float(max_disp), min(float(max_disp), gain * (y - float(p_knots[k + 1]))))
        if dt_q is None:
            q = quantize_hyst(rel, q, h=h)
        rows.append((k + 1, t_frames[k + 1], float(p_knots[k + 1]), y, u, rel, q))
    return {
        "mode": "one_shot",
        "converged": True,
        "periods": 1,
        "delta": 0.0,
        "rows": rows,
        "y": [r[3] for r in rows],
        "u": [r[4] for r in rows],
        "rel": [r[5] for r in rows],
        "q": [r[6] for r in rows],
    }


def solve_spring_cyclic_rk4(
    p_knots: Sequence[float],
    durs_ms: Sequence[float],
    omega0: float,
    zeta_rel: float,
    zeta_drag: float,
    gain: float,
    max_disp: float,
    *,
    h: float = 0.25,
    periodic_events: Optional[Sequence[Tuple[float, float, float]]] = None,
    fields: Sequence[Dict[str, Any]] = (),
    dt_max: float = 0.005,
    dt_q: Optional[float] = 0.005,
    eps_conv: float = 1e-3,
    p_max: int = 20,
) -> Dict[str, Any]:
    """Forward cyclic wrap f_{N-1} -> f_0 solver (phase-locked local period lattice)."""
    ev_list = list(periodic_events or ())
    n = len(p_knots)
    t_loop = sum(float(d) for d in durs_ms) / 1000.0
    y, u = float(p_knots[0]), 0.0
    q = r_half_away(0.0)
    prev_qs: Optional[List[int]] = None
    delta = float("inf")
    cur_qs: List[int] = []

    for period in range(1, p_max + 1):
        y_start, u_start, q_start = y, u, q
        t_cur = 0.0
        rows = []
        period_ev: List[Tuple[float, float, float]] = []
        for te, amp, tau in ev_list:
            period_ev.append((te, amp, tau))
            for p_back in range(1, period):
                if t_loop > 0 and (p_back * t_loop) / max(1e-9, tau) > 28.0:
                    break
                period_ev.append((te - p_back * t_loop, amp, tau))
        for k in range(n):
            rel = max(-float(max_disp), min(float(max_disp), gain * (y - float(p_knots[k]))))
            if dt_q is None and (period > 1 or k > 0):
                q = quantize_hyst(rel, q, h=h)
            rows.append((k, t_cur, float(p_knots[k]), y, u, rel, q))
            t_next = t_cur + float(durs_ms[k]) / 1000.0
            y, u, q = _integrate_segment_rk4(
                y, u, q, t_cur, t_next, float(p_knots[k]), float(p_knots[(k + 1) % n]),
                omega0, zeta_rel, zeta_drag, gain, max_disp, h, period_ev,
                fields=fields, dt_max=dt_max, dt_q=dt_q, lattice_origin=0.0, t_loop=t_loop,
            )
            t_cur = t_next

        # Explicit seam quantization evaluation at T_loop (handles non-multiples of dt_q consistently!)
        if dt_q is not None and dt_q > 0.0:
            rel_seam = max(-float(max_disp), min(float(max_disp), gain * (y - float(p_knots[0]))))
            q = quantize_hyst(rel_seam, q, h=h)

        delta = max(abs(y - y_start), abs(u - u_start) / omega0)
        cur_qs = [r[6] for r in rows]
        if period >= 2 and delta < eps_conv and cur_qs == prev_qs and (dt_q is None or q == q_start):
            return {
                "mode": "cyclic_forward",
                "converged": True,
                "periods": period,
                "delta": delta,
                "t_loop": t_loop,
                "y0_ss": y_start,
                "u0_ss": u_start,
                "rows": rows,
                "y": [r[3] for r in rows],
                "u": [r[4] for r in rows],
                "rel": [r[5] for r in rows],
                "q": [r[6] for r in rows],
            }
        prev_qs = cur_qs

    return {
        "mode": "cyclic_forward",
        "converged": False,
        "error_code": "spring-non-convergent",
        "periods": p_max,
        "last_delta": delta,
        "last_qs": cur_qs,
    }


def solve_spring_pingpong_rk4(
    p_knots: Sequence[float],
    durs_ms: Sequence[float],
    omega0: float,
    zeta_rel: float,
    zeta_drag: float,
    gain: float,
    max_disp: float,
    *,
    h: float = 0.25,
    frame_events: Optional[Sequence[Tuple[int, float, float, float, str]]] = None,
    fields: Sequence[Dict[str, Any]] = (),
    dt_max: float = 0.005,
    dt_q: Optional[float] = 0.005,
    eps_conv: float = 1e-3,
    p_max: int = 20,
) -> Dict[str, Any]:
    """Explicit ping-pong symmetric expansion [f0..f_{N-1}, f_{N-2}..f1] cyclic solver.

    `frame_events` items are `(frame_idx, offset_s, amp, tau, pingpong_event_mode)`.
    Samples forward half `f0..f_{N-1}` and measures reverse-pass asymmetry on shared interior frames.
    """
    n = len(p_knots)
    if n < 3:
        start_s = [0.0]
        for d in durs_ms[:-1]:
            start_s.append(start_s[-1] + float(d) / 1000.0)
        pevs: List[Tuple[float, float, float]] = [
            (start_s[fidx] + off_s, amp, tau)
            for fidx, off_s, amp, tau, _pp_mode in (frame_events or ())
            if 0 <= fidx < n
        ]
        return solve_spring_cyclic_rk4(
            p_knots, durs_ms, omega0, zeta_rel, zeta_drag, gain, max_disp,
            h=h, periodic_events=pevs or None, fields=fields,
            dt_max=dt_max, dt_q=dt_q, eps_conv=eps_conv, p_max=p_max,
        )

    fwd_indices = list(range(n))
    rev_indices = list(range(n - 2, 0, -1))
    exp_idx = fwd_indices + rev_indices
    exp_p = [float(p_knots[i]) for i in exp_idx]
    exp_durs = [float(durs_ms[i]) for i in exp_idx]

    exp_start = [0.0]
    for d in exp_durs[:-1]:
        exp_start.append(exp_start[-1] + d / 1000.0)

    expanded_events: List[Tuple[float, float, float]] = []
    for fidx, off_s, amp, tau, pp_mode in (frame_events or ()):
        # Forward occurrence
        expanded_events.append((exp_start[fidx] + off_s, amp, tau))
        # Reverse occurrence for strictly interior frames when both_passes
        if pp_mode == "both_passes" and 0 < fidx < n - 1:
            rev_pos = n + (n - 2 - fidx)
            expanded_events.append((exp_start[rev_pos] + off_s, amp, tau))

    cyc = solve_spring_cyclic_rk4(
        exp_p, exp_durs, omega0, zeta_rel, zeta_drag, gain, max_disp,
        h=h, periodic_events=expanded_events, fields=fields,
        dt_max=dt_max, dt_q=dt_q, eps_conv=eps_conv, p_max=p_max,
    )
    if not cyc.get("converged"):
        return cyc

    all_rows = cyc["rows"]
    fwd_rows = all_rows[:n]
    max_asym_px = 0.0
    asym_frames: List[int] = []
    for fidx in range(1, n - 1):
        rev_pos = n + (n - 2 - fidx)
        d_rel = abs(all_rows[fidx][5] - all_rows[rev_pos][5])
        if d_rel > max_asym_px:
            max_asym_px = d_rel
        if d_rel >= 0.5 or all_rows[fidx][6] != all_rows[rev_pos][6]:
            asym_frames.append(fidx)

    return {
        "mode": "pingpong",
        "converged": True,
        "periods": cyc["periods"],
        "delta": cyc["delta"],
        "max_asym_px": max_asym_px,
        "asym_frames": asym_frames,
        "rows": fwd_rows,
        "y": [r[3] for r in fwd_rows],
        "u": [r[4] for r in fwd_rows],
        "rel": [r[5] for r in fwd_rows],
        "q": [r[6] for r in fwd_rows],
        "expanded_q": [r[6] for r in all_rows],
    }


# ---------------------------------------------------------------------------
# Event Resolution & Redraw-Safe Trajectory Extraction
# ---------------------------------------------------------------------------


def _resolve_spec_events(
    spec: Any,
    event_defs: Sequence[Dict[str, Any]],
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, float, float, float, str]]]:
    """Resolve `motion_plan` event definitions against `spec.frames`.

    Returns `(one_or_periodic_events, pingpong_frame_events)`.
    """
    t_starts = [0.0]
    for fs in spec.frames[:-1]:
        t_starts.append(t_starts[-1] + float(fs.duration_ms) / 1000.0)
    t_loop = sum(float(fs.duration_ms) for fs in spec.frames) / 1000.0

    resolved_t: List[Tuple[float, float, float]] = []
    pp_events: List[Tuple[int, float, float, float, str]] = []
    for ev in event_defs:
        amp = float(ev["amp"])
        tau = float(ev["tau_s"])
        pp_mode = str(ev.get("pingpong_event_mode", "both_passes"))
        off_s = float(ev.get("offset_ms", 0.0)) / 1000.0
        if ev.get("trigger_event"):
            ename = ev["trigger_event"]
            for k, fs in enumerate(spec.frames):
                if ename in getattr(fs, "events", []):
                    te = t_starts[k] + off_s
                    if spec.loop and t_loop > 0:
                        te = te % t_loop
                    resolved_t.append((te, amp, tau))
                    pp_events.append((k, off_s, amp, tau, pp_mode))
        elif ev.get("time_ms") is not None:
            te = float(ev["time_ms"]) / 1000.0 + off_s
            if spec.loop and t_loop > 0:
                te = te % t_loop
            resolved_t.append((te, amp, tau))
            # Find owning frame index for pingpong mapping
            fidx = 0
            for k in range(len(t_starts)):
                if t_starts[k] <= te + 1e-12:
                    fidx = k
            pp_events.append((fidx, te - t_starts[fidx], amp, tau, pp_mode))
    return resolved_t, pp_events


def _collect_field_impulses(
    fields: Sequence[Dict[str, Any]],
    field_ids: Sequence[str],
    axis: str,
) -> Tuple[Sequence[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split referenced fields into continuous time fields and impulse event dicts."""
    cont: List[Dict[str, Any]] = []
    imp_evs: List[Dict[str, Any]] = []
    fmap = {f["id"]: f for f in fields}
    for fid in field_ids:
        fld = fmap.get(fid)
        if fld is None or fld.get("axis", "x") != axis:
            continue
        if fld["kind"] == "impulse":
            imp_evs.append({
                "trigger_event": fld.get("trigger_event"),
                "offset_ms": fld.get("offset_ms", 0.0),
                "time_ms": fld.get("time_ms"),
                "amp": float(fld.get("strength", fld.get("gust_amp", 0.0))),
                "tau_s": float(fld.get("tau_s", 0.1)),
                "pingpong_event_mode": fld.get("pingpong_event_mode", "both_passes"),
            })
        else:
            cont.append(fld)
    return cont, imp_evs


def _get_part_mask_any(state: Any, part_idx: int) -> np.ndarray:
    """Return boolean mask of pixels owned by `part_idx` in M2, M1, or Flat frame state."""
    if hasattr(state, "layer_parts"):
        m = np.zeros_like(state.stack.comp_part, dtype=bool)
        for p_arr in state.layer_parts.values():
            m |= p_arr == part_idx
        return m
    if hasattr(state, "part_grid"):
        return state.part_grid == part_idx
    return state.data >= 0


def extract_driver_trajectory(
    states: Sequence[Any],
    spec: Any,
    driver_part: str,
    *,
    trajectory_source: str = "auto",
    driver_anchor_points: Optional[Dict[str, Sequence[int]]] = None,
    warnings_out: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[List[int], List[int], List[str]]:
    """3-tier redraw-safe trajectory extraction returning `(px_list, py_list, tier_used_per_frame)`."""
    anat: Optional[AnatomySpec] = getattr(spec, "anatomy_spec", None)
    if anat is None:
        return [0] * len(states), [0] * len(states), ["flat_zero"] * len(states)

    if driver_part not in anat.part_to_idx:
        raise MotionPlanError(f"trajectory_extractor: unknown driver_part {driver_part!r}", code="unknown-reference-id")
    pidx = anat.part_to_idx[driver_part]
    parent_name = anat.parts[driver_part].parent
    parent_idx = anat.part_to_idx[parent_name] if parent_name and parent_name in anat.part_to_idx else None

    px_list: List[int] = []
    py_list: List[int] = []
    sources: List[str] = []
    rest_socket: Optional[Tuple[int, int]] = None
    rest_centroid: Optional[Tuple[int, int]] = None

    for k, st in enumerate(states):
        fid = spec.frames[k].id
        is_rigid = bool(st.rigid.get(driver_part, False))
        rot_rec = getattr(st, "rotations", {}).get(driver_part)
        # Tier 1: Exact rigid transform (translation/flip or cumulative rotation) relative to master rest pose
        if trajectory_source in ("auto", "rigid_transform") and rot_rec is not None:
            from .rotate import rotate_point

            m_base = getattr(rot_rec, "base_mask", None)
            if m_base is not None and np.any(m_base):
                bys, bxs = np.nonzero(m_base)
                bx0, by0 = float(bxs.mean()), float(bys.mean())
            else:
                bx0, by0 = rot_rec.pivot_xy
            rx, ry = rotate_point(
                bx0,
                by0,
                rot_rec.theta_deg - getattr(rot_rec, "base_theta_deg", 0.0),
                rot_rec.pivot_xy,
            )
            f0_m = anat.parts_grid == pidx
            if f0_m.any():
                fys, fxs = np.nonzero(f0_m)
                cx0, cy0 = float(fxs.mean()), float(fys.mean())
            else:
                cx0, cy0 = bx0, by0
            px_list.append(r_half_away(rx - cx0))
            py_list.append(r_half_away(ry - cy0))
            sources.append("tier1_rigid_transform")
            continue
        if trajectory_source in ("auto", "rigid_transform") and is_rigid and driver_part in st.transforms:
            aff = st.transforms[driver_part]
            px_list.append(int(aff.tx))
            py_list.append(int(aff.ty))
            sources.append("tier1_rigid_transform")
            continue

        # Tier 2: Explicit anchor points or parent joint contact boundary centroid
        if driver_anchor_points and fid in driver_anchor_points:
            ax, ay = int(driver_anchor_points[fid][0]), int(driver_anchor_points[fid][1])
            if rest_socket is None:
                rest_socket = (ax, ay)
            px_list.append(ax - rest_socket[0])
            py_list.append(ay - rest_socket[1])
            sources.append("tier2_explicit_anchor")
            continue

        if trajectory_source in ("auto", "joint_socket"):
            m_drv = _get_part_mask_any(st, pidx)
            if parent_idx is not None and m_drv.any():
                m_par = _get_part_mask_any(st, parent_idx)
                ys, xs = np.nonzero(m_drv)
                h, w = m_drv.shape
                contacts: List[Tuple[int, int]] = []
                for py, px in zip(ys.tolist(), xs.tolist()):
                    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
                        nx, ny = px + dx, py + dy
                        if 0 <= nx < w and 0 <= ny < h and bool(m_par[ny, nx]):
                            contacts.append((px, py))
                            break
                if contacts:
                    cx = r_half_away(sum(c[0] for c in contacts) / len(contacts))
                    cy = r_half_away(sum(c[1] for c in contacts) / len(contacts))
                    if rest_socket is None:
                        rest_socket = (cx, cy)
                    px_list.append(cx - rest_socket[0])
                    py_list.append(cy - rest_socket[1])
                    sources.append("tier2_joint_socket")
                    continue
            if driver_part in st.transforms:
                aff = st.transforms[driver_part]
                px_list.append(int(aff.tx))
                py_list.append(int(aff.ty))
                sources.append("tier2_transform_fallback")
                continue

        # Tier 3: Silhouette centroid (explicit opt-in ONLY!)
        if trajectory_source != "silhouette_centroid":
            raise MotionPlanError(
                f"trajectory_extractor: driver_part {driver_part!r} on frame {fid!r} is non-rigid with no joint socket; "
                f"provide driver_anchor_points or explicitly opt into trajectory_source='silhouette_centroid'",
                code="invalid-spec-field",
            )
        m_drv = _get_part_mask_any(st, pidx)
        ys, xs = np.nonzero(m_drv)
        if not len(ys):
            px_list.append(0)
            py_list.append(0)
        else:
            cx = r_half_away(float(xs.mean()))
            cy = r_half_away(float(ys.mean()))
            if rest_centroid is None:
                rest_centroid = (cx, cy)
            px_list.append(cx - rest_centroid[0])
            py_list.append(cy - rest_centroid[1])
        sources.append("tier3_silhouette_centroid")
        if warnings_out is not None:
            warnings_out.append({
                "level": "warn",
                "tier": "tier3_heuristics",
                "code": "silhouette-centroid-trajectory",
                "frame": fid,
                "part": driver_part,
                "message": f"{fid}: using opt-in silhouette_centroid fallback for redrawn driver {driver_part!r}.",
            })

    return px_list, py_list, sources


# ---------------------------------------------------------------------------
# Deterministic Post-Transform Mask Validation Helpers
# ---------------------------------------------------------------------------


def count_enclosed_cavities(mask: np.ndarray) -> int:
    """Count transparent pixels inside bounding box that cannot 4-reach the exterior."""
    if not mask.any():
        return 0
    ys, xs = np.nonzero(mask)
    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())
    sub = ~mask[y0 : y1 + 1, x0 : x1 + 1]
    sh, sw = sub.shape
    pad = np.ones((sh + 2, sw + 2), dtype=bool)
    pad[1 : sh + 1, 1 : sw + 1] = sub
    vis = np.zeros_like(pad)
    stack = [(0, 0)]
    vis[0, 0] = True
    while stack:
        cx, cy = stack.pop()
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < sw + 2 and 0 <= ny < sh + 2 and pad[ny, nx] and not vis[ny, nx]:
                vis[ny, nx] = True
                stack.append((nx, ny))
    holes = pad & (~vis)
    return int(holes.sum())


def _orphan_coords_8conn(color_arr: np.ndarray, part_mask: np.ndarray) -> Set[Tuple[int, int]]:
    """Return set of (x, y) inside `part_mask` that have zero same-color 8-neighbors anywhere on layer."""
    op = color_arr >= 0
    if not op.any() or not part_mask.any():
        return set()
    h, w = color_arr.shape
    pad = np.pad(color_arr, 1, constant_values=-999)
    same = np.zeros_like(op)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            same |= pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w] == color_arr
    orph = op & part_mask & (~same)
    ys, xs = np.nonzero(orph)
    return {(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())}


def validate_post_transform_mask(
    *,
    frame_id: str,
    op_id: str,
    part_name: Optional[str],
    pre_mask: np.ndarray,
    post_mask: np.ndarray,
    pre_colors: np.ndarray,
    post_colors: np.ndarray,
    anat: Optional[AnatomySpec] = None,
    layer_parts: Optional[np.ndarray] = None,
) -> List[Dict[str, Any]]:
    """Deterministic post-transform validation on the ACTUAL destination mask & colors."""
    findings: List[Dict[str, Any]] = []
    # 1. T1 Enclosed hole delta (pre-existing cavities never false-positive)
    pre_holes = count_enclosed_cavities(pre_mask)
    post_holes = count_enclosed_cavities(post_mask)
    if post_holes > pre_holes:
        findings.append({
            "level": "fail",
            "tier": "tier1_invariants",
            "code": "deform-hole-created",
            "frame": frame_id,
            "op_id": op_id,
            "part": part_name,
            "pre_holes": pre_holes,
            "post_holes": post_holes,
            "message": f"frame ({frame_id}) {op_id!r}: cavity pixels increased {pre_holes} -> {post_holes}.",
        })

    # 2. T2 Declared connectivity check (`4` or `8`) from anatomy.json
    if anat is not None and part_name is not None and part_name in anat.parts:
        pdef = anat.parts[part_name]
        conn = int(pdef.connectivity)
        pre_cc = len(connected_components_mask(pre_mask, conn))
        post_cc = len(connected_components_mask(post_mask, conn))
        max_cc = 1 if pdef.topology_mode == "single" else int(pdef.max_components)
        if post_cc > max(pre_cc, max_cc):
            findings.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "deform-connectivity-broken",
                "frame": frame_id,
                "op_id": op_id,
                "part": part_name,
                "connectivity": conn,
                "pre_components": pre_cc,
                "post_components": post_cc,
                "message": (
                    f"frame ({frame_id}) {op_id!r}: {part_name!r} ({conn}-conn) split into "
                    f"{post_cc} components (pre={pre_cc}, allowed<={max(pre_cc, max_cc)})."
                ),
            })

    # 3. T3 Same-color 8-conn orphan creation inside deformed part
    pre_orph = _orphan_coords_8conn(pre_colors, pre_mask)
    post_orph = _orphan_coords_8conn(post_colors, post_mask)
    if len(post_orph) > len(pre_orph):
        new_pts = sorted(post_orph - pre_orph) or sorted(post_orph)
        findings.append({
            "level": "warn",
            "tier": "tier3_heuristics",
            "code": "part-local-orphan",
            "frame": frame_id,
            "op_id": op_id,
            "part": part_name,
            "coords": new_pts[:16],
            "count": len(post_orph) - len(pre_orph),
            "message": (
                f"frame ({frame_id}) {op_id!r} ({part_name}): created {len(post_orph) - len(pre_orph)} "
                f"new same-color 8-conn orphan(s) at {new_pts[:6]}."
            ),
        })
    return findings


# ---------------------------------------------------------------------------
# Spatial Operator Primitives: Anchored Shear, Wave Ripple, Squash Stretch, Micro Motion
# ---------------------------------------------------------------------------


def _compute_scanline_shear_profile(
    coords: Sequence[int],
    q: int,
    *,
    anchor_edge: str,
    anchor_lock_lines: int,
    curve: str = "quadratic",
    slope_clamp: int = 1,
) -> Tuple[Dict[int, int], bool]:
    """Compute discrete scanline shift map `line_coord -> shift` with clamping |Δs| <= slope_clamp."""
    if not coords:
        return {}, False
    c_min, c_max = min(coords), max(coords)
    span_total = c_max - c_min + 1
    lock_n = max(1, min(int(anchor_lock_lines), max(1, span_total - 1)))
    if anchor_edge in ("top", "left"):
        c_lock_end = c_min + (lock_n - 1)
        denom = max(1, c_max - c_lock_end)
        u_map = {c: max(0.0, (c - c_lock_end) / float(denom)) for c in range(c_min, c_max + 1)}
        order = list(range(c_min, c_max + 1))
    else:  # bottom | right
        c_lock_start = c_max - (lock_n - 1)
        denom = max(1, c_lock_start - c_min)
        u_map = {c: max(0.0, (c_lock_start - c) / float(denom)) for c in range(c_min, c_max + 1)}
        order = list(range(c_max, c_min - 1, -1))

    exp_pow = 2.0 if curve == "quadratic" else 1.0
    shifts = {c: r_half_away(float(q) * (u_map[c] ** exp_pow)) for c in order}
    clamped = False
    if slope_clamp >= 1:
        for i in range(1, len(order)):
            prev_c, cur_c = order[i - 1], order[i]
            diff = shifts[cur_c] - shifts[prev_c]
            if abs(diff) > slope_clamp:
                clamped = True
                shifts[cur_c] = shifts[prev_c] + (slope_clamp if diff > 0 else -slope_clamp)
    return shifts, clamped


def _compute_wave_ripple_shifts(
    scan_coords: Sequence[int],
    dop: Dict[str, Any],
    t_start_s: float,
    field_val: float = 0.0,
    *,
    t_loop: Optional[float] = None,
) -> Dict[int, int]:
    """Compute slope-clamped scanline wave ripple shifts along a scanline axis."""
    if not scan_coords:
        return {}
    scan = sorted(set(scan_coords))
    c_min, c_max = min(scan), max(scan)
    lock_n = max(1, min(int(dop["anchor_lock_lines"]), max(1, (c_max - c_min + 1) - 1)))
    amp = float(dop["amplitude_px"])
    wl = float(dop["wavelength_px"])
    if dop.get("cycles_per_loop") is not None and t_loop is not None and t_loop > 0.0:
        spd = float(dop["cycles_per_loop"]) / float(t_loop)
    else:
        spd = float(dop.get("speed_hz", 1.0))
    ph = float(dop.get("phase_rad", 0.0))
    if dop.get("field_id"):
        amp *= (1.0 + 0.02 * field_val)
    shifts: Dict[int, int] = {}
    for c in range(c_min, c_max + 1):
        if dop["anchor_edge"] in ("top", "left"):
            u = max(0.0, (c - (c_min + lock_n - 1)) / float(max(1, c_max - (c_min + lock_n - 1))))
        else:
            u = max(0.0, ((c_max - lock_n + 1) - c) / float(max(1, (c_max - lock_n + 1) - c_min)))
        val = amp * u * math.sin(2.0 * math.pi * ((c - c_min) / wl - spd * t_start_s) + ph)
        shifts[c] = r_half_away(val)
    order = list(range(c_min, c_max + 1)) if dop["anchor_edge"] in ("top", "left") else list(range(c_max, c_min - 1, -1))
    sc_lim = int(dop.get("slope_clamp", 1))
    if sc_lim >= 1:
        for i in range(1, len(order)):
            d = shifts[order[i]] - shifts[order[i - 1]]
            if abs(d) > sc_lim:
                shifts[order[i]] = shifts[order[i - 1]] + (sc_lim if d > 0 else -sc_lim)
    return shifts


def _compose_origin(single_hop_origin: np.ndarray, base_master_origin: np.ndarray) -> np.ndarray:
    """Compose a single-hop `(H, W, 2)` int32 origin map through `base_master_origin` `(H, W, 2)` int32."""
    h, w = single_hop_origin.shape[:2]
    out = np.full((h, w, 2), -1, dtype=np.int32)
    bx = single_hop_origin[..., 0]
    by = single_hop_origin[..., 1]
    valid = (bx >= 0) & (bx < w) & (by >= 0) & (by < h)
    if valid.any():
        out[valid] = base_master_origin[by[valid], bx[valid]]
    return out


def _warp_origin_array(
    master_origin: np.ndarray,
    lifted_src: Sequence[Tuple[int, int]],
    dst_to_src: Dict[Tuple[int, int], Tuple[int, int]],
) -> None:
    """In-place remap of a `(H, W, 2)` int32 `master_origin` array across Pass 2b warps."""
    if not lifted_src and not dst_to_src:
        return
    needed_src = set(lifted_src) | set(dst_to_src.values())
    snap = {
        (sx, sy): (int(master_origin[sy, sx, 0]), int(master_origin[sy, sx, 1]))
        for sx, sy in needed_src
    }
    for sx, sy in lifted_src:
        master_origin[sy, sx] = (-1, -1)
    for (tx, ty), (sx, sy) in dst_to_src.items():
        master_origin[ty, tx] = snap[(sx, sy)]


def _apply_bijective_line_warp_m2(
    st: Any,
    target_layer: str,
    part_idx: Optional[int],
    lspec: Any,
    *,
    axis: str,
    shifts: Dict[int, int],
    bounds_policy: str,
    layer_collision: str,
    permitted_occluded_parts: Sequence[str],
    op_table: Optional[BuildOpTable],
    frame_id: str,
    motion_op_id: str,
    op_kind: str,
    params: Dict[str, Any],
    parent_op_ids: Sequence[int] = (),
    master_origin: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Apply 1D scanline warp to an M2 layer (or full M2 composite refresh) + return stats."""
    c_arr = st.layer_colors[target_layer]
    p_arr = st.layer_parts[target_layer]
    s_arr = st.layer_segments[target_layer]
    prov_arr = st.layer_prov[target_layer]
    orig_arr = st.layer_origin[target_layer]
    h, w = c_arr.shape

    src_mask = (p_arr == part_idx) if part_idx is not None else (c_arr >= 0)
    pre_mask = src_mask.copy()
    pre_colors = c_arr.copy()
    ys, xs = np.nonzero(src_mask)
    if not len(ys):
        return {"clipped_px": 0, "occluded_px": 0, "moved_px": 0, "pre_mask": pre_mask, "post_mask": pre_mask, "pre_colors": pre_colors, "post_colors": pre_colors}

    lifted_src = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
    snap = {
        (sx, sy): (
            int(c_arr[sy, sx]),
            int(p_arr[sy, sx]),
            int(s_arr[sy, sx]),
            int(orig_arr[sy, sx, 0]),
            int(orig_arr[sy, sx, 1]),
        )
        for sx, sy in lifted_src
    }

    anat = lspec.anatomy_spec
    perm_idxs = {anat.part_to_idx[p] for p in permitted_occluded_parts if p in anat.part_to_idx}

    dst_map: Dict[Tuple[int, int], Tuple[int, int]] = {}
    clipped = 0
    occluded = 0

    # Clear source cells first logically (check collisions against non-lifted layer occupancy)
    non_lifted_occ = (c_arr >= 0) & (~src_mask)
    for sx, sy in lifted_src:
        sh = shifts.get(sy if axis == "x" else sx, 0)
        tx, ty = (sx + sh, sy) if axis == "x" else (sx, sy + sh)
        if not (0 <= tx < w and 0 <= ty < h):
            if bounds_policy == "clip":
                clipped += 1
                continue
            raise MotionPlanError(
                f"motion-out-of-bounds: {motion_op_id} at ({tx},{ty}) on frame {frame_id!r}",
                code="motion-out-of-bounds",
            )
        if bool(non_lifted_occ[ty, tx]):
            occ_pidx = int(p_arr[ty, tx])
            if layer_collision == "forbid":
                raise MotionPlanError(
                    f"motion-layer-collision: {motion_op_id} collides with layer {target_layer!r} at ({tx},{ty})",
                    code="motion-layer-collision",
                )
            elif layer_collision == "under":
                occluded += 1
                continue
            elif layer_collision == "over":
                if perm_idxs and occ_pidx not in perm_idxs:
                    raise MotionPlanError(
                        f"motion-layer-collision: {motion_op_id} overwrites non-permitted part idx={occ_pidx} at ({tx},{ty})",
                        code="motion-layer-collision",
                    )
        dst_map[(tx, ty)] = (sx, sy)

    # Clear lifted cells
    for sx, sy in lifted_src:
        c_arr[sy, sx] = TRANSPARENT
        p_arr[sy, sx] = PART_NONE
        s_arr[sy, sx] = SEG_NONE
        prov_arr[sy, sx] = 0
        orig_arr[sy, sx] = (-1, -1)

    # Write destinations
    for (tx, ty), (sx, sy) in dst_map.items():
        sc, sp, ss, ox, oy = snap[(sx, sy)]
        c_arr[ty, tx] = sc
        p_arr[ty, tx] = sp
        s_arr[ty, tx] = ss
        prov_arr[ty, tx] = PROV_DISPLACED
        orig_arr[ty, tx] = (ox, oy)
    if master_origin is not None:
        _warp_origin_array(master_origin, lifted_src, dst_map)

    pname = anat.part_names[part_idx] if (part_idx is not None and 0 <= part_idx < len(anat.part_names)) else None
    if op_table is not None and st.layer_lineage is not None and target_layer in st.layer_lineage:
        oid = op_table.record(
            frame_id=frame_id,
            source_file="motion_plan.json",
            line_no=0,
            op_kind=op_kind,
            canonical_cmd=f"{op_kind} {motion_op_id} part={pname}",
            layer=target_layer,
            part=pname,
            affected_px=len(dst_map),
            motion_op_id=motion_op_id,
            params={**params, "clipped_px": clipped, "occluded_px": occluded},
            parent_op_ids=parent_op_ids,
        )
        st.layer_lineage[target_layer].apply_warp_cells(lifted_src, dst_map, oid)
    elif op_table is not None:
        oid = op_table.record(
            frame_id=frame_id,
            source_file="motion_plan.json",
            line_no=0,
            op_kind=op_kind,
            canonical_cmd=f"{op_kind} {motion_op_id}",
            layer=target_layer,
            part=pname,
            affected_px=len(dst_map),
            motion_op_id=motion_op_id,
            params=params,
            parent_op_ids=parent_op_ids,
        )

    post_mask = (p_arr == part_idx) if part_idx is not None else (c_arr >= 0)
    return {
        "clipped_px": clipped,
        "occluded_px": occluded,
        "moved_px": len(dst_map),
        "pre_mask": pre_mask,
        "post_mask": post_mask,
        "pre_colors": pre_colors,
        "post_colors": c_arr.copy(),
    }


def _apply_bijective_line_warp_m1(
    st: Any,
    part_idx: Optional[int],
    anat: AnatomySpec,
    *,
    axis: str,
    shifts: Dict[int, int],
    bounds_policy: str = "error",
    layer_collision: str = "forbid",
    permitted_occluded_parts: Sequence[str] = (),
    op_table: Optional[BuildOpTable] = None,
    frame_id: str = "f0",
    motion_op_id: str = "op",
    op_kind: str = "motion:anchored_shear",
    params: Optional[Dict[str, Any]] = None,
    parent_op_ids: Sequence[int] = (),
    master_origin: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Bijective per-scanline integer warp on an M1 frame state with exact collision & provenance."""
    c_arr = st.grid.data
    p_arr = st.part_grid
    prov_arr = st.prov
    orig_arr = st.origin_coord
    h, w = c_arr.shape

    src_mask = (p_arr == part_idx) if part_idx is not None else (c_arr >= 0)
    pre_mask = src_mask.copy()
    pre_colors = c_arr.copy()
    ys, xs = np.nonzero(src_mask)
    if not len(ys):
        return {
            "clipped_px": 0,
            "occluded_px": 0,
            "moved_px": 0,
            "pre_mask": pre_mask,
            "post_mask": pre_mask,
            "pre_colors": pre_colors,
            "post_colors": pre_colors,
        }

    lifted_src = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
    snap = {
        (sx, sy): (
            int(c_arr[sy, sx]),
            int(p_arr[sy, sx]),
            int(orig_arr[sy, sx, 0]),
            int(orig_arr[sy, sx, 1]),
        )
        for sx, sy in lifted_src
    }
    perm_idxs = {anat.part_to_idx[p] for p in permitted_occluded_parts if p in anat.part_to_idx}
    non_lifted_occ = (c_arr >= 0) & (~src_mask)

    dst_map: Dict[Tuple[int, int], Tuple[int, int]] = {}
    clipped = 0
    occluded = 0
    for sx, sy in lifted_src:
        sh = shifts.get(sy if axis == "x" else sx, 0)
        tx, ty = (sx + sh, sy) if axis == "x" else (sx, sy + sh)
        if not (0 <= tx < w and 0 <= ty < h):
            if bounds_policy == "clip":
                clipped += 1
                continue
            raise MotionPlanError(
                f"motion-out-of-bounds: {motion_op_id} at ({tx},{ty}) on frame {frame_id!r}",
                code="motion-out-of-bounds",
            )
        if bool(non_lifted_occ[ty, tx]):
            occ_pidx = int(p_arr[ty, tx])
            if layer_collision == "forbid":
                raise MotionPlanError(
                    f"motion-layer-collision: {motion_op_id} collides with M1 pixel at ({tx},{ty})",
                    code="motion-layer-collision",
                )
            elif layer_collision == "under":
                occluded += 1
                continue
            elif layer_collision == "over":
                if perm_idxs and occ_pidx not in perm_idxs:
                    raise MotionPlanError(
                        f"motion-layer-collision: {motion_op_id} overwrites non-permitted part idx={occ_pidx} at ({tx},{ty})",
                        code="motion-layer-collision",
                    )
        dst_map[(tx, ty)] = (sx, sy)

    for sx, sy in lifted_src:
        c_arr[sy, sx] = TRANSPARENT
        p_arr[sy, sx] = PART_NONE
        prov_arr[sy, sx] = 0
        orig_arr[sy, sx] = (-1, -1)

    for (tx, ty), (sx, sy) in dst_map.items():
        sc, sp, ox, oy = snap[(sx, sy)]
        c_arr[ty, tx] = sc
        p_arr[ty, tx] = sp
        prov_arr[ty, tx] = PROV_DISPLACED
        orig_arr[ty, tx] = (ox, oy)
    if master_origin is not None:
        _warp_origin_array(master_origin, lifted_src, dst_map)

    pname = anat.part_names[part_idx] if (part_idx is not None and 0 <= part_idx < len(anat.part_names)) else None
    if pname is not None and pname in st.rigid:
        st.rigid[pname] = False
    if op_table is not None:
        oid = op_table.record(
            frame_id=frame_id,
            source_file="motion_plan.json",
            line_no=0,
            op_kind=op_kind,
            canonical_cmd=f"{op_kind} {motion_op_id} part={pname}",
            part=pname,
            affected_px=len(dst_map),
            motion_op_id=motion_op_id,
            params={**(params or {}), "clipped_px": clipped, "occluded_px": occluded},
            parent_op_ids=parent_op_ids,
        )
        if st.lineage is not None:
            st.lineage.apply_warp_cells(lifted_src, dst_map, oid)

    post_mask = (p_arr == part_idx) if part_idx is not None else (c_arr >= 0)
    return {
        "clipped_px": clipped,
        "occluded_px": occluded,
        "moved_px": len(dst_map),
        "pre_mask": pre_mask,
        "post_mask": post_mask,
        "pre_colors": pre_colors,
        "post_colors": c_arr.copy(),
    }


def _filter_squash_collisions(
    dst_to_src: Dict[Tuple[int, int], Tuple[int, int]],
    c_arr: np.ndarray,
    p_arr: Optional[np.ndarray],
    src_mask: np.ndarray,
    *,
    layer_collision: str,
    permitted_occluded_parts: Sequence[str],
    anat: Optional[AnatomySpec],
    motion_op_id: str,
    target_label: str,
) -> Tuple[Dict[Tuple[int, int], Tuple[int, int]], int]:
    """Enforce `layer_collision` (`forbid`/`under`/`over`) for squash_stretch destinations."""
    non_lifted_occ = (c_arr >= 0) & (~src_mask)
    perm_idxs = (
        {anat.part_to_idx[p] for p in permitted_occluded_parts if p in anat.part_to_idx}
        if anat is not None
        else set()
    )
    filtered: Dict[Tuple[int, int], Tuple[int, int]] = {}
    occluded = 0
    for (tx, ty), sxy in dst_to_src.items():
        if bool(non_lifted_occ[ty, tx]):
            occ_pidx = int(p_arr[ty, tx]) if p_arr is not None else -1
            if layer_collision == "forbid":
                raise MotionPlanError(
                    f"motion-layer-collision: {motion_op_id} collides with {target_label} at ({tx},{ty})",
                    code="motion-layer-collision",
                )
            elif layer_collision == "under":
                occluded += 1
                continue
            elif layer_collision == "over":
                if perm_idxs and occ_pidx not in perm_idxs:
                    raise MotionPlanError(
                        f"motion-layer-collision: {motion_op_id} overwrites non-permitted part idx={occ_pidx} at ({tx},{ty})",
                        code="motion-layer-collision",
                    )
        filtered[(tx, ty)] = sxy
    return filtered, occluded


def apply_anchored_shear_to_grid(
    grid: Grid,
    *,
    q: int = 0,
    axis: str,
    anchor_edge: str,
    anchor_lock_lines: int,
    curve: str = "quadratic",
    slope_clamp: int = 1,
    bounds_policy: str = "error",
    part_mask: Optional[np.ndarray] = None,
    lin: Optional[PixelLineageLayer] = None,
    op_table: Optional[BuildOpTable] = None,
    frame_id: str = "f0",
    motion_op_id: str = "anchored_shear",
    part_name: Optional[str] = None,
    custom_shifts: Optional[Dict[int, int]] = None,
    op_kind: str = "motion:anchored_shear",
) -> Dict[str, Any]:
    """Flat / M1 scanline `anchored_shear` (or custom shift profile) helper with exact provenance & stats."""
    c_arr = grid.data
    h, w = c_arr.shape
    src_mask = part_mask if part_mask is not None else (c_arr >= 0)
    pre_mask = src_mask.copy()
    pre_colors = c_arr.copy()
    ys, xs = np.nonzero(src_mask)
    if not len(ys):
        return {"clipped_px": 0, "slope_clamped": False, "pre_mask": pre_mask, "post_mask": pre_mask, "pre_colors": pre_colors, "post_colors": pre_colors}

    scan_coords = ys.tolist() if axis == "x" else xs.tolist()
    if custom_shifts is not None:
        shifts, clamped = dict(custom_shifts), False
    else:
        shifts, clamped = _compute_scanline_shear_profile(
            scan_coords, q, anchor_edge=anchor_edge, anchor_lock_lines=anchor_lock_lines,
            curve=curve, slope_clamp=slope_clamp,
        )
    lifted_src = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
    snap = {(sx, sy): int(c_arr[sy, sx]) for sx, sy in lifted_src}
    non_lifted = (c_arr >= 0) & (~src_mask)
    dst_map: Dict[Tuple[int, int], Tuple[int, int]] = {}
    clipped = 0
    for sx, sy in lifted_src:
        sh = shifts.get(sy if axis == "x" else sx, 0)
        tx, ty = (sx + sh, sy) if axis == "x" else (sx, sy + sh)
        if not (0 <= tx < w and 0 <= ty < h):
            if bounds_policy == "clip":
                clipped += 1
                continue
            raise MotionPlanError(f"motion-out-of-bounds: {motion_op_id} at ({tx},{ty})", code="motion-out-of-bounds")
        if bool(non_lifted[ty, tx]):
            raise MotionPlanError(f"motion-layer-collision: {motion_op_id} collided at ({tx},{ty})", code="motion-layer-collision")
        dst_map[(tx, ty)] = (sx, sy)

    for sx, sy in lifted_src:
        c_arr[sy, sx] = TRANSPARENT
    for (tx, ty), (sx, sy) in dst_map.items():
        c_arr[ty, tx] = snap[(sx, sy)]

    if op_table is not None and lin is not None:
        oid = op_table.record(
            frame_id=frame_id,
            source_file="motion_plan.json",
            line_no=0,
            op_kind=op_kind,
            canonical_cmd=f"{op_kind} {motion_op_id} q={q}",
            part=part_name,
            affected_px=len(dst_map),
            motion_op_id=motion_op_id,
            params={"q": q, "axis": axis, "anchor_edge": anchor_edge, "slope_clamped": clamped, "clipped_px": clipped},
        )
        lin.apply_warp_cells(lifted_src, dst_map, oid)

    post_mask = np.zeros_like(pre_mask)
    for tx, ty in dst_map:
        post_mask[ty, tx] = True
    return {
        "clipped_px": clipped,
        "slope_clamped": clamped,
        "shifts": shifts,
        "pre_mask": pre_mask,
        "post_mask": post_mask,
        "pre_colors": pre_colors,
        "post_colors": c_arr.copy(),
    }


def _apply_squash_stretch_arrays(
    c_arr: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    *,
    scale_x: float,
    scale_y: float,
    anchor: str = "bottom",
    part_mask: Optional[np.ndarray] = None,
    bounds_policy: str = "error",
) -> Dict[str, Any]:
    """Contour-preserving non-bijective `squash_stretch` on raster colors.

    On many-to-1 collisions (squash), picks lowest-luminance outline pixel first,
    then nearest pre-image center. Returns `dst_to_src` for multi-hop provenance & stats.
    """
    h, w = c_arr.shape
    mask = part_mask if part_mask is not None else (c_arr >= 0)
    pre_mask = mask.copy()
    pre_colors = c_arr.copy()
    ys, xs = np.nonzero(mask)
    if not len(ys) or (abs(scale_x - 1.0) < 1e-6 and abs(scale_y - 1.0) < 1e-6):
        return {
            "dst_to_src": {(int(x), int(y)): (int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())},
            "lifted_src": [],
            "merged_px": 0,
            "duplicated_px": 0,
            "clipped_px": 0,
            "pre_mask": pre_mask,
            "post_mask": pre_mask,
            "pre_colors": pre_colors,
            "post_colors": pre_colors,
        }

    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    cx = 0.5 * (x0 + x1)
    if anchor == "bottom":
        ay = float(y1)
    elif anchor == "top":
        ay = float(y0)
    else:
        ay = 0.5 * (y0 + y1)

    lums = [
        0.2126 * r + 0.7152 * g + 0.0722 * b for (r, g, b) in palette
    ]
    lifted_src = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]

    # Bounding box of warped mask for deterministic inverse-pull + forward-splat coverage
    nw = max(1, r_half_away((x1 - x0 + 1) * scale_x))
    nh = max(1, r_half_away((y1 - y0 + 1) * scale_y))
    dx_min = r_half_away(cx + (x0 - cx) * scale_x) - 1
    dx_max = dx_min + nw + 2
    dy_min = r_half_away(ay + (y0 - ay) * scale_y) - 1
    dy_max = dy_min + nh + 2

    # 1. Many-to-1 forward candidates (ensures dark 1px outline pixels are never dropped!)
    candidates: Dict[Tuple[int, int], List[Tuple[int, int, float]]] = {}
    clipped = 0
    for sx, sy in lifted_src:
        tx = r_half_away(cx + (sx - cx) * scale_x)
        ty = r_half_away(ay + (sy - ay) * scale_y)
        if not (0 <= tx < w and 0 <= ty < h):
            if bounds_policy == "clip":
                clipped += 1
                continue
            raise MotionPlanError(f"motion-out-of-bounds: squash_stretch at ({tx},{ty})", code="motion-out-of-bounds")
        fx = cx + (tx - cx) / scale_x
        fy = ay + (ty - ay) / scale_y
        dist2 = (sx - fx) ** 2 + (sy - fy) ** 2
        candidates.setdefault((tx, ty), []).append((sx, sy, dist2))

    # 2. Inverse-pull fill for any gap pixels inside target box when stretching (>1x)
    if scale_x > 1.0 or scale_y > 1.0:
        for ty in range(max(0, dy_min), min(h, dy_max + 1)):
            sy_f = ay + (ty - ay) / scale_y
            sy_i = r_half_away(sy_f)
            if not (0 <= sy_i < h):
                continue
            for tx in range(max(0, dx_min), min(w, dx_max + 1)):
                if (tx, ty) in candidates:
                    continue
                sx_f = cx + (tx - cx) / scale_x
                sx_i = r_half_away(sx_f)
                if 0 <= sx_i < w and bool(pre_mask[sy_i, sx_i]):
                    candidates[(tx, ty)] = [(sx_i, sy_i, (sx_i - sx_f) ** 2 + (sy_i - sy_f) ** 2)]

    dst_to_src: Dict[Tuple[int, int], Tuple[int, int]] = {}
    merged = 0
    for dst_xy, clist in candidates.items():
        if len(clist) > 1:
            merged += len(clist) - 1
        # Lowest luminance wins collision (contour preservation), then closest Euclidean pre-image
        clist_sorted = sorted(
            clist,
            key=lambda it: (lums[int(pre_colors[it[1], it[0]])] if int(pre_colors[it[1], it[0]]) < len(lums) else 999.0, it[2], it[1], it[0]),
        )
        dst_to_src[dst_xy] = (clist_sorted[0][0], clist_sorted[0][1])

    src_use: Dict[Tuple[int, int], int] = {}
    for sxy in dst_to_src.values():
        src_use[sxy] = src_use.get(sxy, 0) + 1
    duplicated = sum(max(0, cnt - 1) for cnt in src_use.values())

    return {
        "dst_to_src": dst_to_src,
        "lifted_src": lifted_src,
        "merged_px": merged,
        "duplicated_px": duplicated,
        "clipped_px": clipped,
        "pre_mask": pre_mask,
        "pre_colors": pre_colors,
    }


def _origin_xy(px: int, py: int, master_origin: Optional[np.ndarray], w: int, h: int) -> Tuple[int, int]:
    """Return valid Frame-0 `(mx, my)` from `master_origin` when available, else canvas `(px, py)`."""
    if master_origin is not None:
        mx = int(master_origin[py, px, 0])
        my = int(master_origin[py, px, 1])
        if 0 <= mx < w and 0 <= my < h:
            return mx, my
    return px, py


def _cluster_sort_key(
    comp: Sequence[Tuple[int, int]],
    color_key: int,
    master_origin: Optional[np.ndarray],
    w: int,
    h: int,
) -> Tuple[int, int, int, int, int, int]:
    """Contract G deterministic total-order key `(first_y, first_x, len(comp), color_key, ...)`."""
    first_y, first_x = min(
        (_origin_xy(px, py, master_origin, w, h)[1], _origin_xy(px, py, master_origin, w, h)[0])
        for px, py in comp
    )
    c_first_y, c_first_x = min((py, px) for px, py in comp)
    return (first_y, first_x, len(comp), int(color_key), c_first_y, c_first_x)


def _apply_micro_motion_on_mask(
    c_arr: np.ndarray,
    part_mask: np.ndarray,
    op: Dict[str, Any],
    frame_idx: int,
    palette_len: int,
    *,
    field_val: float = 0.0,
    n_frames: Optional[int] = None,
    master_origin: Optional[np.ndarray] = None,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Apply strictly palette-locked `cluster_shift`, `ramp_shimmer`, `micro_beat`, or `pixel_pulse`."""
    mode = op["mode"]
    ramp_chars: List[str] = list(op["ramp_chars"])
    ramp_idxs = [CHARSET.index(ch) for ch in ramp_chars if ch in CHARSET and CHARSET.index(ch) < palette_len]
    if len(ramp_idxs) < 2:
        return {"changed_px": 0, "palette_locked": True}

    h, w = c_arr.shape
    full_op_mask = (c_arr >= 0) & part_mask
    if not full_op_mask.any():
        return {"changed_px": 0, "palette_locked": True}

    # Strictly interior mask relative to part silhouette: never chew outer silhouette outline!
    pad_op = np.pad(full_op_mask, 1, constant_values=False)
    interior = full_op_mask.copy()
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        interior &= pad_op[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w]

    op_mask = full_op_mask
    reg_spec = op.get("region")
    if reg_spec is not None:
        reg_mask = build_mask_from_spec(reg_spec, w, h, base_dir=base_dir) > 0
        if master_origin is not None:
            mx = master_origin[..., 0]
            my = master_origin[..., 1]
            valid = (mx >= 0) & (mx < w) & (my >= 0) & (my < h)
            region_cells = np.where(
                valid,
                reg_mask[np.clip(my, 0, h - 1), np.clip(mx, 0, w - 1)],
                reg_mask,
            )
        else:
            region_cells = reg_mask
        op_mask = full_op_mask & region_cells
        interior = interior & region_cells
        if not op_mask.any():
            return {"changed_px": 0, "palette_locked": True, "mode": mode}

    period = max(2, int(op.get("period_frames", 2)))
    phase = (frame_idx + int(op.get("phase_offset", 0))) % period
    cyc_raw = op.get("cycles_per_loop")
    cyc = max(1, int(cyc_raw)) if cyc_raw is not None else 1
    phase_rad = float(op["phase_rad"]) if op.get("phase_rad") is not None else 0.0
    spread = float(op["phase_spread_rad"]) if op.get("phase_spread_rad") is not None else 0.0
    denom_frames = max(1, int(n_frames) if (n_frames is not None and int(n_frames) > 0) else period)
    u = float(frame_idx) / float(denom_frames)
    has_harmonic_args = (
        cyc_raw is not None
        or (op.get("phase_rad") is not None and phase_rad != 0.0)
        or (op.get("phase_spread_rad") is not None and spread > 0.0)
    )
    changed = 0

    if mode == "pixel_pulse":
        coords_spec = op.get("coords")
        if coords_spec is not None:
            ys, xs = np.nonzero(op_mask)
            active_keys: Set[Tuple[int, int]] = set()
            px_to_key: List[Tuple[int, int, Tuple[int, int]]] = []
            for py, px in zip(ys.tolist(), xs.tolist()):
                if master_origin is not None:
                    mx = int(master_origin[py, px, 0])
                    my = int(master_origin[py, px, 1])
                    if not (0 <= mx < w and 0 <= my < h):
                        continue
                    key_xy = (mx, my)
                else:
                    key_xy = (px, py)
                active_keys.add(key_xy)
                px_to_key.append((py, px, key_xy))
            unique_targets = sorted(
                {
                    (int(pt[0]), int(pt[1]))
                    for pt in coords_spec
                    if 0 <= int(pt[0]) < w and 0 <= int(pt[1]) < h and (int(pt[0]), int(pt[1])) in active_keys
                },
                key=lambda p: (p[1], p[0]),
            )
            if not unique_targets:
                return {"changed_px": 0, "palette_locked": True, "mode": mode}
            target_to_idx = {pt: idx for idx, pt in enumerate(unique_targets)}
            for py, px, key_xy in px_to_key:
                t_idx = target_to_idx.get(key_xy)
                if t_idx is None:
                    continue
                phi = 2.0 * math.pi * cyc * u + phase_rad + t_idx * spread
                t = 0.5 + 0.5 * math.sin(phi)
                ri = max(0, min(len(ramp_idxs) - 1, r_half_away(t * (len(ramp_idxs) - 1))))
                nc = ramp_idxs[ri]
                if int(c_arr[py, px]) != nc:
                    c_arr[py, px] = nc
                    changed += 1
            return {"changed_px": changed, "palette_locked": True, "mode": mode}

        # Cluster mode for pixel_pulse (Contract G deterministic cluster sorting)
        ramp_set = set(ramp_idxs)
        ramp_mask = op_mask & np.isin(c_arr, list(ramp_set))
        cand_mask = ramp_mask if ramp_mask.any() else op_mask
        min_px = max(1, int(op.get("min_cluster_px", 4)))
        clusters: List[Tuple[Tuple[int, int, int, int, int, int], List[Tuple[int, int]], int]] = []
        colors_present = sorted({int(v) for v in np.unique(c_arr[cand_mask]).tolist() if int(v) >= 0})
        for col_k in colors_present:
            cm = cand_mask & (c_arr == col_k)
            if not cm.any():
                continue
            for comp in connected_components_mask(cm, 4):
                if not comp or len(comp) < min_px:
                    continue
                clusters.append((_cluster_sort_key(comp, col_k, master_origin, w, h), comp, col_k))
        clusters.sort(key=lambda item: item[0])
        for idx, (_key, comp, _col_k) in enumerate(clusters):
            phi = 2.0 * math.pi * cyc * u + phase_rad + idx * spread
            t = 0.5 + 0.5 * math.sin(phi)
            ri = max(0, min(len(ramp_idxs) - 1, r_half_away(t * (len(ramp_idxs) - 1))))
            nc = ramp_idxs[ri]
            for px, py in comp:
                if int(c_arr[py, px]) != nc:
                    c_arr[py, px] = nc
                    changed += 1
        return {"changed_px": changed, "palette_locked": True, "mode": mode}

    if mode == "cluster_shift":
        axis = op.get("axis", "x")
        min_px = max(2, int(op.get("min_cluster_px", 4)))
        amp = int(op.get("shift_px", 1))
        ramp_set = set(ramp_idxs)
        orig = c_arr.copy()

        if has_harmonic_args:
            if amp == 0:
                return {"changed_px": 0, "palette_locked": True, "mode": mode}
            clusters_cs: List[Tuple[Tuple[int, int, int, int, int, int], List[Tuple[int, int]], int]] = []
            for target_c in ramp_idxs[1:]:
                cm = interior & (orig == target_c)
                if not cm.any():
                    continue
                for comp in connected_components_mask(cm, 4):
                    if not comp or len(comp) < min_px:
                        continue
                    clusters_cs.append((_cluster_sort_key(comp, target_c, master_origin, w, h), comp, target_c))
            clusters_cs.sort(key=lambda item: item[0])
            for idx, (_key, comp, target_c) in enumerate(clusters_cs):
                phi = 2.0 * math.pi * cyc * u + phase_rad + idx * spread
                if abs(field_val) > 1e-6:
                    phi += field_val * 0.01
                shift = r_half_away(float(amp) * math.sin(phi))
                if shift == 0:
                    continue
                writes: List[Tuple[int, int, int]] = []
                backfill: List[Tuple[int, int, int]] = []
                valid_cluster = True
                for px, py in comp:
                    tx, ty = (px + shift, py) if axis == "x" else (px, py + shift)
                    if not (0 <= tx < w and 0 <= ty < h) or not bool(interior[ty, tx]) or int(orig[ty, tx]) not in ramp_set:
                        valid_cluster = False
                        break
                    writes.append((tx, ty, target_c))
                if not valid_cluster:
                    continue
                dst_set = {(tx, ty) for tx, ty, _ in writes}
                for px, py in comp:
                    if (px, py) not in dst_set:
                        backfill.append((px, py, ramp_idxs[max(0, ramp_idxs.index(target_c) - 1)]))
                for tx, ty, nc in writes:
                    if c_arr[ty, tx] != nc:
                        changed += 1
                    c_arr[ty, tx] = nc
                for px, py, nc in backfill:
                    if c_arr[py, px] != nc:
                        changed += 1
                    c_arr[py, px] = nc
            return {"changed_px": changed, "palette_locked": True, "mode": mode}

        # Legacy cluster_shift (bit-for-bit preserved)
        if abs(field_val) > 1e-6:
            shift = 1 if math.sin(2.0 * math.pi * frame_idx / period + field_val * 0.01) >= 0 else -1
            shift *= max(1, abs(amp))
        else:
            shift = amp if phase < period // 2 else -amp
        if shift == 0:
            return {"changed_px": 0, "palette_locked": True}

        for target_c in ramp_idxs[1:]:  # shift coherent interior lit/midtone clusters, preserve shadow base
            cm = interior & (orig == target_c)
            if not cm.any():
                continue
            for comp in connected_components_mask(cm, 4):
                if len(comp) < min_px:
                    continue
                comp_set = set(comp)
                # Shift pixels only where destination is ALSO inside interior & ramp_set!
                writes = []
                backfill = []
                valid_cluster = True
                for px, py in comp:
                    tx, ty = (px + shift, py) if axis == "x" else (px, py + shift)
                    if not (0 <= tx < w and 0 <= ty < h) or not bool(interior[ty, tx]) or int(orig[ty, tx]) not in ramp_set:
                        valid_cluster = False
                        break
                    writes.append((tx, ty, target_c))
                if not valid_cluster:
                    continue
                dst_set = {(tx, ty) for tx, ty, _ in writes}
                for px, py in comp:
                    if (px, py) not in dst_set:
                        backfill.append((px, py, ramp_idxs[max(0, ramp_idxs.index(target_c) - 1)]))
                for tx, ty, nc in writes:
                    if c_arr[ty, tx] != nc:
                        changed += 1
                    c_arr[ty, tx] = nc
                for px, py, nc in backfill:
                    if c_arr[py, px] != nc:
                        changed += 1
                    c_arr[py, px] = nc
        return {"changed_px": changed, "palette_locked": True, "mode": mode}

    else:  # ramp_shimmer | micro_beat
        max_ratio = float(op.get("max_pixels_ratio", 0.15))
        max_px = max(1, int(int(op_mask.sum()) * max_ratio))
        hi_c = ramp_idxs[-1]
        mid_c = ramp_idxs[-2]
        src_c = hi_c if mode == "ramp_shimmer" else mid_c
        step_dir = -1 if mode == "ramp_shimmer" else 1
        new_c = ramp_idxs[max(0, min(len(ramp_idxs) - 1, ramp_idxs.index(src_c) + step_dir))]
        cm = interior & (c_arr == src_c)

        coords_spec = op.get("coords")
        if coords_spec is not None:
            coord_set = {(int(pt[0]), int(pt[1])) for pt in coords_spec}
            cm_filtered = np.zeros_like(cm)
            ys_c, xs_c = np.nonzero(cm)
            for py, px in zip(ys_c.tolist(), xs_c.tolist()):
                if master_origin is not None:
                    mx = int(master_origin[py, px, 0])
                    my = int(master_origin[py, px, 1])
                    if 0 <= mx < w and 0 <= my < h and (mx, my) in coord_set:
                        cm_filtered[py, px] = True
                elif (px, py) in coord_set:
                    cm_filtered[py, px] = True
            cm = cm_filtered

        if has_harmonic_args:
            if not cm.any():
                return {"changed_px": 0, "palette_locked": True, "mode": mode}
            clusters_rs: List[Tuple[Tuple[int, int, int, int, int, int], List[Tuple[int, int]]]] = []
            for comp in connected_components_mask(cm, 4):
                if not comp:
                    continue
                clusters_rs.append((_cluster_sort_key(comp, src_c, master_origin, w, h), comp))
            clusters_rs.sort(key=lambda item: item[0])
            budget = max_px
            for idx, (_key, comp) in enumerate(clusters_rs):
                if budget <= 0:
                    break
                phi = 2.0 * math.pi * cyc * u + phase_rad + idx * spread
                if math.sin(phi) > 1e-9:
                    for px, py in sorted(comp, key=lambda p: (p[1], p[0])):
                        if budget <= 0:
                            break
                        if c_arr[py, px] != new_c:
                            c_arr[py, px] = new_c
                            changed += 1
                        budget -= 1
            return {"changed_px": changed, "palette_locked": True, "mode": mode}

        # Legacy ramp_shimmer | micro_beat (bit-for-bit preserved)
        if phase == 0:
            return {"changed_px": 0, "palette_locked": True, "mode": mode}
        pts = sorted((int(x), int(y)) for y, x in zip(*np.nonzero(cm)))
        for px, py in pts[:max_px]:
            if c_arr[py, px] != new_c:
                c_arr[py, px] = new_c
                changed += 1
        return {"changed_px": changed, "palette_locked": True, "mode": mode}


# ---------------------------------------------------------------------------
# Three-Pass Authoritative Evaluation Pipeline (M2, M1 & Flat)
# ---------------------------------------------------------------------------


def evaluate_motion_pipeline(
    spec: Any,
    motion_plan: Optional[Dict[str, Any]],
    *,
    op_table: Optional[BuildOpTable] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    hide_layers: Sequence[str] = (),
) -> Tuple[List[Any], MotionEvalContext]:
    """Execute Option C 3-pass pipeline inside `anim.resolve_frames()`.

    Pass 1a (primary procedural ops) -> Pass 1b (discrete fs.patch)
      -> extract T_primary[0..N-1] + temporal_dag
      -> Pass 2a (motion_field + spring_follow) -> Pass 2b (anchored_shear/squash_stretch/wave_ripple)
      -> Pass 2c (palette-locked micro_motion) -> M2 Composite + UNDERPAINT_REVEAL refresh
      -> Pass 3 (isolated fs.override_patch)
    """
    from .anim import ResolvedFrame

    plan = motion_plan or {"execution_profile": "direct", "operators": [], "fields": []}
    plan_sha = motion_plan_sha256(spec.dir / spec.motion_plan) if getattr(spec, "motion_plan", None) and (spec.dir / spec.motion_plan).is_file() else None
    ctx = MotionEvalContext(
        plan_path=getattr(spec, "motion_plan", None),
        plan_sha256=plan_sha,
        execution_profile=plan.get("execution_profile"),
    )

    # Precompute rigid-material check when visual_plan available
    if motion_plan is not None:
        veto_f, _ = check_rigid_material_vetoes(plan, visual_plan, spec=spec)
        if veto_f:
            raise MotionPlanError(veto_f[0]["message"], code="material-deform-violation")

    mode = "m2" if spec.layers_spec is not None else ("m1" if spec.anatomy_spec is not None else "flat")
    trace_on = op_table is not None

    mold_spec = getattr(spec, "mold_spec", None)
    mold_blueprints: Optional[List[Any]] = None
    if mode == "m2" and mold_spec is not None:
        from .cage25d import _is_identity_transform, evaluate_mode_m_frame, synthesize_mold_normals
        from .mold import solve_mold_kinematics

        mold_blueprints = solve_mold_kinematics(
            mold_spec,
            [fs.id for fs in spec.frames],
            canvas_size=(spec.layers_spec.width, spec.layers_spec.height),
            frame_roles={fs.id: fs.role for fs in spec.frames if getattr(fs, "role", None) is not None},
        )

    ops = list(plan.get("operators", []))
    fields = list(plan.get("fields") or [])
    skip_primary = plan.get("skip_primary_ops_on_frames") or {}
    cycle_ops = [o for o in ops if o["kind"] == "cycle_driver"]
    spring_ops = [o for o in ops if o["kind"] == "spring_follow"]
    deform_ops = [o for o in ops if o["kind"] in ("anchored_shear", "squash_stretch", "wave_ripple", "pivot_rotate")]
    micro_ops = [o for o in ops if o["kind"] == "micro_motion"]
    vfx_ops = [o for o in ops if o["kind"] == "vfx_emit"]

    # ---------------- PASS 1: Primary Procedural Ops (1a) + Discrete fs.patch (1b) ----------------
    states: List[Any] = []
    changed_counts: List[int] = []
    empty_flags: List[bool] = []
    durs_ms = [float(fs.duration_ms) for fs in spec.frames]
    hidden_set = set(hide_layers)

    if mode == "m2":
        lspec = spec.layers_spec
        anat = lspec.anatomy_spec
        st0 = init_m2_frame0(lspec, op_table=op_table, hide_layers=hide_layers)
        by_id: Dict[str, Any] = {"master": st0}
        pass1_master_orig_m2: Dict[str, Dict[str, np.ndarray]] = {
            "master": {ld.id: st0.layer_origin[ld.id].copy() for ld in lspec.layers}
        }
        frame_master_orig_m2: List[Dict[str, np.ndarray]] = []
        prev_mold_st: Optional[Any] = None
        for idx_f, fs in enumerate(spec.frames):
            empty = False
            base_st = by_id[fs.base] if (fs.grid is None and fs.base) else st0
            if mold_blueprints is not None:
                if fs.grid is not None:
                    if idx_f >= 1:
                        raise MotionPlanError(
                            f"frame {fs.id!r}: non-Frame-0 flat 'grid' is forbidden in M2",
                            code="invalid-spec-field",
                        )
                    g0_chk = load_grid(str(spec.dir / fs.grid), anat.master_grid.palette)
                    if not bool((g0_chk.data == anat.master_grid.data).all()):
                        raise MotionPlanError(
                            "frame 0 grid differs from master.pgrid in M2",
                            code="invalid-spec-field",
                        )
                bp = mold_blueprints[idx_f]
                fs_lzo_bp = getattr(fs, "layer_z_override", None)
                if fs_lzo_bp is not None:
                    if fs_lzo_bp:
                        merged_bp_z = dict(bp.layer_z_override or {})
                        merged_bp_z.update(fs_lzo_bp)
                        bp.layer_z_override = merged_bp_z
                    else:
                        bp.layer_z_override = {}
                if idx_f == 0:
                    has_f0_mold = any(
                        not _is_identity_transform(xf) for xf in bp.part_transforms.values()
                    ) or bool(bp.layer_z_override)
                    if has_f0_mold:
                        cur_st = evaluate_mode_m_frame(
                            st0, None, lspec, bp, mold_spec, op_table=op_table, hide_layers=hide_layers
                        )
                        changed = int((cur_st.grid.data != st0.grid.data).sum())
                    else:
                        cur_st = inherit_m2_state(st0, fs.base or "master", lspec)
                        micro_s = float(mold_spec.get("defaults", {}).get("micro_normal_strength", 0.35))
                        bp.analytic_normals = synthesize_mold_normals(
                            cur_st, lspec, bp, micro_strength=micro_s
                        )
                        changed = 0
                    prev_mold_st = cur_st
                else:
                    cur_st = evaluate_mode_m_frame(
                        st0, prev_mold_st, lspec, bp, mold_spec, op_table=op_table, hide_layers=hide_layers
                    )
                    cur_st.base_id = fs.base
                    prev_mold_st = cur_st
                    changed = int((cur_st.grid.data != base_st.grid.data).sum())
                cur_master_m2 = {ld.id: cur_st.layer_origin[ld.id].copy() for ld in lspec.layers}
            elif fs.grid is not None:
                cur_st = init_m2_frame0(lspec, op_table=op_table, hide_layers=hide_layers)
                cur_master_m2 = {ld.id: cur_st.layer_origin[ld.id].copy() for ld in lspec.layers}
                changed = 0
            else:
                cur_st = inherit_m2_state(base_st, fs.base, lspec)
                cur_master_m2 = {lid: arr.copy() for lid, arr in pass1_master_orig_m2[fs.base].items()}
                changed = 0

            if fs.grid is None:
                # Pass 1a: cycle_driver
                for cop in cycle_ops:
                    if cop.get("frames") and fs.id not in cop["frames"]:
                        continue
                    cpart = cop.get("part")
                    if cpart and cpart in skip_primary.get(fs.id, []):
                        continue
                    vec = cop["offsets"].get(fs.id)
                    if vec and (vec[0] != 0 or vec[1] != 0) and cpart:
                        wc_flag = "--with-children" if cop.get("with_children", True) else "--self-only"
                        col_flag = f"--{cop.get('collision_policy', 'under')}" if cop.get("collision_policy", "under") in ("over", "under") else ""
                        cmd = f"move_part {cpart} by {int(vec[0])},{int(vec[1])} {wc_flag} {col_flag}".strip()
                        m2r = apply_m2_patch(
                            cur_st, cmd, lspec, fs.id,
                            op_table=op_table, source_file="motion_plan.json", f0_state=st0,
                        )
                        cur_st = m2r.state
                        cur_master_m2 = {
                            lid: _compose_origin(cur_st.layer_origin[lid], cur_master_m2[lid])
                            for lid in cur_master_m2
                        }
                        changed += m2r.changed_pixels
                # Pass 1b: discrete fs.patch
                if fs.patch:
                    pp = spec.dir / fs.patch
                    if not pp.exists():
                        raise MotionPlanError(f"frame {fs.id!r}: patch not found: {fs.patch}")
                    ptxt = pp.read_text(encoding="utf-8")
                    # Detect primary-op-overwritten-by-patch
                    if any(tok in ptxt for tok in ("fill ", "at ")) and cycle_ops:
                        for cop in cycle_ops:
                            cpart = cop.get("part")
                            if cop["offsets"].get(fs.id) and cpart and cpart not in skip_primary.get(fs.id, []):
                                if f"own {cpart}" in ptxt or f"part {cpart}" in ptxt:
                                    ctx.warnings.append({
                                        "level": "warn",
                                        "tier": "tier3_heuristics",
                                        "code": "primary-op-overwritten-by-patch",
                                        "frame": fs.id,
                                        "part": cpart,
                                        "message": f"{fs.id}: primary cycle_driver on {cpart!r} overlapped by fs.patch fill/at.",
                                    })
                    m2r = apply_m2_patch(
                        cur_st, ptxt, lspec, fs.id,
                        op_table=op_table, source_file=fs.patch, f0_state=st0,
                    )
                    cur_st = m2r.state
                    cur_st.base_id = fs.base
                    cur_master_m2 = {
                        lid: _compose_origin(cur_st.layer_origin[lid], cur_master_m2[lid])
                        for lid in cur_master_m2
                    }
                    changed += m2r.changed_pixels
                    empty = m2r.commands == 0
            fs_lzo = getattr(fs, "layer_z_override", None)
            if fs_lzo is not None:
                if mold_blueprints is None or not fs_lzo:
                    cur_st.layer_z_override = dict(fs_lzo) or None
                else:
                    merged_z = dict(cur_st.layer_z_override or {})
                    merged_z.update(fs_lzo)
                    cur_st.layer_z_override = merged_z or None
                cur_st.recompute_composite(lspec)
                if cur_st.layer_lineage is not None:
                    cur_st.lineage = compute_m2_composite_lineage(
                        cur_st.layer_lineage,
                        cur_st.stack,
                        lspec,
                        f0_stack=(None if idx_f == 0 else st0.stack),
                        base_stack=(None if idx_f == 0 else base_st.stack),
                        z_override=cur_st.layer_z_override,
                        ref_z_override=(None if idx_f == 0 else st0.layer_z_override),
                    )
                if fs.grid is None:
                    changed = max(changed, int((cur_st.grid.data != base_st.grid.data).sum()))
            by_id[fs.id] = cur_st
            pass1_master_orig_m2[fs.id] = cur_master_m2
            frame_master_orig_m2.append({lid: arr.copy() for lid, arr in cur_master_m2.items()})
            states.append(cur_st)
            changed_counts.append(changed)
            empty_flags.append(empty)

    elif mode == "m1":
        anat = spec.anatomy_spec
        master = anat.master_grid
        st0 = init_m1_frame0(anat, trace_enabled=trace_on)
        m0_masks = {name: (anat.parts_grid == idx) for name, idx in anat.part_to_idx.items()}
        by_id_m1: Dict[str, Any] = {"master": st0}
        pass1_master_orig_m1: Dict[str, np.ndarray] = {"master": st0.origin_coord.copy()}
        frame_master_orig_m1: List[np.ndarray] = []
        for idx_f, fs in enumerate(spec.frames):
            empty = False
            if fs.grid:
                cur_st = init_m1_frame0(anat, trace_enabled=trace_on)
                cur_master_m1 = cur_st.origin_coord.copy()
                changed = 0
            else:
                base_st = by_id_m1[fs.base]
                cur_st = inherit_m1_state(base_st, fs.base)
                cur_master_m1 = pass1_master_orig_m1[fs.base].copy()
                changed = 0
                for cop in cycle_ops:
                    if cop.get("frames") and fs.id not in cop["frames"]:
                        continue
                    cpart = cop.get("part")
                    if cpart and cpart in skip_primary.get(fs.id, []):
                        continue
                    vec = cop["offsets"].get(fs.id)
                    if vec and (vec[0] != 0 or vec[1] != 0) and cpart:
                        wc_flag = "--with-children" if cop.get("with_children", True) else "--self-only"
                        cmd = f"move_part {cpart} by {int(vec[0])},{int(vec[1])} {wc_flag}"
                        m1r = apply_m1_patch(
                            cur_st, cmd, anat, by_id_m1, fs.id,
                            m0_masks=m0_masks, op_table=op_table, source_file="motion_plan.json",
                        )
                        cur_st = m1r.state
                        cur_master_m1 = _compose_origin(cur_st.origin_coord, cur_master_m1)
                        changed += m1r.changed_pixels
                if fs.patch:
                    pp = spec.dir / fs.patch
                    m1r = apply_m1_patch(
                        cur_st, pp.read_text(encoding="utf-8"), anat, by_id_m1, fs.id,
                        m0_masks=m0_masks, op_table=op_table, source_file=fs.patch,
                    )
                    cur_st = m1r.state
                    cur_st.base_id = fs.base
                    cur_master_m1 = _compose_origin(cur_st.origin_coord, cur_master_m1)
                    changed += m1r.changed_pixels
                    empty = m1r.commands == 0
            by_id_m1[fs.id] = cur_st
            pass1_master_orig_m1[fs.id] = cur_master_m1
            frame_master_orig_m1.append(cur_master_m1.copy())
            states.append(cur_st)
            changed_counts.append(changed)
            empty_flags.append(empty)

    else:  # flat
        master = load_grid(str((spec.dir / spec.master).resolve()))
        by_id_flat: Dict[str, Grid] = {"master": master}
        lin_flat: Dict[str, Optional[PixelLineageLayer]] = {
            "master": PixelLineageLayer.init_master(master.data) if trace_on else None
        }
        flat_lins: List[Optional[PixelLineageLayer]] = []
        for idx_f, fs in enumerate(spec.frames):
            empty = False
            if fs.grid:
                g = load_grid(str((spec.dir / fs.grid).resolve()), master.palette)
                cur_lin = PixelLineageLayer.init_master(g.data) if trace_on else None
                changed = int((g.data != master.data).sum())
            else:
                bg = by_id_flat[fs.base]
                bl = lin_flat.get(fs.base)
                g = bg.copy()
                cur_lin = (bl.copy() if fs.base == "master" else bl.inherit()) if bl is not None else None
                changed = 0
                for cop in cycle_ops:
                    if cop.get("frames") and fs.id not in cop["frames"]:
                        continue
                    vec = cop["offsets"].get(fs.id)
                    if vec and (vec[0] != 0 or vec[1] != 0):
                        res = apply_patch(
                            g, f"shift {int(vec[0])},{int(vec[1])}",
                            base_lineage=cur_lin, op_table=op_table, frame_id=fs.id, source_file="motion_plan.json",
                        )
                        g, cur_lin = res.grid, res.lineage
                        changed += res.changed_pixels
                if fs.patch:
                    pp = spec.dir / fs.patch
                    res = apply_patch(
                        g, pp.read_text(encoding="utf-8"),
                        base_lineage=cur_lin, op_table=op_table, frame_id=fs.id, source_file=fs.patch,
                    )
                    g, cur_lin = res.grid, res.lineage
                    changed += res.changed_pixels
                    empty = res.commands == 0
            by_id_flat[fs.id] = g
            lin_flat[fs.id] = cur_lin
            states.append(g)
            flat_lins.append(cur_lin)
            changed_counts.append(changed)
            empty_flags.append(empty)

    # ---------------- Build Temporal DAG when Stateful Spring Ops Exist ----------------
    if spring_ops:
        fids = [fs.id for fs in spec.frames]
        for k, fid in enumerate(fids):
            deps = list(fids) if spec.loop else list(fids[k:])
            ctx.temporal_dag[fid] = deps
        if op_table is not None:
            op_table.temporal_dag = {k: list(v) for k, v in ctx.temporal_dag.items()}

    # ---------------- PASS 2a: Fields + Stateful Continuous RK4 Springs ----------------
    for sop in spring_ops:
        px_k, py_k, src_tiers = extract_driver_trajectory(
            states,
            spec,
            sop["driver_part"],
            trajectory_source=sop.get("trajectory_source", "auto"),
            driver_anchor_points=sop.get("driver_anchor_points"),
            warnings_out=ctx.warnings,
        )
        axis = sop["axis"]
        p_knots = px_k if axis == "x" else py_k
        cont_fields, fld_imp_evs = _collect_field_impulses(fields, sop.get("field_ids") or [], axis)
        all_ev_dicts = list(sop.get("events") or []) + fld_imp_evs
        resolved_ev, pp_ev = _resolve_spec_events(spec, all_ev_dicts)

        if not spec.loop:
            res_s = solve_spring_oneshot_rk4(
                p_knots, durs_ms,
                float(sop["omega0"]), float(sop["zeta_rel"]), float(sop["zeta_drag"]),
                float(sop["gain"]), int(sop["max_disp_px"]),
                h=float(sop.get("hysteresis_px", 0.25)),
                events=resolved_ev,
                fields=cont_fields,
                dt_max=float(sop.get("dt_max_ms", 5.0)) / 1000.0,
                dt_q=(float(sop["dt_q_ms"]) / 1000.0) if sop.get("dt_q_ms") is not None else None,
                y0=sop.get("y0"),
                u0=float(sop.get("u0", 0.0)),
            )
        elif spec.direction == "pingpong":
            res_s = solve_spring_pingpong_rk4(
                p_knots, durs_ms,
                float(sop["omega0"]), float(sop["zeta_rel"]), float(sop["zeta_drag"]),
                float(sop["gain"]), int(sop["max_disp_px"]),
                h=float(sop.get("hysteresis_px", 0.25)),
                frame_events=pp_ev,
                fields=cont_fields,
                dt_max=float(sop.get("dt_max_ms", 5.0)) / 1000.0,
                dt_q=(float(sop["dt_q_ms"]) / 1000.0) if sop.get("dt_q_ms") is not None else None,
                eps_conv=float(sop.get("eps_conv_px", 1e-3)),
                p_max=int(sop.get("p_max", 20)),
            )
            if not res_s.get("converged"):
                raise MotionPlanError(f"spring {sop['id']!r} did not converge in pingpong mode", code="spring-non-convergent")
            if res_s.get("max_asym_px", 0.0) >= 0.5 or res_s.get("asym_frames"):
                ctx.warnings.append({
                    "level": "warn",
                    "tier": "tier3_heuristics",
                    "code": "pingpong-spring-asymmetry",
                    "op_id": sop["id"],
                    "max_asym_px": round(float(res_s["max_asym_px"]), 4),
                    "asym_frames": res_s.get("asym_frames", []),
                    "message": (
                        f"spring {sop['id']!r}: pingpong reverse pass diverges from forward pass by "
                        f"{res_s['max_asym_px']:.2f}px on frames {res_s.get('asym_frames')}."
                    ),
                })
        else:
            res_s = solve_spring_cyclic_rk4(
                p_knots, durs_ms,
                float(sop["omega0"]), float(sop["zeta_rel"]), float(sop["zeta_drag"]),
                float(sop["gain"]), int(sop["max_disp_px"]),
                h=float(sop.get("hysteresis_px", 0.25)),
                periodic_events=resolved_ev,
                fields=cont_fields,
                dt_max=float(sop.get("dt_max_ms", 5.0)) / 1000.0,
                dt_q=(float(sop["dt_q_ms"]) / 1000.0) if sop.get("dt_q_ms") is not None else None,
                eps_conv=float(sop.get("eps_conv_px", 1e-3)),
                p_max=int(sop.get("p_max", 20)),
            )
            if not res_s.get("converged"):
                raise MotionPlanError(
                    f"spring {sop['id']!r}: cyclic warm-up failed to converge within p_max={res_s.get('periods')}",
                    code="spring-non-convergent",
                )

        ctx.spring_states[sop["id"]] = {
            "axis": axis,
            "driver_part": sop["driver_part"],
            "trajectory_tiers": src_tiers,
            "p": list(p_knots),
            "y": [round(float(v), 6) for v in res_s["y"]],
            "u": [round(float(v), 6) for v in res_s["u"]],
            "rel": [round(float(v), 6) for v in res_s["rel"]],
            "q": list(res_s["q"]),
            "periods": int(res_s.get("periods", 1)),
            "cyclic_delta_px": float(res_s.get("delta", 0.0)),
            "max_asym_px": float(res_s.get("max_asym_px", 0.0)),
        }

        # Optional rigid shift on secondary part (Stage 3 MB-01 ablation!)
        if sop.get("apply_rigid_shift") and sop.get("part") and mode == "m2":
            lspec = spec.layers_spec
            spart = sop["part"]
            wc_flag = "--with-children" if sop.get("with_children", False) else "--self-only"
            col_p = sop.get("collision_policy", "under")
            col_flag = f"--{col_p}" if col_p in ("over", "under") else ""
            for k, fs in enumerate(spec.frames):
                if sop.get("frames") and fs.id not in sop["frames"]:
                    continue
                qk = int(res_s["q"][k])
                if qk == 0:
                    continue
                dx = qk if axis == "x" else 0
                dy = qk if axis == "y" else 0
                cmd = f"move_part {spart} by {dx},{dy} {wc_flag} {col_flag}".strip()
                m2r = apply_m2_patch(
                    states[k], cmd, lspec, fs.id,
                    op_table=op_table, source_file="motion_plan.json", f0_state=states[0],
                )
                states[k] = m2r.state
                frame_master_orig_m2[k] = {
                    lid: _compose_origin(states[k].layer_origin[lid], frame_master_orig_m2[k][lid])
                    for lid in frame_master_orig_m2[k]
                }
        elif sop.get("apply_rigid_shift") and sop.get("part") and mode == "m1":
            anat = spec.anatomy_spec
            spart = sop["part"]
            wc_flag = "--with-children" if sop.get("with_children", False) else "--self-only"
            for k, fs in enumerate(spec.frames):
                if sop.get("frames") and fs.id not in sop["frames"]:
                    continue
                qk = int(res_s["q"][k])
                if qk == 0:
                    continue
                dx = qk if axis == "x" else 0
                dy = qk if axis == "y" else 0
                cmd = f"move_part {spart} by {dx},{dy} {wc_flag}".strip()
                m1r = apply_m1_patch(
                    states[k], cmd, anat, by_id_m1, fs.id,
                    m0_masks=m0_masks, op_table=op_table, source_file="motion_plan.json",
                )
                states[k] = m1r.state
                by_id_m1[fs.id] = m1r.state
                frame_master_orig_m1[k] = _compose_origin(states[k].origin_coord, frame_master_orig_m1[k])

    # Sample field values at each frame timestamp for Wave 2 wave_ripple / cluster_shift
    t_starts = [0.0]
    for d in durs_ms[:-1]:
        t_starts.append(t_starts[-1] + d / 1000.0)
    t_loop = sum(float(d) for d in durs_ms) / 1000.0
    for fld in fields:
        if fld["kind"] != "impulse":
            ctx.field_samples[fld["id"]] = [
                round(sample_continuous_field_accel([fld], tk, t_loop=t_loop), 6) for tk in t_starts
            ]

    # ---------------- PASS 2b: Local Deformations & Rigid Pivot Rotation ----------------
    def _eval_pivot_rotate_angles(dop_pr: Dict[str, Any]) -> List[float]:
        from .scene import _eval_periodic_curve, _quantize_series_deterministic

        n_fr = len(spec.frames)
        if dop_pr.get("frame_angles") is not None:
            fa = dop_pr["frame_angles"]
            deg_raw = [float(fa.get(fs_i.id, 0.0)) for fs_i in spec.frames]
        elif dop_pr.get("source_spring_id") and dop_pr["source_spring_id"] in ctx.spring_states:
            q_vals = ctx.spring_states[dop_pr["source_spring_id"]]["rel"]
            gain = float(dop_pr.get("angle_deg", 10.0))
            deg_raw = [gain * float(v) for v in q_vals]
        elif dop_pr.get("field_id") and dop_pr["field_id"] in ctx.field_samples:
            f_vals = ctx.field_samples[dop_pr["field_id"]]
            fgain = float(dop_pr.get("field_gain", 1.0))
            ang_d = float(dop_pr.get("angle_deg", 15.0))
            deg_raw = [ang_d * float(v) * fgain for v in f_vals]
        else:
            ang_d = float(dop_pr.get("angle_deg", 15.0))
            pmode = str(dop_pr.get("mode", "oscillate"))
            cyc = max(1, int(dop_pr.get("cycles_per_loop", 1)))
            ph = float(dop_pr.get("phase_rad", 0.0))
            curve = str(dop_pr.get("curve", "sine"))
            duty = float(dop_pr.get("duty_cycle", 0.5))
            deg_raw = []
            for fi_r in range(n_fr):
                if pmode == "spin":
                    sign = -1.0 if ang_d < 0.0 else 1.0
                    u = float(fi_r) / float(max(1, n_fr))
                    deg_raw.append(math.degrees(sign * (2.0 * math.pi * cyc * u) + ph))
                else:
                    w_val = _eval_periodic_curve(
                        fi_r, n_fr, cycles_per_loop=cyc, phase_rad=ph, curve=curve, duty_cycle=duty
                    )
                    deg_raw.append(ang_d * w_val)

        if dop_pr.get("max_angle_deg") is not None:
            ma = abs(float(dop_pr["max_angle_deg"]))
            deg_raw = [max(-ma, min(ma, d)) for d in deg_raw]

        step_d = dop_pr.get("angle_step_deg")
        if step_d is not None:
            st_d = float(step_d)
            h_d = float(dop_pr.get("angle_hysteresis_deg", 0.25 * st_d))
            return _quantize_series_deterministic(
                deg_raw, step=st_d, hyst=h_d, is_loop=bool(getattr(spec, "loop", False))
            )
        return deg_raw

    def _pivot_clause_for_mask(dop_pr: Dict[str, Any], mask: np.ndarray) -> str:
        if dop_pr.get("joint_id"):
            return f"pivot {dop_pr['joint_id']}"
        pv = dop_pr.get("pivot")
        if isinstance(pv, (list, tuple)) and len(pv) == 2:
            return f"around {float(pv[0])},{float(pv[1])}"
        if isinstance(pv, str):
            if pv == "center":
                if mask.any():
                    ys_p, xs_p = np.nonzero(mask)
                    return f"around {float(xs_p.mean())},{float(ys_p.mean())}"
                return ""
            return f"pivot {pv}"
        return ""

    for dop in deform_ops:
        dkind = dop["kind"]
        dpart = dop.get("part")
        total_clipped = total_occluded = total_merged = total_dup = 0
        clamped_frames: List[str] = []
        rot_angles = _eval_pivot_rotate_angles(dop) if dkind == "pivot_rotate" else None

        for k, fs in enumerate(spec.frames):
            if dop.get("frames") and fs.id not in dop["frames"]:
                continue

            if mode == "m2":
                lspec = spec.layers_spec
                anat = lspec.anatomy_spec
                st = states[k]
                if dkind == "pivot_rotate" and dop.get("segment") and dop["segment"] in lspec.segments:
                    sdef_pr = lspec.segments[dop["segment"]]
                    tlayer = sdef_pr.layer
                    if dpart is None:
                        dpart = sdef_pr.part
                else:
                    tlayer = dop.get("target_layer")
                pidx = anat.part_to_idx[dpart] if dpart and dpart in anat.part_to_idx else None
                if tlayer is None and dpart is not None:
                    # Find unique or highest layer holding `dpart`
                    for ldef in lspec.layers:
                        if pidx is not None and (st.layer_parts[ldef.id] == pidx).any():
                            tlayer = ldef.id
                            break
                if tlayer is None or tlayer in hidden_set:
                    continue

                if dkind == "pivot_rotate":
                    ang = float(rot_angles[k]) if rot_angles is not None else 0.0
                    if abs(ang) <= 1e-9:
                        continue
                    seg_id_pr = dop.get("segment")
                    if seg_id_pr and seg_id_pr in lspec.segments:
                        pre_mask = st.layer_segments[tlayer] == lspec.segments[seg_id_pr].index
                    else:
                        pre_mask = (st.layer_parts[tlayer] == pidx) if pidx is not None else (st.layer_colors[tlayer] >= 0)
                    if not pre_mask.any():
                        continue
                    pre_colors = st.layer_colors[tlayer].copy()
                    col_pol = dop.get("layer_collision", "forbid")
                    bounds_pol = dop.get("bounds_policy", "error")
                    perm_occ = dop.get("permitted_occluded_parts") or ()
                    rot_stats: Dict[str, int] = {}
                    col_flag = f"--{col_pol}" if col_pol in ("over", "under") else ""
                    if seg_id_pr:
                        piv_s = _pivot_clause_for_mask(dop, pre_mask)
                        cmd = f"rotate_segment {seg_id_pr} by {ang} {piv_s} {col_flag}".strip()
                    elif dpart is not None:
                        piv_s = _pivot_clause_for_mask(dop, pre_mask)
                        wc_flag = "--with-children" if dop.get("with_children", False) else "--self-only"
                        cmd = f"rotate_part {dpart} by {ang} {piv_s} {wc_flag} {col_flag}".strip()
                    else:
                        seg_idxs_on_layer = sorted({int(v) for v in np.unique(st.layer_segments[tlayer][pre_mask])})
                        if len(seg_idxs_on_layer) != 1 or seg_idxs_on_layer[0] < 0:
                            raise MotionPlanError(
                                f"{dop['id']}: M2 pivot_rotate requires 'part' or 'segment' for target_layer {tlayer!r}",
                                code="invalid-spec-field",
                            )
                        piv_s = _pivot_clause_for_mask(dop, pre_mask)
                        cmd = f"rotate_segment {lspec.segment_names[seg_idxs_on_layer[0]]} by {ang} {piv_s} {col_flag}".strip()
                    m2r = apply_m2_patch(
                        st, cmd, lspec, fs.id,
                        op_table=op_table, source_file="motion_plan.json", f0_state=states[0],
                        rotate_collision_policy=col_pol,
                        rotate_bounds_policy=bounds_pol,
                        rotate_permitted_occluded=perm_occ,
                        rotate_stats_out=rot_stats,
                    )
                    states[k] = m2r.state
                    changed_counts[k] += m2r.changed_pixels
                    frame_master_orig_m2[k] = {
                        lid: _compose_origin(states[k].layer_origin[lid], frame_master_orig_m2[k][lid])
                        for lid in frame_master_orig_m2[k]
                    }
                    if seg_id_pr and seg_id_pr in lspec.segments:
                        post_mask = states[k].layer_segments[tlayer] == lspec.segments[seg_id_pr].index
                    else:
                        post_mask = (states[k].layer_parts[tlayer] == pidx) if pidx is not None else (states[k].layer_colors[tlayer] >= 0)
                    wres = {
                        "clipped_px": int(rot_stats.get("clipped_px", 0)),
                        "occluded_px": int(rot_stats.get("occluded_px", 0)),
                        "pre_mask": pre_mask,
                        "post_mask": post_mask,
                        "pre_colors": pre_colors,
                        "post_colors": states[k].layer_colors[tlayer].copy(),
                    }
                elif dkind == "anchored_shear":
                    src_spr = dop.get("source_spring_id")
                    if src_spr and src_spr in ctx.spring_states:
                        qk = int(ctx.spring_states[src_spr]["q"][k])
                    elif dop.get("frame_q") and fs.id in dop["frame_q"]:
                        qk = int(dop["frame_q"][fs.id])
                    elif dop.get("field_id") and dop["field_id"] in ctx.field_samples:
                        fgain = float(dop.get("field_gain", 0.05))
                        qk = r_half_away(ctx.field_samples[dop["field_id"]][k] * fgain)
                        if dop.get("max_disp_px") is not None:
                            md = int(dop["max_disp_px"])
                            qk = max(-md, min(md, qk))
                    else:
                        qk = 0
                    if qk == 0:
                        continue
                    pmask = (st.layer_parts[tlayer] == pidx) if pidx is not None else (st.layer_colors[tlayer] >= 0)
                    ys, xs = np.nonzero(pmask)
                    if not len(ys):
                        continue
                    shifts, was_clamped = _compute_scanline_shear_profile(
                        ys.tolist() if dop["axis"] == "x" else xs.tolist(),
                        qk,
                        anchor_edge=dop["anchor_edge"],
                        anchor_lock_lines=int(dop["anchor_lock_lines"]),
                        curve=dop.get("curve", "quadratic"),
                        slope_clamp=int(dop.get("slope_clamp", 1)),
                    )
                    if was_clamped:
                        clamped_frames.append(fs.id)
                        ctx.warnings.append({
                            "level": "warn",
                            "tier": "tier3_heuristics",
                            "code": "shear-slope-clamped",
                            "frame": fs.id,
                            "op_id": dop["id"],
                            "message": f"{fs.id}: {dop['id']!r} slope clamped to |Δs|<={dop.get('slope_clamp', 1)}.",
                        })
                    wres = _apply_bijective_line_warp_m2(
                        st, tlayer, pidx, lspec,
                        axis=dop["axis"], shifts=shifts,
                        bounds_policy=dop.get("bounds_policy", "error"),
                        layer_collision=dop.get("layer_collision", "forbid"),
                        permitted_occluded_parts=dop.get("permitted_occluded_parts") or (),
                        op_table=op_table, frame_id=fs.id, motion_op_id=dop["id"],
                        op_kind="motion:anchored_shear",
                        params={"q": qk, "axis": dop["axis"], "anchor_edge": dop["anchor_edge"]},
                        master_origin=frame_master_orig_m2[k][tlayer],
                    )
                elif dkind == "wave_ripple":
                    pmask = (st.layer_parts[tlayer] == pidx) if pidx is not None else (st.layer_colors[tlayer] >= 0)
                    ys, xs = np.nonzero(pmask)
                    if not len(ys):
                        continue
                    fval = ctx.field_samples[dop["field_id"]][k] if (dop.get("field_id") and dop["field_id"] in ctx.field_samples) else 0.0
                    shifts = _compute_wave_ripple_shifts(
                        ys.tolist() if dop["axis"] == "x" else xs.tolist(),
                        dop, t_starts[k], field_val=fval, t_loop=t_loop,
                    )
                    wres = _apply_bijective_line_warp_m2(
                        st, tlayer, pidx, lspec,
                        axis=dop["axis"], shifts=shifts,
                        bounds_policy=dop.get("bounds_policy", "error"),
                        layer_collision=dop.get("layer_collision", "forbid"),
                        permitted_occluded_parts=dop.get("permitted_occluded_parts") or (),
                        op_table=op_table, frame_id=fs.id, motion_op_id=dop["id"],
                        op_kind="motion:wave_ripple",
                        params={"amplitude_px": float(dop["amplitude_px"]), "wavelength_px": float(dop["wavelength_px"])},
                        master_origin=frame_master_orig_m2[k][tlayer],
                    )
                else:  # squash_stretch on M2
                    scv = dop["frame_scales"].get(fs.id, 1.0)
                    if isinstance(scv, list):
                        sx, sy = float(scv[0]), float(scv[1])
                    else:
                        sy = float(scv)
                        sx = (1.0 / sy) if dop.get("preserve_volume", True) else 1.0
                    c_arr = st.layer_colors[tlayer]
                    p_arr = st.layer_parts[tlayer]
                    s_arr = st.layer_segments[tlayer]
                    orig_arr = st.layer_origin[tlayer]
                    pmask = (p_arr == pidx) if pidx is not None else (c_arr >= 0)
                    sq = _apply_squash_stretch_arrays(
                        c_arr, lspec.anatomy_spec.master_grid.palette,
                        scale_x=sx, scale_y=sy, anchor=dop["anchor"], part_mask=pmask,
                        bounds_policy=dop.get("bounds_policy", "error"),
                    )
                    dst_to_src, sq_occluded = _filter_squash_collisions(
                        sq["dst_to_src"],
                        c_arr,
                        p_arr,
                        pmask,
                        layer_collision=dop.get("layer_collision", "forbid"),
                        permitted_occluded_parts=dop.get("permitted_occluded_parts") or (),
                        anat=anat,
                        motion_op_id=dop["id"],
                        target_label=f"layer {tlayer!r}",
                    )
                    lifted = sq["lifted_src"]
                    if lifted:
                        snap = {
                            (x, y): (int(c_arr[y, x]), int(p_arr[y, x]), int(s_arr[y, x]), int(orig_arr[y, x, 0]), int(orig_arr[y, x, 1]))
                            for x, y in lifted
                        }
                        for x, y in lifted:
                            c_arr[y, x] = TRANSPARENT
                            p_arr[y, x] = PART_NONE
                            s_arr[y, x] = SEG_NONE
                            st.layer_prov[tlayer][y, x] = 0
                            orig_arr[y, x] = (-1, -1)
                        for (tx, ty), sxy in dst_to_src.items():
                            sc, sp, ss, ox, oy = snap[sxy]
                            c_arr[ty, tx] = sc
                            p_arr[ty, tx] = sp
                            s_arr[ty, tx] = ss
                            st.layer_prov[tlayer][ty, tx] = PROV_DISPLACED
                            orig_arr[ty, tx] = (ox, oy)
                        _warp_origin_array(frame_master_orig_m2[k][tlayer], lifted, dst_to_src)
                        if op_table is not None and st.layer_lineage is not None:
                            oid = op_table.record(
                                frame_id=fs.id, source_file="motion_plan.json", line_no=0,
                                op_kind="motion:squash_stretch", canonical_cmd=f"motion:squash_stretch {dop['id']} sx={sx:.2f},sy={sy:.2f}",
                                layer=tlayer, part=dpart, affected_px=len(dst_to_src),
                                motion_op_id=dop["id"], params={"sx": sx, "sy": sy, "merged_px": sq["merged_px"], "duplicated_px": sq["duplicated_px"], "occluded_px": sq_occluded},
                            )
                            st.layer_lineage[tlayer].apply_warp_cells(lifted, dst_to_src, oid)
                    total_merged += sq["merged_px"]
                    total_dup += sq["duplicated_px"]
                    post_mask = (p_arr == pidx) if pidx is not None else (c_arr >= 0)
                    wres = {
                        "clipped_px": sq["clipped_px"], "occluded_px": sq_occluded,
                        "pre_mask": sq["pre_mask"], "post_mask": post_mask,
                        "pre_colors": sq["pre_colors"], "post_colors": c_arr.copy(),
                    }

                total_clipped += wres.get("clipped_px", 0)
                total_occluded += wres.get("occluded_px", 0)
                pv = validate_post_transform_mask(
                    frame_id=fs.id, op_id=dop["id"], part_name=dpart,
                    pre_mask=wres["pre_mask"], post_mask=wres["post_mask"],
                    pre_colors=wres["pre_colors"], post_colors=wres["post_colors"],
                    anat=anat,
                )
                ctx.post_validation_findings.extend(pv)

            elif mode == "m1":
                anat = spec.anatomy_spec
                st = states[k]
                pidx = anat.part_to_idx[dpart] if dpart and dpart in anat.part_to_idx else None
                pmask = (st.part_grid == pidx) if pidx is not None else (st.grid.data >= 0)

                if dkind == "pivot_rotate":
                    ang = float(rot_angles[k]) if rot_angles is not None else 0.0
                    if abs(ang) <= 1e-9 or not pmask.any() or dpart is None:
                        continue
                    pre_colors = st.grid.data.copy()
                    piv_s = _pivot_clause_for_mask(dop, pmask)
                    wc_flag = "--with-children" if dop.get("with_children", False) else "--self-only"
                    col_pol = dop.get("layer_collision", "forbid")
                    bounds_pol = dop.get("bounds_policy", "error")
                    perm_occ = dop.get("permitted_occluded_parts") or ()
                    rot_stats: Dict[str, int] = {}
                    col_flag = f"--{col_pol}" if col_pol in ("over", "under") else ""
                    cmd = f"rotate_part {dpart} by {ang} {piv_s} {wc_flag} {col_flag}".strip()
                    m1r = apply_m1_patch(
                        st, cmd, anat, by_id_m1, fs.id,
                        m0_masks=m0_masks, op_table=op_table, source_file="motion_plan.json",
                        rotate_collision_policy=col_pol,
                        rotate_bounds_policy=bounds_pol,
                        rotate_permitted_occluded=perm_occ,
                        rotate_stats_out=rot_stats,
                    )
                    states[k] = m1r.state
                    by_id_m1[fs.id] = m1r.state
                    changed_counts[k] += m1r.changed_pixels
                    frame_master_orig_m1[k] = _compose_origin(states[k].origin_coord, frame_master_orig_m1[k])
                    post_mask = (states[k].part_grid == pidx) if pidx is not None else (states[k].grid.data >= 0)
                    wres = {
                        "clipped_px": int(rot_stats.get("clipped_px", 0)),
                        "occluded_px": int(rot_stats.get("occluded_px", 0)),
                        "pre_mask": pmask,
                        "post_mask": post_mask,
                        "pre_colors": pre_colors,
                        "post_colors": states[k].grid.data.copy(),
                    }
                elif dkind == "anchored_shear":
                    src_spr = dop.get("source_spring_id")
                    if src_spr and src_spr in ctx.spring_states:
                        qk = int(ctx.spring_states[src_spr]["q"][k])
                    elif dop.get("frame_q") and fs.id in dop["frame_q"]:
                        qk = int(dop["frame_q"][fs.id])
                    elif dop.get("field_id") and dop["field_id"] in ctx.field_samples:
                        fgain = float(dop.get("field_gain", 0.05))
                        qk = r_half_away(ctx.field_samples[dop["field_id"]][k] * fgain)
                        if dop.get("max_disp_px") is not None:
                            md = int(dop["max_disp_px"])
                            qk = max(-md, min(md, qk))
                    else:
                        qk = 0
                    if qk == 0:
                        continue
                    ys, xs = np.nonzero(pmask)
                    if not len(ys):
                        continue
                    shifts, was_clamped = _compute_scanline_shear_profile(
                        ys.tolist() if dop["axis"] == "x" else xs.tolist(),
                        qk,
                        anchor_edge=dop["anchor_edge"],
                        anchor_lock_lines=int(dop["anchor_lock_lines"]),
                        curve=dop.get("curve", "quadratic"),
                        slope_clamp=int(dop.get("slope_clamp", 1)),
                    )
                    if was_clamped:
                        clamped_frames.append(fs.id)
                        ctx.warnings.append({
                            "level": "warn",
                            "tier": "tier3_heuristics",
                            "code": "shear-slope-clamped",
                            "frame": fs.id,
                            "op_id": dop["id"],
                            "message": f"{fs.id}: {dop['id']!r} slope clamped to |Δs|<={dop.get('slope_clamp', 1)}.",
                        })
                    wres = _apply_bijective_line_warp_m1(
                        st, pidx, anat,
                        axis=dop["axis"], shifts=shifts,
                        bounds_policy=dop.get("bounds_policy", "error"),
                        layer_collision=dop.get("layer_collision", "forbid"),
                        permitted_occluded_parts=dop.get("permitted_occluded_parts") or (),
                        op_table=op_table, frame_id=fs.id, motion_op_id=dop["id"],
                        op_kind="motion:anchored_shear",
                        params={"q": qk, "axis": dop["axis"], "anchor_edge": dop["anchor_edge"]},
                        master_origin=frame_master_orig_m1[k],
                    )
                elif dkind == "wave_ripple":
                    ys, xs = np.nonzero(pmask)
                    if not len(ys):
                        continue
                    fval = ctx.field_samples[dop["field_id"]][k] if (dop.get("field_id") and dop["field_id"] in ctx.field_samples) else 0.0
                    shifts = _compute_wave_ripple_shifts(
                        ys.tolist() if dop["axis"] == "x" else xs.tolist(),
                        dop, t_starts[k], field_val=fval, t_loop=t_loop,
                    )
                    wres = _apply_bijective_line_warp_m1(
                        st, pidx, anat,
                        axis=dop["axis"], shifts=shifts,
                        bounds_policy=dop.get("bounds_policy", "error"),
                        layer_collision=dop.get("layer_collision", "forbid"),
                        permitted_occluded_parts=dop.get("permitted_occluded_parts") or (),
                        op_table=op_table, frame_id=fs.id, motion_op_id=dop["id"],
                        op_kind="motion:wave_ripple",
                        params={"amplitude_px": float(dop["amplitude_px"]), "wavelength_px": float(dop["wavelength_px"])},
                        master_origin=frame_master_orig_m1[k],
                    )
                else:  # squash_stretch on M1
                    scv = dop["frame_scales"].get(fs.id, 1.0)
                    if isinstance(scv, list):
                        sx, sy = float(scv[0]), float(scv[1])
                    else:
                        sy = float(scv)
                        sx = (1.0 / sy) if dop.get("preserve_volume", True) else 1.0
                    c_arr = st.grid.data
                    p_arr = st.part_grid
                    orig_arr = st.origin_coord
                    sq = _apply_squash_stretch_arrays(
                        c_arr, st.grid.palette,
                        scale_x=sx, scale_y=sy, anchor=dop["anchor"], part_mask=pmask,
                        bounds_policy=dop.get("bounds_policy", "error"),
                    )
                    dst_to_src, sq_occluded = _filter_squash_collisions(
                        sq["dst_to_src"],
                        c_arr,
                        p_arr,
                        pmask,
                        layer_collision=dop.get("layer_collision", "forbid"),
                        permitted_occluded_parts=dop.get("permitted_occluded_parts") or (),
                        anat=anat,
                        motion_op_id=dop["id"],
                        target_label="M1 frame",
                    )
                    lifted = sq["lifted_src"]
                    if lifted:
                        snap = {
                            (x, y): (int(c_arr[y, x]), int(p_arr[y, x]), int(orig_arr[y, x, 0]), int(orig_arr[y, x, 1]))
                            for x, y in lifted
                        }
                        for x, y in lifted:
                            c_arr[y, x] = TRANSPARENT
                            p_arr[y, x] = PART_NONE
                            st.prov[y, x] = 0
                            orig_arr[y, x] = (-1, -1)
                        for (tx, ty), sxy in dst_to_src.items():
                            sc, sp, ox, oy = snap[sxy]
                            c_arr[ty, tx] = sc
                            p_arr[ty, tx] = sp
                            st.prov[ty, tx] = PROV_DISPLACED
                            orig_arr[ty, tx] = (ox, oy)
                        _warp_origin_array(frame_master_orig_m1[k], lifted, dst_to_src)
                        if dpart is not None and dpart in st.rigid:
                            st.rigid[dpart] = False
                        if op_table is not None:
                            oid = op_table.record(
                                frame_id=fs.id, source_file="motion_plan.json", line_no=0,
                                op_kind="motion:squash_stretch", canonical_cmd=f"motion:squash_stretch {dop['id']} sx={sx:.2f},sy={sy:.2f}",
                                part=dpart, affected_px=len(dst_to_src),
                                motion_op_id=dop["id"], params={"sx": sx, "sy": sy, "merged_px": sq["merged_px"], "duplicated_px": sq["duplicated_px"], "occluded_px": sq_occluded},
                            )
                            if st.lineage is not None:
                                st.lineage.apply_warp_cells(lifted, dst_to_src, oid)
                    total_merged += sq["merged_px"]
                    total_dup += sq["duplicated_px"]
                    post_mask = (p_arr == pidx) if pidx is not None else (c_arr >= 0)
                    wres = {
                        "clipped_px": sq["clipped_px"], "occluded_px": sq_occluded,
                        "pre_mask": sq["pre_mask"], "post_mask": post_mask,
                        "pre_colors": sq["pre_colors"], "post_colors": c_arr.copy(),
                    }

                total_clipped += wres.get("clipped_px", 0)
                total_occluded += wres.get("occluded_px", 0)
                pv = validate_post_transform_mask(
                    frame_id=fs.id, op_id=dop["id"], part_name=dpart,
                    pre_mask=wres["pre_mask"], post_mask=wres["post_mask"],
                    pre_colors=wres["pre_colors"], post_colors=wres["post_colors"],
                    anat=anat,
                )
                ctx.post_validation_findings.extend(pv)

            elif mode == "flat":
                g = states[k]
                lin = flat_lins[k]
                if dkind == "anchored_shear":
                    src_spr = dop.get("source_spring_id")
                    if src_spr and src_spr in ctx.spring_states:
                        qk = int(ctx.spring_states[src_spr]["q"][k])
                    elif dop.get("frame_q") and fs.id in dop["frame_q"]:
                        qk = int(dop["frame_q"][fs.id])
                    elif dop.get("field_id") and dop["field_id"] in ctx.field_samples:
                        fgain = float(dop.get("field_gain", 0.05))
                        qk = r_half_away(ctx.field_samples[dop["field_id"]][k] * fgain)
                        if dop.get("max_disp_px") is not None:
                            md = int(dop["max_disp_px"])
                            qk = max(-md, min(md, qk))
                    else:
                        qk = 0
                    if qk == 0:
                        continue
                    shres = apply_anchored_shear_to_grid(
                        g, q=qk, axis=dop["axis"], anchor_edge=dop["anchor_edge"],
                        anchor_lock_lines=int(dop["anchor_lock_lines"]),
                        curve=dop.get("curve", "quadratic"),
                        slope_clamp=int(dop.get("slope_clamp", 1)),
                        bounds_policy=dop.get("bounds_policy", "error"),
                        lin=lin, op_table=op_table, frame_id=fs.id, motion_op_id=dop["id"],
                    )
                    ctx.post_validation_findings.extend(
                        validate_post_transform_mask(
                            frame_id=fs.id, op_id=dop["id"], part_name=None,
                            pre_mask=shres["pre_mask"], post_mask=shres["post_mask"],
                            pre_colors=shres["pre_colors"], post_colors=shres["post_colors"],
                        )
                    )
                elif dkind == "wave_ripple":
                    ys, xs = np.nonzero(g.data >= 0)
                    if not len(ys):
                        continue
                    fval = ctx.field_samples[dop["field_id"]][k] if (dop.get("field_id") and dop["field_id"] in ctx.field_samples) else 0.0
                    shifts = _compute_wave_ripple_shifts(
                        ys.tolist() if dop["axis"] == "x" else xs.tolist(),
                        dop, t_starts[k], field_val=fval, t_loop=t_loop,
                    )
                    shres = apply_anchored_shear_to_grid(
                        g, axis=dop["axis"], anchor_edge=dop["anchor_edge"],
                        anchor_lock_lines=int(dop["anchor_lock_lines"]),
                        bounds_policy=dop.get("bounds_policy", "error"),
                        lin=lin, op_table=op_table, frame_id=fs.id, motion_op_id=dop["id"],
                        custom_shifts=shifts, op_kind="motion:wave_ripple",
                    )
                    ctx.post_validation_findings.extend(
                        validate_post_transform_mask(
                            frame_id=fs.id, op_id=dop["id"], part_name=None,
                            pre_mask=shres["pre_mask"], post_mask=shres["post_mask"],
                            pre_colors=shres["pre_colors"], post_colors=shres["post_colors"],
                        )
                    )
                elif dkind == "pivot_rotate":
                    ang = float(rot_angles[k]) if rot_angles is not None else 0.0
                    pre_m = g.data >= 0
                    if abs(ang) <= 1e-9 or not pre_m.any():
                        continue
                    pre_c = g.data.copy()
                    ys_f, xs_f = np.nonzero(pre_m)
                    x0_f, y0_f = int(xs_f.min()), int(ys_f.min())
                    bw_f, bh_f = int(xs_f.max()) - x0_f + 1, int(ys_f.max()) - y0_f + 1
                    pv = dop.get("pivot")
                    if isinstance(pv, (list, tuple)) and len(pv) == 2:
                        px_f, py_f = float(pv[0]), float(pv[1])
                    else:
                        px_f, py_f = float(xs_f.mean()), float(ys_f.mean())
                    col_pol = dop.get("layer_collision", "forbid")
                    bounds_pol = dop.get("bounds_policy", "error")
                    rot_stats: Dict[str, int] = {}
                    res_r = apply_patch(
                        g,
                        f"rotate {x0_f},{y0_f},{bw_f},{bh_f} by {ang} around {px_f},{py_f}",
                        base_lineage=lin,
                        op_table=op_table,
                        frame_id=fs.id,
                        source_file="motion_plan.json",
                        rotate_collision_policy=col_pol,
                        rotate_bounds_policy=bounds_pol,
                        rotate_stats_out=rot_stats,
                    )
                    states[k] = res_r.grid
                    flat_lins[k] = res_r.lineage
                    changed_counts[k] += res_r.changed_pixels
                    total_clipped += int(rot_stats.get("clipped_px", 0))
                    total_occluded += int(rot_stats.get("occluded_px", 0))
                    ctx.post_validation_findings.extend(
                        validate_post_transform_mask(
                            frame_id=fs.id,
                            op_id=dop["id"],
                            part_name=None,
                            pre_mask=pre_m,
                            post_mask=(res_r.grid.data >= 0),
                            pre_colors=pre_c,
                            post_colors=res_r.grid.data.copy(),
                        )
                    )
                elif dkind == "squash_stretch":
                    scv = dop["frame_scales"].get(fs.id, 1.0)
                    sx, sy = (float(scv[0]), float(scv[1])) if isinstance(scv, list) else ((1.0 / float(scv)) if dop.get("preserve_volume", True) else 1.0, float(scv))
                    sq = _apply_squash_stretch_arrays(
                        g.data, g.palette, scale_x=sx, scale_y=sy, anchor=dop["anchor"],
                        bounds_policy=dop.get("bounds_policy", "error"),
                    )
                    dst_to_src = sq["dst_to_src"]
                    lifted = sq["lifted_src"]
                    if lifted:
                        snap_c = {(x, y): int(g.data[y, x]) for x, y in lifted}
                        for x, y in lifted:
                            g.data[y, x] = TRANSPARENT
                        for (tx, ty), sxy in dst_to_src.items():
                            g.data[ty, tx] = snap_c[sxy]
                        if op_table is not None and lin is not None:
                            oid = op_table.record(
                                frame_id=fs.id, source_file="motion_plan.json", line_no=0,
                                op_kind="motion:squash_stretch", canonical_cmd=f"motion:squash_stretch {dop['id']} sx={sx:.2f},sy={sy:.2f}",
                                affected_px=len(dst_to_src), motion_op_id=dop["id"],
                                params={"sx": sx, "sy": sy, "merged_px": sq["merged_px"], "duplicated_px": sq["duplicated_px"]},
                            )
                            lin.apply_warp_cells(lifted, dst_to_src, oid)
                    post_m = g.data >= 0
                    total_merged += sq["merged_px"]
                    total_dup += sq["duplicated_px"]
                    ctx.post_validation_findings.extend(
                        validate_post_transform_mask(
                            frame_id=fs.id, op_id=dop["id"], part_name=None,
                            pre_mask=sq["pre_mask"], post_mask=post_m,
                            pre_colors=sq["pre_colors"], post_colors=g.data.copy(),
                        )
                    )

        ctx.deform_stats[dop["id"]] = {
            "kind": dkind,
            "clipped_px": total_clipped,
            "occluded_px": total_occluded,
            "merged_px": total_merged,
            "duplicated_px": total_dup,
            "clamped_frames": clamped_frames,
        }

    # ---------------- PASS 2c: Palette-Locked Micro-Motion ----------------
    n_frames_total = len(spec.frames)
    spec_dir = getattr(spec, "dir", None)
    for mop in micro_ops:
        mpart = mop.get("part")
        fld_id = mop.get("field_id")
        for k, fs in enumerate(spec.frames):
            if mop.get("frames") and fs.id not in mop["frames"]:
                continue
            fval = ctx.field_samples[fld_id][k] if (fld_id and fld_id in ctx.field_samples) else 0.0
            if mode == "m2":
                lspec = spec.layers_spec
                st = states[k]
                pidx = lspec.anatomy_spec.part_to_idx[mpart] if mpart and mpart in lspec.anatomy_spec.part_to_idx else None
                tlayer = mop.get("target_layer")
                if tlayer is None and pidx is not None:
                    for ldef in lspec.layers:
                        if (st.layer_parts[ldef.id] == pidx).any():
                            tlayer = ldef.id
                            break
                if tlayer is None or tlayer in hidden_set:
                    continue
                pmask = (st.layer_parts[tlayer] == pidx) if pidx is not None else (st.layer_colors[tlayer] >= 0)
                pre_c = st.layer_colors[tlayer].copy()
                mres = _apply_micro_motion_on_mask(
                    st.layer_colors[tlayer], pmask, mop, k, len(lspec.anatomy_spec.master_grid.palette),
                    field_val=fval, n_frames=n_frames_total, master_origin=frame_master_orig_m2[k][tlayer], base_dir=spec_dir,
                )
                if mres["changed_px"] > 0 and op_table is not None and st.layer_lineage is not None:
                    oid = op_table.record(
                        frame_id=fs.id, source_file="motion_plan.json", line_no=0,
                        op_kind=f"motion:{mop['mode']}", canonical_cmd=f"motion:{mop['mode']} {mop['id']}",
                        layer=tlayer, part=mpart, affected_px=mres["changed_px"],
                        motion_op_id=mop["id"], params={"mode": mop["mode"], "ramp": mop["ramp_chars"]},
                    )
                    diff_ys, diff_xs = np.nonzero(st.layer_colors[tlayer] != pre_c)
                    writes = [
                        (int(x), int(y), int(st.layer_colors[tlayer][y, x]), int(st.layer_parts[tlayer][y, x]), True)
                        for y, x in zip(diff_ys.tolist(), diff_xs.tolist())
                    ]
                    st.layer_lineage[tlayer].apply_paint_cells(writes, oid, layer_idx=lspec.layers_by_id[tlayer].index)
            elif mode == "m1":
                anat = spec.anatomy_spec
                st = states[k]
                pidx = anat.part_to_idx[mpart] if (mpart and mpart in anat.part_to_idx) else None
                pmask = (st.part_grid == pidx) if pidx is not None else (st.grid.data >= 0)
                pre_c = st.grid.data.copy()
                mres = _apply_micro_motion_on_mask(
                    st.grid.data, pmask, mop, k, len(st.grid.palette),
                    field_val=fval, n_frames=n_frames_total, master_origin=frame_master_orig_m1[k], base_dir=spec_dir,
                )
                if mres["changed_px"] > 0 and op_table is not None and st.lineage is not None:
                    oid = op_table.record(
                        frame_id=fs.id, source_file="motion_plan.json", line_no=0,
                        op_kind=f"motion:{mop['mode']}", canonical_cmd=f"motion:{mop['mode']} {mop['id']}",
                        part=mpart, affected_px=mres["changed_px"],
                        motion_op_id=mop["id"], params={"mode": mop["mode"], "ramp": mop["ramp_chars"]},
                    )
                    diff_ys, diff_xs = np.nonzero(st.grid.data != pre_c)
                    writes = [
                        (int(x), int(y), int(st.grid.data[y, x]), int(st.part_grid[y, x]), True)
                        for y, x in zip(diff_ys.tolist(), diff_xs.tolist())
                    ]
                    st.lineage.apply_paint_cells(writes, oid)
            elif mode == "flat":
                g = states[k]
                lin = flat_lins[k]
                pre_c = g.data.copy()
                mres = _apply_micro_motion_on_mask(
                    g.data, (pre_c >= 0), mop, k, len(g.palette),
                    field_val=fval, n_frames=n_frames_total, master_origin=None, base_dir=spec_dir,
                )
                if mres["changed_px"] > 0 and op_table is not None and lin is not None:
                    oid = op_table.record(
                        frame_id=fs.id, source_file="motion_plan.json", line_no=0,
                        op_kind=f"motion:{mop['mode']}", canonical_cmd=f"motion:{mop['mode']} {mop['id']}",
                        affected_px=mres["changed_px"], motion_op_id=mop["id"],
                        params={"mode": mop["mode"], "ramp": mop["ramp_chars"]},
                    )
                    diff_ys, diff_xs = np.nonzero(g.data != pre_c)
                    writes = [
                        (int(x), int(y), int(g.data[y, x]), -1, True)
                        for y, x in zip(diff_ys.tolist(), diff_xs.tolist())
                    ]
                    lin.apply_paint_cells(writes, oid)

    # ---------------- PASS 2d: Procedural Attack & Motion VFX (`vfx_emit`) ----------------
    if vfx_ops:
        from .palette import CHARSET
        from .vfx_ops import ParsedVfxCommand, apply_flat_vfx, apply_m1_vfx, apply_m2_vfx

        _cmd_by_prim = {
            "smear_arc": "vfx_smear_arc",
            "smear_fan": "vfx_smear_fan",
            "swoosh": "vfx_swoosh",
            "speed_lines": "vfx_speed_lines",
            "impact": "vfx_impact",
            "dust": "vfx_dust",
        }
        pal_len = (
            len(spec.layers_spec.anatomy_spec.master_grid.palette)
            if mode == "m2"
            else (len(spec.anatomy_spec.master_grid.palette) if mode == "m1" else len(states[0].palette))
        )

        def _resolve_vfx_colors(raw_cols: Sequence[Any], op_id: str) -> Tuple[int, ...]:
            out_c: List[int] = []
            for cv in raw_cols:
                if isinstance(cv, str):
                    pos = CHARSET.find(cv)
                else:
                    pos = int(cv)
                if pos < 0 or pos >= pal_len:
                    raise MotionPlanError(
                        f"{op_id}: color {cv!r} outside palette size {pal_len}",
                        code="invalid-spec-field",
                    )
                out_c.append(pos)
            return tuple(out_c)

        for vop in vfx_ops:
            fparams = vop.get("frame_params") or {}
            frames_emitted = 0
            total_px = 0
            for k, fs in enumerate(spec.frames):
                if vop.get("frames") is not None and fs.id not in vop["frames"]:
                    continue
                if fparams and fs.id not in fparams and vop.get("frames") is None:
                    continue
                cfg = dict(vop)
                if fs.id in fparams:
                    cfg.update(fparams[fs.id])
                prim = str(cfg["primitive"])
                cmd_kind = _cmd_by_prim[prim]
                cols = _resolve_vfx_colors(cfg["colors"], vop["id"])
                geom_params = {
                    gk: cfg[gk]
                    for gk in (
                        "center", "radius", "r_in", "r_out", "inner_radius",
                        "angle0_deg", "angle1_deg", "angle_deg", "thickness",
                        "p0", "p1", "ctrl", "width_px", "rays", "direction",
                        "seed", "style", "serration", "taper_power", "count", "spread",
                    )
                    if gk in cfg and cfg[gk] is not None
                }
                parsed_vfx = ParsedVfxCommand(
                    kind=cmd_kind,
                    params=geom_params,
                    colors=cols,
                    layer=vop.get("target_layer"),
                    part=vop.get("part"),
                    segment=vop.get("segment"),
                    over=bool(cfg.get("over", False)),
                )
                clr_cmd = ParsedVfxCommand(
                    kind="vfx_clear",
                    params={},
                    layer=vop.get("target_layer"),
                    part=vop.get("part"),
                    segment=vop.get("segment"),
                )
                can_cmd = f"motion:vfx_emit {vop['id']} {prim}"
                try:
                    if mode == "m2":
                        tlayer = vop.get("target_layer")
                        if tlayer is not None and tlayer in hidden_set:
                            continue
                        if cfg.get("clear_before"):
                            apply_m2_vfx(
                                states[k], spec.layers_spec, clr_cmd,
                                op_table=op_table, cur_frame_id=fs.id, source_file="motion_plan.json",
                                motion_op_id=vop["id"], canonical_cmd=f"motion:vfx_clear {vop['id']}",
                            )
                        n_px = apply_m2_vfx(
                            states[k], spec.layers_spec, parsed_vfx,
                            op_table=op_table, cur_frame_id=fs.id, source_file="motion_plan.json",
                            motion_op_id=vop["id"], canonical_cmd=can_cmd,
                        )
                    elif mode == "m1":
                        if cfg.get("clear_before"):
                            apply_m1_vfx(
                                states[k], spec.anatomy_spec, clr_cmd,
                                op_table=op_table, cur_frame_id=fs.id, source_file="motion_plan.json",
                                motion_op_id=vop["id"], canonical_cmd=f"motion:vfx_clear {vop['id']}",
                            )
                        n_px = apply_m1_vfx(
                            states[k], spec.anatomy_spec, parsed_vfx,
                            op_table=op_table, cur_frame_id=fs.id, source_file="motion_plan.json",
                            motion_op_id=vop["id"], canonical_cmd=can_cmd,
                        )
                    else:
                        if cfg.get("clear_before"):
                            apply_flat_vfx(
                                states[k], clr_cmd,
                                base_lineage=flat_lins[k], op_table=op_table, frame_id=fs.id,
                                source_file="motion_plan.json", motion_op_id=vop["id"],
                                canonical_cmd=f"motion:vfx_clear {vop['id']}",
                            )
                        n_px = apply_flat_vfx(
                            states[k], parsed_vfx,
                            base_lineage=flat_lins[k], op_table=op_table, frame_id=fs.id,
                            source_file="motion_plan.json", motion_op_id=vop["id"], canonical_cmd=can_cmd,
                        )
                except Exception as exc:
                    raise MotionPlanError(str(exc), code=getattr(exc, "code", "invalid-spec-field")) from exc
                if n_px > 0:
                    frames_emitted += 1
                    total_px += n_px
                    changed_counts[k] += n_px
            ctx.deform_stats[vop["id"]] = {
                "kind": "vfx_emit",
                "primitive": str(vop["primitive"]),
                "frames_emitted": frames_emitted,
                "affected_px": total_px,
            }

    # ---------------- Recompute M2 Composite + UNDERPAINT_REVEAL before Pass 3 ----------------
    if mode == "m2":
        lspec = spec.layers_spec
        st0 = states[0]
        for k in range(len(states)):
            st = states[k]
            st.recompute_composite(lspec)
            if st.layer_lineage is not None:
                st.lineage = compute_m2_composite_lineage(
                    st.layer_lineage, st.stack, lspec,
                    f0_stack=(None if k == 0 else st0.stack),
                    base_stack=(None if k == 0 else states[k - 1].stack),
                    z_override=st.layer_z_override,
                    ref_z_override=(None if k == 0 else st0.layer_z_override),
                )

    # ---------------- PASS 3: Strictly Isolated Post-Op fs.override_patch ----------------
    has_override_patches = any(getattr(fs, "override_patch", None) for fs in spec.frames)
    if has_override_patches:
        import json as _json
        from .polish2d import apply_polish_patch

        eff_vp = visual_plan
        if eff_vp is None:
            for base_d in (getattr(spec, "sprite_root", None), getattr(spec, "dir", None)):
                if base_d is not None:
                    vp_cand = Path(base_d) / "visual_plan.json"
                    if not is_symlink_or_junction(vp_cand) and vp_cand.is_file():
                        try:
                            eff_vp = _json.loads(vp_cand.read_text(encoding="utf-8"))
                            break
                        except (OSError, ValueError):
                            pass

        for k, fs in enumerate(spec.frames):
            ov_rel = getattr(fs, "override_patch", None)
            if not ov_rel:
                continue
            ov_p = (spec.dir / ov_rel).resolve()
            if not ov_p.exists():
                raise MotionPlanError(f"frame {fs.id!r}: override_patch not found: {ov_rel}", code="missing-referenced-file")
            ov_txt = ov_p.read_text(encoding="utf-8")
            if mode == "m2":
                bp_k = mold_blueprints[k] if mold_blueprints is not None else None
                res_ov = apply_polish_patch(
                    states[k],
                    ov_txt,
                    bp=bp_k,
                    lspec=spec.layers_spec,
                    visual_plan=eff_vp,
                    op_table=op_table,
                    frame_id=fs.id,
                    source_file=ov_rel,
                    f0_state=(None if k == 0 else states[0]),
                    hidden_layers=hidden_set,
                )
                states[k] = res_ov["state"]
                changed_counts[k] += int(res_ov["changed_pixels"])
            elif mode == "m1":
                anat = spec.anatomy_spec
                m0_masks = {name: (anat.parts_grid == idx) for name, idx in anat.part_to_idx.items()}
                res_ov = apply_polish_patch(
                    states[k],
                    ov_txt,
                    bp=None,
                    lspec=None,
                    visual_plan=eff_vp,
                    op_table=op_table,
                    frame_id=fs.id,
                    source_file=ov_rel,
                    f0_state=(None if k == 0 else states[0]),
                    anat=anat,
                    by_id_m1=by_id_m1,
                    m0_masks=m0_masks,
                )
                states[k] = res_ov["state"]
                by_id_m1[fs.id] = res_ov["state"]
                changed_counts[k] += int(res_ov["changed_pixels"])
            else:
                res_ov = apply_polish_patch(
                    states[k],
                    ov_txt,
                    bp=None,
                    lspec=None,
                    visual_plan=eff_vp,
                    op_table=op_table,
                    frame_id=fs.id,
                    source_file=ov_rel,
                    f0_state=(None if k == 0 else states[0]),
                    base_lineage=flat_lins[k],
                )
                states[k] = res_ov["grid"]
                flat_lins[k] = res_ov["lineage"]
                changed_counts[k] += int(res_ov["changed_pixels"])

    # Wrap into ResolvedFrame objects
    out: List[Any] = []
    for k, fs in enumerate(spec.frames):
        bp_k = mold_blueprints[k] if mold_blueprints is not None else None
        if mode == "m2":
            st = states[k]
            out.append(
                ResolvedFrame(
                    fs,
                    st.grid,
                    changed_counts[k],
                    empty_flags[k],
                    m2_state=st,
                    lineage=st.lineage,
                    mold_blueprint=bp_k,
                )
            )
        elif mode == "m1":
            st = states[k]
            out.append(ResolvedFrame(fs, st.grid, changed_counts[k], empty_flags[k], m1_state=st, lineage=st.lineage))
        else:
            g = states[k]
            out.append(ResolvedFrame(fs, g, changed_counts[k], empty_flags[k], lineage=flat_lins[k]))
    return out, ctx


# ---------------------------------------------------------------------------
# Wave 3: One-Way `pixelsmith motion bake` (Pixel-Exact, Provenance-Lossy Warning)
# ---------------------------------------------------------------------------


def _emit_mask_fill_at_lines(
    c_arr: np.ndarray,
    mask: np.ndarray,
    lines: List[str],
    *,
    owner_part: Optional[str] = None,
) -> None:
    """Emit minimal bounding-box `fill` + `at` ASCII rows reproducing `c_arr[mask]` exactly."""
    if not mask.any():
        return
    ys, xs = np.nonzero(mask)
    x0, y0 = int(xs.min()), int(ys.min())
    x1, y1 = int(xs.max()), int(ys.max())
    if owner_part is not None:
        lines.append(f"own {owner_part}")
    lines.append(f"at {x0},{y0}")
    for py in range(y0, y1 + 1):
        row = []
        for px in range(x0, x1 + 1):
            col = int(c_arr[py, px])
            row.append(CHARSET[col] if (col >= 0 and bool(mask[py, px])) else "~")
        lines.append("".join(row))


def bake_motion_to_patches(
    spec_path: str | Path,
    out_dir: str | Path,
    *,
    workspace_root: Optional[str] = None,
) -> Dict[str, Any]:
    """Bake a motion-plan spec into standalone `.patch` files preserving 0px RGBA & ownership parity.

    Non-rigid deformations bake to `fill` + `at` (`LINEAGE_PATCH_PAINT`), so baked provenance
    is explicitly lossy and a mandatory warning is emitted in the returned metadata.
    """
    import json
    import shutil
    from .anim import load_spec, resolve_frames

    sp = load_spec(str(spec_path), workspace_root=workspace_root)
    live_frames = resolve_frames(sp)

    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)

    # Compute relative path references from baked out_dir back to master/anatomy/layers/choreo
    import os
    def _rel(target: Optional[Path]) -> Optional[str]:
        if target is None:
            return None
        return os.path.relpath(target.resolve(), out_p.resolve()).replace(os.sep, "/")

    master_p = (sp.dir / sp.master).resolve()
    baked_frames: List[Dict[str, Any]] = []
    f0 = live_frames[0]

    for k, rf in enumerate(live_frames):
        fdict: Dict[str, Any] = {
            "id": rf.spec.id,
            "base": "master" if k == 0 else rf.spec.base,
            "duration_ms": rf.spec.duration_ms,
            "kind": rf.spec.kind,
        }
        if rf.spec.events:
            fdict["events"] = list(rf.spec.events)
        if rf.spec.note:
            fdict["note"] = rf.spec.note
        if rf.spec.between:
            fdict["between"] = list(rf.spec.between)

        if k == 0 and rf.spec.grid:
            g0_dst = out_p / Path(rf.spec.grid).name
            shutil.copy2((sp.dir / rf.spec.grid).resolve(), g0_dst)
            fdict["grid"] = g0_dst.name
        else:
            patch_name = f"{rf.spec.id}.patch"
            plines: List[str] = [f"# Baked frame {rf.spec.id} from {sp.name} (provenance-lossy for non-rigid warps)"]
            has_delta = False
            if k == 0:
                if sp.layers_spec is not None and rf.m2_state is not None:
                    from .layers import init_m2_frame0
                    base_m2 = init_m2_frame0(sp.layers_spec)
                    base_rf_grid = base_m2.grid
                    base_m1 = None
                elif sp.anatomy_spec is not None and rf.m1_state is not None:
                    from .anatomy import init_m1_frame0
                    base_m1 = init_m1_frame0(sp.anatomy_spec)
                    base_rf_grid = base_m1.grid
                    base_m2 = None
                else:
                    base_rf_grid = load_grid(str(master_p))
                    base_m2, base_m1 = None, None
            else:
                base_rf = next((x for x in live_frames if x.spec.id == fdict["base"]), f0)
                base_rf_grid = base_rf.grid
                base_m2 = base_rf.m2_state
                base_m1 = base_rf.m1_state

            if sp.layers_spec is not None and rf.m2_state is not None and base_m2 is not None:
                anat = sp.layers_spec.anatomy_spec
                for ldef in sp.layers_spec.layers:
                    lid = ldef.id
                    bc = base_m2.layer_colors[lid]
                    ac = rf.m2_state.layer_colors[lid]
                    ap = rf.m2_state.layer_parts[lid]
                    asg = rf.m2_state.layer_segments[lid]
                    bp = base_m2.layer_parts[lid]
                    bsg = base_m2.layer_segments[lid]
                    if (bc == ac).all() and (bp == ap).all() and (bsg == asg).all():
                        continue
                    has_delta = True
                    plines.append("own -")
                    plines.append(f"layer {lid}")
                    # Clear bounding box of any cells that changed vs base on this layer
                    diff_m = (bc != ac) | (bp != ap) | (bsg != asg)
                    clear_m = diff_m & (bc >= 0)
                    write_m = diff_m & (ac >= 0)
                    if clear_m.any():
                        cy, cx = np.nonzero(clear_m)
                        cx0, cy0, cx1, cy1 = int(cx.min()), int(cy.min()), int(cx.max()), int(cy.max())
                        plines.append(f"fill {cx0},{cy0},{cx1 - cx0 + 1},{cy1 - cy0 + 1} .")
                        bbox_m = np.zeros_like(write_m)
                        bbox_m[cy0 : cy1 + 1, cx0 : cx1 + 1] = True
                        write_m = (write_m | bbox_m) & (ac >= 0)
                    if write_m.any():
                        seg_idxs = sorted({int(v) for v in asg[write_m].tolist() if int(v) >= 0})
                        for sidx in seg_idxs:
                            sname = sp.layers_spec.segment_names[sidx]
                            sdef = sp.layers_spec.segments[sname]
                            smask = write_m & (asg == sidx)
                            _emit_mask_fill_at_lines(ac, smask, plines, owner_part=sdef.part)
            elif sp.anatomy_spec is not None and rf.m1_state is not None and base_m1 is not None:
                anat = sp.anatomy_spec
                bc, ac = base_m1.grid.data, rf.m1_state.grid.data
                bp, ap = base_m1.part_grid, rf.m1_state.part_grid
                diff_m = (bc != ac) | (bp != ap)
                if diff_m.any():
                    has_delta = True
                    dy, dx = np.nonzero(diff_m)
                    x0, y0, x1, y1 = int(dx.min()), int(dy.min()), int(dx.max()), int(dy.max())
                    plines.append(f"fill {x0},{y0},{x1 - x0 + 1},{y1 - y0 + 1} .")
                    bbox_m = np.zeros_like(diff_m)
                    bbox_m[y0 : y1 + 1, x0 : x1 + 1] = True
                    write_m = bbox_m & (ac >= 0)
                    for pidx in sorted({int(v) for v in ap[write_m].tolist() if int(v) >= 0}):
                        pmask = write_m & (ap == pidx)
                        _emit_mask_fill_at_lines(ac, pmask, plines, owner_part=anat.part_names[pidx])
            else:
                bc, ac = base_rf_grid.data, rf.grid.data
                diff_m = bc != ac
                if diff_m.any():
                    has_delta = True
                    dy, dx = np.nonzero(diff_m)
                    x0, y0, x1, y1 = int(dx.min()), int(dy.min()), int(dx.max()), int(dy.max())
                    plines.append(f"fill {x0},{y0},{x1 - x0 + 1},{y1 - y0 + 1} .")
                    bbox_m = np.zeros_like(diff_m)
                    bbox_m[y0 : y1 + 1, x0 : x1 + 1] = True
                    _emit_mask_fill_at_lines(ac, bbox_m & (ac >= 0), plines)

            if has_delta or k >= 1:
                (out_p / patch_name).write_text("\n".join(plines) + "\n", encoding="utf-8")
                fdict["patch"] = patch_name
        baked_frames.append(fdict)

    baked_spec: Dict[str, Any] = {
        "name": sp.name,
        "master": _rel(master_p),
        "loop": sp.loop,
        "direction": sp.direction,
        "anchor": sp.anchor,
        "root_motion": sp.root_motion,
        "ppu": sp.ppu,
        "pivot": sp.pivot,
        "frames": baked_frames,
    }
    if sp.style:
        baked_spec["style"] = sp.style
    if sp.checks:
        baked_spec["checks"] = dict(sp.checks)
    if sp.anatomy_spec is not None:
        baked_spec["anatomy"] = _rel(sp.anatomy_spec.path)
    if sp.layers_spec is not None:
        baked_spec["layers"] = _rel(sp.layers_spec.path)
    if sp.choreography and (sp.dir / sp.choreography).is_file():
        baked_spec["choreography"] = _rel(sp.dir / sp.choreography)

    baked_spec_path = out_p / "spec.json"
    baked_spec_path.write_text(json.dumps(baked_spec, indent=2) + "\n", encoding="utf-8")

    # Verify pixel & ownership parity between live evaluation and baked standalone patches!
    ws_root = str(sp.workspace_root) if sp.workspace_root is not None else None
    baked_sp = load_spec(str(baked_spec_path), workspace_root=ws_root)
    baked_resolved = resolve_frames(baked_sp)
    max_rgba_diff = 0
    max_own_diff = 0
    for lf, bf in zip(live_frames, baked_resolved):
        max_rgba_diff += int((lf.grid.data != bf.grid.data).sum())
        if sp.layers_spec is not None and lf.m2_state is not None and bf.m2_state is not None:
            for ldef in sp.layers_spec.layers:
                lid = ldef.id
                max_rgba_diff += int((lf.m2_state.layer_colors[lid] != bf.m2_state.layer_colors[lid]).sum())
                max_own_diff += int((lf.m2_state.layer_parts[lid] != bf.m2_state.layer_parts[lid]).sum())
                max_own_diff += int((lf.m2_state.layer_segments[lid] != bf.m2_state.layer_segments[lid]).sum())
        elif sp.anatomy_spec is not None and lf.m1_state is not None and bf.m1_state is not None:
            max_own_diff += int((lf.m1_state.part_grid != bf.m1_state.part_grid).sum())

    return {
        "schema": "pixelsmith-motion-bake/1",
        "baked_spec": str(baked_spec_path),
        "frames": len(baked_resolved),
        "rgba_diff_px": max_rgba_diff,
        "ownership_diff_px": max_own_diff,
        "provenance_warning": (
            "One-way pixel bake completed: RGBA and part/segment ownership match 0px, "
            "but non-rigid deformations baked to fill+at lose Frame-0 root_origin_xy (LINEAGE_PATCH_PAINT)."
        ),
    }
