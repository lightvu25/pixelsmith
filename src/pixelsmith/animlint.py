"""Consistency checks across the frames of an animation.

These measure *consistency* (drift, sliding, flicker, redraws, loop seams), not
artistic quality. Thresholds are heuristics: tune them per animation in the
spec's ``checks`` block, and keep a human in the loop.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Sequence

import numpy as np
from PIL import Image

from .anim import AnimSpec, FrameSpec, ResolvedFrame, SpecError
from .grid import Grid
from .lint import orphan_pixels


def _opaque_area(g) -> int:
    return int((g.data >= 0).sum())


def _changed_ratio(a: np.ndarray, b: np.ndarray) -> float:
    """Changed pixels divided by the area covered by either frame's sprite."""
    union = int(((a >= 0) | (b >= 0)).sum())
    if union == 0:
        return 0.0
    return float((a != b).sum()) / union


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


def reversal_frames(grids, cyclic: bool, min_px: float = 0.15) -> List[int]:
    """Frames where the sprite's motion turns around (the extremes of the movement)."""
    n = len(grids)
    if n < 3:
        return []
    steps = motion_steps(grids, cyclic)
    found = []
    for e in (range(n) if cyclic else range(1, n - 1)):
        a, b = steps[(e - 1) % n], steps[e % n]
        if np.hypot(*a) >= min_px and np.hypot(*b) >= min_px and float(np.dot(a, b)) < 0:
            found.append(e)
    return found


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
    for i in range(1, n):
        r = _changed_ratio(grids[i - 1].data, grids[i].data)
        ratios.append(r)
        if r == 0.0:
            add(
                "warn",
                "duplicate-frame",
                f"frame {i} ({frames[i].spec.id}) is identical to frame {i - 1}; lengthen duration_ms instead of repeating.",
            )
        elif r > spec.check("max_changed_ratio"):
            add(
                "warn",
                "redraw-suspected",
                f"frame {i - 1}->{i} changes {r:.0%} of the sprite (budget {spec.check('max_changed_ratio'):.0%}). "
                "Patch only what moves; avoid redrawing the character.",
            )

    # Silhouette area drift vs frame 0.
    area0 = max(_opaque_area(grids[0]), 1)
    areas = [_opaque_area(g) for g in grids]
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

    # Ground contact: lowest opaque row should not move.
    baselines = [_baseline(g) for g in grids]
    if spec.anchor == "bottom":
        base_tol = int(spec.check("baseline_tolerance"))
        for i in range(1, n):
            if abs(baselines[i] - baselines[0]) > base_tol:
                add(
                    "warn",
                    "baseline-moved",
                    f"frame {i} ({frames[i].spec.id}) lowest row is y={baselines[i]} but frame 0 is y={baselines[0]}; "
                    "feet/base appear to float or sink. Set anchor to 'none' for jumps.",
                )

    # Sliding: horizontal centre of mass should stay put for in-place animations.
    cx = [_centroid_x(g) for g in grids]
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
        fl = _flicker_pixels(grids[i - 1].data, grids[i].data, grids[i + 1].data)
        if fl:
            listed = ", ".join(f"({x},{y})" for x, y in fl[:5])
            add("warn", "flicker", f"frame {i} ({frames[i].spec.id}): {len(fl)} isolated pixel(s) flip and revert: {listed}.")

    # Orphan pixels appearing in later frames.
    base_orphans = len(orphan_pixels(grids[0].data))
    for i in range(1, n):
        o = len(orphan_pixels(grids[i].data))
        if o > base_orphans + 2:
            add("warn", "new-orphans", f"frame {i} ({frames[i].spec.id}) has {o} isolated pixels (frame 0 has {base_orphans}).")

    # Smoothness: frame count, uniform timing, and slow-in/slow-out at the extremes.
    durs = [f.spec.duration_ms for f in frames]
    extremes = set(reversal_frames(grids, spec.cyclic, spec.check("reversal_min_px"))) if n >= 3 else set()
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
    if spec.check("ease_check") and n >= 3:
        min_px = spec.check("reversal_min_px")
        steps = motion_steps(grids, spec.cyclic)
        speeds = [float(np.hypot(*v)) for v in steps]
        moving = [v for v in speeds if v >= min_px]
        if moving:
            median_speed = float(np.median(moving))
            hold = spec.check("ease_hold_factor")
            for e in sorted(extremes):
                a, b = speeds[(e - 1) % len(speeds)], speeds[e % len(speeds)]
                held = durs[e] >= hold * median_dur
                slowed = min(a, b) <= 0.7 * median_speed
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

    metrics = {
        "frames": n,
        "total_ms": sum(f.spec.duration_ms for f in frames),
        "changed_ratio": [round(r, 3) for r in ratios],
        "areas": areas,
        "baselines": baselines,
        "centroid_x": [round(c, 2) for c in cx],
        "loop_seam": None if seam is None else round(seam, 3),
        "durations": durs,
        "reversals": reversal_frames(grids, spec.cyclic, spec.check("reversal_min_px")) if n >= 3 else [],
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


def load_png_frames(paths: Sequence[str], duration_ms: int = 100) -> List[ResolvedFrame]:
    """Load PNG frames (e.g. exported by an agent through Aseprite) for linting.

    Colors are mapped to arbitrary integer ids shared across frames, so any number of
    colors is allowed. This lets you measure frames that were *not* made with pixelsmith.
    """
    if len(paths) < 2:
        raise SpecError("need at least two frames to check an animation")
    table: Dict[int, int] = {}
    frames: List[ResolvedFrame] = []
    size = None
    for i, path in enumerate(paths):
        arr = np.asarray(Image.open(path).convert("RGBA"))
        if size is None:
            size = arr.shape[:2]
        elif arr.shape[:2] != size:
            raise SpecError(f"{path}: frame size {arr.shape[1]}x{arr.shape[0]} differs from the first frame")
        data = np.full(arr.shape[:2], -1, dtype=np.int32)
        opaque = arr[..., 3] >= 128
        rgb = arr[..., :3][opaque].astype(np.int64)
        packed = (rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2]
        uniq, inverse = np.unique(packed, return_inverse=True)
        ids = np.array([table.setdefault(int(u), len(table)) for u in uniq], dtype=np.int32)
        if len(uniq):
            data[opaque] = ids[inverse]
        grid = Grid(data, [])
        frames.append(ResolvedFrame(FrameSpec(id=Path(path).stem, base=None, duration_ms=duration_ms), grid, 0, False))
    return frames


def lint_png_frames(
    paths: Sequence[str],
    loop: bool = True,
    anchor: str = "bottom",
    root_motion: bool = False,
    duration_ms: int = 100,
) -> dict:
    """Run the animation checks on loose PNG frames, plus palette-drift detection."""
    frames = load_png_frames(paths, duration_ms)
    spec = AnimSpec(
        name=Path(paths[0]).parent.name or "frames",
        master="",
        frames=[f.spec for f in frames],
        path=Path("."),
        loop=loop,
        anchor=anchor,
        root_motion=root_motion,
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
