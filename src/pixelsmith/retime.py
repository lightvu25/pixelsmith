"""Retime an animation: ease and hold frame durations without touching the pixels.

Smoothness in pixel animation comes largely from timing: motion should slow into
its extremes and move quickly through the middle. These helpers rewrite the
``duration_ms`` values in a spec to do that.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .anim import SpecError, load_spec, resolve_frames
from .animlint import reversal_frames

CURVES = ("linear", "ease-in", "ease-out", "ease-in-out")
MIN_MS = 30


def _round10(ms: float) -> int:
    return max(MIN_MS, int(round(ms / 10.0)) * 10)


def _speed(curve: str, t: float) -> float:
    """Relative speed of the motion at progress t (0..1) for each easing curve."""
    if curve == "linear":
        return 1.0
    if curve == "ease-in":
        return 2.0 * t
    if curve == "ease-out":
        return 2.0 * (1.0 - t)
    if curve == "ease-in-out":
        return 6.0 * t * (1.0 - t)
    raise SpecError(f"unknown curve {curve!r}; choose from: {', '.join(CURVES)}")


def eased_durations(curve: str, count: int, total_ms: float) -> List[int]:
    """Durations for `count` evenly spaced steps so motion follows the curve.

    Assumes the frames are evenly spaced in *position* (typical for in-betweens);
    time is then spent where the motion is slow: duration is proportional to 1/speed.
    """
    if count < 1:
        raise SpecError("nothing to retime")
    weights = [1.0 / max(_speed(curve, (i + 0.5) / count), 0.2) for i in range(count)]
    scale = total_ms / sum(weights)
    return [_round10(w * scale) for w in weights]


def retime(
    spec_path: str,
    fps: Optional[float] = None,
    hold_extremes: Optional[float] = None,
    curve: Optional[str] = None,
    seg_from: Optional[str] = None,
    seg_to: Optional[str] = None,
    total_ms: Optional[float] = None,
    dry_run: bool = False,
) -> Dict[str, List[int]]:
    """Rewrite durations in a spec. Returns {'before': [...], 'after': [...]}."""
    spec = load_spec(spec_path)
    path = spec.path
    raw = json.loads(path.read_text(encoding="utf-8"))
    frames = resolve_frames(spec)
    n = len(frames)
    ids = [f.spec.id for f in frames]
    before = [f.spec.duration_ms for f in frames]
    durs = list(before)

    if fps is not None:
        if fps <= 0:
            raise SpecError("fps must be positive")
        durs = [_round10(1000.0 / fps)] * n

    if curve is not None:
        for name, val in (("--from", seg_from), ("--to", seg_to)):
            if val and val not in ids:
                raise SpecError(f"{name} {val!r} is not a frame id (known: {', '.join(ids)})")
        i0 = ids.index(seg_from) if seg_from else 0
        i1 = ids.index(seg_to) if seg_to else n - 1
        if i1 < i0:
            raise SpecError("--to must not come before --from")
        count = i1 - i0 + 1
        total = total_ms if total_ms is not None else float(sum(durs[i0 : i1 + 1]))
        durs[i0 : i1 + 1] = eased_durations(curve, count, total)

    if hold_extremes is not None:
        if hold_extremes < 1.0:
            raise SpecError("--hold-extremes must be at least 1.0")
        extremes = reversal_frames(
            [f.grid for f in frames],
            spec.cyclic,
            spec.check("reversal_min_px"),
            pingpong=(spec.direction == "pingpong"),
            min_range=spec.check("reversal_min_range"),
        )
        typical = [d for i, d in enumerate(durs) if i not in extremes] or durs
        base = float(np.median(typical))
        for e in extremes:
            durs[e] = max(durs[e], _round10(base * hold_extremes))

    if fps is None and curve is None and hold_extremes is None:
        raise SpecError("nothing to do: pass --fps, --curve, or --hold-extremes")

    if not dry_run:
        for entry, d in zip(raw["frames"], durs):
            entry["duration_ms"] = int(d)
        Path(path).write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    return {"before": before, "after": durs}
