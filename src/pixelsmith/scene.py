"""Declarative multi-layer scene engine (`pixelsmith-scene/1`, OD-08 Option A + Rev 4.1 Sub-Layer Details).

Builds static or animated multi-layer pixel-art scenes directly over Pixelsmith's
shared Aseprite-parity compositor (`compositor.py`), alpha masks (`masks.py`), and
verified three-form output contract (`output_package.py`: Form A composite + Form B
independent alpha component PNGs & manifest + Form C editable `.aseprite`).
"""
from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field
from hashlib import blake2b
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image

from .anatomy import (
    SpecError,
    check_closed_keys,
    check_no_approval_keys,
    connected_components_mask,
    is_int_strict,
    is_num_strict,
    resolve_contained_file,
)
from .compositor import CompositeLayerInput, _mul_un8, composite_rgba_stack, normalize_blend_mode
from .dither import compute_dither_uv_offset, resolve_dither_anchor
from .export_layers import (
    open_isolated_export_session,
    png_bytes,
    scale_png_bytes_nearest,
    validate_export_scale,
)
from .grid import Grid
from .masks import apply_mask_to_rgba, build_mask_from_spec, shaft_mask, validate_mask_spec_structure
from .motion_ops import quantize_hyst, sample_field_at, solve_scene_field_spring_series
from .motion_plan import validate_fields_list
from .output_package import (
    SEPARABILITY_MODES,
    PackageLayerSpec,
    _encode_gif_preview_bytes,
    encode_apng_bytes,
    export_three_form_package,
    verify_output_package,
)
from .palette import MAX_INDEXED_COLORS, RGB, indexed_to_rgba, load_palette, nearest_indices, parse_hex
from .safety import validate_canvas_bounds, validate_file_size

SCENE_SCHEMA = "pixelsmith-scene/1"

SCENE_LAYER_KINDS = (
    "solid",
    "gradient",
    "image",
    "pgrid",
    "sprite",
    "fog",
    "sunlight",
    "lighting",
    "particles",
    "post_processing",
    "cast_shadow",
    "planar_reflection",
)

MAX_SCENE_PARTICLES = 256

_TOP_REQ = {"schema", "name", "canvas", "layers"}
_TOP_OPT = {
    "color_mode",
    "palette",
    "fields",
    "frames",
    "fps",
    "duration_ms",
    "frame_durations_ms",
    "loop",
    "direction",
    "pivot_norm",
    "pivot_origin",
    "notes",
}

_LAYER_REQ = {"id", "kind"}
_LAYER_OPT = {
    "name",
    "z",
    "visible",
    "opacity",
    "blend_mode",
    "static",
    "separability",
    "offset",
    "mask",
    "color",
    "stops",
    "direction",
    "source",
    "sources",
    "resize_mode",
    "band_y",
    "band_height",
    "density",
    "wisp_scale",
    "period_x_px",
    "seed",
    "shafts",
    "count",
    "size_px",
    "drift_x",
    "drift_y",
    "twinkle_cycles",
    "vignette",
    "dither",
    "operators",
    "details",
    "material",
    "semantic_role",
    "connectivity_policy",
    "allow_disconnected",
    "allow_holes",
    "allow_hard_overlay_edges",
    "allow_manual_continuous_patches",
    "strict_palette",
    "coverage_contract",
    "occlude_by_layers",
    "rim_preserve_px",
    "source_layers",
    "shadow_offset",
    "shadow_scale_y",
    "shadow_anchor_y",
    "shadow_skew_x",
    "receiver_mask",
    "mirror_y",
    "ripple_field_id",
    "ripple_amp_px",
    "ripple_wavelength_px",
    "ripple_cycles_per_loop",
    "tint_color",
    "tint_strength",
    "notes",
}

_LAYER_CONNECTIVITY_POLICIES = ("connected", "scatter")
_DETAIL_CONNECTIVITY_POLICIES = ("connected", "allow_animated_fragments", "scatter")
_COVERAGE_CONTRACT_OPT = {
    "protected_mask",
    "intentional_void_mask",
    "backing_layers",
    "contour_reserve_px",
    "reserve_kernel",
    "min_retained_ratio",
    "bulk_transform_mode",
    "notes",
}
_FIELD_RESPONSE_MODES = ("direct", "spring")
_FIELD_SAMPLING_MODES = ("entity_centroid", "local_scanline")

_DETAIL_REQ = {"id"}
_DETAIL_OPT = {
    "name",
    "parent_id",
    "scale",
    "motion_role",
    "motion_kind",
    "condition",
    "condition_active",
    "promote_to_layer",
    "z_sub",
    "visible",
    "opacity",
    "blend_mode",
    "synchronized",
    "mask",
    "pixels",
    "colors",
    "color_tolerance",
    "source",
    "offset",
    "color",
    "backfill",
    "backfill_color",
    "underpaint_source",
    "operators",
    "dither",
    "material",
    "semantic_role",
    "connectivity_policy",
    "allow_disconnected",
    "allow_holes",
    "coverage_contract",
    "notes",
}

_OP_KINDS = (
    "wrap_drift",
    "opacity_pulse",
    "wave_sway",
    "offset_frames",
    "dither_pulse",
    "palette_cycle",
    "ramp_shift",
    "oscillate",
    "pivot_rotate",
    "brightness_pulse",
    "pixel_pulse",
)

_RIGID_OP_KINDS = frozenset({"oscillate", "pivot_rotate", "offset_frames", "wrap_drift"})
_APPEAR_OP_KINDS = frozenset({"brightness_pulse", "palette_cycle", "ramp_shift", "dither_pulse"})
_DETAIL_SCALES = ("secondary", "tertiary", "micro")
_DETAIL_MOTION_ROLES = ("static", "dynamic", "conditional")
_DETAIL_MOTION_KINDS = ("any", "geometric", "appearance")
_BACKFILL_MODES = ("transparent", "neighbor", "solid", "underpaint")
_CURVE_KINDS = ("sine", "triangle", "step", "ease_in_out")
_NAMED_PIVOTS = ("center", "top", "bottom", "left", "right")
_NEIGHBORS_8 = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))

# Canonical tolerance (radians) for exact 0/90/180/270-degree snapping (Rev 4.1 Fix D)
_RIGHT_ANGLE_TOL = 1e-9


def _r_half_away(v: float) -> int:
    """Deterministic round-half-away-from-zero matching `motion_ops.r_half_away`."""
    return int(math.floor(v + 0.5)) if v >= 0.0 else -int(math.floor(-v + 0.5))


def _exact_cos_sin(theta_rad: float) -> Tuple[float, float]:
    """Return exact `(cos, sin)` at multiples of pi/2 within `_RIGHT_ANGLE_TOL`, else `(math.cos, math.sin)`."""
    k = round(theta_rad / (0.5 * math.pi))
    if abs(theta_rad - k * (0.5 * math.pi)) <= _RIGHT_ANGLE_TOL:
        return ((1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0))[k % 4]
    return (math.cos(theta_rad), math.sin(theta_rad))


@dataclass(frozen=True)
class _Rigid2D:
    """Exact 2D rigid transform `M(p) = R(theta) @ p + t` in screen coordinates (`+x` right, `+y` down, CW positive)."""

    tx: float = 0.0
    ty: float = 0.0
    theta_rad: float = 0.0
    wrap: bool = False  # True only when pure translation with wrap_drift or oscillate(wrap=True)

    def apply_point(self, x: float, y: float) -> Tuple[float, float]:
        """Continuous forward map M(x, y) = R(theta) @ [x, y] + [tx, ty]."""
        c, s = _exact_cos_sin(self.theta_rad)
        return (c * x - s * y + self.tx, s * x + c * y + self.ty)

    def compose(self, inner: "_Rigid2D") -> "_Rigid2D":
        """Exact composition self ∘ inner: applies `inner` first, then `self`."""
        c, s = _exact_cos_sin(self.theta_rad)
        ntx = c * inner.tx - s * inner.ty + self.tx
        nty = s * inner.tx + c * inner.ty + self.ty
        return _Rigid2D(
            tx=ntx,
            ty=nty,
            theta_rad=self.theta_rad + inner.theta_rad,
            wrap=(self.wrap or inner.wrap),
        )

    def inverse(self) -> "_Rigid2D":
        """Exact inverse M^{-1} = (R(theta_inv), -R(theta_inv) @ t) where theta_inv = -theta."""
        theta_inv = -self.theta_rad
        c_inv, s_inv = _exact_cos_sin(theta_inv)
        tx_inv = -(c_inv * self.tx - s_inv * self.ty)
        ty_inv = -(s_inv * self.tx + c_inv * self.ty)
        return _Rigid2D(tx=tx_inv, ty=ty_inv, theta_rad=theta_inv, wrap=self.wrap)


def _eval_periodic_curve(
    fi: int,
    n_frames: int,
    *,
    cycles_per_loop: int = 1,
    phase_rad: float = 0.0,
    curve: str = "sine",
    duty_cycle: float = 0.5,
) -> float:
    """Evaluate exact closed-form periodic waveform `w(tau) in [-1, +1]` (Rev 4 P1-3)."""
    cyc = max(1, int(cycles_per_loop))
    denom = float(max(1, n_frames))
    tau = ((cyc * fi) / denom + float(phase_rad) / (2.0 * math.pi)) % 1.0
    if tau >= 1.0 or tau < 0.0:
        tau = 0.0
    if curve == "sine":
        return math.sin(2.0 * math.pi * tau)
    if curve == "triangle":
        if tau < 0.25:
            return 4.0 * tau
        if tau < 0.75:
            return 2.0 - 4.0 * tau
        return 4.0 * tau - 4.0
    if curve == "step":
        return 1.0 if tau < float(duty_cycle) else -1.0
    if curve == "ease_in_out":
        s = (2.0 * tau) if tau < 0.5 else (2.0 * (1.0 - tau))
        h = 3.0 * s * s - 2.0 * s * s * s
        return 2.0 * h - 1.0
    raise SpecError(f"unsupported curve {curve!r}; expected one of {_CURVE_KINDS}", code="invalid-spec-field")


def _is_non_rigid_geom_op(op: Dict[str, Any]) -> bool:
    kind = op.get("kind")
    return kind == "wave_sway" or (kind == "pixel_pulse" and str(op.get("mode", "brightness")) == "shift")


def _is_wrap_op(op: Dict[str, Any]) -> bool:
    kind = op.get("kind")
    return kind == "wrap_drift" or (kind == "oscillate" and bool(op.get("wrap", False)))


def _is_appear_op(op: Dict[str, Any]) -> bool:
    kind = op.get("kind")
    return kind in _APPEAR_OP_KINDS or (
        kind == "pixel_pulse" and str(op.get("mode", "brightness")) in ("brightness", "ramp")
    )


def _fold_mul_un8(values: Sequence[int]) -> int:
    acc = np.int32(255)
    for v in values:
        acc = _mul_un8(acc, np.int32(int(v)))
    return int(acc)


def _sample_opacity_pulse_series(ops: Sequence[Dict[str, Any]], n_frames: int) -> Optional[List[int]]:
    """Compute exact per-frame cel opacity sequence folded via `_mul_un8` using `_r_half_away`."""
    pulse_ops = [op for op in ops if op.get("kind") == "opacity_pulse"]
    if not pulse_ops:
        return None
    out: List[int] = [255] * max(1, n_frames)
    denom = float(max(1, n_frames))
    for op in pulse_ops:
        lo = max(0, min(255, int(op.get("min_opacity", 140))))
        hi = max(0, min(255, int(op.get("max_opacity", 255))))
        cyc = max(1, int(op.get("cycles_per_loop", 1)))
        ph = float(op.get("phase_rad", 0.0))
        for fi in range(max(1, n_frames)):
            u = float(fi) / denom
            w_val = 0.5 + 0.5 * math.cos(2.0 * math.pi * cyc * u + ph)
            sample = max(0, min(255, _r_half_away(lo + (hi - lo) * w_val)))
            out[fi] = int(_mul_un8(np.int32(out[fi]), np.int32(sample)))
    return out


def _resolve_pivot(pivot_spec: Any, rest_buf: np.ndarray) -> Optional[Tuple[float, float]]:
    """Resolve explicit `[px, py]` or named pixel-area bounds anchor on `rest_buf`."""
    if isinstance(pivot_spec, (list, tuple)) and len(pivot_spec) == 2:
        return (float(pivot_spec[0]), float(pivot_spec[1]))
    name = str(pivot_spec or "center")
    ys, xs = np.nonzero(rest_buf[..., 3] > 0)
    if not len(ys):
        return None
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    cx = (x0 + x1 + 1) / 2.0
    cy = (y0 + y1 + 1) / 2.0
    if name == "center":
        return (cx, cy)
    if name == "top":
        return (cx, float(y0))
    if name == "bottom":
        return (cx, float(y1 + 1))
    if name == "left":
        return (float(x0), cy)
    if name == "right":
        return (float(x1 + 1), cy)
    raise SpecError(f"unsupported pivot {pivot_spec!r}", code="invalid-spec-field")


def _compute_node_scene_anchor(
    raw_rest_frame0: np.ndarray,
    layer_offset: Tuple[int, int] = (0, 0),
) -> Tuple[float, float]:
    """Compute canonical Frame-0 rest-pose scene centroid `(x, y)` for rigid spatial-field readers.

    IMPORTANT: For standalone details, `_render_standalone_detail_frames()` already bakes
    `detail.offset` into `raw_rest_frame0` (layer-local coords), so ONLY `layer_offset` is added.
    """
    ox, oy = float(layer_offset[0]), float(layer_offset[1])
    ys, xs = np.nonzero(raw_rest_frame0[..., 3] > 0)
    if len(ys):
        return (float(xs.mean()) + ox, float(ys.mean()) + oy)
    lh, lw = raw_rest_frame0.shape[:2]
    return (float(lw) * 0.5 + ox, float(lh) * 0.5 + oy)


def _quantize_series_deterministic(
    values: Sequence[float],
    *,
    step: float = 1.0,
    hyst: float = 0.0,
    is_loop: bool = True,
) -> List[float]:
    """Deterministically quantize a per-frame scalar series with exact cyclic closure `q(T)==q(0)`.

    - `hyst <= 0`: pure half-away quantization (order-independent, trivially cyclic).
    - `hyst > 0`: canonical chronological sweep reusing `motion_ops.quantize_hyst`;
      when `is_loop=True`, iterates full cycles until the periodic state closes exactly.
    """
    n = len(values)
    if n == 0:
        return []
    st = max(1e-9, float(step))
    h_u = max(0.0, float(hyst)) / st
    if h_u <= 0.0 or n == 1:
        return [float(_r_half_away(float(v) / st)) * st for v in values]

    scaled = [float(v) / st for v in values]
    if not is_loop:
        q_cur = _r_half_away(scaled[0])
        out_i = [q_cur]
        for v in scaled[1:]:
            q_cur = quantize_hyst(v, q_cur, h=h_u)
            out_i.append(q_cur)
        return [float(q) * st for q in out_i]

    # Periodic closure: converge steady-state cycle so wrap N-1 -> 0 matches frame 0 identically
    q_cur = _r_half_away(scaled[0])
    prev_cycle: Optional[List[int]] = None
    for _pass in range(6):
        cycle: List[int] = []
        for idx, v in enumerate(scaled):
            if _pass == 0 and idx == 0:
                cycle.append(q_cur)
            else:
                q_cur = quantize_hyst(v, q_cur, h=h_u)
                cycle.append(q_cur)
        q_wrap0 = quantize_hyst(scaled[0], cycle[-1], h=h_u)
        if prev_cycle is not None and cycle == prev_cycle and q_wrap0 == cycle[0]:
            return [float(q) * st for q in cycle]
        prev_cycle = cycle
    # Safe fallback if pathological boundary cycle did not close: pure half-away
    return [float(_r_half_away(v)) * st for v in scaled]


def _field_unit_vector(fld: Dict[str, Any]) -> Tuple[float, float]:
    """Return unit propagation/force direction vector `(ux, uy)` for a validated field."""
    if fld.get("direction_deg") is not None:
        rad = math.radians(float(fld["direction_deg"]))
        return (math.cos(rad), math.sin(rad))
    axis = str(fld.get("axis", "x"))
    return (0.0, 1.0) if axis == "y" else (1.0, 0.0)


def _eval_field_driver_series(
    op: Dict[str, Any],
    fld: Dict[str, Any],
    *,
    x: float,
    y: float,
    frame_durations_ms: Sequence[int],
    scene_loop: bool,
    label: str = "operator",
) -> List[float]:
    """Evaluate a spatial field at scene point `(x, y)` over canonical frame timestamps.

    - `response_mode == "direct"`: closed-form `sample_field_at` (zero stateful drift).
    - `response_mode == "spring"`: delegates directly to `motion_ops.solve_scene_field_spring_series`
      (which reuses `solve_spring_cyclic_rk4` / `solve_spring_oneshot_rk4`). Raises
      `SpecError(code="spring-non-convergent")` if cyclic steady state fails to converge.
    """
    n_frames = len(frame_durations_ms)
    if n_frames == 0:
        return []
    gain = float(op.get("field_gain", 1.0))
    resp = str(op.get("response_mode", "direct"))

    if resp == "direct":
        t_loop_s = sum(float(d) for d in frame_durations_ms) / 1000.0
        t_cur = 0.0
        vals: List[float] = []
        for fi in range(n_frames):
            f_val = sample_field_at(
                [fld],
                t_cur,
                x=float(x),
                y=float(y),
                t_loop=t_loop_s if scene_loop else None,
                axis=None,
            )
            vals.append(gain * f_val)
            t_cur += float(frame_durations_ms[fi]) / 1000.0
        return vals

    omega0 = float(op.get("omega0", 6.0))
    zeta_rel = float(op.get("zeta_rel", 0.0))
    zeta_drag = float(op.get("zeta_drag", 0.35))
    dt_max_ms = float(op.get("dt_max_ms", 10.0))
    eps_conv_px = float(op.get("eps_conv_px", 1e-4))
    p_max = int(op.get("p_max", 20))

    # Unity static DC gain normalization: a_field = f(t) -> y_dc = f / omega0^2 -> gain_eff * y_dc = gain * f
    gain_eff = gain * (omega0 * omega0)
    res = solve_scene_field_spring_series(
        [fld],
        [float(d) for d in frame_durations_ms],
        x=float(x),
        y=float(y),
        axis=None,
        loop=scene_loop,
        omega0=omega0,
        zeta_rel=zeta_rel,
        zeta_drag=zeta_drag,
        gain=gain_eff,
        max_disp_px=1_000_000,
        hysteresis_px=0.0,
        dt_max_ms=dt_max_ms,
        dt_q_ms=None,
        eps_conv_px=eps_conv_px,
        p_max=p_max,
    )
    if scene_loop and not res.get("converged", False):
        raise SpecError(
            f"spring-non-convergent: {label} (field_id={fld.get('id')!r}) failed cyclic convergence "
            f"after {res.get('periods')} periods (delta={res.get('last_delta')})",
            code="spring-non-convergent",
        )
    return [float(v) for v in res["rel"]]


def _compute_op_rigid_series(
    op: Dict[str, Any],
    *,
    n_frames: int,
    rest_buf: np.ndarray,
    fields_by_id: Dict[str, Dict[str, Any]],
    frame_durations_ms: Sequence[int],
    scene_loop: bool,
    layer_offset: Tuple[int, int],
    label: str = "operator",
) -> List[_Rigid2D]:
    """Compute per-frame `_Rigid2D` list for one rigid operator (legacy-exact when no field/quantization)."""
    kind = op["kind"]
    fid = op.get("field_id")

    if kind == "oscillate" and fid is not None:
        fld = fields_by_id[fid]
        ax, ay = _compute_node_scene_anchor(rest_buf, layer_offset)
        drv = _eval_field_driver_series(
            op,
            fld,
            x=ax,
            y=ay,
            frame_durations_ms=frame_durations_ms,
            scene_loop=scene_loop,
            label=label,
        )
        has_amp = ("amp_x" in op and op["amp_x"] is not None) or ("amp_y" in op and op["amp_y"] is not None)
        if has_amp:
            sx_s = float(op.get("amp_x", 0.0))
            sy_s = float(op.get("amp_y", 0.0))
        else:
            sx_s, sy_s = _field_unit_vector(fld)
        max_d = op.get("max_disp_px")
        tx_raw = [sx_s * v for v in drv]
        ty_raw = [sy_s * v for v in drv]
        if max_d is not None:
            md = abs(float(max_d))
            tx_raw = [max(-md, min(md, v)) for v in tx_raw]
            ty_raw = [max(-md, min(md, v)) for v in ty_raw]
        hyst = float(op.get("hysteresis_px", 0.0))
        if hyst > 0.0:
            tx_vals = _quantize_series_deterministic(tx_raw, step=1.0, hyst=hyst, is_loop=scene_loop)
            ty_vals = _quantize_series_deterministic(ty_raw, step=1.0, hyst=hyst, is_loop=scene_loop)
        else:
            tx_vals, ty_vals = tx_raw, ty_raw
        wrap = bool(op.get("wrap", False))
        return [_Rigid2D(tx=tx_vals[fi], ty=ty_vals[fi], theta_rad=0.0, wrap=wrap) for fi in range(n_frames)]

    if kind == "pivot_rotate" and (fid is not None or op.get("angle_step_deg") is not None):
        pv = _resolve_pivot(op.get("pivot", "center"), rest_buf)
        if pv is None:
            return [_Rigid2D() for _ in range(n_frames)]
        px, py = pv
        angle_deg = float(op.get("angle_deg", 15.0))
        if fid is not None:
            fld = fields_by_id[fid]
            ax, ay = _compute_node_scene_anchor(rest_buf, layer_offset)
            drv = _eval_field_driver_series(
                op,
                fld,
                x=ax,
                y=ay,
                frame_durations_ms=frame_durations_ms,
                scene_loop=scene_loop,
                label=label,
            )
            deg_raw = [angle_deg * v for v in drv]
            max_ang = op.get("max_angle_deg")
            if max_ang is not None:
                ma = abs(float(max_ang))
                deg_raw = [max(-ma, min(ma, d)) for d in deg_raw]
        else:
            mode = str(op.get("mode", "oscillate"))
            cyc = max(1, int(op.get("cycles_per_loop", 1)))
            ph = float(op.get("phase_rad", 0.0))
            deg_raw = []
            for fi in range(n_frames):
                u = float(fi) / float(max(1, n_frames))
                if mode == "spin":
                    sign = -1.0 if angle_deg < 0.0 else 1.0
                    deg_raw.append(math.degrees(sign * (2.0 * math.pi * cyc * u) + ph))
                else:
                    w_val = _eval_periodic_curve(
                        fi,
                        n_frames,
                        cycles_per_loop=cyc,
                        phase_rad=ph,
                        curve=str(op.get("curve", "sine")),
                        duty_cycle=float(op.get("duty_cycle", 0.5)),
                    )
                    deg_raw.append(angle_deg * w_val)

        step_deg = op.get("angle_step_deg")
        if step_deg is not None:
            st_d = float(step_deg)
            h_d = float(op.get("angle_hysteresis_deg", 0.25 * st_d))
            deg_vals = _quantize_series_deterministic(deg_raw, step=st_d, hyst=h_d, is_loop=scene_loop)
        else:
            deg_vals = deg_raw

        out_r: List[_Rigid2D] = []
        for deg in deg_vals:
            theta = math.radians(deg)
            c, s = _exact_cos_sin(theta)
            tx = px - (c * px - s * py)
            ty = py - (s * px + c * py)
            out_r.append(_Rigid2D(tx=tx, ty=ty, theta_rad=theta, wrap=False))
        return out_r

    # Exact untouched legacy path
    return [_op_to_rigid_2d(op, fi, n_frames, rest_buf) for fi in range(n_frames)]


def _op_to_rigid_2d(op: Dict[str, Any], fi: int, n_frames: int, rest_buf: np.ndarray) -> _Rigid2D:
    kind = op["kind"]
    u = float(fi) / float(max(1, n_frames))
    if kind == "oscillate":
        w_val = _eval_periodic_curve(
            fi,
            n_frames,
            cycles_per_loop=int(op.get("cycles_per_loop", 1)),
            phase_rad=float(op.get("phase_rad", 0.0)),
            curve=str(op.get("curve", "sine")),
            duty_cycle=float(op.get("duty_cycle", 0.5)),
        )
        return _Rigid2D(
            tx=float(op.get("amp_x", 0.0)) * w_val,
            ty=float(op.get("amp_y", 0.0)) * w_val,
            theta_rad=0.0,
            wrap=bool(op.get("wrap", False)),
        )
    if kind == "wrap_drift":
        dx_tot = float(op.get("dx_per_loop", op.get("dx", 0)))
        dy_tot = float(op.get("dy_per_loop", op.get("dy", 0)))
        return _Rigid2D(tx=u * dx_tot, ty=u * dy_tot, theta_rad=0.0, wrap=True)
    if kind == "offset_frames":
        offs = op.get("offsets") or []
        dx, dy = (float(offs[fi][0]), float(offs[fi][1])) if fi < len(offs) else (0.0, 0.0)
        return _Rigid2D(tx=dx, ty=dy, theta_rad=0.0, wrap=False)
    if kind == "pivot_rotate":
        pv = _resolve_pivot(op.get("pivot", "center"), rest_buf)
        if pv is None:
            return _Rigid2D()
        px, py = pv
        mode = str(op.get("mode", "oscillate"))
        angle_deg = float(op.get("angle_deg", 15.0))
        cyc = max(1, int(op.get("cycles_per_loop", 1)))
        ph = float(op.get("phase_rad", 0.0))
        if mode == "spin":
            sign = -1.0 if angle_deg < 0.0 else 1.0
            theta = sign * (2.0 * math.pi * cyc * u) + ph
        else:
            w_val = _eval_periodic_curve(
                fi,
                n_frames,
                cycles_per_loop=cyc,
                phase_rad=ph,
                curve=str(op.get("curve", "sine")),
                duty_cycle=float(op.get("duty_cycle", 0.5)),
            )
            theta = math.radians(angle_deg) * w_val
        c, s = _exact_cos_sin(theta)
        tx = px - (c * px - s * py)
        ty = py - (s * px + c * py)
        return _Rigid2D(tx=tx, ty=ty, theta_rad=theta, wrap=False)
    raise SpecError(f"unsupported rigid operator {kind!r}", code="invalid-spec-field")


def _rasterize_rigid_2d(src_buf: np.ndarray, M: _Rigid2D, lw: int, lh: int) -> np.ndarray:
    """Single-pass crisp nearest-neighbor rasterizer for `_Rigid2D` (Contract B, Rev 4.1 Fix D)."""
    theta_norm = math.remainder(M.theta_rad, 2.0 * math.pi)
    if abs(theta_norm) <= _RIGHT_ANGLE_TOL:
        sx = _r_half_away(M.tx)
        sy = _r_half_away(M.ty)
        if sx == 0 and sy == 0:
            return src_buf.copy()
        if M.wrap:
            out = src_buf
            if sx != 0:
                out = np.roll(out, sx, axis=1)
            if sy != 0:
                out = np.roll(out, sy, axis=0)
            return out.copy()
        out = np.zeros((lh, lw, 4), dtype=np.uint8)
        sx0, sy0 = max(0, -sx), max(0, -sy)
        dx0, dy0 = max(0, sx), max(0, sy)
        cw, ch = min(lw - sx0, lw - dx0), min(lh - sy0, lh - dy0)
        if cw > 0 and ch > 0:
            out[dy0 : dy0 + ch, dx0 : dx0 + cw] = src_buf[sy0 : sy0 + ch, sx0 : sx0 + cw]
        return out

    ys, xs = np.nonzero(src_buf[..., 3] > 0)
    out = np.zeros((lh, lw, 4), dtype=np.uint8)
    if not len(ys):
        return out

    # Post-warp opaque bounds (+2px margin)
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    corners = [
        M.apply_point(float(x0), float(y0)),
        M.apply_point(float(x1 + 1), float(y0)),
        M.apply_point(float(x0), float(y1 + 1)),
        M.apply_point(float(x1 + 1), float(y1 + 1)),
    ]
    dx0 = max(0, int(math.floor(min(p[0] for p in corners))) - 2)
    dx1 = min(lw - 1, int(math.ceil(max(p[0] for p in corners))) + 2)
    dy0 = max(0, int(math.floor(min(p[1] for p in corners))) - 2)
    dy1 = min(lh - 1, int(math.ceil(max(p[1] for p in corners))) + 2)
    if dx1 < dx0 or dy1 < dy0:
        return out

    inv = M.inverse()
    c_inv, s_inv = _exact_cos_sin(inv.theta_rad)
    dy_grid, dx_grid = np.mgrid[dy0 : dy1 + 1, dx0 : dx1 + 1]
    cx_d = dx_grid.astype(np.float64) + 0.5
    cy_d = dy_grid.astype(np.float64) + 0.5
    sx_f = c_inv * cx_d - s_inv * cy_d + inv.tx
    sy_f = s_inv * cx_d + c_inv * cy_d + inv.ty
    sx_i = np.floor(sx_f + 1e-9).astype(np.int64)
    sy_i = np.floor(sy_f + 1e-9).astype(np.int64)
    valid = (sx_i >= 0) & (sx_i < lw) & (sy_i >= 0) & (sy_i < lh)
    if valid.any():
        out[dy_grid[valid], dx_grid[valid]] = src_buf[sy_i[valid], sx_i[valid]]
    return out


def _apply_brightness_pulse_rgba(
    arr: np.ndarray,
    *,
    frame_idx: int,
    n_frames: int,
    op: Dict[str, Any],
) -> np.ndarray:
    """Harmonic RGB gain and optional tint modulation preserving exact alpha."""
    out = arr.copy()
    mask = arr[..., 3] > 0
    if not mask.any():
        return out
    min_g = float(op.get("min_gain", 0.85))
    max_g = float(op.get("max_gain", 1.15))
    cyc = max(1, int(op.get("cycles_per_loop", 1)))
    ph = float(op.get("phase_rad", 0.0))
    u = float(frame_idx) / float(max(1, n_frames))
    t = 0.5 + 0.5 * math.sin(2.0 * math.pi * cyc * u + ph)
    gain = min_g + (max_g - min_g) * t
    rgb = arr[..., :3][mask].astype(np.float64) * gain
    tint_raw = op.get("tint_color")
    tint_str = max(0.0, min(1.0, float(op.get("tint_strength", 0.0))))
    if tint_raw is not None and tint_str > 0.0:
        tr, tg, tb, _ = parse_rgba(tint_raw, label="brightness_pulse.tint_color")
        tint_vec = np.array([tr, tg, tb], dtype=np.float64)
        w_t = tint_str * t
        rgb = rgb * (1.0 - w_t) + tint_vec[None, :] * w_t
    out[..., :3][mask] = np.clip(np.rint(rgb), 0, 255).astype(np.uint8)
    out[..., 3] = arr[..., 3]
    return out


def _extract_pixel_pulse_targets(
    arr: np.ndarray,
    *,
    explicit_pixels: Optional[Sequence[Tuple[int, int]]],
    max_cluster_px: int,
    target_mode: str = "auto",
) -> List[List[Tuple[int, int]]]:
    """Extract deterministic Contract G targets sorted canonically."""
    lh, lw = arr.shape[:2]
    if target_mode == "pixels" or (target_mode == "auto" and explicit_pixels):
        if explicit_pixels:
            pts = sorted(
                {(int(x), int(y)) for x, y in explicit_pixels if 0 <= int(x) < lw and 0 <= int(y) < lh and int(arr[int(y), int(x), 3]) > 0},
                key=lambda pt: (pt[1], pt[0]),
            )
            return [[pt] for pt in pts]
        ys, xs = np.nonzero(arr[..., 3] > 0)
        pts = sorted(((int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())), key=lambda pt: (pt[1], pt[0]))
        return [[pt] for pt in pts]

    # Cluster mode: 4-connected same-color components sorted by provably unique (first_y, first_x, len, color_key)
    opaque = arr[..., 3] > 0
    if not opaque.any():
        return []
    rgb_packed = (
        arr[..., 0].astype(np.int32) * 65536
        + arr[..., 1].astype(np.int32) * 256
        + arr[..., 2].astype(np.int32)
    )
    unique_cols = np.unique(rgb_packed[opaque])
    comps_with_keys: List[Tuple[Tuple[int, int, int, Tuple[int, int, int]], List[Tuple[int, int]]]] = []
    for packed in unique_cols.tolist():
        cm = opaque & (rgb_packed == packed)
        color_key = ((packed >> 16) & 255, (packed >> 8) & 255, packed & 255)
        for comp in connected_components_mask(cm, 4):
            clen = len(comp)
            if 1 <= clen <= max_cluster_px:
                first_y, first_x = min((y, x) for x, y in comp)
                comps_with_keys.append(((first_y, first_x, clen, color_key), sorted(comp, key=lambda pt: (pt[1], pt[0]))))
    comps_with_keys.sort(key=lambda it: it[0])
    return [comp for _, comp in comps_with_keys]


def _apply_pixel_pulse_rgba(
    arr: np.ndarray,
    *,
    frame_idx: int,
    n_frames: int,
    op: Dict[str, Any],
    synchronized: bool = False,
    explicit_pixels: Optional[Sequence[Tuple[int, int]]] = None,
) -> np.ndarray:
    """Deterministic staggered micro-variation over clusters or explicit pixels (Contract G)."""
    mode = str(op.get("mode", "brightness"))
    max_cluster_px = max(1, int(op.get("max_cluster_px", 16)))
    target_mode = str(op.get("target", "auto"))
    targets = _extract_pixel_pulse_targets(
        arr,
        explicit_pixels=explicit_pixels,
        max_cluster_px=max_cluster_px,
        target_mode=target_mode,
    )
    if not targets:
        return arr.copy()

    cyc = max(1, int(op.get("cycles_per_loop", 1)))
    ph = float(op.get("phase_rad", 0.0))
    spread = 0.0 if synchronized else max(0.0, float(op.get("phase_spread_rad", 0.6)))
    u = float(frame_idx) / float(max(1, n_frames))
    lh, lw = arr.shape[:2]

    if mode == "brightness":
        out = arr.copy()
        min_g = float(op.get("min_gain", 0.8))
        max_g = float(op.get("max_gain", 1.25))
        for idx, comp in enumerate(targets):
            phi = 2.0 * math.pi * cyc * u + ph + idx * spread
            t = 0.5 + 0.5 * math.sin(phi)
            gain = min_g + (max_g - min_g) * t
            for px, py in comp:
                r = int(max(0, min(255, _r_half_away(float(arr[py, px, 0]) * gain))))
                g = int(max(0, min(255, _r_half_away(float(arr[py, px, 1]) * gain))))
                b = int(max(0, min(255, _r_half_away(float(arr[py, px, 2]) * gain))))
                out[py, px, 0] = r
                out[py, px, 1] = g
                out[py, px, 2] = b
        return out

    if mode == "ramp":
        ramp_raw = op.get("ramp")
        if not isinstance(ramp_raw, list) or len(ramp_raw) < 2:
            raise SpecError("pixel_pulse(mode='ramp') requires 'ramp' list with >= 2 colors", code="invalid-spec-field")
        ramp_rgb = [parse_rgba(c, label=f"pixel_pulse.ramp[{ri}]")[:3] for ri, c in enumerate(ramp_raw)]
        out = arr.copy()
        for idx, comp in enumerate(targets):
            phi = 2.0 * math.pi * cyc * u + ph + idx * spread
            t = 0.5 + 0.5 * math.sin(phi)
            ri = max(0, min(len(ramp_rgb) - 1, _r_half_away(t * (len(ramp_rgb) - 1))))
            nr, ng, nb = ramp_rgb[ri]
            for px, py in comp:
                out[py, px, 0] = nr
                out[py, px, 1] = ng
                out[py, px, 2] = nb
        return out

    if mode == "shift":
        amp_x = float(op.get("amp_x", 1.0))
        amp_y = float(op.get("amp_y", 0.0))
        out = arr.copy()
        # Clear all participating clusters first so shifting never leaves ghost pixels
        for comp in targets:
            for px, py in comp:
                out[py, px] = (0, 0, 0, 0)
        for idx, comp in enumerate(targets):
            phi = 2.0 * math.pi * cyc * u + ph + idx * spread
            w_val = math.sin(phi)
            dx = _r_half_away(amp_x * w_val)
            dy = _r_half_away(amp_y * w_val)
            for px, py in comp:
                nx, ny = px + dx, py + dy
                if 0 <= nx < lw and 0 <= ny < lh:
                    out[ny, nx] = arr[py, px]
        return out

    raise SpecError(f"unsupported pixel_pulse mode {mode!r}", code="invalid-spec-field")


def parse_rgba(value: Any, *, label: str = "color") -> Tuple[int, int, int, int]:
    """Parse hex `#rrggbb` / `#rrggbbaa` or `[r, g, b]` / `[r, g, b, a]` into 8-bit RGBA."""
    if isinstance(value, str):
        s = value.strip()
        if s.startswith("#"):
            s = s[1:]
        if len(s) == 6:
            r, g, b = parse_hex("#" + s)
            return (r, g, b, 255)
        if len(s) == 8:
            try:
                return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
            except ValueError as exc:
                raise SpecError(f"{label}: invalid RGBA hex {value!r}", code="invalid-spec-field") from exc
        raise SpecError(f"{label}: hex color must be #rrggbb or #rrggbbaa (got {value!r})", code="invalid-spec-field")
    if isinstance(value, (list, tuple)) and len(value) in (3, 4):
        vals: List[int] = []
        for c in value:
            if not is_int_strict(c) or not (0 <= int(c) <= 255):
                raise SpecError(f"{label}: channel must be int 0..255 (got {c!r})", code="invalid-spec-field")
            vals.append(int(c))
        if len(vals) == 3:
            vals.append(255)
        return (vals[0], vals[1], vals[2], vals[3])
    raise SpecError(f"{label}: expected #rrggbb[#aa] or [r,g,b[,a]]", code="invalid-field-type")


def _resolve_scene_palette(raw_pal: Any) -> Optional[List[RGB]]:
    if raw_pal is None:
        return None
    if isinstance(raw_pal, str):
        return load_palette(raw_pal, max_colors=MAX_INDEXED_COLORS)
    if isinstance(raw_pal, list):
        out: List[RGB] = []
        for idx, item in enumerate(raw_pal):
            r, g, b, _ = parse_rgba(item, label=f"palette[{idx}]")
            out.append((r, g, b))
        if len(out) > MAX_INDEXED_COLORS:
            raise SpecError(
                f"scene palette has {len(out)} colors (max {MAX_INDEXED_COLORS} for indexed mode)",
                code="palette-exceeds-255",
            )
        return out
    raise SpecError("scene.palette must be a palette name/path or list of colors", code="invalid-field-type")


def _validate_coverage_contract(
    raw_cc: Any,
    *,
    label: str,
    base_dir: Optional[Path],
) -> Dict[str, Any]:
    """Validate optional `coverage_contract` block on a scene layer or detail."""
    cc = copy.deepcopy(check_closed_keys(raw_cc, set(), _COVERAGE_CONTRACT_OPT, label, err_cls=SpecError))
    if cc.get("protected_mask") is not None:
        validate_mask_spec_structure(cc["protected_mask"], label=f"{label}.protected_mask", base_dir=base_dir, err_cls=SpecError)
    if cc.get("intentional_void_mask") is not None:
        validate_mask_spec_structure(
            cc["intentional_void_mask"], label=f"{label}.intentional_void_mask", base_dir=base_dir, err_cls=SpecError
        )
    if cc.get("backing_layers") is not None:
        bl = cc["backing_layers"]
        if not isinstance(bl, list) or any(not isinstance(it, str) or not it.strip() for it in bl):
            raise SpecError(f"{label}.backing_layers must be a list of non-empty layer/detail ids", code="invalid-field-type")
    if cc.get("contour_reserve_px") is not None:
        cr = cc["contour_reserve_px"]
        if not is_int_strict(cr) or int(cr) < 0:
            raise SpecError(f"{label}.contour_reserve_px must be int >= 0", code="invalid-spec-field")
        cc["contour_reserve_px"] = int(cr)
    if cc.get("reserve_kernel") is not None:
        rk = cc["reserve_kernel"]
        if rk not in ("cross4", "box8"):
            raise SpecError(f"{label}.reserve_kernel must be 'cross4' or 'box8'", code="invalid-spec-field")
    if cc.get("min_retained_ratio") is not None:
        mr = cc["min_retained_ratio"]
        if not is_num_strict(mr) or not (0.0 < float(mr) <= 1.0):
            raise SpecError(f"{label}.min_retained_ratio must be in (0.0, 1.0]", code="invalid-spec-field")
        cc["min_retained_ratio"] = float(mr)
    if cc.get("bulk_transform_mode") is not None:
        btm = cc["bulk_transform_mode"]
        if btm not in ("common_ancestor", "layer_rigid", "none"):
            raise SpecError(
                f"{label}.bulk_transform_mode must be 'common_ancestor', 'layer_rigid', or 'none'",
                code="invalid-spec-field",
            )
    return cc


def _validate_field_op_params(
    op: Dict[str, Any],
    *,
    olabel: str,
    kind: str,
    known_field_ids: Set[str],
) -> None:
    """Validate optional spatial-field, spring-response, and quantization params on scene operators."""
    fid = op.get("field_id")
    if fid is not None:
        if not isinstance(fid, str) or not fid.strip():
            raise SpecError(f"{olabel}.field_id must be a non-empty string", code="invalid-field-type")
        if fid not in known_field_ids:
            raise SpecError(
                f"unknown-reference-id: {olabel}.field_id references unknown field {fid!r}",
                code="unknown-reference-id",
            )
    if op.get("field_gain") is not None:
        if not is_num_strict(op["field_gain"]) or not math.isfinite(float(op["field_gain"])):
            raise SpecError(f"{olabel}.field_gain must be a finite number", code="invalid-spec-field")
    resp = op.get("response_mode")
    if resp is not None:
        if resp not in _FIELD_RESPONSE_MODES:
            raise SpecError(f"{olabel}.response_mode must be one of {_FIELD_RESPONSE_MODES}", code="invalid-spec-field")
        if fid is None:
            raise SpecError(f"{olabel}.response_mode requires 'field_id'", code="invalid-spec-field")
    smode = op.get("sampling_mode")
    if smode is not None:
        if smode not in _FIELD_SAMPLING_MODES:
            raise SpecError(f"{olabel}.sampling_mode must be one of {_FIELD_SAMPLING_MODES}", code="invalid-spec-field")
        if smode == "local_scanline" and kind != "wave_sway":
            raise SpecError(
                f"{olabel}.sampling_mode='local_scanline' is only supported on wave_sway (got {kind!r})",
                code="invalid-spec-field",
            )
        if smode == "local_scanline" and resp == "spring":
            raise SpecError(
                f"{olabel}: sampling_mode='local_scanline' cannot combine with response_mode='spring'",
                code="invalid-spec-field",
            )
    if resp == "spring":
        w0 = op.get("omega0", 6.0)
        if not is_num_strict(w0) or float(w0) <= 0.0:
            raise SpecError(f"{olabel}.omega0 must be > 0", code="invalid-spec-field")
        zr = op.get("zeta_rel", 0.0)
        zd = op.get("zeta_drag", 0.35)
        if not is_num_strict(zr) or float(zr) < 0.0 or not is_num_strict(zd) or float(zd) < 0.0:
            raise SpecError(f"{olabel}: zeta_rel and zeta_drag must be >= 0", code="invalid-spec-field")
        if float(zr) + float(zd) <= 0.0:
            raise SpecError(f"{olabel}: zeta_rel + zeta_drag must be > 0", code="invalid-spec-field")
        dt_m = op.get("dt_max_ms", 10.0)
        if not is_num_strict(dt_m) or float(dt_m) <= 0.0:
            raise SpecError(f"{olabel}.dt_max_ms must be > 0", code="invalid-spec-field")
        eps = op.get("eps_conv_px", 1e-4)
        if not is_num_strict(eps) or float(eps) <= 0.0:
            raise SpecError(f"{olabel}.eps_conv_px must be > 0", code="invalid-spec-field")
        pm = op.get("p_max", 20)
        if not is_int_strict(pm) or int(pm) < 1:
            raise SpecError(f"{olabel}.p_max must be int >= 1", code="invalid-spec-field")
    if op.get("max_disp_px") is not None:
        if not is_num_strict(op["max_disp_px"]) or float(op["max_disp_px"]) <= 0.0:
            raise SpecError(f"{olabel}.max_disp_px must be > 0", code="invalid-spec-field")
    if op.get("hysteresis_px") is not None:
        hp = op["hysteresis_px"]
        if not is_num_strict(hp) or not (0.0 <= float(hp) < 0.5):
            raise SpecError(f"{olabel}.hysteresis_px must be in [0.0, 0.5)", code="invalid-spec-field")
    if op.get("max_angle_deg") is not None:
        if not is_num_strict(op["max_angle_deg"]) or float(op["max_angle_deg"]) <= 0.0:
            raise SpecError(f"{olabel}.max_angle_deg must be > 0", code="invalid-spec-field")
    if op.get("angle_step_deg") is not None:
        if kind != "pivot_rotate":
            raise SpecError(f"{olabel}.angle_step_deg is only supported on pivot_rotate", code="invalid-spec-field")
        sd = op["angle_step_deg"]
        if not is_num_strict(sd) or float(sd) <= 0.0:
            raise SpecError(f"{olabel}.angle_step_deg must be > 0", code="invalid-spec-field")
        if op.get("angle_hysteresis_deg") is not None:
            hd = op["angle_hysteresis_deg"]
            if not is_num_strict(hd) or not (0.0 <= float(hd) < 0.5 * float(sd)):
                raise SpecError(
                    f"{olabel}.angle_hysteresis_deg must be in [0.0, 0.5 * angle_step_deg)",
                    code="invalid-spec-field",
                )
    elif op.get("angle_hysteresis_deg") is not None:
        raise SpecError(f"{olabel}.angle_hysteresis_deg requires 'angle_step_deg'", code="invalid-spec-field")


def _validate_operator_list(
    ops: Any,
    *,
    label: str,
    color_mode: str,
    known_field_ids: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    if ops is None:
        return []
    if not isinstance(ops, list):
        raise SpecError(f"{label}.operators must be a list", code="invalid-field-type")
    out: List[Dict[str, Any]] = []
    seen_rigid = False
    has_wrap = False
    has_rotate = False
    for oi, raw_op in enumerate(ops):
        olabel = f"{label}.operators[{oi}]"
        if not isinstance(raw_op, dict) or raw_op.get("kind") not in _OP_KINDS:
            raise SpecError(f"{olabel}.kind must be one of {_OP_KINDS}", code="invalid-spec-field")
        op = copy.deepcopy(raw_op)
        kind = op["kind"]

        # Same-node ordering: non-rigid geometric ops must NOT appear after rigid ops (Rev 4 P0-2 / P1-1)
        if _is_non_rigid_geom_op(op) and seen_rigid:
            raise SpecError(
                f"invalid-operator-order: {olabel} ({kind}) cannot appear after a rigid operator on {label}",
                code="invalid-operator-order",
            )
        if kind in _RIGID_OP_KINDS:
            seen_rigid = True
        if _is_wrap_op(op):
            has_wrap = True
        if kind == "pivot_rotate":
            has_rotate = True

        # Per-operator parameter checks
        kfids = known_field_ids or set()
        if kind == "oscillate":
            curve = str(op.get("curve", "sine"))
            if curve not in _CURVE_KINDS:
                raise SpecError(f"{olabel}.curve must be one of {_CURVE_KINDS}", code="invalid-spec-field")
            dc_raw = op.get("duty_cycle", 0.5)
            if not is_num_strict(dc_raw):
                raise SpecError(f"{olabel}.duty_cycle must be a number in (0.0, 1.0)", code="invalid-field-type")
            dc = float(dc_raw)
            if not (0.0 < dc < 1.0):
                raise SpecError(f"{olabel}.duty_cycle must be in (0.0, 1.0)", code="invalid-spec-field")
            cyc = op.get("cycles_per_loop", 1)
            if not is_int_strict(cyc) or int(cyc) < 1:
                raise SpecError(f"{olabel}.cycles_per_loop must be int >= 1", code="invalid-spec-field")
            _validate_field_op_params(op, olabel=olabel, kind=kind, known_field_ids=kfids)
        elif kind == "pivot_rotate":
            mode = str(op.get("mode", "oscillate"))
            if mode not in ("oscillate", "spin"):
                raise SpecError(f"{olabel}.mode must be 'oscillate' or 'spin'", code="invalid-spec-field")
            curve = str(op.get("curve", "sine"))
            if curve not in _CURVE_KINDS:
                raise SpecError(f"{olabel}.curve must be one of {_CURVE_KINDS}", code="invalid-spec-field")
            dc_raw = op.get("duty_cycle", 0.5)
            if not is_num_strict(dc_raw):
                raise SpecError(f"{olabel}.duty_cycle must be a number in (0.0, 1.0)", code="invalid-field-type")
            dc = float(dc_raw)
            if not (0.0 < dc < 1.0):
                raise SpecError(f"{olabel}.duty_cycle must be in (0.0, 1.0)", code="invalid-spec-field")
            pv = op.get("pivot", "center")
            if isinstance(pv, str):
                if pv not in _NAMED_PIVOTS:
                    raise SpecError(f"{olabel}.pivot must be [x, y] or one of {_NAMED_PIVOTS}", code="invalid-spec-field")
            elif isinstance(pv, (list, tuple)):
                if len(pv) != 2 or not all(is_num_strict(v) for v in pv):
                    raise SpecError(f"{olabel}.pivot coordinates must be [x, y] numbers", code="invalid-field-type")
            else:
                raise SpecError(f"{olabel}.pivot must be [x, y] or named anchor", code="invalid-field-type")
            cyc = op.get("cycles_per_loop", 1)
            if not is_int_strict(cyc) or int(cyc) < 1:
                raise SpecError(f"{olabel}.cycles_per_loop must be int >= 1", code="invalid-spec-field")
            _validate_field_op_params(op, olabel=olabel, kind=kind, known_field_ids=kfids)
        elif kind == "wave_sway":
            _validate_field_op_params(op, olabel=olabel, kind=kind, known_field_ids=kfids)
        elif kind == "dither_pulse":
            resolve_dither_anchor(op, label=olabel)
        elif kind == "brightness_pulse":
            if op.get("tint_color") is not None:
                parse_rgba(op["tint_color"], label=f"{olabel}.tint_color")
            cyc = op.get("cycles_per_loop", 1)
            if not is_int_strict(cyc) or int(cyc) < 1:
                raise SpecError(f"{olabel}.cycles_per_loop must be int >= 1", code="invalid-spec-field")
        elif kind == "pixel_pulse":
            pmode = str(op.get("mode", "brightness"))
            if pmode not in ("brightness", "shift", "ramp"):
                raise SpecError(f"{olabel}.mode must be 'brightness', 'shift', or 'ramp'", code="invalid-spec-field")
            ptarget = op.get("target", "auto")
            if not isinstance(ptarget, str) or ptarget not in ("auto", "pixels", "clusters"):
                raise SpecError(f"{olabel}.target must be 'auto', 'pixels', or 'clusters'", code="invalid-spec-field")
            if pmode == "ramp":
                ramp_raw = op.get("ramp")
                if not isinstance(ramp_raw, list) or len(ramp_raw) < 2:
                    raise SpecError(f"{olabel}: pixel_pulse(mode='ramp') requires 'ramp' list with >= 2 colors", code="invalid-spec-field")
                for ri, c in enumerate(ramp_raw):
                    _, _, _, a_c = parse_rgba(c, label=f"{olabel}.ramp[{ri}]")
                    if color_mode == "indexed" and 0 < a_c < 255:
                        raise SpecError(
                            f"{olabel}.ramp[{ri}]: partial alpha {a_c} rejected in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )
            cyc = op.get("cycles_per_loop", 1)
            if not is_int_strict(cyc) or int(cyc) < 1:
                raise SpecError(f"{olabel}.cycles_per_loop must be int >= 1", code="invalid-spec-field")
            spread = op.get("phase_spread_rad", 0.6)
            if not is_num_strict(spread) or float(spread) < 0.0:
                raise SpecError(f"{olabel}.phase_spread_rad must be >= 0", code="invalid-spec-field")
        elif kind == "opacity_pulse":
            lo = op.get("min_opacity", 140)
            hi = op.get("max_opacity", 255)
            if not is_int_strict(lo) or not is_int_strict(hi) or not (0 <= int(lo) <= 255) or not (0 <= int(hi) <= 255):
                raise SpecError(f"{olabel}: min_opacity/max_opacity must be int 0..255", code="invalid-spec-field")
            cyc = op.get("cycles_per_loop", 1)
            if not is_int_strict(cyc) or int(cyc) < 1:
                raise SpecError(f"{olabel}.cycles_per_loop must be int >= 1", code="invalid-spec-field")

        out.append(op)

    if has_wrap and has_rotate:
        raise SpecError(
            f"wrap-with-rotation-unsupported: {label} cannot combine wrap_drift/oscillate(wrap=true) with pivot_rotate",
            code="wrap-with-rotation-unsupported",
        )
    return out


def validate_scene_spec(
    raw: Any,
    *,
    base_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Validate and normalize a closed `pixelsmith-scene/1` specification (Contracts A–G)."""
    check_no_approval_keys(raw, err_cls=SpecError)
    obj = copy.deepcopy(check_closed_keys(raw, _TOP_REQ, _TOP_OPT, "scene.json", err_cls=SpecError))

    if obj["schema"] != SCENE_SCHEMA:
        raise SpecError(f"scene.schema must be {SCENE_SCHEMA!r} (got {obj['schema']!r})", code="invalid-spec-field")
    if not isinstance(obj["name"], str) or not obj["name"].strip():
        raise SpecError("scene.name must be a non-empty string", code="invalid-field-type")

    canvas = obj["canvas"]
    if not isinstance(canvas, dict):
        raise SpecError("scene.canvas must be an object {width, height}", code="invalid-field-type")
    check_closed_keys(canvas, {"width", "height"}, set(), "scene.canvas", err_cls=SpecError)
    if not is_int_strict(canvas["width"]) or not is_int_strict(canvas["height"]):
        raise SpecError("scene.canvas width/height must be integers", code="invalid-field-type")
    width, height = int(canvas["width"]), int(canvas["height"])

    color_mode = str(obj.get("color_mode", "rgba"))
    if color_mode not in ("rgba", "indexed"):
        raise SpecError(f"scene.color_mode must be 'rgba' or 'indexed' (got {color_mode!r})", code="invalid-spec-field")
    obj["color_mode"] = color_mode
    pal = _resolve_scene_palette(obj.get("palette"))
    if color_mode == "indexed" and not pal:
        raise SpecError("scene.color_mode='indexed' requires an explicit 'palette'", code="invalid-spec-field")
    obj["_resolved_palette"] = pal

    # Timing resolution
    if "frame_durations_ms" in obj and obj["frame_durations_ms"] is not None:
        durs = obj["frame_durations_ms"]
        if not isinstance(durs, list) or not durs or any(not is_int_strict(d) or int(d) <= 0 for d in durs):
            raise SpecError("scene.frame_durations_ms must be a non-empty list of positive ints", code="invalid-spec-field")
        frame_durations_ms = [int(d) for d in durs]
    else:
        n_frames = int(obj.get("frames", 1))
        if not is_int_strict(obj.get("frames", 1)) or n_frames < 1:
            raise SpecError("scene.frames must be an integer >= 1", code="invalid-spec-field")
        if "duration_ms" in obj and obj["duration_ms"] is not None:
            if not is_int_strict(obj["duration_ms"]) or int(obj["duration_ms"]) <= 0:
                raise SpecError("scene.duration_ms must be a positive int", code="invalid-spec-field")
            per_ms = int(obj["duration_ms"])
        elif "fps" in obj and obj["fps"] is not None:
            if not is_num_strict(obj["fps"]) or float(obj["fps"]) <= 0.0:
                raise SpecError("scene.fps must be numeric > 0", code="invalid-spec-field")
            per_ms = max(10, int(round(1000.0 / float(obj["fps"]))))
        else:
            per_ms = 100
        frame_durations_ms = [per_ms] * n_frames

    n_frames = len(frame_durations_ms)
    validate_canvas_bounds(width, height, frames=n_frames, label=obj["name"])
    obj["frame_durations_ms"] = frame_durations_ms
    obj["frames"] = n_frames
    obj["asset_kind"] = "animated" if n_frames > 1 else "static"
    obj["loop"] = bool(obj.get("loop", True))
    direction = str(obj.get("direction", "forward"))
    if direction not in ("forward", "reverse", "pingpong"):
        raise SpecError(f"scene.direction must be forward|reverse|pingpong (got {direction!r})", code="invalid-spec-field")
    obj["direction"] = direction

    pnorm = obj.get("pivot_norm", [0.5, 0.0])
    if not isinstance(pnorm, list) or len(pnorm) != 2 or not all(is_num_strict(v) for v in pnorm):
        raise SpecError("scene.pivot_norm must be [x, y] numbers", code="invalid-spec-field")
    obj["pivot_norm"] = [float(pnorm[0]), float(pnorm[1])]
    obj["pivot_origin"] = str(obj.get("pivot_origin", "bottom_left"))

    raw_layers = obj["layers"]
    if not isinstance(raw_layers, list) or not raw_layers:
        raise SpecError("scene.layers must be a non-empty list", code="invalid-spec-field")

    # Optional top-level spatial motion fields (single authoritative schema via motion_plan.py)
    raw_fields = obj.get("fields")
    if raw_fields is not None:
        norm_fields = validate_fields_list(raw_fields, spec=None, label="scene.fields", err_cls=SpecError)
        obj["fields"] = norm_fields
    else:
        norm_fields = []
    known_field_ids: Set[str] = {str(f["id"]) for f in norm_fields}

    bdir = Path(base_dir).resolve() if base_dir is not None else None

    # Pass 1: Normalize layers & details, enforce global unique ID namespace (Contract A)
    seen_ids: Set[str] = set()
    id_to_owner_layer: Dict[str, str] = {}
    norm_layers: List[Dict[str, Any]] = []

    for li, raw_l in enumerate(raw_layers):
        label = f"scene.layers[{li}]"
        check_no_approval_keys(raw_l, err_cls=SpecError)
        ld = copy.deepcopy(check_closed_keys(raw_l, _LAYER_REQ, _LAYER_OPT, label, err_cls=SpecError))
        lid = ld["id"]
        if not isinstance(lid, str) or not lid.strip():
            raise SpecError(f"{label}.id must be a non-empty string", code="invalid-field-type")
        if lid in seen_ids:
            raise SpecError(f"duplicate scene layer/detail id {lid!r}", code="invalid-spec-field")
        seen_ids.add(lid)
        id_to_owner_layer[lid] = lid

        kind = ld["kind"]
        if kind not in SCENE_LAYER_KINDS:
            raise SpecError(f"{label}.kind must be one of {SCENE_LAYER_KINDS} (got {kind!r})", code="invalid-spec-field")

        ld.setdefault("name", lid)
        ld.setdefault("z", li)
        if not is_int_strict(ld["z"]):
            raise SpecError(f"{label}.z must be an integer", code="invalid-field-type")
        ld["visible"] = bool(ld.get("visible", True))
        op_val = ld.get("opacity", 255)
        if not is_int_strict(op_val) or not (0 <= int(op_val) <= 255):
            raise SpecError(f"{label}.opacity must be int 0..255", code="invalid-spec-field")
        ld["opacity"] = int(op_val)

        default_bm = (
            "addition"
            if kind == "sunlight"
            else ("multiply" if kind == "lighting" else "normal")
        )
        bm, _ = normalize_blend_mode(str(ld.get("blend_mode", default_bm)))
        ld["blend_mode"] = bm

        sep = str(ld.get("separability", "independent_layer"))
        if sep not in SEPARABILITY_MODES:
            raise SpecError(f"{label}.separability must be one of {SEPARABILITY_MODES}", code="invalid-spec-field")
        ld["separability"] = sep

        off = ld.get("offset", [0, 0])
        if not isinstance(off, list) or len(off) != 2 or not all(is_int_strict(v) for v in off):
            raise SpecError(f"{label}.offset must be [x, y] integers", code="invalid-spec-field")
        ld["offset"] = [int(off[0]), int(off[1])]

        if ld.get("mask") is not None:
            validate_mask_spec_structure(ld["mask"], label=f"{label}.mask", base_dir=bdir, err_cls=SpecError)

        if kind == "particles":
            cnt = int(ld.get("count", 24))
            if cnt < 1 or cnt > MAX_SCENE_PARTICLES:
                raise SpecError(
                    f"{label}.count must be 1..{MAX_SCENE_PARTICLES} (got {cnt})",
                    code="invalid-spec-field",
                )
            ld["count"] = cnt

        if color_mode == "indexed":
            if bm != "normal":
                raise SpecError(
                    f"{label}: blend_mode={bm!r} is forbidden in indexed mode",
                    code="alpha-loss-in-indexed-mode",
                )
            if 0 < ld["opacity"] < 255:
                raise SpecError(
                    f"{label}: partial opacity {ld['opacity']} (1..254) is forbidden in indexed mode",
                    code="alpha-loss-in-indexed-mode",
                )
            if ld.get("color") is not None:
                _, _, _, ca = parse_rgba(ld["color"], label=f"{label}.color")
                if 0 < ca < 255:
                    raise SpecError(
                        f"{label}.color: partial alpha {ca} is forbidden in indexed mode",
                        code="alpha-loss-in-indexed-mode",
                    )
            if isinstance(ld.get("stops"), list):
                for si, st in enumerate(ld["stops"]):
                    sc = st["color"] if isinstance(st, dict) and "color" in st else st
                    _, _, _, sa = parse_rgba(sc, label=f"{label}.stops[{si}]")
                    if 0 < sa < 255:
                        raise SpecError(
                            f"{label}.stops[{si}]: partial alpha {sa} is forbidden in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )

        if bdir is not None:
            if isinstance(ld.get("source"), str) and ld["source"].strip():
                resolve_contained_file(bdir, ld["source"], bdir, bdir, max_leading_up=0)
            if isinstance(ld.get("sources"), list):
                for si, sp in enumerate(ld["sources"]):
                    if not isinstance(sp, str) or not sp.strip():
                        raise SpecError(f"{label}.sources[{si}] must be a non-empty path", code="invalid-field-type")
                    resolve_contained_file(bdir, sp, bdir, bdir, max_leading_up=0)

        if ld.get("material") is not None and (not isinstance(ld["material"], str) or not ld["material"].strip()):
            raise SpecError(f"{label}.material must be a non-empty string", code="invalid-field-type")
        if ld.get("semantic_role") is not None and (not isinstance(ld["semantic_role"], str) or not ld["semantic_role"].strip()):
            raise SpecError(f"{label}.semantic_role must be a non-empty string", code="invalid-field-type")
        if ld.get("connectivity_policy") is not None:
            lpol = ld["connectivity_policy"]
            if not isinstance(lpol, str) or lpol not in _LAYER_CONNECTIVITY_POLICIES:
                raise SpecError(
                    f"{label}.connectivity_policy must be one of {_LAYER_CONNECTIVITY_POLICIES} "
                    "(use detail-level connectivity_policy='allow_animated_fragments' for dynamic sub-details)",
                    code="invalid-spec-field",
                )
        for bkey in ("allow_disconnected", "allow_holes", "allow_hard_overlay_edges", "allow_manual_continuous_patches", "strict_palette"):
            if ld.get(bkey) is not None and not isinstance(ld[bkey], bool):
                raise SpecError(f"{label}.{bkey} must be bool", code="invalid-field-type")
        if ld.get("connectivity_policy") == "connected" and ld.get("allow_disconnected") is True:
            raise SpecError(
                f"{label}: contradictory connectivity_policy='connected' and allow_disconnected=true",
                code="invalid-spec-field",
            )
        if ld.get("connectivity_policy") == "scatter" and ld.get("allow_disconnected") is False:
            raise SpecError(
                f"{label}: contradictory connectivity_policy='scatter' and allow_disconnected=false",
                code="invalid-spec-field",
            )
        if ld.get("period_x_px") is not None:
            pxp = ld["period_x_px"]
            if not is_num_strict(pxp) or float(pxp) <= 0.0:
                raise SpecError(f"{label}.period_x_px must be > 0", code="invalid-spec-field")
        if ld.get("dither") is not None:
            if not isinstance(ld["dither"], dict):
                raise SpecError(f"{label}.dither must be an object", code="invalid-field-type")
            resolve_dither_anchor(ld["dither"], label=f"{label}.dither")
        if ld.get("coverage_contract") is not None:
            ld["coverage_contract"] = _validate_coverage_contract(
                ld["coverage_contract"], label=f"{label}.coverage_contract", base_dir=bdir
            )

        # Wave 2: DAG dependency, occlusion, cast_shadow, and planar_reflection field validation
        if ld.get("occlude_by_layers") is not None:
            occ = ld["occlude_by_layers"]
            if not isinstance(occ, list) or any(not isinstance(it, str) or not it.strip() for it in occ):
                raise SpecError(f"{label}.occlude_by_layers must be a list of layer ids", code="invalid-field-type")
        if ld.get("rim_preserve_px") is not None:
            rp = ld["rim_preserve_px"]
            if not is_int_strict(rp) or int(rp) < 0:
                raise SpecError(f"{label}.rim_preserve_px must be int >= 0", code="invalid-spec-field")
            ld["rim_preserve_px"] = int(rp)
        if ld.get("source_layers") is not None:
            sls = ld["source_layers"]
            if not isinstance(sls, list) or not sls or any(not isinstance(it, str) or not it.strip() for it in sls):
                raise SpecError(f"{label}.source_layers must be a non-empty list of layer ids", code="invalid-field-type")
        if kind in ("cast_shadow", "planar_reflection"):
            if not ld.get("source_layers"):
                raise SpecError(f"{label}: kind={kind!r} requires non-empty 'source_layers'", code="invalid-spec-field")
        if ld.get("receiver_mask") is not None:
            validate_mask_spec_structure(ld["receiver_mask"], label=f"{label}.receiver_mask", base_dir=bdir, err_cls=SpecError)
        if ld.get("shadow_offset") is not None:
            so = ld["shadow_offset"]
            if not isinstance(so, list) or len(so) != 2 or not all(is_num_strict(v) for v in so):
                raise SpecError(f"{label}.shadow_offset must be [dx, dy] numbers", code="invalid-spec-field")
        if ld.get("shadow_scale_y") is not None:
            ssy = ld["shadow_scale_y"]
            if not is_num_strict(ssy) or float(ssy) <= 0.0:
                raise SpecError(f"{label}.shadow_scale_y must be > 0", code="invalid-spec-field")
        if ld.get("shadow_anchor_y") is not None and not is_num_strict(ld["shadow_anchor_y"]):
            raise SpecError(f"{label}.shadow_anchor_y must be numeric", code="invalid-field-type")
        if ld.get("shadow_skew_x") is not None and not is_num_strict(ld["shadow_skew_x"]):
            raise SpecError(f"{label}.shadow_skew_x must be numeric", code="invalid-field-type")
        if ld.get("mirror_y") is not None and not is_num_strict(ld["mirror_y"]):
            raise SpecError(f"{label}.mirror_y must be numeric", code="invalid-field-type")
        if ld.get("ripple_field_id") is not None:
            rfid = ld["ripple_field_id"]
            if not isinstance(rfid, str) or not rfid.strip():
                raise SpecError(f"{label}.ripple_field_id must be a non-empty string", code="invalid-field-type")
            if rfid not in known_field_ids:
                raise SpecError(
                    f"unknown-reference-id: {label}.ripple_field_id references unknown field {rfid!r}",
                    code="unknown-reference-id",
                )
        if ld.get("ripple_amp_px") is not None and (not is_num_strict(ld["ripple_amp_px"]) or float(ld["ripple_amp_px"]) < 0.0):
            raise SpecError(f"{label}.ripple_amp_px must be >= 0", code="invalid-spec-field")
        if ld.get("ripple_wavelength_px") is not None and (not is_num_strict(ld["ripple_wavelength_px"]) or float(ld["ripple_wavelength_px"]) <= 0.0):
            raise SpecError(f"{label}.ripple_wavelength_px must be > 0", code="invalid-spec-field")
        if ld.get("ripple_cycles_per_loop") is not None and (not is_int_strict(ld["ripple_cycles_per_loop"]) or int(ld["ripple_cycles_per_loop"]) < 1):
            raise SpecError(f"{label}.ripple_cycles_per_loop must be int >= 1", code="invalid-spec-field")
        if ld.get("tint_color") is not None:
            parse_rgba(ld["tint_color"], label=f"{label}.tint_color")
        if ld.get("tint_strength") is not None:
            ts = ld["tint_strength"]
            if not is_num_strict(ts) or not (0.0 <= float(ts) <= 1.0):
                raise SpecError(f"{label}.tint_strength must be in [0.0, 1.0]", code="invalid-spec-field")

        ld["operators"] = _validate_operator_list(
            ld.get("operators"), label=label, color_mode=color_mode, known_field_ids=known_field_ids
        )

        # Normalize optional sub-layer `details[]`
        raw_details = ld.get("details")
        norm_details: List[Dict[str, Any]] = []
        if raw_details is not None:
            if not isinstance(raw_details, list):
                raise SpecError(f"{label}.details must be a list", code="invalid-field-type")
            for di, raw_d in enumerate(raw_details):
                dlabel = f"{label}.details[{di}]"
                check_no_approval_keys(raw_d, err_cls=SpecError)
                dd = copy.deepcopy(check_closed_keys(raw_d, _DETAIL_REQ, _DETAIL_OPT, dlabel, err_cls=SpecError))
                did = dd["id"]
                if not isinstance(did, str) or not did.strip():
                    raise SpecError(f"{dlabel}.id must be a non-empty string", code="invalid-field-type")
                if did in seen_ids:
                    raise SpecError(f"duplicate scene layer/detail id {did!r}", code="invalid-spec-field")
                seen_ids.add(did)
                id_to_owner_layer[did] = lid

                dd.setdefault("name", did)
                if dd.get("parent_id") is None:
                    dd["parent_id"] = lid
                if not isinstance(dd["parent_id"], str) or not dd["parent_id"].strip():
                    raise SpecError(f"{dlabel}.parent_id must be a non-empty string", code="invalid-field-type")

                if dd.get("scale") is not None and dd["scale"] not in _DETAIL_SCALES:
                    raise SpecError(f"{dlabel}.scale must be one of {_DETAIL_SCALES}", code="invalid-spec-field")
                if dd.get("motion_role") is not None and dd["motion_role"] not in _DETAIL_MOTION_ROLES:
                    raise SpecError(f"{dlabel}.motion_role must be one of {_DETAIL_MOTION_ROLES}", code="invalid-spec-field")
                if dd.get("motion_kind") is not None:
                    mk = dd["motion_kind"]
                    if mk not in _DETAIL_MOTION_KINDS:
                        raise SpecError(f"{dlabel}.motion_kind must be one of {_DETAIL_MOTION_KINDS}", code="invalid-spec-field")
                    dd["motion_kind"] = mk
                else:
                    dd["motion_kind"] = None
                if dd.get("condition") is not None and (not isinstance(dd["condition"], str) or not dd["condition"].strip()):
                    raise SpecError(f"{dlabel}.condition must be a non-empty string", code="invalid-field-type")
                if dd.get("condition_active") is not None and not isinstance(dd["condition_active"], bool):
                    raise SpecError(f"{dlabel}.condition_active must be bool", code="invalid-field-type")
                if dd.get("material") is not None and (not isinstance(dd["material"], str) or not dd["material"].strip()):
                    raise SpecError(f"{dlabel}.material must be a non-empty string", code="invalid-field-type")
                if dd.get("semantic_role") is not None and (not isinstance(dd["semantic_role"], str) or not dd["semantic_role"].strip()):
                    raise SpecError(f"{dlabel}.semantic_role must be a non-empty string", code="invalid-field-type")
                if dd.get("connectivity_policy") is not None:
                    dpol = dd["connectivity_policy"]
                    if not isinstance(dpol, str) or dpol not in _DETAIL_CONNECTIVITY_POLICIES:
                        raise SpecError(
                            f"{dlabel}.connectivity_policy must be one of {_DETAIL_CONNECTIVITY_POLICIES}",
                            code="invalid-spec-field",
                        )
                    if dpol == "allow_animated_fragments":
                        mrole = dd.get("motion_role")
                        is_active_dyn = (mrole == "dynamic") or (mrole == "conditional" and dd.get("condition_active") is True)
                        if not is_active_dyn:
                            raise SpecError(
                                f"{dlabel}.connectivity_policy='allow_animated_fragments' requires motion_role='dynamic' "
                                "or (motion_role='conditional' and condition_active=true)",
                                code="invalid-spec-field",
                            )
                for dbkey in ("allow_disconnected", "allow_holes"):
                    if dd.get(dbkey) is not None and not isinstance(dd[dbkey], bool):
                        raise SpecError(f"{dlabel}.{dbkey} must be bool", code="invalid-field-type")
                if dd.get("connectivity_policy") == "connected" and dd.get("allow_disconnected") is True:
                    raise SpecError(
                        f"{dlabel}: contradictory connectivity_policy='connected' and allow_disconnected=true",
                        code="invalid-spec-field",
                    )
                if dd.get("connectivity_policy") == "scatter" and dd.get("allow_disconnected") is False:
                    raise SpecError(
                        f"{dlabel}: contradictory connectivity_policy='scatter' and allow_disconnected=false",
                        code="invalid-spec-field",
                    )

                dd["promote_to_layer"] = bool(dd.get("promote_to_layer", False))
                dd["synchronized"] = bool(dd.get("synchronized", False))
                z_sub = dd.get("z_sub", di)
                if not is_int_strict(z_sub):
                    raise SpecError(f"{dlabel}.z_sub must be an integer", code="invalid-field-type")
                dd["z_sub"] = int(z_sub)
                dd["visible"] = bool(dd.get("visible", True))

                dop = dd.get("opacity", 255)
                if not is_int_strict(dop) or not (0 <= int(dop) <= 255):
                    raise SpecError(f"{dlabel}.opacity must be int 0..255", code="invalid-spec-field")
                dd["opacity"] = int(dop)

                dbm, _ = normalize_blend_mode(str(dd.get("blend_mode", "normal")))
                dd["blend_mode"] = dbm

                # Standalone vs extracted selector validation (Contract C, Rev 4 P1-6)
                has_source = dd.get("source") is not None
                has_color = dd.get("color") is not None
                has_mask = dd.get("mask") is not None
                has_pixels = dd.get("pixels") is not None
                has_colors = dd.get("colors") is not None

                if has_source and has_color:
                    raise SpecError(
                        f"{dlabel}: cannot specify both 'source' and 'color' on the same detail",
                        code="invalid-spec-field",
                    )
                if has_color and has_colors:
                    raise SpecError(
                        f"{dlabel}: standalone 'color' detail cannot also declare 'colors' selector",
                        code="invalid-spec-field",
                    )
                if has_color and not (has_mask or has_pixels):
                    raise SpecError(
                        f"{dlabel}: standalone 'color' detail requires 'mask' and/or 'pixels'",
                        code="invalid-spec-field",
                    )
                if not has_source and not has_color and not (has_mask or has_pixels or has_colors):
                    raise SpecError(
                        f"{dlabel}: extracted detail requires at least one selector ('mask', 'pixels', or 'colors')",
                        code="invalid-spec-field",
                    )

                if has_source:
                    if not isinstance(dd["source"], str) or not dd["source"].strip():
                        raise SpecError(f"{dlabel}.source must be a non-empty path", code="invalid-field-type")
                    if bdir is not None:
                        resolve_contained_file(bdir, dd["source"], bdir, bdir, max_leading_up=0)
                if dd.get("offset") is not None:
                    doff = dd["offset"]
                    if not isinstance(doff, list) or len(doff) != 2 or not all(is_int_strict(v) for v in doff):
                        raise SpecError(f"{dlabel}.offset must be [x, y] integers", code="invalid-spec-field")
                    dd["offset"] = [int(doff[0]), int(doff[1])]
                if has_color:
                    _, _, _, dca = parse_rgba(dd["color"], label=f"{dlabel}.color")
                    if color_mode == "indexed" and 0 < dca < 255:
                        raise SpecError(
                            f"{dlabel}.color: partial alpha {dca} is forbidden in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )
                if has_mask:
                    validate_mask_spec_structure(dd["mask"], label=f"{dlabel}.mask", base_dir=bdir, err_cls=SpecError)
                if has_pixels:
                    if not isinstance(dd["pixels"], list) or not dd["pixels"]:
                        raise SpecError(f"{dlabel}.pixels must be a non-empty list of [x, y]", code="invalid-field-type")
                    for pt in dd["pixels"]:
                        if not isinstance(pt, list) or len(pt) != 2 or not all(is_int_strict(v) for v in pt):
                            raise SpecError(f"{dlabel}.pixels entries must be [x, y] integers", code="invalid-field-type")
                        if int(pt[0]) < 0 or int(pt[1]) < 0:
                            raise SpecError(f"{dlabel}.pixels coordinate {pt!r} is out of bounds", code="coord-out-of-bounds")
                if has_colors:
                    if not isinstance(dd["colors"], list) or not dd["colors"]:
                        raise SpecError(f"{dlabel}.colors must be a non-empty list of colors", code="invalid-field-type")
                    for ci, col in enumerate(dd["colors"]):
                        parse_rgba(col, label=f"{dlabel}.colors[{ci}]")
                ctol = dd.get("color_tolerance", 0)
                if not is_int_strict(ctol) or int(ctol) < 0:
                    raise SpecError(f"{dlabel}.color_tolerance must be int >= 0", code="invalid-spec-field")
                dd["color_tolerance"] = int(ctol)

                if dd.get("backfill") is not None:
                    if dd["backfill"] not in _BACKFILL_MODES:
                        raise SpecError(f"{dlabel}.backfill must be one of {_BACKFILL_MODES}", code="invalid-spec-field")
                    if dd["backfill"] == "solid":
                        if dd.get("backfill_color") is None:
                            raise SpecError(f"{dlabel}: backfill='solid' requires 'backfill_color'", code="invalid-spec-field")
                        _, _, _, ba = parse_rgba(dd["backfill_color"], label=f"{dlabel}.backfill_color")
                        if color_mode == "indexed" and 0 < ba < 255:
                            raise SpecError(
                                f"{dlabel}.backfill_color: partial alpha {ba} is forbidden in indexed mode",
                                code="alpha-loss-in-indexed-mode",
                            )
                    elif dd["backfill"] == "underpaint":
                        ups = dd.get("underpaint_source")
                        if not isinstance(ups, str) or not ups.strip():
                            raise SpecError(f"{dlabel}: backfill='underpaint' requires 'underpaint_source'", code="invalid-spec-field")
                        if bdir is not None:
                            resolve_contained_file(bdir, ups, bdir, bdir, max_leading_up=0)
                elif dd.get("backfill_color") is not None:
                    _, _, _, ba = parse_rgba(dd["backfill_color"], label=f"{dlabel}.backfill_color")
                    if color_mode == "indexed" and 0 < ba < 255:
                        raise SpecError(
                            f"{dlabel}.backfill_color: partial alpha {ba} is forbidden in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )
                if dd.get("underpaint_source") is not None:
                    if not isinstance(dd["underpaint_source"], str) or not dd["underpaint_source"].strip():
                        raise SpecError(f"{dlabel}.underpaint_source must be non-empty path", code="invalid-field-type")
                    if bdir is not None:
                        resolve_contained_file(bdir, dd["underpaint_source"], bdir, bdir, max_leading_up=0)

                if color_mode == "indexed":
                    if dbm != "normal":
                        raise SpecError(
                            f"{dlabel}: blend_mode={dbm!r} is forbidden in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )
                    if 0 < dd["opacity"] < 255:
                        raise SpecError(
                            f"{dlabel}: partial opacity {dd['opacity']} (1..254) is forbidden in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )

                if dd.get("dither") is not None:
                    if not isinstance(dd["dither"], dict):
                        raise SpecError(f"{dlabel}.dither must be an object", code="invalid-field-type")
                    resolve_dither_anchor(dd["dither"], label=f"{dlabel}.dither")
                if dd.get("coverage_contract") is not None:
                    dd["coverage_contract"] = _validate_coverage_contract(
                        dd["coverage_contract"], label=f"{dlabel}.coverage_contract", base_dir=bdir
                    )

                dd["operators"] = _validate_operator_list(
                    dd.get("operators"), label=dlabel, color_mode=color_mode, known_field_ids=known_field_ids
                )
                norm_details.append(dd)

        if raw_details is not None:
            ld["details"] = norm_details
        norm_layers.append(ld)

    # Pass 2: Cross-node detail hierarchy, inheritance, promotion, wrap+rot & indexed opacity validation
    for ld in norm_layers:
        lid = ld["id"]
        details = ld.get("details") or []
        by_id: Dict[str, Dict[str, Any]] = {d["id"]: d for d in details}

        # Validate coverage_contract.backing_layers references across the scene namespace
        if ld.get("coverage_contract") and ld["coverage_contract"].get("backing_layers"):
            for bl_id in ld["coverage_contract"]["backing_layers"]:
                if bl_id not in seen_ids:
                    raise SpecError(
                        f"unknown-reference-id: layer {lid!r} coverage_contract.backing_layers references unknown id {bl_id!r}",
                        code="unknown-reference-id",
                    )
        for d in details:
            if d.get("coverage_contract") and d["coverage_contract"].get("backing_layers"):
                for bl_id in d["coverage_contract"]["backing_layers"]:
                    if bl_id not in seen_ids:
                        raise SpecError(
                            f"unknown-reference-id: detail {d['id']!r} coverage_contract.backing_layers references unknown id {bl_id!r}",
                            code="unknown-reference-id",
                        )

        # Same-layer parenting & cycle detection (Contract A)
        for d in details:
            did = d["id"]
            pid = d["parent_id"]
            if pid == lid:
                continue
            if pid not in by_id:
                if pid in id_to_owner_layer:
                    other_layer = id_to_owner_layer[pid]
                    raise SpecError(
                        f"cross-layer-parent-unsupported: detail {did!r} on layer {lid!r} cannot parent to {pid!r} on layer {other_layer!r}; "
                        "keep parent/child on one layer or promote parent within the same layer",
                        code="cross-layer-parent-unsupported",
                    )
                raise SpecError(
                    f"unknown-reference-id: detail {did!r} on layer {lid!r} references unknown parent_id {pid!r}",
                    code="unknown-reference-id",
                )

        # Cycle detection
        for d in details:
            visited: Set[str] = set()
            cur: Optional[str] = d["id"]
            while cur is not None and cur != lid:
                if cur in visited:
                    raise SpecError(
                        f"cycle-in-detail-hierarchy: cycle detected on layer {lid!r} involving detail {cur!r}",
                        code="cycle-in-detail-hierarchy",
                    )
                visited.add(cur)
                cur = by_id[cur]["parent_id"]

        # Build ancestor chain helper: returns [ld, A_1, ..., A_{k-1}, d]
        def _chain(d_item: Dict[str, Any]) -> List[Dict[str, Any]]:
            seq: List[Dict[str, Any]] = []
            cur_id = d_item["id"]
            while cur_id != lid:
                seq.append(by_id[cur_id])
                cur_id = by_id[cur_id]["parent_id"]
            seq.append(ld)
            seq.reverse()
            return seq

        # Check layer-level indexed opacity_pulse
        if color_mode == "indexed":
            l_pulse = _sample_opacity_pulse_series(ld["operators"], n_frames)
            if l_pulse is not None:
                for fi, cop in enumerate(l_pulse):
                    if 0 < cop < 255:
                        raise SpecError(
                            f"layer {lid!r}: opacity_pulse samples partial cel opacity {cop} at frame {fi} in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )
                    eff = int(_mul_un8(np.int32(ld["opacity"]), np.int32(cop)))
                    if 0 < eff < 255:
                        raise SpecError(
                            f"layer {lid!r}: effective opacity {eff} at frame {fi} is partial in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )

        for d in details:
            did = d["id"]
            chain = _chain(d)
            strict_ancs = chain[:-1]

            # 1. Non-rigid ancestor rejection (Rev 4 P0-2)
            for anc in strict_ancs:
                for aop in anc["operators"]:
                    if _is_non_rigid_geom_op(aop):
                        raise SpecError(
                            f"non-rigid-ancestor-unsupported: detail {did!r} cannot inherit from ancestor {anc['id']!r} "
                            f"using non-rigid operator {aop['kind']!r}",
                            code="non-rigid-ancestor-unsupported",
                        )

            # 2. Wrap + rotation exclusion across ancestor/descendant chains (Contract B)
            chain_has_wrap = any(_is_wrap_op(op) for node in chain for op in node["operators"])
            chain_has_rot = any(op["kind"] == "pivot_rotate" for node in chain for op in node["operators"])
            if chain_has_wrap and chain_has_rot:
                raise SpecError(
                    f"wrap-with-rotation-unsupported: detail chain ending at {did!r} combines wrap_drift/oscillate(wrap=true) with pivot_rotate",
                    code="wrap-with-rotation-unsupported",
                )

            # 3. Promotion under non-normal strict ancestor rejection (Contract D, Rev 4 P0-3)
            if d["promote_to_layer"]:
                for anc in strict_ancs:
                    if anc["blend_mode"] != "normal":
                        raise SpecError(
                            f"promote-under-non-normal-blend: cannot promote detail {did!r} under ancestor {anc['id']!r} "
                            f"with blend_mode={anc['blend_mode']!r}",
                            code="promote-under-non-normal-blend",
                        )

            # 4. Indexed mode per-frame opacity validation (node-local/relative AND ancestor-folded, Rev 4 P0-5/B4)
            if color_mode == "indexed":
                # Find nearest promoted-or-layer ancestor index `r`
                r_idx = 0
                for ci in range(len(strict_ancs) - 1, -1, -1):
                    if ci == 0 or strict_ancs[ci].get("promote_to_layer"):
                        r_idx = ci
                        break
                node_pulses = [
                    _sample_opacity_pulse_series(node["operators"], n_frames) or ([255] * n_frames)
                    for node in chain
                ]
                for fi in range(n_frames):
                    # (a) Node's own sampled cel & local opacity
                    own_cop = node_pulses[-1][fi]
                    if 0 < own_cop < 255:
                        raise SpecError(
                            f"detail {did!r}: opacity_pulse samples partial cel opacity {own_cop} at frame {fi} in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )
                    own_eff = int(_mul_un8(np.int32(d["opacity"]), np.int32(own_cop)))
                    if 0 < own_eff < 255:
                        raise SpecError(
                            f"detail {did!r}: local effective opacity {own_eff} at frame {fi} is partial in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )
                    # (b) Relative opacity from nearest promoted-or-layer ancestor R (so opacity=0 ancestor can't hide partial child!)
                    rel_op = _fold_mul_un8([node["opacity"] for node in chain[r_idx + 1 :]])
                    rel_cop = _fold_mul_un8([node_pulses[ci][fi] for ci in range(r_idx + 1, len(chain))])
                    rel_eff = int(_mul_un8(np.int32(rel_op), np.int32(rel_cop)))
                    if 0 < rel_eff < 255:
                        raise SpecError(
                            f"detail {did!r}: relative effective opacity {rel_eff} at frame {fi} is partial in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )
                    # (c) Full ancestor-folded effective opacity
                    full_op = _fold_mul_un8([node["opacity"] for node in chain])
                    full_cop = _fold_mul_un8([node_pulses[ci][fi] for ci in range(len(chain))])
                    full_eff = int(_mul_un8(np.int32(full_op), np.int32(full_cop)))
                    if 0 < full_eff < 255:
                        raise SpecError(
                            f"detail {did!r}: ancestor-folded effective opacity {full_eff} at frame {fi} is partial in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )

    # Wave 2: Validate scene dependency DAG (forward refs allowed, cycles & missing refs rejected)
    _resolve_scene_layer_dag(norm_layers)
    obj["layers"] = norm_layers
    return obj


def _resolve_scene_layer_dag(layers: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Validate scene layer dependency DAG and return deterministic topological evaluation order.

    Dependencies are the union of `source_layers` and `occlude_by_layers`.
    - Raises `SpecError(code="unknown-reference-id")` for unknown layer IDs.
    - Raises `SpecError(code="scene-layer-cycle")` listing the cycle path if any cycle exists.
    - Independent layers tie-break strictly by declared visual `(z, decl_idx)`.
    """
    import heapq

    by_id: Dict[str, Dict[str, Any]] = {}
    decl_idx_by_id: Dict[str, int] = {}
    for idx, ld in enumerate(layers):
        lid = str(ld["id"])
        by_id[lid] = ld
        decl_idx_by_id[lid] = idx

    deps_by_id: Dict[str, List[str]] = {}
    dependents_by_id: Dict[str, List[str]] = {lid: [] for lid in by_id}
    for ld in layers:
        lid = str(ld["id"])
        raw_deps: List[str] = []
        for dep in (ld.get("source_layers") or []):
            if dep not in raw_deps:
                raw_deps.append(str(dep))
        for dep in (ld.get("occlude_by_layers") or []):
            if dep not in raw_deps:
                raw_deps.append(str(dep))
        for dep in raw_deps:
            if dep not in by_id:
                raise SpecError(
                    f"unknown-reference-id: layer {lid!r} depends on unknown layer id {dep!r}",
                    code="unknown-reference-id",
                )
            dependents_by_id[dep].append(lid)
        deps_by_id[lid] = raw_deps

    # Deterministic DFS cycle check reporting exact participating cycle path
    state: Dict[str, int] = {lid: 0 for lid in by_id}  # 0=unvisited, 1=visiting, 2=done
    path: List[str] = []

    def _dfs(u: str) -> None:
        state[u] = 1
        path.append(u)
        for dep in deps_by_id[u]:
            if state[dep] == 1:
                c_start = path.index(dep)
                cycle = path[c_start:] + [dep]
                raise SpecError(
                    f"scene-layer-cycle: cyclic dependency detected ({' -> '.join(cycle)})",
                    code="scene-layer-cycle",
                )
            if state[dep] == 0:
                _dfs(dep)
        path.pop()
        state[u] = 2

    for ld in sorted(layers, key=lambda it: (int(it["z"]), decl_idx_by_id[str(it["id"])])):
        lid = str(ld["id"])
        if state[lid] == 0:
            _dfs(lid)

    # Kahn topological sort with min-heap keyed by declared visual (z, decl_idx)
    indeg: Dict[str, int] = {lid: len(deps_by_id[lid]) for lid in by_id}
    heap: List[Tuple[int, int, str]] = []
    for lid, d_cnt in indeg.items():
        if d_cnt == 0:
            heapq.heappush(heap, (int(by_id[lid]["z"]), decl_idx_by_id[lid], lid))

    ordered: List[Dict[str, Any]] = []
    while heap:
        _, _, u = heapq.heappop(heap)
        ordered.append(by_id[u])
        for nxt in dependents_by_id[u]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                heapq.heappush(heap, (int(by_id[nxt]["z"]), decl_idx_by_id[nxt], nxt))
    return ordered


def _erode_bool_mask_cross(mask: np.ndarray, radius: int) -> np.ndarray:
    """Fast deterministic cross/Euclidean boolean erosion for occlusion `rim_preserve_px`."""
    if radius <= 0 or not mask.any():
        return np.asarray(mask, dtype=bool).copy()
    m = np.asarray(mask, dtype=bool)
    h, w = m.shape
    padded = np.pad(m, radius, mode="constant", constant_values=False)
    out = np.ones((h, w), dtype=bool)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if (dx * dx + dy * dy) > radius * radius:
                continue
            out &= padded[radius + dy : radius + dy + h, radius + dx : radius + dx + w]
    return out


def _render_cast_shadow_frames(
    ld: Dict[str, Any],
    src_canvas_buffers: Dict[str, List[np.ndarray]],
    width: int,
    height: int,
    n_frames: int,
    *,
    bdir: Optional[Path] = None,
) -> List[np.ndarray]:
    """Project source layer silhouettes onto a receiver surface as deterministic per-frame shadows."""
    src_ids = [str(s) for s in (ld.get("source_layers") or [])]
    color = parse_rgba(ld.get("color", [18, 28, 36, 140]), label=f"{ld['id']}.color")
    off_raw = ld.get("shadow_offset") or [0.0, 0.0]
    ox, oy = float(off_raw[0]), float(off_raw[1])
    scale_y = float(ld.get("shadow_scale_y", 1.0))
    skew_x = float(ld.get("shadow_skew_x", 0.0))

    # Stable rest-pose vertical anchor (Frame-0 union bottom unless explicitly declared)
    if ld.get("shadow_anchor_y") is not None:
        anchor_y = float(ld["shadow_anchor_y"])
    else:
        u0 = np.zeros((height, width), dtype=bool)
        for sid in src_ids:
            u0 |= src_canvas_buffers[sid][0][..., 3] > 0
        ys0, _ = np.nonzero(u0)
        anchor_y = float(ys0.max()) if len(ys0) else float(height - 1)

    recv_mask: Optional[np.ndarray] = None
    if ld.get("receiver_mask") is not None:
        recv_mask = build_mask_from_spec(ld["receiver_mask"], width, height, base_dir=bdir)

    yy, xx = np.mgrid[0:height, 0:width]
    ys_f = anchor_y + (yy.astype(np.float64) - oy - anchor_y) / max(1e-6, scale_y)
    xs_f = xx.astype(np.float64) - ox - skew_x * (ys_f - anchor_y)
    xs_i = np.rint(xs_f).astype(np.int64)
    ys_i = np.rint(ys_f).astype(np.int64)
    in_bounds = (xs_i >= 0) & (xs_i < width) & (ys_i >= 0) & (ys_i < height)
    xs_c = np.clip(xs_i, 0, width - 1)
    ys_c = np.clip(ys_i, 0, height - 1)

    out_frames: List[np.ndarray] = []
    for fi in range(n_frames):
        src_union = np.zeros((height, width), dtype=bool)
        for sid in src_ids:
            buf_list = src_canvas_buffers[sid]
            buf = buf_list[fi % len(buf_list)]
            src_union |= buf[..., 3] > 0
        hit = in_bounds & src_union[ys_c, xs_c]
        frame = np.zeros((height, width, 4), dtype=np.uint8)
        if hit.any():
            frame[hit] = color
        if recv_mask is not None:
            frame = apply_mask_to_rgba(frame, recv_mask)
        out_frames.append(frame)
    return out_frames


def _render_planar_reflection_frames(
    ld: Dict[str, Any],
    src_canvas_buffers: Dict[str, List[np.ndarray]],
    width: int,
    height: int,
    n_frames: int,
    *,
    fields_by_id: Dict[str, Dict[str, Any]],
    frame_durations_ms: Sequence[int],
    scene_loop: bool,
    bdir: Optional[Path] = None,
) -> List[np.ndarray]:
    """Generate source-linked vertical planar reflection with optional field/harmonic water ripple."""
    src_ids = [str(s) for s in (ld.get("source_layers") or [])]
    if ld.get("mirror_y") is not None:
        mirror_y = float(ld["mirror_y"])
    elif ld.get("mask") is not None:
        m0 = build_mask_from_spec(ld["mask"], width, height, base_dir=bdir) > 0
        ys0, _ = np.nonzero(m0)
        mirror_y = float(ys0.min()) if len(ys0) else float(height) * 0.5
    else:
        mirror_y = float(height) * 0.5

    ripple_amp = float(ld.get("ripple_amp_px", 0.0))
    ripple_wl = float(ld.get("ripple_wavelength_px", 16.0))
    ripple_cyc = int(ld.get("ripple_cycles_per_loop", 1))
    ripple_fid = ld.get("ripple_field_id")
    ripple_fld = fields_by_id.get(str(ripple_fid)) if ripple_fid is not None else None

    tint_strength = float(ld.get("tint_strength", 0.0))
    tint_rgb = parse_rgba(ld["tint_color"], label=f"{ld['id']}.tint_color")[:3] if ld.get("tint_color") is not None else None

    t_loop_s = sum(float(d) for d in frame_durations_ms) / 1000.0
    t_frames: List[float] = []
    t_acc = 0.0
    for d in frame_durations_ms:
        t_frames.append(t_acc)
        t_acc += float(d) / 1000.0

    yy_dst = np.arange(height, dtype=np.float64)
    y_src_i = np.rint(2.0 * mirror_y - yy_dst).astype(np.int64)
    y_valid = (y_src_i >= 0) & (y_src_i < height)
    xx_row = np.arange(width, dtype=np.int64)

    out_frames: List[np.ndarray] = []
    for fi in range(n_frames):
        if len(src_ids) == 1:
            blist = src_canvas_buffers[src_ids[0]]
            src_plate = blist[fi % len(blist)]
        else:
            stack = [
                CompositeLayerInput(
                    id=sid,
                    rgba=src_canvas_buffers[sid][fi % len(src_canvas_buffers[sid])],
                    z=si,
                    blend_mode="normal",
                    opacity=255,
                    visible=True,
                )
                for si, sid in enumerate(src_ids)
            ]
            src_plate = composite_rgba_stack(width, height, stack)

        frame = np.zeros((height, width, 4), dtype=np.uint8)
        u_t = float(fi) / float(max(1, n_frames))
        for yd in range(height):
            if not y_valid[yd]:
                continue
            ys = int(y_src_i[yd])
            if ripple_amp > 0.0:
                if ripple_fld is not None:
                    fval = sample_field_at(
                        [ripple_fld],
                        t_frames[fi],
                        x=float(width) * 0.5,
                        y=float(yd),
                        t_loop=t_loop_s if scene_loop else None,
                        axis=None,
                    )
                    dx = _r_half_away(ripple_amp * fval)
                else:
                    dx = _r_half_away(
                        ripple_amp * math.sin(2.0 * math.pi * (float(yd) / max(1.0, ripple_wl) - float(ripple_cyc) * u_t))
                    )
            else:
                dx = 0
            xs_src = np.clip(xx_row - dx, 0, width - 1)
            frame[yd] = src_plate[ys, xs_src]

        if tint_rgb is not None and tint_strength > 0.0:
            op_m = frame[..., 3] > 0
            if op_m.any():
                rgb_f = frame[..., :3].astype(np.float64)
                tr, tg, tb = float(tint_rgb[0]), float(tint_rgb[1]), float(tint_rgb[2])
                tvec = np.array([tr, tg, tb], dtype=np.float64)
                blended = np.clip(np.rint(rgb_f * (1.0 - tint_strength) + tvec * tint_strength), 0, 255).astype(np.uint8)
                frame[..., :3] = np.where(op_m[..., None], blended, 0)
        out_frames.append(frame)
    return out_frames


def _apply_occlusion_subtraction(
    frames_local: Sequence[np.ndarray],
    *,
    occluder_ids: Sequence[str],
    src_canvas_buffers: Dict[str, List[np.ndarray]],
    layer_offset: Tuple[int, int],
    rim_preserve_px: int = 0,
) -> List[np.ndarray]:
    """Subtract union opaque silhouette of declared occluders from layer frames upstream of compositing."""
    ox, oy = int(layer_offset[0]), int(layer_offset[1])
    out: List[np.ndarray] = []
    for fi, fl in enumerate(frames_local):
        arr = fl.copy()
        lh, lw = arr.shape[:2]
        occ_canvas: Optional[np.ndarray] = None
        for oid in occluder_ids:
            olist = src_canvas_buffers[oid]
            obuf = olist[fi % len(olist)]
            om = obuf[..., 3] > 0
            occ_canvas = om.copy() if occ_canvas is None else (occ_canvas | om)
        if occ_canvas is not None and occ_canvas.any():
            if rim_preserve_px > 0:
                occ_canvas = _erode_bool_mask_cross(occ_canvas, rim_preserve_px)
            ch_c, cw_c = occ_canvas.shape[:2]
            sx0, sy0 = max(0, ox), max(0, oy)
            dx0, dy0 = max(0, -ox), max(0, -oy)
            cw = min(cw_c - sx0, lw - dx0)
            ch = min(ch_c - sy0, lh - dy0)
            if cw > 0 and ch > 0:
                occ_loc = np.zeros((lh, lw), dtype=bool)
                occ_loc[dy0 : dy0 + ch, dx0 : dx0 + cw] = occ_canvas[sy0 : sy0 + ch, sx0 : sx0 + cw]
                arr[occ_loc] = (0, 0, 0, 0)
        out.append(arr)
    return out


def load_scene_spec(path: str | Path) -> Tuple[Dict[str, Any], Path]:
    """Load and validate a `pixelsmith-scene/1` JSON file with size & containment checks."""
    p = Path(path).resolve()
    validate_file_size(p.stat().st_size, label=p.name)
    raw = json.loads(p.read_text(encoding="utf-8"))
    spec = validate_scene_spec(raw, base_dir=p.parent)
    return spec, p.parent


def _load_rgba_image(path: Path, target_w: int, target_h: int, resize_mode: str = "none") -> np.ndarray:
    validate_file_size(path.stat().st_size, label=path.name)
    with Image.open(path) as img:
        w, h = img.size
        validate_canvas_bounds(w, h, label=path.name)
        rgba_img = img.convert("RGBA")
        if (w, h) != (target_w, target_h) and resize_mode == "nearest":
            rgba_img = rgba_img.resize((target_w, target_h), Image.Resampling.NEAREST)
        return np.asarray(rgba_img, dtype=np.uint8).copy()


def _load_pgrid_rgba(path: Path) -> Tuple[np.ndarray, np.ndarray]:
    validate_file_size(path.stat().st_size, label=path.name)
    g = Grid.from_text(path.read_text(encoding="utf-8"))
    validate_canvas_bounds(g.width, g.height, label=path.name)
    rgba = np.asarray(g.to_image(1).convert("RGBA"), dtype=np.uint8).copy()
    return rgba, g.data.copy()


def _render_gradient_frame(ld: Dict[str, Any], width: int, height: int) -> np.ndarray:
    stops_raw = ld.get("stops")
    if not isinstance(stops_raw, list) or len(stops_raw) < 2:
        c0 = parse_rgba(ld.get("color", "#1a2840"), label=f"{ld['id']}.color")
        stops = [(0.0, c0), (1.0, (c0[0] // 2, c0[1] // 2, c0[2] // 2, c0[3]))]
    else:
        stops = []
        for idx, st in enumerate(stops_raw):
            if isinstance(st, dict):
                pos = float(st.get("pos", idx / max(1, len(stops_raw) - 1)))
                col = parse_rgba(st["color"], label=f"{ld['id']}.stops[{idx}].color")
            else:
                pos = idx / max(1, len(stops_raw) - 1)
                col = parse_rgba(st, label=f"{ld['id']}.stops[{idx}]")
            stops.append((max(0.0, min(1.0, pos)), col))
        stops.sort(key=lambda it: it[0])

    direction = str(ld.get("direction", "vertical"))
    yy, xx = np.mgrid[0:height, 0:width]
    if direction == "horizontal":
        t = xx.astype(np.float64) / float(max(1, width - 1))
    elif direction == "radial":
        cx, cy = (width - 1) * 0.5, (height - 1) * 0.5
        rmax = max(1e-6, math.hypot(cx, cy))
        t = np.clip(np.hypot(xx - cx, yy - cy) / rmax, 0.0, 1.0)
    else:  # vertical
        t = yy.astype(np.float64) / float(max(1, height - 1))

    out = np.zeros((height, width, 4), dtype=np.float64)
    pos_arr = [p for p, _ in stops]
    col_arr = [np.array(c, dtype=np.float64) for _, c in stops]
    out[...] = col_arr[-1]
    for i in range(len(stops) - 1):
        p0, p1 = pos_arr[i], pos_arr[i + 1]
        if p1 <= p0:
            continue
        seg = (t >= p0) & (t <= p1) if i < len(stops) - 2 else (t >= p0)
        frac = np.clip((t - p0) / (p1 - p0), 0.0, 1.0)
        interp = col_arr[i][None, None, :] + (col_arr[i + 1] - col_arr[i])[None, None, :] * frac[..., None]
        out = np.where(seg[..., None], interp, out)
    out = np.where((t < pos_arr[0])[..., None], col_arr[0][None, None, :], out)
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def _render_fog_base(ld: Dict[str, Any], width: int, height: int) -> np.ndarray:
    """Deterministic horizontally tileable pixel-art mist/fog band with soft alpha."""
    r, g, b, a_max = parse_rgba(ld.get("color", [205, 228, 222, 128]), label=f"{ld['id']}.color")
    band_y = float(ld.get("band_y", height * 0.55))
    band_h = max(4.0, float(ld.get("band_height", height * 0.35)))
    density = max(0.0, min(1.0, float(ld.get("density", 0.85))))
    seed = int(ld.get("seed", 17))
    wisp_scale = max(1, int(ld.get("wisp_scale", 2)))

    yy, xx = np.mgrid[0:height, 0:width]
    period_x = float(ld["period_x_px"]) if ld.get("period_x_px") is not None else float(max(1, width))
    theta_x = 2.0 * math.pi * (xx.astype(np.float64) / max(1e-6, period_x))
    p1 = (seed * 0.73) % (2.0 * math.pi)
    p2 = (seed * 1.91 + 0.8) % (2.0 * math.pi)
    p3 = (seed * 3.17 + 1.4) % (2.0 * math.pi)

    y_norm = (yy.astype(np.float64) - band_y) / band_h
    in_band = np.clip(1.0 - np.abs(y_norm - 0.5) * 2.0, 0.0, 1.0)
    vert_env = in_band * in_band * (3.0 - 2.0 * in_band)

    w1 = 0.5 + 0.5 * np.sin(wisp_scale * theta_x + 0.14 * yy + p1)
    w2 = 0.5 + 0.5 * np.sin((wisp_scale * 2) * theta_x - 0.23 * yy + p2)
    w3 = 0.5 + 0.5 * np.cos((wisp_scale * 3) * theta_x + 0.31 * yy + p3)
    wisp = 0.52 * w1 + 0.30 * w2 + 0.18 * w3

    alpha = np.clip(np.rint(a_max * density * vert_env * (0.35 + 0.65 * wisp)), 0, 255).astype(np.uint8)
    out = np.zeros((height, width, 4), dtype=np.uint8)
    out[..., 0] = r
    out[..., 1] = g
    out[..., 2] = b
    out[..., 3] = alpha
    return out


def _render_sunlight_base(ld: Dict[str, Any], width: int, height: int) -> np.ndarray:
    """Deterministic volumetric diagonal sunlight shafts with smooth alpha falloff."""
    r, g, b, a_max = parse_rgba(ld.get("color", [255, 240, 185, 110]), label=f"{ld['id']}.color")
    shafts = ld.get("shafts")
    if not isinstance(shafts, list) or not shafts:
        shafts = [
            {
                "x_top": width * 0.25,
                "width_top": max(6.0, width * 0.12),
                "x_bottom": width * 0.45,
                "width_bottom": max(12.0, width * 0.24),
                "top_alpha": 255,
                "bottom_alpha": 45,
                "edge_softness": 0.35,
            },
            {
                "x_top": width * 0.58,
                "width_top": max(6.0, width * 0.10),
                "x_bottom": width * 0.80,
                "width_bottom": max(12.0, width * 0.22),
                "top_alpha": 220,
                "bottom_alpha": 35,
                "edge_softness": 0.35,
            },
        ]
    acc = np.zeros((height, width), dtype=np.float64)
    for sh in shafts:
        m = shaft_mask(
            width,
            height,
            float(sh.get("x_top", width * 0.3)),
            float(sh.get("width_top", max(6.0, width * 0.12))),
            float(sh.get("x_bottom", width * 0.5)),
            float(sh.get("width_bottom", max(10.0, width * 0.22))),
            y_top=float(sh.get("y_top", 0.0)),
            y_bottom=float(sh["y_bottom"]) if sh.get("y_bottom") is not None else None,
            top_alpha=int(sh.get("top_alpha", 255)),
            bottom_alpha=int(sh.get("bottom_alpha", 40)),
            edge_softness=float(sh.get("edge_softness", 0.3)),
        )
        acc = np.maximum(acc, m.astype(np.float64) / 255.0)

    out = np.zeros((height, width, 4), dtype=np.uint8)
    out[..., 0] = r
    out[..., 1] = g
    out[..., 2] = b
    out[..., 3] = np.clip(np.rint(acc * a_max), 0, 255).astype(np.uint8)
    return out


def _render_particles_frames(ld: Dict[str, Any], width: int, height: int, n_frames: int) -> List[np.ndarray]:
    """Bounded (<=256) deterministic closed-loop integer particle stamps (dust, fireflies, spores)."""
    count = min(MAX_SCENE_PARTICLES, max(1, int(ld.get("count", 24))))
    seed = int(ld.get("seed", 42))
    r, g, b, a_base = parse_rgba(ld.get("color", [255, 248, 200, 200]), label=f"{ld['id']}.color")
    size_px = max(1, min(4, int(ld.get("size_px", 1))))
    drift_x = int(ld.get("drift_x", 0))
    drift_y = int(ld.get("drift_y", -height if n_frames > 1 else 0))
    twinkle = max(0, int(ld.get("twinkle_cycles", 1)))

    rng = np.random.default_rng(seed)
    x0 = rng.integers(0, max(1, width), size=count)
    y0 = rng.integers(0, max(1, height), size=count)
    phases = rng.uniform(0.0, 2.0 * math.pi, size=count)
    wobble_amp = rng.integers(0, 3, size=count)
    vx = np.where(drift_x != 0, drift_x, 0)
    vy = np.where(drift_y != 0, drift_y, 0)

    frames: List[np.ndarray] = []
    for fi in range(n_frames):
        u = float(fi) / float(max(1, n_frames))
        arr = np.zeros((height, width, 4), dtype=np.uint8)
        for pi in range(count):
            wx = int(round(float(wobble_amp[pi]) * math.sin(2.0 * math.pi * u + float(phases[pi]))))
            px = int((int(x0[pi]) + int(round(u * int(vx))) + wx) % width)
            py = int((int(y0[pi]) + int(round(u * int(vy)))) % height)
            if twinkle > 0 and n_frames > 1:
                tw = 0.45 + 0.55 * (0.5 + 0.5 * math.sin(2.0 * math.pi * twinkle * u + float(phases[pi])))
            else:
                tw = 1.0
            pa = int(max(1, min(255, round(a_base * tw))))
            for dy in range(size_px):
                for dx in range(size_px):
                    ty = (py + dy) % height
                    tx = (px + dx) % width
                    if pa > int(arr[ty, tx, 3]):
                        arr[ty, tx] = (r, g, b, pa)
        frames.append(arr)
    return frames


def _canon_float(v: float, ndigits: int = 12) -> float:
    """Round float canonically BEFORE collapsing `-0.0` to `+0.0` for deterministic cache hashing."""
    r = round(float(v), ndigits)
    return 0.0 if r == 0.0 else r


def _alpha_bounds(arr: np.ndarray) -> Optional[Tuple[int, int, int, int]]:
    """Return `(x0, x1, y0, y1)` opaque bounds of RGBA array, or `None` if fully empty."""
    ys, xs = np.nonzero(arr[..., 3] > 0)
    if not len(ys):
        return None
    return (int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max()))


def _array_digest_u8(arr: np.ndarray) -> str:
    """Canonical 16-byte blake2b digest matching `qa._array_digest`."""
    c = np.ascontiguousarray(arr)
    return blake2b(f"{c.shape}:{c.dtype}:".encode("ascii") + c.tobytes(), digest_size=16).hexdigest()


def _expand_bool_mask_to_canvas(
    local_mask: np.ndarray,
    width: int,
    height: int,
    offset: Tuple[int, int],
) -> np.ndarray:
    """Place a layer-local `(lh, lw)` bool mask onto `(height, width)` matching `_expand_to_canvas_rgba`."""
    m = np.asarray(local_mask, dtype=bool)
    ox, oy = int(offset[0]), int(offset[1])
    if ox == 0 and oy == 0 and m.shape == (height, width):
        return m.copy()
    out = np.zeros((height, width), dtype=bool)
    sh, sw = m.shape[:2]
    sx0, sy0 = max(0, -ox), max(0, -oy)
    dx0, dy0 = max(0, ox), max(0, oy)
    cw = min(sw - sx0, width - dx0)
    ch = min(sh - sy0, height - dy0)
    if cw > 0 and ch > 0:
        out[dy0 : dy0 + ch, dx0 : dx0 + cw] = m[sy0 : sy0 + ch, sx0 : sx0 + cw]
    return out


def _canon_op_cfg(d: Any) -> Any:
    if isinstance(d, bool) or d is None or isinstance(d, (int, str)):
        return d
    if isinstance(d, float):
        return _canon_float(d, 12)
    if isinstance(d, (list, tuple)):
        return [_canon_op_cfg(x) for x in d]
    if isinstance(d, dict):
        return {str(k): _canon_op_cfg(v) for k, v in sorted(d.items(), key=lambda kv: str(kv[0]))}
    return str(d)


def _compute_field_wave_sway_shifts(
    nop: Dict[str, Any],
    *,
    fld: Dict[str, Any],
    h: int,
    w: int,
    n_frames: int,
    raw_frame0: np.ndarray,
    frame_durations_ms: Sequence[int],
    scene_loop: bool,
    layer_offset: Tuple[int, int],
    bbox_normalize: bool,
    ref_bounds_n: Sequence[Optional[Tuple[int, int, int, int]]],
    label: str = "wave_sway",
) -> List[List[int]]:
    """Compute deterministic per-frame integer scanline shifts for field-driven `wave_sway`."""
    axis = str(nop.get("axis", "x"))
    anchor_edge = str(nop.get("anchor_edge", "bottom"))
    lock_n = max(1, int(nop.get("anchor_lock_lines", 2)))
    amp = float(nop.get("amplitude_px", 2.0))
    smode = str(nop.get("sampling_mode", "entity_centroid"))
    hyst = float(nop.get("hysteresis_px", 0.0))
    max_d = nop.get("max_disp_px")
    n_lines = h if axis == "x" else w

    ax, ay = _compute_node_scene_anchor(raw_frame0, layer_offset)
    ox, oy = float(layer_offset[0]), float(layer_offset[1])

    # Precompute anchor envelope per (fi, line_idx)
    def _env_for_line(fi: int, idx: int) -> float:
        if bbox_normalize:
            rb = ref_bounds_n[fi] if fi < len(ref_bounds_n) else None
            if rb is None:
                return 0.0
            x0, x1, y0, y1 = rb
            if axis == "x":
                if idx < y0 or idx > y1:
                    return 0.0
                span = float(max(1, (y1 - y0 + 1) - lock_n))
                if anchor_edge == "bottom":
                    return max(0.0, float((y1 - lock_n + 1) - idx) / span)
                return max(0.0, float(idx - (y0 + lock_n - 1)) / span)
            if idx < x0 or idx > x1:
                return 0.0
            span = float(max(1, (x1 - x0 + 1) - lock_n))
            if anchor_edge == "right":
                return max(0.0, float((x1 - lock_n + 1) - idx) / span)
            return max(0.0, float(idx - (x0 + lock_n - 1)) / span)
        if axis == "x":
            if anchor_edge == "bottom":
                return max(0.0, float((h - lock_n) - idx) / float(max(1, h - lock_n)))
            return max(0.0, float(idx - (lock_n - 1)) / float(max(1, h - lock_n)))
        if anchor_edge == "right":
            return max(0.0, float((w - lock_n) - idx) / float(max(1, w - lock_n)))
        return max(0.0, float(idx - (lock_n - 1)) / float(max(1, w - lock_n)))

    shifts_by_frame: List[List[int]] = [[0] * n_lines for _ in range(n_frames)]
    if smode == "entity_centroid":
        drv = _eval_field_driver_series(
            nop,
            fld,
            x=ax,
            y=ay,
            frame_durations_ms=frame_durations_ms,
            scene_loop=scene_loop,
            label=label,
        )
        for idx in range(n_lines):
            raw_line = []
            any_nz = False
            for fi in range(n_frames):
                u_l = _env_for_line(fi, idx)
                v = amp * u_l * drv[fi]
                if max_d is not None:
                    md = abs(float(max_d))
                    v = max(-md, min(md, v))
                if abs(v) > 1e-12:
                    any_nz = True
                raw_line.append(v)
            if not any_nz:
                continue
            q_line = _quantize_series_deterministic(raw_line, step=1.0, hyst=hyst, is_loop=scene_loop)
            for fi in range(n_frames):
                shifts_by_frame[fi][idx] = _r_half_away(q_line[fi])
        return shifts_by_frame

    # local_scanline mode: evaluate spatial field per active scanline in scene coordinates
    t_loop_s = sum(float(d) for d in frame_durations_ms) / 1000.0
    t_frames: List[float] = []
    t_acc = 0.0
    for d in frame_durations_ms:
        t_frames.append(t_acc)
        t_acc += float(d) / 1000.0
    gain = float(nop.get("field_gain", 1.0))

    for idx in range(n_lines):
        envs = [_env_for_line(fi, idx) for fi in range(n_frames)]
        if not any(e > 0.0 for e in envs):
            continue
        sx = ax if axis == "x" else (float(idx) + ox)
        sy = (float(idx) + oy) if axis == "x" else ay
        raw_line = []
        for fi in range(n_frames):
            f_val = sample_field_at([fld], t_frames[fi], x=sx, y=sy, t_loop=t_loop_s if scene_loop else None, axis=None)
            v = amp * envs[fi] * gain * f_val
            if max_d is not None:
                md = abs(float(max_d))
                v = max(-md, min(md, v))
            raw_line.append(v)
        q_line = _quantize_series_deterministic(raw_line, step=1.0, hyst=hyst, is_loop=scene_loop)
        for fi in range(n_frames):
            shifts_by_frame[fi][idx] = _r_half_away(q_line[fi])
    return shifts_by_frame


def _warp_bool_mask_wave_sway(
    mask_local: np.ndarray,
    *,
    nop: Dict[str, Any],
    frame_idx: int,
    n_frames: int,
    bbox_norm_default: bool,
    ref_bounds: Optional[Tuple[int, int, int, int]],
    scanline_shifts: Optional[Sequence[int]] = None,
) -> np.ndarray:
    """Warp a `(lh, lw)` boolean mask through `wave_sway` with explicit empty-artwork guard."""
    bbox_norm = bool(nop.get("bbox_normalize", bbox_norm_default))
    if bbox_norm and ref_bounds is None and scanline_shifts is None:
        return np.zeros_like(mask_local, dtype=bool)
    if not mask_local.any():
        return np.zeros_like(mask_local, dtype=bool)
    lh, lw = mask_local.shape[:2]
    ind = np.zeros((lh, lw, 4), dtype=np.uint8)
    ind[mask_local, 3] = 255
    warped = _apply_wave_sway_rgba(
        ind,
        frame_idx=frame_idx,
        n_frames=n_frames,
        axis=str(nop.get("axis", "x")),
        anchor_edge=str(nop.get("anchor_edge", "bottom")),
        anchor_lock_lines=int(nop.get("anchor_lock_lines", 2)),
        amplitude_px=float(nop.get("amplitude_px", 2.0)),
        wavelength_px=float(nop.get("wavelength_px", 24.0)),
        cycles_per_loop=max(1, int(nop.get("cycles_per_loop", 1))),
        phase_rad=float(nop.get("phase_rad", 0.0)),
        bbox_normalize=bbox_norm,
        ref_bounds=ref_bounds,
        scanline_shifts=scanline_shifts,
    )
    return warped[..., 3] > 0


def _warp_bool_mask_rigid(
    mask_local: np.ndarray,
    M: _Rigid2D,
    lw: int,
    lh: int,
) -> np.ndarray:
    """Warp a `(lh, lw)` boolean mask through exact single-pass `_rasterize_rigid_2d`."""
    if not mask_local.any():
        return np.zeros((lh, lw), dtype=bool)
    ind = np.zeros((lh, lw, 4), dtype=np.uint8)
    ind[mask_local, 3] = 255
    return _rasterize_rigid_2d(ind, M, lw, lh)[..., 3] > 0


def _warp_local_mask_through_detail_chain(
    mask_local_0: np.ndarray,
    *,
    warp_ctx: Dict[str, Any],
    fi: int,
    canvas_w: int,
    canvas_h: int,
) -> np.ndarray:
    """Warp a layer-local `(lh, lw)` boolean mask through exact Frame-`fi` non-rigid + rigid chain, then expand to canvas."""
    lw, lh = warp_ctx["local_size"]
    ox, oy = warp_ctx["owner_offset"]
    cur = np.asarray(mask_local_0, dtype=bool).copy()
    n_frames = int(warp_ctx["n_frames"])
    non_rigid_ops = warp_ctx["non_rigid_ops"]
    ref_bounds_list = warp_ctx["wave_sway_ref_bounds"]
    scanline_shifts_list = warp_ctx.get("wave_sway_scanline_shifts") or []
    sway_idx = 0
    for nop in non_rigid_ops:
        if nop["kind"] == "wave_sway":
            rb_per_f = ref_bounds_list[sway_idx] if sway_idx < len(ref_bounds_list) else []
            rb_fi = rb_per_f[fi] if fi < len(rb_per_f) else None
            sh_per_f = scanline_shifts_list[sway_idx] if sway_idx < len(scanline_shifts_list) else None
            sh_fi = sh_per_f[fi] if (sh_per_f is not None and fi < len(sh_per_f)) else None
            cur = _warp_bool_mask_wave_sway(
                cur,
                nop=nop,
                frame_idx=fi,
                n_frames=n_frames,
                bbox_norm_default=bool(warp_ctx.get("is_detail", True)),
                ref_bounds=rb_fi,
                scanline_shifts=sh_fi,
            )
            sway_idx += 1

    m_tot = warp_ctx["node_m_total"][fi]
    warped_local = _warp_bool_mask_rigid(cur, m_tot, lw, lh)
    return _expand_bool_mask_to_canvas(warped_local, canvas_w, canvas_h, (ox, oy))


def _warp_mask_through_detail_chain(
    mask_canvas_0: np.ndarray,
    *,
    warp_ctx: Dict[str, Any],
    fi: int,
    canvas_w: int,
    canvas_h: int,
) -> np.ndarray:
    """Warp a canvas-space boolean mask through a detail's exact Frame-`fi` non-rigid + ancestor-rigid chain."""
    lw, lh = warp_ctx["local_size"]
    ox, oy = warp_ctx["owner_offset"]
    m0 = np.asarray(mask_canvas_0, dtype=bool)
    cur = np.zeros((lh, lw), dtype=bool)
    sx0, sy0 = max(0, ox), max(0, oy)
    dx0, dy0 = max(0, -ox), max(0, -oy)
    cw = min(canvas_w - sx0, lw - dx0)
    ch = min(canvas_h - sy0, lh - dy0)
    if cw > 0 and ch > 0:
        cur[dy0 : dy0 + ch, dx0 : dx0 + cw] = m0[sy0 : sy0 + ch, sx0 : sx0 + cw]
    return _warp_local_mask_through_detail_chain(
        cur,
        warp_ctx=warp_ctx,
        fi=fi,
        canvas_w=canvas_w,
        canvas_h=canvas_h,
    )


def _apply_wave_sway_rgba(
    arr: np.ndarray,
    *,
    frame_idx: int,
    n_frames: int,
    axis: str = "x",
    anchor_edge: str = "bottom",
    anchor_lock_lines: int = 2,
    amplitude_px: float = 2.0,
    wavelength_px: float = 24.0,
    cycles_per_loop: int = 1,
    phase_rad: float = 0.0,
    bbox_normalize: bool = False,
    ref_bounds: Optional[Tuple[int, int, int, int]] = None,
    scanline_shifts: Optional[Sequence[int]] = None,
) -> np.ndarray:
    """Harmonic or field-driven scanline sway on an `(H, W, 4)` RGBA layer/detail."""
    h, w = arr.shape[:2]
    out = np.zeros_like(arr)
    if scanline_shifts is not None:
        if axis == "x":
            for y in range(h):
                sh = int(scanline_shifts[y])
                if sh == 0:
                    out[y] = arr[y]
                elif sh > 0 and sh < w:
                    out[y, sh:] = arr[y, : w - sh]
                elif sh < 0 and (-sh) < w:
                    out[y, : w + sh] = arr[y, -sh:]
        else:
            for x in range(w):
                sh = int(scanline_shifts[x])
                if sh == 0:
                    out[:, x] = arr[:, x]
                elif sh > 0 and sh < h:
                    out[sh:, x] = arr[: h - sh, x]
                elif sh < 0 and (-sh) < h:
                    out[: h + sh, x] = arr[-sh:, x]
        return out
    u_t = float(frame_idx) / float(max(1, n_frames))
    lock_n = max(1, int(anchor_lock_lines))

    if bbox_normalize:
        if ref_bounds is not None:
            x0, x1, y0, y1 = ref_bounds
        else:
            ys, xs = np.nonzero(arr[..., 3] > 0)
            if not len(ys):
                return out
            x0, x1 = int(xs.min()), int(xs.max())
            y0, y1 = int(ys.min()), int(ys.max())
        if axis == "x":
            span = float(max(1, (y1 - y0 + 1) - lock_n))
            for y in range(h):
                if y < y0 or y > y1:
                    continue
                if anchor_edge == "bottom":
                    u = max(0.0, float((y1 - lock_n + 1) - y) / span)
                else:
                    u = max(0.0, float(y - (y0 + lock_n - 1)) / span)
                local_pos = float(y - y0)
                sh = _r_half_away(
                    amplitude_px * u * math.sin(2.0 * math.pi * (local_pos / max(1.0, wavelength_px) - cycles_per_loop * u_t) + phase_rad)
                )
                if sh == 0:
                    out[y] = arr[y]
                elif sh > 0 and sh < w:
                    out[y, sh:] = arr[y, : w - sh]
                elif sh < 0 and (-sh) < w:
                    out[y, : w + sh] = arr[y, -sh:]
        else:
            span = float(max(1, (x1 - x0 + 1) - lock_n))
            for x in range(w):
                if x < x0 or x > x1:
                    continue
                if anchor_edge == "right":
                    u = max(0.0, float((x1 - lock_n + 1) - x) / span)
                else:
                    u = max(0.0, float(x - (x0 + lock_n - 1)) / span)
                local_pos = float(x - x0)
                sh = _r_half_away(
                    amplitude_px * u * math.sin(2.0 * math.pi * (local_pos / max(1.0, wavelength_px) - cycles_per_loop * u_t) + phase_rad)
                )
                if sh == 0:
                    out[:, x] = arr[:, x]
                elif sh > 0 and sh < h:
                    out[sh:, x] = arr[: h - sh, x]
                elif sh < 0 and (-sh) < h:
                    out[: h + sh, x] = arr[-sh:, x]
        return out

    if axis == "x":
        for y in range(h):
            if anchor_edge == "bottom":
                u = max(0.0, float((h - lock_n) - y) / float(max(1, h - lock_n)))
            else:
                u = max(0.0, float(y - (lock_n - 1)) / float(max(1, h - lock_n)))
            sh = int(round(amplitude_px * u * math.sin(2.0 * math.pi * (y / max(1.0, wavelength_px) - cycles_per_loop * u_t) + phase_rad)))
            if sh == 0:
                out[y] = arr[y]
            elif sh > 0 and sh < w:
                out[y, sh:] = arr[y, : w - sh]
            elif sh < 0 and (-sh) < w:
                out[y, : w + sh] = arr[y, -sh:]
    else:
        for x in range(w):
            if anchor_edge == "right":
                u = max(0.0, float((w - lock_n) - x) / float(max(1, w - lock_n)))
            else:
                u = max(0.0, float(x - (lock_n - 1)) / float(max(1, w - lock_n)))
            sh = int(round(amplitude_px * u * math.sin(2.0 * math.pi * (x / max(1.0, wavelength_px) - cycles_per_loop * u_t) + phase_rad)))
            if sh == 0:
                out[:, x] = arr[:, x]
            elif sh > 0 and sh < h:
                out[sh:, x] = arr[: h - sh, x]
            elif sh < 0 and (-sh) < h:
                out[: h + sh, x] = arr[-sh:, x]
    return out


# ---------------------------------------------------------------------------
# Sub-Layer Detail Extraction, Deterministic Backfill, Timing & Indexing
# ---------------------------------------------------------------------------


@dataclass
class _DetailNode:
    spec: Dict[str, Any]
    id: str
    parent_id: str
    z_sub: int
    decl_idx: int
    is_standalone: bool
    promote_to_layer: bool
    has_local_visual_effect: bool = False
    has_vacating_extracted_descendant: bool = False
    vacates_parent: bool = False
    is_stationary_passthrough: bool = False
    raw_rest_frames: List[np.ndarray] = field(default_factory=list)
    owned_masks: List[np.ndarray] = field(default_factory=list)


def _compute_claim_mask(
    d: Dict[str, Any],
    src_buf: np.ndarray,
    *,
    bdir: Optional[Path],
) -> np.ndarray:
    """Compute Contract C pixel claim mask on `src_buf`; transparent pixels are NEVER extracted."""
    lh, lw = src_buf.shape[:2]
    mask_bool: Optional[np.ndarray] = None
    if d.get("mask") is not None:
        mask_bool = build_mask_from_spec(d["mask"], lw, lh, base_dir=bdir) > 0

    pixels_bool: Optional[np.ndarray] = None
    if d.get("pixels") is not None:
        pixels_bool = np.zeros((lh, lw), dtype=bool)
        for px, py in d["pixels"]:
            ix, iy = int(px), int(py)
            if not (0 <= ix < lw and 0 <= iy < lh):
                raise SpecError(
                    f"coord-out-of-bounds: detail {d['id']!r} pixel ({ix}, {iy}) outside layer bounds {lw}x{lh}",
                    code="coord-out-of-bounds",
                )
            pixels_bool[iy, ix] = True

    if mask_bool is not None and pixels_bool is not None:
        spatial_bool = mask_bool | pixels_bool
    elif mask_bool is not None:
        spatial_bool = mask_bool
    elif pixels_bool is not None:
        spatial_bool = pixels_bool
    else:
        spatial_bool = np.ones((lh, lw), dtype=bool)

    if d.get("colors") is not None:
        tol = int(d.get("color_tolerance", 0))
        rgb = src_buf[..., :3].astype(np.int16)
        color_bool = np.zeros((lh, lw), dtype=bool)
        for col in d["colors"]:
            cr, cg, cb, _ = parse_rgba(col, label=f"{d['id']}.colors")
            diff = np.maximum(
                np.maximum(np.abs(rgb[..., 0] - cr), np.abs(rgb[..., 1] - cg)),
                np.abs(rgb[..., 2] - cb),
            )
            color_bool |= diff <= tol
    else:
        color_bool = np.ones((lh, lw), dtype=bool)

    return spatial_bool & color_bool & (src_buf[..., 3] > 0)


def _render_standalone_detail_frames(
    d: Dict[str, Any],
    lw: int,
    lh: int,
    raw_count: int,
    *,
    bdir: Optional[Path],
) -> List[np.ndarray]:
    """Render standalone `source` or `color` detail into `(lh, lw, 4)` clipped rest buffer(s) (Contract C)."""
    did = d["id"]
    if d.get("source") is not None:
        src_rel = str(d["source"])
        p = resolve_contained_file(bdir, src_rel, bdir, bdir, max_leading_up=0) if bdir is not None else Path(src_rel)
        if p.suffix.lower() == ".pgrid":
            loaded_list = [_load_pgrid_rgba(p)[0]]
        else:
            loaded_list = [_load_rgba_image(p, lw, lh, resize_mode="none")]
        out_frames: List[np.ndarray] = []
        off = d.get("offset")
        ox, oy = (int(off[0]), int(off[1])) if off is not None else (0, 0)
        for ri in range(raw_count):
            src_arr = loaded_list[ri % len(loaded_list)]
            sh, sw = src_arr.shape[:2]
            if off is None and (sw, sh) != (lw, lh):
                raise SpecError(
                    f"detail {did!r}: standalone source {p.name!r} is {sw}x{sh}, expected {lw}x{lh} (or specify 'offset')",
                    code="invalid-spec-field",
                )
            buf = np.zeros((lh, lw, 4), dtype=np.uint8)
            sx0, sy0 = max(0, -ox), max(0, -oy)
            dx0, dy0 = max(0, ox), max(0, oy)
            cw, ch = min(sw - sx0, lw - dx0), min(sh - sy0, lh - dy0)
            if cw > 0 and ch > 0:
                buf[dy0 : dy0 + ch, dx0 : dx0 + cw] = src_arr[sy0 : sy0 + ch, sx0 : sx0 + cw]

            # Optional clipping by mask / pixels / colors
            if d.get("mask") is not None or d.get("pixels") is not None:
                clip_u8 = (
                    build_mask_from_spec(d["mask"], lw, lh, base_dir=bdir).copy()
                    if d.get("mask") is not None
                    else np.zeros((lh, lw), dtype=np.uint8)
                )
                if d.get("pixels") is not None:
                    for px, py in d["pixels"]:
                        ix, iy = int(px), int(py)
                        if not (0 <= ix < lw and 0 <= iy < lh):
                            raise SpecError(
                                f"coord-out-of-bounds: detail {did!r} pixel ({ix}, {iy}) outside {lw}x{lh}",
                                code="coord-out-of-bounds",
                            )
                        clip_u8[iy, ix] = 255
                buf = apply_mask_to_rgba(buf, clip_u8)
            if d.get("colors") is not None:
                tol = int(d.get("color_tolerance", 0))
                rgb = buf[..., :3].astype(np.int16)
                c_keep = np.zeros((lh, lw), dtype=bool)
                for col in d["colors"]:
                    cr, cg, cb, _ = parse_rgba(col, label=f"{did}.colors")
                    diff = np.maximum(
                        np.maximum(np.abs(rgb[..., 0] - cr), np.abs(rgb[..., 1] - cg)),
                        np.abs(rgb[..., 2] - cb),
                    )
                    c_keep |= diff <= tol
                buf[~c_keep] = 0
            out_frames.append(buf)
        return out_frames

    # Standalone solid `color` fill
    rgba_c = parse_rgba(d["color"], label=f"{did}.color")
    clip_u8 = (
        build_mask_from_spec(d["mask"], lw, lh, base_dir=bdir).copy()
        if d.get("mask") is not None
        else np.zeros((lh, lw), dtype=np.uint8)
    )
    if d.get("pixels") is not None:
        for px, py in d["pixels"]:
            ix, iy = int(px), int(py)
            if not (0 <= ix < lw and 0 <= iy < lh):
                raise SpecError(
                    f"coord-out-of-bounds: detail {did!r} pixel ({ix}, {iy}) outside {lw}x{lh}",
                    code="coord-out-of-bounds",
                )
            clip_u8[iy, ix] = 255
    buf = np.zeros((lh, lw, 4), dtype=np.uint8)
    sel = clip_u8 > 0
    buf[sel] = rgba_c
    buf = apply_mask_to_rgba(buf, clip_u8)
    return [buf.copy() for _ in range(raw_count)]


def _compute_neighbor_backfill(
    vmask: np.ndarray,
    seed_buf: np.ndarray,
    *,
    max_passes: int = 16,
) -> np.ndarray:
    """Synchronous multi-pass 8-neighbor cardinal-first mode dilation backfill (Contract C)."""
    lh, lw = seed_buf.shape[:2]
    work = seed_buf.copy()
    remaining = vmask.copy()
    for _ in range(max_passes):
        ys, xs = np.nonzero(remaining)
        if not len(ys):
            break
        updates: List[Tuple[int, int, Tuple[int, int, int, int]]] = []
        for py, px in zip(ys.tolist(), xs.tolist()):
            counts: Dict[Tuple[int, int, int, int], int] = {}
            first_idx: Dict[Tuple[int, int, int, int], int] = {}
            for ni, (dx, dy) in enumerate(_NEIGHBORS_8):
                nx, ny = px + dx, py + dy
                if 0 <= nx < lw and 0 <= ny < lh:
                    if int(work[ny, nx, 3]) > 0:
                        col = (int(work[ny, nx, 0]), int(work[ny, nx, 1]), int(work[ny, nx, 2]), int(work[ny, nx, 3]))
                        counts[col] = counts.get(col, 0) + 1
                        if col not in first_idx:
                            first_idx[col] = ni
            if counts:
                best_col = min(counts.keys(), key=lambda c: (-counts[c], first_idx[c]))
                updates.append((py, px, best_col))
        if not updates:
            break
        for py, px, col in updates:
            work[py, px] = col
            remaining[py, px] = False
    return work[vmask]


def _compute_backfill(
    d: Dict[str, Any],
    vmask: np.ndarray,
    seed_buf: np.ndarray,
    *,
    bdir: Optional[Path],
) -> np.ndarray:
    """Compute deterministic backfill RGBA values at `vmask` coordinates."""
    mode = d.get("backfill")
    if mode is None:
        mode = "neighbor" if (bool(d.get("operators")) or bool(d.get("promote_to_layer"))) else "transparent"
    count = int(vmask.sum())
    if count == 0:
        return np.zeros((0, 4), dtype=np.uint8)
    if mode == "transparent":
        return np.zeros((count, 4), dtype=np.uint8)
    if mode == "solid":
        col = parse_rgba(d["backfill_color"], label=f"{d['id']}.backfill_color")
        out = np.empty((count, 4), dtype=np.uint8)
        out[...] = col
        return out
    if mode == "underpaint":
        lh, lw = seed_buf.shape[:2]
        src_rel = str(d["underpaint_source"])
        p = resolve_contained_file(bdir, src_rel, bdir, bdir, max_leading_up=0) if bdir is not None else Path(src_rel)
        up_arr = _load_pgrid_rgba(p)[0] if p.suffix.lower() == ".pgrid" else _load_rgba_image(p, lw, lh, resize_mode="none")
        if up_arr.shape[:2] != (lh, lw):
            raise SpecError(
                f"detail {d['id']!r}: underpaint_source {p.name!r} is {up_arr.shape[1]}x{up_arr.shape[0]}, expected {lw}x{lh}",
                code="invalid-spec-field",
            )
        return up_arr[vmask].copy()
    if mode == "neighbor":
        return _compute_neighbor_backfill(vmask, seed_buf, max_passes=16)
    raise SpecError(f"unsupported backfill mode {mode!r}", code="invalid-spec-field")


def _rgba_to_indexed_strict(
    rgba: np.ndarray,
    palette: Sequence[RGB],
    *,
    label: str,
) -> Tuple[np.ndarray, np.ndarray]:
    """Quantize RGBA frame to locked palette strictly preserving transparent slot `0` (`-1`) and rejecting `1..254` alpha."""
    arr = np.asarray(rgba, dtype=np.uint8)
    a = arr[..., 3]
    if bool(((a > 0) & (a < 255)).any()):
        raise SpecError(
            f"{label}: partial alpha (1..254) cannot be silently quantized in 'indexed' mode; use color_mode='rgba'",
            code="alpha-loss-in-indexed-mode",
        )
    idx = np.full(arr.shape[:2], -1, dtype=np.int16)
    opaque = a == 255
    if opaque.any():
        idx[opaque] = nearest_indices(arr[..., :3][opaque], palette)
    snapped_rgba = indexed_to_rgba(idx, palette)
    return snapped_rgba, idx


def _finalize_emitted_layer_timing(
    *,
    asset_kind: str,
    layer_id: str,
    emitted_opacity: int,
    final_frames_rgba: Sequence[np.ndarray],
    final_frames_indexed: Optional[Sequence[np.ndarray]],
    eff_cel_opacities: Optional[Sequence[int]],
    explicit_static_false: bool = False,
) -> Tuple[bool, List[np.ndarray], Optional[List[np.ndarray]], int, Optional[List[int]], Optional[str]]:
    """Return `(is_static, out_rgba, out_idx, out_opacity, out_cel_opacities, warning)` (Rev 4.1 Fix A Option B).

    Authoritative Option-B contract:
    - `is_static=True` ALWAYS collapses to `len(out_rgba) == 1` (`len(out_idx) == 1` if indexed) and `out_cel_opacities=None`.
    - `is_static=False` ALWAYS retains all `n_frames` buffers.
    """
    n = len(final_frames_rgba)
    if asset_kind == "static" or n <= 1:
        warn = (
            f"static-override-ignored-single-frame: layer {layer_id!r} declared static=false on a 1-frame static scene; exported as static=True."
            if explicit_static_false
            else None
        )
        if eff_cel_opacities is not None and len(eff_cel_opacities) >= 1:
            emitted_opacity = int(_mul_un8(np.int32(emitted_opacity), np.int32(eff_cel_opacities[0])))
        out_rgba = [final_frames_rgba[0]]
        out_idx = [final_frames_indexed[0]] if final_frames_indexed is not None else None
        return True, out_rgba, out_idx, int(emitted_opacity), None, warn

    if explicit_static_false:
        return (
            False,
            list(final_frames_rgba),
            list(final_frames_indexed) if final_frames_indexed is not None else None,
            int(emitted_opacity),
            list(eff_cel_opacities) if eff_cel_opacities is not None else None,
            None,
        )

    if eff_cel_opacities is not None and any(int(c) != 255 for c in eff_cel_opacities):
        return (
            False,
            list(final_frames_rgba),
            list(final_frames_indexed) if final_frames_indexed is not None else None,
            int(emitted_opacity),
            list(eff_cel_opacities),
            None,
        )

    f0 = final_frames_rgba[0]
    if all(np.array_equal(fk, f0) for fk in final_frames_rgba[1:]):
        out_idx = [final_frames_indexed[0]] if final_frames_indexed is not None else None
        return True, [f0], out_idx, int(emitted_opacity), None, None

    return (
        False,
        list(final_frames_rgba),
        list(final_frames_indexed) if final_frames_indexed is not None else None,
        int(emitted_opacity),
        list(eff_cel_opacities) if eff_cel_opacities is not None else None,
        None,
    )


def _apply_dither_cfg_to_frames(
    frames: Sequence[np.ndarray],
    dither_cfg: Dict[str, Any],
    uv_shifts: Sequence[Tuple[int, int]],
    *,
    layer_offset: Tuple[int, int] = (0, 0),
) -> List[np.ndarray]:
    from .dither import apply_ordered_dither_rgba

    matrix_size = int(dither_cfg.get("matrix", 4))
    levels = int(dither_cfg.get("levels", 4))
    strength = float(dither_cfg.get("strength", 1.0))
    dither_alpha = bool(dither_cfg.get("dither_alpha", False))
    space, plane_off, legacy_local_screen = resolve_dither_anchor(dither_cfg, label="dither")
    pal_d = _resolve_scene_palette(dither_cfg.get("palette"))
    return [
        apply_ordered_dither_rgba(
            fa,
            matrix_size=matrix_size,
            levels=levels,
            strength=strength,
            palette=pal_d,
            dither_alpha=dither_alpha,
            uv_offset=compute_dither_uv_offset(
                space,
                object_shift=uv_shifts[fi],
                layer_offset=layer_offset,
                plane_offset=plane_off,
                legacy_local_screen=legacy_local_screen,
            ),
        )
        for fi, fa in enumerate(frames)
    ]


def _run_node_rest_and_rigid(
    *,
    raw_frames_n: List[np.ndarray],
    ops: Sequence[Dict[str, Any]],
    dither_cfg: Optional[Dict[str, Any]],
    is_detail: bool,
    synchronized: bool = False,
    explicit_pixels: Optional[Sequence[Tuple[int, int]]] = None,
    node_id: str = "",
    fields_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
    frame_durations_ms: Optional[Sequence[int]] = None,
    scene_loop: bool = True,
    layer_offset: Tuple[int, int] = (0, 0),
) -> Dict[str, Any]:
    """Execute Contract B 4-phase local operator pipeline identically on whole layers and sub-details."""
    n_frames = len(raw_frames_n)
    lh, lw = raw_frames_n[0].shape[:2]
    f_map = fields_by_id or {}
    durs_ms = list(frame_durations_ms) if frame_durations_ms is not None else ([100] * n_frames)

    # Separate operator subsets while preserving declared order within each phase
    appear_ops = [op for op in ops if _is_appear_op(op)]
    non_rigid_ops = [op for op in ops if _is_non_rigid_geom_op(op)]
    rigid_ops = [op for op in ops if op["kind"] in _RIGID_OP_KINDS]

    # Phase 3: Local cel opacities
    local_cel_opacities = _sample_opacity_pulse_series(ops, n_frames)

    # Phase 4: Local rigid transforms composed in declared order (M_local = M_m ∘ ... ∘ M_1)
    # Pivot resolves from frame 0's rest pose for named pivots (stable rest-pose bounds!)
    per_op_rigid: List[List[_Rigid2D]] = [
        _compute_op_rigid_series(
            rop,
            n_frames=n_frames,
            rest_buf=raw_frames_n[0],
            fields_by_id=f_map,
            frame_durations_ms=durs_ms,
            scene_loop=scene_loop,
            layer_offset=layer_offset,
            label=f"{node_id}.{rop['kind']}",
        )
        for rop in rigid_ops
    ]
    m_local_list: List[_Rigid2D] = []
    has_any_rotation = False
    for fi in range(n_frames):
        m_loc = _Rigid2D()
        for series in per_op_rigid:
            m_loc = series[fi].compose(m_loc)
        if abs(math.remainder(m_loc.theta_rad, 2.0 * math.pi)) > _RIGHT_ANGLE_TOL:
            has_any_rotation = True
        m_local_list.append(m_loc)

    uv_shifts: List[Tuple[int, int]] = [
        (0, 0) if abs(math.remainder(m.theta_rad, 2.0 * math.pi)) > _RIGHT_ANGLE_TOL else (_r_half_away(m.tx), _r_half_away(m.ty))
        for m in m_local_list
    ]

    # Determine whole-layer screen/plane-space deferred dithering
    def _is_deferred_anchor(cfg: Optional[Dict[str, Any]]) -> bool:
        if cfg is None:
            return False
        sp, _po, _leg = resolve_dither_anchor(cfg)
        return sp in ("screen", "plane")

    defer_screen_dither = (
        (not is_detail)
        and (not has_any_rotation)
        and (
            _is_deferred_anchor(dither_cfg)
            or any(op["kind"] == "dither_pulse" and _is_deferred_anchor(op) for op in appear_ops)
        )
    )

    dither_alpha_declared = bool((dither_cfg or {}).get("dither_alpha", False)) or any(
        op["kind"] == "dither_pulse" and bool(op.get("dither_alpha", False)) for op in appear_ops
    )
    dither_created_rest = [np.zeros((lh, lw), dtype=bool) for _ in range(n_frames)]
    dither_steps_rest: List[List[Dict[str, Any]]] = [[] for _ in range(n_frames)]
    node_prov_valid = [True] * n_frames
    node_prov_reason: List[Optional[str]] = [None] * n_frames
    ran_rest_dither_alpha = False
    bright_rest = [np.zeros((lh, lw), dtype=bool) for _ in range(n_frames)]
    has_bright_pulse = False
    step_counter = 0

    # Phase 1: Rest-pose appearance ops (`rest_appear_buf[fi]`)
    rest_appear = [fa.copy() for fa in raw_frames_n]
    from .dither import apply_scene_ambient_operator

    for aop in appear_ops:
        akind = aop["kind"]
        if akind == "dither_pulse" and defer_screen_dither and _is_deferred_anchor(aop):
            continue  # deferred to post-shift screen/plane space on whole layer
        if akind in ("dither_pulse", "palette_cycle", "ramp_shift"):
            is_dp_alpha = akind == "dither_pulse" and bool(aop.get("dither_alpha", False))
            pre_as = [f[..., 3].copy() for f in rest_appear] if is_dp_alpha else None
            # In rest space, Bayer UVs are anchored to object rest space (or plane/screen when rotated/detail)
            rest_appear = apply_scene_ambient_operator(
                rest_appear, aop, uv_shifts=[(0, 0)] * n_frames, layer_offset=layer_offset
            )
            if is_dp_alpha and pre_as is not None:
                ran_rest_dither_alpha = True
                cyc = max(1, int(aop.get("cycles_per_loop", 1)))
                bias_amp = float(aop.get("bias_amp", 0.25))
                ph = float(aop.get("phase_rad", 0.0))
                cfg_c = _canon_op_cfg(aop)
                for fi in range(n_frames):
                    pre_a = pre_as[fi]
                    post_a = rest_appear[fi][..., 3]
                    dither_created_rest[fi] |= (pre_a > 0) & (post_a == 0)
                    u = float(fi) / float(max(1, n_frames))
                    b_val = _canon_float(bias_amp * math.sin(2.0 * math.pi * cyc * u + ph), 12)
                    dither_steps_rest[fi].append(
                        {
                            "step_idx": step_counter,
                            "source_id": node_id,
                            "phase": "rest",
                            "op_kind": "dither_pulse",
                            "op_cfg": cfg_c,
                            "bias_val": b_val,
                            "uv_offset": [0, 0],
                            "pre_alpha_digest": _array_digest_u8(pre_a),
                            "post_alpha_digest": _array_digest_u8(post_a),
                            "target_footprint_digest": _array_digest_u8(pre_a > 0),
                        }
                    )
                step_counter += 1
        elif akind == "brightness_pulse":
            rest_appear = [
                _apply_brightness_pulse_rgba(rest_appear[fi], frame_idx=fi, n_frames=n_frames, op=aop)
                for fi in range(n_frames)
            ]
        elif akind == "pixel_pulse":
            if str(aop.get("mode", "brightness")) == "brightness":
                has_bright_pulse = True
                max_cpx = max(1, int(aop.get("max_cluster_px", 16)))
                tmode = str(aop.get("target", "auto"))
                for fi in range(n_frames):
                    tgts = _extract_pixel_pulse_targets(
                        rest_appear[fi],
                        explicit_pixels=explicit_pixels,
                        max_cluster_px=max_cpx,
                        target_mode=tmode,
                    )
                    for comp in tgts:
                        for px_c, py_c in comp:
                            bright_rest[fi][py_c, px_c] = True
            rest_appear = [
                _apply_pixel_pulse_rgba(
                    rest_appear[fi],
                    frame_idx=fi,
                    n_frames=n_frames,
                    op=aop,
                    synchronized=synchronized,
                    explicit_pixels=explicit_pixels,
                )
                for fi in range(n_frames)
            ]

    if dither_cfg is not None and not defer_screen_dither:
        is_dc_alpha = bool(dither_cfg.get("dither_alpha", False))
        pre_as = [f[..., 3].copy() for f in rest_appear] if is_dc_alpha else None
        # Applied in rest pose so Bayer pattern stays locked across both translation and rotation!
        rest_appear = _apply_dither_cfg_to_frames(
            rest_appear, dither_cfg, [(0, 0)] * n_frames, layer_offset=layer_offset
        )
        if is_dc_alpha and pre_as is not None:
            ran_rest_dither_alpha = True
            cfg_c = _canon_op_cfg(dither_cfg)
            for fi in range(n_frames):
                pre_a = pre_as[fi]
                post_a = rest_appear[fi][..., 3]
                dither_created_rest[fi] |= (pre_a > 0) & (post_a == 0)
                dither_steps_rest[fi].append(
                    {
                        "step_idx": step_counter,
                        "source_id": node_id,
                        "phase": "rest",
                        "op_kind": "dither_cfg",
                        "op_cfg": cfg_c,
                        "bias_val": 0.0,
                        "uv_offset": [0, 0],
                        "pre_alpha_digest": _array_digest_u8(pre_a),
                        "post_alpha_digest": _array_digest_u8(post_a),
                        "target_footprint_digest": _array_digest_u8(pre_a > 0),
                    }
                )
            step_counter += 1

    # Phase 2: Rest-pose non-rigid geometric ops (`rest_post_buf[fi]` AND un-pulsed `geom_rest_buf[fi]`)
    rest_post = [fa.copy() for fa in rest_appear]
    geom_rest = [fa.copy() for fa in raw_frames_n]
    wave_sway_ref_bounds: List[List[Optional[Tuple[int, int, int, int]]]] = []
    wave_sway_scanline_shifts: List[Optional[List[List[int]]]] = []
    rest_nonrigid_summary: List[List[Dict[str, Any]]] = [[] for _ in range(n_frames)]

    for nop in non_rigid_ops:
        nkind = nop["kind"]
        if nkind == "wave_sway":
            bbox_norm = bool(nop.get("bbox_normalize", True if is_detail else False))
            pre_bounds_n = [_alpha_bounds(rest_post[fi]) for fi in range(n_frames)]
            wave_sway_ref_bounds.append(pre_bounds_n)
            sw_shifts_n: Optional[List[List[int]]] = None
            if nop.get("field_id") is not None:
                sw_shifts_n = _compute_field_wave_sway_shifts(
                    nop,
                    fld=f_map[nop["field_id"]],
                    h=lh,
                    w=lw,
                    n_frames=n_frames,
                    raw_frame0=raw_frames_n[0],
                    frame_durations_ms=durs_ms,
                    scene_loop=scene_loop,
                    layer_offset=layer_offset,
                    bbox_normalize=bbox_norm,
                    ref_bounds_n=pre_bounds_n,
                    label=f"{node_id}.wave_sway",
                )
            wave_sway_scanline_shifts.append(sw_shifts_n)
            nop_c = _canon_op_cfg(nop)
            if ran_rest_dither_alpha:
                for fi in range(n_frames):
                    if node_prov_valid[fi]:
                        dither_created_rest[fi] = _warp_bool_mask_wave_sway(
                            dither_created_rest[fi],
                            nop=nop,
                            frame_idx=fi,
                            n_frames=n_frames,
                            bbox_norm_default=bool(is_detail),
                            ref_bounds=pre_bounds_n[fi],
                            scanline_shifts=sw_shifts_n[fi] if sw_shifts_n is not None else None,
                        )
                    rest_nonrigid_summary[fi].append(
                        {"kind": "wave_sway", "cfg": nop_c, "ref_bounds": list(pre_bounds_n[fi]) if pre_bounds_n[fi] is not None else None}
                    )
            if has_bright_pulse:
                for fi in range(n_frames):
                    bright_rest[fi] = _warp_bool_mask_wave_sway(
                        bright_rest[fi],
                        nop=nop,
                        frame_idx=fi,
                        n_frames=n_frames,
                        bbox_norm_default=bool(is_detail),
                        ref_bounds=pre_bounds_n[fi],
                        scanline_shifts=sw_shifts_n[fi] if sw_shifts_n is not None else None,
                    )
            rest_post = [
                _apply_wave_sway_rgba(
                    rest_post[fi],
                    frame_idx=fi,
                    n_frames=n_frames,
                    axis=str(nop.get("axis", "x")),
                    anchor_edge=str(nop.get("anchor_edge", "bottom")),
                    anchor_lock_lines=int(nop.get("anchor_lock_lines", 2)),
                    amplitude_px=float(nop.get("amplitude_px", 2.0)),
                    wavelength_px=float(nop.get("wavelength_px", 24.0)),
                    cycles_per_loop=max(1, int(nop.get("cycles_per_loop", 1))),
                    phase_rad=float(nop.get("phase_rad", 0.0)),
                    bbox_normalize=bbox_norm,
                    scanline_shifts=sw_shifts_n[fi] if sw_shifts_n is not None else None,
                )
                for fi in range(n_frames)
            ]
            if is_detail:
                geom_rest = [
                    _apply_wave_sway_rgba(
                        geom_rest[fi],
                        frame_idx=fi,
                        n_frames=n_frames,
                        axis=str(nop.get("axis", "x")),
                        anchor_edge=str(nop.get("anchor_edge", "bottom")),
                        anchor_lock_lines=int(nop.get("anchor_lock_lines", 2)),
                        amplitude_px=float(nop.get("amplitude_px", 2.0)),
                        wavelength_px=float(nop.get("wavelength_px", 24.0)),
                        cycles_per_loop=max(1, int(nop.get("cycles_per_loop", 1))),
                        phase_rad=float(nop.get("phase_rad", 0.0)),
                        bbox_normalize=bbox_norm,
                        scanline_shifts=sw_shifts_n[fi] if sw_shifts_n is not None else None,
                    )
                    for fi in range(n_frames)
                ]
        elif nkind == "pixel_pulse":
            if str(nop.get("mode", "brightness")) == "shift" and ran_rest_dither_alpha:
                for fi in range(n_frames):
                    node_prov_valid[fi] = False
                    node_prov_reason[fi] = "post_dither_non_invertible_shift"
                    dither_created_rest[fi] = np.zeros((lh, lw), dtype=bool)
                    rest_nonrigid_summary[fi].append({"kind": "pixel_pulse_shift", "invalidated": True})
            rest_post = [
                _apply_pixel_pulse_rgba(
                    rest_post[fi],
                    frame_idx=fi,
                    n_frames=n_frames,
                    op=nop,
                    synchronized=synchronized,
                    explicit_pixels=explicit_pixels,
                )
                for fi in range(n_frames)
            ]
            if is_detail:
                geom_rest = [
                    _apply_pixel_pulse_rgba(
                        geom_rest[fi],
                        frame_idx=fi,
                        n_frames=n_frames,
                        op=nop,
                        synchronized=synchronized,
                        explicit_pixels=explicit_pixels,
                    )
                    for fi in range(n_frames)
                ]

    # Single-pass local rasterization
    local_frames = [_rasterize_rigid_2d(rest_post[fi], m_local_list[fi], lw, lh) for fi in range(n_frames)]

    dither_created_local = [
        _warp_bool_mask_rigid(dither_created_rest[fi], m_local_list[fi], lw, lh)
        if ((not is_detail) and ran_rest_dither_alpha and node_prov_valid[fi])
        else np.zeros((lh, lw), dtype=bool)
        for fi in range(n_frames)
    ]
    dither_steps_local: List[List[Dict[str, Any]]] = [[] for _ in range(n_frames)]
    if not is_detail and ran_rest_dither_alpha:
        for fi in range(n_frames):
            mloc = m_local_list[fi]
            tsum = {
                "non_rigid": rest_nonrigid_summary[fi],
                "rigid": [_canon_float(mloc.tx), _canon_float(mloc.ty), _canon_float(mloc.theta_rad), bool(mloc.wrap)],
            }
            for st in dither_steps_rest[fi]:
                stc = dict(st)
                stc["transform_summary"] = tsum
                dither_steps_local[fi].append(stc)

    bright_local = [
        _warp_bool_mask_rigid(bright_rest[fi], m_local_list[fi], lw, lh)
        if ((not is_detail) and has_bright_pulse)
        else np.zeros((lh, lw), dtype=bool)
        for fi in range(n_frames)
    ]

    # Post-shift screen/plane-space dithering when whole layer opted into screen/plane anchor without rotation
    if defer_screen_dither:
        for aop in appear_ops:
            if aop["kind"] == "dither_pulse" and _is_deferred_anchor(aop):
                is_dp_alpha = bool(aop.get("dither_alpha", False))
                pre_as = [f[..., 3].copy() for f in local_frames] if is_dp_alpha else None
                local_frames = apply_scene_ambient_operator(
                    local_frames, aop, uv_shifts=uv_shifts, layer_offset=layer_offset
                )
                if is_dp_alpha and pre_as is not None:
                    cyc = max(1, int(aop.get("cycles_per_loop", 1)))
                    bias_amp = float(aop.get("bias_amp", 0.25))
                    ph = float(aop.get("phase_rad", 0.0))
                    cfg_c = _canon_op_cfg(aop)
                    sp_dp, po_dp, leg_dp = resolve_dither_anchor(aop)
                    for fi in range(n_frames):
                        pre_a = pre_as[fi]
                        post_a = local_frames[fi][..., 3]
                        if node_prov_valid[fi]:
                            dither_created_local[fi] |= (pre_a > 0) & (post_a == 0)
                        u = float(fi) / float(max(1, n_frames))
                        b_val = _canon_float(bias_amp * math.sin(2.0 * math.pi * cyc * u + ph), 12)
                        mloc = m_local_list[fi]
                        eff_uv_dp = compute_dither_uv_offset(
                            sp_dp,
                            object_shift=uv_shifts[fi],
                            layer_offset=layer_offset,
                            plane_offset=po_dp,
                            legacy_local_screen=leg_dp,
                        )
                        dither_steps_local[fi].append(
                            {
                                "step_idx": step_counter,
                                "source_id": node_id,
                                "phase": "screen_deferred",
                                "op_kind": "dither_pulse",
                                "op_cfg": cfg_c,
                                "bias_val": b_val,
                                "uv_offset": list(eff_uv_dp),
                                "pre_alpha_digest": _array_digest_u8(pre_a),
                                "post_alpha_digest": _array_digest_u8(post_a),
                                "target_footprint_digest": _array_digest_u8(pre_a > 0),
                                "transform_summary": {
                                    "non_rigid": rest_nonrigid_summary[fi],
                                    "rigid": [_canon_float(mloc.tx), _canon_float(mloc.ty), _canon_float(mloc.theta_rad), bool(mloc.wrap)],
                                    "screen_deferred": True,
                                },
                            }
                        )
                    step_counter += 1
        if dither_cfg is not None:
            is_dc_alpha = bool(dither_cfg.get("dither_alpha", False))
            pre_as = [f[..., 3].copy() for f in local_frames] if is_dc_alpha else None
            local_frames = _apply_dither_cfg_to_frames(
                local_frames, dither_cfg, uv_shifts, layer_offset=layer_offset
            )
            if is_dc_alpha and pre_as is not None:
                cfg_c = _canon_op_cfg(dither_cfg)
                sp_dc, po_dc, leg_dc = resolve_dither_anchor(dither_cfg)
                for fi in range(n_frames):
                    pre_a = pre_as[fi]
                    post_a = local_frames[fi][..., 3]
                    if node_prov_valid[fi]:
                        dither_created_local[fi] |= (pre_a > 0) & (post_a == 0)
                    mloc = m_local_list[fi]
                    eff_uv_dc = compute_dither_uv_offset(
                        sp_dc,
                        object_shift=uv_shifts[fi],
                        layer_offset=layer_offset,
                        plane_offset=po_dc,
                        legacy_local_screen=leg_dc,
                    )
                    dither_steps_local[fi].append(
                        {
                            "step_idx": step_counter,
                            "source_id": node_id,
                            "phase": "screen_deferred",
                            "op_kind": "dither_cfg",
                            "op_cfg": cfg_c,
                            "bias_val": 0.0,
                            "uv_offset": list(eff_uv_dc),
                            "pre_alpha_digest": _array_digest_u8(pre_a),
                            "post_alpha_digest": _array_digest_u8(post_a),
                            "target_footprint_digest": _array_digest_u8(pre_a > 0),
                            "transform_summary": {
                                "non_rigid": rest_nonrigid_summary[fi],
                                "rigid": [_canon_float(mloc.tx), _canon_float(mloc.ty), _canon_float(mloc.theta_rad), bool(mloc.wrap)],
                                "screen_deferred": True,
                            },
                        }
                    )
                step_counter += 1

    # Geometry-only rasterized local motion flag (Rev 4.1 Fix B)
    has_geom_local = False
    if is_detail and n_frames >= 2:
        geom_local_frames = [_rasterize_rigid_2d(geom_rest[fi], m_local_list[fi], lw, lh) for fi in range(n_frames)]
        g0 = geom_local_frames[0]
        has_geom_local = any(not np.array_equal(geom_local_frames[fi], g0) for fi in range(1, n_frames))

    return {
        "rest_appear": rest_appear,
        "rest_post": rest_post,
        "local_frames": local_frames,
        "local_cel_opacities": local_cel_opacities,
        "m_local": m_local_list,
        "uv_shifts": uv_shifts,
        "has_geom_local_motion": has_geom_local,
        "wave_sway_ref_bounds": wave_sway_ref_bounds,
        "wave_sway_scanline_shifts": wave_sway_scanline_shifts,
        "non_rigid_ops": list(non_rigid_ops),
        "rest_nonrigid_summary": rest_nonrigid_summary,
        "has_bright_pulse": has_bright_pulse,
        "bright_rest": bright_rest,
        "bright_local": bright_local,
        "dither_alpha_declared": dither_alpha_declared,
        "ran_rest_dither_alpha": ran_rest_dither_alpha,
        "dither_created_rest": dither_created_rest,
        "dither_created_local": dither_created_local,
        "dither_steps_rest": dither_steps_rest,
        "dither_steps_local": dither_steps_local,
        "dither_prov_valid": node_prov_valid,
        "dither_prov_reason": node_prov_reason,
    }


def _bbox_of_rgba(arr: np.ndarray) -> List[int]:
    ys, xs = np.nonzero(arr[..., 3] > 0)
    if not len(ys):
        return [0, 0, 0, 0]
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    return [x0, y0, x1 - x0 + 1, y1 - y0 + 1]


def render_scene_layers(
    spec: Dict[str, Any],
    *,
    base_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Render all layers (and sub-layer details) in a validated `pixelsmith-scene/1` spec into `PackageLayerSpec`s."""
    width = int(spec["canvas"]["width"])
    height = int(spec["canvas"]["height"])
    n_frames = int(spec["frames"])
    frame_durations_ms: List[int] = [int(d) for d in spec.get("frame_durations_ms") or ([100] * n_frames)]
    scene_loop = bool(spec.get("loop", True))
    fields_by_id: Dict[str, Dict[str, Any]] = {
        str(f["id"]): f for f in (spec.get("fields") or [])
    }
    asset_kind = str(spec["asset_kind"])
    color_mode = str(spec["color_mode"])
    palette = spec.get("_resolved_palette")
    bdir = Path(base_dir).resolve() if base_dir is not None else None

    pkg_layers: List[PackageLayerSpec] = []
    layer_meta: List[Dict[str, Any]] = []
    scene_warnings: List[str] = []

    # Telemetry dicts for Stage 4 QA (Contracts B, D, F + adaptive multi-frame provenance + Wave 1 coverage/MC)
    rest_appear_detail_frames: Dict[str, List[np.ndarray]] = {}
    has_geom_local_motion: Dict[str, bool] = {}
    local_detail_frames: Dict[str, List[np.ndarray]] = {}
    world_detail_frames: Dict[str, List[np.ndarray]] = {}
    detail_cel_opacities: Dict[str, Optional[List[int]]] = {}
    detail_meta: Dict[str, Dict[str, Any]] = {}
    parent_pre_detail_frames: Dict[str, List[np.ndarray]] = {}
    pixel_pulse_brightness_masks: Dict[str, List[np.ndarray]] = {}
    detail_nearest_root: Dict[str, str] = {}
    world_detail_envelopes: Dict[str, List[np.ndarray]] = {}
    detail_warp_ctx: Dict[str, Dict[str, Any]] = {}
    dither_alpha_exemption_masks: Dict[str, List[np.ndarray]] = {}
    dither_alpha_provenance: Dict[str, List[Dict[str, Any]]] = {}
    layer_m_total: Dict[str, List[_Rigid2D]] = {}
    layer_rest_frames0: Dict[str, np.ndarray] = {}
    layer_rest_mask0_canvas: Dict[str, np.ndarray] = {}
    detail_rest_frames0: Dict[str, np.ndarray] = {}
    layer_has_non_rigid: Dict[str, bool] = {}
    detail_has_non_rigid: Dict[str, bool] = {}

    any_promoted_in_scene = False
    from .output_package import _expand_to_canvas_rgba

    decl_idx_by_id: Dict[str, int] = {str(l["id"]): idx for idx, l in enumerate(spec["layers"])}
    dag_ordered_layers = _resolve_scene_layer_dag(spec["layers"])
    resolved_canvas_buffers: Dict[str, List[np.ndarray]] = {}
    emitted_records: List[Tuple[int, int, int, PackageLayerSpec, Dict[str, Any]]] = []

    for ld in dag_ordered_layers:
        kind = ld["kind"]
        lid = ld["id"]
        decl_z = int(ld["z"])
        decl_idx = decl_idx_by_id[lid]
        ops: List[Dict[str, Any]] = list(ld.get("operators") or [])
        dither_cfg = ld.get("dither")
        details_spec: List[Dict[str, Any]] = list(ld.get("details") or [])

        if kind == "solid":
            rgba_c = parse_rgba(ld.get("color", [0, 0, 0, 255]), label=f"{lid}.color")
            base = np.empty((height, width, 4), dtype=np.uint8)
            base[...] = rgba_c
            raw_frames = [base]
        elif kind == "gradient":
            raw_frames = [_render_gradient_frame(ld, width, height)]
        elif kind == "image":
            src = ld.get("source")
            if not isinstance(src, str) or not src.strip():
                raise SpecError(f"image layer {lid!r} requires 'source'", code="invalid-spec-field")
            p = resolve_contained_file(bdir, src, bdir, bdir, max_leading_up=0) if bdir is not None else Path(src)
            raw_frames = [_load_rgba_image(p, width, height, resize_mode=str(ld.get("resize_mode", "none")))]
        elif kind == "pgrid":
            src = ld.get("source")
            if not isinstance(src, str) or not src.strip():
                raise SpecError(f"pgrid layer {lid!r} requires 'source'", code="invalid-spec-field")
            p = resolve_contained_file(bdir, src, bdir, bdir, max_leading_up=0) if bdir is not None else Path(src)
            rgba_g, _ = _load_pgrid_rgba(p)
            raw_frames = [rgba_g]
        elif kind == "sprite":
            if isinstance(ld.get("sources"), list) and ld["sources"]:
                raw_frames = []
                for sp in ld["sources"]:
                    p = resolve_contained_file(bdir, sp, bdir, bdir, max_leading_up=0) if bdir is not None else Path(sp)
                    if p.suffix.lower() == ".pgrid":
                        ra, _ = _load_pgrid_rgba(p)
                        raw_frames.append(ra)
                    else:
                        raw_frames.append(_load_rgba_image(p, width, height, resize_mode=str(ld.get("resize_mode", "none"))))
            elif isinstance(ld.get("source"), str) and ld["source"].strip():
                p = resolve_contained_file(bdir, ld["source"], bdir, bdir, max_leading_up=0) if bdir is not None else Path(ld["source"])
                if p.suffix.lower() == ".json":
                    from .anim import load_spec, resolve_frames

                    aspec = load_spec(p)
                    rframes = resolve_frames(aspec)
                    raw_frames = [np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8).copy() for rf in rframes]
                elif p.suffix.lower() == ".pgrid":
                    ra, _ = _load_pgrid_rgba(p)
                    raw_frames = [ra]
                else:
                    raw_frames = [_load_rgba_image(p, width, height, resize_mode=str(ld.get("resize_mode", "none")))]
            else:
                raise SpecError(f"sprite layer {lid!r} requires 'source' or 'sources'", code="invalid-spec-field")
        elif kind == "fog":
            raw_frames = [_render_fog_base(ld, width, height)]
        elif kind == "sunlight":
            raw_frames = [_render_sunlight_base(ld, width, height)]
        elif kind == "lighting":
            rgba_c = parse_rgba(ld.get("color", [35, 50, 75, 160]), label=f"{lid}.color")
            base = np.empty((height, width, 4), dtype=np.uint8)
            base[...] = rgba_c
            raw_frames = [base]
        elif kind == "particles":
            raw_frames = _render_particles_frames(ld, width, height, n_frames)
        elif kind == "post_processing":
            rgba_c = parse_rgba(ld.get("color", [18, 28, 42, 64]), label=f"{lid}.color")
            base = np.empty((height, width, 4), dtype=np.uint8)
            base[...] = rgba_c
            if ld.get("vignette"):
                yy, xx = np.mgrid[0:height, 0:width]
                cx, cy = (width - 1) * 0.5, (height - 1) * 0.5
                r_norm = np.hypot((xx - cx) / max(1.0, cx), (yy - cy) / max(1.0, cy))
                v_str = max(0.0, min(1.0, float(ld.get("vignette", 0.6))))
                v_alpha = np.clip((r_norm - (1.0 - v_str)) / max(1e-6, v_str), 0.0, 1.0)
                base[..., 3] = np.clip(np.rint(base[..., 3].astype(np.float64) * v_alpha), 0, 255).astype(np.uint8)
            raw_frames = [base]
        elif kind == "cast_shadow":
            raw_frames = _render_cast_shadow_frames(
                ld,
                resolved_canvas_buffers,
                width,
                height,
                n_frames,
                bdir=bdir,
            )
        elif kind == "planar_reflection":
            raw_frames = _render_planar_reflection_frames(
                ld,
                resolved_canvas_buffers,
                width,
                height,
                n_frames,
                fields_by_id=fields_by_id,
                frame_durations_ms=frame_durations_ms,
                scene_loop=scene_loop,
                bdir=bdir,
            )
        else:
            raise SpecError(f"unsupported scene layer kind {kind!r}", code="invalid-spec-field")

        lh, lw = raw_frames[0].shape[:2]
        mask_arr: Optional[np.ndarray] = None
        if ld.get("mask") is not None:
            mask_arr = build_mask_from_spec(ld["mask"], lw, lh, base_dir=bdir)

        raw_count = len(raw_frames)
        parent_post_extract = [rf.copy() for rf in raw_frames]

        # Build detail tree for this layer (Contracts A, C)
        nodes_by_id: Dict[str, _DetailNode] = {}
        children_map: Dict[str, List[_DetailNode]] = {lid: []}
        for di, d in enumerate(details_spec):
            is_standalone = (d.get("source") is not None) or (d.get("color") is not None)
            node = _DetailNode(
                spec=d,
                id=d["id"],
                parent_id=d["parent_id"],
                z_sub=int(d["z_sub"]),
                decl_idx=di,
                is_standalone=is_standalone,
                promote_to_layer=bool(d["promote_to_layer"]),
            )
            nodes_by_id[node.id] = node
            children_map.setdefault(node.id, [])
        for node in nodes_by_id.values():
            children_map.setdefault(node.parent_id, []).append(node)
        for pid_k in children_map:
            children_map[pid_k].sort(key=lambda nd: (nd.z_sub, nd.decl_idx))

        # Preorder and postorder listings of details
        preorder_nodes: List[_DetailNode] = []

        def _collect_pre(pid_cur: str) -> None:
            for ch in children_map.get(pid_cur, []):
                preorder_nodes.append(ch)
                _collect_pre(ch.id)

        _collect_pre(lid)
        postorder_nodes = list(reversed(preorder_nodes))

        # Contract C Step 1: Bottom-up vacates_parent pre-pass
        for nd in postorder_nodes:
            ds = nd.spec
            nd.has_local_visual_effect = (
                bool(ds.get("operators"))
                or (not bool(ds["visible"]))
                or (int(ds["opacity"]) < 255)
                or (str(ds["blend_mode"]) != "normal")
                or (ds.get("dither") is not None)
            )
            nd.has_vacating_extracted_descendant = any(
                (not ch.is_standalone) and ch.vacates_parent for ch in children_map.get(nd.id, [])
            )
            if nd.is_standalone:
                nd.vacates_parent = False
                nd.is_stationary_passthrough = False
            else:
                nd.vacates_parent = (
                    nd.has_local_visual_effect
                    or nd.promote_to_layer
                    or nd.has_vacating_extracted_descendant
                )
                nd.is_stationary_passthrough = (
                    nd.vacates_parent and (not nd.has_local_visual_effect) and (not nd.promote_to_layer)
                )

        # Prepare standalone buffers up front
        for nd in preorder_nodes:
            if nd.is_standalone:
                nd.raw_rest_frames = _render_standalone_detail_frames(nd.spec, lw, lh, raw_count, bdir=bdir)
                nd.owned_masks = [(buf[..., 3] > 0) for buf in nd.raw_rest_frames]
            else:
                nd.raw_rest_frames = [np.zeros((lh, lw, 4), dtype=np.uint8) for _ in range(raw_count)]
                nd.owned_masks = [np.zeros((lh, lw), dtype=bool) for _ in range(raw_count)]

        # Contract C Step 2: Top-down disjoint extraction & backfill per raw frame
        if preorder_nodes:
            def _extract_tree_frame(pid_cur: str, parent_buf: np.ndarray, ri: int) -> None:
                all_ch = children_map.get(pid_cur, [])
                ext_ch = [c for c in all_ch if not c.is_standalone]
                stand_ch = [c for c in all_ch if c.is_standalone]

                owner = np.full((lh, lw), -1, dtype=np.int32)
                for ch in ext_ch:
                    claim = _compute_claim_mask(ch.spec, parent_buf, bdir=bdir)
                    owner[claim] = ch.decl_idx

                vacate_masks: Dict[int, np.ndarray] = {}
                vacated_union = np.zeros((lh, lw), dtype=bool)
                for ch in ext_ch:
                    owned = owner == ch.decl_idx
                    ch.owned_masks[ri] = owned
                    buf = np.zeros((lh, lw, 4), dtype=np.uint8)
                    buf[owned] = parent_buf[owned]
                    ch.raw_rest_frames[ri] = buf
                    if ch.vacates_parent and owned.any():
                        vacate_masks[ch.decl_idx] = owned
                        vacated_union |= owned

                if vacated_union.any():
                    seed_buf = parent_buf.copy()
                    seed_buf[vacated_union] = 0
                    for ch in ext_ch:
                        vmask = vacate_masks.get(ch.decl_idx)
                        if vmask is None:
                            continue
                        if ch.is_stationary_passthrough:
                            parent_buf[vmask] = 0
                        else:
                            parent_buf[vmask] = _compute_backfill(ch.spec, vmask, seed_buf, bdir=bdir)

                for ch in ext_ch:
                    _extract_tree_frame(ch.id, ch.raw_rest_frames[ri], ri)
                for sd in stand_ch:
                    _extract_tree_frame(sd.id, sd.raw_rest_frames[ri], ri)

            for ri in range(raw_count):
                _extract_tree_frame(lid, parent_post_extract[ri], ri)

        # Contract B Step 3: Evaluate owning layer A_0 rest/rigid transforms
        layer_ox, layer_oy = int(ld["offset"][0]), int(ld["offset"][1])
        layer_raw_n = [parent_post_extract[fi % raw_count].copy() for fi in range(n_frames)]
        layer_res = _run_node_rest_and_rigid(
            raw_frames_n=layer_raw_n,
            ops=ops,
            dither_cfg=dither_cfg,
            is_detail=False,
            node_id=lid,
            fields_by_id=fields_by_id,
            frame_durations_ms=frame_durations_ms,
            scene_loop=scene_loop,
            layer_offset=(layer_ox, layer_oy),
        )
        parent_pre_detail_frames[lid] = [f.copy() for f in layer_res["local_frames"]]
        layer_rest_frames0[lid] = raw_frames[0].copy()
        layer_has_non_rigid[lid] = bool(layer_res["non_rigid_ops"]) or (raw_count > 1)

        # Track per-node transform/state maps for ancestor inheritance
        node_m_total: Dict[str, List[_Rigid2D]] = {lid: layer_res["m_local"]}
        node_world_frames: Dict[str, List[np.ndarray]] = {lid: [f.copy() for f in layer_res["local_frames"]]}
        node_local_cel_ops: Dict[str, List[int]] = {
            lid: layer_res["local_cel_opacities"] if layer_res["local_cel_opacities"] is not None else [255] * n_frames
        }
        node_local_is_static: Dict[str, bool] = {
            lid: (
                all(np.array_equal(layer_res["local_frames"][fi], layer_res["local_frames"][0]) for fi in range(1, n_frames))
                and all(
                    m.tx == layer_res["m_local"][0].tx
                    and m.ty == layer_res["m_local"][0].ty
                    and m.theta_rad == layer_res["m_local"][0].theta_rad
                    for m in layer_res["m_local"][1:]
                )
                and all(c == node_local_cel_ops[lid][0] for c in node_local_cel_ops[lid][1:])
            )
        }
        node_anc_chain_static: Dict[str, bool] = {lid: True}

        # Evaluate every detail top-down (pre-order)
        detail_res_map: Dict[str, Dict[str, Any]] = {}
        detail_dither_world_masks: Dict[str, List[np.ndarray]] = {}
        detail_dither_world_steps: Dict[str, List[List[Dict[str, Any]]]] = {}
        for nd in preorder_nodes:
            ds = nd.spec
            d_raw_n = [nd.raw_rest_frames[fi % raw_count].copy() for fi in range(n_frames)]
            exp_px = [(int(p[0]), int(p[1])) for p in ds["pixels"]] if ds.get("pixels") else None
            dres = _run_node_rest_and_rigid(
                raw_frames_n=d_raw_n,
                ops=ds.get("operators") or [],
                dither_cfg=ds.get("dither"),
                is_detail=True,
                synchronized=bool(ds["synchronized"]),
                explicit_pixels=exp_px,
                node_id=nd.id,
                fields_by_id=fields_by_id,
                frame_durations_ms=frame_durations_ms,
                scene_loop=scene_loop,
                layer_offset=(layer_ox, layer_oy),
            )
            detail_res_map[nd.id] = dres
            detail_rest_frames0[nd.id] = nd.raw_rest_frames[0].copy()
            detail_has_non_rigid[nd.id] = bool(dres["non_rigid_ops"]) or (raw_count > 1)

            m_anc = node_m_total[nd.parent_id]
            m_tot = [m_anc[fi].compose(dres["m_local"][fi]) for fi in range(n_frames)]
            node_m_total[nd.id] = m_tot

            # Single-pass world rasterization directly from rest_post (NEVER from local_frames!)
            w_frames = [_rasterize_rigid_2d(dres["rest_post"][fi], m_tot[fi], lw, lh) for fi in range(n_frames)]

            # Exact alpha-dither provenance warping & rigid-transform summary for this detail
            if dres["ran_rest_dither_alpha"]:
                dw_masks: List[np.ndarray] = []
                dw_steps: List[List[Dict[str, Any]]] = []
                for fi in range(n_frames):
                    dw_masks.append(
                        _warp_bool_mask_rigid(dres["dither_created_rest"][fi], m_tot[fi], lw, lh)
                        if dres["dither_prov_valid"][fi]
                        else np.zeros((lh, lw), dtype=bool)
                    )
                    mtf = m_tot[fi]
                    tsum = {
                        "non_rigid": dres["rest_nonrigid_summary"][fi],
                        "rigid": [_canon_float(mtf.tx), _canon_float(mtf.ty), _canon_float(mtf.theta_rad), bool(mtf.wrap)],
                    }
                    steps_fi: List[Dict[str, Any]] = []
                    for st in dres["dither_steps_rest"][fi]:
                        stc = dict(st)
                        stc["transform_summary"] = tsum
                        steps_fi.append(stc)
                    dw_steps.append(steps_fi)
                detail_dither_world_masks[nd.id] = dw_masks
                detail_dither_world_steps[nd.id] = dw_steps
            else:
                detail_dither_world_masks[nd.id] = [np.zeros((lh, lw), dtype=bool) for _ in range(n_frames)]
                detail_dither_world_steps[nd.id] = [[] for _ in range(n_frames)]

            # Contract E pre-composite indexed binary-alpha gate (Rev 4 B4)
            if color_mode == "indexed":
                for fi, wf in enumerate(w_frames):
                    a_ch = wf[..., 3]
                    if bool(((a_ch > 0) & (a_ch < 255)).any()):
                        raise SpecError(
                            f"detail {nd.id!r}: frame {fi} contains partial alpha (1..254) before compositing in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )

            node_world_frames[nd.id] = w_frames
            d_cops = dres["local_cel_opacities"]
            node_local_cel_ops[nd.id] = d_cops if d_cops is not None else [255] * n_frames

            d_loc_static = (
                all(np.array_equal(dres["local_frames"][fi], dres["local_frames"][0]) for fi in range(1, n_frames))
                and all(
                    m.tx == dres["m_local"][0].tx
                    and m.ty == dres["m_local"][0].ty
                    and m.theta_rad == dres["m_local"][0].theta_rad
                    for m in dres["m_local"][1:]
                )
                and all(c == node_local_cel_ops[nd.id][0] for c in node_local_cel_ops[nd.id][1:])
            )
            node_local_is_static[nd.id] = d_loc_static
            node_anc_chain_static[nd.id] = node_anc_chain_static[nd.parent_id] and node_local_is_static[nd.parent_id]

            # Record QA telemetry (Contracts B & F + exact warped mask envelopes)
            rest_appear_detail_frames[nd.id] = dres["rest_appear"]
            has_geom_local_motion[nd.id] = bool(dres["has_geom_local_motion"])
            local_detail_frames[nd.id] = dres["local_frames"]
            world_detail_frames[nd.id] = w_frames
            detail_cel_opacities[nd.id] = d_cops
            d_warp_ctx = {
                "node_m_total": m_tot,
                "non_rigid_ops": dres["non_rigid_ops"],
                "wave_sway_ref_bounds": dres["wave_sway_ref_bounds"],
                "wave_sway_scanline_shifts": dres["wave_sway_scanline_shifts"],
                "local_size": (lw, lh),
                "owner_offset": (layer_ox, layer_oy),
                "n_frames": n_frames,
                "is_detail": True,
            }
            detail_warp_ctx[nd.id] = d_warp_ctx
            if ds.get("mask") is not None:
                dmask0_local = build_mask_from_spec(ds["mask"], lw, lh, base_dir=bdir) > 0
                world_detail_envelopes[nd.id] = [
                    _warp_local_mask_through_detail_chain(
                        dmask0_local,
                        warp_ctx=d_warp_ctx,
                        fi=fi,
                        canvas_w=width,
                        canvas_h=height,
                    )
                    for fi in range(n_frames)
                ]
            detail_meta[nd.id] = {
                "id": nd.id,
                "layer_id": lid,
                "parent_id": nd.parent_id,
                "scale": ds.get("scale"),
                "motion_role": ds.get("motion_role"),
                "motion_kind": ds.get("motion_kind", "any"),
                "condition": ds.get("condition"),
                "condition_active": ds.get("condition_active"),
                "promote_to_layer": nd.promote_to_layer,
                "synchronized": bool(ds["synchronized"]),
                "z_sub": nd.z_sub,
                "decl_idx": nd.decl_idx,
                "bbox": _bbox_of_rgba(nd.raw_rest_frames[0]),
                "operators": copy.deepcopy(ds.get("operators") or []),
                "ancestor_chain_is_static": node_anc_chain_static[nd.id],
                "semantic_role": ds.get("semantic_role"),
                "connectivity_policy": ds.get("connectivity_policy"),
                "allow_disconnected": ds.get("allow_disconnected"),
                "allow_holes": ds.get("allow_holes"),
                "coverage_contract": copy.deepcopy(ds.get("coverage_contract")),
                "dither": ds.get("dither"),
            }

        # Helper to walk chain [ld, A_1, ..., node]
        def _node_chain_specs(target_id: str) -> List[Dict[str, Any]]:
            if target_id == lid:
                return [ld]
            seq: List[Dict[str, Any]] = []
            cur = target_id
            while cur != lid:
                seq.append(nodes_by_id[cur].spec)
                cur = nodes_by_id[cur].parent_id
            seq.append(ld)
            seq.reverse()
            return seq

        # Identify emission roots: owning layer `lid` + every promoted detail in depth-first pre-order
        promoted_nodes = [nd for nd in preorder_nodes if nd.promote_to_layer]
        if promoted_nodes:
            any_promoted_in_scene = True
        emission_roots: List[str] = [lid] + [nd.id for nd in promoted_nodes]
        emission_root_set: Set[str] = set(emission_roots)

        # Map each non-promoted detail to its nearest promoted-or-layer ancestor
        nearest_root: Dict[str, str] = {lid: lid}
        for nd in preorder_nodes:
            if nd.promote_to_layer:
                nearest_root[nd.id] = nd.id
            else:
                nearest_root[nd.id] = nearest_root[nd.parent_id]
            detail_nearest_root[nd.id] = nearest_root[nd.id]

        # Composite non-promoted descendants onto each emission root in depth-first pre-order (Contract D)
        root_final_frames: Dict[str, List[np.ndarray]] = {}
        root_eff_vis: Dict[str, bool] = {}
        root_eff_op: Dict[str, int] = {}
        root_eff_cel_ops: Dict[str, Optional[List[int]]] = {}
        root_blend_mode: Dict[str, str] = {}
        root_members_rel: Dict[str, List[Tuple[_DetailNode, bool, int, List[int]]]] = {}

        for rid in emission_roots:
            chain_r = _node_chain_specs(rid)
            root_eff_vis[rid] = all(bool(n["visible"]) for n in chain_r)
            root_eff_op[rid] = _fold_mul_un8([int(n["opacity"]) for n in chain_r])
            has_any_cel_pulse = any(
                any(op["kind"] == "opacity_pulse" for op in (n.get("operators") or []))
                for n in chain_r
            )
            if has_any_cel_pulse:
                root_eff_cel_ops[rid] = [
                    _fold_mul_un8([node_local_cel_ops[n["id"]][fi] for n in chain_r])
                    for fi in range(n_frames)
                ]
            else:
                root_eff_cel_ops[rid] = None
            root_blend_mode[rid] = str(chain_r[-1]["blend_mode"])

            # Non-promoted descendants belonging to this emission root in depth-first pre-order
            members = [
                nd
                for nd in preorder_nodes
                if (not nd.promote_to_layer)
                and nearest_root[nd.id] == rid
                and (nd.is_standalone or nd.vacates_parent)
            ]
            m_rel_info: List[Tuple[_DetailNode, bool, int, List[int]]] = []
            for mnode in members:
                mchain = _node_chain_specs(mnode.id)
                r_pos = next(idx for idx, it in enumerate(mchain) if it["id"] == rid)
                rel_nodes = mchain[r_pos + 1 :]
                rel_vis = all(bool(n["visible"]) for n in rel_nodes)
                rel_op = _fold_mul_un8([int(n["opacity"]) for n in rel_nodes])
                rel_cops = [
                    _fold_mul_un8([node_local_cel_ops[n["id"]][fi] for n in rel_nodes])
                    for fi in range(n_frames)
                ]
                m_rel_info.append((mnode, rel_vis, rel_op, rel_cops))
            root_members_rel[rid] = m_rel_info

            base_list = node_world_frames[rid]
            if not members:
                root_final_frames[rid] = [f.copy() for f in base_list]
            else:
                comped_frames: List[np.ndarray] = []
                for fi in range(n_frames):
                    stack = [
                        CompositeLayerInput(
                            id=rid,
                            rgba=base_list[fi],
                            z=0,
                            visible=True,
                            opacity=255,
                            cel_opacity=255,
                            blend_mode="normal",
                        )
                    ]
                    for mi, (mnode, rel_vis, rel_op, rel_cops) in enumerate(m_rel_info, start=1):
                        stack.append(
                            CompositeLayerInput(
                                id=mnode.id,
                                rgba=node_world_frames[mnode.id][fi],
                                z=mi,
                                visible=rel_vis,
                                opacity=rel_op,
                                cel_opacity=rel_cops[fi],
                                blend_mode=str(mnode.spec["blend_mode"]),
                            )
                        )
                    comped_frames.append(composite_rgba_stack(lw, lh, stack))
                root_final_frames[rid] = comped_frames

        # Contract D §3.C — Deterministic promotion visual-difference warnings (Rev 4.1 Fix C; H-1 & M-2 exact guards)
        preorder_pos: Dict[str, int] = {nd.id: idx for idx, nd in enumerate(preorder_nodes)}
        emission_pos: Dict[str, int] = {rid: idx for idx, rid in enumerate(emission_roots)}
        mask_vis: Optional[np.ndarray] = (mask_arr > 0) if mask_arr is not None else None
        mask_soft: Optional[np.ndarray] = ((mask_arr > 0) & (mask_arr < 255)) if mask_arr is not None else None

        def _is_descendant_of(node_id: str, anc_id: str) -> bool:
            cur = node_id
            while cur in nodes_by_id:
                p = nodes_by_id[cur].parent_id
                if p == anc_id:
                    return True
                cur = p
            return False

        for pnode in promoted_nodes:
            pid_d = pnode.id
            if not root_eff_vis[pid_d] or root_eff_op[pid_d] == 0:
                continue
            p_frames = root_final_frames[pid_d]
            p_chain = _node_chain_specs(pid_d)
            strict_ancs = p_chain[:-1]
            anc_root_id = nearest_root[pnode.parent_id]
            anc_frames = root_final_frames[anc_root_id]
            p_pre_idx = preorder_pos[pid_d]
            p_emit_idx = emission_pos[pid_d]

            # 1. `promoted-z-order-change`: check overlap against ALL active (`is_standalone or vacates_parent`)
            # non-promoted nodes that appear AFTER `pnode` in depth-first preorder (excluding `pnode`'s own subtree)
            # and belong to an emission root emitted BEFORE `pnode` (handles nested promoted details & chains!).
            for mnode in preorder_nodes:
                if mnode.promote_to_layer:
                    continue
                if preorder_pos[mnode.id] <= p_pre_idx:
                    continue
                if _is_descendant_of(mnode.id, pid_d):
                    continue
                m_root = nearest_root[mnode.id]
                if emission_pos[m_root] >= p_emit_idx:
                    continue
                if not (mnode.is_standalone or mnode.vacates_parent):
                    continue
                m_chain = _node_chain_specs(mnode.id)
                if not all(bool(n["visible"]) for n in m_chain):
                    continue
                if _fold_mul_un8([int(n["opacity"]) for n in m_chain]) == 0:
                    continue
                overlaps_m = False
                for fi in range(n_frames):
                    p_cel_fi = root_eff_cel_ops[pid_d][fi] if root_eff_cel_ops[pid_d] is not None else 255
                    if p_cel_fi == 0:
                        continue
                    m_cel_fi = _fold_mul_un8([node_local_cel_ops[n["id"]][fi] for n in m_chain])
                    if m_cel_fi == 0:
                        continue
                    pm = p_frames[fi][..., 3] > 0
                    if mask_vis is not None:
                        pm = pm & mask_vis
                    if not pm.any():
                        continue
                    sm = node_world_frames[mnode.id][fi][..., 3] > 0
                    if bool((pm & sm).any()):
                        overlaps_m = True
                        break
                if overlaps_m:
                    scene_warnings.append(
                        f"promoted-z-order-change: promoted detail {pid_d!r} overlaps higher-z_sub non-promoted sibling "
                        f"{mnode.id!r} on ancestor {m_root!r}; promoted layers stack above non-promoted sibling cels."
                    )

            # 2. Ancestor opacity/mask state checks for blend-backdrop & translucent-overlap (frame-aware, post-mask_vis, skipping binary cel_op==0)
            anc_eff_op = _fold_mul_un8([int(n["opacity"]) for n in strict_ancs])
            dbm = root_blend_mode[pid_d]
            if dbm != "normal":
                emit_blend_warn = False
                for fi in range(n_frames):
                    p_cel_fi = root_eff_cel_ops[pid_d][fi] if root_eff_cel_ops[pid_d] is not None else 255
                    anc_cel_fi = _fold_mul_un8([node_local_cel_ops[n["id"]][fi] for n in strict_ancs])
                    if p_cel_fi == 0 or anc_cel_fi == 0:
                        continue
                    pm = p_frames[fi][..., 3] > 0
                    if mask_vis is not None:
                        pm = pm & mask_vis
                    if not pm.any():
                        continue
                    over_non_opaque_anc = bool((pm & (anc_frames[fi][..., 3] < 255)).any())
                    mask_soft_on_p = bool(mask_soft is not None and (pm & mask_soft).any())
                    if over_non_opaque_anc or (0 < anc_eff_op < 255) or (0 < anc_cel_fi < 255) or mask_soft_on_p:
                        emit_blend_warn = True
                        break
                if emit_blend_warn:
                    scene_warnings.append(
                        f"promoted-blend-backdrop-change: promoted detail {pid_d!r} (blend_mode={dbm!r}) "
                        f"on ancestor {anc_root_id!r} does not guarantee 0px non-promoted equivalence across backdrop/opacity/mask boundaries."
                    )
            else:
                emit_translucent_warn = False
                for fi in range(n_frames):
                    p_cel_fi = root_eff_cel_ops[pid_d][fi] if root_eff_cel_ops[pid_d] is not None else 255
                    anc_cel_fi = _fold_mul_un8([node_local_cel_ops[n["id"]][fi] for n in strict_ancs])
                    if p_cel_fi == 0 or anc_cel_fi == 0:
                        continue
                    pm = p_frames[fi][..., 3] > 0
                    if mask_vis is not None:
                        pm = pm & mask_vis
                    if not pm.any():
                        continue
                    ov = pm & (anc_frames[fi][..., 3] > 0)
                    if not ov.any():
                        continue
                    over_semi_anc_non_opaque_d = bool(
                        (
                            ov
                            & (anc_frames[fi][..., 3] < 255)
                            & (
                                (p_frames[fi][..., 3] < 255)
                                | (root_eff_op[pid_d] < 255)
                                | (p_cel_fi < 255)
                            )
                        ).any()
                    )
                    mask_soft_overlap = bool(mask_soft is not None and (ov & mask_soft).any())
                    if (0 < anc_eff_op < 255) or (0 < anc_cel_fi < 255) or over_semi_anc_non_opaque_d or mask_soft_overlap:
                        emit_translucent_warn = True
                        break
                if emit_translucent_warn:
                    scene_warnings.append(
                        f"promoted-translucent-overlap: promoted detail {pid_d!r} overlaps translucent ancestor {anc_root_id!r}; "
                        "compositing order differs from pre-baked parent cel alpha."
                    )

        # Apply owning layer's mask identically to owning layer AND every promoted detail (Contract D)
        if mask_arr is not None:
            for rid in emission_roots:
                root_final_frames[rid] = [apply_mask_to_rgba(fa, mask_arr) for fa in root_final_frames[rid]]

        # Build Form B `sub_details` metadata summary for owning layer `lid`
        layer_sub_details_meta: Optional[List[Dict[str, Any]]] = None
        if preorder_nodes:
            layer_sub_details_meta = []
            for nd in preorder_nodes:
                dm = detail_meta[nd.id]
                sd_entry: Dict[str, Any] = {
                    "id": nd.id,
                    "parent_id": nd.parent_id,
                    "scale": dm["scale"] or "secondary",
                    "motion_role": dm["motion_role"] or "static",
                    "bbox": dm["bbox"],
                    "editability": "independent_layer" if nd.promote_to_layer else "composited_in_parent_cels",
                }
                if nd.promote_to_layer:
                    sd_entry["promoted_layer_id"] = nd.id
                layer_sub_details_meta.append(sd_entry)

        # Emit PackageLayerSpecs for owning layer + promoted layers (Contracts D & E, Rev 4.1 Fix A)
        has_wrap_op = any(_is_wrap_op(op) for op in ops)
        occ_ids = [str(o) for o in (ld.get("occlude_by_layers") or [])]
        rim_px = int(ld.get("rim_preserve_px", 0) or 0)
        layer_emitted_roots: List[Tuple[PackageLayerSpec, Optional[List[int]]]] = []

        for emit_sub_idx, rid in enumerate(emission_roots):
            is_owner = rid == lid
            final_rgba = root_final_frames[rid]
            if occ_ids:
                final_rgba = _apply_occlusion_subtraction(
                    final_rgba,
                    occluder_ids=occ_ids,
                    src_canvas_buffers=resolved_canvas_buffers,
                    layer_offset=(layer_ox, layer_oy),
                    rim_preserve_px=rim_px,
                )
            final_idx: Optional[List[np.ndarray]] = None
            eff_op = root_eff_op[rid]
            eff_cops = root_eff_cel_ops[rid]

            # Contract E pre-export indexed gate + strict quantization
            if color_mode == "indexed":
                assert palette is not None
                for fi in range(n_frames):
                    cop_fi = eff_cops[fi] if eff_cops is not None else 255
                    comb_op = int(_mul_un8(np.int32(eff_op), np.int32(cop_fi)))
                    if 0 < comb_op < 255:
                        raise SpecError(
                            f"layer {rid!r}: effective opacity {comb_op} at frame {fi} is partial in indexed mode",
                            code="alpha-loss-in-indexed-mode",
                        )
                snapped_rgba_list: List[np.ndarray] = []
                idx_list: List[np.ndarray] = []
                for fi, fa in enumerate(final_rgba):
                    s_rgba, s_idx = _rgba_to_indexed_strict(fa, palette, label=f"layer {rid!r} frame {fi}")
                    snapped_rgba_list.append(s_rgba)
                    idx_list.append(s_idx)
                final_rgba = snapped_rgba_list
                final_idx = idx_list

            explicit_static_false = (ld.get("static") is False) if is_owner else False
            is_stat, out_rgba, out_idx, out_op, out_cops, static_warn = _finalize_emitted_layer_timing(
                asset_kind=asset_kind,
                layer_id=rid,
                emitted_opacity=eff_op,
                final_frames_rgba=final_rgba,
                final_frames_indexed=final_idx,
                eff_cel_opacities=eff_cops,
                explicit_static_false=explicit_static_false,
            )
            if static_warn is not None:
                scene_warnings.append(static_warn)

            # Full-length n_frames pixel_pulse(mode="brightness") masks for owner & promoted layers
            if is_owner and layer_res["has_bright_pulse"]:
                pixel_pulse_brightness_masks[rid] = [
                    _expand_bool_mask_to_canvas(layer_res["bright_local"][fi], width, height, (layer_ox, layer_oy))
                    for fi in range(n_frames)
                ]
            elif (not is_owner) and detail_res_map[rid]["has_bright_pulse"]:
                pdres = detail_res_map[rid]
                pixel_pulse_brightness_masks[rid] = [
                    _expand_bool_mask_to_canvas(
                        _warp_bool_mask_rigid(pdres["bright_rest"][fi], node_m_total[rid][fi], lw, lh),
                        width,
                        height,
                        (layer_ox, layer_oy),
                    )
                    for fi in range(n_frames)
                ]

            # Exact per-frame alpha-dither pixel provenance for this emission root (length n_frames always)
            m_rel_info = root_members_rel[rid]
            layer_mask_digest = _array_digest_u8(mask_arr) if mask_arr is not None else None
            root_dither_masks_canvas: List[np.ndarray] = []
            root_dither_prov_list: List[Dict[str, Any]] = []
            root_self_res = layer_res if is_owner else detail_res_map[rid]
            root_self_decl = bool(root_self_res["dither_alpha_declared"])
            for fi in range(n_frames):
                steps_fi: List[Dict[str, Any]] = []
                valid_fi = True
                reason_fi: Optional[str] = None
                union_local = np.zeros((lh, lw), dtype=bool)
                decl_fi = root_self_decl

                if root_self_decl:
                    if not root_self_res["dither_prov_valid"][fi]:
                        valid_fi = False
                        reason_fi = root_self_res["dither_prov_reason"][fi]
                    else:
                        if is_owner:
                            union_local |= root_self_res["dither_created_local"][fi]
                            steps_fi.extend(root_self_res["dither_steps_local"][fi])
                        else:
                            union_local |= detail_dither_world_masks[rid][fi]
                            steps_fi.extend(detail_dither_world_steps[rid][fi])

                for mnode, rel_vis, rel_op, rel_cops in m_rel_info:
                    if not (rel_vis and rel_op > 0 and rel_cops[fi] > 0):
                        continue
                    mdres = detail_res_map[mnode.id]
                    if not mdres["dither_alpha_declared"]:
                        continue
                    decl_fi = True
                    if not mdres["dither_prov_valid"][fi]:
                        if valid_fi:
                            valid_fi = False
                            reason_fi = mdres["dither_prov_reason"][fi]
                    else:
                        union_local |= detail_dither_world_masks[mnode.id][fi]
                        steps_fi.extend(detail_dither_world_steps[mnode.id][fi])

                if not decl_fi:
                    eff_local = np.zeros((lh, lw), dtype=bool)
                    valid_fi = True
                    reason_fi = None
                elif not valid_fi:
                    eff_local = np.zeros((lh, lw), dtype=bool)
                else:
                    eff_local = union_local & (final_rgba[fi][..., 3] == 0)
                    if mask_arr is not None:
                        eff_local &= (mask_arr > 0)

                canvas_dmask = _expand_bool_mask_to_canvas(eff_local, width, height, (layer_ox, layer_oy))
                # Expand final_rgba[fi][..., 3] to canvas using identical offset clipping
                fa_alpha_local = final_rgba[fi][..., 3]
                if layer_ox == 0 and layer_oy == 0 and fa_alpha_local.shape == (height, width):
                    canvas_final_a = fa_alpha_local
                else:
                    canvas_final_a = np.zeros((height, width), dtype=np.uint8)
                    sx0, sy0 = max(0, -layer_ox), max(0, -layer_oy)
                    dx0, dy0 = max(0, layer_ox), max(0, layer_oy)
                    cw = min(lw - sx0, width - dx0)
                    ch = min(lh - sy0, height - dy0)
                    if cw > 0 and ch > 0:
                        canvas_final_a[dy0 : dy0 + ch, dx0 : dx0 + cw] = fa_alpha_local[sy0 : sy0 + ch, sx0 : sx0 + cw]

                root_dither_masks_canvas.append(canvas_dmask)
                root_dither_prov_list.append(
                    {
                        "dither_alpha_declared": decl_fi,
                        "valid": valid_fi,
                        "reason": reason_fi,
                        "final_alpha_digest": _array_digest_u8(canvas_final_a),
                        "offset": [layer_ox, layer_oy],
                        "canvas_shape": [height, width],
                        "layer_mask_digest": layer_mask_digest,
                        "steps": steps_fi,
                        "frame_idx": fi,
                    }
                )
            dither_alpha_exemption_masks[rid] = root_dither_masks_canvas
            dither_alpha_provenance[rid] = root_dither_prov_list

            # Exact integer frame_shifts ONLY when pure rigid integer translation & no sub-detail geom drift
            any_member_geom = any(
                bool(detail_res_map[mnode.id]["non_rigid_ops"])
                or any(
                    _r_half_away(dm.tx) != _r_half_away(detail_res_map[mnode.id]["m_local"][0].tx)
                    or _r_half_away(dm.ty) != _r_half_away(detail_res_map[mnode.id]["m_local"][0].ty)
                    or abs(math.remainder(dm.theta_rad, 2.0 * math.pi)) > _RIGHT_ANGLE_TOL
                    for dm in detail_res_map[mnode.id]["m_local"][1:]
                )
                or abs(math.remainder(detail_res_map[mnode.id]["m_local"][0].theta_rad, 2.0 * math.pi)) > _RIGHT_ANGLE_TOL
                for mnode, _, _, _ in m_rel_info
            )
            chain_r_specs = _node_chain_specs(rid)
            chain_has_non_rigid = any(
                _is_non_rigid_geom_op(op) for nspec in chain_r_specs for op in (nspec.get("operators") or [])
            )
            m_tot_root = node_m_total[rid]
            layer_m_total[rid] = m_tot_root
            rest_local_m = (
                (parent_post_extract[0][..., 3] > 0).copy()
                if is_owner
                else (detail_rest_frames0[rid][..., 3] > 0).copy()
            )
            for mnode, rel_vis, rel_op, _ in m_rel_info:
                if rel_vis and rel_op > 0:
                    rest_local_m |= detail_rest_frames0[mnode.id][..., 3] > 0
            if mask_arr is not None:
                rest_local_m &= mask_arr > 0
            layer_rest_mask0_canvas[rid] = _expand_bool_mask_to_canvas(
                rest_local_m, width, height, (layer_ox, layer_oy)
            )
            if not is_owner:
                layer_rest_frames0[rid] = detail_rest_frames0[rid]
                layer_has_non_rigid[rid] = detail_has_non_rigid[rid]
            root_has_rot = any(abs(math.remainder(m.theta_rad, 2.0 * math.pi)) > _RIGHT_ANGLE_TOL for m in m_tot_root)
            if raw_count == 1 and (not chain_has_non_rigid) and (not root_has_rot) and (not any_member_geom):
                root_frame_shifts: Optional[List[Tuple[int, int]]] = [
                    (_r_half_away(m.tx), _r_half_away(m.ty)) for m in m_tot_root
                ]
            else:
                root_frame_shifts = None

            if is_owner:
                pl_spec = PackageLayerSpec(
                    id=lid,
                    frames_rgba=out_rgba,
                    name=str(ld.get("name") or lid),
                    z=int(ld["z"]),
                    visible=bool(ld["visible"]),
                    opacity=int(out_op),
                    blend_mode=str(ld["blend_mode"]),
                    static=is_stat,
                    offset=(int(ld["offset"][0]), int(ld["offset"][1])),
                    separability=str(ld["separability"]),
                    frames_indexed=out_idx,
                    cel_opacities=out_cops,
                    sub_details=layer_sub_details_meta,
                )
                l_meta_rec = {
                    "id": lid,
                    "kind": kind,
                    "z": int(ld["z"]),
                    "static": is_stat,
                    "visible": bool(ld["visible"]),
                    "opacity": int(out_op),
                    "cel_opacities": list(eff_cops) if eff_cops is not None else [255] * n_frames,
                    "blend_mode": str(ld["blend_mode"]),
                    "offset": [layer_ox, layer_oy],
                    "local_size": [lw, lh],
                    "has_mask": mask_arr is not None,
                    "mask_feathered": bool(isinstance(ld.get("mask"), dict) and int(ld["mask"].get("feather", 0) or 0) > 0),
                    "uv_shifts": layer_res["uv_shifts"],
                    "frame_shifts": root_frame_shifts,
                    "dither": dither_cfg,
                    "operators": [op["kind"] for op in ops],
                    "operators_raw": copy.deepcopy(ops),
                    "has_wrap_op": has_wrap_op,
                    "material": ld.get("material"),
                    "semantic_role": ld.get("semantic_role"),
                    "connectivity_policy": ld.get("connectivity_policy"),
                    "allow_disconnected": ld.get("allow_disconnected"),
                    "allow_holes": ld.get("allow_holes"),
                    "allow_hard_overlay_edges": bool(ld.get("allow_hard_overlay_edges", False)),
                    "allow_manual_continuous_patches": bool(ld.get("allow_manual_continuous_patches", False)),
                    "source": ld.get("source"),
                    "strict_palette": ld.get("strict_palette"),
                    "coverage_contract": copy.deepcopy(ld.get("coverage_contract")),
                    "source_layers": list(ld.get("source_layers") or []),
                    "occlude_by_layers": list(occ_ids),
                }
                emitted_records.append((decl_z, decl_idx, emit_sub_idx, pl_spec, l_meta_rec))
                layer_emitted_roots.append((pl_spec, eff_cops))
            else:
                pnd = nodes_by_id[rid]
                pds = pnd.spec
                p_dm = detail_meta[rid]
                p_ops_raw = list(pds.get("operators") or [])
                p_has_disc_cfg = (pds.get("connectivity_policy") is not None) or (pds.get("allow_disconnected") is not None)
                eff_p_cpol = pds.get("connectivity_policy") if p_has_disc_cfg else ld.get("connectivity_policy")
                eff_p_adisc = pds.get("allow_disconnected") if p_has_disc_cfg else ld.get("allow_disconnected")
                eff_p_aholes = pds.get("allow_holes") if pds.get("allow_holes") is not None else ld.get("allow_holes")
                eff_p_role = pds.get("semantic_role") if pds.get("semantic_role") is not None else ld.get("semantic_role")
                pl_spec = PackageLayerSpec(
                    id=rid,
                    frames_rgba=out_rgba,
                    name=str(pds.get("name") or rid),
                    z=int(ld["z"]),  # reindexed densely below
                    visible=root_eff_vis[rid],
                    opacity=int(out_op),
                    blend_mode=root_blend_mode[rid],
                    static=is_stat,
                    offset=(int(ld["offset"][0]), int(ld["offset"][1])),
                    separability="independent_layer",
                    frames_indexed=out_idx,
                    cel_opacities=out_cops,
                    promoted_from_layer=lid,
                    detail_meta={
                        "id": rid,
                        "parent_id": pnd.parent_id,
                        "scale": p_dm["scale"] or "secondary",
                        "motion_role": p_dm["motion_role"] or "static",
                        "bbox": p_dm["bbox"],
                    },
                )
                l_meta_rec = {
                    "id": rid,
                    "kind": "promoted_detail",
                    "z": int(ld["z"]),  # resynced densely below
                    "promoted_from_layer": lid,
                    "static": is_stat,
                    "visible": bool(root_eff_vis[rid]),
                    "opacity": int(out_op),
                    "cel_opacities": list(eff_cops) if eff_cops is not None else [255] * n_frames,
                    "blend_mode": str(root_blend_mode[rid]),
                    "offset": [layer_ox, layer_oy],
                    "local_size": [lw, lh],
                    "has_mask": mask_arr is not None or pds.get("mask") is not None,
                    "mask_feathered": bool(
                        (isinstance(ld.get("mask"), dict) and int(ld["mask"].get("feather", 0) or 0) > 0)
                        or (isinstance(pds.get("mask"), dict) and int(pds["mask"].get("feather", 0) or 0) > 0)
                    ),
                    "uv_shifts": detail_res_map[rid]["uv_shifts"],
                    "frame_shifts": root_frame_shifts,
                    "dither": pds.get("dither"),
                    "operators": [op["kind"] for op in p_ops_raw],
                    "operators_raw": copy.deepcopy(p_ops_raw),
                    "has_wrap_op": any(m.wrap for m in m_tot_root),
                    "material": pds.get("material") or ld.get("material"),
                    "semantic_role": eff_p_role,
                    "connectivity_policy": eff_p_cpol,
                    "allow_disconnected": eff_p_adisc,
                    "allow_holes": eff_p_aholes,
                    "allow_hard_overlay_edges": bool(ld.get("allow_hard_overlay_edges", False)),
                    "allow_manual_continuous_patches": bool(ld.get("allow_manual_continuous_patches", False)),
                    "source": ld.get("source"),
                    "strict_palette": ld.get("strict_palette"),
                    "coverage_contract": copy.deepcopy(pds.get("coverage_contract")),
                    "source_layers": [],
                    "occlude_by_layers": list(occ_ids),
                }
                emitted_records.append((decl_z, decl_idx, emit_sub_idx, pl_spec, l_meta_rec))
                layer_emitted_roots.append((pl_spec, eff_cops))

        # Populate resolved full-canvas RGBA frames for downstream DAG consumers (shadows/reflections/occluders)
        if len(layer_emitted_roots) == 1:
            pl0, _ = layer_emitted_roots[0]
            if pl0.static:
                c0 = _expand_to_canvas_rgba(pl0.frames_rgba[0], width, height, pl0.offset)
                resolved_canvas_buffers[lid] = [c0] * n_frames
            else:
                resolved_canvas_buffers[lid] = [
                    _expand_to_canvas_rgba(pl0.frames_rgba[fi], width, height, pl0.offset)
                    for fi in range(n_frames)
                ]
        else:
            merged_frames: List[np.ndarray] = []
            for fi in range(n_frames):
                stack_m: List[CompositeLayerInput] = []
                for zi_m, (pl_m, cops_m) in enumerate(layer_emitted_roots):
                    fa_m = pl_m.frames_rgba[0] if pl_m.static else pl_m.frames_rgba[fi]
                    cop_m = cops_m[fi] if (cops_m is not None and fi < len(cops_m)) else 255
                    eff_m = int(_mul_un8(np.int32(pl_m.opacity), np.int32(cop_m)))
                    stack_m.append(
                        CompositeLayerInput(
                            id=pl_m.id,
                            rgba=_expand_to_canvas_rgba(fa_m, width, height, pl_m.offset),
                            z=zi_m,
                            blend_mode=pl_m.blend_mode,
                            opacity=eff_m,
                            visible=True,
                        )
                    )
                merged_frames.append(composite_rgba_stack(width, height, stack_m))
            resolved_canvas_buffers[lid] = merged_frames

    # Restore exact declared visual z-order (strictly separated from DAG topological evaluation order!)
    emitted_records.sort(key=lambda r: (r[0], r[1], r[2]))
    pkg_layers = [r[3] for r in emitted_records]
    layer_meta = [r[4] for r in emitted_records]

    # Dense z reindexing when any promoted layer exists (Contract D)
    if any_promoted_in_scene:
        for zi, pl in enumerate(pkg_layers):
            pl.z = zi
            layer_meta[zi]["z"] = zi

    dedup_warnings = list(dict.fromkeys(scene_warnings))

    return {
        "spec": spec,
        "layers": pkg_layers,
        "layer_meta": layer_meta,
        "rest_appear_detail_frames": rest_appear_detail_frames,
        "has_geom_local_motion": has_geom_local_motion,
        "local_detail_frames": local_detail_frames,
        "world_detail_frames": world_detail_frames,
        "detail_cel_opacities": detail_cel_opacities,
        "detail_meta": detail_meta,
        "parent_pre_detail_frames": parent_pre_detail_frames,
        "pixel_pulse_brightness_masks": pixel_pulse_brightness_masks,
        "detail_nearest_root": detail_nearest_root,
        "world_detail_envelopes": world_detail_envelopes,
        "detail_warp_ctx": detail_warp_ctx,
        "dither_alpha_exemption_masks": dither_alpha_exemption_masks,
        "dither_alpha_provenance": dither_alpha_provenance,
        "layer_m_total": layer_m_total,
        "layer_rest_frames0": layer_rest_frames0,
        "layer_rest_mask0_canvas": layer_rest_mask0_canvas,
        "detail_rest_frames0": detail_rest_frames0,
        "layer_has_non_rigid": layer_has_non_rigid,
        "detail_has_non_rigid": detail_has_non_rigid,
        "scene_warnings": dedup_warnings,
    }


def composite_scene_frames(
    spec: Dict[str, Any],
    rendered: Dict[str, Any],
) -> Tuple[List[np.ndarray], Dict[str, List[np.ndarray]]]:
    """Composite rendered scene layers into full-canvas RGBA frames via shared `compositor.py`."""
    from .output_package import _expand_to_canvas_rgba

    w = int(spec["canvas"]["width"])
    h = int(spec["canvas"]["height"])
    n_frames = int(spec["frames"])
    lframes: Dict[str, List[np.ndarray]] = {}
    for ld in rendered["layers"]:
        if ld.static:
            full0 = _expand_to_canvas_rgba(ld.frames_rgba[0], w, h, ld.offset)
            lframes[ld.id] = [full0] * n_frames
        else:
            lframes[ld.id] = [
                _expand_to_canvas_rgba(ld.frames_rgba[fi], w, h, ld.offset)
                for fi in range(n_frames)
            ]
    comp_frames: List[np.ndarray] = []
    for fi in range(n_frames):
        stack = [
            CompositeLayerInput(
                id=ld.id,
                rgba=lframes[ld.id][fi],
                z=ld.z,
                visible=ld.visible,
                opacity=ld.opacity,
                cel_opacity=(ld.cel_opacities[fi] if ld.cel_opacities and fi < len(ld.cel_opacities) else 255),
                blend_mode=ld.blend_mode,
            )
            for ld in rendered["layers"]
        ]
        comp_frames.append(composite_rgba_stack(w, h, stack))
    return comp_frames, lframes


def build_scene_package(
    spec_or_path: Dict[str, Any] | str | Path,
    out_dir: str | Path,
    *,
    base_dir: Optional[str | Path] = None,
    emit_sheet: bool = False,
    emit_apng: bool = False,
    preview_scale: int = 1,
    verify: bool = True,
    aseprite_cli: Optional[str | Path] = None,
    export_scale: int = 1,
) -> Dict[str, Any]:
    """Build and export a `pixelsmith-scene/1` spec as a verified three-form package (`OD-F`)."""
    exp_scale = validate_export_scale(export_scale)
    if isinstance(spec_or_path, (str, Path)):
        spec, bdir = load_scene_spec(spec_or_path)
    else:
        bdir = Path(base_dir).resolve() if base_dir is not None else None
        spec = validate_scene_spec(spec_or_path, base_dir=bdir)

    rendered = render_scene_layers(spec, base_dir=bdir)
    pkg = export_three_form_package(
        name=str(spec["name"]),
        out_dir=out_dir,
        width=int(spec["canvas"]["width"]),
        height=int(spec["canvas"]["height"]),
        layers=rendered["layers"],
        asset_kind=str(spec["asset_kind"]),
        color_mode=str(spec["color_mode"]),
        palette=spec.get("_resolved_palette"),
        frame_durations_ms=spec["frame_durations_ms"],
        pivot_norm=(float(spec["pivot_norm"][0]), float(spec["pivot_norm"][1])),
        pivot_origin=str(spec["pivot_origin"]),
        loop=bool(spec["loop"]),
        direction=str(spec["direction"]),
        emit_sheet=emit_sheet,
        emit_apng=emit_apng,
        preview_scale=preview_scale,
        extra_warnings=rendered["scene_warnings"],
    )
    export_scale_dir: Optional[str] = None
    if exp_scale > 1:
        comp_frames, _ = composite_scene_frames(spec, rendered)
        w, h = int(spec["canvas"]["width"]), int(spec["canvas"]["height"])
        safe_name = Path(pkg["manifest"]["deliverables"]["composite_png"]["path"]).stem
        asset_kind = str(spec["asset_kind"])
        exp_root = Path(out_dir).resolve() / f"export_{exp_scale}x"
        with open_isolated_export_session(exp_root) as exp_sess:
            c0_scaled = Image.fromarray(comp_frames[0], "RGBA").resize(
                (w * exp_scale, h * exp_scale), Image.Resampling.NEAREST
            )
            exp_sess.write_atomic_bytes((), f"{safe_name}.png", png_bytes(c0_scaled))
            if asset_kind == "animated":
                for fi, cf in enumerate(comp_frames):
                    cf_scaled = Image.fromarray(cf, "RGBA").resize(
                        (w * exp_scale, h * exp_scale), Image.Resampling.NEAREST
                    )
                    exp_sess.write_atomic_bytes(("composite_frames",), f"{fi:03d}.png", png_bytes(cf_scaled))
                k_gif_bytes, _ = _encode_gif_preview_bytes(
                    comp_frames,
                    spec["frame_durations_ms"],
                    loop=bool(spec["loop"]),
                    direction=str(spec["direction"]),
                    scale=exp_scale,
                )
                exp_sess.write_atomic_bytes((), f"{safe_name}.gif", k_gif_bytes)
                if emit_apng:
                    k_apng_bytes = encode_apng_bytes(
                        comp_frames,
                        spec["frame_durations_ms"],
                        loop=bool(spec["loop"]),
                        direction=str(spec["direction"]),
                        scale=exp_scale,
                    )
                    exp_sess.write_atomic_bytes((), f"{safe_name}.apng", k_apng_bytes)
                if emit_sheet:
                    sh_rel = f"{safe_name}_sheet.png"
                    sh_src = Path(out_dir) / sh_rel
                    if sh_src.is_file():
                        exp_sess.write_atomic_bytes((), sh_rel, scale_png_bytes_nearest(sh_src.read_bytes(), exp_scale))
        export_scale_dir = str(exp_root)
    verification = (
        verify_output_package(out_dir, aseprite_exe=aseprite_cli)
        if verify
        else None
    )
    return {
        "package": pkg,
        "verification": verification,
        "layer_meta": rendered["layer_meta"],
        "scene_warnings": rendered["scene_warnings"],
        "export_scale": exp_scale,
        "export_scale_dir": export_scale_dir,
        "spec": spec,
        "base_dir": bdir,
        "rendered": rendered,
    }
