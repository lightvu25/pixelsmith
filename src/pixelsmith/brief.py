"""The brief: one settings file for what to make, modeled on AI sprite tools' "Create Image" dialog.

Sections mirror that dialog (Guidance, Init image, General) plus an Animation section.
Unset fields are ``null``. An agent runs ``pixelsmith brief ask`` and puts the unset
fields to the user instead of guessing, then ``pixelsmith brief set key=value``.

    {
      "description": "cute wizard",
      "guidance":   {"camera_view": "none", "direction": "south", "outline": "selective", "detail": "high"},
      "init_image": {"use": false, "path": null},
      "general":    {"output": "new_file", "remove_background": true, "size": [32, 32],
                     "palette": "sweetie16", "ppu": 32, "advanced": {}},
      "animation":  {"type": "walk", "style": "smooth", "frames": null, "playback": "loop",
                     "fps": null, "inbetweens": 1}
    }
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .ground import GROUND_POLICIES
from .palette import load_palette
from .templates import list_templates

BRIEF_FILE = "brief.json"
PIPELINE_MODES: Tuple[str, ...] = ("pure_2d", "hybrid_3d_2d")
MOTION_BACKENDS: Tuple[str, ...] = ("auto", "blender", "python_25d", "none")


class BriefError(ValueError):
    pass


OPTIONS: Dict[str, List[str]] = {
    "guidance.camera_view": ["none", "side", "front", "top-down", "isometric"],
    "guidance.direction": ["south", "north", "east", "west", "south-east", "south-west", "north-east", "north-west"],
    "guidance.outline": ["lineless", "single_color", "selective"],
    "guidance.detail": ["low", "medium", "high"],
    "general.output": ["new_file", "new_frame", "new_layer"],
    "general.normal_y_convention": ["opengl", "directx"],
    "animation.type": list_templates(),
    "animation.style": ["sketch", "limited", "smooth", "snappy"],
    "animation.playback": ["loop", "once", "pingpong"],
    "asset_role": [
        "character_sprite",
        "enemy_sprite",
        "scene_background",
        "prop",
        "tileset",
        "ui",
        "vfx",
        "game_sprite",
    ],
    "pipeline_mode": list(PIPELINE_MODES),
    "motion_backend": list(MOTION_BACKENDS),
    "ground_policy": list(GROUND_POLICIES),
}

# Defaults offered to the user when a field is unset. Fields in REQUIRED have no default.
DEFAULTS: Dict[str, Any] = {
    "guidance.camera_view": "none",
    "guidance.direction": "south",
    "guidance.outline": "selective",
    "guidance.detail": "medium",
    "init_image.use": False,
    "general.output": "new_file",
    "general.remove_background": True,
    "general.normal_maps": False,
    "general.normal_y_convention": "opengl",
    "animation.type": "idle",
    "animation.style": "smooth",
    "animation.playback": "loop",
    "animation.inbetweens": 1,
    "pipeline_mode": "pure_2d",
    "motion_backend": "auto",
    "ground_policy": "fixed_floor",
}
REQUIRED: Tuple[str, ...] = ("description", "general.size", "general.palette")

HELP: Dict[str, str] = {
    "description": "what to make, e.g. 'cute wizard', 'medieval knight', 'fireball'",
    "guidance.camera_view": "camera angle (a light guide, not strict)",
    "guidance.direction": "which way the character faces (a light guide, not strict)",
    "guidance.outline": "lineless = no outline; single_color = one dark outline; selective = outline darker shades of the neighbors",
    "guidance.detail": "how much detail to draw",
    "init_image.use": "start from a reference image? (set init=PATH or init=none)",
    "general.output": "new_file = save files; new_frame / new_layer = hand off into the open Aseprite sprite (a hint for MCP use)",
    "general.remove_background": "make a solid background transparent",
    "general.size": "sprite size in pixels, e.g. 32x32",
    "general.palette": "preset name (sweetie16, pico8, gameboy, 1bit), a .hex/.gpl file, 'a,b,c' hex colors, or extract:N",
    "general.ppu": "Unity pixels-per-unit (usually the sprite size)",
    "general.normal_maps": "export per-frame and packed-sheet _normal.png tangent-space normal maps for 2D lighting",
    "general.normal_y_convention": "normal map green channel convention: opengl (+Y up, Unity/Godot) or directx (-Y down)",
    "animation.type": "which animation to make",
    "animation.style": "sketch = rough key poses only; limited = few frames, retro; smooth = in-betweens and easing; snappy = punchy game feel",
    "animation.frames": "frame count (custom type only; other types use their template)",
    "animation.playback": "loop, once, or pingpong",
    "animation.fps": "override timing with a constant frame rate (leave unset to use eased timing)",
    "animation.inbetweens": "in-between frames inserted between key poses (smooth style)",
    "asset_role": "deliverable kind (character_sprite, enemy_sprite, scene_background, prop, tileset, ui, vfx, game_sprite)",
    "animations": "comma-separated animation names, e.g. run,idle,attack,death",
    "export_scale": "integer nearest-neighbor scale factor for final export (default 1)",
    "pipeline_mode": "Stage-0 production mode: pure_2d (hand-authored pixel art) or hybrid_3d_2d (3D/2.5D motion foundation + 2D pixel craft)",
    "motion_backend": "motion foundation backend for hybrid_3d_2d (auto, blender, python_25d, or none for pure_2d)",
    "ground_policy": "ground plane contract: fixed_floor (0px downward penetration) or unconstrained (top-down / airborne)",
    "ground_y": "optional explicit floor row index (0 <= ground_y < canvas height) shared across fixed_floor clips",
}

ALIASES: Dict[str, str] = {
    "description": "description", "desc": "description", "prompt": "description",
    "asset_role": "asset_role", "role": "asset_role",
    "animations": "animations", "anims": "animations",
    "export_scale": "export_scale",
    "pipeline_mode": "pipeline_mode", "mode": "pipeline_mode",
    "motion_backend": "motion_backend", "backend": "motion_backend",
    "ground_policy": "ground_policy",
    "ground_y": "ground_y",
    "camera": "guidance.camera_view", "camera_view": "guidance.camera_view", "view": "guidance.camera_view",
    "direction": "guidance.direction", "dir": "guidance.direction", "facing": "guidance.direction",
    "outline": "guidance.outline", "detail": "guidance.detail", "details": "guidance.detail",
    "init": "init_image.path", "init_image": "init_image.path",
    "output": "general.output", "remove_bg": "general.remove_background",
    "remove_background": "general.remove_background", "size": "general.size",
    "palette": "general.palette", "ppu": "general.ppu", "seed": "general.advanced.seed",
    "normal_maps": "general.normal_maps", "normal_y_convention": "general.normal_y_convention",
    "colors": "general.advanced.colors",
    "type": "animation.type", "animation": "animation.type", "style": "animation.style",
    "frames": "animation.frames", "playback": "animation.playback", "fps": "animation.fps",
    "inbetweens": "animation.inbetweens",
}

_INT_FIELDS = {"general.ppu", "animation.frames", "animation.fps", "animation.inbetweens",
               "general.advanced.seed", "general.advanced.colors", "export_scale"}
_NONNEG_INT_FIELDS = {"ground_y"}
_BOOL_FIELDS = {"general.remove_background", "general.normal_maps"}


def new_brief() -> dict:
    """A brief with every field unset (null)."""
    return {
        "description": None,
        "asset_role": None,
        "animations": None,
        "export_scale": None,
        "pipeline_mode": None,
        "motion_backend": None,
        "ground_policy": None,
        "ground_y": None,
        "guidance": {"camera_view": None, "direction": None, "outline": None, "detail": None},
        "init_image": {"use": None, "path": None},
        "general": {
            "output": None,
            "remove_background": None,
            "size": None,
            "palette": None,
            "ppu": None,
            "normal_maps": None,
            "normal_y_convention": None,
            "advanced": {},
        },
        "animation": {"type": None, "style": None, "frames": None, "playback": None, "fps": None,
                      "inbetweens": None},
    }


def _get(brief: dict, dotted: str) -> Any:
    node: Any = brief
    for part in dotted.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def _set(brief: dict, dotted: str, value: Any) -> None:
    node = brief
    parts = dotted.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def _parse_bool(raw: str) -> bool:
    v = raw.strip().lower()
    if v in ("true", "yes", "y", "1", "on"):
        return True
    if v in ("false", "no", "n", "0", "off"):
        return False
    raise BriefError(f"expected yes/no, got {raw!r}")


def set_value(brief: dict, key: str, raw: str) -> str:
    """Set one field from a command-line string. Returns the canonical dotted key."""
    dotted = ALIASES.get(key.lower().replace("-", "_"), key)
    if dotted == "init_image.path":
        if raw.strip().lower() in ("none", "no", ""):
            _set(brief, "init_image.use", False)
            _set(brief, "init_image.path", None)
        else:
            _set(brief, "init_image.use", True)
            _set(brief, "init_image.path", raw)
        return dotted
    known = set(ALIASES.values()) | {"general.advanced.seed", "general.advanced.colors"}
    if dotted not in known and not dotted.startswith("general.advanced."):
        raise BriefError(f"unknown field {key!r}. Valid: {', '.join(sorted(set(ALIASES)))}")
    value: Any = raw
    if raw.strip().lower() in ("null", "unset", "-"):
        value = None
    elif dotted == "general.size":
        try:
            w, h = raw.lower().split("x")
            value = [int(w), int(h)]
        except ValueError as exc:
            raise BriefError(f"size must look like 32x32, got {raw!r}") from exc
        if value[0] < 1 or value[1] < 1:
            raise BriefError("size must be positive")
    elif dotted in _INT_FIELDS:
        try:
            value = int(raw)
        except ValueError as exc:
            raise BriefError(f"{dotted} must be a whole number, got {raw!r}") from exc
        if value < 1:
            raise BriefError(f"{dotted} must be at least 1")
    elif dotted in _NONNEG_INT_FIELDS:
        try:
            value = int(raw)
        except ValueError as exc:
            raise BriefError(f"{dotted} must be a whole number, got {raw!r}") from exc
        if value < 0:
            raise BriefError(f"{dotted} must be at least 0")
    elif dotted in _BOOL_FIELDS:
        value = _parse_bool(raw)
    elif dotted == "animations":
        if raw.strip().startswith("["):
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise BriefError(f"animations must be a comma-separated list or JSON array: {exc}") from exc
            if not isinstance(parsed, list) or not all(isinstance(x, str) and x.strip() for x in parsed):
                raise BriefError("animations JSON array must contain non-empty strings")
            value = [x.strip().lower() for x in parsed]
        else:
            items = [part.strip().lower() for part in raw.split(",") if part.strip()]
            if not items:
                raise BriefError("animations must contain at least one animation name")
            value = items
    elif dotted in OPTIONS:
        value = raw.lower()
        if value not in OPTIONS[dotted]:
            raise BriefError(f"{dotted} must be one of: {', '.join(OPTIONS[dotted])} (got {raw!r})")
    elif dotted == "general.palette":
        if not raw.lower().startswith("extract:"):
            try:
                load_palette(raw)
            except ValueError as exc:
                raise BriefError(str(exc)) from exc
    _set(brief, dotted, value)
    return dotted


def load_brief(path: str) -> dict:
    p = Path(path)
    if p.is_dir():
        p = p / BRIEF_FILE
    if not p.exists():
        raise BriefError(f"brief not found: {p} (create one with `pixelsmith brief init`)")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BriefError(f"{p}: invalid JSON ({exc})") from exc
    base = new_brief()
    for section in ("guidance", "init_image", "general", "animation"):
        base[section].update(raw.get(section, {}) or {})
    base["description"] = raw.get("description")
    base["asset_role"] = raw.get("asset_role")
    base["animations"] = raw.get("animations")
    base["export_scale"] = raw.get("export_scale")
    base["pipeline_mode"] = raw.get("pipeline_mode")
    base["motion_backend"] = raw.get("motion_backend")
    base["ground_policy"] = raw.get("ground_policy")
    base["ground_y"] = raw.get("ground_y")
    return base


def save_brief(brief: dict, path: str) -> Path:
    p = Path(path)
    if p.is_dir():
        p = p / BRIEF_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(brief, indent=2) + "\n", encoding="utf-8")
    return p


def apply_style(brief: dict, style: Optional[dict]) -> dict:
    """Fill unset size/palette/ppu from a project style.json (does not overwrite set values)."""
    out = copy.deepcopy(brief)
    if not style:
        return out
    if _get(out, "general.size") is None and style.get("size"):
        _set(out, "general.size", list(style["size"]))
    if _get(out, "general.palette") is None and style.get("palette"):
        pal = style["palette"]
        _set(out, "general.palette", ",".join(pal) if isinstance(pal, list) else str(pal))
    if _get(out, "general.ppu") is None and style.get("ppu"):
        _set(out, "general.ppu", int(style["ppu"]))
    return out


def effective(brief: dict) -> dict:
    """The brief with defaults filled in for unset optional fields (required fields stay null)."""
    out = copy.deepcopy(brief)
    for dotted, default in DEFAULTS.items():
        if _get(out, dotted) is None:
            _set(out, dotted, default)
    if _get(out, "general.ppu") is None and _get(out, "general.size"):
        _set(out, "general.ppu", max(_get(out, "general.size")))
    return out


def missing(brief: dict) -> List[Tuple[str, bool]]:
    """Unset fields as (dotted_key, required). Optional fields that have defaults are included."""
    out: List[Tuple[str, bool]] = []
    for key in REQUIRED:
        if _get(brief, key) is None:
            out.append((key, True))
    for key in DEFAULTS:
        if _get(brief, key) is None and key != "init_image.use":
            out.append((key, False))
    if _get(brief, "init_image.use") is None:
        out.append(("init_image.use", False))
    return out


def _field_name(dotted: str) -> str:
    for alias, target in ALIASES.items():
        if target == dotted and alias == dotted.split(".")[-1]:
            return alias
    for alias, target in ALIASES.items():
        if target == dotted:
            return alias
    return dotted


_RECOMMENDED_DEFAULTS: Dict[str, Any] = {
    "asset_role": "character_sprite",
    "general.size": "32x32",
    "general.palette": "sweetie16",
    "export_scale": 1,
    **DEFAULTS,
}


def render_ask(brief: dict, required_only: bool = False, include_defaults: bool = False) -> str:
    """Compact text an agent can relay to the user: one line per unset field."""
    lines: List[str] = []
    for key, required in missing(brief):
        if required_only and not required:
            continue
        name = "init" if key == "init_image.use" else _field_name(key)
        opts = OPTIONS.get(key)
        default = DEFAULTS.get(key)
        parts = [f"{name}" + (" (required)" if required else "")]
        parts.append(HELP.get(key, ""))
        if opts:
            parts.append("options: " + " | ".join(opts))
        if key == "init_image.use":
            parts.append("default: none")
        elif default is not None:
            parts.append(f"default: {default}")
        lines.append(" - ".join(p for p in parts if p))
    if include_defaults:
        if not lines:
            lines.append("brief is complete")
        default_pairs = []
        for k, val in _RECOMMENDED_DEFAULTS.items():
            label = "init" if k == "init_image.use" else _field_name(k)
            shown = "none" if k == "init_image.use" else val
            default_pairs.append(f"{label}={shown}")
        lines.append("recommended defaults: " + ", ".join(default_pairs))
        return "\n".join(lines)
    if not lines:
        return "brief is complete"
    return "\n".join(lines)


_CAMERA = {"none": "", "side": "side view", "front": "front view", "top-down": "top-down view", "isometric": "isometric view"}
_DIRECTION = {
    "south": "facing the camera", "north": "seen from behind", "east": "facing right", "west": "facing left",
    "south-east": "three-quarter view facing front-right", "south-west": "three-quarter view facing front-left",
    "north-east": "three-quarter back view facing right", "north-west": "three-quarter back view facing left",
}
_OUTLINE = {
    "lineless": "no outline",
    "single_color": "a single dark outline",
    "selective": "selective outline (outline drawn in darker shades of the neighboring colors)",
}
_DETAIL = {"low": "simple, minimal detail", "medium": "moderate detail", "high": "highly detailed"}


def image_prompt(brief: dict, style: Optional[dict] = None) -> str:
    """Compose an image-generation prompt from the brief (a deterministic 'enhance prompt')."""
    b = effective(apply_style(brief, style))
    if not b.get("description"):
        raise BriefError("set a description first: pixelsmith brief set description='cute wizard'")
    g = b["guidance"]
    parts = [f"pixel art sprite of {b['description']}"]
    for text in (_CAMERA[g["camera_view"]], _DIRECTION[g["direction"]]):
        if text:
            parts.append(text)
    parts.append("full body, centered, with empty margin around it")
    parts.append(_OUTLINE[g["outline"]])
    parts.append(_DETAIL[g["detail"]])
    parts.append("flat colors, hard pixel edges, no anti-aliasing, no gradients, no blur, no dithering")
    pal = b["general"].get("palette")
    if pal:
        if str(pal).lower().startswith("extract:"):
            parts.append(f"limited palette of {str(pal).split(':', 1)[1]} colors")
        else:
            try:
                parts.append(f"limited palette of {len(load_palette(str(pal)))} colors")
            except ValueError:
                pass
    size = b["general"].get("size")
    if size:
        parts.append(f"designed to read clearly at {size[0]}x{size[1]} pixels")
    if b["general"].get("remove_background"):
        parts.append("solid plain flat background in a single color")
    parts.append("no text, no frame, no ground shadow, no extra characters")
    return ", ".join(parts)


def format_effective(brief: dict) -> str:
    b = effective(brief)
    g, gen, a = b["guidance"], b["general"], b["animation"]
    size = f"{gen['size'][0]}x{gen['size'][1]}" if gen.get("size") else "UNSET"
    init = b["init_image"]["path"] if b["init_image"].get("use") else "none"
    lines = [
        f"description: {b['description'] or 'UNSET'}",
        f"guidance: camera={g['camera_view']} direction={g['direction']} outline={g['outline']} detail={g['detail']}",
        f"init image: {init}",
        f"general: size={size} palette={gen.get('palette') or 'UNSET'} ppu={gen.get('ppu') or 'UNSET'} "
        f"remove_background={'yes' if gen['remove_background'] else 'no'} output={gen['output']}",
        f"animation: type={a['type']} style={a['style']} playback={a['playback']} "
        f"frames={a['frames'] or 'template'} fps={a['fps'] or 'eased'} inbetweens={a['inbetweens']}",
    ]
    adv = gen.get("advanced") or {}
    adv_items = [f"{k}={v}" for k, v in sorted(adv.items()) if v is not None]
    if adv_items:
        lines.append("advanced: " + " ".join(adv_items))
    pipeline_parts = [
        f"pipeline_mode={b['pipeline_mode']}",
        f"motion_backend={b['motion_backend']}",
        f"ground_policy={b['ground_policy']}",
    ]
    if b.get("ground_y") is not None:
        pipeline_parts.append(f"ground_y={b['ground_y']}")
    lines.append("pipeline: " + " ".join(pipeline_parts))
    extras = []
    if b.get("asset_role"):
        extras.append(f"asset_role={b['asset_role']}")
    if b.get("animations"):
        extras.append("animations=" + ",".join(b["animations"]))
    if b.get("export_scale") is not None:
        extras.append(f"export_scale={b['export_scale']}")
    if extras:
        lines.append("compiler: " + " ".join(extras))
    todo = [k for k, req in missing(brief) if req]
    if todo:
        lines.append("still required: " + ", ".join(_field_name(k) for k in todo))
    return "\n".join(lines)


def fill_interactive(brief: dict, ask=input, say=print) -> dict:
    """Prompt in the terminal for every unset field; Enter accepts the default."""
    out = copy.deepcopy(brief)
    for key, required in missing(out):
        name = "init" if key == "init_image.use" else _field_name(key)
        opts = OPTIONS.get(key)
        default = DEFAULTS.get(key)
        say(f"\n{name}: {HELP.get(key, '')}")
        if opts:
            say("  options: " + ", ".join(opts))
        shown = "none" if key == "init_image.use" else default
        while True:
            hint = f" [{shown}]" if shown is not None else " (required)" if required else ""
            raw = ask(f"  {name}{hint}: ").strip()
            if not raw:
                if shown is None:
                    say("  required; please enter a value")
                    continue
                raw = str(shown)
            try:
                set_value(out, name, raw)
                break
            except BriefError as exc:
                say(f"  {exc}")
    return out
