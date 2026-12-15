"""Task 1 — Non-Blocking Quality Spec Compiler (`pixelsmith-work-order/1`).

Compiles English or Vietnamese natural-language asset prompts into validated
`pixelsmith-work-order/1` deliverables with:
  - zero stdin reads (never blocks waiting on terminal input)
  - batched clarification questions + recommended defaults when non_interactive=False
  - deferred deliverable subdirectory materialization until resolve_work_order(...)
  - bilingual EN/VI multi-asset splitting ordered strictly characters before scenes
  - character animation min_frames >= 12 production quality floor
  - HD scene native-pixel downscaling (1920x1080 -> 480x270 @ 4x, 1280x720 -> 320x180 @ 4x)
  - Aseprite MCP handoff-only policy enforcement
  - volumetric_2d visual_plan.json contracts on materialization
"""
from __future__ import annotations

import copy
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .anatomy import (
    SpecError,
    check_closed_keys,
    check_no_approval_keys,
    is_int_strict,
    validate_rel_posix_syntax,
)
from .brief import (
    BriefError,
    new_brief,
    save_brief,
    set_value,
)
from .templates import list_templates
from .visual_plan import init_visual_plan_from_brief, save_visual_plan

WORK_ORDER_SCHEMA = "pixelsmith-work-order/1"
MIN_CHARACTER_ANIM_FRAMES = 12
DEFAULT_FORM_MODE = "volumetric_2d"

_WO_TOP_REQ = {
    "schema",
    "status",
    "prompt",
    "aseprite_policy",
    "deliverables",
    "questions",
    "assumptions",
    "rules",
}
_WO_TOP_OPT: Set[str] = set()

_WO_DELIV_REQ = {
    "id",
    "kind",
    "subject",
    "dir_name",
    "export_scale",
    "form_mode",
    "animations",
    "materialized",
}
_WO_DELIV_OPT = {
    "native_size",
    "target_export_size",
    "palette",
    "min_frames",
    "requested_min_frames",
    "camera_view",
    "direction",
    "outline",
    "detail",
    "animation_style",
    "brief_path",
    "visual_plan_path",
    "normal_maps",
}

_WO_Q_REQ = {"id", "key", "question", "recommended_default"}
_WO_Q_OPT = {"target", "options", "answer", "answered"}

_VALID_STATUSES = {"needs_clarification", "ready"}
_VALID_ASEPRITE_POLICIES = {"local_only", "handoff_only"}
_VALID_FORM_MODES = {"flat_cel", "volumetric_2d", "not_applicable"}
_VALID_KINDS = {
    "character_sprite",
    "enemy_sprite",
    "scene_background",
    "prop",
    "tileset",
    "ui",
    "vfx",
    "game_sprite",
}

_ROLE_SORT_PRIORITY = {
    "character_sprite": 0,
    "enemy_sprite": 1,
    "game_sprite": 2,
    "prop": 2,
    "tileset": 2,
    "ui": 2,
    "vfx": 2,
    "scene_background": 3,
}

# Bilingual keyword tables (ordered longest/most-specific first when matched)
_ENEMY_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\bquái vật\b", "quái vật"),
    (r"\byêu quái\b", "yêu quái"),
    (r"\bkẻ địch\b", "kẻ địch"),
    (r"\bbộ xương\b", "bộ xương"),
    (r"\bquái\b", "quái"),
    (r"\bslime\b", "slime"),
    (r"\benemy\b", "enemy"),
    (r"\bmonster\b", "monster"),
    (r"\bgoblin\b", "goblin"),
    (r"\borc\b", "orc"),
    (r"\bskeleton\b", "skeleton"),
    (r"\bzombie\b", "zombie"),
    (r"\bboss\b", "boss"),
    (r"\bdemon\b", "demon"),
    (r"\bdragon\b", "dragon"),
    (r"\bvillain\b", "villain"),
)

_CHARACTER_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\bkiếm sĩ\b", "kiếm sĩ"),
    (r"\bkiem si\b", "kiếm sĩ"),
    (r"\bchiến binh\b", "chiến binh"),
    (r"\bhiệp sĩ\b", "hiệp sĩ"),
    (r"\banh hùng\b", "anh hùng"),
    (r"\bnhân vật\b", "nhân vật"),
    (r"\bpháp sư\b", "pháp sư"),
    (r"\bcung thủ\b", "cung thủ"),
    (r"\bsát thủ\b", "sát thủ"),
    (r"\bswordsman\b", "swordsman"),
    (r"\bknight\b", "knight"),
    (r"\bhero\b", "hero"),
    (r"\bwarrior\b", "warrior"),
    (r"\bcharacter\b", "character"),
    (r"\bplayer\b", "player"),
    (r"\bmage\b", "mage"),
    (r"\bwizard\b", "wizard"),
    (r"\barcher\b", "archer"),
    (r"\brogue\b", "rogue"),
    (r"\bninja\b", "ninja"),
    (r"\bsamurai\b", "samurai"),
    (r"\bpaladin\b", "paladin"),
    (r"\badventurer\b", "adventurer"),
)

_SCENE_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\bcảnh làng quê\b", "cảnh làng quê"),
    (r"\bkhung cảnh\b", "khung cảnh"),
    (r"\bngôi làng\b", "ngôi làng"),
    (r"\blàng quê\b", "làng quê"),
    (r"\bphong cảnh\b", "phong cảnh"),
    (r"\bbối cảnh\b", "bối cảnh"),
    (r"\bcảnh\b", "cảnh"),
    (r"\bhình nền\b", "hình nền"),
    (r"\bvillage scene\b", "village scene"),
    (r"\bvillage background\b", "village background"),
    (r"\bvillage landscape\b", "village landscape"),
    (r"\bvillage\b", "village"),
    (r"\bbackground\b", "background"),
    (r"\bscene\b", "scene"),
    (r"\blandscape\b", "landscape"),
    (r"\benvironment\b", "environment"),
    (r"\bcountryside\b", "countryside"),
    (r"\bforest\b", "forest"),
    (r"\bcastle\b", "castle"),
    (r"\bdungeon\b", "dungeon"),
    (r"\bbackdrop\b", "backdrop"),
    (r"\bpanorama\b", "panorama"),
    (r"\bparallax\b", "parallax"),
)

_ANIM_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\bidle\b", "idle"),
    (r"\bđứng yên\b", "idle"),
    (r"\bwalk(?:ing)?\b", "walk"),
    (r"\bđi bộ\b", "walk"),
    (r"\brun(?:ning)?\b", "run"),
    (r"\bchạy\b", "run"),
    (r"\bjump(?:ing)?\b", "jump"),
    (r"\bnhảy\b", "jump"),
    (r"\battack(?:ing)?\b", "attack"),
    (r"\btấn công\b", "attack"),
    (r"\bdie\b", "death"),
    (r"\bdying\b", "death"),
    (r"\bdeath\b", "death"),
    (r"\bchết\b", "death"),
    (r"\bhurt\b", "hurt"),
    (r"\bbị thương\b", "hurt"),
    (r"\bpower[_\-\s]?up\b", "power_up"),
    (r"\bcast(?:ing)?\b", "cast"),
    (r"\bthi triển\b", "cast"),
)

_SIZE_RE = re.compile(r"(?<!\d)(\d{1,5})\s*[x×X]\s*(\d{1,5})(?!\d)")
_FRAME_HINT_PATTERNS = (
    re.compile(r"(?:ít nhất|tối thiểu)\s*(\d+)\s*(?:frame|frames|khung(?:\s*hình)?)", re.IGNORECASE),
    re.compile(r"(?:at\s+least|min(?:imum)?(?:\s+of)?)\s*(\d+)\s*frames?", re.IGNORECASE),
    re.compile(r"(\d+)\+\s*frames?", re.IGNORECASE),
    re.compile(r"(\d+)\s*frames?\s*(?:each|per\s+anim(?:ation)?|min(?:imum)?)", re.IGNORECASE),
    re.compile(r"(?<!\d)(\d+)[\s\-]+frames?\b", re.IGNORECASE),
)

_STRONG_CLAUSE_SPLIT_RE = re.compile(
    r"(?:;|\r?\n|(?<!\d)\.(?!\d)(?=\s+|$)|\bđồng thời\b|\bcùng với\b|\bngoài ra\b|\bbên cạnh đó\b|\bcũng như\b|\band also\b|\bas well as\b|\balong with\b|\btogether with\b)",
    re.IGNORECASE,
)
_SOFT_AND_SPLIT_RE = re.compile(
    r"(?:,\s*|\s+)(?:and|và)\s+(?=(?:create|make|draw|generate|build|tạo|vẽ|a|an|one|một|cảnh|ngôi|làng|khung|nhân|kiếm|quái)\b)",
    re.IGNORECASE,
)

_WINDOWS_RESERVED = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text).strip()


def _slugify(text: str, fallback: str) -> str:
    norm = text.replace("đ", "d").replace("Đ", "D")
    norm = unicodedata.normalize("NFKD", norm).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "_", norm.lower()).strip("_")
    if not slug:
        slug = fallback
    if slug.upper() in _WINDOWS_RESERVED:
        slug = f"asset_{slug}"
    return slug[:48].strip("_") or fallback


def _match_role_hits(clause: str) -> Tuple[List[str], List[str], List[str]]:
    lower = clause.lower()
    enemies = [label for pat, label in _ENEMY_PATTERNS if re.search(pat, lower)]
    chars = [label for pat, label in _CHARACTER_PATTERNS if re.search(pat, lower)]
    scenes = [label for pat, label in _SCENE_PATTERNS if re.search(pat, lower)]
    return chars, enemies, scenes


def _has_any_role_hit(clause: str) -> bool:
    c, e, s = _match_role_hits(clause)
    return bool(c or e or s)


def _split_prompt_clauses(prompt: str) -> List[str]:
    pieces: List[str] = []
    for raw in _STRONG_CLAUSE_SPLIT_RE.split(prompt):
        part = raw.strip(" ,;.")
        if not part:
            continue
        # Only split on "and" / "và" if BOTH sides clearly represent distinct assets
        subparts = [p.strip(" ,;.") for p in _SOFT_AND_SPLIT_RE.split(part) if p.strip(" ,;.")]
        if len(subparts) > 1 and sum(1 for sp in subparts if _has_any_role_hit(sp)) >= 2:
            pieces.extend(subparts)
        else:
            pieces.append(part)
    return pieces or [prompt]


def _extract_animations(clause: str) -> List[str]:
    found: List[Tuple[int, str]] = []
    lower = clause.lower()
    for pat, canonical in _ANIM_PATTERNS:
        for m in re.finditer(pat, lower):
            found.append((m.start(), canonical))
    found.sort(key=lambda item: item[0])
    ordered: List[str] = []
    for _, name in found:
        if name not in ordered:
            ordered.append(name)
    return ordered


def _extract_requested_frames(clause: str) -> Optional[int]:
    for pat in _FRAME_HINT_PATTERNS:
        m = pat.search(clause)
        if m:
            val = int(m.group(1))
            if val >= 1:
                return val
    return None


def _extract_sizes(clause: str) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    for m in _SIZE_RE.finditer(clause):
        w, h = int(m.group(1)), int(m.group(2))
        if w >= 1 and h >= 1:
            out.append((w, h))
    return out


def _extract_global_hints(prompt: str, existing_brief: Optional[dict]) -> Dict[str, Any]:
    lower = prompt.lower()
    hints: Dict[str, Any] = {
        "palette": None,
        "camera_view": None,
        "direction": None,
        "outline": None,
        "detail": None,
        "animation_style": None,
        "aseprite_mentioned": "aseprite" in lower,
        "normal_maps": False,
    }

    if isinstance(existing_brief, dict):
        gen = existing_brief.get("general") or {}
        guid = existing_brief.get("guidance") or {}
        anim = existing_brief.get("animation") or {}
        if gen.get("palette"):
            hints["palette"] = str(gen["palette"])
        if gen.get("normal_maps") is True:
            hints["normal_maps"] = True
        if guid.get("camera_view"):
            hints["camera_view"] = str(guid["camera_view"])
        if guid.get("direction"):
            hints["direction"] = str(guid["direction"])
        if guid.get("outline"):
            hints["outline"] = str(guid["outline"])
        if guid.get("detail"):
            hints["detail"] = str(guid["detail"])
        if anim.get("style"):
            hints["animation_style"] = str(anim["style"])

    if hints["palette"] is None:
        if re.search(r"\bsweetie\s*16\b", lower):
            hints["palette"] = "sweetie16"
        elif re.search(r"\bpico[\s\-]?8\b", lower):
            hints["palette"] = "pico8"
        elif re.search(r"\bgame\s*boy\b", lower):
            hints["palette"] = "gameboy"
        elif re.search(r"\b1[\s\-]?bit\b", lower):
            hints["palette"] = "1bit"

    if hints["camera_view"] is None:
        if re.search(r"\b(?:top[\s\-]?down|từ trên xuống)\b", lower):
            hints["camera_view"] = "top-down"
        elif re.search(r"\b(?:isometric|đẳng cự)\b", lower):
            hints["camera_view"] = "isometric"
        elif re.search(r"\b(?:side[\s\-]?(?:view|scroller)|nhìn ngang)\b", lower):
            hints["camera_view"] = "side"
        elif re.search(r"\b(?:front[\s\-]?view|chính diện)\b", lower):
            hints["camera_view"] = "front"

    if hints["outline"] is None:
        if re.search(r"\b(?:lineless|không viền)\b", lower):
            hints["outline"] = "lineless"
        elif re.search(r"\b(?:single[\s_]?color|viền đơn sắc)\b", lower):
            hints["outline"] = "single_color"
        elif re.search(r"\b(?:selective|viền chọn lọc)\b", lower):
            hints["outline"] = "selective"

    if hints["animation_style"] is None:
        for st in ("sketch", "limited", "smooth", "snappy"):
            if re.search(rf"\b{st}\b", lower):
                hints["animation_style"] = st
                break

    if not hints["normal_maps"]:
        if re.search(
            r"\b(?:normal[\s_-]?maps?|dead\s*cells|unity\s*(?:2d\s*)?urp|dynamic\s*lighting|_normalmap)\b",
            lower,
        ):
            hints["normal_maps"] = True

    return hints


def _map_scene_resolution(w: int, h: int) -> Tuple[List[int], int, List[int], Optional[str]]:
    if (w, h) == (1280, 720):
        return (
            [320, 180],
            4,
            [1280, 720],
            "scene_background: compiled HD 1280x720 request to native_size=[320, 180] with export_scale=4",
        )
    if (w, h) == (1920, 1080) or w >= 960:
        return (
            [480, 270],
            4,
            [1920, 1080],
            f"scene_background: compiled HD {w}x{h} request to native_size=[480, 270] with export_scale=4 (target_export_size=[1920, 1080])",
        )
    return [w, h], 1, [w, h], None


def _apply_size_spec(
    deliverable: Dict[str, Any],
    size_pair: Tuple[int, int],
    assumptions: List[str],
    *,
    preserve_scale: bool = False,
) -> None:
    w, h = int(size_pair[0]), int(size_pair[1])
    if deliverable["kind"] == "scene_background":
        ns, esc, tes, hd_note = _map_scene_resolution(w, h)
        deliverable["native_size"] = ns
        deliverable["export_scale"] = esc
        deliverable["target_export_size"] = tes
        if hd_note and hd_note not in assumptions:
            assumptions.append(hd_note)
        return
    scale = int(deliverable["export_scale"]) if preserve_scale else 1
    deliverable["native_size"] = [w, h]
    deliverable["export_scale"] = scale
    deliverable["target_export_size"] = [w * scale, h * scale]


def _sync_min_frames_note(
    assumptions: List[str],
    kind: str,
    subject: str,
    new_note: Optional[str],
) -> None:
    prefix_set = f"min_frames: set {kind} ({subject})"
    prefix_upg = "min_frames: upgraded requested "
    suffix_upg = f" on {kind} ({subject}) to production floor {MIN_CHARACTER_ANIM_FRAMES}"
    assumptions[:] = [
        a for a in assumptions
        if not (a.startswith(prefix_set) or (a.startswith(prefix_upg) and suffix_upg in a))
    ]
    if new_note and new_note not in assumptions:
        assumptions.append(new_note)


def _apply_animation_spec(
    deliverable: Dict[str, Any],
    animations: Sequence[str],
    requested_frames: Optional[int],
    global_hints: Dict[str, Any],
    assumptions: List[str],
) -> None:
    if deliverable["kind"] == "scene_background":
        return
    for anim in animations:
        if anim not in deliverable["animations"]:
            deliverable["animations"].append(anim)
    if requested_frames is not None:
        prev_req = deliverable.get("requested_min_frames")
        deliverable["requested_min_frames"] = (
            int(requested_frames)
            if prev_req is None
            else max(int(prev_req), int(requested_frames))
        )
    if deliverable["animations"] and deliverable["kind"] in ("character_sprite", "enemy_sprite"):
        eff_req = deliverable.get("requested_min_frames")
        if eff_req is not None:
            deliverable["min_frames"] = max(MIN_CHARACTER_ANIM_FRAMES, int(eff_req))
            if int(eff_req) < MIN_CHARACTER_ANIM_FRAMES:
                note: Optional[str] = (
                    f"min_frames: upgraded requested {eff_req} frame(s) on {deliverable['kind']} "
                    f"({deliverable['subject']}) to production floor {MIN_CHARACTER_ANIM_FRAMES}"
                )
            else:
                note = None
        else:
            deliverable["min_frames"] = MIN_CHARACTER_ANIM_FRAMES
            note = (
                f"min_frames: set {deliverable['kind']} ({deliverable['subject']}) "
                f"animation floor to {MIN_CHARACTER_ANIM_FRAMES} frames"
            )
        _sync_min_frames_note(assumptions, deliverable["kind"], deliverable["subject"], note)
    if deliverable["animations"] and deliverable.get("animation_style") is None:
        deliverable["animation_style"] = global_hints.get("animation_style")


def _make_deliverable(
    *,
    kind: str,
    subject: str,
    animations: List[str],
    requested_frames: Optional[int],
    size_pair: Optional[Tuple[int, int]],
    global_hints: Dict[str, Any],
    existing_brief: Optional[dict],
    assumptions: List[str],
) -> Dict[str, Any]:
    deliverable: Dict[str, Any] = {
        "id": "",  # populated once ordered
        "kind": kind,
        "subject": subject,
        "dir_name": "",  # populated once ordered
        "native_size": None,
        "export_scale": 1,
        "target_export_size": None,
        "palette": global_hints["palette"],
        "form_mode": DEFAULT_FORM_MODE,
        "animations": [],
        "min_frames": None,
        "requested_min_frames": None,
        "camera_view": global_hints["camera_view"],
        "direction": global_hints["direction"],
        "outline": global_hints["outline"],
        "detail": global_hints["detail"],
        "animation_style": None,
        "brief_path": None,
        "visual_plan_path": None,
        "normal_maps": bool(global_hints.get("normal_maps", False)),
        "materialized": False,
    }
    eff_size = size_pair
    if eff_size is None and isinstance(existing_brief, dict) and (existing_brief.get("general") or {}).get("size"):
        sz = existing_brief["general"]["size"]
        eff_size = (int(sz[0]), int(sz[1]))
    if eff_size is not None:
        _apply_size_spec(deliverable, eff_size, assumptions)
    _apply_animation_spec(deliverable, animations, requested_frames, global_hints, assumptions)
    return deliverable


def _extract_deliverables(
    prompt: str,
    *,
    global_hints: Dict[str, Any],
    existing_brief: Optional[dict],
    assumptions: List[str],
) -> List[Dict[str, Any]]:
    clauses = _split_prompt_clauses(prompt)
    raw_items: List[Dict[str, Any]] = []

    for clause in clauses:
        chars, enemies, scenes = _match_role_hits(clause)
        anims = _extract_animations(clause)
        req_frames = _extract_requested_frames(clause)
        sizes = _extract_sizes(clause)

        has_actor = bool(enemies or chars)
        has_scene = bool(scenes)

        if has_actor and has_scene:
            actor_kind = "enemy_sprite" if enemies and not chars else "character_sprite"
            actor_subject = enemies[0] if actor_kind == "enemy_sprite" else chars[0]
            scene_subject = scenes[0]
            small_sizes = [sz for sz in sizes if sz[0] < 960 and sz != (480, 270) and sz != (320, 180)]
            scene_sizes = [sz for sz in sizes if sz not in small_sizes] or ([sizes[-1]] if sizes else [])
            raw_items.append(
                _make_deliverable(
                    kind=actor_kind,
                    subject=actor_subject,
                    animations=anims,
                    requested_frames=req_frames,
                    size_pair=small_sizes[0] if small_sizes else None,
                    global_hints=global_hints,
                    existing_brief=existing_brief,
                    assumptions=assumptions,
                )
            )
            raw_items.append(
                _make_deliverable(
                    kind="scene_background",
                    subject=scene_subject,
                    animations=[],
                    requested_frames=None,
                    size_pair=scene_sizes[0] if scene_sizes else None,
                    global_hints=global_hints,
                    existing_brief=existing_brief,
                    assumptions=assumptions,
                )
            )
        elif has_actor:
            actor_kind = "enemy_sprite" if enemies and not chars else "character_sprite"
            actor_subject = enemies[0] if actor_kind == "enemy_sprite" else chars[0]
            raw_items.append(
                _make_deliverable(
                    kind=actor_kind,
                    subject=actor_subject,
                    animations=anims,
                    requested_frames=req_frames,
                    size_pair=sizes[0] if sizes else None,
                    global_hints=global_hints,
                    existing_brief=existing_brief,
                    assumptions=assumptions,
                )
            )
        elif has_scene:
            raw_items.append(
                _make_deliverable(
                    kind="scene_background",
                    subject=scenes[0],
                    animations=[],
                    requested_frames=None,
                    size_pair=sizes[0] if sizes else None,
                    global_hints=global_hints,
                    existing_brief=existing_brief,
                    assumptions=assumptions,
                )
            )
        elif raw_items:
            # Modifier-only trailing sentence attaches animations, frame counts, or sizes to prior deliverable
            target = raw_items[-1]
            if anims or req_frames is not None:
                _apply_animation_spec(target, anims, req_frames, global_hints, assumptions)
            if sizes and target["native_size"] is None:
                _apply_size_spec(target, sizes[0], assumptions)

    if not raw_items:
        anims = _extract_animations(prompt)
        req_frames = _extract_requested_frames(prompt)
        sizes = _extract_sizes(prompt)
        fallback_kind = "character_sprite" if anims else "game_sprite"
        words = [w for w in re.split(r"\s+", prompt) if re.search(r"[a-zA-Z0-9\u00C0-\u1EF9]", w)]
        subject = " ".join(words[:4]) or "pixel sprite"
        raw_items.append(
            _make_deliverable(
                kind=fallback_kind,
                subject=subject,
                animations=anims,
                requested_frames=req_frames,
                size_pair=sizes[0] if sizes else None,
                global_hints=global_hints,
                existing_brief=existing_brief,
                assumptions=assumptions,
            )
        )

    # Order characters strictly BEFORE scenes while preserving relative order within each tier
    ordered = sorted(raw_items, key=lambda d: _ROLE_SORT_PRIORITY.get(d["kind"], 2))
    used_dirs: Set[str] = set()
    for idx, item in enumerate(ordered):
        role_prefix = {
            "character_sprite": "char",
            "enemy_sprite": "enemy",
            "scene_background": "scene",
        }.get(item["kind"], "asset")
        slug = _slugify(item["subject"], role_prefix)
        item["id"] = f"{role_prefix}_{idx + 1}_{slug}"
        base_dir = f"{role_prefix}_{slug}"
        cand_dir = base_dir
        suffix = 2
        while cand_dir in used_dirs:
            cand_dir = f"{base_dir}_{suffix}"
            suffix += 1
        used_dirs.add(cand_dir)
        item["dir_name"] = cand_dir

    return ordered


def _build_questions(deliverables: Sequence[Dict[str, Any]], global_hints: Dict[str, Any]) -> List[Dict[str, Any]]:
    questions: List[Dict[str, Any]] = []

    if not global_hints.get("palette"):
        questions.append({
            "id": "palette",
            "target": "global",
            "key": "general.palette",
            "question": "Which color palette should be locked across deliverables?",
            "options": ["sweetie16", "pico8", "gameboy", "1bit"],
            "recommended_default": "sweetie16",
            "answered": False,
        })

    unsized = [d for d in deliverables if d.get("native_size") is None]
    for d in unsized:
        qid = "size" if len(unsized) == 1 else f"{d['id']}_size"
        is_scene = d["kind"] == "scene_background"
        questions.append({
            "id": qid,
            "target": d["id"],
            "key": "general.size",
            "question": f"What native pixel dimensions should {d['kind']} ({d['subject']}) use?",
            "options": ["320x180", "480x270"] if is_scene else ["32x32", "48x48", "64x64"],
            "recommended_default": "320x180" if is_scene else "48x48",
            "answered": False,
        })

    if not global_hints.get("camera_view"):
        questions.append({
            "id": "camera_view",
            "target": "global",
            "key": "guidance.camera_view",
            "question": "Which camera view should guide the proportions and perspective?",
            "options": ["side", "front", "top-down", "isometric", "none"],
            "recommended_default": "side",
            "answered": False,
        })

    if not global_hints.get("outline"):
        questions.append({
            "id": "outline",
            "target": "global",
            "key": "guidance.outline",
            "question": "Which outline convention should be used?",
            "options": ["selective", "single_color", "lineless"],
            "recommended_default": "selective",
            "answered": False,
        })

    if any(d["animations"] for d in deliverables) and not global_hints.get("animation_style"):
        questions.append({
            "id": "animation_style",
            "target": "global",
            "key": "animation.style",
            "question": "Which animation timing/polish style should be used?",
            "options": ["smooth", "snappy", "limited", "sketch"],
            "recommended_default": "smooth",
            "answered": False,
        })

    return questions


def _parse_size_str(raw: str) -> List[int]:
    m = _SIZE_RE.fullmatch(raw.strip())
    if not m:
        raise SpecError(f"invalid-spec-field: size must look like WxH, got {raw!r}", code="invalid-spec-field")
    w, h = int(m.group(1)), int(m.group(2))
    if w < 1 or h < 1:
        raise SpecError(f"invalid-spec-field: size must be positive, got {raw!r}", code="invalid-spec-field")
    return [w, h]


def _apply_question_value(
    wo: Dict[str, Any],
    q: Dict[str, Any],
    raw_val: Any,
    *,
    is_default: bool,
) -> None:
    key = q["key"]
    val_str = str(raw_val).strip()
    target = q.get("target")

    # Validate via brief.py rules where applicable
    probe = new_brief()
    try:
        if key == "general.size":
            parsed_sz = _parse_size_str(val_str)
            val_str = f"{parsed_sz[0]}x{parsed_sz[1]}"
        set_value(probe, key, val_str)
    except BriefError as exc:
        raise SpecError(f"invalid-spec-field: {exc}", code="invalid-spec-field") from exc

    for d in wo["deliverables"]:
        if target not in (None, "global", d["id"]):
            continue
        if key == "general.palette":
            d["palette"] = val_str
        elif key == "general.size":
            w, h = _parse_size_str(val_str)
            _apply_size_spec(d, (w, h), wo["assumptions"], preserve_scale=True)
        elif key == "guidance.camera_view":
            d["camera_view"] = val_str.lower()
            if d.get("direction") is None:
                d["direction"] = "east" if val_str.lower() == "side" else "south"
        elif key == "guidance.outline":
            d["outline"] = val_str.lower()
        elif key == "animation.style" and d["animations"]:
            d["animation_style"] = val_str.lower()

    q["answer"] = val_str
    q["answered"] = True
    if is_default:
        scope = f" ({target})" if target and target != "global" else ""
        msg = f"{q['id']}{scope}: defaulted to {val_str!r}"
        if msg not in wo["assumptions"]:
            wo["assumptions"].append(msg)


def _materialize_deliverables(
    wo: Dict[str, Any],
    base_dir: Path,
    *,
    existing_brief: Optional[dict] = None,
) -> None:
    known_templates = set(list_templates())
    for d in wo["deliverables"]:
        d_dir = base_dir / d["dir_name"]
        d_dir.mkdir(parents=True, exist_ok=True)

        b = copy.deepcopy(existing_brief) if isinstance(existing_brief, dict) else new_brief()
        b["description"] = d["subject"]
        b["asset_role"] = d["kind"]
        b["animations"] = list(d["animations"]) if d["animations"] else None
        b["export_scale"] = int(d["export_scale"])

        ns = d.get("native_size") or ([320, 180] if d["kind"] == "scene_background" else [48, 48])
        d["native_size"] = [int(ns[0]), int(ns[1])]
        if d.get("target_export_size") is None:
            d["target_export_size"] = [int(ns[0]) * int(d["export_scale"]), int(ns[1]) * int(d["export_scale"])]

        b["general"]["size"] = list(d["native_size"])
        b["general"]["palette"] = d.get("palette") or "sweetie16"
        if b["general"].get("ppu") is None:
            b["general"]["ppu"] = max(d["native_size"])
        b["general"]["remove_background"] = d["kind"] != "scene_background"
        if d.get("normal_maps"):
            b["general"]["normal_maps"] = True
            b["general"]["normal_y_convention"] = b["general"].get("normal_y_convention") or "opengl"
        b["guidance"]["camera_view"] = d.get("camera_view") or "side"
        b["guidance"]["direction"] = d.get("direction") or ("east" if b["guidance"]["camera_view"] == "side" else "south")
        b["guidance"]["outline"] = d.get("outline") or "selective"
        b["guidance"]["detail"] = d.get("detail") or "medium"

        if d["animations"]:
            first_anim = d["animations"][0]
            b["animation"]["type"] = first_anim if first_anim in known_templates else "custom"
            b["animation"]["style"] = d.get("animation_style") or "smooth"
            b["animation"]["frames"] = d.get("min_frames") or MIN_CHARACTER_ANIM_FRAMES
            b["animation"]["playback"] = "loop" if first_anim in ("idle", "walk", "run") else "once"

        brief_p = d_dir / "brief.json"
        save_brief(b, str(brief_p))

        vp = init_visual_plan_from_brief(
            brief_path=str(brief_p),
            profile="standard",
            form_mode=d.get("form_mode") or DEFAULT_FORM_MODE,
        )
        if d["kind"] == "scene_background":
            vp["planes"]["mode"] = "layered"
            vp["anatomy"]["mode"] = "not_applicable"
            vp["anatomy"]["reason"] = "environment scene background"
        elif d["animations"]:
            vp["anatomy"]["mode"] = "semantic_parts"

        vp_p = d_dir / "visual_plan.json"
        save_visual_plan(vp, vp_p)

        d["brief_path"] = f"{d['dir_name']}/brief.json"
        d["visual_plan_path"] = f"{d['dir_name']}/visual_plan.json"
        d["materialized"] = True


def _resolve_work_order_path(path: str | Path) -> Path:
    p = Path(path)
    if p.is_dir() or (not p.suffix and not p.is_file()):
        return p / "work_order.json"
    return p


def validate_work_order(raw: Any) -> Dict[str, Any]:
    """Validate closed `pixelsmith-work-order/1` schema and forbid embedded approval keys."""
    check_no_approval_keys(raw, err_cls=SpecError)
    obj = check_closed_keys(raw, _WO_TOP_REQ, _WO_TOP_OPT, "work_order.json", err_cls=SpecError)
    if obj["schema"] != WORK_ORDER_SCHEMA:
        raise SpecError(
            f"invalid-spec-field: work_order schema must be {WORK_ORDER_SCHEMA!r}",
            code="invalid-spec-field",
        )
    if obj["status"] not in _VALID_STATUSES:
        raise SpecError(
            f"invalid-spec-field: work_order.status must be one of {sorted(_VALID_STATUSES)}",
            code="invalid-spec-field",
        )
    if not isinstance(obj["prompt"], str) or not obj["prompt"].strip():
        raise SpecError("invalid-field-type: work_order.prompt must be a non-empty string", code="invalid-field-type")
    if obj["aseprite_policy"] not in _VALID_ASEPRITE_POLICIES:
        raise SpecError(
            f"invalid-spec-field: aseprite_policy must be one of {sorted(_VALID_ASEPRITE_POLICIES)}",
            code="invalid-spec-field",
        )

    for list_key in ("assumptions", "rules"):
        vals = obj[list_key]
        if not isinstance(vals, list) or not all(isinstance(x, str) and x.strip() for x in vals):
            raise SpecError(f"invalid-field-type: work_order.{list_key} must be a list of strings", code="invalid-field-type")

    delivs = obj["deliverables"]
    if not isinstance(delivs, list) or not delivs:
        raise SpecError("invalid-spec-field: work_order.deliverables must be a non-empty list", code="invalid-spec-field")

    seen_ids: Set[str] = set()
    for idx, raw_d in enumerate(delivs):
        ctx = f"work_order.deliverables[{idx}]"
        d = check_closed_keys(raw_d, _WO_DELIV_REQ, _WO_DELIV_OPT, ctx, err_cls=SpecError)
        if not isinstance(d["id"], str) or not d["id"].strip():
            raise SpecError(f"invalid-field-type: {ctx}.id must be a non-empty string", code="invalid-field-type")
        if d["id"] in seen_ids:
            raise SpecError(f"invalid-spec-field: duplicate deliverable id {d['id']!r}", code="invalid-spec-field")
        seen_ids.add(d["id"])
        if d["kind"] not in _VALID_KINDS:
            raise SpecError(f"invalid-spec-field: {ctx}.kind {d['kind']!r} is invalid", code="invalid-spec-field")
        if not isinstance(d["subject"], str) or not d["subject"].strip():
            raise SpecError(f"invalid-field-type: {ctx}.subject must be a non-empty string", code="invalid-field-type")
        validate_rel_posix_syntax(d["dir_name"], max_leading_up=0, err_cls=SpecError)
        if not is_int_strict(d["export_scale"]) or int(d["export_scale"]) < 1:
            raise SpecError(f"invalid-field-type: {ctx}.export_scale must be int >= 1", code="invalid-field-type")
        if d["form_mode"] not in _VALID_FORM_MODES:
            raise SpecError(f"invalid-spec-field: {ctx}.form_mode must be one of {sorted(_VALID_FORM_MODES)}", code="invalid-spec-field")
        if not isinstance(d["animations"], list) or not all(isinstance(a, str) and a.strip() for a in d["animations"]):
            raise SpecError(f"invalid-field-type: {ctx}.animations must be a list of strings", code="invalid-field-type")
        if not isinstance(d["materialized"], bool):
            raise SpecError(f"invalid-field-type: {ctx}.materialized must be bool", code="invalid-field-type")

        for sz_key in ("native_size", "target_export_size"):
            if d.get(sz_key) is not None:
                sv = d[sz_key]
                if not isinstance(sv, list) or len(sv) != 2 or not all(is_int_strict(v) and v >= 1 for v in sv):
                    raise SpecError(f"invalid-field-type: {ctx}.{sz_key} must be [w, h] positive ints", code="invalid-field-type")
        if d.get("min_frames") is not None:
            if not is_int_strict(d["min_frames"]) or int(d["min_frames"]) < 1:
                raise SpecError(f"invalid-field-type: {ctx}.min_frames must be int >= 1", code="invalid-field-type")
        if d.get("requested_min_frames") is not None:
            if not is_int_strict(d["requested_min_frames"]) or int(d["requested_min_frames"]) < 1:
                raise SpecError(f"invalid-field-type: {ctx}.requested_min_frames must be int >= 1", code="invalid-field-type")
        for pkey in ("brief_path", "visual_plan_path"):
            if d.get(pkey) is not None:
                validate_rel_posix_syntax(d[pkey], max_leading_up=0, err_cls=SpecError)
        for skey in ("palette", "camera_view", "direction", "outline", "detail", "animation_style"):
            if d.get(skey) is not None:
                if not isinstance(d[skey], str) or not d[skey].strip():
                    raise SpecError(f"invalid-field-type: {ctx}.{skey} must be non-empty string", code="invalid-field-type")
        if d.get("normal_maps") is not None and not isinstance(d["normal_maps"], bool):
            raise SpecError(f"invalid-field-type: {ctx}.normal_maps must be bool", code="invalid-field-type")

    qs = obj["questions"]
    if not isinstance(qs, list):
        raise SpecError("invalid-field-type: work_order.questions must be a list", code="invalid-field-type")
    for idx, raw_q in enumerate(qs):
        qctx = f"work_order.questions[{idx}]"
        q = check_closed_keys(raw_q, _WO_Q_REQ, _WO_Q_OPT, qctx, err_cls=SpecError)
        for skey in ("id", "key", "question", "recommended_default"):
            if not isinstance(q[skey], str) or not q[skey].strip():
                raise SpecError(f"invalid-field-type: {qctx}.{skey} must be non-empty string", code="invalid-field-type")
        for opt_skey in ("target", "answer"):
            if q.get(opt_skey) is not None:
                if not isinstance(q[opt_skey], str) or not q[opt_skey].strip():
                    raise SpecError(f"invalid-field-type: {qctx}.{opt_skey} must be non-empty string", code="invalid-field-type")
        if q.get("answered") is not None and not isinstance(q["answered"], bool):
            raise SpecError(f"invalid-field-type: {qctx}.answered must be bool", code="invalid-field-type")
        if q.get("options") is not None:
            opts = q["options"]
            if not isinstance(opts, list) or not all(isinstance(o, str) and o.strip() for o in opts):
                raise SpecError(f"invalid-field-type: {qctx}.options must be a list of strings", code="invalid-field-type")

    return copy.deepcopy(obj)


def _save_work_order(wo: Dict[str, Any], path: Path) -> Dict[str, Any]:
    validated = validate_work_order(wo)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(validated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return validated


def compile_prompt_to_work_order(
    prompt: str,
    *,
    out_path: str | Path,
    existing_brief: Optional[dict] = None,
    non_interactive: bool = False,
) -> Dict[str, Any]:
    """Compile a prompt into a validated `pixelsmith-work-order/1` JSON work order.

    Never reads stdin. When `non_interactive=False` and creative intent is missing,
    writes `work_order.json` with `status="needs_clarification"` and defers creating
    deliverable subdirectories until `resolve_work_order(...)` runs.
    """
    if not isinstance(prompt, str) or not prompt.strip():
        raise SpecError("invalid-prompt: prompt must be a non-empty string", code="invalid-spec-field")

    norm_prompt = _normalize_text(prompt)
    wo_path = _resolve_work_order_path(out_path)
    global_hints = _extract_global_hints(norm_prompt, existing_brief)
    assumptions: List[str] = []
    rules: List[str] = [
        "form_contract: volumetric_2d (use layered/volumetric shading and clear primary masses)",
        "non_blocking_clarification: batch questions with defaults; never read stdin",
    ]

    aseprite_policy = "local_only"
    if global_hints["aseprite_mentioned"]:
        aseprite_policy = "handoff_only"
        aseprite_rule = (
            "aseprite_policy=handoff_only: Pixelsmith builds all sprites, animations, and scenes locally "
            "and uses --aseprite for handoff only (never draw pixel-by-pixel via Aseprite MCP)."
        )
        rules.append(aseprite_rule)
        assumptions.append(aseprite_rule)

    deliverables = _extract_deliverables(
        norm_prompt,
        global_hints=global_hints,
        existing_brief=existing_brief,
        assumptions=assumptions,
    )
    questions = _build_questions(deliverables, global_hints)

    wo: Dict[str, Any] = {
        "schema": WORK_ORDER_SCHEMA,
        "status": "needs_clarification" if questions else "ready",
        "prompt": norm_prompt,
        "aseprite_policy": aseprite_policy,
        "deliverables": deliverables,
        "questions": questions,
        "assumptions": assumptions,
        "rules": rules,
    }

    if non_interactive or not questions:
        for q in wo["questions"]:
            _apply_question_value(wo, q, q["recommended_default"], is_default=True)
        wo["status"] = "ready"
        _materialize_deliverables(wo, wo_path.parent, existing_brief=existing_brief)

    return _save_work_order(wo, wo_path)


def _lookup_answer(q: Dict[str, Any], answers: Dict[str, str]) -> Optional[str]:
    norm = {str(k).strip().lower().replace("-", "_"): str(v) for k, v in answers.items()}
    candidates = [
        q["id"].lower(),
        q["key"].lower(),
        q["key"].split(".")[-1].lower(),
    ]
    if q["id"].endswith("_size"):
        candidates.append("size")
    if q["id"] == "camera_view":
        candidates.extend(["camera", "view"])
    if q["id"] == "animation_style":
        candidates.extend(["style", "anim_style"])
    for cand in candidates:
        if cand in norm:
            return norm[cand]
    return None


def resolve_work_order(
    work_order_path: str | Path,
    *,
    answers: Optional[Dict[str, str]] = None,
    accept_defaults: bool = False,
) -> Dict[str, Any]:
    """Apply explicit answers and/or recommended defaults to a work order and materialize deliverables."""
    wo_path = _resolve_work_order_path(work_order_path)
    if not wo_path.is_file():
        raise SpecError(f"work_order not found: {wo_path}", code="missing-referenced-file")
    try:
        raw = json.loads(wo_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SpecError(f"{wo_path}: invalid JSON ({exc})", code="invalid-spec-field") from exc

    wo = validate_work_order(raw)
    ans_map = dict(answers or {})

    if wo["status"] == "needs_clarification" and not ans_map and not accept_defaults:
        raise SpecError(
            "unresolved-questions: work_order needs clarification; pass --answer KEY=VALUE or --accept-defaults",
            code="unresolved-questions",
        )

    for q in wo["questions"]:
        if q.get("answered"):
            continue
        provided = _lookup_answer(q, ans_map)
        if provided is not None:
            _apply_question_value(wo, q, provided, is_default=False)
        elif accept_defaults:
            _apply_question_value(wo, q, q["recommended_default"], is_default=True)

    still_open = [q["id"] for q in wo["questions"] if not q.get("answered")]
    if still_open:
        wo["status"] = "needs_clarification"
        return _save_work_order(wo, wo_path)

    wo["status"] = "ready"
    already_materialized = all(
        d.get("materialized")
        and d.get("brief_path")
        and d.get("visual_plan_path")
        and (wo_path.parent / d["brief_path"]).is_file()
        and (wo_path.parent / d["visual_plan_path"]).is_file()
        for d in wo["deliverables"]
    )
    if not already_materialized:
        _materialize_deliverables(wo, wo_path.parent)
    return _save_work_order(wo, wo_path)


def format_work_order_summary(wo: Dict[str, Any], wo_path: str | Path) -> str:
    """Compact LLM-readable summary for `spec compile` and `spec resolve` stdout."""
    lines = [
        f"work_order: {wo_path} (status={wo['status']}, deliverables={len(wo['deliverables'])}, "
        f"questions={sum(1 for q in wo['questions'] if not q.get('answered'))}, "
        f"assumptions={len(wo['assumptions'])}, aseprite_policy={wo['aseprite_policy']})"
    ]
    if wo["status"] == "needs_clarification":
        d_desc = ", ".join(f"{d['kind']}({d['subject']})" for d in wo["deliverables"])
        lines.append(f"deliverables (deferred): {d_desc}")
        lines.append("questions (batched; answer with `pixelsmith spec resolve` or `--accept-defaults`):")
        for q in wo["questions"]:
            if q.get("answered"):
                continue
            opts = f" options: {' | '.join(q['options'])}" if q.get("options") else ""
            lines.append(f"  - [{q['id']}] {q['question']}{opts} (default: {q['recommended_default']})")
    else:
        for d in wo["deliverables"]:
            ns = f"{d['native_size'][0]}x{d['native_size'][1]}" if d.get("native_size") else "unset"
            ts = f"{d['target_export_size'][0]}x{d['target_export_size'][1]}" if d.get("target_export_size") else ns
            anim_s = f" anims=[{','.join(d['animations'])}] min_frames={d['min_frames']}" if d["animations"] else ""
            lines.append(
                f"  - {d['kind']}: {d['subject']} {ns} (scale={d['export_scale']}x -> {ts}){anim_s} "
                f"form={d['form_mode']} -> {d.get('brief_path')}, {d.get('visual_plan_path')}"
            )
        if wo["assumptions"]:
            lines.append("assumptions: " + " | ".join(wo["assumptions"][:4]) + (f" (+{len(wo['assumptions']) - 4} more)" if len(wo["assumptions"]) > 4 else ""))
    return "\n".join(lines)
