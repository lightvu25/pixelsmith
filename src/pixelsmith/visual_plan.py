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
    load_anatomy,
    validate_rel_posix_syntax,
)
from .brief import effective as effective_brief
from .brief import load_brief
from .grid import Grid, load_grid
from .masks import validate_mask_spec_structure
from .palette import CHARSET, RGB, load_palette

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
_PLAN_TOP_OPT = {"source_ref_analysis", "detail_hierarchy", "notes"}

_PLANE_MODES = {"flat", "layered", "parallax", "not_applicable"}
_ANATOMY_MODES = {"none", "semantic_parts", "rigged", "not_applicable"}
_FORM_MODES = {"flat_cel", "volumetric_2d", "not_applicable"}
_SURFACE_CLASSES = {
    "matte", "metal", "foliage", "bark", "cloth", "skin",
    "leather", "glass", "stone", "emissive", "vfx", "liquid", "wood", "bone",
}
_LIGHT_DIRS = {
    "top-left", "top-right", "top", "front", "side-left", "side-right", "bottom", "ambient", "none",
}
_OUTLINE_MODES = {"selective", "single_color", "lineless"}
_DITHER_POLICIES = {"none", "selective", "ordered"}
_MOTION_MODES = {"none", "static_anim_ready", "animated", "not_applicable"}

_INTENT_REQ = {"subject", "role", "viewing_scale"}
_INTENT_OPT = {"brief_ref", "style_ref", "canvas", "hard_constraints", "acceptance_criteria"}
_PLANES_REQ = {"mode"}
_PLANES_OPT = {"layers_ref", "depth_order", "notes", "reason"}
_ANAT_REQ = {"mode"}
_ANAT_OPT = {"anatomy_ref", "parts_summary", "attachment_notes", "reason"}
_SHAPE_REQ = {"silhouette_goal"}
_SHAPE_OPT = {"proportion_notes", "negative_space_cues", "key_readability_features"}
_FORM_REQ = {"mode"}
_FORM_OPT = {"primary_masses", "plane_breaks", "notes", "reason"}
_MAT_REQ = {"palette_chars", "surface_class"}
_MAT_OPT = {"assigned_parts", "notes"}
_PAL_LIGHT_REQ = {"palette_source", "light_dir", "outline_mode"}
_PAL_LIGHT_OPT = {"value_hierarchy", "hue_shift_notes"}
_GRAMMAR_REQ = {"cluster_strategy", "dither_policy"}
_GRAMMAR_OPT = {"intentional_1px", "contour_rules", "max_lone_px_ratio", "minimal_style"}
_MOTION_REQ = {"mode"}
_MOTION_OPT = {"action_intent", "choreography_ref", "anticipated_clearance_parts", "notes", "reason"}
_INTENTIONAL_1PX_REQ = {"coords"}
_INTENTIONAL_1PX_OPT = {"label", "part", "reason"}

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
) -> Dict[str, Any]:
    """Derive a starter 9-domain visual_plan.json from brief.json / style.json."""
    style: dict = {}
    if style_path and Path(style_path).exists():
        sp = Path(style_path)
        if sp.is_dir():
            sp = sp / "style.json"
        if sp.exists():
            style = json.loads(sp.read_text(encoding="utf-8"))

    subject = "game sprite"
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
        if b["general"].get("size"):
            canvas = list(b["general"]["size"])
        if b["general"].get("palette"):
            palette_src = str(b["general"]["palette"])
        if b["guidance"].get("outline") in _OUTLINE_MODES:
            outline = str(b["guidance"]["outline"])
        if b["animation"].get("type"):
            motion_mode = "static_anim_ready" if profile == "quick" else "animated"
        brief_rel = Path(brief_path).name

    plane_mode = "layered" if layers_ref else ("not_applicable" if profile == "quick" else "flat")
    anat_mode = "rigged" if anatomy_ref else ("not_applicable" if profile == "quick" else "none")
    form_mode = "not_applicable" if profile == "quick" else "flat_cel"

    return new_visual_plan(
        subject=subject,
        canvas=canvas,
        palette_source=palette_src,
        light_dir=light_dir,
        outline_mode=outline,
        plane_mode=plane_mode,
        anatomy_mode=anat_mode,
        form_mode=form_mode,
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

    # 2. Planes
    planes = check_closed_keys(obj["planes"], _PLANES_REQ, _PLANES_OPT, "visual_plan.planes", err_cls=VisualPlanError)
    if planes["mode"] not in _PLANE_MODES:
        raise VisualPlanError(f"invalid-spec-field: planes.mode must be one of {sorted(_PLANE_MODES)}", code="invalid-spec-field")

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
    for mat_id, mat_raw in mats.items():
        if not isinstance(mat_id, str) or not mat_id.strip():
            raise VisualPlanError("invalid-field-type: material id must be non-empty string", code="invalid-field-type")
        mobj = check_closed_keys(mat_raw, _MAT_REQ, _MAT_OPT, f"visual_plan.materials.{mat_id}", err_cls=VisualPlanError)
        if mobj["surface_class"] not in _SURFACE_CLASSES:
            raise VisualPlanError(
                f"invalid-spec-field: materials.{mat_id}.surface_class {mobj['surface_class']!r} not in {sorted(_SURFACE_CLASSES)}",
                code="invalid-spec-field",
            )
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

    # 8. Pixel Grammar
    pg = check_closed_keys(obj["pixel_grammar"], _GRAMMAR_REQ, _GRAMMAR_OPT, "visual_plan.pixel_grammar", err_cls=VisualPlanError)
    if pg["dither_policy"] not in _DITHER_POLICIES:
        raise VisualPlanError(f"invalid-spec-field: pixel_grammar.dither_policy must be one of {sorted(_DITHER_POLICIES)}", code="invalid-spec-field")
    if "minimal_style" in pg and pg["minimal_style"] is not None:
        if not isinstance(pg["minimal_style"], bool):
            raise VisualPlanError("invalid-field-type: pixel_grammar.minimal_style must be bool", code="invalid-field-type")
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

    # 9. Motion
    mot = check_closed_keys(obj["motion"], _MOTION_REQ, _MOTION_OPT, "visual_plan.motion", err_cls=VisualPlanError)
    if mot["mode"] not in _MOTION_MODES:
        raise VisualPlanError(f"invalid-spec-field: motion.mode must be one of {sorted(_MOTION_MODES)}", code="invalid-spec-field")

    # 10. Optional adaptive multi-scale detail_hierarchy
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
    lines = [
        f"visual_plan ({plan['schema']}): {intent['subject']} [{intent['role']}, {cv}, 1x={intent['viewing_scale']}]",
        f"domains active ({len(active)}/9): {', '.join(active)}" + (f" | skipped: {', '.join(skipped)}" if skipped else ""),
        f"planes={plan['planes']['mode']} anatomy={plan['anatomy']['mode']} form={plan['form']['mode']} motion={plan['motion']['mode']}",
        f"palette={pl['palette_source']} light={pl['light_dir']} outline={pl['outline_mode']} dither={pg['dither_policy']}",
        f"materials ({len(plan['materials'])}): " + (
            ", ".join(f"{k}({v['surface_class']}:{''.join(v['palette_chars'])})" for k, v in plan["materials"].items())
            if plan["materials"] else "none"
        ),
        f"silhouette: {plan['shape']['silhouette_goal']}",
    ]
    if plan.get("detail_hierarchy"):
        dh_summary = ", ".join(f"{d['id']}({d['scale']}:{d['motion_role']})" for d in plan["detail_hierarchy"])
        lines.append(f"details ({len(plan['detail_hierarchy'])}): {dh_summary}")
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
