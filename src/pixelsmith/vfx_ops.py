"""Deterministic palette-locked pixel-art attack & motion VFX primitives."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .grid import TRANSPARENT, Grid
from .palette import CHARSET

VFX_EMIT_PRIMITIVES: Tuple[str, ...] = (
    "smear_arc",
    "smear_fan",
    "swoosh",
    "speed_lines",
    "impact",
    "dust",
)
VFX_PRIMITIVES: Tuple[str, ...] = (
    *VFX_EMIT_PRIMITIVES,
    "trail",
    "impact_flash",
    "shockwave",
    "sparks",
)
VFX_DUST_DIRECTIONS: Tuple[str, ...] = ("left", "right", "up", "radial")
VFX_SMEAR_ARC_STYLES: Tuple[str, ...] = ("smooth", "serrated", "tapered")
VFX_SMEAR_FAN_STYLES: Tuple[str, ...] = ("solid", "serrated", "streaked")
VFX_IMPACT_STYLES: Tuple[str, ...] = ("rays", "splash", "slash_hit")
VFX_IMPACT_FLASH_STYLES: Tuple[str, ...] = ("star_burst", "white_pop", "rim_flare")
VFX_DUST_STYLES: Tuple[str, ...] = ("clump", "wisp", "pushoff")
VFX_CMD_NAMES: Tuple[str, ...] = (
    "vfx_smear_arc",
    "vfx_smear_fan",
    "vfx_swoosh",
    "vfx_speed_lines",
    "vfx_impact",
    "vfx_dust",
    "vfx_trail",
    "vfx_impact_flash",
    "vfx_shockwave",
    "vfx_sparks",
    "vfx_clear",
)

_PRIM_FROM_CMD: Dict[str, str] = {
    "vfx_smear_arc": "smear_arc",
    "vfx_smear_fan": "smear_fan",
    "vfx_swoosh": "swoosh",
    "vfx_speed_lines": "speed_lines",
    "vfx_impact": "impact",
    "vfx_dust": "dust",
    "vfx_trail": "trail",
    "vfx_impact_flash": "impact_flash",
    "vfx_shockwave": "shockwave",
    "vfx_sparks": "sparks",
}

_BAYER4 = (
    np.array(
        [
            [0, 8, 2, 10],
            [12, 4, 14, 6],
            [3, 11, 1, 9],
            [15, 7, 13, 5],
        ],
        dtype=np.float64,
    )
    / 16.0
)
_RE_ANCHOR_NAME = re.compile(r"^@([A-Za-z_][A-Za-z0-9_]*)")


@dataclass(frozen=True)
class ParsedVfxCommand:
    """Validated AST for one `.patch` VFX directive."""

    kind: str
    params: Dict[str, Any]
    colors: Tuple[int, ...] = ()
    layer: Optional[str] = None
    part: Optional[str] = None
    segment: Optional[str] = None
    target_id: Optional[str] = None
    over: bool = False


def is_vfx_command(cmd: str) -> bool:
    """Return True when stripped command line starts with a VFX directive."""
    if not cmd:
        return False
    head = cmd.split(None, 1)[0]
    return head in VFX_CMD_NAMES


def _validate_canvas_and_colors(width: int, height: int, colors: Sequence[int]) -> Tuple[int, ...]:
    if int(width) < 1 or int(height) < 1:
        raise ValueError(f"width and height must be >= 1 (got {width}x{height})")
    if not colors:
        raise ValueError("colors must be a non-empty sequence of non-negative palette indices")
    out: List[int] = []
    for c in colors:
        if isinstance(c, bool) or not isinstance(c, (int, np.integer)) or int(c) < 0:
            raise ValueError(f"invalid palette color index {c!r}; expected non-negative int")
        out.append(int(c))
    return tuple(out)


def _pick_color(colors: Tuple[int, ...], score: float) -> int:
    if len(colors) == 1:
        return colors[0]
    u = max(0.0, min(1.0, float(score)))
    idx = min(len(colors) - 1, int(u * len(colors) - 1e-9))
    return colors[max(0, idx)]


def _bresenham_line(x0: int, y0: int, x1: int, y1: int) -> List[Tuple[int, int]]:
    pts: List[Tuple[int, int]] = []
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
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


def _apply_ground_clamp(out: np.ndarray, ground_y: Optional[int], allow_below_ground: bool) -> np.ndarray:
    """Zero out pixels strictly below `ground_y` (`y > ground_y`) unless opted out."""
    if ground_y is not None and not allow_below_ground:
        gy_cut = int(ground_y) + 1
        if gy_cut < out.shape[0]:
            out[max(0, gy_cut) :, :] = TRANSPARENT
    return out


def resolve_vfx_ground_context(spec: Any, f0_obj: Optional[Any] = None) -> Tuple[Optional[int], Optional[int]]:
    """Return `(token_ground_y, clamp_ground_y)` for VFX patch replay per Condition C3a.

    - `token_ground_y` resolves `@ground_y[+dy]` tokens on ANY spec.
    - `clamp_ground_y` enables automatic `vfx_dust`/`vfx_shockwave` floor clamping ONLY when
      `spec.ground_policy == "fixed_floor"` OR explicit `spec.ground_y is not None`.
    """
    from .ground import resolve_ground_y

    frames_arg: List[Any] = [f0_obj] if f0_obj is not None else []
    token_gy = resolve_ground_y(spec, frames_arg)
    if token_gy is None:
        anc = getattr(spec, "anchors_data", None)
        if isinstance(anc, dict) and anc.get("ground_y") is not None:
            token_gy = int(anc["ground_y"])
    should_clamp = (
        getattr(spec, "ground_policy", None) == "fixed_floor"
        or getattr(spec, "ground_y", None) is not None
    )
    clamp_gy = token_gy if should_clamp else None
    return token_gy, clamp_gy


def sequential_prev_frame_ids(spec: Any, frame_index: int) -> Tuple[str, ...]:
    """Return preceding frame IDs in sequential `spec.frames` index order (NOT `FrameSpec.base`)."""
    frames = getattr(spec, "frames", ())
    end = max(0, min(int(frame_index), len(frames)))
    return tuple(frames[j].id for j in range(end))


def _compute_flat_body_mask(g: Grid, base_lineage: Optional[Any] = None) -> np.ndarray:
    from .provenance import LINEAGE_VFX_SMEAR

    mask = np.asarray(g.data >= 0, dtype=bool).copy()
    if base_lineage is not None:
        mask &= base_lineage.lineage_class != LINEAGE_VFX_SMEAR
    return mask


def _compute_m1_body_mask(st: Any, anat: Any) -> np.ndarray:
    eph_idxs = [pd.index for pd in anat.parts.values() if pd.ephemeral_vfx]
    mask = np.asarray(st.grid.data >= 0, dtype=bool).copy()
    if eph_idxs:
        mask &= ~np.isin(st.part_grid, eph_idxs)
    return mask


def _compute_m2_body_mask(st: Any, lspec: Any) -> np.ndarray:
    from .ground import is_detail_overlay_layer

    anat = lspec.anatomy_spec
    eph_seg_idxs = [s.index for s in lspec.segments.values() if _is_eph_seg(s, anat)]
    eph_part_idxs = [pd.index for pd in anat.parts.values() if pd.ephemeral_vfx]
    mask = np.zeros((st.height, st.width), dtype=bool)
    for ld in lspec.layers:
        if is_detail_overlay_layer(ld.id):
            continue
        c_l = st.layer_colors[ld.id]
        valid = c_l >= 0
        if not valid.any():
            continue
        if eph_seg_idxs:
            valid &= ~np.isin(st.layer_segments[ld.id], eph_seg_idxs)
        if eph_part_idxs:
            valid &= ~np.isin(st.layer_parts[ld.id], eph_part_idxs)
        mask |= valid
    return mask


def _stamp_pixel(
    out: np.ndarray,
    best_score: np.ndarray,
    x: int,
    y: int,
    color: int,
    score: float,
) -> None:
    h, w = out.shape
    if 0 <= x < w and 0 <= y < h and score < float(best_score[y, x]):
        best_score[y, x] = score
        out[y, x] = np.int16(color)


def render_smear_arc(
    width: int,
    height: int,
    *,
    center: Tuple[float, float],
    radius: float,
    angle0_deg: float,
    angle1_deg: float,
    thickness: int = 2,
    colors: Sequence[int],
    style: str = "smooth",
    inner_radius: Optional[float] = None,
) -> np.ndarray:
    """Render a deterministic palette-locked tapered crescent smear arc onto `(H, W)` int16."""
    cols = _validate_canvas_and_colors(width, height, colors)
    r_val = float(radius)
    if not math.isfinite(r_val) or r_val <= 0.0:
        raise ValueError(f"radius must be finite > 0 (got {radius!r})")
    thick = int(thickness)
    if thick < 1:
        raise ValueError(f"thickness must be >= 1 (got {thickness!r})")
    if style not in VFX_SMEAR_ARC_STYLES:
        raise ValueError(f"style must be one of {VFX_SMEAR_ARC_STYLES} (got {style!r})")
    if inner_radius is not None:
        ir_val = float(inner_radius)
        if not math.isfinite(ir_val) or ir_val < 0.0 or ir_val >= r_val:
            raise ValueError(f"inner_radius must be in [0, radius) (got {inner_radius!r} vs radius={r_val})")
    else:
        ir_val = None
    cx, cy = float(center[0]), float(center[1])
    a0, a1 = float(angle0_deg), float(angle1_deg)

    out = np.full((int(height), int(width)), TRANSPARENT, dtype=np.int16)
    best_score = np.full((int(height), int(width)), float("inf"), dtype=np.float64)

    span_rad = abs(a1 - a0) * math.pi / 180.0
    steps = max(48, int(math.ceil(span_rad * max(r_val, 1.0) * 5.0)))
    prev_rim: Optional[Tuple[int, int]] = None
    max_band = (r_val - ir_val) if ir_val is not None else float(thick - 1)

    for i in range(steps + 1):
        t = i / float(steps)
        theta = math.radians(a0 + t * (a1 - a0))
        ux, uy = math.cos(theta), math.sin(theta)
        if style == "tapered":
            taper = (t ** 0.55) * ((1.0 - max(0.0, t - 0.85) / 0.15 * 0.45))
        elif style == "serrated":
            base_tap = math.sin(math.pi * t) ** 0.65
            tooth = 0.5 + 0.5 * math.sin(t * 6.0 * math.pi)
            taper = base_tap * (0.45 + 0.55 * tooth if t < 0.72 else 1.0)
        else:
            taper = math.sin(math.pi * t) ** 0.75
        r_out = r_val
        r_in = max(0.0, r_out - max_band * taper)

        rim_x = int(round(cx + r_out * ux))
        rim_y = int(round(cy + r_out * uy))
        rim_score = 0.55 * (1.0 - t)
        rim_col = _pick_color(cols, rim_score)
        if prev_rim is not None and max(abs(rim_x - prev_rim[0]), abs(rim_y - prev_rim[1])) > 1:
            for bx, by in _bresenham_line(prev_rim[0], prev_rim[1], rim_x, rim_y):
                _stamp_pixel(out, best_score, bx, by, rim_col, rim_score)
        else:
            _stamp_pixel(out, best_score, rim_x, rim_y, rim_col, rim_score)
        prev_rim = (rim_x, rim_y)

        span_r = r_out - r_in
        if span_r > 1e-6:
            n_rad = max(2, int(math.ceil(span_r * 3.0)) + 1)
            for j in range(n_rad):
                u_rad = j / float(n_rad - 1)
                r = r_out - u_rad * span_r
                px = int(round(cx + r * ux))
                py = int(round(cy + r * uy))
                sc = 0.55 * (1.0 - t) + 0.45 * u_rad
                _stamp_pixel(out, best_score, px, py, _pick_color(cols, sc), sc)

    return out


def render_smear_fan(
    width: int,
    height: int,
    *,
    center: Tuple[float, float],
    r_in: float,
    r_out: float,
    angle0_deg: float,
    angle1_deg: float,
    colors: Sequence[int],
    style: str = "serrated",
    serration: int = 4,
    taper_power: float = 0.65,
    erode: float = 0.0,
    hot_edge: bool = False,
    seed: int = 0,
) -> np.ndarray:
    """Render a bold filled sweeping slash wedge/fan (Dead Cells / Slynyrd impact smear)."""
    cols = _validate_canvas_and_colors(width, height, colors)
    ri = float(r_in)
    ro = float(r_out)
    if not (math.isfinite(ri) and math.isfinite(ro)) or ri < 0.0 or ro <= ri:
        raise ValueError(f"r_in and r_out must satisfy 0 <= r_in < r_out (got r_in={r_in!r}, r_out={r_out!r})")
    if style not in VFX_SMEAR_FAN_STYLES:
        raise ValueError(f"style must be one of {VFX_SMEAR_FAN_STYLES} (got {style!r})")
    n_ser = int(serration)
    if n_ser < 1:
        raise ValueError(f"serration must be >= 1 (got {serration!r})")
    tp = float(taper_power)
    if not math.isfinite(tp) or tp <= 0.0:
        raise ValueError(f"taper_power must be finite > 0 (got {taper_power!r})")
    er = float(erode)
    if not math.isfinite(er) or er < 0.0 or er > 1.0:
        raise ValueError(f"erode must be finite in [0.0, 1.0] (got {erode!r})")

    h, w = int(height), int(width)
    out = np.full((h, w), TRANSPARENT, dtype=np.int16)
    cx, cy = float(center[0]), float(center[1])
    a0, a1 = float(angle0_deg), float(angle1_deg)
    span = a1 - a0
    if abs(span) < 1e-6:
        return out

    x0 = max(0, int(math.floor(cx - ro)) - 1)
    x1 = min(w - 1, int(math.ceil(cx + ro)) + 1)
    y0 = max(0, int(math.floor(cy - ro)) - 1)
    y1 = min(h - 1, int(math.ceil(cy + ro)) + 1)
    if x1 < x0 or y1 < y0:
        return out

    yy, xx = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
    dx = xx.astype(np.float64) - cx
    dy = yy.astype(np.float64) - cy
    rr = np.hypot(dx, dy)
    ang_deg = np.degrees(np.arctan2(dy, dx))

    if span > 0.0:
        rel = np.mod(ang_deg - a0, 360.0)
        t = rel / span
    else:
        rel = np.mod(a0 - ang_deg, 360.0)
        t = rel / (-span)

    in_wedge = (t >= 0.0) & (t <= 1.0) & (rr <= ro + 0.35) & (rr >= max(0.0, ri - 0.35))
    if not in_wedge.any():
        return out

    t_cl = np.clip(t, 0.0, 1.0)
    # Full radial width at leading edge (t=1), tapering cleanly toward trailing tail (t=0)
    eff_r_in = ri + (ro - ri) * np.power(1.0 - t_cl, 1.0 / max(0.15, tp))
    keep = in_wedge & (rr >= eff_r_in - 0.25)

    u_rad = np.clip((rr - ri) / max(1e-6, ro - ri), 0.0, 1.0)
    if style == "serrated":
        phase = np.mod(u_rad * float(n_ser), 1.0)
        tooth = 1.0 - np.abs(2.0 * phase - 1.0)
        t_cut = 0.32 * tooth * (1.0 - 0.35 * u_rad)
        keep &= (t_cl >= t_cut) | (u_rad >= 0.88)
    elif style == "streaked":
        band_idx = np.floor((rr - ri) * 0.6).astype(np.int64)
        gap = (band_idx % 2 == 1) & (t_cl < 0.62) & (u_rad < 0.86)
        keep &= ~gap

    if not keep.any():
        return out

    # Hot leading outer edge (colors[0]) fading toward inner/trailing tail (colors[-1])
    score = np.clip(0.58 * (1.0 - t_cl) + 0.42 * (1.0 - u_rad), 0.0, 1.0)
    # Boost brightest leading lip along outer 2px rim
    near_lead = (t_cl >= 0.86) | (u_rad >= 0.88)
    score = np.where(near_lead, score * 0.45, score)
    n_cols = len(cols)
    col_lut = np.array(cols, dtype=np.int16)
    c_idx = np.clip((score * float(n_cols) - 1e-9).astype(np.int64), 0, n_cols - 1)
    out_sub = out[y0 : y1 + 1, x0 : x1 + 1]
    out_sub[keep] = col_lut[c_idx[keep]]

    # Preserve v1.5.1 output byte-for-byte when opt-in erosion and hot_edge are omitted
    if er == 0.0 and not hot_edge:
        return out

    keep_after = keep.copy()
    if er > 0.0:
        sx_b = int(seed) % 4
        sy_b = (int(seed) // 4) % 4
        bayer = _BAYER4[(yy + sy_b) % 4, (xx + sx_b) % 4]
        tail = np.clip((0.72 - t_cl) / 0.72, 0.0, 1.0)
        prob = er * (0.75 * tail + 0.25 * (1.0 - u_rad) * (tail > 0.0))
        eroded = keep_after & (tail > 0.0) & (bayer < prob)
        out_sub[eroded] = TRANSPARENT
        keep_after &= ~eroded

        # Spawn deterministic detached 2x2 and 1x1 flying embers behind the eroded trailing edge
        rng = np.random.Generator(np.random.PCG64(int(seed) + 307))
        n_embers = max(3, int(round(er * 10.0)))
        col_2x2 = np.int16(cols[min(1, n_cols - 1)])
        col_1x1 = np.int16(cols[-1])
        for ek in range(n_embers):
            t_e = float(rng.uniform(-0.14, 0.36))
            ang_e = math.radians(a0 + t_e * span)
            r_e = float(rng.uniform(ri + 0.12 * (ro - ri), ro + 1.5))
            ex = int(round(cx + r_e * math.cos(ang_e)))
            ey = int(round(cy + r_e * math.sin(ang_e)))
            if ek < max(1, n_embers // 2):
                for dy_e in (0, 1):
                    for dx_e in (0, 1):
                        px, py = ex + dx_e, ey + dy_e
                        if 0 <= px < w and 0 <= py < h and out[py, px] < 0:
                            out[py, px] = col_2x2
            else:
                if 0 <= ex < w and 0 <= ey < h and out[ey, ex] < 0:
                    out[ey, ex] = col_1x1

    if hot_edge:
        hot_mask = keep_after & ((t_cl >= 0.90) | ((rr >= ro - 1.5) & (t_cl >= 0.55)))
        out_sub[hot_mask] = np.int16(cols[0])
        ang_lead = math.radians(a1)
        lx0 = int(round(cx + ri * math.cos(ang_lead)))
        ly0 = int(round(cy + ri * math.sin(ang_lead)))
        lx1 = int(round(cx + ro * math.cos(ang_lead)))
        ly1 = int(round(cy + ro * math.sin(ang_lead)))
        for px, py in _bresenham_line(lx0, ly0, lx1, ly1):
            if 0 <= px < w and 0 <= py < h:
                out[py, px] = np.int16(cols[0])

    return out


def render_speed_lines(
    width: int,
    height: int,
    *,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    count: int = 4,
    spread: float = 6.0,
    colors: Sequence[int],
    seed: int = 0,
) -> np.ndarray:
    """Render deterministic crisp motion/dash speed lines along `p0 -> p1`."""
    cols = _validate_canvas_and_colors(width, height, colors)
    n_lines = int(count)
    if n_lines < 1:
        raise ValueError(f"count must be >= 1 (got {count!r})")
    sp_val = float(spread)
    if not math.isfinite(sp_val) or sp_val < 0.0:
        raise ValueError(f"spread must be finite >= 0 (got {spread!r})")

    h, w = int(height), int(width)
    out = np.full((h, w), TRANSPARENT, dtype=np.int16)
    best_score = np.full((h, w), float("inf"), dtype=np.float64)

    x0, y0 = float(p0[0]), float(p0[1])
    x1, y1 = float(p1[0]), float(p1[1])
    vx, vy = x1 - x0, y1 - y0
    vlen = math.hypot(vx, vy)
    if vlen < 1e-6:
        return out
    ux, uy = vx / vlen, vy / vlen
    nx, ny = -uy, ux

    rng = np.random.Generator(np.random.PCG64(int(seed)))
    for k in range(n_lines):
        frac = 0.0 if n_lines == 1 else (-1.0 + 2.0 * (k / float(n_lines - 1)))
        lat = frac * 0.5 * sp_val + float(rng.uniform(-0.35, 0.35))
        t_start = float(rng.uniform(0.0, 0.25))
        t_end = float(rng.uniform(0.75, 1.0))
        lx0 = int(round(x0 + ux * (t_start * vlen) + nx * lat))
        ly0 = int(round(y0 + uy * (t_start * vlen) + ny * lat))
        lx1 = int(round(x0 + ux * (t_end * vlen) + nx * lat))
        ly1 = int(round(y0 + uy * (t_end * vlen) + ny * lat))
        pts = _bresenham_line(lx0, ly0, lx1, ly1)
        denom = max(1, len(pts) - 1)
        for idx_p, (px, py) in enumerate(pts):
            # Brightest at leading end (idx_p -> denom), trailing fade toward start
            u = 1.0 - (idx_p / float(denom))
            _stamp_pixel(out, best_score, px, py, _pick_color(cols, u), u)

    return out


def render_swoosh(
    width: int,
    height: int,
    *,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    ctrl: Optional[Tuple[float, float]] = None,
    width_px: int = 2,
    colors: Sequence[int],
) -> np.ndarray:
    """Render a deterministic palette-locked quadratic Bezier slash/swoosh onto `(H, W)` int16."""
    cols = _validate_canvas_and_colors(width, height, colors)
    w_px = int(width_px)
    if w_px < 1:
        raise ValueError(f"width_px must be >= 1 (got {width_px!r})")

    x0, y0 = float(p0[0]), float(p0[1])
    x1, y1 = float(p1[0]), float(p1[1])
    if ctrl is None:
        cx_c, cy_c = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    else:
        cx_c, cy_c = float(ctrl[0]), float(ctrl[1])

    out = np.full((int(height), int(width)), TRANSPARENT, dtype=np.int16)
    best_score = np.full((int(height), int(width)), float("inf"), dtype=np.float64)

    est_len = math.hypot(cx_c - x0, cy_c - y0) + math.hypot(x1 - cx_c, y1 - cy_c)
    steps = max(48, int(math.ceil(max(est_len, 1.0) * 5.0)))
    prev_spine: Optional[Tuple[int, int]] = None

    for i in range(steps + 1):
        t = i / float(steps)
        mt = 1.0 - t
        bx = mt * mt * x0 + 2.0 * mt * t * cx_c + t * t * x1
        by = mt * mt * y0 + 2.0 * mt * t * cy_c + t * t * y1
        tx = 2.0 * mt * (cx_c - x0) + 2.0 * t * (x1 - cx_c)
        ty = 2.0 * mt * (cy_c - y0) + 2.0 * t * (y1 - cy_c)
        tnorm = math.hypot(tx, ty)
        if tnorm < 1e-6:
            tx, ty = x1 - x0, y1 - y0
            tnorm = max(1e-6, math.hypot(tx, ty))
        nx, ny = -ty / tnorm, tx / tnorm

        spx, spy = int(round(bx)), int(round(by))
        spine_sc = 0.60 * (1.0 - t)
        spine_col = _pick_color(cols, spine_sc)
        if prev_spine is not None and max(abs(spx - prev_spine[0]), abs(spy - prev_spine[1])) > 1:
            for lx, ly in _bresenham_line(prev_spine[0], prev_spine[1], spx, spy):
                _stamp_pixel(out, best_score, lx, ly, spine_col, spine_sc)
        else:
            _stamp_pixel(out, best_score, spx, spy, spine_col, spine_sc)
        prev_spine = (spx, spy)

        half_w = 0.5 * float(w_px - 1) * (math.sin(math.pi * t) ** 0.75)
        if half_w > 1e-6:
            n_off = max(3, int(math.ceil(half_w * 4.0)) * 2 + 1)
            for j in range(n_off):
                u = -1.0 + 2.0 * (j / float(n_off - 1))
                d = u * half_w
                px = int(round(bx + d * nx))
                py = int(round(by + d * ny))
                sc = 0.60 * (1.0 - t) + 0.40 * abs(u)
                _stamp_pixel(out, best_score, px, py, _pick_color(cols, sc), sc)

    return out


def render_impact_burst(
    width: int,
    height: int,
    *,
    center: Tuple[float, float],
    radius: float,
    rays: int = 6,
    colors: Sequence[int],
    style: str = "rays",
    angle_deg: float = 0.0,
    seed: int = 0,
) -> np.ndarray:
    """Render a deterministic palette-locked impact burst (`rays`, `splash`, or `slash_hit`) onto `(H, W)` int16."""
    cols = _validate_canvas_and_colors(width, height, colors)
    r_val = float(radius)
    if not math.isfinite(r_val) or r_val <= 0.0:
        raise ValueError(f"radius must be finite > 0 (got {radius!r})")
    n_rays = int(rays)
    if n_rays < 1:
        raise ValueError(f"rays must be >= 1 (got {rays!r})")
    if style not in VFX_IMPACT_STYLES:
        raise ValueError(f"style must be one of {VFX_IMPACT_STYLES} (got {style!r})")
    cx, cy = float(center[0]), float(center[1])

    out = np.full((int(height), int(width)), TRANSPARENT, dtype=np.int16)
    best_score = np.full((int(height), int(width)), float("inf"), dtype=np.float64)
    icx, icy = int(round(cx)), int(round(cy))

    if style == "slash_hit":
        # Crisp diagonal Slynyrd-style diamond slash-cross + flying embers
        ang_r = math.radians(float(angle_deg))
        ux, uy = math.cos(ang_r), math.sin(ang_r)
        px_n, py_n = -uy, ux
        half_len = max(2.0, r_val)
        half_w = max(1.0, min(2.5, r_val * 0.24))
        steps = max(24, int(math.ceil(half_len * 4.0)))
        for i in range(-steps, steps + 1):
            u = i / float(steps)
            w_t = half_w * (1.0 - abs(u))
            bx = cx + ux * (u * half_len)
            by = cy + uy * (u * half_len)
            nw = max(1, int(math.ceil(w_t * 2.0)))
            for j in range(-nw, nw + 1):
                v = 0.0 if nw == 0 else (j / float(nw))
                px = int(round(bx + px_n * (v * w_t)))
                py = int(round(by + py_n * (v * w_t)))
                sc = 0.65 * abs(u) + 0.35 * abs(v)
                _stamp_pixel(out, best_score, px, py, _pick_color(cols, sc), sc)
        # Perpendicular short glint + 4 scattered hit sparks
        cross_r = max(1.5, 0.35 * r_val)
        ex0, ey0 = int(round(cx - px_n * cross_r)), int(round(cy - py_n * cross_r))
        ex1, ey1 = int(round(cx + px_n * cross_r)), int(round(cy + py_n * cross_r))
        for px, py in _bresenham_line(ex0, ey0, ex1, ey1):
            _stamp_pixel(out, best_score, px, py, cols[0], 0.12)
        rng = np.random.Generator(np.random.PCG64(int(seed)))
        for _ in range(max(4, n_rays)):
            sa = ang_r + float(rng.uniform(-0.85, 0.85))
            sd = float(rng.uniform(0.45, 1.05)) * r_val
            sx = int(round(cx + sd * math.cos(sa)))
            sy = int(round(cy + sd * math.sin(sa)))
            _stamp_pixel(out, best_score, sx, sy, _pick_color(cols, 0.72), 0.72)
        return out

    if style == "splash":
        # Directional comic impact starburst + flying ejected droplets along angle_deg
        rng = np.random.Generator(np.random.PCG64(int(seed)))
        ang0 = math.radians(float(angle_deg))
        core_r = max(1.2, min(r_val * 0.36, 3.0))
        cr_i = int(math.ceil(core_r)) + 1
        for dy in range(-cr_i, cr_i + 1):
            for dx in range(-cr_i, cr_i + 1):
                px, py = icx + dx, icy + dy
                dist = math.hypot(px - cx, py - cy)
                if dist <= core_r:
                    _stamp_pixel(out, best_score, px, py, cols[0], 0.08 * (dist / max(core_r, 1e-6)))
        n_spikes = max(5, n_rays)
        for k in range(n_spikes):
            spread_a = -1.05 + 2.10 * (k / float(max(1, n_spikes - 1))) + float(rng.uniform(-0.12, 0.12))
            ang = ang0 + spread_a
            ray_len = r_val * (0.95 if k % 2 == 0 else 0.65)
            ex = int(round(cx + ray_len * math.cos(ang)))
            ey = int(round(cy + ray_len * math.sin(ang)))
            pts = _bresenham_line(icx, icy, ex, ey)
            denom = max(1, len(pts) - 1)
            for idx_p, (px, py) in enumerate(pts):
                u = idx_p / float(denom)
                _stamp_pixel(out, best_score, px, py, _pick_color(cols, u), u)
            # Detached flying droplet past alternating spikes
            if k % 2 == 0:
                drop_d = ray_len + max(1.5, 0.25 * r_val)
                dx_i = int(round(cx + drop_d * math.cos(ang)))
                dy_i = int(round(cy + drop_d * math.sin(ang)))
                _stamp_pixel(out, best_score, dx_i, dy_i, _pick_color(cols, 0.85), 0.85)
                _stamp_pixel(out, best_score, dx_i + 1, dy_i, _pick_color(cols, 0.92), 0.92)
        return out

    core_r = max(0.8, min(r_val * 0.28, 2.0))
    cr_i = int(math.ceil(core_r)) + 1
    for dy in range(-cr_i, cr_i + 1):
        for dx in range(-cr_i, cr_i + 1):
            px, py = icx + dx, icy + dy
            dist = math.hypot(px - cx, py - cy)
            if dist <= core_r:
                _stamp_pixel(out, best_score, px, py, cols[0], 0.05 * (dist / max(core_r, 1e-6)))

    for k in range(n_rays):
        ang = 2.0 * math.pi * k / float(n_rays)
        ray_len = r_val if (n_rays < 4 or k % 2 == 0) else max(1.5, 0.72 * r_val)
        ex = int(round(cx + ray_len * math.cos(ang)))
        ey = int(round(cy + ray_len * math.sin(ang)))
        pts = _bresenham_line(icx, icy, ex, ey)
        denom = max(1, len(pts) - 1)
        for idx_p, (px, py) in enumerate(pts):
            u = idx_p / float(denom)
            _stamp_pixel(out, best_score, px, py, _pick_color(cols, u), u)

    return out


def render_dust_puff(
    width: int,
    height: int,
    *,
    center: Tuple[float, float],
    radius: float,
    direction: str = "radial",
    colors: Sequence[int],
    seed: int = 0,
    style: str = "clump",
    ground_y: Optional[int] = None,
    allow_below_ground: bool = False,
) -> np.ndarray:
    """Render a deterministic seeded pixel-art dust puff (`clump`, `wisp`, or `pushoff`) onto `(H, W)` int16."""
    cols = _validate_canvas_and_colors(width, height, colors)
    r_val = float(radius)
    if not math.isfinite(r_val) or r_val <= 0.0:
        raise ValueError(f"radius must be finite > 0 (got {radius!r})")
    if direction not in VFX_DUST_DIRECTIONS:
        raise ValueError(f"direction must be one of {VFX_DUST_DIRECTIONS} (got {direction!r})")
    if style not in VFX_DUST_STYLES:
        raise ValueError(f"style must be one of {VFX_DUST_STYLES} (got {style!r})")
    cx, cy = float(center[0]), float(center[1])

    out = np.full((int(height), int(width)), TRANSPARENT, dtype=np.int16)
    best_score = np.full((int(height), int(width)), float("inf"), dtype=np.float64)
    rng = np.random.Generator(np.random.PCG64(int(seed)))

    if style == "wisp":
        dir_x = -1.0 if direction == "left" else (1.0 if direction == "right" else 0.0)
        dir_y = -1.0 if direction == "up" else -0.22
        if direction == "radial":
            dir_x, dir_y = -1.0, -0.25
        for strand in range(3):
            y_off = (strand - 1) * max(1.2, 0.35 * r_val)
            curl_len = r_val * (1.25 if strand == 1 else 0.85)
            steps = max(12, int(math.ceil(curl_len * 3.0)))
            for i in range(steps + 1):
                t = i / float(steps)
                wx = cx + dir_x * (t * curl_len)
                wy = cy + y_off + dir_y * (t * curl_len) - math.sin(math.pi * t) * (0.28 * r_val)
                _stamp_pixel(out, best_score, int(round(wx)), int(round(wy)), _pick_color(cols, t), t)
                if strand == 1 and t < 0.55:
                    _stamp_pixel(out, best_score, int(round(wx)), int(round(wy + 1.0)), _pick_color(cols, min(1.0, t + 0.25)), min(1.0, t + 0.25))
        return _apply_ground_clamp(out, ground_y, allow_below_ground)

    if style == "pushoff":
        # Ground-hugging directional launch burst + kicked-back dust specks
        dir_x = -1.0 if direction == "left" else (1.0 if direction == "right" else (-1.0 if direction == "up" else 0.0))
        puffs_p: List[Tuple[float, float, float, float]] = [
            (cx, cy - 0.15 * r_val, max(1.2, 0.65 * r_val), max(0.8, 0.38 * r_val)),
        ]
        for k, (frac, rx_s, ry_s) in enumerate(((0.55, 0.45, 0.30), (1.05, 0.30, 0.22))):
            sx = dir_x if dir_x != 0.0 else (-1.0 if k == 0 else 1.0)
            puffs_p.append((
                cx + sx * frac * r_val,
                cy - (0.25 + 0.18 * k) * r_val,
                max(0.85, rx_s * r_val),
                max(0.75, ry_s * r_val),
            ))
        for pcx, pcy, prx, pry in puffs_p:
            rx_i = int(math.ceil(prx)) + 1
            ry_i = int(math.ceil(pry)) + 1
            ix0, iy0 = int(round(pcx)), int(round(pcy))
            for dy in range(-ry_i, ry_i + 1):
                for dx in range(-rx_i, rx_i + 1):
                    px, py = ix0 + dx, iy0 + dy
                    nd = math.hypot((px - pcx) / max(1e-6, prx), (py - pcy) / max(1e-6, pry))
                    if nd <= 1.0:
                        lu = 0.5 * ((py - (pcy - pry)) / max(1e-6, 2.0 * pry)) + 0.5 * nd
                        _stamp_pixel(out, best_score, px, py, _pick_color(cols, lu), lu)
        # 3 kicked-back grit flecks
        for _ in range(3):
            sx = dir_x if dir_x != 0.0 else float(rng.choice([-1.0, 1.0]))
            fx = int(round(cx + sx * float(rng.uniform(0.9, 1.45)) * r_val))
            fy = int(round(cy - float(rng.uniform(0.25, 0.85)) * r_val))
            _stamp_pixel(out, best_score, fx, fy, _pick_color(cols, 0.85), 0.85)
        return _apply_ground_clamp(out, ground_y, allow_below_ground)

    puffs: List[Tuple[float, float, float]] = [(cx, cy, max(1.0, 0.58 * r_val))]
    if direction == "radial":
        base_a = float(rng.uniform(0.0, 2.0 * math.pi))
        n_sub = 3 if r_val < 3.5 else 4
        for k in range(n_sub):
            ang = base_a + 2.0 * math.pi * k / float(n_sub) + float(rng.uniform(-0.25, 0.25))
            dist = r_val * float(rng.uniform(0.35, 0.60))
            pr = max(0.85, r_val * float(rng.uniform(0.32, 0.48)))
            puffs.append((cx + dist * math.cos(ang), cy + dist * math.sin(ang), pr))
    else:
        dx_d, dy_d = {"left": (-1.0, -0.18), "right": (1.0, -0.18), "up": (0.0, -1.0)}[direction]
        px_n, py_n = -dy_d, dx_d
        for frac, rad_scale in ((0.45, 0.44), (0.85, 0.30)):
            jitter = float(rng.uniform(-0.28, 0.28)) * r_val
            dist = frac * r_val
            puffs.append((
                cx + dist * dx_d + jitter * px_n,
                cy + dist * dy_d + jitter * py_n,
                max(0.8, rad_scale * r_val),
            ))

    for pcx, pcy, pr in puffs:
        ri = int(math.ceil(pr)) + 1
        ix0, iy0 = int(round(pcx)), int(round(pcy))
        for dy in range(-ri, ri + 1):
            for dx in range(-ri, ri + 1):
                px, py = ix0 + dx, iy0 + dy
                dist = math.hypot(px - pcx, py - pcy)
                if dist <= pr:
                    # Top-lit cel-shaded gradient
                    light_u = 0.5 * ((py - (pcy - pr)) / max(1e-6, 2.0 * pr)) + 0.5 * (dist / max(1e-6, pr))
                    _stamp_pixel(out, best_score, px, py, _pick_color(cols, light_u), light_u)

    return _apply_ground_clamp(out, ground_y, allow_below_ground)


def render_vfx_trail(
    width: int,
    height: int,
    *,
    points: Sequence[Tuple[float, float]],
    width_px: int = 4,
    colors: Sequence[int],
    erode: float = 0.0,
    hot_edge: bool = True,
    seed: int = 0,
) -> np.ndarray:
    """Render an anchor-tracked swept crescent/ribbon trail with optional Bayer erosion & embers."""
    cols = _validate_canvas_and_colors(width, height, colors)
    w_px = int(width_px)
    if w_px < 1:
        raise ValueError(f"width_px must be >= 1 (got {width_px!r})")
    er = float(erode)
    if not math.isfinite(er) or er < 0.0 or er > 1.0:
        raise ValueError(f"erode must be finite in [0.0, 1.0] (got {erode!r})")
    if not points:
        raise ValueError("points must contain at least one (x, y) coordinate")
    pts: List[Tuple[float, float]] = []
    for pt in points:
        px_f, py_f = float(pt[0]), float(pt[1])
        if not (math.isfinite(px_f) and math.isfinite(py_f)):
            raise ValueError(f"non-finite trail point {pt!r}")
        pts.append((px_f, py_f))

    h, w = int(height), int(width)
    out = np.full((h, w), TRANSPARENT, dtype=np.int16)

    # Compute total polyline length
    seg_lens = [math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) for k in range(len(pts) - 1)]
    total_len = sum(seg_lens)
    if len(pts) == 1 or total_len < 1e-6:
        # Single-point fallback (e.g. f0 with zero velocity): stamp crisp compact leading glint
        cx, cy = pts[-1]
        rad = max(0.6, 0.45 * float(w_px))
        ri = int(math.ceil(rad)) + 1
        icx, icy = int(round(cx)), int(round(cy))
        for dy in range(-ri, ri + 1):
            for dx in range(-ri, ri + 1):
                px, py = icx + dx, icy + dy
                if 0 <= px < w and 0 <= py < h and math.hypot(px - cx, py - cy) <= rad:
                    out[py, px] = np.int16(cols[0])
        return out

    # Sample smooth Catmull-Rom curve passing exactly through all trajectory points
    samples: List[Tuple[float, float, float, float, float]] = []
    n_segs = len(pts) - 1
    cum_len = 0.0
    for s_idx in range(n_segs):
        p0 = pts[max(0, s_idx - 1)]
        p1 = pts[s_idx]
        p2 = pts[s_idx + 1]
        p3 = pts[min(len(pts) - 1, s_idx + 2)]
        slen = max(1e-6, seg_lens[s_idx])
        sub_steps = max(16, int(math.ceil(slen * 5.0)))
        start_j = 0 if s_idx == 0 else 1
        for j in range(start_j, sub_steps + 1):
            u = j / float(sub_steps)
            u2 = u * u
            u3 = u2 * u
            bx = 0.5 * (
                (2.0 * p1[0])
                + (-p0[0] + p2[0]) * u
                + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * u2
                + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * u3
            )
            by = 0.5 * (
                (2.0 * p1[1])
                + (-p0[1] + p2[1]) * u
                + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * u2
                + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * u3
            )
            tx = 0.5 * (
                (-p0[0] + p2[0])
                + 2.0 * (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * u
                + 3.0 * (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * u2
            )
            ty = 0.5 * (
                (-p0[1] + p2[1])
                + 2.0 * (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * u
                + 3.0 * (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * u2
            )
            tnorm = math.hypot(tx, ty)
            if tnorm < 1e-6:
                tx, ty = p2[0] - p1[0], p2[1] - p1[1]
                tnorm = max(1e-6, math.hypot(tx, ty))
            nx, ny = -ty / tnorm, tx / tnorm
            t_glob = (cum_len + u * slen) / total_len
            samples.append((bx, by, nx, ny, max(0.0, min(1.0, t_glob))))
        cum_len += slen

    best_score = np.full((h, w), float("inf"), dtype=np.float64)
    pix_t = np.full((h, w), -1.0, dtype=np.float64)
    pix_u = np.full((h, w), 1.0, dtype=np.float64)

    def _stamp_trail(px: int, py: int, col: int, sc: float, t_val: float, u_val: float) -> None:
        if 0 <= px < w and 0 <= py < h and sc < float(best_score[py, px]):
            best_score[py, px] = sc
            out[py, px] = np.int16(col)
            pix_t[py, px] = t_val
            pix_u[py, px] = u_val

    prev_spine: Optional[Tuple[int, int]] = None
    for bx, by, nx, ny, t_val in samples:
        spx, spy = int(round(bx)), int(round(by))
        spine_sc = 0.55 * (1.0 - t_val)
        spine_col = _pick_color(cols, spine_sc)
        if prev_spine is not None and max(abs(spx - prev_spine[0]), abs(spy - prev_spine[1])) > 1:
            for lx, ly in _bresenham_line(prev_spine[0], prev_spine[1], spx, spy):
                _stamp_trail(lx, ly, spine_col, spine_sc, t_val, 0.0)
        else:
            _stamp_trail(spx, spy, spine_col, spine_sc, t_val, 0.0)
        prev_spine = (spx, spy)

        # Taper smoothly from sharp tail (t=0) to bold crescent near leading tip (t~0.85..1.0)
        tip_taper = 1.0 - 0.28 * max(0.0, (t_val - 0.88) / 0.12)
        half_w = 0.5 * float(w_px) * (t_val ** 0.55) * tip_taper
        if half_w > 1e-6:
            n_off = max(3, int(math.ceil(half_w * 4.0)) * 2 + 1)
            for j in range(n_off):
                u_p = -1.0 + 2.0 * (j / float(n_off - 1))
                d = u_p * half_w
                px = int(round(bx + d * nx))
                py = int(round(by + d * ny))
                sc = 0.55 * (1.0 - t_val) + 0.45 * abs(u_p)
                _stamp_trail(px, py, _pick_color(cols, sc), sc, t_val, abs(u_p))

    if er > 0.0:
        op = out >= 0
        if op.any():
            yy, xx = np.mgrid[0:h, 0:w]
            sx_b = int(seed) % 4
            sy_b = (int(seed) // 4) % 4
            bayer = _BAYER4[(yy + sy_b) % 4, (xx + sx_b) % 4]
            tail_f = np.clip((0.75 - pix_t) / 0.75, 0.0, 1.0)
            prob = er * (0.70 * tail_f + 0.30 * pix_u)
            eroded = op & (pix_t < 0.75) & (bayer < prob)
            out[eroded] = TRANSPARENT

        # Detached 2x2 -> 1x1 flying embers along the trailing wake
        rng = np.random.Generator(np.random.PCG64(int(seed) + 101))
        tail_samples = [s for s in samples if 0.04 <= s[4] <= 0.62]
        if tail_samples:
            n_embers = min(14, max(2, int(round(er * max(4.0, total_len * 0.28)))))
            col_2 = np.int16(cols[min(1, len(cols) - 1)])
            col_1 = np.int16(cols[-1])
            for ek in range(n_embers):
                bx, by, nx, ny, t_e = tail_samples[int(rng.integers(0, len(tail_samples)))]
                side = float(rng.choice([-1.0, 1.0]))
                lat = side * (0.5 * float(w_px) * (t_e ** 0.55) + float(rng.uniform(1.0, 3.0)))
                ex = int(round(bx + lat * nx))
                ey = int(round(by + lat * ny))
                if t_e > 0.30:
                    for dy_e in (0, 1):
                        for dx_e in (0, 1):
                            px, py = ex + dx_e, ey + dy_e
                            if 0 <= px < w and 0 <= py < h and out[py, px] < 0:
                                out[py, px] = col_2
                else:
                    if 0 <= ex < w and 0 <= ey < h and out[ey, ex] < 0:
                        out[ey, ex] = col_1

    if hot_edge:
        lead_mask = (out >= 0) & (pix_t >= 0.80) & (pix_u <= 0.65)
        out[lead_mask] = np.int16(cols[0])
        # Guarantee unbroken crisp leading tip spine in cols[0]
        lead_pts = [(int(round(s[0])), int(round(s[1]))) for s in samples if s[4] >= 0.78]
        for idx_l in range(len(lead_pts)):
            lx, ly = lead_pts[idx_l]
            if 0 <= lx < w and 0 <= ly < h:
                out[ly, lx] = np.int16(cols[0])
            if idx_l > 0:
                px0, py0 = lead_pts[idx_l - 1]
                if max(abs(lx - px0), abs(ly - py0)) > 1:
                    for bx_i, by_i in _bresenham_line(px0, py0, lx, ly):
                        if 0 <= bx_i < w and 0 <= by_i < h:
                            out[by_i, bx_i] = np.int16(cols[0])

    return out


def render_impact_flash(
    width: int,
    height: int,
    *,
    center: Tuple[float, float],
    radius: float,
    style: str = "star_burst",
    colors: Sequence[int],
    body_mask: Optional[np.ndarray] = None,
    dir_deg: float = 0.0,
) -> np.ndarray:
    """Render a punchy hit flash (`star_burst`, `white_pop`, or `rim_flare` on `body_mask`)."""
    cols = _validate_canvas_and_colors(width, height, colors)
    r_val = float(radius)
    if not math.isfinite(r_val) or r_val <= 0.0:
        raise ValueError(f"radius must be finite > 0 (got {radius!r})")
    if style not in VFX_IMPACT_FLASH_STYLES:
        raise ValueError(f"style must be one of {VFX_IMPACT_FLASH_STYLES} (got {style!r})")

    h, w = int(height), int(width)
    out = np.full((h, w), TRANSPARENT, dtype=np.int16)
    cx, cy = float(center[0]), float(center[1])
    dir_rad = math.radians(float(dir_deg))

    if style == "rim_flare":
        if body_mask is None:
            return out
        bm = np.asarray(body_mask, dtype=bool)
        if bm.shape != (h, w):
            raise ValueError(f"body_mask shape {bm.shape} does not match canvas {(h, w)}")
        if not bm.any():
            return out

        # 1px outer interior rim (4-connected to transparent) + 2nd-pixel inner rim
        pad1 = np.pad(bm, 1, constant_values=False)
        rim1 = bm & (~pad1[:-2, 1:-1] | ~pad1[2:, 1:-1] | ~pad1[1:-1, :-2] | ~pad1[1:-1, 2:])
        pad_r1 = np.pad(rim1, 1, constant_values=False)
        rim2 = bm & (~rim1) & (pad_r1[:-2, 1:-1] | pad_r1[2:, 1:-1] | pad_r1[1:-1, :-2] | pad_r1[1:-1, 2:])

        # Outward silhouette normal via 3x3 Sobel gradient on (~bm + 0.5 * rim1) so rim2
        # along straight vertical/horizontal edges inherits the exact outward normal.
        bg = np.pad((~bm).astype(np.float64) + 0.5 * rim1.astype(np.float64), 1, constant_values=1.0)
        gx = (
            (bg[:-2, 2:] + 2.0 * bg[1:-1, 2:] + bg[2:, 2:])
            - (bg[:-2, :-2] + 2.0 * bg[1:-1, :-2] + bg[2:, :-2])
        )
        gy = (
            (bg[2:, :-2] + 2.0 * bg[2:, 1:-1] + bg[2:, 2:])
            - (bg[:-2, :-2] + 2.0 * bg[:-2, 1:-1] + bg[:-2, 2:])
        )
        gnorm = np.hypot(gx, gy)
        nx = np.where(gnorm > 1e-6, gx / np.where(gnorm > 1e-6, gnorm, 1.0), 0.0)
        ny = np.where(gnorm > 1e-6, gy / np.where(gnorm > 1e-6, gnorm, 1.0), 0.0)

        yy, xx = np.mgrid[0:h, 0:w]
        lx = cx - xx.astype(np.float64)
        ly = cy - yy.astype(np.float64)
        dist = np.hypot(lx, ly)
        ux = np.where(dist > 1e-6, lx / np.where(dist > 1e-6, dist, 1.0), 0.0)
        uy = np.where(dist > 1e-6, ly / np.where(dist > 1e-6, dist, 1.0), 0.0)
        dot = np.where(dist <= 1e-6, 1.0, nx * ux + ny * uy)

        col_hot = np.int16(cols[0])
        col_mid = np.int16(cols[min(1, len(cols) - 1)])

        # Outer 1px facing rim
        hit1 = rim1 & (dist <= r_val) & ((dot > 0.05) | (dist <= 2.0))
        hot1 = hit1 & ((dot >= 0.45) | (dist <= 0.55 * r_val))
        out[hit1] = col_mid
        out[hot1] = col_hot

        # Inner 2nd-px rim accent where strongly facing center
        hit2 = rim2 & (dist <= 0.72 * r_val) & ((dot >= 0.45) | (dist <= 2.0))
        out[hit2] = col_mid
        return out

    best_score = np.full((h, w), float("inf"), dtype=np.float64)
    icx, icy = int(round(cx)), int(round(cy))

    if style == "white_pop":
        core_r = max(1.2, 0.45 * r_val)
        ring_in = max(core_r + 1.0, 0.74 * r_val)
        ring_out = max(ring_in + 1.0, r_val)
        ri = int(math.ceil(ring_out)) + 2
        for dy in range(-ri, ri + 1):
            for dx in range(-ri, ri + 1):
                px, py = icx + dx, icy + dy
                dist = math.hypot(px - cx, py - cy)
                if dist <= core_r:
                    _stamp_pixel(out, best_score, px, py, cols[0], 0.05 * (dist / max(core_r, 1e-6)))
                elif ring_in <= dist <= ring_out:
                    u = (dist - ring_in) / max(1e-6, ring_out - ring_in)
                    sc = 0.50 + 0.50 * u
                    _stamp_pixel(out, best_score, px, py, _pick_color(cols, sc), sc)
        # 4 sharp cardinal glint ticks outside the ring
        for k in range(4):
            ang = dir_rad + k * (0.5 * math.pi)
            tx = int(round(cx + (ring_out + 1.0) * math.cos(ang)))
            ty = int(round(cy + (ring_out + 1.0) * math.sin(ang)))
            _stamp_pixel(out, best_score, tx, ty, cols[0], 0.15)
        return out

    # Default: sharp asymmetric 8-point pixel star_burst
    core_r = max(1.4, min(r_val * 0.34, 4.0))
    cr_i = int(math.ceil(core_r)) + 1
    for dy in range(-cr_i, cr_i + 1):
        for dx in range(-cr_i, cr_i + 1):
            px, py = icx + dx, icy + dy
            dist = math.hypot(px - cx, py - cy)
            if dist <= core_r:
                _stamp_pixel(out, best_score, px, py, cols[0], 0.04 * (dist / max(core_r, 1e-6)))

    # 4 primary tapered spikes (longest along dir_deg)
    primary_scales = (1.15, 0.85, 0.95, 0.85)
    for k, scale in enumerate(primary_scales):
        ang = dir_rad + k * (0.5 * math.pi)
        ux, uy = math.cos(ang), math.sin(ang)
        px_n, py_n = -uy, ux
        ray_len = max(2.0, r_val * scale)
        steps = max(12, int(math.ceil(ray_len * 4.0)))
        base_hw = max(0.8, min(2.0, 0.18 * r_val))
        for i in range(steps + 1):
            u = i / float(steps)
            bx = cx + ux * (u * ray_len)
            by = cy + uy * (u * ray_len)
            hw = base_hw * (1.0 - u)
            nw = int(math.ceil(hw * 2.0))
            for j in range(-nw, nw + 1):
                v = 0.0 if nw == 0 else (j / float(nw))
                px = int(round(bx + px_n * (v * hw)))
                py = int(round(by + py_n * (v * hw)))
                sc = 0.72 * u + 0.28 * abs(v)
                _stamp_pixel(out, best_score, px, py, _pick_color(cols, sc), sc)

    # 4 secondary diagonal needle rays
    for k in range(4):
        ang = dir_rad + (0.25 + 0.5 * k) * math.pi
        ray_len = max(1.5, 0.58 * r_val)
        ex = int(round(cx + ray_len * math.cos(ang)))
        ey = int(round(cy + ray_len * math.sin(ang)))
        pts_l = _bresenham_line(icx, icy, ex, ey)
        denom = max(1, len(pts_l) - 1)
        for idx_p, (px, py) in enumerate(pts_l):
            u = idx_p / float(denom)
            sc = 0.25 + 0.75 * u
            _stamp_pixel(out, best_score, px, py, _pick_color(cols, sc), sc)

    return out


def render_shockwave(
    width: int,
    height: int,
    *,
    center: Tuple[float, float],
    rx: float,
    ry: float,
    colors: Sequence[int],
    debris: int = 4,
    ground_y: Optional[int] = None,
    allow_below_ground: bool = False,
    seed: int = 0,
) -> np.ndarray:
    """Render a flattened perspective ground shockwave ring + upward debris, clamped to `y <= ground_y`."""
    cols = _validate_canvas_and_colors(width, height, colors)
    rx_v = float(rx)
    ry_v = float(ry)
    if not (math.isfinite(rx_v) and math.isfinite(ry_v)) or rx_v <= 0.0 or ry_v <= 0.0:
        raise ValueError(f"rx and ry must be finite > 0 (got rx={rx!r}, ry={ry!r})")
    n_deb = int(debris)
    if n_deb < 0:
        raise ValueError(f"debris must be >= 0 (got {debris!r})")

    h, w = int(height), int(width)
    out = np.full((h, w), TRANSPARENT, dtype=np.int16)
    best_score = np.full((h, w), float("inf"), dtype=np.float64)
    cx, cy = float(center[0]), float(center[1])

    # Outer flattened perspective ellipse ring (1.5-2px lip, brightest on outer crest)
    steps = max(48, int(math.ceil(2.0 * math.pi * max(rx_v, ry_v) * 4.0)))
    for i in range(steps):
        theta = 2.0 * math.pi * i / float(steps)
        ct, st_v = math.cos(theta), math.sin(theta)
        # Outer rim pixel
        px_o = int(round(cx + rx_v * ct))
        py_o = int(round(cy + ry_v * st_v))
        crest_sc = 0.12 if st_v <= 0.15 else 0.45
        _stamp_pixel(out, best_score, px_o, py_o, _pick_color(cols, crest_sc), crest_sc)
        # Slightly inset thickness band
        r_in_s = 0.84
        px_i = int(round(cx + (rx_v * r_in_s) * ct))
        py_i = int(round(cy + (ry_v * r_in_s) * st_v))
        _stamp_pixel(out, best_score, px_i, py_i, _pick_color(cols, 0.72), 0.72)

    # Secondary crisp inner echo arc on upper horizon
    if rx_v >= 4.0:
        in_steps = max(24, steps // 2)
        for i in range(in_steps + 1):
            theta = math.pi + math.pi * (i / float(in_steps))
            px = int(round(cx + (0.60 * rx_v) * math.cos(theta)))
            py = int(round(cy + (0.55 * ry_v) * math.sin(theta)))
            _stamp_pixel(out, best_score, px, py, _pick_color(cols, 0.65), 0.65)

    # Deterministic upward-arcing stone/dust debris chips
    if n_deb > 0:
        rng = np.random.Generator(np.random.PCG64(int(seed) + 509))
        for k in range(n_deb):
            frac = 0.0 if n_deb == 1 else (-1.0 + 2.0 * (k / float(n_deb - 1)))
            dx_d = (frac * 0.95 + float(rng.uniform(-0.18, 0.18))) * rx_v
            dy_d = -float(rng.uniform(0.65, 2.2)) * max(2.0, ry_v)
            ex = int(round(cx + dx_d))
            ey = int(round(cy + dy_d))
            if k % 2 == 0:
                col_c = cols[0] if len(cols) == 1 else cols[min(1, len(cols) - 1)]
                for oy_c in (0, 1):
                    for ox_c in (0, 1):
                        _stamp_pixel(out, best_score, ex + ox_c, ey + oy_c, col_c, 0.42 + 0.1 * oy_c)
            else:
                _stamp_pixel(out, best_score, ex, ey, cols[-1], 0.78)

    return _apply_ground_clamp(out, ground_y, allow_below_ground)


def render_sparks(
    width: int,
    height: int,
    *,
    origin: Tuple[float, float],
    dir_deg: float,
    spread_deg: float,
    count: int,
    colors: Sequence[int],
    size: int = 2,
    length: float = 10.0,
    seed: int = 0,
) -> np.ndarray:
    """Render deterministic velocity-aligned `2x2` or `1x1` spark streaks radiating along `dir ± spread/2`."""
    cols = _validate_canvas_and_colors(width, height, colors)
    n_cnt = int(count)
    if n_cnt < 1:
        raise ValueError(f"count must be >= 1 (got {count!r})")
    sz = int(size)
    if sz not in (1, 2):
        raise ValueError(f"size must be 1 or 2 (got {size!r})")
    len_v = float(length)
    if not math.isfinite(len_v) or len_v <= 0.0:
        raise ValueError(f"length must be finite > 0 (got {length!r})")
    sp_deg = float(spread_deg)
    if not math.isfinite(sp_deg) or sp_deg < 0.0:
        raise ValueError(f"spread_deg must be finite >= 0 (got {spread_deg!r})")

    h, w = int(height), int(width)
    out = np.full((h, w), TRANSPARENT, dtype=np.int16)
    best_score = np.full((h, w), float("inf"), dtype=np.float64)
    ox, oy = float(origin[0]), float(origin[1])

    rng = np.random.Generator(np.random.PCG64(int(seed) + 733))
    for k in range(n_cnt):
        base_frac = 0.0 if n_cnt == 1 else (-0.5 + (k / float(n_cnt - 1)))
        jitter_lim = 0.15 * max(4.0, sp_deg / float(max(1, n_cnt)))
        ang_off = base_frac * sp_deg + (float(rng.uniform(-jitter_lim, jitter_lim)) if sp_deg > 0.0 else 0.0)
        if sp_deg > 0.0:
            ang_off = max(-0.5 * sp_deg, min(0.5 * sp_deg, ang_off))
        ang = math.radians(float(dir_deg) + ang_off)
        ux, uy = math.cos(ang), math.sin(ang)

        d0 = float(rng.uniform(0.10, 0.42)) * len_v
        seg_l = max(1.5, float(rng.uniform(0.28, 0.65)) * len_v)
        d1 = min(len_v * 1.15, d0 + seg_l)
        sx0, sy0 = int(round(ox + d0 * ux)), int(round(oy + d0 * uy))
        sx1, sy1 = int(round(ox + d1 * ux)), int(round(oy + d1 * uy))
        pts_l = _bresenham_line(sx0, sy0, sx1, sy1)
        denom = max(1, len(pts_l) - 1)
        for idx_p, (px, py) in enumerate(pts_l):
            # Brightest at leading head (idx_p -> denom), trailing fade toward origin
            u_tail = 1.0 - (idx_p / float(denom))
            col = _pick_color(cols, u_tail)
            _stamp_pixel(out, best_score, px, py, col, u_tail)
            if sz == 2 and (idx_p / float(denom)) >= 0.65:
                _stamp_pixel(out, best_score, px + 1, py, col, u_tail + 0.05)
                _stamp_pixel(out, best_score, px, py + 1, col, u_tail + 0.05)
                _stamp_pixel(out, best_score, px + 1, py + 1, _pick_color(cols, min(1.0, u_tail + 0.2)), u_tail + 0.12)

    return out


# ---------------------------------------------------------------------------
# .patch VFX Directive Parser & Shared Execution Helpers
# ---------------------------------------------------------------------------


def _perr(lineno: int, code: str, detail: str):
    from .anatomy import PatchError

    return PatchError(f"line {lineno} [{code}]: {detail}", code=code)


def _merge_comma_tokens(toks: Sequence[str]) -> List[str]:
    merged: List[str] = []
    for tok in toks:
        if merged and (merged[-1].endswith(",") or tok.startswith(",")):
            merged[-1] = merged[-1] + tok
        else:
            merged.append(tok)
    return merged


def _parse_pair(raw: str, lineno: int, what: str) -> Tuple[float, float]:
    parts = [s.strip() for s in raw.split(",")]
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise _perr(lineno, "invalid-patch-syntax", f"expected X,Y for {what} (got {raw!r})")
    try:
        x, y = float(parts[0]), float(parts[1])
    except ValueError as exc:
        raise _perr(lineno, "invalid-patch-syntax", f"invalid numbers in {what}: {raw!r}") from exc
    if not (math.isfinite(x) and math.isfinite(y)):
        raise _perr(lineno, "invalid-patch-syntax", f"non-finite coordinates in {what}: {raw!r}")
    return (x, y)


def _parse_float(raw: str, lineno: int, what: str) -> float:
    try:
        v = float(raw)
    except ValueError as exc:
        raise _perr(lineno, "invalid-patch-syntax", f"invalid number for {what}: {raw!r}") from exc
    if not math.isfinite(v):
        raise _perr(lineno, "invalid-patch-syntax", f"non-finite number for {what}: {raw!r}")
    return v


def _parse_int(raw: str, lineno: int, what: str) -> int:
    try:
        return int(raw)
    except ValueError as exc:
        raise _perr(lineno, "invalid-patch-syntax", f"invalid integer for {what}: {raw!r}") from exc


def _parse_coord_pair(
    raw: str,
    lineno: int,
    what: str,
    *,
    frame_id: Optional[str] = None,
    anchors_data: Optional[Dict[str, Any]] = None,
    ground_y: Optional[int] = None,
) -> Tuple[float, float]:
    if "@" not in raw:
        return _parse_pair(raw, lineno, what)
    from .anchors import resolve_anchor_token
    from .anatomy import SpecError

    try:
        return resolve_anchor_token(
            raw,
            frame_id=frame_id or "",
            anchors_data=anchors_data,
            ground_y=ground_y,
        )
    except SpecError as exc:
        code = "unknown-anchor-reference" if exc.code == "unknown-anchor-reference" else "invalid-patch-syntax"
        raise _perr(lineno, code, str(exc)) from exc


def _parse_color_list(raw: str, n_palette: int, lineno: int) -> Tuple[int, ...]:
    items = [s.strip() for s in raw.split(",")]
    if not items or any(not s for s in items):
        raise _perr(lineno, "invalid-patch-syntax", f"invalid palette color list {raw!r}")
    out: List[int] = []
    for ch in items:
        if len(ch) == 1:
            if ch in (".", "~"):
                raise _perr(
                    lineno,
                    "invalid-patch-syntax",
                    f"{ch!r} is not a valid opaque palette character (expected single char from {CHARSET[:n_palette]!r})",
                )
            pos = CHARSET.find(ch)
            if pos < 0 or pos >= n_palette:
                raise _perr(
                    lineno,
                    "invalid-patch-syntax",
                    f"{ch!r} is not a palette color (palette has {n_palette}: {CHARSET[:n_palette]!r})",
                )
            out.append(pos)
        elif ch.isascii() and ch.isdigit():
            pos = int(ch)
            if pos < 0 or pos >= n_palette:
                raise _perr(
                    lineno,
                    "invalid-patch-syntax",
                    f"palette index {pos} out of range (palette has {n_palette} colors: 0..{n_palette - 1})",
                )
            out.append(pos)
        else:
            raise _perr(
                lineno,
                "invalid-patch-syntax",
                f"{ch!r} is not a valid opaque palette character or index (expected char from {CHARSET[:n_palette]!r} or 0..{n_palette - 1})",
            )
    return tuple(out)


def parse_vfx_command(
    cmd: str,
    n_palette: int,
    lineno: int,
    *,
    frame_id: Optional[str] = None,
    anchors_data: Optional[Dict[str, Any]] = None,
    ground_y: Optional[int] = None,
    clamp_ground_y: Optional[int] = None,
    prev_frame_ids: Sequence[str] = (),
) -> ParsedVfxCommand:
    """Parse one VFX `.patch` command into a validated `ParsedVfxCommand`."""
    toks = _merge_comma_tokens(cmd.strip().split())
    if not toks or toks[0] not in VFX_CMD_NAMES:
        raise _perr(lineno, "invalid-patch-syntax", f"unrecognized VFX command {cmd!r}")
    kind = toks[0]

    if kind == "vfx_clear":
        layer: Optional[str] = None
        part: Optional[str] = None
        segment: Optional[str] = None
        target_id: Optional[str] = None
        idx = 1
        while idx < len(toks):
            t = toks[idx]
            if t in ("layer", "part", "segment", "seg"):
                if idx + 1 >= len(toks):
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_clear '{t}' requires an identifier")
                val = toks[idx + 1]
                if t == "layer":
                    if layer is not None:
                        raise _perr(lineno, "invalid-patch-syntax", "duplicate 'layer' on vfx_clear")
                    layer = val
                elif t == "part":
                    if part is not None:
                        raise _perr(lineno, "invalid-patch-syntax", "duplicate 'part' on vfx_clear")
                    part = val
                else:
                    if segment is not None:
                        raise _perr(lineno, "invalid-patch-syntax", "duplicate 'segment' on vfx_clear")
                    segment = val
                idx += 2
            elif target_id is None and layer is None and part is None and segment is None and not t.startswith("-"):
                target_id = t
                idx += 1
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on vfx_clear")
        return ParsedVfxCommand(
            kind=kind,
            params={},
            layer=layer,
            part=part,
            segment=segment,
            target_id=target_id,
        )

    if len(toks) < 2:
        raise _perr(lineno, "invalid-patch-syntax", f"{kind} requires initial coordinates")

    params: Dict[str, Any] = {}
    colors: Optional[Tuple[int, ...]] = None
    layer = None
    part = None
    segment = None
    over = False

    def _coord(raw_tok: str, what: str) -> Tuple[float, float]:
        return _parse_coord_pair(
            raw_tok,
            lineno,
            what,
            frame_id=frame_id,
            anchors_data=anchors_data,
            ground_y=ground_y,
        )

    trail_point_tokens: List[str] = []
    if kind == "vfx_trail":
        trail_kws = {
            "frames",
            "width",
            "colors",
            "erode",
            "hot_edge",
            "--hot-edge",
            "no_hot_edge",
            "seed",
            "layer",
            "part",
            "segment",
            "seg",
            "--over",
        }
        idx = 1
        while idx < len(toks) and toks[idx] not in trail_kws:
            trail_point_tokens.append(toks[idx])
            idx += 1
        if not trail_point_tokens:
            raise _perr(lineno, "invalid-patch-syntax", "vfx_trail requires an @anchor or coordinate points")
    elif kind in ("vfx_swoosh", "vfx_speed_lines"):
        params["p0"] = _coord(toks[1], "p0")
        idx = 2
    elif kind == "vfx_sparks":
        params["origin"] = _coord(toks[1], "origin")
        idx = 2
    else:
        params["center"] = _coord(toks[1], "center")
        idx = 2

    def _need_arg(kw: str, pos: int) -> str:
        if pos + 1 >= len(toks):
            raise _perr(lineno, "invalid-patch-syntax", f"{kind} '{kw}' requires a value")
        return toks[pos + 1]

    while idx < len(toks):
        t = toks[idx]
        if t == "--over":
            over = True
            idx += 1
        elif t == "layer":
            if layer is not None:
                raise _perr(lineno, "invalid-patch-syntax", f"duplicate 'layer' on {kind}")
            layer = _need_arg("layer", idx)
            idx += 2
        elif t == "part":
            if part is not None:
                raise _perr(lineno, "invalid-patch-syntax", f"duplicate 'part' on {kind}")
            part = _need_arg("part", idx)
            idx += 2
        elif t in ("segment", "seg"):
            if segment is not None:
                raise _perr(lineno, "invalid-patch-syntax", f"duplicate 'segment' on {kind}")
            segment = _need_arg(t, idx)
            idx += 2
        elif t == "colors":
            colors = _parse_color_list(_need_arg("colors", idx), n_palette, lineno)
            idx += 2
        elif kind == "vfx_smear_arc":
            if t == "r":
                r_v = _parse_float(_need_arg("r", idx), lineno, "radius")
                if r_v <= 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_arc radius must be > 0 (got {r_v})")
                params["radius"] = r_v
                idx += 2
            elif t == "from":
                params["angle0_deg"] = _parse_float(_need_arg("from", idx), lineno, "from angle")
                idx += 2
            elif t == "to":
                params["angle1_deg"] = _parse_float(_need_arg("to", idx), lineno, "to angle")
                idx += 2
            elif t == "thickness":
                th = _parse_int(_need_arg("thickness", idx), lineno, "thickness")
                if th < 1:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_arc thickness must be >= 1 (got {th})")
                params["thickness"] = th
                idx += 2
            elif t == "style":
                sv = _need_arg("style", idx)
                if sv not in VFX_SMEAR_ARC_STYLES:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_arc style must be one of {VFX_SMEAR_ARC_STYLES} (got {sv!r})")
                params["style"] = sv
                idx += 2
            elif t == "inner_radius":
                ir_v = _parse_float(_need_arg("inner_radius", idx), lineno, "inner_radius")
                if ir_v < 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_arc inner_radius must be >= 0 (got {ir_v})")
                params["inner_radius"] = ir_v
                idx += 2
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")
        elif kind == "vfx_smear_fan":
            if t == "r_in":
                ri_v = _parse_float(_need_arg("r_in", idx), lineno, "r_in")
                if ri_v < 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_fan r_in must be >= 0 (got {ri_v})")
                params["r_in"] = ri_v
                idx += 2
            elif t == "r_out":
                ro_v = _parse_float(_need_arg("r_out", idx), lineno, "r_out")
                if ro_v <= 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_fan r_out must be > 0 (got {ro_v})")
                params["r_out"] = ro_v
                idx += 2
            elif t == "from":
                params["angle0_deg"] = _parse_float(_need_arg("from", idx), lineno, "from angle")
                idx += 2
            elif t == "to":
                params["angle1_deg"] = _parse_float(_need_arg("to", idx), lineno, "to angle")
                idx += 2
            elif t == "style":
                sv = _need_arg("style", idx)
                if sv not in VFX_SMEAR_FAN_STYLES:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_fan style must be one of {VFX_SMEAR_FAN_STYLES} (got {sv!r})")
                params["style"] = sv
                idx += 2
            elif t == "serration":
                sn = _parse_int(_need_arg("serration", idx), lineno, "serration")
                if sn < 1:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_fan serration must be >= 1 (got {sn})")
                params["serration"] = sn
                idx += 2
            elif t == "taper":
                tp_v = _parse_float(_need_arg("taper", idx), lineno, "taper")
                if tp_v <= 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_fan taper must be > 0 (got {tp_v})")
                params["taper_power"] = tp_v
                idx += 2
            elif t == "erode":
                er_v = _parse_float(_need_arg("erode", idx), lineno, "erode")
                if er_v < 0.0 or er_v > 1.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_smear_fan erode must be in [0.0, 1.0] (got {er_v})")
                params["erode"] = er_v
                idx += 2
            elif t in ("hot_edge", "--hot-edge"):
                params["hot_edge"] = True
                idx += 1
            elif t == "seed":
                sd_v = _parse_int(_need_arg("seed", idx), lineno, "seed")
                if sd_v < 0:
                    raise _perr(lineno, "invalid-patch-syntax", f"{kind} seed must be >= 0 (got {sd_v})")
                params["seed"] = sd_v
                idx += 2
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")
        elif kind == "vfx_swoosh":
            if t == "to":
                params["p1"] = _coord(_need_arg("to", idx), "p1")
                idx += 2
            elif t == "via":
                params["ctrl"] = _coord(_need_arg("via", idx), "ctrl")
                idx += 2
            elif t == "width":
                wp = _parse_int(_need_arg("width", idx), lineno, "width")
                if wp < 1:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_swoosh width must be >= 1 (got {wp})")
                params["width_px"] = wp
                idx += 2
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")
        elif kind == "vfx_speed_lines":
            if t == "to":
                params["p1"] = _coord(_need_arg("to", idx), "p1")
                idx += 2
            elif t == "count":
                cn = _parse_int(_need_arg("count", idx), lineno, "count")
                if cn < 1:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_speed_lines count must be >= 1 (got {cn})")
                params["count"] = cn
                idx += 2
            elif t == "spread":
                sp_v = _parse_float(_need_arg("spread", idx), lineno, "spread")
                if sp_v < 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_speed_lines spread must be >= 0 (got {sp_v})")
                params["spread"] = sp_v
                idx += 2
            elif t == "seed":
                sd_v = _parse_int(_need_arg("seed", idx), lineno, "seed")
                if sd_v < 0:
                    raise _perr(lineno, "invalid-patch-syntax", f"{kind} seed must be >= 0 (got {sd_v})")
                params["seed"] = sd_v
                idx += 2
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")
        elif kind == "vfx_impact":
            if t == "r":
                r_v = _parse_float(_need_arg("r", idx), lineno, "radius")
                if r_v <= 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_impact radius must be > 0 (got {r_v})")
                params["radius"] = r_v
                idx += 2
            elif t == "rays":
                rn = _parse_int(_need_arg("rays", idx), lineno, "rays")
                if rn < 1:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_impact rays must be >= 1 (got {rn})")
                params["rays"] = rn
                idx += 2
            elif t == "style":
                sv = _need_arg("style", idx)
                if sv not in VFX_IMPACT_STYLES:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_impact style must be one of {VFX_IMPACT_STYLES} (got {sv!r})")
                params["style"] = sv
                idx += 2
            elif t == "angle":
                params["angle_deg"] = _parse_float(_need_arg("angle", idx), lineno, "angle")
                idx += 2
            elif t == "seed":
                sd_v = _parse_int(_need_arg("seed", idx), lineno, "seed")
                if sd_v < 0:
                    raise _perr(lineno, "invalid-patch-syntax", f"{kind} seed must be >= 0 (got {sd_v})")
                params["seed"] = sd_v
                idx += 2
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")
        elif kind == "vfx_dust":
            if t == "r":
                r_v = _parse_float(_need_arg("r", idx), lineno, "radius")
                if r_v <= 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_dust radius must be > 0 (got {r_v})")
                params["radius"] = r_v
                idx += 2
            elif t == "dir":
                dv = _need_arg("dir", idx)
                if dv not in VFX_DUST_DIRECTIONS:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_dust dir must be one of {VFX_DUST_DIRECTIONS} (got {dv!r})")
                params["direction"] = dv
                idx += 2
            elif t == "seed":
                sd_v = _parse_int(_need_arg("seed", idx), lineno, "seed")
                if sd_v < 0:
                    raise _perr(lineno, "invalid-patch-syntax", f"{kind} seed must be >= 0 (got {sd_v})")
                params["seed"] = sd_v
                idx += 2
            elif t == "style":
                sv = _need_arg("style", idx)
                if sv not in VFX_DUST_STYLES:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_dust style must be one of {VFX_DUST_STYLES} (got {sv!r})")
                params["style"] = sv
                idx += 2
            elif t == "--allow-below-ground":
                params["allow_below_ground"] = True
                idx += 1
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")
        elif kind == "vfx_trail":
            if t == "frames":
                kf = _parse_int(_need_arg("frames", idx), lineno, "frames")
                if kf < 1:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_trail frames must be >= 1 (got {kf})")
                params["frames"] = kf
                idx += 2
            elif t == "width":
                wp = _parse_int(_need_arg("width", idx), lineno, "width")
                if wp < 1:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_trail width must be >= 1 (got {wp})")
                params["width_px"] = wp
                idx += 2
            elif t == "erode":
                er_v = _parse_float(_need_arg("erode", idx), lineno, "erode")
                if er_v < 0.0 or er_v > 1.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_trail erode must be in [0.0, 1.0] (got {er_v})")
                params["erode"] = er_v
                idx += 2
            elif t in ("hot_edge", "--hot-edge"):
                params["hot_edge"] = True
                idx += 1
            elif t == "no_hot_edge":
                params["hot_edge"] = False
                idx += 1
            elif t == "seed":
                sd_v = _parse_int(_need_arg("seed", idx), lineno, "seed")
                if sd_v < 0:
                    raise _perr(lineno, "invalid-patch-syntax", f"{kind} seed must be >= 0 (got {sd_v})")
                params["seed"] = sd_v
                idx += 2
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")
        elif kind == "vfx_impact_flash":
            if t == "r":
                r_v = _parse_float(_need_arg("r", idx), lineno, "radius")
                if r_v <= 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_impact_flash radius must be > 0 (got {r_v})")
                params["radius"] = r_v
                idx += 2
            elif t == "style":
                sv = _need_arg("style", idx)
                if sv not in VFX_IMPACT_FLASH_STYLES:
                    raise _perr(
                        lineno,
                        "invalid-patch-syntax",
                        f"vfx_impact_flash style must be one of {VFX_IMPACT_FLASH_STYLES} (got {sv!r})",
                    )
                params["style"] = sv
                idx += 2
            elif t == "dir":
                params["dir_deg"] = _parse_float(_need_arg("dir", idx), lineno, "dir")
                idx += 2
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")
        elif kind == "vfx_shockwave":
            if t == "rx":
                rx_v = _parse_float(_need_arg("rx", idx), lineno, "rx")
                if rx_v <= 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_shockwave rx must be > 0 (got {rx_v})")
                params["rx"] = rx_v
                idx += 2
            elif t == "ry":
                ry_v = _parse_float(_need_arg("ry", idx), lineno, "ry")
                if ry_v <= 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_shockwave ry must be > 0 (got {ry_v})")
                params["ry"] = ry_v
                idx += 2
            elif t == "debris":
                dn = _parse_int(_need_arg("debris", idx), lineno, "debris")
                if dn < 0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_shockwave debris must be >= 0 (got {dn})")
                params["debris"] = dn
                idx += 2
            elif t == "seed":
                sd_v = _parse_int(_need_arg("seed", idx), lineno, "seed")
                if sd_v < 0:
                    raise _perr(lineno, "invalid-patch-syntax", f"{kind} seed must be >= 0 (got {sd_v})")
                params["seed"] = sd_v
                idx += 2
            elif t == "--allow-below-ground":
                params["allow_below_ground"] = True
                idx += 1
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")
        elif kind == "vfx_sparks":
            if t == "dir":
                params["dir_deg"] = _parse_float(_need_arg("dir", idx), lineno, "dir")
                idx += 2
            elif t == "spread":
                sp_v = _parse_float(_need_arg("spread", idx), lineno, "spread")
                if sp_v < 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_sparks spread must be >= 0 (got {sp_v})")
                params["spread_deg"] = sp_v
                idx += 2
            elif t == "count":
                cn = _parse_int(_need_arg("count", idx), lineno, "count")
                if cn < 1:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_sparks count must be >= 1 (got {cn})")
                params["count"] = cn
                idx += 2
            elif t == "size":
                sz = _parse_int(_need_arg("size", idx), lineno, "size")
                if sz not in (1, 2):
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_sparks size must be 1 or 2 (got {sz})")
                params["size"] = sz
                idx += 2
            elif t in ("len", "length"):
                lv = _parse_float(_need_arg(t, idx), lineno, "len")
                if lv <= 0.0:
                    raise _perr(lineno, "invalid-patch-syntax", f"vfx_sparks len must be > 0 (got {lv})")
                params["length"] = lv
                idx += 2
            elif t == "seed":
                sd_v = _parse_int(_need_arg("seed", idx), lineno, "seed")
                if sd_v < 0:
                    raise _perr(lineno, "invalid-patch-syntax", f"{kind} seed must be >= 0 (got {sd_v})")
                params["seed"] = sd_v
                idx += 2
            else:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {t!r} on {kind}")

    if kind == "vfx_trail":
        k_frames = int(params.pop("frames", 3))
        if len(trail_point_tokens) == 1 and "@" in trail_point_tokens[0]:
            pt_tok = trail_point_tokens[0]
            cur_pt = _coord(pt_tok, "anchor")
            trail_pts: List[Tuple[float, float]] = []
            if k_frames > 1 and prev_frame_ids:
                from .anchors import resolve_anchor_token
                from .anatomy import SpecError

                for pfid in prev_frame_ids[-(k_frames - 1) :]:
                    try:
                        p_xy = resolve_anchor_token(
                            pt_tok,
                            frame_id=pfid,
                            anchors_data=anchors_data,
                            ground_y=ground_y,
                        )
                        trail_pts.append(p_xy)
                    except SpecError:
                        continue
            trail_pts.append(cur_pt)
            if len(trail_pts) == 1 and anchors_data is not None and frame_id:
                m_an = _RE_ANCHOR_NAME.match(pt_tok.strip())
                if m_an:
                    anc_name = m_an.group(1)
                    f_entry = (anchors_data.get("frames") or {}).get(frame_id)
                    pt_meta = (f_entry.get("points") or {}).get(anc_name) if isinstance(f_entry, dict) else None
                    if isinstance(pt_meta, dict):
                        vx = float(pt_meta.get("vx", 0.0))
                        vy = float(pt_meta.get("vy", 0.0))
                        if math.hypot(vx, vy) > 1e-6:
                            trail_pts = [(cur_pt[0] - vx, cur_pt[1] - vy), cur_pt]
            params["points"] = trail_pts
        elif len(trail_point_tokens) >= 2:
            params["points"] = [_coord(pt_t, f"point[{pi}]") for pi, pt_t in enumerate(trail_point_tokens)]
        else:
            raise _perr(
                lineno,
                "invalid-patch-syntax",
                "vfx_trail requires an @anchor token or at least 2 X,Y coordinate points",
            )

    if kind in ("vfx_dust", "vfx_shockwave") and clamp_ground_y is not None:
        params["ground_y"] = int(clamp_ground_y)

    if colors is None:
        raise _perr(lineno, "invalid-patch-syntax", f"{kind} requires 'colors C1,C2,...'")
    req_by_kind = {
        "vfx_smear_arc": ("center", "radius", "angle0_deg", "angle1_deg"),
        "vfx_smear_fan": ("center", "r_in", "r_out", "angle0_deg", "angle1_deg"),
        "vfx_swoosh": ("p0", "p1"),
        "vfx_speed_lines": ("p0", "p1"),
        "vfx_impact": ("center", "radius"),
        "vfx_dust": ("center", "radius"),
        "vfx_trail": ("points",),
        "vfx_impact_flash": ("center", "radius"),
        "vfx_shockwave": ("center", "rx", "ry"),
        "vfx_sparks": ("origin", "dir_deg", "spread_deg", "count"),
    }
    for req_k in req_by_kind[kind]:
        if req_k not in params:
            raise _perr(lineno, "invalid-patch-syntax", f"{kind} missing required parameter {req_k!r}")
    if kind == "vfx_smear_fan" and float(params["r_in"]) >= float(params["r_out"]):
        raise _perr(
            lineno,
            "invalid-patch-syntax",
            f"vfx_smear_fan requires r_in < r_out (got r_in={params['r_in']}, r_out={params['r_out']})",
        )
    if kind == "vfx_smear_arc" and "inner_radius" in params and float(params["inner_radius"]) >= float(params["radius"]):
        raise _perr(
            lineno,
            "invalid-patch-syntax",
            f"vfx_smear_arc requires inner_radius < radius (got {params['inner_radius']} vs {params['radius']})",
        )

    return ParsedVfxCommand(
        kind=kind,
        params=params,
        colors=colors,
        layer=layer,
        part=part,
        segment=segment,
        over=over,
    )


def render_vfx_from_params(
    primitive: str,
    width: int,
    height: int,
    params: Dict[str, Any],
    colors: Sequence[int],
    *,
    body_mask: Optional[np.ndarray] = None,
    clamp_ground_y: Optional[int] = None,
) -> np.ndarray:
    """Render any VFX primitive by short name."""
    if primitive == "smear_arc":
        return render_smear_arc(
            width,
            height,
            center=tuple(params["center"]),
            radius=float(params["radius"]),
            angle0_deg=float(params["angle0_deg"]),
            angle1_deg=float(params["angle1_deg"]),
            thickness=int(params.get("thickness", 2)),
            colors=colors,
            style=str(params.get("style", "smooth")),
            inner_radius=float(params["inner_radius"]) if params.get("inner_radius") is not None else None,
        )
    if primitive == "smear_fan":
        return render_smear_fan(
            width,
            height,
            center=tuple(params["center"]),
            r_in=float(params["r_in"]),
            r_out=float(params["r_out"]),
            angle0_deg=float(params["angle0_deg"]),
            angle1_deg=float(params["angle1_deg"]),
            colors=colors,
            style=str(params.get("style", "serrated")),
            serration=int(params.get("serration", 4)),
            taper_power=float(params.get("taper_power", 0.65)),
            erode=float(params.get("erode", 0.0)),
            hot_edge=bool(params.get("hot_edge", False)),
            seed=int(params.get("seed", 0)),
        )
    if primitive == "swoosh":
        ctrl = tuple(params["ctrl"]) if params.get("ctrl") is not None else None
        return render_swoosh(
            width,
            height,
            p0=tuple(params["p0"]),
            p1=tuple(params["p1"]),
            ctrl=ctrl,
            width_px=int(params.get("width_px", 2)),
            colors=colors,
        )
    if primitive == "speed_lines":
        return render_speed_lines(
            width,
            height,
            p0=tuple(params["p0"]),
            p1=tuple(params["p1"]),
            count=int(params.get("count", 4)),
            spread=float(params.get("spread", 6.0)),
            colors=colors,
            seed=int(params.get("seed", 0)),
        )
    if primitive == "impact":
        return render_impact_burst(
            width,
            height,
            center=tuple(params["center"]),
            radius=float(params["radius"]),
            rays=int(params.get("rays", 6)),
            colors=colors,
            style=str(params.get("style", "rays")),
            angle_deg=float(params.get("angle_deg", 0.0)),
            seed=int(params.get("seed", 0)),
        )
    if primitive == "dust":
        eff_gy = clamp_ground_y if clamp_ground_y is not None else params.get("ground_y")
        return render_dust_puff(
            width,
            height,
            center=tuple(params["center"]),
            radius=float(params["radius"]),
            direction=str(params.get("direction", "radial")),
            colors=colors,
            seed=int(params.get("seed", 0)),
            style=str(params.get("style", "clump")),
            ground_y=int(eff_gy) if eff_gy is not None else None,
            allow_below_ground=bool(params.get("allow_below_ground", False)),
        )
    if primitive == "trail":
        return render_vfx_trail(
            width,
            height,
            points=params["points"],
            width_px=int(params.get("width_px", 4)),
            colors=colors,
            erode=float(params.get("erode", 0.0)),
            hot_edge=bool(params.get("hot_edge", True)),
            seed=int(params.get("seed", 0)),
        )
    if primitive == "impact_flash":
        return render_impact_flash(
            width,
            height,
            center=tuple(params["center"]),
            radius=float(params["radius"]),
            style=str(params.get("style", "star_burst")),
            colors=colors,
            body_mask=body_mask,
            dir_deg=float(params.get("dir_deg", 0.0)),
        )
    if primitive == "shockwave":
        eff_gy = clamp_ground_y if clamp_ground_y is not None else params.get("ground_y")
        return render_shockwave(
            width,
            height,
            center=tuple(params["center"]),
            rx=float(params["rx"]),
            ry=float(params["ry"]),
            colors=colors,
            debris=int(params.get("debris", 4)),
            ground_y=int(eff_gy) if eff_gy is not None else None,
            allow_below_ground=bool(params.get("allow_below_ground", False)),
            seed=int(params.get("seed", 0)),
        )
    if primitive == "sparks":
        return render_sparks(
            width,
            height,
            origin=tuple(params["origin"]),
            dir_deg=float(params["dir_deg"]),
            spread_deg=float(params["spread_deg"]),
            count=int(params["count"]),
            colors=colors,
            size=int(params.get("size", 2)),
            length=float(params.get("length", 10.0)),
            seed=int(params.get("seed", 0)),
        )
    raise ValueError(f"unknown VFX primitive {primitive!r}; expected one of {VFX_PRIMITIVES}")


def render_vfx_command(
    parsed: ParsedVfxCommand,
    width: int,
    height: int,
    *,
    body_mask: Optional[np.ndarray] = None,
    clamp_ground_y: Optional[int] = None,
) -> np.ndarray:
    """Render a `ParsedVfxCommand` (non-clear) to an `(H, W)` int16 grid."""
    prim = _PRIM_FROM_CMD.get(parsed.kind)
    if prim is None:
        raise ValueError(f"cannot render VFX command {parsed.kind!r}")
    return render_vfx_from_params(
        prim,
        width,
        height,
        parsed.params,
        parsed.colors,
        body_mask=body_mask,
        clamp_ground_y=clamp_ground_y,
    )


def apply_flat_vfx(
    g: Grid,
    parsed: ParsedVfxCommand,
    *,
    lineno: int = 0,
    base_lineage: Optional[Any] = None,
    op_table: Optional[Any] = None,
    frame_id: str = "f0",
    source_file: str = "patch",
    motion_op_id: Optional[str] = None,
    canonical_cmd: Optional[str] = None,
    body_mask: Optional[np.ndarray] = None,
    clamp_ground_y: Optional[int] = None,
) -> int:
    """Execute a parsed VFX directive on a flat `Grid` (plus optional `PixelLineageLayer`)."""
    from .provenance import LINEAGE_VFX_SMEAR

    if parsed.layer is not None or parsed.part is not None or parsed.segment is not None or parsed.target_id is not None:
        raise _perr(
            lineno,
            "invalid-patch-syntax",
            f"'{parsed.kind}' layer/part/segment targets require an anatomy.json or layers.json spec",
        )

    cmd_str = canonical_cmd or parsed.kind
    if parsed.kind == "vfx_clear":
        if base_lineage is None:
            return 0
        clr_mask = (base_lineage.lineage_class == LINEAGE_VFX_SMEAR) & (g.data >= 0)
        if not clr_mask.any():
            return 0
        ys, xs = np.nonzero(clr_mask)
        g.data[clr_mask] = TRANSPARENT
        writes = [(int(x), int(y), TRANSPARENT, -1, False) for y, x in zip(ys.tolist(), xs.tolist())]
        if op_table is not None:
            oid = op_table.record(
                frame_id=frame_id,
                source_file=source_file,
                line_no=lineno,
                op_kind="vfx_clear",
                canonical_cmd=cmd_str,
                affected_px=len(writes),
                motion_op_id=motion_op_id,
            )
            base_lineage.apply_paint_cells(writes, oid)
        return len(writes)

    eff_body_mask = body_mask
    if eff_body_mask is None and parsed.kind == "vfx_impact_flash":
        eff_body_mask = _compute_flat_body_mask(g, base_lineage)
    vfx_arr = render_vfx_command(
        parsed,
        g.width,
        g.height,
        body_mask=eff_body_mask,
        clamp_ground_y=clamp_ground_y,
    )
    ys, xs = np.nonzero(vfx_arr >= 0)
    writes: List[Tuple[int, int, int, int, bool]] = []
    for py, px in zip(ys.tolist(), xs.tolist()):
        c_old = int(g.data[py, px])
        is_vfx_old = bool(base_lineage is not None and int(base_lineage.lineage_class[py, px]) == LINEAGE_VFX_SMEAR)
        if c_old >= 0 and not is_vfx_old and not parsed.over:
            continue
        col = int(vfx_arr[py, px])
        g.data[py, px] = col
        writes.append((int(px), int(py), col, -1, is_vfx_old))

    if writes and base_lineage is not None and op_table is not None:
        oid = op_table.record(
            frame_id=frame_id,
            source_file=source_file,
            line_no=lineno,
            op_kind="vfx_smear",
            canonical_cmd=cmd_str,
            affected_px=len(writes),
            motion_op_id=motion_op_id,
            params={"primitive": _PRIM_FROM_CMD[parsed.kind]},
        )
        base_lineage.apply_paint_cells(writes, oid, vfx_smear=True)
    return len(writes)


def apply_m1_vfx(
    st: Any,
    anat: Any,
    parsed: ParsedVfxCommand,
    *,
    lineno: int = 0,
    op_table: Optional[Any] = None,
    cur_frame_id: str = "f0",
    source_file: str = "patch",
    active_own: Optional[int] = None,
    motion_op_id: Optional[str] = None,
    canonical_cmd: Optional[str] = None,
    body_mask: Optional[np.ndarray] = None,
    clamp_ground_y: Optional[int] = None,
) -> int:
    """Execute a parsed VFX directive on an M1 `M1FrameState` with strict `ephemeral_vfx` validation."""
    from .anatomy import PART_NONE, PROV_EMPTY, PROV_NEWLY_PAINTED

    if parsed.layer is not None or parsed.segment is not None:
        raise _perr(
            lineno,
            "layer-directive-in-flat-mode",
            "'layer'/'segment' target on VFX command is only valid when layers.json is configured",
        )

    eph_parts = [pname for pname, pdef in anat.parts.items() if pdef.ephemeral_vfx]
    if not eph_parts:
        raise _perr(
            lineno,
            "missing-ephemeral-vfx-target",
            f"'{parsed.kind}' requires an anatomy part declared with ephemeral_vfx=true",
        )

    cmd_str = canonical_cmd or parsed.kind
    lin = st.lineage

    if parsed.kind == "vfx_clear":
        explicit_p = parsed.part or parsed.target_id
        if explicit_p is not None:
            if explicit_p not in anat.part_to_idx:
                raise _perr(lineno, "unknown-part-in-patch", f"unknown part {explicit_p!r} on vfx_clear")
            if not anat.parts[explicit_p].ephemeral_vfx:
                raise _perr(
                    lineno,
                    "non-ephemeral-vfx-target",
                    f"vfx_clear part {explicit_p!r} is not declared with ephemeral_vfx=true",
                )
            target_parts = [explicit_p]
        else:
            target_parts = list(eph_parts)

        target_idxs = {anat.part_to_idx[p] for p in target_parts}
        clr_mask = (st.grid.data >= 0) & np.isin(st.part_grid, list(target_idxs))
        if not clr_mask.any():
            return 0

        ys, xs = np.nonzero(clr_mask)
        writes: List[Tuple[int, int, int, int, bool]] = []
        for py, px in zip(ys.tolist(), xs.tolist()):
            st.grid.data[py, px] = TRANSPARENT
            st.part_grid[py, px] = PART_NONE
            st.prov[py, px] = PROV_EMPTY
            st.origin_coord[py, px] = (-1, -1)
            st.vacated_coords.discard((int(px), int(py)))
            st.vacated_exposed.discard((int(px), int(py)))
            writes.append((int(px), int(py), TRANSPARENT, PART_NONE, False))
        for tp in target_parts:
            st.rigid[tp] = False
            if tp in st.rotations:
                st.rotations[tp].canonical_base_dirty = True

        if lin is not None and op_table is not None and writes:
            oid = op_table.record(
                frame_id=cur_frame_id,
                source_file=source_file,
                line_no=lineno,
                op_kind="vfx_clear",
                canonical_cmd=cmd_str,
                part=(target_parts[0] if len(target_parts) == 1 else None),
                affected_px=len(writes),
                motion_op_id=motion_op_id,
            )
            lin.apply_paint_cells(writes, oid)
        return len(writes)

    if parsed.part is not None:
        if parsed.part not in anat.part_to_idx:
            raise _perr(lineno, "unknown-part-in-patch", f"unknown part {parsed.part!r} on {parsed.kind}")
        if not anat.parts[parsed.part].ephemeral_vfx:
            raise _perr(
                lineno,
                "non-ephemeral-vfx-target",
                f"{parsed.kind} part {parsed.part!r} is not declared with ephemeral_vfx=true",
            )
        target_part = parsed.part
    elif active_own is not None and anat.parts[anat.part_names[active_own]].ephemeral_vfx:
        target_part = anat.part_names[active_own]
    elif len(eph_parts) == 1:
        target_part = eph_parts[0]
    else:
        raise _perr(
            lineno,
            "ambiguous-ephemeral-vfx-target",
            f"multiple ephemeral_vfx parts exist ({eph_parts}); pass 'part <id>' on {parsed.kind}",
        )

    pidx = anat.part_to_idx[target_part]
    eff_body_mask = body_mask
    if eff_body_mask is None and parsed.kind == "vfx_impact_flash":
        eff_body_mask = _compute_m1_body_mask(st, anat)
    vfx_arr = render_vfx_command(
        parsed,
        st.width,
        st.height,
        body_mask=eff_body_mask,
        clamp_ground_y=clamp_ground_y,
    )
    ys, xs = np.nonzero(vfx_arr >= 0)
    writes = []
    for py, px in zip(ys.tolist(), xs.tolist()):
        c_old = int(st.grid.data[py, px])
        p_old = int(st.part_grid[py, px])
        if c_old >= 0 and p_old != pidx and not parsed.over:
            continue
        col = int(vfx_arr[py, px])
        same_part = (c_old >= 0) and (p_old == pidx)
        if c_old >= 0 and p_old >= 0 and p_old != pidx:
            old_name = anat.part_names[p_old]
            st.rigid[old_name] = False
            if old_name in st.rotations:
                st.rotations[old_name].canonical_base_dirty = True
        st.grid.data[py, px] = col
        st.part_grid[py, px] = pidx
        st.prov[py, px] = PROV_NEWLY_PAINTED
        st.origin_coord[py, px] = (-1, -1)
        st.vacated_coords.discard((int(px), int(py)))
        st.vacated_exposed.discard((int(px), int(py)))
        writes.append((int(px), int(py), col, pidx, same_part))

    if writes:
        st.rigid[target_part] = False
        if target_part in st.rotations:
            st.rotations[target_part].canonical_base_dirty = True
        if lin is not None and op_table is not None:
            oid = op_table.record(
                frame_id=cur_frame_id,
                source_file=source_file,
                line_no=lineno,
                op_kind="vfx_smear",
                canonical_cmd=cmd_str,
                part=target_part,
                affected_px=len(writes),
                motion_op_id=motion_op_id,
                params={"primitive": _PRIM_FROM_CMD[parsed.kind]},
            )
            lin.apply_paint_cells(writes, oid, vfx_smear=True)
    return len(writes)


def _is_eph_seg(sdef: Any, anat: Any) -> bool:
    return bool(sdef.ephemeral_vfx or anat.parts[sdef.part].ephemeral_vfx)


def apply_m2_vfx(
    st: Any,
    lspec: Any,
    parsed: ParsedVfxCommand,
    *,
    lineno: int = 0,
    op_table: Optional[Any] = None,
    cur_frame_id: str = "f0",
    source_file: str = "patch",
    active_layer: Optional[str] = None,
    active_own: Optional[str] = None,
    active_allow_reserve: bool = False,
    motion_op_id: Optional[str] = None,
    canonical_cmd: Optional[str] = None,
    recompute: bool = False,
    body_mask: Optional[np.ndarray] = None,
    clamp_ground_y: Optional[int] = None,
) -> int:
    """Execute a parsed VFX directive on an M2 `M2FrameState` with strict `ephemeral_vfx` validation."""
    from .anatomy import PART_NONE, PROV_EMPTY, PROV_NEWLY_PAINTED
    from .layers import SEG_NONE, evaluate_m2_rigid_for_part, sigma_seg_id

    anat = lspec.anatomy_spec
    eph_segs = [s for s in lspec.segments.values() if _is_eph_seg(s, anat)]
    if not eph_segs:
        raise _perr(
            lineno,
            "missing-ephemeral-vfx-target",
            f"'{parsed.kind}' requires a segment or part declared with ephemeral_vfx=true",
        )

    layer_idx_by_id = {ld.id: idx for idx, ld in enumerate(lspec.layers)}
    llin = st.layer_lineage if op_table is not None else None
    cmd_str = canonical_cmd or parsed.kind

    def _mark_rot_dirty(part_name: Optional[str] = None, seg_idx: Optional[int] = None) -> None:
        if part_name and part_name in st.rotations:
            st.rotations[part_name].canonical_base_dirty = True
        if seg_idx is not None and 0 <= seg_idx < len(lspec.segment_names):
            sid = lspec.segment_names[seg_idx]
            skey = f"segment:{sid}" if sid in anat.part_to_idx else sid
            if skey in st.rotations:
                st.rotations[skey].canonical_base_dirty = True

    def _filter_explicit(
        exp_layer: Optional[str], exp_part: Optional[str], exp_seg: Optional[str]
    ) -> Tuple[List[Any], bool]:
        has_exp = any(x is not None for x in (exp_layer, exp_part, exp_seg))
        if exp_layer is not None and exp_layer not in lspec.layers_by_id:
            raise _perr(lineno, "unknown-layer-in-patch", f"unknown layer {exp_layer!r}")
        if exp_part is not None and exp_part not in anat.part_to_idx:
            raise _perr(lineno, "unknown-part-in-patch", f"unknown part {exp_part!r}")
        if exp_seg is not None and exp_seg not in lspec.segments:
            raise _perr(lineno, "unknown-reference-id", f"unknown segment {exp_seg!r}")
        cands = list(lspec.segments.values())
        if exp_layer is not None:
            cands = [s for s in cands if s.layer == exp_layer]
        if exp_part is not None:
            cands = [s for s in cands if s.part == exp_part]
        if exp_seg is not None:
            cands = [s for s in cands if s.id == exp_seg]
        if has_exp and not cands:
            raise _perr(
                lineno,
                "part-not-on-layer",
                f"no segment matches target layer={exp_layer!r}, part={exp_part!r}, segment={exp_seg!r}",
            )
        eph_cands = [s for s in cands if _is_eph_seg(s, anat)]
        if has_exp and not eph_cands:
            raise _perr(
                lineno,
                "non-ephemeral-vfx-target",
                f"{parsed.kind} target must be declared with ephemeral_vfx=true",
            )
        return eph_cands, has_exp

    exp_layer = parsed.layer
    exp_part = parsed.part
    exp_seg = parsed.segment
    if parsed.kind == "vfx_clear" and parsed.target_id is not None:
        tid = parsed.target_id
        if tid in lspec.layers_by_id:
            exp_layer = tid
        elif tid in anat.part_to_idx:
            exp_part = tid
        elif tid in lspec.segments:
            exp_seg = tid
        else:
            raise _perr(lineno, "unknown-layer-in-patch", f"unknown vfx_clear target {tid!r}")

    eph_cands, has_exp = _filter_explicit(exp_layer, exp_part, exp_seg)

    if parsed.kind == "vfx_clear":
        if has_exp:
            targets = eph_cands
        else:
            from .ground import is_detail_overlay_layer

            targets = [s for s in eph_segs if not is_detail_overlay_layer(s.layer)]
        segs_by_layer: Dict[str, List[Any]] = {}
        for sdef in targets:
            segs_by_layer.setdefault(sdef.layer, []).append(sdef)

        total_cleared = 0
        for lid, s_list in segs_by_layer.items():
            s_idxs = [s.index for s in s_list]
            clr_mask = (st.layer_colors[lid] >= 0) & np.isin(st.layer_segments[lid], s_idxs)
            if not clr_mask.any():
                continue
            ys, xs = np.nonzero(clr_mask)
            writes: List[Tuple[int, int, int, int, bool]] = []
            affected_parts: Set[str] = set()
            for py, px in zip(ys.tolist(), xs.tolist()):
                po = int(st.layer_parts[lid][py, px])
                so = int(st.layer_segments[lid][py, px])
                if po >= 0:
                    affected_parts.add(anat.part_names[po])
                    _mark_rot_dirty(anat.part_names[po], so)
                elif so >= 0:
                    _mark_rot_dirty(seg_idx=so)
                st.layer_colors[lid][py, px] = TRANSPARENT
                st.layer_parts[lid][py, px] = PART_NONE
                st.layer_segments[lid][py, px] = SEG_NONE
                st.layer_prov[lid][py, px] = PROV_EMPTY
                st.layer_origin[lid][py, px] = (-1, -1)
                writes.append((int(px), int(py), TRANSPARENT, PART_NONE, False))

            for ap in affected_parts:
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
            if llin is not None and op_table is not None and writes:
                oid = op_table.record(
                    frame_id=cur_frame_id,
                    source_file=source_file,
                    line_no=lineno,
                    op_kind="vfx_clear",
                    canonical_cmd=cmd_str,
                    layer=lid,
                    part=(s_list[0].part if len(s_list) == 1 else None),
                    affected_px=len(writes),
                    motion_op_id=motion_op_id,
                )
                llin[lid].apply_paint_cells(writes, oid, layer_idx=layer_idx_by_id[lid])
            total_cleared += len(writes)

        if recompute and total_cleared > 0:
            st.recompute_composite(lspec)
        return total_cleared

    # Paint VFX primitive onto single target ephemeral segment
    target_seg = None
    if has_exp:
        if len(eph_cands) == 1:
            target_seg = eph_cands[0]
        else:
            narrowed = [
                s for s in eph_cands
                if (active_layer is None or s.layer == active_layer)
                and (active_own is None or s.part == active_own)
            ]
            if len(narrowed) == 1:
                target_seg = narrowed[0]
    else:
        ctx_cands = [
            s for s in eph_segs
            if (active_layer is None or s.layer == active_layer)
            and (active_own is None or s.part == active_own)
        ]
        if len(ctx_cands) == 1:
            target_seg = ctx_cands[0]
        elif len(eph_segs) == 1:
            target_seg = eph_segs[0]

    if target_seg is None:
        raise _perr(
            lineno,
            "ambiguous-ephemeral-vfx-target",
            f"multiple ephemeral_vfx segments exist ({[s.id for s in eph_segs]}); specify 'layer <id>' or 'part <id>'",
        )

    canon_sid = sigma_seg_id(target_seg.id, st.s_canvas, lspec)
    if lspec.segments[canon_sid].flip_reserve and not active_allow_reserve:
        raise _perr(
            lineno,
            "inactive-flip-reserve-segment",
            f"segment {target_seg.id!r} on layer {target_seg.layer!r} is an inactive flip-reserve; pass --allow-reserve",
        )

    lid = target_seg.layer
    target_part = target_seg.part
    pidx = target_seg.part_idx
    sidx = target_seg.index

    eff_body_mask = body_mask
    if eff_body_mask is None and parsed.kind == "vfx_impact_flash":
        eff_body_mask = _compute_m2_body_mask(st, lspec)
    vfx_arr = render_vfx_command(
        parsed,
        st.width,
        st.height,
        body_mask=eff_body_mask,
        clamp_ground_y=clamp_ground_y,
    )
    ys, xs = np.nonzero(vfx_arr >= 0)
    writes = []
    affected_parts: Set[str] = set()
    direct_non_bij: Set[str] = set()

    for py, px in zip(ys.tolist(), xs.tolist()):
        co = int(st.layer_colors[lid][py, px])
        po = int(st.layer_parts[lid][py, px])
        so = int(st.layer_segments[lid][py, px])
        same_seg_eph = (co >= 0) and (so == sidx)
        other_eph = (co >= 0) and (so >= 0) and _is_eph_seg(lspec.segments[lspec.segment_names[so]], anat)
        if co >= 0 and not same_seg_eph and not (other_eph and parsed.over) and not parsed.over:
            continue
        col = int(vfx_arr[py, px])
        if co >= 0 and po >= 0 and po != pidx:
            old_n = anat.part_names[po]
            direct_non_bij.add(old_n)
            affected_parts.add(old_n)
            _mark_rot_dirty(old_n, so)
        elif co >= 0 and so >= 0 and so != sidx:
            _mark_rot_dirty(seg_idx=so)
        st.layer_colors[lid][py, px] = col
        st.layer_parts[lid][py, px] = pidx
        st.layer_segments[lid][py, px] = sidx
        st.layer_prov[lid][py, px] = PROV_NEWLY_PAINTED
        st.layer_origin[lid][py, px] = (-1, -1)
        if not same_seg_eph:
            direct_non_bij.add(target_part)
            affected_parts.add(target_part)
        writes.append((int(px), int(py), col, pidx, same_seg_eph))

    if writes:
        _mark_rot_dirty(target_part, sidx)
        for ap in affected_parts:
            st.rigid[ap] = evaluate_m2_rigid_for_part(
                ap,
                v_src=ap,
                rigid_pre=st.rigid,
                direct_non_bijective=(ap in direct_non_bij),
                transforms=st.transforms,
                sigma=st.sigma,
                s_canvas=st.s_canvas,
                layer_parts=st.layer_parts,
                layer_segs=st.layer_segments,
                lspec=lspec,
            )
        if llin is not None and op_table is not None:
            oid = op_table.record(
                frame_id=cur_frame_id,
                source_file=source_file,
                line_no=lineno,
                op_kind="vfx_smear",
                canonical_cmd=cmd_str,
                layer=lid,
                part=target_part,
                affected_px=len(writes),
                motion_op_id=motion_op_id,
                params={"primitive": _PRIM_FROM_CMD[parsed.kind]},
            )
            llin[lid].apply_paint_cells(writes, oid, vfx_smear=True, layer_idx=layer_idx_by_id[lid])
        if recompute:
            st.recompute_composite(lspec)
    return len(writes)


def ephemeral_vfx_mask(rf: Any, spec: Any) -> np.ndarray:
    """Return `(H, W)` bool mask of pixels belonging to `ephemeral_vfx` parts/segments or `LINEAGE_VFX_SMEAR`."""
    from .provenance import LINEAGE_VFX_SMEAR, _frame_composite_lineage

    g = rf.grid
    h, w = g.height, g.width
    mask = np.zeros((h, w), dtype=bool)
    lin = _frame_composite_lineage(rf)
    if lin is not None:
        mask |= lin.lineage_class == LINEAGE_VFX_SMEAR

    m2 = getattr(rf, "m2_state", None)
    lspec = getattr(spec, "layers_spec", None)
    if m2 is not None and lspec is not None:
        anat = lspec.anatomy_spec
        eph_seg_idxs = [s.index for s in lspec.segments.values() if _is_eph_seg(s, anat)]
        eph_part_idxs = [pd.index for pd in anat.parts.values() if pd.ephemeral_vfx]
        for l_idx, ldef in enumerate(lspec.layers):
            top = m2.stack.top_layer_idx == l_idx
            if not top.any():
                continue
            if eph_seg_idxs:
                mask |= top & np.isin(m2.layer_segments[ldef.id], eph_seg_idxs)
            if eph_part_idxs:
                mask |= top & np.isin(m2.layer_parts[ldef.id], eph_part_idxs)
        return mask

    m1 = getattr(rf, "m1_state", None)
    anat = getattr(spec, "anatomy_spec", None)
    if m1 is not None and anat is not None:
        eph_part_idxs = [pd.index for pd in anat.parts.values() if pd.ephemeral_vfx]
        if eph_part_idxs:
            mask |= np.isin(m1.part_grid, eph_part_idxs)
    return mask


def extract_non_vfx_grid(rf: Any, spec: Any) -> Grid:
    """Return a `Grid` excluding `ephemeral_vfx` / `LINEAGE_VFX_SMEAR` pixels, revealing lower M2 layers cleanly."""
    from .provenance import LINEAGE_VFX_SMEAR, _frame_composite_lineage

    g = rf.grid
    m2 = getattr(rf, "m2_state", None)
    lspec = getattr(spec, "layers_spec", None)
    if m2 is not None and lspec is not None:
        anat = lspec.anatomy_spec
        eph_seg_idxs = [s.index for s in lspec.segments.values() if _is_eph_seg(s, anat)]
        eph_part_idxs = [pd.index for pd in anat.parts.values() if pd.ephemeral_vfx]
        llin = getattr(m2, "layer_lineage", None)
        comp = np.full((g.height, g.width), TRANSPARENT, dtype=np.int16)
        for ld in lspec.vis_layers_desc:
            c_l = m2.layer_colors[ld.id]
            valid = c_l >= 0
            if not valid.any():
                continue
            if eph_seg_idxs:
                valid &= ~np.isin(m2.layer_segments[ld.id], eph_seg_idxs)
            if eph_part_idxs:
                valid &= ~np.isin(m2.layer_parts[ld.id], eph_part_idxs)
            if llin is not None and ld.id in llin:
                valid &= llin[ld.id].lineage_class != LINEAGE_VFX_SMEAR
            write_m = (comp < 0) & valid
            if write_m.any():
                comp[write_m] = c_l[write_m]
        return Grid(comp, g.palette)

    lin = _frame_composite_lineage(rf)
    m1 = getattr(rf, "m1_state", None)
    anat = getattr(spec, "anatomy_spec", None)
    has_m1_eph = bool(m1 is not None and anat is not None and any(pd.ephemeral_vfx for pd in anat.parts.values()))
    has_lin_vfx = bool(lin is not None and (lin.lineage_class == LINEAGE_VFX_SMEAR).any())
    if not has_m1_eph and not has_lin_vfx:
        return g
    arr = g.data.copy()
    if has_m1_eph:
        eph_part_idxs = [pd.index for pd in anat.parts.values() if pd.ephemeral_vfx]
        arr[np.isin(m1.part_grid, eph_part_idxs)] = TRANSPARENT
    if has_lin_vfx:
        arr[lin.lineage_class == LINEAGE_VFX_SMEAR] = TRANSPARENT
    return Grid(arr, g.palette)
