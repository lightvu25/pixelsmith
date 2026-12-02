"""Animation templates: timing and per-frame intent for common game animations.

`scaffold` writes a spec plus one patch stub per frame. Each stub carries the
intent for that frame as comments, so an agent (or human) only has to write the
pixel edits. Timings are starting points, not rules.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

# (note, duration_ms, events)
Frame = tuple

TEMPLATES: Dict[str, dict] = {
    "idle": {
        "description": "Breathing idle: subtle 1px motion, loops.",
        "loop": True,
        "anchor": "bottom",
        "root_motion": False,
        "checks": {},
        "frames": [
            ("Neutral pose (hold).", 240, []),
            ("Inhale: raise chest/head 1px; limbs follow one frame later.", 140, []),
            ("Peak: hold the raised pose; let secondary parts (hair, cloth, tail) lag by 1px.", 140, []),
            ("Exhale: lower back to neutral, optionally 1px below it.", 140, []),
        ],
    },
    "walk": {
        "description": "6-frame walk cycle, in place (root_motion false). Feet stay planted on the ground row.",
        "loop": True,
        "anchor": "bottom",
        "root_motion": False,
        "checks": {"centroid_tolerance": 2.0},
        "frames": [
            ("Contact A: front foot heel down, back foot toe pushing; arms opposite to legs.", 120, []),
            ("Down A: body 1px lower, weight on front foot, back foot lifting.", 110, []),
            ("Passing A: back leg swings through, legs overlap, body rising.", 90, []),
            ("Contact B: mirror of Contact A (other foot forward, arms swapped).", 120, []),
            ("Down B: mirror of Down A.", 110, []),
            ("Passing B: mirror of Passing A. The cycle then returns to Contact A.", 90, []),
        ],
    },
    "run": {
        "description": "6-frame run cycle with flight frames, in place.",
        "loop": True,
        "anchor": "bottom",
        "root_motion": False,
        "checks": {"baseline_tolerance": 2, "centroid_tolerance": 2.5, "max_changed_ratio": 0.55},
        "frames": [
            ("Contact A: leading foot reaches forward and touches down, body leans forward.", 80, []),
            ("Drive A: body dips, push off the planted foot, rear leg bends back.", 70, []),
            ("Flight A: both feet off the ground (body 1-2px higher), legs spread.", 90, []),
            ("Contact B: mirror of Contact A.", 80, []),
            ("Drive B: mirror of Drive A.", 70, []),
            ("Flight B: mirror of Flight A. The cycle then returns to Contact A.", 90, []),
        ],
    },
    "attack": {
        "description": "5-frame melee attack: anticipation, strike (hit frame), follow-through, recovery. Does not loop.",
        "loop": False,
        "anchor": "bottom",
        "root_motion": True,
        "checks": {"centroid_tolerance": 4.0, "max_changed_ratio": 0.6},
        "frames": [
            ("Anticipation: pull back, weapon/limb cocked away from the target.", 100, []),
            ("Anticipation hold: coil further (1px) to sell the power.", 80, []),
            ("Strike: fastest frame, limb/weapon extended through the target, optional smear. HIT frame.", 60, ["hit"]),
            ("Follow-through: overshoot past the target, body leaning into the swing.", 80, []),
            ("Recovery: return toward the neutral stance.", 120, []),
        ],
    },
    "hurt": {
        "description": "3-frame hit reaction. Does not loop.",
        "loop": False,
        "anchor": "bottom",
        "root_motion": True,
        "checks": {"centroid_tolerance": 3.0},
        "frames": [
            ("Recoil: body snaps away from the hit direction by 1-2px.", 70, []),
            ("Peak: maximum lean, face reacts (eyes shut or wide). Optional flash via `replace`.", 110, []),
            ("Recover: ease back toward neutral.", 90, []),
        ],
    },
    "death": {
        "description": "6-frame death: hit, stagger, fall, impact, settle, final hold. Does not loop.",
        "loop": False,
        "anchor": "bottom",
        "root_motion": True,
        "checks": {
            "silhouette_tolerance": 0.7,
            "centroid_tolerance": 6.0,
            "max_changed_ratio": 0.85,
            "baseline_tolerance": 2,
            "detached_tolerance": 2,
        },
        "frames": [
            ("Hit: sharp recoil, as in the hurt animation.", 90, []),
            ("Stagger: knees buckle, body tilts.", 100, []),
            ("Fall: body rotates toward the ground.", 100, []),
            ("Impact: body meets the ground. Event frame for a thud sound/effect.", 100, ["land"]),
            ("Settle: small bounce or sag after landing.", 120, []),
            ("Final: resting pose; hold it with a long duration instead of repeating frames.", 600, []),
        ],
    },
}


def list_templates() -> List[str]:
    return sorted(TEMPLATES) + ["custom"]


def _r10(ms: float) -> int:
    return max(30, int(round(ms / 10.0)) * 10)


def _style_duration(style: str, dur: int, has_event: bool) -> int:
    """How a style changes a template's per-frame time."""
    if style == "sketch":
        return _r10(max(120, dur * 1.5))  # slower, so rough poses can be read
    if style == "snappy":
        return _r10(max(40, dur * 0.8)) + (60 if has_event else 0)  # quicker, with hit-stop on event frames
    return dur


STYLE_HELP = {
    "sketch": "rough key poses only, slow timing, relaxed checks; approve the motion before polishing",
    "limited": "few frames and holds, retro feel; no in-betweens",
    "smooth": "key poses plus in-between frames, eased timing, overlapping action",
    "snappy": "punchy game feel: fast frames, long hit-stop on impact, anticipation and smear",
}

_COMMANDS = (
    "# Commands: at / move / copy / shift / set / fill / replace / flip x\n"
    "#   (see skills/pixelsmith/references/patch-format.md)\n"
    "# Inspect coordinates with: pixelsmith show <master.pgrid> --region X,Y,W,H\n"
)


def scaffold(
    name: str,
    template: str,
    master: str,
    out_dir: str,
    frames: Optional[int] = None,
    ppu: int = 16,
    style: str = "smooth",
    inbetweens: Optional[int] = None,
    playback: Optional[str] = None,
    fps: Optional[int] = None,
    anchor: Optional[str] = None,
) -> dict:
    """Write spec.json and patch stubs into out_dir. Returns the spec dict.

    style: sketch | limited | smooth | snappy (see STYLE_HELP). Only `smooth` inserts in-between frames.
    playback: loop | once | pingpong (default: the template's own).
    """
    if style not in STYLE_HELP:
        raise ValueError(f"unknown style {style!r}; choose from: {', '.join(STYLE_HELP)}")
    if playback not in (None, "loop", "once", "pingpong"):
        raise ValueError(f"playback must be loop, once or pingpong (got {playback!r})")
    if inbetweens not in (None, 0) and style != "smooth":
        raise ValueError("in-between frames are only scaffolded for the 'smooth' style")
    n_between = (1 if inbetweens is None else inbetweens) if style == "smooth" else 0
    if n_between < 0 or n_between > 3:
        raise ValueError("inbetweens must be between 0 and 3")

    if template == "custom":
        n = frames or 4
        tpl = {
            "loop": True,
            "anchor": "bottom",
            "root_motion": False,
            "checks": {},
            "frames": [(f"Frame {i}: describe what changes here.", 100, []) for i in range(n)],
        }
    elif template in TEMPLATES:
        tpl = TEMPLATES[template]
        if frames is not None and frames != len(tpl["frames"]):
            raise ValueError(
                f"template {template!r} has a fixed {len(tpl['frames'])} key frames; use --template custom for {frames}"
            )
    else:
        raise ValueError(f"unknown template {template!r}; choose from: {', '.join(list_templates())}")

    loop = tpl["loop"] if playback is None else playback in ("loop", "pingpong")
    pingpong = playback == "pingpong"
    cyclic = loop and not pingpong

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    try:
        rel_master = os.path.relpath(Path(master).resolve(), out.resolve()).replace(os.sep, "/")
    except ValueError:
        rel_master = Path(master).resolve().as_posix()
        sys.stderr.write(
            f"note: master and out are on different drives; wrote absolute master path {rel_master} in spec.json\n"
        )

    keys = [(note, _style_duration(style, dur, bool(events)), events) for note, dur, events in tpl["frames"]]
    if style == "snappy" and len(keys) >= 4 and len({d for _, d, _ in keys}) == 1:
        keys[0] = (keys[0][0], keys[0][1] + 20, keys[0][2])
    spec_frames: List[dict] = []

    def write_stub(patch_name: str, header: str, extra: str = "") -> None:
        stub = out / patch_name
        if not stub.exists():
            stub.write_text(header + extra + _COMMANDS + "\n", encoding="utf-8")

    for i, (note, dur, events) in enumerate(keys):
        fid = f"f{i}"
        entry: dict = {"id": fid, "kind": "key", "base": "master" if i == 0 else f"f{i - 1}", "duration_ms": dur, "note": note}
        if events:
            entry["events"] = events
        if i > 0:
            entry["patch"] = f"{fid}.patch"
            write_stub(
                entry["patch"],
                f"# {name} / {fid} (key pose): {note}\n"
                f"# This frame starts as a copy of {entry['base']}; the edits below are applied on top.\n",
            )
        spec_frames.append(entry)

        nxt = i + 1 if i + 1 < len(keys) else (0 if cyclic else None)
        if nxt is None or n_between == 0:
            continue
        gap_ms = 0.55 * (dur + keys[nxt][1]) / 2.0
        for j in range(1, n_between + 1):
            bid = f"{fid}_{j}"
            note_b = (
                f"In-between of f{i} and f{nxt}: about {j}/{n_between + 1} of the way from f{i} toward f{nxt}."
            )
            spec_frames.append(
                {
                    "id": bid,
                    "kind": "inbetween",
                    "between": [fid, f"f{nxt}"],
                    "base": fid,
                    "patch": f"{bid}.patch",
                    "duration_ms": _r10(max(40, gap_ms)),
                    "note": note_b,
                }
            )
            write_stub(
                f"{bid}.patch",
                f"# {name} / {bid} (in-between): {note_b}\n"
                f"# This frame starts as a copy of {fid}; move only part of the way to f{nxt}.\n",
                "# Ease: stay closer to the pose the motion is slowing into.\n"
                "# Overlap: let one part (face, arm, tail, cloth) lead or lag by one frame so the motion\n"
                "#   does not move as a single block.\n",
            )

    checks = dict(tpl["checks"])
    if style == "smooth" and not loop and len(spec_frames) < 6:
        checks.setdefault("min_frames", len(spec_frames))
    if fps is not None:
        if fps <= 0:
            raise ValueError("fps must be positive")
        const_ms = _r10(1000.0 / fps)
        for entry in spec_frames:
            entry["duration_ms"] = const_ms
        checks["uniform_check"] = 0
        checks["ease_check"] = 0
    spec = {
        "name": name,
        "master": rel_master,
        "style": style,
        "loop": loop,
        "anchor": anchor if anchor is not None else tpl["anchor"],
        "root_motion": tpl["root_motion"],
        "ppu": ppu,
        "pivot": "bottom",
        "checks": checks,
        "frames": spec_frames,
    }
    if pingpong:
        spec["direction"] = "pingpong"
    (out / "spec.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    return spec
