"""Wave 2 — Nine-Domain Visual Contract (`visual_plan.json`) & Master Acceptance Gate.

Schema `pixelsmith-visual-plan/1` models Pixelsmith's nine visual construction domains:
  1. intent        (Intent & Visual Contract)
  2. planes        (Plane & Spatial Structure)
  3. anatomy       (Anatomy & Topology)
  4. shape         (Shape)
  5. form          (Form)
  6. materials     (Material)
  7. palette_light (Palette, Value & Light)
  8. pixel_grammar (Pixel Grammar — checked continuously)
  9. motion        (Motion & Choreography)

Simple assets may mark unused domains (`planes`, `anatomy`, `form`, `motion`) as
`flat` / `none` / `not_applicable` rather than inventing dummy metadata.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .anatomy import (
    SpecError,
    canonical_sha256,
    check_closed_keys,
    check_no_approval_keys,
    is_int_strict,
    is_num_strict,
    load_anatomy,
    validate_rel_posix_syntax,
)
from .brief import effective as effective_brief
from .brief import load_brief
from .grid import Grid, load_grid
from .masks import validate_mask_spec_structure
from .palette import CHARSET, RGB, load_palette, parse_hex

VISUAL_PLAN_SCHEMA = "pixelsmith-visual-plan/1"
MASTER_ACCEPTANCE_SCHEMA = "pixelsmith-master-acceptance/1"

_PLAN_TOP_REQ = {
    "schema",
    "intent",
    "planes",
    "anatomy",
    "shape",
    "form",
    "materials",
    "palette_light",
    "pixel_grammar",
    "motion",
}
_PLAN_TOP_OPT = {
    "source_ref_analysis",
    "detail_hierarchy",
    "scene_coherence",
    "semantic_components",
    "structural_attachments",
    "notes",
}

_PLANE_MODES = {"flat", "layered", "parallax", "not_applicable"}
_ANATOMY_MODES = {"none", "semantic_parts", "rigged", "not_applicable"}
_FORM_MODES = {"flat_cel", "volumetric_2d", "not_applicable"}
_SURFACE_CLASSES = {
    "matte", "metal", "foliage", "bark", "cloth", "skin",
    "leather", "glass", "stone", "emissive", "vfx", "liquid", "slime", "wood", "bone",
    "soil", "grass", "cloud", "atmosphere", "ceramic", "ice", "fabric",
}
_LIGHT_DIRS = {
    "top-left", "top-right", "top", "front", "side-left", "side-right", "bottom", "ambient", "none",
}
_DIRECTIONAL_LIGHT_DIRS = {"top-left", "top-right", "top", "side-left", "side-right", "bottom"}
_OUTLINE_MODES = {"selective", "single_color", "lineless"}
_DITHER_POLICIES = {"none", "selective", "ordered"}
_MOTION_MODES = {"none", "static_anim_ready", "animated", "not_applicable"}

_INTENT_REQ = {"subject", "role", "viewing_scale"}
_INTENT_OPT = {
    "brief_ref", "style_ref", "canvas", "hard_constraints", "acceptance_criteria",
    "perspective", "focal_hierarchy",
}
_PLANES_REQ = {"mode"}
_PLANES_OPT = {"layers_ref", "depth_order", "depth_density", "layer_roles", "notes", "reason"}
_ANAT_REQ = {"mode"}
_ANAT_OPT = {"anatomy_ref", "parts_summary", "attachment_notes", "reason"}
_SHAPE_REQ = {"silhouette_goal"}
_SHAPE_OPT = {"proportion_notes", "negative_space_cues", "key_readability_features"}
_FORM_REQ = {"mode"}
_FORM_OPT = {"primary_masses", "plane_breaks", "notes", "reason"}
_MAT_REQ = {"surface_class"}
_MAT_OPT = {
    "palette_chars", "palette_hex", "assigned_parts", "assigned_layers",
    "assigned_details", "assigned_components", "palette_roles", "strict_palette",
    "texture_conventions", "lighting_response", "notes",
}
_MAT_TEX_OPT = {"dither_allowed", "cluster_scale", "allow_repetition", "pattern_notes"}
_MAT_LIGHT_OPT = {"response_type", "emissive", "specular", "shadow_tint", "notes"}
_PAL_LIGHT_REQ = {"palette_source", "light_dir", "outline_mode"}
_PAL_LIGHT_OPT = {"value_hierarchy", "hue_shift_notes", "strict_palette", "lighting"}
_LIGHTING_REQ = {"sources"}
_LIGHTING_OPT = {"ambient", "cast_shadows", "contact_shadows", "atmospheric_perspective", "notes"}
_LIGHT_SOURCE_REQ = {"id", "kind"}
_LIGHT_SOURCE_OPT = {
    "role", "direction", "position", "elevation_deg", "intensity", "color",
    "casts_shadow", "shadow_dir", "shadow_length", "affects_layers", "affects_components", "notes",
}
_LIGHT_SOURCE_KINDS = {"directional", "point", "area", "emissive", "ambient", "reflected"}
_LIGHT_SOURCE_ROLES = {"primary", "secondary", "local", "accent"}
_SHADOW_LENGTHS = {"none", "short", "medium", "long"}
_AMBIENT_OPT = {"color", "intensity", "notes"}
_CAST_SHADOWS_OPT = {"enabled", "direction", "length", "color_notes", "notes"}
_CONTACT_SHADOWS_OPT = {"enabled", "expected_on", "notes"}
_ATMOS_OPT = {"enabled", "far_tint", "contrast_falloff", "notes"}
_GRAMMAR_REQ = {"cluster_strategy", "dither_policy"}
_GRAMMAR_OPT = {
    "intentional_1px", "intentional_clusters", "allowed_holes", "dither_layers",
    "no_dither_layers", "contour_rules", "max_lone_px_ratio", "minimal_style", "pixel_scale_notes",
}
_MOTION_REQ = {"mode"}
_MOTION_OPT = {"action_intent", "choreography_ref", "anticipated_clearance_parts", "motion_hierarchy", "notes", "reason"}
_MOTION_HIERARCHY_OPT = {
    "focal_layers",
    "primary_movers",
    "secondary_movers",
    "ambient_movers",
    "quiet_layers",
    "exempt_layers",
    "notes",
}
_INTENTIONAL_1PX_REQ = {"coords"}
_INTENTIONAL_1PX_OPT = {"label", "part", "layer_id", "reason"}
_INTENTIONAL_CLUSTER_OPT = {"label", "layer_id", "part", "mask", "coords", "kind", "reason"}
_INTENTIONAL_CLUSTER_KINDS = {
    "particles", "foliage_tips", "stars", "sparks", "accent", "negative_space", "decorative",
    "smoke", "dust", "wisp", "foliage",
}
_ALLOWED_HOLE_OPT = {"label", "layer_id", "mask", "bbox", "reason"}
_SCENE_COHERENCE_OPT = {
    "pixel_scale", "perspective", "focal_hierarchy", "depth_structure",
    "detail_density_rules", "silhouette_conventions", "texture_conventions", "notes",
}
_CONNECTIVITY_POLICIES = ("connected", "allow_animated_fragments", "scatter")
_SEMANTIC_COMP_REQ = {"id", "category"}
_SEMANTIC_COMP_OPT = {
    "layer_id", "detail_id", "part", "mask", "material", "depth_plane", "detail_density",
    "connectivity_policy", "allow_disconnected", "allow_holes", "grounded_on", "attached_to", "notes",
}
_SEMANTIC_CATEGORIES = {
    "terrain", "sky", "cloud", "water", "architecture", "vegetation",
    "path", "fence", "prop", "character", "vfx", "ui", "atmosphere", "other",
    "smoke", "dust", "particles",
}
_DEPTH_PLANES = {"background", "midground", "foreground", "overlay"}
_DETAIL_DENSITIES = {"low", "medium", "high", "focal"}
_ATTACH_REQ = {"id", "child", "parent"}
_ATTACH_OPT = {"relation", "min_contact_px", "max_gap_px", "notes"}
_ATTACH_RELATIONS = {"grounded_on", "attached_to", "supported_by", "contained_in", "spans"}

DETAIL_SCALES = ("primary", "secondary", "tertiary", "micro")
DETAIL_MOTION_ROLES = ("static", "dynamic", "conditional")
DETAIL_MOTION_KINDS = ("any", "geometric", "appearance")
_DETAIL_HIERARCHY_REQ = {"id", "scale", "motion_role"}
_DETAIL_HIERARCHY_OPT = {
    "parent_id",
    "layer_id",
    "part",
    "mask",
    "coords",
    "material",
    "motion_kind",
    "motion_intent",
    "condition",
    "condition_active",
    "connectivity_policy",
    "synchronized",
    "notes",
}

_ACCEPT_REQ = {"schema", "master_path", "master_sha256", "reviewer", "date", "rating", "verdict", "reviewed_scales"}
_ACCEPT_OPT = {"visual_plan_path", "visual_plan_sha256", "notes"}


class VisualPlanError(SpecError):
    """Invalid visual_plan.json or master_acceptance.json contract."""


def new_visual_plan(
    *,
    subject: str = "unnamed sprite",
    role: str = "game_sprite",
    canvas: Optional[Sequence[int]] = None,
    palette_source: str = "sweetie16",
    light_dir: str = "top-left",
    outline_mode: str = "selective",
    plane_mode: str = "flat",
    anatomy_mode: str = "none",
    form_mode: str = "flat_cel",
    motion_mode: str = "none",
    materials: Optional[Dict[str, Dict[str, Any]]] = None,
    brief_ref: Optional[str] = None,
    style_ref: Optional[str] = None,
    anatomy_ref: Optional[str] = None,
    layers_ref: Optional[str] = None,
    detail_hierarchy: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Create a well-formed 9-domain visual_plan.json structure with optional unused domains."""
    plan: Dict[str, Any] = {
        "schema": VISUAL_PLAN_SCHEMA,
        "intent": {
            "subject": subject,
            "role": role,
            "viewing_scale": "1x",
            "hard_constraints": ["palette-locked", "pixel-crisp-no-aa"],
            "acceptance_criteria": ["readable silhouette at 1x", "zero unexplained stray pixels"],
        },
        "planes": {"mode": plane_mode, "depth_order": [], "notes": ""},
        "anatomy": {"mode": anatomy_mode, "parts_summary": [], "attachment_notes": ""},
        "shape": {
            "silhouette_goal": f"clear recognizable {subject} silhouette at native 1x resolution",
            "proportion_notes": "",
            "negative_space_cues": [],
            "key_readability_features": [],
        },
        "form": {"mode": form_mode, "primary_masses": [], "plane_breaks": []},
        "materials": materials or {},
        "palette_light": {
            "palette_source": palette_source,
            "light_dir": light_dir,
            "outline_mode": outline_mode,
            "value_hierarchy": "dark outline/core -> mid local mass -> bright directional highlight",
            "hue_shift_notes": "hue-shift shadows cool and highlights warm within locked palette",
        },
        "pixel_grammar": {
            "cluster_strategy": "coherent varied clusters following form; avoid repetitive 2x2 blocks and noise",
            "dither_policy": "none",
            "intentional_1px": [],
            "contour_rules": f"{outline_mode} contour without accidental double-pixel corners",
        },
        "motion": {"mode": motion_mode, "anticipated_clearance_parts": []},
    }
    if canvas is not None:
        plan["intent"]["canvas"] = [int(canvas[0]), int(canvas[1])]
    if brief_ref:
        plan["intent"]["brief_ref"] = brief_ref
    if style_ref:
        plan["intent"]["style_ref"] = style_ref
    if layers_ref:
        plan["planes"]["layers_ref"] = layers_ref
        if plan["planes"]["mode"] == "flat":
            plan["planes"]["mode"] = "layered"
    if anatomy_ref:
        plan["anatomy"]["anatomy_ref"] = anatomy_ref
        if plan["anatomy"]["mode"] == "none":
            plan["anatomy"]["mode"] = "rigged"
    if detail_hierarchy is not None:
        plan["detail_hierarchy"] = [copy.deepcopy(d) for d in detail_hierarchy]
    return plan


def init_visual_plan_from_brief(
    brief_path: Optional[str] = None,
    style_path: Optional[str] = None,
    *,
    anatomy_ref: Optional[str] = None,
    layers_ref: Optional[str] = None,
    profile: str = "standard",
    form_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Derive a starter 9-domain visual_plan.json from brief.json / style.json."""
    if form_mode is not None and form_mode not in _FORM_MODES:
        raise VisualPlanError(
            f"invalid-spec-field: form_mode must be one of {sorted(_FORM_MODES)} (got {form_mode!r})",
            code="invalid-spec-field",
        )
    style: dict = {}
    if style_path and Path(style_path).exists():
        sp = Path(style_path)
        if sp.is_dir():
            sp = sp / "style.json"
        if sp.exists():
            style = json.loads(sp.read_text(encoding="utf-8"))

    subject = "game sprite"
    role = "game_sprite"
    canvas = style.get("size")
    palette_src = "sweetie16"
    if style.get("palette"):
        pal = style["palette"]
        palette_src = ",".join(pal) if isinstance(pal, list) else str(pal)
    outline = "selective"
    light_dir = str(style.get("light", "top-left"))
    if light_dir not in _LIGHT_DIRS:
        light_dir = "top-left"
    motion_mode = "none"
    brief_rel = None

    if brief_path:
        b = effective_brief(load_brief(brief_path))
        subject = str(b.get("description") or subject)
        if b.get("asset_role"):
            role = str(b["asset_role"])
        if b["general"].get("size"):
            canvas = list(b["general"]["size"])
        if b["general"].get("palette"):
            palette_src = str(b["general"]["palette"])
        if b["guidance"].get("outline") in _OUTLINE_MODES:
            outline = str(b["guidance"]["outline"])
        if b["animation"].get("type") or b.get("animations"):
            motion_mode = "static_anim_ready" if profile == "quick" else "animated"
        brief_rel = Path(brief_path).name

    plane_mode = "layered" if layers_ref else ("not_applicable" if profile == "quick" else "flat")
    anat_mode = "rigged" if anatomy_ref else ("not_applicable" if profile == "quick" else "none")
    resolved_form_mode = form_mode if form_mode is not None else ("not_applicable" if profile == "quick" else "flat_cel")

    return new_visual_plan(
        subject=subject,
        role=role,
        canvas=canvas,
        palette_source=palette_src,
        light_dir=light_dir,
        outline_mode=outline,
        plane_mode=plane_mode,
        anatomy_mode=anat_mode,
        form_mode=resolved_form_mode,
        motion_mode=motion_mode,
        brief_ref=brief_rel,
        style_ref=Path(style_path).name if style_path else None,
        anatomy_ref=anatomy_ref,
        layers_ref=layers_ref,
    )


def _resolve_palette_size(
    palette_source: str,
    palette_override: Optional[Sequence[RGB]] = None,
    plan_dir: Optional[Path] = None,
) -> Optional[int]:
    if palette_override is not None:
        return len(palette_override)
    if not palette_source or palette_source.lower().startswith("extract:"):
        return None
    cand = palette_source
    if plan_dir is not None and not Path(cand).exists():
        rel = plan_dir / cand
        if rel.exists():
            cand = str(rel)
    if Path(cand).exists() and Path(cand).suffix.lower() in (".pgrid", ".txt"):
        return len(load_grid(cand).palette)
    try:
        return len(load_palette(cand))
    except ValueError:
        return None


def _validate_hex_str(val: Any, label: str) -> str:
    if not isinstance(val, str) or not val.strip():
        raise VisualPlanError(f"invalid-field-type: {label} must be #rrggbb hex string", code="invalid-field-type")
    try:
        parse_hex(val.strip())
    except ValueError as exc:
        raise VisualPlanError(f"invalid-spec-field: {label} invalid hex color {val!r}", code="invalid-spec-field") from exc
    return val.strip().lower()


def _validate_str_list(val: Any, label: str, *, allow_empty: bool = True) -> List[str]:
    if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
        raise VisualPlanError(f"invalid-field-type: {label} must be a list of non-empty strings", code="invalid-field-type")
    if not allow_empty and not val:
        raise VisualPlanError(f"invalid-spec-field: {label} must be a non-empty list", code="invalid-spec-field")
    return list(val)


def _validate_direction_or_vec(val: Any, label: str) -> Any:
    if isinstance(val, str):
        if val not in _LIGHT_DIRS:
            raise VisualPlanError(
                f"invalid-spec-field: {label} must be one of {sorted(_LIGHT_DIRS)} or [dx, dy]",
                code="invalid-spec-field",
            )
        return val
    if isinstance(val, list) and len(val) == 2 and all(is_num_strict(v) for v in val):
        dx, dy = float(val[0]), float(val[1])
        if dx == 0.0 and dy == 0.0:
            raise VisualPlanError(f"invalid-spec-field: {label} direction vector cannot be [0, 0]", code="invalid-spec-field")
        return [dx, dy]
    raise VisualPlanError(
        f"invalid-field-type: {label} must be a direction string or non-zero [dx, dy] vector",
        code="invalid-field-type",
    )


_LIGHT_DIR_UNIT: Dict[str, Tuple[float, float]] = {
    "top-left": (-0.70710678, -0.70710678),
    "top-right": (0.70710678, -0.70710678),
    "top": (0.0, -1.0),
    "bottom": (0.0, 1.0),
    "side-left": (-1.0, 0.0),
    "side-right": (1.0, 0.0),
}


def _direction_to_unit_vec(val: Any) -> Optional[Tuple[float, float]]:
    if isinstance(val, str):
        return _LIGHT_DIR_UNIT.get(val)
    if isinstance(val, list) and len(val) == 2 and all(is_num_strict(v) for v in val):
        dx, dy = float(val[0]), float(val[1])
        mag = (dx * dx + dy * dy) ** 0.5
        if mag > 0.0:
            return (dx / mag, dy / mag)
    return None


def _validate_lighting_contract(raw_lighting: Any, *, legacy_light_dir: str) -> Dict[str, Any]:
    check_no_approval_keys(raw_lighting, err_cls=VisualPlanError)
    lobj = check_closed_keys(
        raw_lighting, _LIGHTING_REQ, _LIGHTING_OPT, "visual_plan.palette_light.lighting", err_cls=VisualPlanError
    )
    raw_sources = lobj["sources"]
    if not isinstance(raw_sources, list) or not raw_sources:
        raise VisualPlanError(
            "invalid-spec-field: palette_light.lighting.sources must be a non-empty list",
            code="invalid-spec-field",
        )
    seen_sids: Set[str] = set()
    primary_dir_vecs: List[Tuple[str, Tuple[float, float], Any]] = []
    legacy_vec = _direction_to_unit_vec(legacy_light_dir)
    for idx, raw_src in enumerate(raw_sources):
        slabel = f"visual_plan.palette_light.lighting.sources[{idx}]"
        check_no_approval_keys(raw_src, err_cls=VisualPlanError)
        sobj = check_closed_keys(raw_src, _LIGHT_SOURCE_REQ, _LIGHT_SOURCE_OPT, slabel, err_cls=VisualPlanError)
        sid = sobj["id"]
        if not isinstance(sid, str) or not sid.strip():
            raise VisualPlanError(f"invalid-field-type: {slabel}.id must be non-empty string", code="invalid-field-type")
        if sid in seen_sids:
            raise VisualPlanError(f"invalid-spec-field: duplicate light source id {sid!r}", code="invalid-spec-field")
        seen_sids.add(sid)

        kind = sobj["kind"]
        if kind not in _LIGHT_SOURCE_KINDS:
            raise VisualPlanError(
                f"invalid-spec-field: {slabel}.kind must be one of {sorted(_LIGHT_SOURCE_KINDS)}",
                code="invalid-spec-field",
            )
        role = sobj.get("role")
        if role is not None and role not in _LIGHT_SOURCE_ROLES:
            raise VisualPlanError(
                f"invalid-spec-field: {slabel}.role must be one of {sorted(_LIGHT_SOURCE_ROLES)}",
                code="invalid-spec-field",
            )
        if sobj.get("direction") is not None:
            _validate_direction_or_vec(sobj["direction"], f"{slabel}.direction")
        if sobj.get("position") is not None:
            pos = sobj["position"]
            if not isinstance(pos, list) or len(pos) != 2 or not all(is_num_strict(v) for v in pos):
                raise VisualPlanError(f"invalid-field-type: {slabel}.position must be [x, y] numbers", code="invalid-field-type")
        if sobj.get("elevation_deg") is not None:
            elev = sobj["elevation_deg"]
            if not is_num_strict(elev) or not (-90.0 <= float(elev) <= 90.0):
                raise VisualPlanError(
                    f"invalid-spec-field: {slabel}.elevation_deg must be number in [-90, 90]",
                    code="invalid-spec-field",
                )
        if sobj.get("intensity") is not None:
            inten = sobj["intensity"]
            if not is_num_strict(inten) or not (0.0 <= float(inten) <= 2.0):
                raise VisualPlanError(
                    f"invalid-spec-field: {slabel}.intensity must be number in [0.0, 2.0]",
                    code="invalid-spec-field",
                )
        if sobj.get("color") is not None:
            _validate_hex_str(sobj["color"], f"{slabel}.color")
        if sobj.get("casts_shadow") is not None and not isinstance(sobj["casts_shadow"], bool):
            raise VisualPlanError(f"invalid-field-type: {slabel}.casts_shadow must be bool", code="invalid-field-type")
        if sobj.get("shadow_dir") is not None:
            _validate_direction_or_vec(sobj["shadow_dir"], f"{slabel}.shadow_dir")
        if sobj.get("shadow_length") is not None and sobj["shadow_length"] not in _SHADOW_LENGTHS:
            raise VisualPlanError(
                f"invalid-spec-field: {slabel}.shadow_length must be one of {sorted(_SHADOW_LENGTHS)}",
                code="invalid-spec-field",
            )
        if sobj.get("affects_layers") is not None:
            _validate_str_list(sobj["affects_layers"], f"{slabel}.affects_layers")
        if sobj.get("affects_components") is not None:
            _validate_str_list(sobj["affects_components"], f"{slabel}.affects_components")
        if sobj.get("notes") is not None and not isinstance(sobj["notes"], str):
            raise VisualPlanError(f"invalid-field-type: {slabel}.notes must be string", code="invalid-field-type")

        if kind == "directional" and sobj.get("direction") is None and sobj.get("position") is None:
            raise VisualPlanError(
                f"invalid-spec-field: directional light source {sid!r} requires 'direction' or 'position'",
                code="invalid-spec-field",
            )
        if kind == "point" and sobj.get("position") is None and not sobj.get("affects_layers") and not sobj.get("affects_components"):
            raise VisualPlanError(
                f"invalid-spec-field: point light source {sid!r} requires 'position', 'affects_layers', or 'affects_components'",
                code="invalid-spec-field",
            )
        if kind == "directional" and role == "primary" and sobj.get("direction") is not None:
            sdir = sobj["direction"]
            svec = _direction_to_unit_vec(sdir)
            if svec is not None:
                primary_dir_vecs.append((sid, svec, sdir))
                if legacy_vec is not None:
                    dot = svec[0] * legacy_vec[0] + svec[1] * legacy_vec[1]
                    if (isinstance(sdir, str) and sdir != legacy_light_dir) or dot < 0.25:
                        raise VisualPlanError(
                            f"lighting-contract-contradiction: primary directional source {sid!r} direction {sdir!r} "
                            f"contradicts palette_light.light_dir={legacy_light_dir!r}",
                            code="lighting-contract-contradiction",
                        )

    if len(primary_dir_vecs) > 1:
        base_sid, base_v, base_raw = primary_dir_vecs[0]
        for other_sid, other_v, other_raw in primary_dir_vecs[1:]:
            dot = base_v[0] * other_v[0] + base_v[1] * other_v[1]
            if (isinstance(base_raw, str) and isinstance(other_raw, str) and base_raw != other_raw) or dot < 0.25:
                raise VisualPlanError(
                    f"lighting-contract-contradiction: primary directional sources {base_sid!r} ({base_raw!r}) and "
                    f"{other_sid!r} ({other_raw!r}) declare conflicting directions",
                    code="lighting-contract-contradiction",
                )

    if lobj.get("ambient") is not None:
        amb = check_closed_keys(lobj["ambient"], set(), _AMBIENT_OPT, "visual_plan.palette_light.lighting.ambient", err_cls=VisualPlanError)
        if amb.get("color") is not None:
            _validate_hex_str(amb["color"], "lighting.ambient.color")
        if amb.get("intensity") is not None:
            if not is_num_strict(amb["intensity"]) or not (0.0 <= float(amb["intensity"]) <= 1.0):
                raise VisualPlanError("invalid-spec-field: lighting.ambient.intensity must be in [0.0, 1.0]", code="invalid-spec-field")
        if amb.get("notes") is not None and not isinstance(amb["notes"], str):
            raise VisualPlanError("invalid-field-type: lighting.ambient.notes must be string", code="invalid-field-type")

    if lobj.get("cast_shadows") is not None:
        cs = check_closed_keys(lobj["cast_shadows"], set(), _CAST_SHADOWS_OPT, "visual_plan.palette_light.lighting.cast_shadows", err_cls=VisualPlanError)
        if cs.get("enabled") is not None and not isinstance(cs["enabled"], bool):
            raise VisualPlanError("invalid-field-type: lighting.cast_shadows.enabled must be bool", code="invalid-field-type")
        if cs.get("direction") is not None:
            _validate_direction_or_vec(cs["direction"], "lighting.cast_shadows.direction")
        if cs.get("length") is not None and cs["length"] not in _SHADOW_LENGTHS:
            raise VisualPlanError(f"invalid-spec-field: lighting.cast_shadows.length must be one of {sorted(_SHADOW_LENGTHS)}", code="invalid-spec-field")
        for tk in ("color_notes", "notes"):
            if cs.get(tk) is not None and not isinstance(cs[tk], str):
                raise VisualPlanError(f"invalid-field-type: lighting.cast_shadows.{tk} must be string", code="invalid-field-type")

    if lobj.get("contact_shadows") is not None:
        cts = check_closed_keys(lobj["contact_shadows"], set(), _CONTACT_SHADOWS_OPT, "visual_plan.palette_light.lighting.contact_shadows", err_cls=VisualPlanError)
        if cts.get("enabled") is not None and not isinstance(cts["enabled"], bool):
            raise VisualPlanError("invalid-field-type: lighting.contact_shadows.enabled must be bool", code="invalid-field-type")
        if cts.get("expected_on") is not None:
            _validate_str_list(cts["expected_on"], "lighting.contact_shadows.expected_on")
        if cts.get("notes") is not None and not isinstance(cts["notes"], str):
            raise VisualPlanError("invalid-field-type: lighting.contact_shadows.notes must be string", code="invalid-field-type")

    if lobj.get("atmospheric_perspective") is not None:
        at = check_closed_keys(lobj["atmospheric_perspective"], set(), _ATMOS_OPT, "visual_plan.palette_light.lighting.atmospheric_perspective", err_cls=VisualPlanError)
        if at.get("enabled") is not None and not isinstance(at["enabled"], bool):
            raise VisualPlanError("invalid-field-type: lighting.atmospheric_perspective.enabled must be bool", code="invalid-field-type")
        if at.get("far_tint") is not None:
            _validate_hex_str(at["far_tint"], "lighting.atmospheric_perspective.far_tint")
        for tk in ("contrast_falloff", "notes"):
            if at.get(tk) is not None and not isinstance(at[tk], str):
                raise VisualPlanError(f"invalid-field-type: lighting.atmospheric_perspective.{tk} must be string", code="invalid-field-type")

    if lobj.get("notes") is not None and not isinstance(lobj["notes"], str):
        raise VisualPlanError("invalid-field-type: lighting.notes must be string", code="invalid-field-type")
    return lobj


def validate_visual_plan(
    raw: Any,
    *,
    plan_dir: Optional[Path] = None,
    palette: Optional[Sequence[RGB]] = None,
    anatomy_parts: Optional[Sequence[str]] = None,
    workspace_root: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Validate closed pixelsmith-visual-plan/1 schema and cross-check palette & anatomy parts."""
    check_no_approval_keys(raw, err_cls=VisualPlanError)
    obj = check_closed_keys(raw, _PLAN_TOP_REQ, _PLAN_TOP_OPT, "visual_plan.json", err_cls=VisualPlanError)
    if obj["schema"] != VISUAL_PLAN_SCHEMA:
        raise VisualPlanError(
            f"invalid-spec-field: visual_plan schema must be {VISUAL_PLAN_SCHEMA!r}",
            code="invalid-spec-field",
        )

    # 1. Intent
    intent = check_closed_keys(obj["intent"], _INTENT_REQ, _INTENT_OPT, "visual_plan.intent", err_cls=VisualPlanError)
    if not isinstance(intent["subject"], str) or not intent["subject"].strip():
        raise VisualPlanError("invalid-field-type: intent.subject must be non-empty string", code="invalid-field-type")
    if not isinstance(intent["role"], str) or not intent["role"].strip():
        raise VisualPlanError("invalid-field-type: intent.role must be non-empty string", code="invalid-field-type")
    if "canvas" in intent and intent["canvas"] is not None:
        cv = intent["canvas"]
        if not isinstance(cv, list) or len(cv) != 2 or not all(is_int_strict(v) and v >= 1 for v in cv):
            raise VisualPlanError("invalid-field-type: intent.canvas must be [w, h] positive ints", code="invalid-field-type")
    if intent.get("perspective") is not None and (not isinstance(intent["perspective"], str) or not intent["perspective"].strip()):
        raise VisualPlanError("invalid-field-type: intent.perspective must be non-empty string", code="invalid-field-type")
    if intent.get("focal_hierarchy") is not None:
        _validate_str_list(intent["focal_hierarchy"], "intent.focal_hierarchy")

    # 2. Planes
    planes = check_closed_keys(obj["planes"], _PLANES_REQ, _PLANES_OPT, "visual_plan.planes", err_cls=VisualPlanError)
    if planes["mode"] not in _PLANE_MODES:
        raise VisualPlanError(f"invalid-spec-field: planes.mode must be one of {sorted(_PLANE_MODES)}", code="invalid-spec-field")
    if planes.get("depth_density") is not None:
        dd_map = planes["depth_density"]
        if not isinstance(dd_map, dict) or not all(
            isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip() for k, v in dd_map.items()
        ):
            raise VisualPlanError("invalid-field-type: planes.depth_density must map non-empty strings to non-empty strings", code="invalid-field-type")
    if planes.get("layer_roles") is not None:
        lr_map = planes["layer_roles"]
        if not isinstance(lr_map, dict) or not all(
            isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip() for k, v in lr_map.items()
        ):
            raise VisualPlanError("invalid-field-type: planes.layer_roles must map layer IDs to non-empty role strings", code="invalid-field-type")

    # 3. Anatomy
    anat = check_closed_keys(obj["anatomy"], _ANAT_REQ, _ANAT_OPT, "visual_plan.anatomy", err_cls=VisualPlanError)
    if anat["mode"] not in _ANATOMY_MODES:
        raise VisualPlanError(f"invalid-spec-field: anatomy.mode must be one of {sorted(_ANATOMY_MODES)}", code="invalid-spec-field")

    # 4. Shape
    shape = check_closed_keys(obj["shape"], _SHAPE_REQ, _SHAPE_OPT, "visual_plan.shape", err_cls=VisualPlanError)
    if not isinstance(shape["silhouette_goal"], str) or not shape["silhouette_goal"].strip():
        raise VisualPlanError("invalid-field-type: shape.silhouette_goal must be non-empty string", code="invalid-field-type")

    # 5. Form
    form = check_closed_keys(obj["form"], _FORM_REQ, _FORM_OPT, "visual_plan.form", err_cls=VisualPlanError)
    if form["mode"] not in _FORM_MODES:
        raise VisualPlanError(f"invalid-spec-field: form.mode must be one of {sorted(_FORM_MODES)}", code="invalid-spec-field")

    # 7. Palette & Light (validated before materials so palette size is known)
    pl = check_closed_keys(obj["palette_light"], _PAL_LIGHT_REQ, _PAL_LIGHT_OPT, "visual_plan.palette_light", err_cls=VisualPlanError)
    if pl["light_dir"] not in _LIGHT_DIRS:
        raise VisualPlanError(f"invalid-spec-field: palette_light.light_dir must be one of {sorted(_LIGHT_DIRS)}", code="invalid-spec-field")
    if pl["outline_mode"] not in _OUTLINE_MODES:
        raise VisualPlanError(f"invalid-spec-field: palette_light.outline_mode must be one of {sorted(_OUTLINE_MODES)}", code="invalid-spec-field")
    if pl.get("strict_palette") is not None and not isinstance(pl["strict_palette"], bool):
        raise VisualPlanError("invalid-field-type: palette_light.strict_palette must be bool", code="invalid-field-type")
    if pl.get("lighting") is not None:
        _validate_lighting_contract(pl["lighting"], legacy_light_dir=str(pl["light_dir"]))

    pal_size = _resolve_palette_size(str(pl["palette_source"]), palette_override=palette, plan_dir=plan_dir)

    # Resolve anatomy part set if anatomy_ref exists and anatomy_parts wasn't passed
    known_parts: Optional[Set[str]] = set(anatomy_parts) if anatomy_parts is not None else None
    if known_parts is None and anat.get("anatomy_ref") and plan_dir is not None:
        validate_rel_posix_syntax(str(anat["anatomy_ref"]), max_leading_up=4, err_cls=VisualPlanError)
        ap = (plan_dir / str(anat["anatomy_ref"])).resolve()
        if ap.is_file():
            loaded_anat = load_anatomy(str(ap), workspace_root=workspace_root)
            known_parts = set(loaded_anat.part_names)

    # 6. Materials
    mats = obj["materials"]
    if not isinstance(mats, dict):
        raise VisualPlanError("invalid-field-type: visual_plan.materials must be an object", code="invalid-field-type")
    mat_assigned_components: List[Tuple[str, str]] = []
    for mat_id, mat_raw in mats.items():
        if not isinstance(mat_id, str) or not mat_id.strip():
            raise VisualPlanError("invalid-field-type: material id must be non-empty string", code="invalid-field-type")
        mobj = check_closed_keys(mat_raw, _MAT_REQ, _MAT_OPT, f"visual_plan.materials.{mat_id}", err_cls=VisualPlanError)
        if mobj["surface_class"] not in _SURFACE_CLASSES:
            raise VisualPlanError(
                f"invalid-spec-field: materials.{mat_id}.surface_class {mobj['surface_class']!r} not in {sorted(_SURFACE_CLASSES)}",
                code="invalid-spec-field",
            )
        has_pchars = mobj.get("palette_chars") is not None
        has_phex = mobj.get("palette_hex") is not None
        if not has_pchars and not has_phex:
            raise VisualPlanError(
                f"invalid-spec-field: materials.{mat_id} requires 'palette_chars' and/or 'palette_hex'",
                code="invalid-spec-field",
            )
        if has_pchars:
            pchars = mobj["palette_chars"]
            if not isinstance(pchars, list) or not pchars or not all(isinstance(c, str) and len(c) == 1 for c in pchars):
                raise VisualPlanError(
                    f"invalid-field-type: materials.{mat_id}.palette_chars must be a non-empty list of 1-char palette indices",
                    code="invalid-field-type",
                )
            for ch in pchars:
                pos = CHARSET.find(ch)
                if pos < 0:
                    raise VisualPlanError(
                        f"invalid-spec-field: materials.{mat_id} contains invalid palette char {ch!r}",
                        code="invalid-spec-field",
                    )
                if pal_size is not None and pos >= pal_size:
                    raise VisualPlanError(
                        f"off-palette-material-char: materials.{mat_id} char {ch!r} exceeds locked palette size {pal_size}",
                        code="off-palette-material-char",
                    )
        if has_phex:
            phex = mobj["palette_hex"]
            if not isinstance(phex, list) or not phex:
                raise VisualPlanError(
                    f"invalid-field-type: materials.{mat_id}.palette_hex must be a non-empty list of #rrggbb strings",
                    code="invalid-field-type",
                )
            for hi, hx in enumerate(phex):
                _validate_hex_str(hx, f"materials.{mat_id}.palette_hex[{hi}]")
        aparts = mobj.get("assigned_parts") or []
        if not isinstance(aparts, list) or not all(isinstance(x, str) for x in aparts):
            raise VisualPlanError(
                f"invalid-field-type: materials.{mat_id}.assigned_parts must be a list of part names",
                code="invalid-field-type",
            )
        if known_parts is not None:
            for pname in aparts:
                if pname not in known_parts:
                    raise VisualPlanError(
                        f"unknown-part-in-visual-plan: materials.{mat_id} references unknown part {pname!r}",
                        code="unknown-part-in-visual-plan",
                    )
        if mobj.get("assigned_layers") is not None:
            _validate_str_list(mobj["assigned_layers"], f"materials.{mat_id}.assigned_layers")
        if mobj.get("assigned_details") is not None:
            _validate_str_list(mobj["assigned_details"], f"materials.{mat_id}.assigned_details")
        if mobj.get("assigned_components") is not None:
            for cid in _validate_str_list(mobj["assigned_components"], f"materials.{mat_id}.assigned_components"):
                mat_assigned_components.append((mat_id, cid))
        if mobj.get("palette_roles") is not None:
            proles = mobj["palette_roles"]
            if not isinstance(proles, dict):
                raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.palette_roles must be an object", code="invalid-field-type")
            for rk, rv in proles.items():
                if not isinstance(rk, str) or not rk.strip():
                    raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.palette_roles keys must be non-empty strings", code="invalid-field-type")
                _validate_str_list(rv, f"materials.{mat_id}.palette_roles.{rk}")
        if mobj.get("strict_palette") is not None and not isinstance(mobj["strict_palette"], bool):
            raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.strict_palette must be bool", code="invalid-field-type")
        if mobj.get("texture_conventions") is not None:
            tc = mobj["texture_conventions"]
            if isinstance(tc, str):
                if not tc.strip():
                    raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.texture_conventions must be non-empty", code="invalid-field-type")
            elif isinstance(tc, dict):
                tc_obj = check_closed_keys(tc, set(), _MAT_TEX_OPT, f"visual_plan.materials.{mat_id}.texture_conventions", err_cls=VisualPlanError)
                for bkey in ("dither_allowed", "allow_repetition"):
                    if tc_obj.get(bkey) is not None and not isinstance(tc_obj[bkey], bool):
                        raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.texture_conventions.{bkey} must be bool", code="invalid-field-type")
                for skey in ("cluster_scale", "pattern_notes"):
                    if tc_obj.get(skey) is not None and not isinstance(tc_obj[skey], str):
                        raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.texture_conventions.{skey} must be string", code="invalid-field-type")
            else:
                raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.texture_conventions must be string or object", code="invalid-field-type")
        if mobj.get("lighting_response") is not None:
            lr = mobj["lighting_response"]
            if isinstance(lr, str):
                if not lr.strip():
                    raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.lighting_response must be non-empty", code="invalid-field-type")
            elif isinstance(lr, dict):
                lr_obj = check_closed_keys(lr, set(), _MAT_LIGHT_OPT, f"visual_plan.materials.{mat_id}.lighting_response", err_cls=VisualPlanError)
                for bkey in ("emissive", "specular"):
                    if lr_obj.get(bkey) is not None and not isinstance(lr_obj[bkey], bool):
                        raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.lighting_response.{bkey} must be bool", code="invalid-field-type")
                for skey in ("response_type", "shadow_tint", "notes"):
                    if lr_obj.get(skey) is not None and not isinstance(lr_obj[skey], str):
                        raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.lighting_response.{skey} must be string", code="invalid-field-type")
            else:
                raise VisualPlanError(f"invalid-field-type: materials.{mat_id}.lighting_response must be string or object", code="invalid-field-type")

    # 8. Pixel Grammar
    pg = check_closed_keys(obj["pixel_grammar"], _GRAMMAR_REQ, _GRAMMAR_OPT, "visual_plan.pixel_grammar", err_cls=VisualPlanError)
    if pg["dither_policy"] not in _DITHER_POLICIES:
        raise VisualPlanError(f"invalid-spec-field: pixel_grammar.dither_policy must be one of {sorted(_DITHER_POLICIES)}", code="invalid-spec-field")
    if "minimal_style" in pg and pg["minimal_style"] is not None:
        if not isinstance(pg["minimal_style"], bool):
            raise VisualPlanError("invalid-field-type: pixel_grammar.minimal_style must be bool", code="invalid-field-type")
    if pg.get("pixel_scale_notes") is not None and not isinstance(pg["pixel_scale_notes"], str):
        raise VisualPlanError("invalid-field-type: pixel_grammar.pixel_scale_notes must be string", code="invalid-field-type")
    dither_layers: Set[str] = set()
    no_dither_layers: Set[str] = set()
    if pg.get("dither_layers") is not None:
        dither_layers = set(_validate_str_list(pg["dither_layers"], "pixel_grammar.dither_layers"))
    if pg.get("no_dither_layers") is not None:
        no_dither_layers = set(_validate_str_list(pg["no_dither_layers"], "pixel_grammar.no_dither_layers"))
    if dither_layers & no_dither_layers:
        raise VisualPlanError(
            f"invalid-spec-field: pixel_grammar.dither_layers and no_dither_layers overlap on {sorted(dither_layers & no_dither_layers)}",
            code="invalid-spec-field",
        )
    if "intentional_1px" in pg and pg["intentional_1px"] is not None:
        if not isinstance(pg["intentional_1px"], list):
            raise VisualPlanError("invalid-field-type: pixel_grammar.intentional_1px must be a list", code="invalid-field-type")
        for idx, item in enumerate(pg["intentional_1px"]):
            iobj = check_closed_keys(
                item,
                _INTENTIONAL_1PX_REQ,
                _INTENTIONAL_1PX_OPT,
                f"visual_plan.pixel_grammar.intentional_1px[{idx}]",
                err_cls=VisualPlanError,
            )
            if not isinstance(iobj["coords"], list):
                raise VisualPlanError(
                    f"invalid-field-type: intentional_1px[{idx}].coords must be a list of [x, y]",
                    code="invalid-field-type",
                )
            for pt in iobj["coords"]:
                if not isinstance(pt, list) or len(pt) != 2 or not all(is_int_strict(v) for v in pt):
                    raise VisualPlanError(
                        f"invalid-field-type: intentional_1px[{idx}].coords must be [x, y] ints",
                        code="invalid-field-type",
                    )
            if iobj.get("layer_id") is not None and (not isinstance(iobj["layer_id"], str) or not iobj["layer_id"].strip()):
                raise VisualPlanError(f"invalid-field-type: intentional_1px[{idx}].layer_id must be non-empty string", code="invalid-field-type")
    if pg.get("intentional_clusters") is not None:
        if not isinstance(pg["intentional_clusters"], list):
            raise VisualPlanError("invalid-field-type: pixel_grammar.intentional_clusters must be a list", code="invalid-field-type")
        for idx, item in enumerate(pg["intentional_clusters"]):
            clabel = f"visual_plan.pixel_grammar.intentional_clusters[{idx}]"
            cobj = check_closed_keys(item, set(), _INTENTIONAL_CLUSTER_OPT, clabel, err_cls=VisualPlanError)
            if not any(cobj.get(k) is not None for k in ("coords", "mask", "layer_id", "part")):
                raise VisualPlanError(
                    f"invalid-spec-field: {clabel} requires at least one selector ('coords', 'mask', 'layer_id', or 'part')",
                    code="invalid-spec-field",
                )
            if cobj.get("kind") is not None and cobj["kind"] not in _INTENTIONAL_CLUSTER_KINDS:
                raise VisualPlanError(
                    f"invalid-spec-field: {clabel}.kind must be one of {sorted(_INTENTIONAL_CLUSTER_KINDS)}",
                    code="invalid-spec-field",
                )
            if cobj.get("mask") is not None:
                validate_mask_spec_structure(cobj["mask"], label=f"{clabel}.mask", base_dir=plan_dir, err_cls=VisualPlanError)
            if cobj.get("coords") is not None:
                if not isinstance(cobj["coords"], list):
                    raise VisualPlanError(f"invalid-field-type: {clabel}.coords must be list of [x, y]", code="invalid-field-type")
                for pt in cobj["coords"]:
                    if not isinstance(pt, list) or len(pt) != 2 or not all(is_int_strict(v) for v in pt):
                        raise VisualPlanError(f"invalid-field-type: {clabel}.coords must be [x, y] ints", code="invalid-field-type")
            for skey in ("label", "layer_id", "part", "reason"):
                if cobj.get(skey) is not None and (not isinstance(cobj[skey], str) or not cobj[skey].strip()):
                    raise VisualPlanError(f"invalid-field-type: {clabel}.{skey} must be non-empty string", code="invalid-field-type")
    if pg.get("allowed_holes") is not None:
        if not isinstance(pg["allowed_holes"], list):
            raise VisualPlanError("invalid-field-type: pixel_grammar.allowed_holes must be a list", code="invalid-field-type")
        for idx, item in enumerate(pg["allowed_holes"]):
            hlabel = f"visual_plan.pixel_grammar.allowed_holes[{idx}]"
            hobj = check_closed_keys(item, set(), _ALLOWED_HOLE_OPT, hlabel, err_cls=VisualPlanError)
            if not any(hobj.get(k) is not None for k in ("layer_id", "mask", "bbox")):
                raise VisualPlanError(
                    f"invalid-spec-field: {hlabel} requires at least one of 'layer_id', 'mask', or 'bbox'",
                    code="invalid-spec-field",
                )
            if hobj.get("mask") is not None:
                validate_mask_spec_structure(hobj["mask"], label=f"{hlabel}.mask", base_dir=plan_dir, err_cls=VisualPlanError)
            if hobj.get("bbox") is not None:
                bb = hobj["bbox"]
                if not isinstance(bb, list) or len(bb) != 4 or not all(is_int_strict(v) for v in bb) or bb[2] < 1 or bb[3] < 1:
                    raise VisualPlanError(f"invalid-spec-field: {hlabel}.bbox must be [x, y, w, h] ints with w,h >= 1", code="invalid-spec-field")
            for skey in ("label", "layer_id", "reason"):
                if hobj.get(skey) is not None and (not isinstance(hobj[skey], str) or not hobj[skey].strip()):
                    raise VisualPlanError(f"invalid-field-type: {hlabel}.{skey} must be non-empty string", code="invalid-field-type")

    # 9. Motion
    mot = check_closed_keys(obj["motion"], _MOTION_REQ, _MOTION_OPT, "visual_plan.motion", err_cls=VisualPlanError)
    if mot["mode"] not in _MOTION_MODES:
        raise VisualPlanError(f"invalid-spec-field: motion.mode must be one of {sorted(_MOTION_MODES)}", code="invalid-spec-field")
    if mot.get("motion_hierarchy") is not None:
        mh = check_closed_keys(
            mot["motion_hierarchy"], set(), _MOTION_HIERARCHY_OPT, "visual_plan.motion.motion_hierarchy", err_cls=VisualPlanError
        )
        for mhk in ("focal_layers", "primary_movers", "secondary_movers", "ambient_movers", "quiet_layers", "exempt_layers"):
            if mh.get(mhk) is not None:
                vals = mh[mhk]
                if not isinstance(vals, list) or any(not isinstance(v, str) or not v.strip() for v in vals):
                    raise VisualPlanError(
                        f"invalid-field-type: visual_plan.motion.motion_hierarchy.{mhk} must be a list of non-empty layer/detail ids",
                        code="invalid-field-type",
                    )
        if mh.get("notes") is not None and not isinstance(mh["notes"], str):
            raise VisualPlanError("invalid-field-type: visual_plan.motion.motion_hierarchy.notes must be string", code="invalid-field-type")

    # 10. Optional adaptive multi-scale detail_hierarchy
    detail_hierarchy_by_id: Dict[str, Dict[str, Any]] = {}
    if "detail_hierarchy" in obj and obj["detail_hierarchy"] is not None:
        dh = obj["detail_hierarchy"]
        if not isinstance(dh, list):
            raise VisualPlanError("invalid-field-type: visual_plan.detail_hierarchy must be a list", code="invalid-field-type")
        seen_dids: Set[str] = set()
        parent_map: Dict[str, Optional[str]] = {}
        for idx, raw_d in enumerate(dh):
            label = f"visual_plan.detail_hierarchy[{idx}]"
            check_no_approval_keys(raw_d, err_cls=VisualPlanError)
            dobj = check_closed_keys(raw_d, _DETAIL_HIERARCHY_REQ, _DETAIL_HIERARCHY_OPT, label, err_cls=VisualPlanError)
            did = dobj["id"]
            if not isinstance(did, str) or not did.strip():
                raise VisualPlanError(f"invalid-field-type: {label}.id must be non-empty string", code="invalid-field-type")
            if did in seen_dids:
                raise VisualPlanError(f"invalid-spec-field: duplicate detail_hierarchy id {did!r}", code="invalid-spec-field")
            seen_dids.add(did)
            detail_hierarchy_by_id[did] = dobj

            if dobj["scale"] not in DETAIL_SCALES:
                raise VisualPlanError(
                    f"invalid-spec-field: {label}.scale must be one of {DETAIL_SCALES} (got {dobj['scale']!r})",
                    code="invalid-spec-field",
                )
            if dobj["motion_role"] not in DETAIL_MOTION_ROLES:
                raise VisualPlanError(
                    f"invalid-spec-field: {label}.motion_role must be one of {DETAIL_MOTION_ROLES} (got {dobj['motion_role']!r})",
                    code="invalid-spec-field",
                )
            pid = dobj.get("parent_id")
            if pid is not None:
                if not isinstance(pid, str) or not pid.strip():
                    raise VisualPlanError(f"invalid-field-type: {label}.parent_id must be non-empty string", code="invalid-field-type")
            parent_map[did] = pid

            if dobj.get("layer_id") is not None:
                if not isinstance(dobj["layer_id"], str) or not dobj["layer_id"].strip():
                    raise VisualPlanError(f"invalid-field-type: {label}.layer_id must be non-empty string", code="invalid-field-type")
            if dobj.get("part") is not None:
                if not isinstance(dobj["part"], str) or not dobj["part"].strip():
                    raise VisualPlanError(f"invalid-field-type: {label}.part must be non-empty string", code="invalid-field-type")
                if known_parts is not None and dobj["part"] not in known_parts:
                    raise VisualPlanError(
                        f"unknown-part-in-visual-plan: {label}.part references unknown part {dobj['part']!r}",
                        code="unknown-part-in-visual-plan",
                    )
            if dobj.get("material") is not None:
                if not isinstance(dobj["material"], str) or not dobj["material"].strip():
                    raise VisualPlanError(f"invalid-field-type: {label}.material must be non-empty string", code="invalid-field-type")
                if dobj["material"] not in mats:
                    raise VisualPlanError(
                        f"unknown-reference-id: {label}.material references unknown material {dobj['material']!r}",
                        code="unknown-reference-id",
                    )
            if dobj.get("mask") is not None:
                validate_mask_spec_structure(dobj["mask"], label=f"{label}.mask", base_dir=plan_dir, err_cls=VisualPlanError)
            if dobj.get("coords") is not None:
                if not isinstance(dobj["coords"], list):
                    raise VisualPlanError(f"invalid-field-type: {label}.coords must be a list of [x, y]", code="invalid-field-type")
                for pt in dobj["coords"]:
                    if not isinstance(pt, list) or len(pt) != 2 or not all(is_int_strict(v) for v in pt):
                        raise VisualPlanError(
                            f"invalid-field-type: {label}.coords entries must be [x, y] ints",
                            code="invalid-field-type",
                        )
                    if int(pt[0]) < 0 or int(pt[1]) < 0:
                        raise VisualPlanError(
                            f"coord-out-of-bounds: {label}.coords entry {pt!r} must be non-negative",
                            code="coord-out-of-bounds",
                        )
            if dobj.get("motion_kind") is not None and dobj["motion_kind"] not in DETAIL_MOTION_KINDS:
                raise VisualPlanError(
                    f"invalid-spec-field: {label}.motion_kind must be one of {DETAIL_MOTION_KINDS} (got {dobj['motion_kind']!r})",
                    code="invalid-spec-field",
                )
            if dobj.get("motion_intent") is not None and not isinstance(dobj["motion_intent"], str):
                raise VisualPlanError(f"invalid-field-type: {label}.motion_intent must be string", code="invalid-field-type")
            if dobj.get("condition") is not None:
                if not isinstance(dobj["condition"], str) or not dobj["condition"].strip():
                    raise VisualPlanError(f"invalid-field-type: {label}.condition must be non-empty string", code="invalid-field-type")
            if dobj.get("condition_active") is not None and not isinstance(dobj["condition_active"], bool):
                raise VisualPlanError(f"invalid-field-type: {label}.condition_active must be bool", code="invalid-field-type")
            if dobj.get("connectivity_policy") is not None:
                dpol = dobj["connectivity_policy"]
                if not isinstance(dpol, str) or dpol not in _CONNECTIVITY_POLICIES:
                    raise VisualPlanError(
                        f"invalid-spec-field: {label}.connectivity_policy must be one of {_CONNECTIVITY_POLICIES} (got {dpol!r})",
                        code="invalid-spec-field",
                    )
                if dpol == "allow_animated_fragments":
                    is_active_dyn = (dobj["motion_role"] == "dynamic") or (
                        dobj["motion_role"] == "conditional" and dobj.get("condition_active") is True
                    )
                    if not is_active_dyn:
                        raise VisualPlanError(
                            f"invalid-spec-field: {label}.connectivity_policy='allow_animated_fragments' requires motion_role='dynamic' "
                            "or (motion_role='conditional' and condition_active=true)",
                            code="invalid-spec-field",
                        )
            if dobj.get("synchronized") is not None and not isinstance(dobj["synchronized"], bool):
                raise VisualPlanError(f"invalid-field-type: {label}.synchronized must be bool", code="invalid-field-type")
            if dobj.get("notes") is not None and not isinstance(dobj["notes"], str):
                raise VisualPlanError(f"invalid-field-type: {label}.notes must be string", code="invalid-field-type")

        # Parent existence & cycle detection
        for did, pid in parent_map.items():
            if pid is not None and pid not in seen_dids:
                raise VisualPlanError(
                    f"unknown-reference-id: detail_hierarchy {did!r} references unknown parent_id {pid!r}",
                    code="unknown-reference-id",
                )
        for did in parent_map:
            visited: Set[str] = set()
            cur: Optional[str] = did
            while cur is not None:
                if cur in visited:
                    raise VisualPlanError(
                        f"cycle-in-detail-hierarchy: cycle detected involving detail {cur!r}",
                        code="cycle-in-detail-hierarchy",
                    )
                visited.add(cur)
                cur = parent_map.get(cur)

    # 11. Optional scene-wide coherence contract (`scene_coherence`)
    if obj.get("scene_coherence") is not None:
        check_no_approval_keys(obj["scene_coherence"], err_cls=VisualPlanError)
        sc_obj = check_closed_keys(
            obj["scene_coherence"], set(), _SCENE_COHERENCE_OPT, "visual_plan.scene_coherence", err_cls=VisualPlanError
        )
        for skey in ("pixel_scale", "perspective", "depth_structure", "silhouette_conventions", "texture_conventions", "notes"):
            if sc_obj.get(skey) is not None and not isinstance(sc_obj[skey], str):
                raise VisualPlanError(f"invalid-field-type: scene_coherence.{skey} must be string", code="invalid-field-type")
        if sc_obj.get("focal_hierarchy") is not None:
            _validate_str_list(sc_obj["focal_hierarchy"], "scene_coherence.focal_hierarchy")
        if sc_obj.get("detail_density_rules") is not None:
            ddr = sc_obj["detail_density_rules"]
            if isinstance(ddr, str):
                pass
            elif isinstance(ddr, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in ddr.items()):
                pass
            else:
                raise VisualPlanError(
                    "invalid-field-type: scene_coherence.detail_density_rules must be string or string map",
                    code="invalid-field-type",
                )

    # 12. Optional general-purpose semantic components (`semantic_components`)
    comp_ids: Set[str] = set()
    if obj.get("semantic_components") is not None:
        scomps = obj["semantic_components"]
        if not isinstance(scomps, list):
            raise VisualPlanError("invalid-field-type: visual_plan.semantic_components must be a list", code="invalid-field-type")
        for idx, raw_c in enumerate(scomps):
            clabel = f"visual_plan.semantic_components[{idx}]"
            check_no_approval_keys(raw_c, err_cls=VisualPlanError)
            cobj = check_closed_keys(raw_c, _SEMANTIC_COMP_REQ, _SEMANTIC_COMP_OPT, clabel, err_cls=VisualPlanError)
            cid = cobj["id"]
            if not isinstance(cid, str) or not cid.strip():
                raise VisualPlanError(f"invalid-field-type: {clabel}.id must be non-empty string", code="invalid-field-type")
            if cid in comp_ids:
                raise VisualPlanError(f"invalid-spec-field: duplicate semantic_components id {cid!r}", code="invalid-spec-field")
            comp_ids.add(cid)
            if cobj["category"] not in _SEMANTIC_CATEGORIES:
                raise VisualPlanError(
                    f"invalid-spec-field: {clabel}.category must be one of {sorted(_SEMANTIC_CATEGORIES)}",
                    code="invalid-spec-field",
                )
            for skey in ("layer_id", "detail_id", "grounded_on", "attached_to"):
                if cobj.get(skey) is not None and (not isinstance(cobj[skey], str) or not cobj[skey].strip()):
                    raise VisualPlanError(f"invalid-field-type: {clabel}.{skey} must be non-empty string", code="invalid-field-type")
            if cobj.get("part") is not None:
                if not isinstance(cobj["part"], str) or not cobj["part"].strip():
                    raise VisualPlanError(f"invalid-field-type: {clabel}.part must be non-empty string", code="invalid-field-type")
                if known_parts is not None and cobj["part"] not in known_parts:
                    raise VisualPlanError(
                        f"unknown-part-in-visual-plan: {clabel}.part references unknown part {cobj['part']!r}",
                        code="unknown-part-in-visual-plan",
                    )
            if cobj.get("material") is not None:
                if not isinstance(cobj["material"], str) or not cobj["material"].strip():
                    raise VisualPlanError(f"invalid-field-type: {clabel}.material must be non-empty string", code="invalid-field-type")
                if cobj["material"] not in mats:
                    raise VisualPlanError(
                        f"unknown-reference-id: {clabel}.material references unknown material {cobj['material']!r}",
                        code="unknown-reference-id",
                    )
            if cobj.get("mask") is not None:
                validate_mask_spec_structure(cobj["mask"], label=f"{clabel}.mask", base_dir=plan_dir, err_cls=VisualPlanError)
            if cobj.get("depth_plane") is not None and cobj["depth_plane"] not in _DEPTH_PLANES:
                raise VisualPlanError(
                    f"invalid-spec-field: {clabel}.depth_plane must be one of {sorted(_DEPTH_PLANES)}",
                    code="invalid-spec-field",
                )
            if cobj.get("detail_density") is not None and cobj["detail_density"] not in _DETAIL_DENSITIES:
                raise VisualPlanError(
                    f"invalid-spec-field: {clabel}.detail_density must be one of {sorted(_DETAIL_DENSITIES)}",
                    code="invalid-spec-field",
                )
            if cobj.get("connectivity_policy") is not None:
                cpol = cobj["connectivity_policy"]
                if not isinstance(cpol, str) or cpol not in _CONNECTIVITY_POLICIES:
                    raise VisualPlanError(
                        f"invalid-spec-field: {clabel}.connectivity_policy must be one of {_CONNECTIVITY_POLICIES} (got {cpol!r})",
                        code="invalid-spec-field",
                    )
                if cpol == "allow_animated_fragments":
                    did_ref = cobj.get("detail_id")
                    if not isinstance(did_ref, str) or not did_ref.strip():
                        raise VisualPlanError(
                            f"invalid-spec-field: {clabel}.connectivity_policy='allow_animated_fragments' requires a non-empty detail_id",
                            code="invalid-spec-field",
                        )
                    dh_entry = detail_hierarchy_by_id.get(did_ref)
                    if dh_entry is not None:
                        dh_role = dh_entry.get("motion_role")
                        dh_ok = (dh_role == "dynamic") or (
                            dh_role == "conditional" and dh_entry.get("condition_active") is True
                        )
                        if not dh_ok:
                            raise VisualPlanError(
                                f"invalid-spec-field: {clabel}.connectivity_policy='allow_animated_fragments' references "
                                f"detail_hierarchy {did_ref!r} which is not actively dynamic",
                                code="invalid-spec-field",
                            )
            for bkey in ("allow_disconnected", "allow_holes"):
                if cobj.get(bkey) is not None and not isinstance(cobj[bkey], bool):
                    raise VisualPlanError(f"invalid-field-type: {clabel}.{bkey} must be bool", code="invalid-field-type")
            if cobj.get("connectivity_policy") == "connected" and cobj.get("allow_disconnected") is True:
                raise VisualPlanError(
                    f"invalid-spec-field: {clabel}: contradictory connectivity_policy='connected' and allow_disconnected=true",
                    code="invalid-spec-field",
                )
            if cobj.get("connectivity_policy") == "scatter" and cobj.get("allow_disconnected") is False:
                raise VisualPlanError(
                    f"invalid-spec-field: {clabel}: contradictory connectivity_policy='scatter' and allow_disconnected=false",
                    code="invalid-spec-field",
                )
            if cobj.get("notes") is not None and not isinstance(cobj["notes"], str):
                raise VisualPlanError(f"invalid-field-type: {clabel}.notes must be string", code="invalid-field-type")

    if mat_assigned_components:
        for mat_id, cid in mat_assigned_components:
            if cid not in comp_ids:
                raise VisualPlanError(
                    f"unknown-reference-id: materials.{mat_id}.assigned_components references unknown component {cid!r}",
                    code="unknown-reference-id",
                )

    if isinstance(pl.get("lighting"), dict):
        for src in pl["lighting"].get("sources") or []:
            for cid in src.get("affects_components") or []:
                if cid not in comp_ids:
                    raise VisualPlanError(
                        f"unknown-reference-id: lighting source {src['id']!r} affects_components references unknown component {cid!r}",
                        code="unknown-reference-id",
                    )

    # 13. Optional structural attachment contracts (`structural_attachments`)
    if obj.get("structural_attachments") is not None:
        satt = obj["structural_attachments"]
        if not isinstance(satt, list):
            raise VisualPlanError("invalid-field-type: visual_plan.structural_attachments must be a list", code="invalid-field-type")
        seen_aids: Set[str] = set()
        for idx, raw_a in enumerate(satt):
            alabel = f"visual_plan.structural_attachments[{idx}]"
            check_no_approval_keys(raw_a, err_cls=VisualPlanError)
            aobj = check_closed_keys(raw_a, _ATTACH_REQ, _ATTACH_OPT, alabel, err_cls=VisualPlanError)
            aid = aobj["id"]
            if not isinstance(aid, str) or not aid.strip():
                raise VisualPlanError(f"invalid-field-type: {alabel}.id must be non-empty string", code="invalid-field-type")
            if aid in seen_aids:
                raise VisualPlanError(f"invalid-spec-field: duplicate structural_attachments id {aid!r}", code="invalid-spec-field")
            seen_aids.add(aid)
            for skey in ("child", "parent"):
                if not isinstance(aobj[skey], str) or not aobj[skey].strip():
                    raise VisualPlanError(f"invalid-field-type: {alabel}.{skey} must be non-empty string", code="invalid-field-type")
            if aobj["child"] == aobj["parent"]:
                raise VisualPlanError(f"invalid-spec-field: {alabel} child and parent cannot be identical ({aobj['child']!r})", code="invalid-spec-field")
            if aobj.get("relation") is not None and aobj["relation"] not in _ATTACH_RELATIONS:
                raise VisualPlanError(
                    f"invalid-spec-field: {alabel}.relation must be one of {sorted(_ATTACH_RELATIONS)}",
                    code="invalid-spec-field",
                )
            if aobj.get("min_contact_px") is not None:
                if not is_int_strict(aobj["min_contact_px"]) or int(aobj["min_contact_px"]) < 1:
                    raise VisualPlanError(f"invalid-spec-field: {alabel}.min_contact_px must be int >= 1", code="invalid-spec-field")
            if aobj.get("max_gap_px") is not None:
                if not is_int_strict(aobj["max_gap_px"]) or not (0 <= int(aobj["max_gap_px"]) <= 64):
                    raise VisualPlanError(f"invalid-spec-field: {alabel}.max_gap_px must be int in 0..64", code="invalid-spec-field")
            if aobj.get("notes") is not None and not isinstance(aobj["notes"], str):
                raise VisualPlanError(f"invalid-field-type: {alabel}.notes must be string", code="invalid-field-type")

    return copy.deepcopy(obj)


def load_visual_plan(
    path: str | Path,
    *,
    palette: Optional[Sequence[RGB]] = None,
    anatomy_parts: Optional[Sequence[str]] = None,
    workspace_root: Optional[Path | str] = None,
) -> Dict[str, Any]:
    p = Path(path)
    if p.is_dir():
        p = p / "visual_plan.json"
    if not p.is_file():
        raise VisualPlanError(f"visual plan not found: {p}", code="missing-referenced-file")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise VisualPlanError(f"{p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    return validate_visual_plan(
        raw,
        plan_dir=p.parent,
        palette=palette,
        anatomy_parts=anatomy_parts,
        workspace_root=workspace_root,
    )


def save_visual_plan(plan: Dict[str, Any], path: str | Path) -> Path:
    validated = validate_visual_plan(plan)
    p = Path(path)
    if p.is_dir():
        p = p / "visual_plan.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(validated, indent=2) + "\n", encoding="utf-8")
    return p


def active_and_skipped_domains(plan: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """Return (active_domains, skipped_domains) across the 9 visual construction domains."""
    active = ["intent", "shape", "palette_light", "pixel_grammar"]
    skipped: List[str] = []

    if plan["planes"]["mode"] in ("flat", "layered", "parallax"):
        active.append("planes")
    else:
        skipped.append("planes")

    if plan["anatomy"]["mode"] in ("semantic_parts", "rigged"):
        active.append("anatomy")
    else:
        skipped.append("anatomy")

    if plan["form"]["mode"] in ("flat_cel", "volumetric_2d"):
        active.append("form")
    else:
        skipped.append("form")

    if plan["materials"]:
        active.append("materials")
    else:
        skipped.append("materials")

    if plan["motion"]["mode"] in ("static_anim_ready", "animated"):
        active.append("motion")
    else:
        skipped.append("motion")

    order = ["intent", "planes", "anatomy", "shape", "form", "materials", "palette_light", "pixel_grammar", "motion"]
    return [d for d in order if d in active], [d for d in order if d in skipped]


def authoring_stages(workflow: str) -> List[str]:
    """Return ordered authoring stages for each approved Pixelsmith workflow."""
    if workflow == "direct_pixel":
        return [
            "1.visual_contract",
            "2.silhouette_blockin",
            "3.major_color_masses",
            "4.shading_and_materials",
            "5.pixel_clusters_and_details",
            "6.continuous_pixel_grammar_and_master_acceptance",
        ]
    if workflow == "reference_assisted":
        return [
            "1.visual_contract",
            "2.reference_preparation_and_analysis",
            "3.clean_and_palette_quantization",
            "4.semantic_part_segmentation",
            "5.localized_pixel_repair",
            "6.master_acceptance",
        ]
    if workflow == "animation":
        return [
            "1.verify_accepted_master_and_rig_lock",
            "2.motion_contract_and_choreography_plan",
            "3.key_poses_and_silhouette_strip",
            "4.inbetweens_and_secondary_motion",
            "5.four_tier_qa_provenance_and_mcdiff",
            "6.look_round_review_and_acceptance",
        ]
    if workflow == "repair":
        return [
            "1.diagnose_via_trace_and_defect_catalog",
            "2.declare_repair_scope_and_coupled_mask",
            "3.apply_bounded_patch",
            "4.verify_level1_layer_invariants_and_underpaint_reveal",
            "5.verify_level2_downstream_base_dag_rebuild",
            "6.before_after_visual_review",
        ]
    raise VisualPlanError(f"unknown workflow {workflow!r}", code="invalid-spec-field")


def format_visual_plan(plan: Dict[str, Any]) -> str:
    """Compact LLM-readable summary of a 9-domain visual contract."""
    active, skipped = active_and_skipped_domains(plan)
    intent = plan["intent"]
    pl = plan["palette_light"]
    pg = plan["pixel_grammar"]
    cv = f"{intent['canvas'][0]}x{intent['canvas'][1]}" if intent.get("canvas") else "unset"
    light_s = str(pl["light_dir"])
    if isinstance(pl.get("lighting"), dict) and pl["lighting"].get("sources"):
        light_s = f"{light_s}({len(pl['lighting']['sources'])}src)"
    mat_parts = []
    for k, v in plan["materials"].items():
        tok = "".join(v.get("palette_chars") or []) or f"{len(v.get('palette_hex') or [])}hex"
        mat_parts.append(f"{k}({v['surface_class']}:{tok})")
    lines = [
        f"visual_plan ({plan['schema']}): {intent['subject']} [{intent['role']}, {cv}, 1x={intent['viewing_scale']}]",
        f"domains active ({len(active)}/9): {', '.join(active)}" + (f" | skipped: {', '.join(skipped)}" if skipped else ""),
        f"planes={plan['planes']['mode']} anatomy={plan['anatomy']['mode']} form={plan['form']['mode']} motion={plan['motion']['mode']}",
        f"palette={pl['palette_source']} light={light_s} outline={pl['outline_mode']} dither={pg['dither_policy']}",
        f"materials ({len(plan['materials'])}): " + (", ".join(mat_parts) if mat_parts else "none"),
        f"silhouette: {plan['shape']['silhouette_goal']}",
    ]
    if plan.get("detail_hierarchy"):
        dh_summary = ", ".join(f"{d['id']}({d['scale']}:{d['motion_role']})" for d in plan["detail_hierarchy"])
        lines.append(f"details ({len(plan['detail_hierarchy'])}): {dh_summary}")
    if plan.get("semantic_components"):
        sc_summary = ", ".join(f"{c['id']}({c['category']})" for c in plan["semantic_components"][:6])
        if len(plan["semantic_components"]) > 6:
            sc_summary += f" +{len(plan['semantic_components']) - 6}"
        lines.append(f"components ({len(plan['semantic_components'])}): {sc_summary}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Master Acceptance Gate (`pixelsmith-master-acceptance/1`)
# ---------------------------------------------------------------------------


def write_master_acceptance(
    master_path: str | Path,
    out_path: str | Path,
    *,
    reviewer: str,
    date: str,
    rating: int,
    verdict: str,
    reviewed_scales: Sequence[str] = ("1x", "8x"),
    notes: str = "",
    visual_plan_path: Optional[str | Path] = None,
) -> Path:
    mp = Path(master_path)
    if not mp.is_file():
        raise VisualPlanError(f"master not found: {mp}", code="missing-referenced-file")
    if not is_int_strict(rating) or not (1 <= rating <= 5):
        raise VisualPlanError("rating must be an integer 1..5", code="invalid-field-type")
    if verdict not in ("accepted", "rejected"):
        raise VisualPlanError("verdict must be 'accepted' or 'rejected'", code="invalid-spec-field")
    if not reviewer.strip():
        raise VisualPlanError("reviewer must be non-empty", code="invalid-field-type")

    payload: Dict[str, Any] = {
        "schema": MASTER_ACCEPTANCE_SCHEMA,
        "master_path": mp.name,
        "master_sha256": canonical_sha256(mp),
        "reviewer": reviewer.strip(),
        "date": date,
        "rating": int(rating),
        "verdict": verdict,
        "reviewed_scales": list(reviewed_scales),
        "notes": notes,
    }
    if visual_plan_path is not None:
        vp = Path(visual_plan_path)
        if not vp.is_file():
            raise VisualPlanError(f"visual plan not found: {vp}", code="missing-referenced-file")
        payload["visual_plan_path"] = vp.name
        payload["visual_plan_sha256"] = canonical_sha256(vp)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out


def verify_master_acceptance(
    master_path: str | Path,
    acceptance_path: Optional[str | Path] = None,
    *,
    visual_plan_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Verify hash-bound master acceptance; returns PASS, FAIL, or INDETERMINATE."""
    mp = Path(master_path)
    if not mp.is_file():
        raise VisualPlanError(f"master not found: {mp}", code="missing-referenced-file")
    acc_p = Path(acceptance_path) if acceptance_path else (mp.parent / "master_acceptance.json")
    if not acc_p.is_file():
        return {
            "state": "INDETERMINATE",
            "code": "missing-master-acceptance",
            "message": f"no master acceptance record at {acc_p}; human review required before animation/export.",
            "master_sha256": canonical_sha256(mp),
        }
    try:
        raw = json.loads(acc_p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise VisualPlanError(f"{acc_p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    obj = check_closed_keys(raw, _ACCEPT_REQ, _ACCEPT_OPT, "master_acceptance.json", err_cls=VisualPlanError)
    if obj["schema"] != MASTER_ACCEPTANCE_SCHEMA:
        raise VisualPlanError(f"invalid master_acceptance schema {obj['schema']!r}", code="invalid-spec-field")

    actual_master = canonical_sha256(mp)
    if actual_master != obj["master_sha256"]:
        return {
            "state": "FAIL",
            "code": "master-hash-mismatch",
            "message": f"master sprite changed since acceptance (expected {obj['master_sha256'][:12]}, got {actual_master[:12]}).",
            "master_sha256": actual_master,
            "expected_sha256": obj["master_sha256"],
        }

    if obj.get("visual_plan_sha256") is not None:
        vp = Path(visual_plan_path) if visual_plan_path else (mp.parent / str(obj.get("visual_plan_path", "visual_plan.json")))
        if not vp.is_file():
            return {
                "state": "FAIL",
                "code": "missing-accepted-visual-plan",
                "message": f"accepted visual plan missing at {vp}",
            }
        actual_vp = canonical_sha256(vp)
        if actual_vp != obj["visual_plan_sha256"]:
            return {
                "state": "FAIL",
                "code": "visual-plan-hash-mismatch",
                "message": "visual_plan.json changed since master acceptance.",
            }

    if obj["verdict"] != "accepted":
        return {
            "state": "FAIL",
            "code": "master-rejected",
            "message": f"master acceptance verdict is {obj['verdict']!r} (reviewer={obj['reviewer']}, rating={obj['rating']}/5).",
            "master_sha256": actual_master,
        }

    return {
        "state": "PASS",
        "code": "master-accepted",
        "message": f"master accepted by {obj['reviewer']} on {obj['date']} (rating {obj['rating']}/5).",
        "master_sha256": actual_master,
        "rating": obj["rating"],
        "reviewer": obj["reviewer"],
    }
