"""Animation templates: timing and per-frame intent for common game animations.

`scaffold` writes a spec plus one patch stub per frame. Each stub carries the
intent for that frame as comments, so an agent (or human) only has to write the
pixel edits. Timings are starting points, not rules.
"""
from __future__ import annotations

import json
import os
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
            ("Contact A: front foot heel down, back foot toe pushing; arms opposite to legs.", 110, []),
            ("Down A: body 1px lower, weight on front foot, back foot lifting.", 110, []),
            ("Passing A: back leg swings through, legs overlap, body rising.", 110, []),
            ("Contact B: mirror of Contact A (other foot forward, arms swapped).", 110, []),
            ("Down B: mirror of Down A.", 110, []),
            ("Passing B: mirror of Passing A. The cycle then returns to Contact A.", 110, []),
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
            ("Drive A: body dips, push off the planted foot, rear leg bends back.", 80, []),
            ("Flight A: both feet off the ground (body 1-2px higher), legs spread.", 80, []),
            ("Contact B: mirror of Contact A.", 80, []),
            ("Drive B: mirror of Drive A.", 80, []),
            ("Flight B: mirror of Flight A. The cycle then returns to Contact A.", 80, []),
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


def scaffold(
    name: str,
    template: str,
    master: str,
    out_dir: str,
    frames: Optional[int] = None,
    ppu: int = 16,
) -> dict:
    """Write spec.json and patch stubs into out_dir. Returns the spec dict."""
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
                f"template {template!r} has a fixed {len(tpl['frames'])} frames; use --template custom for {frames}"
            )
    else:
        raise ValueError(f"unknown template {template!r}; choose from: {', '.join(list_templates())}")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rel_master = os.path.relpath(Path(master).resolve(), out.resolve()).replace(os.sep, "/")

    spec_frames = []
    for i, (note, dur, events) in enumerate(tpl["frames"]):
        fid = f"f{i}"
        entry: dict = {"id": fid, "base": "master" if i == 0 else f"f{i - 1}", "duration_ms": dur, "note": note}
        if events:
            entry["events"] = events
        if i > 0:
            patch_name = f"{fid}.patch"
            entry["patch"] = patch_name
            stub = out / patch_name
            if not stub.exists():
                stub.write_text(
                    f"# {name} / {fid}: {note}\n"
                    f"# This frame starts as a copy of {entry['base']}; the edits below are applied on top.\n"
                    "# Commands: at / move / copy / shift / set / fill / replace / flip x\n"
                    "#   (see skills/pixelsmith/references/patch-format.md)\n"
                    "# Inspect coordinates with: pixelsmith show <master.pgrid> --region X,Y,W,H\n"
                    "\n",
                    encoding="utf-8",
                )
        spec_frames.append(entry)

    spec = {
        "name": name,
        "master": rel_master,
        "loop": tpl["loop"],
        "anchor": tpl["anchor"],
        "root_motion": tpl["root_motion"],
        "ppu": ppu,
        "pivot": "bottom",
        "checks": tpl["checks"],
        "frames": spec_frames,
    }
    (out / "spec.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    return spec
