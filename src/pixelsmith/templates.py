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
from typing import Dict, List, Optional, Tuple

# (note, duration_ms, events)
Frame = tuple

PRODUCTION_MIN_FRAMES: Dict[str, int] = {
    "idle": 12,
    "walk": 12,
    "run": 12,
    "jump": 12,
    "attack": 12,
    "attack_hero": 12,
    "attack_enemy": 16,
    "hurt": 12,
    "death": 14,
    "power_up": 12,
}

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
    "jump": {
        "description": "6-pose jump arc: takeoff squash, rise, apex invert, fall, land squash, recover. Does not loop.",
        "loop": False,
        "anchor": "none",
        "root_motion": True,
        "checks": {"centroid_tolerance": 5.0, "max_changed_ratio": 0.7},
        "frames": [
            ("Takeoff: squash down on planted feet, knees bent, arms coiled back.", 100, []),
            ("Rise: stretch upward off the ground, legs extending, arms driving up.", 70, []),
            ("Apex: invert at peak height; hang slightly as vertical velocity reverses, secondary parts float high.", 130, []),
            ("Fall: accelerate downward, limbs and secondary parts trail upward.", 70, []),
            ("Land: contact squash on ground row absorbing impact, secondary parts overshoot down.", 100, ["land"]),
            ("Recover: ease back upright to neutral stance.", 120, []),
        ],
    },
    "attack": {
        "description": "5-frame crunchy high-to-low melee attack: high coil, giant serrated smear fan, 2x hit-stop, follow-through, recovery. Does not loop.",
        "loop": False,
        "anchor": "bottom",
        "root_motion": True,
        "checks": {"centroid_tolerance": 4.0, "max_changed_ratio": 0.6},
        "frames": [
            ("Anticipation: pull weapon/limb HIGH overhead behind shoulder, rear foot braced.", 110, []),
            ("Anticipation hold: coil deeper at peak high windup (2x hold) to sell impending power.", 130, []),
            ("Smear snap: explosive HIGH-to-LOW cleave through target with giant vfx_smear_fan style serrated + vfx_dust style pushoff (fast 55ms smear).", 55, []),
            ("Hit / Follow-through: hold extended low impact (~2x hit-stop) with decaying serrated vfx_smear_arc + directional vfx_impact style splash.", 135, ["hit"]),
            ("Recovery: clear VFX and ease weapon cleanly back to neutral ready stance.", 110, []),
        ],
    },
    "attack_hero": {
        "description": "Snappy player high-to-low melee attack: 1f high coil, explosive serrated smear fan, 2x hit-stop splash, settle. Does not loop.",
        "loop": False,
        "anchor": "bottom",
        "root_motion": True,
        "checks": {"centroid_tolerance": 4.0, "max_changed_ratio": 0.65},
        "frames": [
            ("Neutral: alert ready stance before the snap.", 100, []),
            ("Anticipation: crisp 1-pose high-guard coil back, weapon raised overhead.", 80, []),
            ("Smear snap: explosive high-to-low cleave with giant vfx_smear_fan style serrated + foot pushoff dust (fast 55ms smear).", 55, []),
            ("Hit / Follow-through: hold low overshoot impact (~2x hit-stop) with decaying serrated arc + impact splash; cloth/hair whips forward.", 130, ["hit"]),
            ("Settle: clear VFX and snap cleanly back into ready stance.", 110, []),
        ],
    },
    "attack_enemy": {
        "description": "Telegraphed enemy high-to-low melee attack: 3f readable overhead telegraph, heavy serrated smear fan, 2x hit-stop, slow recover. Does not loop.",
        "loop": False,
        "anchor": "bottom",
        "root_motion": True,
        "checks": {"centroid_tolerance": 5.0, "max_changed_ratio": 0.75},
        "frames": [
            ("Guard: grounded stance before winding up.", 110, []),
            ("Telegraph 1: pull weapon and shoulders back, clear silhouette shift.", 110, []),
            ("Telegraph 2: coil deeper onto rear foot, weapon/claws raised HIGH overhead.", 125, []),
            ("Telegraph hold: peak high windup held so the player can read and react.", 140, []),
            ("Heavy smear snap: explosive HIGH-to-LOW cleave with giant vfx_smear_fan style serrated + pushoff dust (fast 60ms smear).", 60, []),
            ("Hit / Overshoot: heavy low impact follow-through (~2x hit-stop) with decaying smear arc + impact splash.", 140, ["hit"]),
            ("Slow recover: clear VFX, drag weapon back and ease toward guard.", 140, []),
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
    "power_up": {
        "description": "Charge/power-up: coil, charge swell, peak release, settle. Does not loop.",
        "loop": False,
        "anchor": "bottom",
        "root_motion": False,
        "checks": {"silhouette_tolerance": 0.4, "centroid_tolerance": 3.0, "max_changed_ratio": 0.6},
        "frames": [
            ("Neutral: grounded stance before gathering energy.", 120, []),
            ("Coil: crouch slightly and pull limbs inward as charge begins.", 90, []),
            ("Charge swell: chest/aura expands outward and upward, silhouette swells.", 110, []),
            ("Peak release: maximum lift and flare at energy burst.", 130, ["peak"]),
            ("Settle: aura subsides, shoulders drop back into energized idle.", 120, []),
        ],
    },
}

# Key-pose frame roles (aligned 1:1 with TEMPLATES[name]["frames"]) kept separate
# from TEMPLATES[*]["frames"] 3-tuples for backward compatibility.
TEMPLATE_FRAME_ROLES: Dict[str, Tuple[str, ...]] = {
    "run": ("neutral", "impact_squash", "follow_through", "neutral", "impact_squash", "follow_through"),
    "jump": ("anticipation", "follow_through", "overshoot", "follow_through", "impact_squash", "recovery"),
    "attack": ("anticipation", "anticipation", "breakdown_smear", "impact_squash", "recovery"),
    "attack_hero": ("neutral", "anticipation", "breakdown_smear", "impact_squash", "recovery"),
    "attack_enemy": (
        "neutral",
        "anticipation",
        "anticipation",
        "anticipation",
        "breakdown_smear",
        "impact_squash",
        "recovery",
    ),
    "hurt": ("impact_squash", "follow_through", "recovery"),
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
    "snappy": "punchy game feel: key poses plus snappy in-betweens, fast frames, hit-stop on events, anticipation and smear",
}

_COMMANDS = (
    "# Commands: at / move / copy / shift / set / fill / replace / flip x\n"
    "#   (see skills/pixelsmith/references/patch-format.md)\n"
    "# Inspect coordinates with: pixelsmith show <master.pgrid> --region X,Y,W,H\n"
)


def _distribute_inbetweens(
    keys: List[tuple],
    gap_indices: List[tuple[int, int]],
    total_in: int,
    style: str,
) -> List[int]:
    """Distribute `total_in` in-betweens across `gap_indices` proportionally, hitting exact count."""
    g = len(gap_indices)
    if total_in <= 0 or g == 0:
        return [0] * g
    weights: List[float] = []
    for i, nxt in gap_indices:
        w = float(min(keys[i][1], 180) + min(keys[nxt][1], 180))
        if style == "snappy" and (keys[i][2] or keys[nxt][2]):
            w *= 0.5
        weights.append(w)
    base = total_in // g
    rem = total_in % g
    counts = [base] * g
    if rem > 0:
        ranked = sorted(range(g), key=lambda idx: (-weights[idx], idx))
        for idx in ranked[:rem]:
            counts[idx] += 1
    return counts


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
    *,
    role: Optional[str] = None,
    with_contracts: bool = False,
    normal_maps: bool = False,
    normal_y_convention: str = "opengl",
) -> dict:
    """Write spec.json and patch stubs into out_dir. Returns the spec dict.

    style: sketch | limited | smooth | snappy (see STYLE_HELP). `smooth` and `snappy` insert in-betweens.
    playback: loop | once | pingpong (default: the template's own).
    """
    if style not in STYLE_HELP:
        raise ValueError(f"unknown style {style!r}; choose from: {', '.join(STYLE_HELP)}")
    if playback not in (None, "loop", "once", "pingpong"):
        raise ValueError(f"playback must be loop, once or pingpong (got {playback!r})")
    if inbetweens not in (None, 0) and style not in ("smooth", "snappy"):
        raise ValueError("in-between frames are only scaffolded for 'smooth' or 'snappy' styles")
    if inbetweens is not None and (inbetweens < 0 or inbetweens > 3):
        raise ValueError("inbetweens must be between 0 and 3")
    if frames is not None and frames < 1:
        raise ValueError("frames must be at least 1")

    raw_key_roles: Optional[List[str]] = None
    if template == "custom":
        if style in ("sketch", "limited") or inbetweens == 0:
            n_keys = frames or 4
        else:
            n_keys = min(4, frames) if frames is not None else 4
        raw_key_poses = [(f"Frame {i}: describe what changes here.", 100, []) for i in range(n_keys)]
        tpl = {
            "loop": True,
            "anchor": "bottom",
            "root_motion": False,
            "checks": {},
            "frames": raw_key_poses,
        }
    elif template in TEMPLATES:
        tpl = TEMPLATES[template]
        raw_key_poses = list(tpl["frames"])
        if template in TEMPLATE_FRAME_ROLES:
            raw_key_roles = list(TEMPLATE_FRAME_ROLES[template])
        n_keys = len(raw_key_poses)
        if frames is not None:
            if style in ("smooth", "snappy") and frames < n_keys:
                raise ValueError(
                    f"template {template!r} requires at least {n_keys} key poses for {style!r} style (got {frames})"
                )
            if style in ("sketch", "limited") and frames < n_keys:
                if frames == 1:
                    raw_key_poses = [raw_key_poses[0]]
                    if raw_key_roles is not None:
                        raw_key_roles = [raw_key_roles[0]]
                else:
                    picks = [round(idx * (n_keys - 1) / (frames - 1)) for idx in range(frames)]
                    raw_key_poses = [raw_key_poses[idx] for idx in picks]
                    if raw_key_roles is not None:
                        raw_key_roles = [raw_key_roles[idx] for idx in picks]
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

    keys = [(note, _style_duration(style, dur, bool(events)), events) for note, dur, events in raw_key_poses]
    if style == "snappy" and len(keys) >= 4 and len({d for _, d, _ in keys}) == 1:
        keys[0] = (keys[0][0], keys[0][1] + 20, keys[0][2])

    gap_indices = [
        (i, i + 1 if i + 1 < len(keys) else 0)
        for i in range(len(keys))
        if (i + 1 < len(keys)) or (cyclic and len(keys) > 1)
    ]
    if frames is not None:
        if template == "custom" and (style in ("sketch", "limited") or inbetweens == 0):
            gap_counts = [0] * len(gap_indices)
        else:
            gap_counts = _distribute_inbetweens(keys, gap_indices, max(0, frames - len(keys)), style)
    elif style in ("smooth", "snappy"):
        if inbetweens is not None:
            gap_counts = [inbetweens] * len(gap_indices)
        else:
            role_norm = (role or "").strip().lower()
            if template == "attack" and role_norm in ("enemy", "enemy_sprite", "boss"):
                target_min = 16
            else:
                target_min = PRODUCTION_MIN_FRAMES.get(template, 12)
            gap_counts = _distribute_inbetweens(keys, gap_indices, max(0, target_min - len(keys)), style)
    else:
        gap_counts = [0] * len(gap_indices)
    gap_map = {i: (nxt, cnt) for (i, nxt), cnt in zip(gap_indices, gap_counts)}

    spec_frames: List[dict] = []

    def write_stub(patch_name: str, header: str, extra: str = "") -> None:
        stub = out / patch_name
        if not stub.exists():
            stub.write_text(header + extra + _COMMANDS + "\n", encoding="utf-8")

    for i, (note, dur, events) in enumerate(keys):
        fid = f"f{i}"
        entry: dict = {"id": fid, "kind": "key", "base": "master" if i == 0 else f"f{i - 1}", "duration_ms": dur, "note": note}
        if raw_key_roles is not None:
            entry["role"] = raw_key_roles[i]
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

        if i not in gap_map:
            continue
        nxt, n_gap = gap_map[i]
        if n_gap <= 0:
            continue
        gap_ms = 0.55 * (dur + keys[nxt][1]) / 2.0
        for j in range(1, n_gap + 1):
            bid = f"{fid}_{j}"
            note_b = (
                f"In-between of f{i} and f{nxt}: about {j}/{n_gap + 1} of the way from f{i} toward f{nxt}."
            )
            ib_entry: dict = {
                "id": bid,
                "kind": "inbetween",
                "between": [fid, f"f{nxt}"],
                "base": fid,
                "patch": f"{bid}.patch",
                "duration_ms": _r10(max(40, gap_ms)),
                "note": note_b,
            }
            if raw_key_roles is not None:
                ib_entry["role"] = (
                    "follow_through"
                    if raw_key_roles[i] in ("impact_squash", "overshoot", "follow_through")
                    else "neutral"
                )
            spec_frames.append(ib_entry)
            write_stub(
                f"{bid}.patch",
                f"# {name} / {bid} (in-between): {note_b}\n"
                f"# This frame starts as a copy of {fid}; move only part of the way to f{nxt}.\n",
                "# Ease: stay closer to the pose the motion is slowing into.\n"
                "# Overlap: let one part (face, arm, tail, cloth) lead or lag by one frame so the motion\n"
                "#   does not move as a single block.\n",
            )

    checks = dict(tpl["checks"])
    if style in ("smooth", "snappy") and ((frames is None and inbetweens is None) or len(spec_frames) >= 12):
        checks["min_frames"] = max(12, len(spec_frames))
    elif style == "smooth" and not loop and len(spec_frames) < 6:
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
    if normal_maps:
        from .normal_map import normalize_y_convention

        spec["normal_maps"] = True
        spec["normal_y_convention"] = normalize_y_convention(normal_y_convention)
    spec_path = out / "spec.json"
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")

    if with_contracts:
        from .anim import load_spec
        from .choreo import ACTION_CLASSES, init_choreography

        sp_obj = load_spec(str(spec_path))
        action_cls = template if template in ACTION_CLASSES else ("slash" if template == "attack" else "custom")
        choreo_plan = init_choreography(
            spec=sp_obj,
            anatomy_rel=sp_obj.anatomy or "body",
            action_class=action_cls,
        )
        (out / "choreography.json").write_text(json.dumps(choreo_plan, indent=2) + "\n", encoding="utf-8")
        mp_preset = template if template in MOTION_LAYER_PROFILES else None
        motion_plan = init_motion_plan_for_spec(sp_obj, preset=mp_preset)
        (out / "motion_plan.json").write_text(json.dumps(motion_plan, indent=2) + "\n", encoding="utf-8")
        spec["choreography"] = "choreography.json"
        spec["motion_plan"] = "motion_plan.json"
        spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")

    return spec


MOTION_LAYER_PROFILES: dict[str, dict] = {
    "idle": {
        "execution_profile": "character_cyclic",
        "motion_layers": ["primary", "secondary_follow_through", "micro_detail"],
        "spring": {"omega0": 11.0, "zeta_rel": 0.20, "zeta_drag": 0.18, "gain": 1.6, "max_disp_px": 1},
        "squash_peak": 1.05,
        "squash_dip": 0.95,
    },
    "walk": {
        "execution_profile": "character_cyclic",
        "motion_layers": ["primary", "secondary_follow_through"],
        "spring": {"omega0": 12.0, "zeta_rel": 0.18, "zeta_drag": 0.17, "gain": 1.8, "max_disp_px": 2},
        "squash_peak": 1.06,
        "squash_dip": 0.94,
    },
    "run": {
        "execution_profile": "character_cyclic",
        "motion_layers": ["primary", "secondary_follow_through"],
        "spring": {"omega0": 14.0, "zeta_rel": 0.15, "zeta_drag": 0.15, "gain": 2.1, "max_disp_px": 2},
        "squash_peak": 1.08,
        "squash_dip": 0.92,
    },
    "jump": {
        "execution_profile": "character_action",
        "motion_layers": ["primary", "secondary_follow_through"],
        "spring": {"omega0": 14.0, "zeta_rel": 0.16, "zeta_drag": 0.16, "gain": 2.2, "max_disp_px": 2},
        "squash_peak": 1.10,
        "squash_dip": 0.90,
    },
    "attack": {
        "execution_profile": "character_action",
        "motion_layers": ["primary", "secondary_follow_through"],
        "spring": {"omega0": 15.0, "zeta_rel": 0.14, "zeta_drag": 0.14, "gain": 2.2, "max_disp_px": 2},
        "squash_peak": 1.08,
        "squash_dip": 0.92,
    },
    "attack_hero": {
        "execution_profile": "character_action",
        "motion_layers": ["primary", "secondary_follow_through"],
        "spring": {"omega0": 16.0, "zeta_rel": 0.13, "zeta_drag": 0.13, "gain": 2.4, "max_disp_px": 2},
        "squash_peak": 1.08,
        "squash_dip": 0.92,
    },
    "attack_enemy": {
        "execution_profile": "character_action",
        "motion_layers": ["primary", "secondary_follow_through"],
        "spring": {"omega0": 12.0, "zeta_rel": 0.18, "zeta_drag": 0.18, "gain": 2.0, "max_disp_px": 2},
        "squash_peak": 1.09,
        "squash_dip": 0.91,
    },
    "hurt": {
        "execution_profile": "character_action",
        "motion_layers": ["primary", "secondary_follow_through"],
        "spring": {"omega0": 16.0, "zeta_rel": 0.25, "zeta_drag": 0.22, "gain": 2.0, "max_disp_px": 2},
        "squash_peak": 1.06,
        "squash_dip": 0.94,
    },
    "death": {
        "execution_profile": "character_action",
        "motion_layers": ["primary", "secondary_follow_through"],
        "spring": {"omega0": 9.0, "zeta_rel": 0.35, "zeta_drag": 0.30, "gain": 1.5, "max_disp_px": 2},
        "squash_peak": 1.0,
        "squash_dip": 0.92,
    },
    "power_up": {
        "execution_profile": "character_action",
        "motion_layers": ["primary", "secondary_follow_through", "micro_detail"],
        "spring": {"omega0": 15.0, "zeta_rel": 0.15, "zeta_drag": 0.15, "gain": 2.1, "max_disp_px": 2},
        "squash_peak": 1.10,
        "squash_dip": 0.92,
    },
    "custom": {
        "execution_profile": "character_cyclic",
        "motion_layers": ["primary", "secondary_follow_through"],
        "spring": {"omega0": 12.0, "zeta_rel": 0.20, "zeta_drag": 0.18, "gain": 1.6, "max_disp_px": 1},
        "squash_peak": 1.05,
        "squash_dip": 0.95,
    },
}

_SOFT_PART_HINTS = (
    "scarf", "cape", "cloak", "vine", "tail", "hair", "ribbon", "tassel", "banner", "cloth", "leaf", "plume",
)


def init_motion_plan_for_spec(
    spec,
    *,
    preset: Optional[str] = None,
    visual_plan: Optional[dict] = None,
) -> dict:
    """Create a valid `pixelsmith-motion-plan/1` scaffold matched to an AnimSpec & rig."""
    from .motion_plan import MOTION_PLAN_SCHEMA, RIGID_MATERIAL_CLASSES, validate_motion_plan

    p_key = preset if preset in MOTION_LAYER_PROFILES else None
    if p_key is None:
        nm_low = spec.name.lower()
        for cand in (
            "attack_hero",
            "attack_enemy",
            "power_up",
            "jump",
            "idle",
            "walk",
            "run",
            "attack",
            "hurt",
            "death",
        ):
            if (
                cand in nm_low
                or (cand == "attack" and ("slash" in nm_low or "strike" in nm_low))
                or (cand == "power_up" and ("powerup" in nm_low or "power-up" in nm_low))
            ):
                p_key = cand
                break
    p_key = p_key or "custom"
    prof = MOTION_LAYER_PROFILES[p_key]

    exec_profile = prof["execution_profile"]
    if not spec.loop and exec_profile == "character_cyclic":
        exec_profile = "character_action"
    elif spec.loop and exec_profile == "character_action":
        exec_profile = "character_cyclic"

    # Collect surface classes from visual_plan.materials
    surface_by_part: dict[str, str] = {}
    if isinstance(visual_plan, dict) and isinstance(visual_plan.get("materials"), dict):
        for mat in visual_plan["materials"].values():
            if not isinstance(mat, dict):
                continue
            sc = str(mat.get("surface_class", "")).strip().lower()
            for pname in mat.get("assigned_parts") or ():
                surface_by_part[str(pname)] = sc

    anat = getattr(spec, "anatomy_spec", None)
    lspec = getattr(spec, "layers_spec", None)
    operators: list[dict] = []

    if anat is not None and anat.parts:
        # Select primary driver part (prefer torso/body/root, then first root part)
        drv = None
        for cand in ("torso", "body", "root", "trunk"):
            if cand in anat.parts:
                drv = cand
                break
        if drv is None:
            roots = [pn for pn, pdef in anat.parts.items() if pdef.parent is None]
            drv = roots[0] if roots else anat.part_names[0]

        # Collect event triggers respecting cyclic vs one-shot contract
        spring_evs: list[dict] = []
        if not spec.loop and p_key in ("attack", "attack_hero", "attack_enemy", "hurt", "jump", "power_up"):
            seen_ev: set[str] = set()
            for fs in spec.frames:
                for ev in (fs.events or ()):
                    if ev not in seen_ev:
                        seen_ev.add(ev)
                        spring_evs.append({
                            "trigger_event": ev,
                            "offset_ms": 0.0,
                            "amp": -180.0,
                            "tau_s": 0.12,
                            "recurrence": "one_shot",
                        })

        # Detect non-rigid soft secondary parts eligible for spring + anchored_shear
        soft_parts: list[str] = []
        for pname in anat.part_names:
            if pname == drv:
                continue
            scls = surface_by_part.get(pname, "")
            if scls in RIGID_MATERIAL_CLASSES:
                continue
            low = pname.lower()
            if scls in ("cloth", "foliage", "hair", "organic") or any(h in low for h in _SOFT_PART_HINTS):
                soft_parts.append(pname)

        if soft_parts:
            spr_id = f"{soft_parts[0]}_spring"
            spr_cfg = dict(prof["spring"])
            spr_op: dict = {
                "id": spr_id,
                "kind": "spring_follow",
                "driver_part": drv,
                "axis": "y",
                "omega0": spr_cfg["omega0"],
                "zeta_rel": spr_cfg["zeta_rel"],
                "zeta_drag": spr_cfg["zeta_drag"],
                "gain": spr_cfg["gain"],
                "max_disp_px": spr_cfg["max_disp_px"],
                "hysteresis_px": 0.25,
                "dt_q_ms": 5.0,
            }
            if spring_evs:
                spr_op["events"] = spring_evs
            operators.append(spr_op)

            for idx, sp_name in enumerate(soft_parts[:2]):
                tlayer = None
                if lspec is not None:
                    for sdef in lspec.segments.values():
                        if sdef.part == sp_name:
                            tlayer = sdef.layer
                            break
                is_hang = any(k in sp_name.lower() for k in ("vine", "hair"))
                sh_axis = "x" if is_hang else "y"
                anchor_edge = "top" if is_hang else "right"
                sh_op: dict = {
                    "id": f"{sp_name}_shear_{idx}" if idx else f"{sp_name}_shear",
                    "kind": "anchored_shear",
                    "part": sp_name,
                    "source_spring_id": spr_id,
                    "axis": sh_axis,
                    "anchor_edge": anchor_edge,
                    "anchor_lock_lines": 3,
                    "curve": "quadratic",
                    "bounds_policy": "clip",
                    "layer_collision": "under",
                }
                if tlayer is not None:
                    sh_op["target_layer"] = tlayer
                operators.append(sh_op)

    if not operators:
        # Safe fallback for flat specs or rigid-only rigs: subtle no-op/organic breath plan
        if anat is None:
            fids = [fs.id for fs in spec.frames]
            scales: dict[str, float] = {}
            n = len(fids)
            for idx, fid in enumerate(fids):
                if n >= 4 and idx == n // 3:
                    scales[fid] = prof["squash_peak"]
                elif n >= 4 and idx == (2 * n) // 3:
                    scales[fid] = prof["squash_dip"]
                else:
                    scales[fid] = 1.0
            operators.append({
                "id": f"{spec.name}_elastic",
                "kind": "squash_stretch",
                "anchor": "bottom",
                "preserve_volume": True,
                "frame_scales": scales,
                "bounds_policy": "clip",
            })
        else:
            drv = next((c for c in ("torso", "body", "root", "trunk") if c in anat.parts), anat.part_names[0])
            operators.append({
                "id": f"{spec.name}_cycle",
                "kind": "cycle_driver",
                "part": drv,
                "offsets": {spec.frames[0].id: [0, 0]} if spec.frames else {"f0": [0, 0]},
                "with_children": True,
                "collision_policy": "under",
            })

    plan = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": exec_profile,
        "motion_layers": list(prof["motion_layers"]),
        "operators": operators,
    }
    return validate_motion_plan(plan, spec=spec, anatomy_spec=anat, layers_spec=lspec, visual_plan=visual_plan)

