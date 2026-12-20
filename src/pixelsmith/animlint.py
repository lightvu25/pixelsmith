"""Consistency checks across the frames of an animation.

These measure *consistency* (drift, sliding, flicker, redraws, loop seams), not
artistic quality. Thresholds are heuristics: tune them per animation in the
spec's ``checks`` block, and keep a human in the loop.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np
from PIL import Image

from .anatomy import lint_anatomy_frames
from .anim import STYLES, AnimSpec, FrameSpec, ResolvedFrame, SpecError
from .grid import Grid
from .ground import evaluate_ground_plane, is_fixed_floor_enforced
from .lint import components, orphan_pixels
from .vfx_ops import extract_non_vfx_grid


def _opaque_area(g) -> int:
    return int((g.data >= 0).sum())


def _changed_ratio(a: np.ndarray, b: np.ndarray) -> float:
    """Changed pixels divided by the area covered by either frame's sprite."""
    union = int(((a >= 0) | (b >= 0)).sum())
    if union == 0:
        return 0.0
    return float((a != b).sum()) / union


def _shift_array(a: np.ndarray, dx: int, dy: int) -> np.ndarray:
    if dx == 0 and dy == 0:
        return a
    h, w = a.shape
    out = np.full_like(a, -1)
    y0_src, y1_src = max(0, -dy), min(h, h - dy)
    x0_src, x1_src = max(0, -dx), min(w, w - dx)
    if y0_src < y1_src and x0_src < x1_src:
        out[y0_src + dy : y1_src + dy, x0_src + dx : x1_src + dx] = a[y0_src:y1_src, x0_src:x1_src]
    return out


def _aligned_changed_ratio(a: np.ndarray, b: np.ndarray) -> float:
    """Changed ratio after aligning rigid integer translation around the centroid delta."""
    ya, xa = np.nonzero(a >= 0)
    yb, xb = np.nonzero(b >= 0)
    if not len(xa) or not len(xb):
        return _changed_ratio(a, b)
    dx0 = int(round(float(xb.mean() - xa.mean())))
    dy0 = int(round(float(yb.mean() - ya.mean())))
    best = _changed_ratio(a, b)
    for dy in (dy0 - 1, dy0, dy0 + 1):
        for dx in (dx0 - 1, dx0, dx0 + 1):
            r = _changed_ratio(_shift_array(a, dx, dy), b)
            if r < best:
                best = r
    return best


def _baseline(g) -> int:
    ys = np.nonzero((g.data >= 0).any(axis=1))[0]
    return int(ys.max()) if len(ys) else -1


def _centroid_x(g) -> float:
    ys, xs = np.nonzero(g.data >= 0)
    return float(xs.mean()) if len(xs) else 0.0


def _centroid(g) -> np.ndarray:
    ys, xs = np.nonzero(g.data >= 0)
    if len(xs) == 0:
        return np.zeros(2)
    return np.array([xs.mean(), ys.mean()])


def motion_steps(grids, cyclic: bool) -> List[np.ndarray]:
    """Centroid movement from each frame to the next (the last wraps to the first when cyclic)."""
    pts = [_centroid(g) for g in grids]
    n = len(pts)
    if cyclic:
        return [pts[(i + 1) % n] - pts[i] for i in range(n)]
    return [pts[i + 1] - pts[i] for i in range(n - 1)]


def _motion_channels(grids) -> Dict[str, np.ndarray]:
    """Independent 1D scalar motion channels in pixel units (centroid, spread, L/R split, detail colors)."""
    n = len(grids)
    ys0, xs0 = np.nonzero(grids[0].data >= 0)
    rcx = float(xs0.mean()) if len(xs0) else grids[0].width / 2.0

    cx = np.zeros(n, dtype=np.float64)
    cy = np.zeros(n, dtype=np.float64)
    span_x = np.zeros(n, dtype=np.float64)
    span_y = np.zeros(n, dtype=np.float64)
    lr_dy = np.zeros(n, dtype=np.float64)

    for i, g in enumerate(grids):
        ys, xs = np.nonzero(g.data >= 0)
        if not len(xs):
            continue
        cx[i], cy[i] = float(xs.mean()), float(ys.mean())
        span_x[i], span_y[i] = 2.0 * float(xs.std()), 2.0 * float(ys.std())
        left = xs < rcx
        right = ~left
        if left.any() and right.any():
            lr_dy[i] = 0.5 * (float(ys[left].mean()) - float(ys[right].mean()))

    chans: Dict[str, np.ndarray] = {"cx": cx, "cy": cy, "span_x": span_x, "span_y": span_y, "lr_dy": lr_dy}

    common = None
    counts_by_c: Dict[int, List[int]] = {}
    for g in grids:
        cset = {int(c) for c in np.unique(g.data) if c >= 0 and int((g.data == c).sum()) >= 2}
        common = cset if common is None else (common & cset)
        for c in cset:
            counts_by_c.setdefault(c, []).append(int((g.data == c).sum()))
    if common:
        avg_opaque = float(np.mean([int((g.data >= 0).sum()) for g in grids]))
        ordered = sorted(common, key=lambda c: sum(counts_by_c[c]))
        for c in ordered:
            cnts = counts_by_c[c]
            mean_c = sum(cnts) / n
            if len(ordered) > 1 and mean_c > 0.30 * avg_opaque:
                continue
            if max(cnts) - min(cnts) > max(1, int(0.10 * mean_c)):
                continue
            dx = np.zeros(n, dtype=np.float64)
            dy = np.zeros(n, dtype=np.float64)
            for i, g in enumerate(grids):
                ys, xs = np.nonzero(g.data == c)
                dx[i], dy[i] = float(xs.mean()), float(ys.mean())
            chans[f"c{c}_x"] = dx
            chans[f"c{c}_y"] = dy
    return chans


def _axis_reversals(steps: List[float], n: int, cyclic: bool, min_px: float, pingpong: bool) -> List[int]:
    if pingpong and n >= 2:
        found = []
        if abs(steps[0]) >= min_px:
            found.append(0)
        for e in range(1, n - 1):
            a, b = steps[e - 1], steps[e]
            if abs(a) >= min_px and abs(b) >= min_px and a * b < 0:
                found.append(e)
        if abs(steps[-1]) >= min_px:
            found.append(n - 1)
        return found
    if n < 3:
        return []
    found = []
    for e in (range(n) if cyclic else range(1, n - 1)):
        a, b = steps[(e - 1) % len(steps)], steps[e % len(steps)]
        if abs(a) >= min_px and abs(b) >= min_px and a * b < 0:
            found.append(e)
    return found


def _channel_reversals_detail(
    grids,
    cyclic: bool,
    min_px: float = 0.15,
    pingpong: bool = False,
    min_range: float = 0.75,
):
    """Return (revs_by_frame, active_channel_names) across amplitude-filtered 1D channels."""
    n = len(grids)
    if (pingpong and n < 2) or (not pingpong and n < 3):
        return {}, []
    chans = _motion_channels(grids)
    revs_by_e: Dict[int, List[tuple]] = {}
    active: List[str] = []
    for name, vals in chans.items():
        if float(np.ptp(vals)) < min_range:
            continue
        active.append(name)
        steps = [float(vals[(i + 1) % n] - vals[i]) for i in range(n)] if cyclic else [float(vals[i + 1] - vals[i]) for i in range(n - 1)]
        revs = _axis_reversals(steps, n, cyclic, min_px, pingpong)
        speeds = [abs(v) for v in steps]
        moving = [v for v in speeds if v >= min_px]
        med_sp = float(np.median(moving)) if moving else 0.0
        for e in revs:
            if pingpong and e in (0, n - 1):
                s_adj = speeds[0] if e == 0 else speeds[-1]
                revs_by_e.setdefault(e, []).append((s_adj, s_adj, med_sp))
            else:
                revs_by_e.setdefault(e, []).append((speeds[(e - 1) % len(speeds)], speeds[e % len(speeds)], med_sp))
    return revs_by_e, active


def reversal_frames(
    grids,
    cyclic: bool,
    min_px: float = 0.15,
    pingpong: bool = False,
    min_range: float = 0.75,
) -> List[int]:
    """Frames where any active 1D motion channel turns around (including pingpong endpoints)."""
    revs_by_e, _ = _channel_reversals_detail(grids, cyclic, min_px, pingpong=pingpong, min_range=min_range)
    return sorted(revs_by_e)


def _flicker_pixels(prev: np.ndarray, cur: np.ndarray, nxt: np.ndarray) -> List[tuple]:
    """Pixels that change and change straight back (A-B-A) with no changed neighbor."""
    changed = prev != cur
    back = (prev == nxt) & changed
    if not back.any():
        return []
    h, w = cur.shape
    pad = np.pad(changed, 1, constant_values=False)
    neighbor_changed = np.zeros((h, w), dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if (dy, dx) != (0, 0):
                neighbor_changed |= pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w]
    isolated = back & ~neighbor_changed
    ys, xs = np.nonzero(isolated)
    return [(int(x), int(y)) for y, x in zip(ys, xs)]


def lint_animation(spec: AnimSpec, frames: List[ResolvedFrame]) -> dict:
    findings: List[Dict[str, object]] = []
    n = len(frames)
    grids = [f.grid for f in frames]
    nv_grids = [extract_non_vfx_grid(f, spec) for f in frames]

    def add(level: str, code: str, message: str) -> None:
        findings.append({"level": level, "code": code, "message": message})

    # Unfilled stubs / frames identical to their base.
    for i, f in enumerate(frames):
        if f.empty_patch:
            add("warn", "unfilled-patch", f"frame {i} ({f.spec.id}): patch file has no commands yet.")
        elif i > 0 and f.spec.base and f.changed_vs_base == 0 and f.spec.grid is None and f.spec.patch:
            add("warn", "no-op-patch", f"frame {i} ({f.spec.id}): patch changed nothing relative to {f.spec.base}.")

    # Metrics per step.
    ratios: List[float] = []
    allow_shift = spec.anchor == "none" or spec.root_motion
    for i in range(1, n):
        r = _changed_ratio(grids[i - 1].data, grids[i].data)
        ratios.append(r)
        nv_r = _changed_ratio(nv_grids[i - 1].data, nv_grids[i].data)
        redraw_r = _aligned_changed_ratio(nv_grids[i - 1].data, nv_grids[i].data) if allow_shift else nv_r
        if r == 0.0:
            add(
                "warn",
                "duplicate-frame",
                f"frame {i} ({frames[i].spec.id}) is identical to frame {i - 1}; lengthen duration_ms instead of repeating.",
            )
        elif redraw_r > spec.check("max_changed_ratio"):
            add(
                "warn",
                "redraw-suspected",
                f"frame {i - 1}->{i} changes {redraw_r:.0%} of the sprite (budget {spec.check('max_changed_ratio'):.0%}). "
                "Patch only what moves; avoid redrawing the character.",
            )

    # Silhouette area drift vs frame 0 (excluding LINEAGE_VFX_SMEAR / ephemeral_vfx).
    area0 = max(_opaque_area(nv_grids[0]), 1)
    areas = [_opaque_area(g) for g in nv_grids]
    tol = spec.check("silhouette_tolerance")
    for i in range(1, n):
        drift = abs(areas[i] - area0) / area0
        if drift > tol:
            add(
                "warn",
                "silhouette-drift",
                f"frame {i} ({frames[i].spec.id}) area is {areas[i]}px vs {area0}px in frame 0 "
                f"({drift:+.0%}; allowed {tol:.0%}). Character may be growing or shrinking.",
            )

    # Ground contact: asymmetric fixed floor vs legacy symmetric baseline.
    baselines = [_baseline(g) for g in nv_grids]
    if spec.ground_policy is None and spec.anchor == "bottom":
        base_tol = int(spec.check("baseline_tolerance"))
        for i in range(1, n):
            if abs(baselines[i] - baselines[0]) > base_tol:
                add(
                    "warn",
                    "baseline-moved",
                    f"frame {i} ({frames[i].spec.id}) lowest row is y={baselines[i]} but frame 0 is y={baselines[0]}; "
                    "feet/base appear to float or sink. Set anchor to 'none' for jumps.",
                )
    if is_fixed_floor_enforced(spec):
        _resolved_gy, gp_findings = evaluate_ground_plane(spec, frames)
        for gf in gp_findings:
            findings.append({
                "level": "warn",
                "code": "ground-plane-penetration",
                "frame": gf["frame"],
                "ground_y": gf["ground_y"],
                "max_y": gf["max_y"],
                "penetration_px": gf["penetration_px"],
                "coords": gf["coords"],
                "count": gf["count"],
                "message": gf["message"],
            })

    # Sliding: horizontal centre of mass should stay put for in-place animations (excluding VFX).
    cx = [_centroid_x(g) for g in nv_grids]
    if not spec.root_motion:
        med = float(np.median(cx))
        ctol = spec.check("centroid_tolerance")
        for i, c in enumerate(cx):
            if abs(c - med) > ctol:
                add(
                    "warn",
                    "sliding",
                    f"frame {i} ({frames[i].spec.id}) is {c - med:+.1f}px from the usual horizontal centre; "
                    "sprite may slide. Set root_motion true if movement is intended.",
                )

    # Flicker: isolated pixels that toggle and revert.
    for i in range(1, n - 1):
        fl = _flicker_pixels(nv_grids[i - 1].data, nv_grids[i].data, nv_grids[i + 1].data)
        if fl:
            listed = ", ".join(f"({x},{y})" for x, y in fl[:5])
            add("warn", "flicker", f"frame {i} ({frames[i].spec.id}): {len(fl)} isolated pixel(s) flip and revert: {listed}.")

    # Orphan pixels appearing in later frames.
    base_orphans = len(orphan_pixels(nv_grids[0].data))
    for i in range(1, n):
        o = len(orphan_pixels(nv_grids[i].data))
        if o > base_orphans + 2:
            add("warn", "new-orphans", f"frame {i} ({frames[i].spec.id}) has {o} isolated pixels (frame 0 has {base_orphans}).")

    # Detached parts (opt-in via style or checks.detached_check; excluding LINEAGE_VFX_SMEAR / ephemeral_vfx).
    if spec.check("detached_check"):
        base_parts = len([c for c in components(nv_grids[0].data) if len(c) >= 3])
        dtol = int(spec.check("detached_tolerance"))
        for i in range(1, n):
            parts_i = [c for c in components(nv_grids[i].data) if len(c) >= 3]
            if len(parts_i) > max(base_parts, 1) + dtol:
                px, py = min(parts_i, key=len)[0]
                add(
                    "warn",
                    "detached-part",
                    f"frame {i} ({frames[i].spec.id}) splits into {len(parts_i)} parts "
                    f"(frame 0 has {base_parts}, e.g. at ({px},{py})); refill the gap vacated by 'move' or raise detached_tolerance.",
                )

    # Sudden local part pop (explicit opt-in via checks.pop_check).
    if spec.check("pop_check"):
        step_budget = (
            float(spec.checks["max_step_px"])
            if "max_step_px" in spec.checks
            else max(spec.check("max_step_px"), float(round(0.10 * max(nv_grids[0].width, nv_grids[0].height))))
        )
        for i in range(1, n):
            if frames[i].spec.events:
                continue
            prev_d = nv_grids[i - 1].data
            cur_d = nv_grids[i].data
            if allow_shift:
                ya0, xa0 = np.nonzero(prev_d >= 0)
                yb0, xb0 = np.nonzero(cur_d >= 0)
                if len(xa0) and len(xb0):
                    prev_d = _shift_array(
                        prev_d,
                        int(round(float(xb0.mean() - xa0.mean()))),
                        int(round(float(yb0.mean() - ya0.mean()))),
                    )
            ya, xa = np.nonzero((cur_d >= 0) & (prev_d < 0))
            if bool((prev_d >= 0).any()) and len(xa) >= 3:
                from .anatomy import edt2_squared

                dists = np.sqrt(edt2_squared(prev_d >= 0)[ya, xa].astype(np.float64))
                if int((dists > step_budget).sum()) >= 3:
                    w_idx = int(dists.argmax())
                    add(
                        "warn",
                        "part-pop",
                        f"frame {i - 1}->{i} ({frames[i].spec.id}): part jumped {float(dists[w_idx]):.1f}px "
                        f"(at ({int(xa[w_idx])},{int(ya[w_idx])}), budget {step_budget:.1f}px); "
                        "add an in-between or reduce step size.",
                    )

    # Smoothness: frame count, uniform timing, and slow-in/slow-out at the extremes.
    durs = [f.spec.duration_ms for f in frames]
    is_pp = spec.direction == "pingpong"
    revs_by_e, active_channels = _channel_reversals_detail(
        nv_grids,
        spec.cyclic,
        spec.check("reversal_min_px"),
        pingpong=is_pp,
        min_range=spec.check("reversal_min_range"),
    )
    extremes = set(revs_by_e)
    # The reference time is a typical *moving* frame; extremes are compared against it, not against each other.
    typical = [d for i, d in enumerate(durs) if i not in extremes] or durs
    median_dur = float(np.median(typical))
    min_frames = int(spec.check("min_frames"))
    if n < min_frames:
        add(
            "warn",
            "too-few-frames",
            f"{n} frames; the {spec.style or 'chosen'} style needs at least {min_frames}. "
            "Add in-between frames (anim new --inbetweens) or choose the 'limited' style on purpose.",
        )
    if spec.check("uniform_check") and n >= 4 and len(set(durs)) == 1:
        add(
            "warn",
            "uniform-timing",
            f"every frame lasts {durs[0]}ms. Vary the timing: hold the extremes longer and move quickly "
            "through the middle (`pixelsmith anim retime --hold-extremes`).",
        )
    if spec.check("ease_check") and revs_by_e:
        hold = spec.check("ease_hold_factor")
        for e in sorted(extremes):
            held = durs[e] >= hold * median_dur
            slowed = all(min(a, b) <= 0.7 * msp for a, b, msp in revs_by_e[e])
            if not (held or slowed):
                add(
                    "warn",
                    "no-ease",
                    f"frame {e} ({frames[e].spec.id}) is an extreme where motion reverses with no slow-in/slow-out "
                    f"({durs[e]}ms vs {median_dur:.0f}ms for a typical frame). Hold it about {int(round(hold * median_dur, -1))}ms "
                    "or add an in-between that moves less (`pixelsmith anim retime --hold-extremes`).",
                )

    # Loop seam.
    seam = None
    if spec.cyclic and n >= 2:
        seam = _changed_ratio(grids[-1].data, grids[0].data)
        avg = float(np.mean(ratios)) if ratios else 0.0
        if seam == 0.0:
            add("warn", "loop-duplicate", "last frame equals first frame; the loop will pause. Drop one of them.")
        elif seam > max(spec.check("seam_factor") * avg, avg + 0.12):
            add(
                "warn",
                "loop-seam",
                f"last->first jump changes {seam:.0%} vs {avg:.0%} average per step; the loop will visibly snap.",
            )

    if getattr(spec, "anatomy_spec", None) is not None:
        findings.extend(lint_anatomy_frames(spec, frames))

    metrics = {
        "frames": n,
        "total_ms": sum(f.spec.duration_ms for f in frames),
        "changed_ratio": [round(r, 3) for r in ratios],
        "areas": areas,
        "baselines": baselines,
        "centroid_x": [round(c, 2) for c in cx],
        "loop_seam": None if seam is None else round(seam, 3),
        "durations": durs,
        "reversals": sorted(extremes),
        "active_channels": active_channels,
    }
    return {"name": spec.name, "metrics": metrics, "findings": findings}


def format_anim_report(report: dict) -> str:
    m = report["metrics"]
    lines = [
        f"{report['name']}: {m['frames']} frames, {m['total_ms']}ms total",
        "changed per step: " + (", ".join(f"{r:.0%}" for r in m["changed_ratio"]) or "n/a")
        + (f" | loop seam {m['loop_seam']:.0%}" if m["loop_seam"] is not None else ""),
    ]
    warns = [f for f in report["findings"] if f["level"] == "warn"]
    if not warns:
        lines.append("OK: no consistency warnings")
    for f in warns:
        lines.append(f"WARN [{f['code']}] {f['message']}")
    return "\n".join(lines)


def read_json_durations(path: str) -> Optional[List[int]]:
    """Extract per-frame duration_ms from a pixelsmith/Aseprite sheet JSON or spec.json."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    frames = raw.get("frames")
    if isinstance(frames, list) and frames and all(isinstance(f, dict) for f in frames):
        return [int(f.get("duration", f.get("duration_ms", 100))) for f in frames]
    return None


def load_png_frames(
    paths: Sequence[str],
    duration_ms: int = 100,
    durations: Optional[Sequence[int]] = None,
) -> List[ResolvedFrame]:
    """Load PNG frames or a multi-frame GIF (e.g. exported through Aseprite) for linting.

    Colors are mapped to arbitrary integer ids shared across frames, so any number of
    colors is allowed. This lets you measure frames that were *not* made with pixelsmith.
    """
    raw_items: List[tuple] = []
    if len(paths) == 1 and Path(paths[0]).suffix.lower() == ".gif":
        with Image.open(paths[0]) as gif:
            n_gif = getattr(gif, "n_frames", 1)
            for k in range(n_gif):
                gif.seek(k)
                d = int(gif.info.get("duration", duration_ms)) or duration_ms
                raw_items.append((f"f{k}", np.asarray(gif.convert("RGBA")), d))
    else:
        for path in paths:
            with Image.open(path) as im:
                raw_items.append((Path(path).stem, np.asarray(im.convert("RGBA")), duration_ms))

    if len(raw_items) < 2:
        raise SpecError("need at least two frames to check an animation")
    if durations is not None:
        if len(durations) != len(raw_items):
            raise SpecError(f"timings has {len(durations)} durations for {len(raw_items)} frames")
        raw_items = [(fid, arr, int(d)) for (fid, arr, _), d in zip(raw_items, durations)]

    table: Dict[int, int] = {}
    frames: List[ResolvedFrame] = []
    size = None
    for fid, arr, dur in raw_items:
        if size is None:
            size = arr.shape[:2]
        elif arr.shape[:2] != size:
            raise SpecError(f"{fid}: frame size {arr.shape[1]}x{arr.shape[0]} differs from the first frame")
        data = np.full(arr.shape[:2], -1, dtype=np.int32)
        opaque = arr[..., 3] >= 128
        rgb = arr[..., :3][opaque].astype(np.int64)
        packed = (rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2]
        uniq, inverse = np.unique(packed, return_inverse=True)
        ids = np.array([table.setdefault(int(u), len(table)) for u in uniq], dtype=np.int32)
        if len(uniq):
            data[opaque] = ids[inverse]
        grid = Grid(data, [])
        frames.append(ResolvedFrame(FrameSpec(id=fid, base=None, duration_ms=dur), grid, 0, False))
    return frames


def lint_png_frames(
    paths: Sequence[str],
    loop: bool = True,
    anchor: str = "bottom",
    root_motion: bool = False,
    duration_ms: int = 100,
    style: Optional[str] = None,
    durations: Optional[Sequence[int]] = None,
) -> dict:
    """Run the animation checks on loose PNG frames or a GIF, plus palette-drift detection."""
    if style is not None and style not in STYLES:
        raise SpecError(f"style must be one of {', '.join(STYLES)} (got {style!r})")
    if durations is None and len(paths) >= 2:
        p0 = Path(paths[0])
        # Auto-read sidecar sheet JSON when frames sit in <out>/frames/*.png
        jsons = sorted(p0.parent.parent.glob("*.json")) if p0.parent.name == "frames" else []
        if len(jsons) == 1:
            cand = read_json_durations(str(jsons[0]))
            if cand and len(cand) == len(paths):
                durations = cand
    frames = load_png_frames(paths, duration_ms, durations=durations)
    spec = AnimSpec(
        name=Path(paths[0]).stem if len(paths) == 1 else (Path(paths[0]).parent.name or "frames"),
        master="",
        frames=[f.spec for f in frames],
        path=Path("."),
        loop=loop,
        anchor=anchor,
        root_motion=root_motion,
        style=style,
    )
    report = lint_animation(spec, frames)
    per_frame = [len(set(np.unique(f.grid.data).tolist()) - {-1}) for f in frames]
    base = set(np.unique(frames[0].grid.data).tolist()) - {-1}
    all_colors = set()
    for f in frames:
        all_colors |= set(np.unique(f.grid.data).tolist()) - {-1}
    report["metrics"]["colors_total"] = len(all_colors)
    report["metrics"]["colors_per_frame"] = per_frame
    for i, f in enumerate(frames[1:], start=1):
        new = (set(np.unique(f.grid.data).tolist()) - {-1}) - base
        if new:
            report["findings"].append(
                {
                    "level": "warn",
                    "code": "palette-drift",
                    "message": f"frame {i} ({f.spec.id}) uses {len(new)} color(s) that frame 0 does not "
                    f"({len(all_colors)} distinct colors across all frames, frame 0 has {len(base)}).",
                }
            )
    return report
