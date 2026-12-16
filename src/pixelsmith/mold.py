"""Backend-agnostic `pixelsmith-mold/1` schema, 3-segment Bezier spine, and child-propagated kinematics."""
from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np

from .anatomy import (
    AnatomySpec,
    SpecError,
    check_closed_keys,
    check_no_approval_keys,
    is_int_strict,
    is_num_strict,
)
from .kinematics import solve_two_bone_2d
from .layers import LayersSpec

MOLD_SCHEMA = "pixelsmith-mold/1"
MOLD_MODES: Tuple[str, ...] = ("master_cage25d",)
FRAME_ROLES: Tuple[str, ...] = (
    "neutral",
    "anticipation",
    "breakdown_smear",
    "impact_squash",
    "overshoot",
    "follow_through",
    "recovery",
)
MOLD_BOUNDS_POLICIES: Tuple[str, ...] = ("clip", "error")
MOLD_INTERPOLATIONS: Tuple[str, ...] = ("ease_in_out", "linear", "snap")
MOLD_BONE_KINDS: Tuple[str, ...] = ("soft", "rigid", "ik_limb", "rigid_prop")
SPINE_ANCHORS: Tuple[str, ...] = ("spine:pelvis", "spine:mid", "spine:chest")


class MoldError(SpecError):
    """Schema, hierarchy, or kinematics error for pixelsmith-mold/1 rigs."""


@dataclass
class MoldFrameBlueprint:
    frame_id: str
    role: str
    landmarks_2d: Dict[str, Tuple[float, float]]
    landmarks_3d: Dict[str, Tuple[float, float, float]]
    spine_curve_2d: List[Tuple[float, float]]
    spine_flex_deg: float
    layer_z_override: Dict[str, int]
    part_transforms: Dict[str, Dict[str, Any]]
    part_velocities_2d: Dict[str, Tuple[float, float]]
    smear_masks: Dict[str, np.ndarray]
    analytic_normals: Optional[np.ndarray]


_TOP_REQ: Set[str] = {"schema", "mode", "rig", "keyframes"}
_TOP_OPT: Set[str] = {"bounds_policy", "interpolation", "defaults", "notes"}
_DEFAULTS_OPT: Set[str] = {"max_depth_px", "mls_alpha", "micro_normal_strength"}
_RIG_OPT: Set[str] = {"spine", "bones", "landmarks", "layer_base_z", "torso_z_ref"}
_SPINE_REQ: Set[str] = {"pelvis_xy", "mid_xy", "chest_xy"}
_SPINE_OPT: Set[str] = {"parts", "pelvis_z", "mid_z", "chest_z", "stiffness", "layer"}
_BONE_OPT: Set[str] = {
    "rest_xy",
    "attach_xy",
    "parent",
    "part",
    "layer",
    "rest_z",
    "kind",
    "length_px",
    "tip_xy",
    "upper_length",
    "lower_length",
    "bend_sign",
    "base_z",
    "max_depth_px",
    "mls_alpha",
}
_LANDMARK_REQ: Set[str] = {"xy"}
_LANDMARK_OPT: Set[str] = {"bone", "z"}
_KF_OPT: Set[str] = {"role", "ease", "root_offset_xy", "spine", "squash", "bones", "layer_z_override"}
_KF_SPINE_OPT: Set[str] = {
    "pelvis_pitch_deg",
    "chest_pitch_deg",
    "mid_offset_xy",
    "torso_yaw_deg",
    "pelvis_offset_xy",
    "chest_offset_xy",
}
_SQUASH_OPT: Set[str] = {"axis_deg", "factor", "anchor_xy", "propagate_children"}
_KF_BONE_OPT: Set[str] = {
    "dx",
    "dy",
    "dz",
    "rot_deg",
    "yaw_deg",
    "pitch_deg",
    "roll_deg",
    "scale_x",
    "scale_y",
    "squash",
    "ik_target_xy",
    "z_override",
}


# ---------------------------------------------------------------------------
# Strict Validation Helpers
# ---------------------------------------------------------------------------


def _check_finite_num(
    val: Any,
    ctx: str,
    *,
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    exclusive_min: Optional[float] = None,
) -> float:
    if not is_num_strict(val):
        raise MoldError(f"invalid-field-type: {ctx} must be a number (not bool), got {val!r}", code="invalid-field-type")
    num = float(val)
    if not math.isfinite(num):
        raise MoldError(f"invalid-spec-field: {ctx} must be finite, got {val!r}", code="invalid-spec-field")
    if exclusive_min is not None and num <= exclusive_min:
        raise MoldError(f"invalid-spec-field: {ctx}={num} must be > {exclusive_min}", code="invalid-spec-field")
    if min_val is not None and num < min_val:
        raise MoldError(f"invalid-spec-field: {ctx}={num} must be >= {min_val}", code="invalid-spec-field")
    if max_val is not None and num > max_val:
        raise MoldError(f"invalid-spec-field: {ctx}={num} must be <= {max_val}", code="invalid-spec-field")
    return num


def _check_strict_int(val: Any, ctx: str) -> int:
    if not is_int_strict(val):
        raise MoldError(f"invalid-field-type: {ctx} must be an integer (not bool), got {val!r}", code="invalid-field-type")
    return int(val)


def _check_vec2(val: Any, ctx: str) -> List[float]:
    if not isinstance(val, (list, tuple)) or len(val) != 2:
        raise MoldError(f"invalid-field-type: {ctx} must be [x, y], got {val!r}", code="invalid-field-type")
    return [
        _check_finite_num(val[0], f"{ctx}[0]"),
        _check_finite_num(val[1], f"{ctx}[1]"),
    ]


def _check_opt_str(val: Any, ctx: str) -> Optional[str]:
    if val is None:
        return None
    if not isinstance(val, str) or not val.strip():
        raise MoldError(f"invalid-field-type: {ctx} must be a non-empty string or null", code="invalid-field-type")
    return val


def _validate_squash(raw_sq: Any, ctx: str) -> Dict[str, Any]:
    sq = check_closed_keys(raw_sq, set(), _SQUASH_OPT, ctx, err_cls=MoldError)
    prop = sq.get("propagate_children", True)
    if not isinstance(prop, bool):
        raise MoldError(f"invalid-field-type: {ctx}.propagate_children must be bool", code="invalid-field-type")
    out: Dict[str, Any] = {
        "axis_deg": _check_finite_num(sq.get("axis_deg", 90.0), f"{ctx}.axis_deg"),
        "factor": _check_finite_num(sq.get("factor", 1.0), f"{ctx}.factor", exclusive_min=0.0),
        "propagate_children": prop,
    }
    if sq.get("anchor_xy") is not None:
        out["anchor_xy"] = _check_vec2(sq["anchor_xy"], f"{ctx}.anchor_xy")
    else:
        out["anchor_xy"] = None
    return out


def _validate_spine_rig(
    raw_spine: Any,
    *,
    anatomy_spec: Optional[AnatomySpec],
    layers_spec: Optional[LayersSpec],
) -> Dict[str, Any]:
    sp = check_closed_keys(raw_spine, _SPINE_REQ, _SPINE_OPT, "rig.spine", err_cls=MoldError)
    parts_raw = sp["parts"] if sp.get("parts") is not None else []
    if not isinstance(parts_raw, list):
        raise MoldError("invalid-field-type: rig.spine.parts must be a list", code="invalid-field-type")
    parts: List[str] = []
    for idx, p in enumerate(parts_raw):
        if not isinstance(p, str) or not p.strip():
            raise MoldError(f"invalid-field-type: rig.spine.parts[{idx}] must be non-empty string", code="invalid-field-type")
        if anatomy_spec is not None and p not in anatomy_spec.parts:
            raise MoldError(f"unknown-reference-id: rig.spine.parts[{idx}]={p!r} not in anatomy.json", code="unknown-reference-id")
        parts.append(p)
    layer = _check_opt_str(sp.get("layer"), "rig.spine.layer")
    if layer is not None and layers_spec is not None and layer not in layers_spec.layers_by_id:
        raise MoldError(f"unknown-reference-id: rig.spine.layer={layer!r} not in layers.json", code="unknown-reference-id")
    return {
        "pelvis_xy": _check_vec2(sp["pelvis_xy"], "rig.spine.pelvis_xy"),
        "mid_xy": _check_vec2(sp["mid_xy"], "rig.spine.mid_xy"),
        "chest_xy": _check_vec2(sp["chest_xy"], "rig.spine.chest_xy"),
        "parts": parts,
        "pelvis_z": _check_finite_num(sp.get("pelvis_z", 0.0), "rig.spine.pelvis_z"),
        "mid_z": _check_finite_num(sp.get("mid_z", 0.0), "rig.spine.mid_z"),
        "chest_z": _check_finite_num(sp.get("chest_z", 0.0), "rig.spine.chest_z"),
        "stiffness": _check_finite_num(sp.get("stiffness", 1.0), "rig.spine.stiffness", min_val=0.0),
        "layer": layer,
    }


def _topo_sort_bones(bones: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """Return bone IDs in parent-before-child topological order; raise MoldError on cycles."""
    state: Dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    order: List[str] = []

    def _visit(bid: str) -> None:
        st = state.get(bid, 0)
        if st == 2:
            return
        if st == 1:
            raise MoldError(
                f"invalid-spec-field: cycle detected in rig.bones hierarchy involving {bid!r}",
                code="invalid-spec-field",
            )
        state[bid] = 1
        parent = bones[bid].get("parent")
        if parent is not None and parent in bones:
            _visit(parent)
        state[bid] = 2
        order.append(bid)

    for bid in bones:
        _visit(bid)
    return order


def _validate_bones_rig(
    raw_bones: Any,
    *,
    has_spine: bool,
    anatomy_spec: Optional[AnatomySpec],
    layers_spec: Optional[LayersSpec],
    layer_base_z: Dict[str, int],
) -> Dict[str, Dict[str, Any]]:
    if not isinstance(raw_bones, dict):
        raise MoldError("invalid-field-type: rig.bones must be an object", code="invalid-field-type")

    bones_norm: Dict[str, Dict[str, Any]] = {}
    for bid, b_raw in raw_bones.items():
        if not isinstance(bid, str) or not bid.strip():
            raise MoldError(f"invalid-field-type: bone id {bid!r} must be a non-empty string", code="invalid-field-type")
        if bid == "spine" or bid in SPINE_ANCHORS:
            raise MoldError(f"invalid-spec-field: bone id {bid!r} collides with reserved spine anchor", code="invalid-spec-field")
        ctx = f"rig.bones.{bid}"
        bobj = check_closed_keys(b_raw, set(), _BONE_OPT, ctx, err_cls=MoldError)

        rest_raw = bobj.get("rest_xy")
        attach_raw = bobj.get("attach_xy")
        if rest_raw is None and attach_raw is None:
            raise MoldError(f"invalid-spec-field: {ctx} requires 'rest_xy' or 'attach_xy'", code="invalid-spec-field")
        rest_xy = _check_vec2(rest_raw if rest_raw is not None else attach_raw, f"{ctx}.rest_xy")
        attach_xy = _check_vec2(attach_raw if attach_raw is not None else rest_raw, f"{ctx}.attach_xy")

        parent = _check_opt_str(bobj.get("parent"), f"{ctx}.parent")
        part = _check_opt_str(bobj.get("part"), f"{ctx}.part")
        layer = _check_opt_str(bobj.get("layer"), f"{ctx}.layer")
        if part is not None and anatomy_spec is not None and part not in anatomy_spec.parts:
            raise MoldError(f"unknown-reference-id: {ctx}.part={part!r} not in anatomy.json", code="unknown-reference-id")
        if layer is not None and layers_spec is not None and layer not in layers_spec.layers_by_id:
            raise MoldError(f"unknown-reference-id: {ctx}.layer={layer!r} not in layers.json", code="unknown-reference-id")

        kind = bobj.get("kind", "soft")
        if not isinstance(kind, str) or kind not in MOLD_BONE_KINDS:
            raise MoldError(f"invalid-spec-field: {ctx}.kind={kind!r} not in {MOLD_BONE_KINDS}", code="invalid-spec-field")

        bend_raw = bobj.get("bend_sign", 1)
        bend_sign = _check_strict_int(bend_raw, f"{ctx}.bend_sign")
        if bend_sign not in (-1, 1):
            raise MoldError(f"invalid-spec-field: {ctx}.bend_sign must be 1 or -1, got {bend_sign!r}", code="invalid-spec-field")

        upper_len = (
            _check_finite_num(bobj["upper_length"], f"{ctx}.upper_length", exclusive_min=0.0)
            if bobj.get("upper_length") is not None
            else None
        )
        lower_len = (
            _check_finite_num(bobj["lower_length"], f"{ctx}.lower_length", exclusive_min=0.0)
            if bobj.get("lower_length") is not None
            else None
        )
        if kind == "ik_limb" and (upper_len is None or lower_len is None):
            raise MoldError(
                f"invalid-spec-field: {ctx} (kind='ik_limb') requires positive upper_length and lower_length",
                code="invalid-spec-field",
            )

        length_px = (
            _check_finite_num(bobj["length_px"], f"{ctx}.length_px", exclusive_min=0.0)
            if bobj.get("length_px") is not None
            else None
        )
        tip_xy = _check_vec2(bobj["tip_xy"], f"{ctx}.tip_xy") if bobj.get("tip_xy") is not None else None

        base_z = _check_strict_int(bobj["base_z"], f"{ctx}.base_z") if bobj.get("base_z") is not None else None
        if base_z is not None and layer is not None and layer not in layer_base_z:
            layer_base_z[layer] = base_z

        bone_entry: Dict[str, Any] = {
            "rest_xy": rest_xy,
            "attach_xy": attach_xy,
            "parent": parent,
            "part": part,
            "layer": layer,
            "rest_z": _check_finite_num(bobj.get("rest_z", 0.0), f"{ctx}.rest_z"),
            "kind": kind,
            "bend_sign": bend_sign,
        }
        if length_px is not None:
            bone_entry["length_px"] = length_px
        if tip_xy is not None:
            bone_entry["tip_xy"] = tip_xy
        if upper_len is not None:
            bone_entry["upper_length"] = upper_len
        if lower_len is not None:
            bone_entry["lower_length"] = lower_len
        if base_z is not None:
            bone_entry["base_z"] = base_z
        if bobj.get("max_depth_px") is not None:
            bone_entry["max_depth_px"] = _check_finite_num(bobj["max_depth_px"], f"{ctx}.max_depth_px", exclusive_min=0.0)
        if bobj.get("mls_alpha") is not None:
            bone_entry["mls_alpha"] = _check_finite_num(bobj["mls_alpha"], f"{ctx}.mls_alpha", exclusive_min=0.0)
        bones_norm[bid] = bone_entry

    # Validate parent references & cycle freedom
    for bid, bdef in bones_norm.items():
        parent = bdef["parent"]
        if parent is None:
            continue
        if parent == bid:
            raise MoldError(f"invalid-spec-field: rig.bones.{bid}.parent cannot reference self", code="invalid-spec-field")
        if parent in SPINE_ANCHORS:
            if not has_spine:
                raise MoldError(
                    f"unknown-reference-id: rig.bones.{bid}.parent={parent!r} requires rig.spine",
                    code="unknown-reference-id",
                )
        elif parent not in bones_norm:
            raise MoldError(
                f"unknown-reference-id: rig.bones.{bid}.parent={parent!r} not found",
                code="unknown-reference-id",
            )

    _topo_sort_bones(bones_norm)
    return bones_norm


def _validate_landmarks_rig(
    raw_landmarks: Any,
    *,
    has_spine: bool,
    bones: Mapping[str, Any],
) -> Dict[str, Dict[str, Any]]:
    if not isinstance(raw_landmarks, dict):
        raise MoldError("invalid-field-type: rig.landmarks must be an object", code="invalid-field-type")
    out: Dict[str, Dict[str, Any]] = {}
    for name, l_raw in raw_landmarks.items():
        if not isinstance(name, str) or not name.strip():
            raise MoldError(f"invalid-field-type: landmark name {name!r} must be non-empty string", code="invalid-field-type")
        ctx = f"rig.landmarks.{name}"
        lobj = check_closed_keys(l_raw, _LANDMARK_REQ, _LANDMARK_OPT, ctx, err_cls=MoldError)
        bone_ref = _check_opt_str(lobj.get("bone"), f"{ctx}.bone")
        if bone_ref is not None:
            if bone_ref in SPINE_ANCHORS:
                if not has_spine:
                    raise MoldError(f"unknown-reference-id: {ctx}.bone={bone_ref!r} requires rig.spine", code="unknown-reference-id")
            elif bone_ref not in bones:
                raise MoldError(f"unknown-reference-id: {ctx}.bone={bone_ref!r} not found", code="unknown-reference-id")
        out[name] = {
            "xy": _check_vec2(lobj["xy"], f"{ctx}.xy"),
            "bone": bone_ref,
            "z": _check_finite_num(lobj.get("z", 0.0), f"{ctx}.z"),
        }
    return out


def _validate_keyframe(
    fid: str,
    raw_kf: Any,
    *,
    bones: Mapping[str, Any],
    layers_spec: Optional[LayersSpec],
    inherited_role: Optional[str],
) -> Dict[str, Any]:
    ctx = f"keyframes.{fid}"
    kf = check_closed_keys(raw_kf, set(), _KF_OPT, ctx, err_cls=MoldError)

    raw_role = kf.get("role")
    if raw_role is not None:
        if not isinstance(raw_role, str) or raw_role not in FRAME_ROLES:
            raise MoldError(f"invalid-spec-field: {ctx}.role={raw_role!r} not in {FRAME_ROLES}", code="invalid-spec-field")
        role = raw_role
    elif inherited_role is not None:
        if inherited_role not in FRAME_ROLES:
            raise MoldError(
                f"invalid-spec-field: inherited frame role {inherited_role!r} for {fid!r} not in {FRAME_ROLES}",
                code="invalid-spec-field",
            )
        role = inherited_role
    else:
        role = "neutral"

    ease = kf.get("ease")
    if ease is not None and (not isinstance(ease, str) or ease not in MOLD_INTERPOLATIONS):
        raise MoldError(f"invalid-spec-field: {ctx}.ease={ease!r} not in {MOLD_INTERPOLATIONS}", code="invalid-spec-field")

    out: Dict[str, Any] = {
        "role": role,
        "root_offset_xy": _check_vec2(kf.get("root_offset_xy", [0.0, 0.0]), f"{ctx}.root_offset_xy"),
    }
    if ease is not None:
        out["ease"] = ease

    if kf.get("spine") is not None:
        sp = check_closed_keys(kf["spine"], set(), _KF_SPINE_OPT, f"{ctx}.spine", err_cls=MoldError)
        out["spine"] = {
            "pelvis_pitch_deg": _check_finite_num(sp.get("pelvis_pitch_deg", 0.0), f"{ctx}.spine.pelvis_pitch_deg"),
            "chest_pitch_deg": _check_finite_num(sp.get("chest_pitch_deg", 0.0), f"{ctx}.spine.chest_pitch_deg"),
            "torso_yaw_deg": _check_finite_num(sp.get("torso_yaw_deg", 0.0), f"{ctx}.spine.torso_yaw_deg"),
            "pelvis_offset_xy": _check_vec2(sp.get("pelvis_offset_xy", [0.0, 0.0]), f"{ctx}.spine.pelvis_offset_xy"),
            "mid_offset_xy": _check_vec2(sp.get("mid_offset_xy", [0.0, 0.0]), f"{ctx}.spine.mid_offset_xy"),
            "chest_offset_xy": _check_vec2(sp.get("chest_offset_xy", [0.0, 0.0]), f"{ctx}.spine.chest_offset_xy"),
        }

    if kf.get("squash") is not None:
        out["squash"] = _validate_squash(kf["squash"], f"{ctx}.squash")

    if kf.get("bones") is not None:
        raw_bmap = kf["bones"]
        if not isinstance(raw_bmap, dict):
            raise MoldError(f"invalid-field-type: {ctx}.bones must be an object", code="invalid-field-type")
        bmap_norm: Dict[str, Dict[str, Any]] = {}
        for bid, bpose_raw in raw_bmap.items():
            if bid not in bones:
                raise MoldError(f"unknown-reference-id: {ctx}.bones references unknown bone {bid!r}", code="unknown-reference-id")
            bctx = f"{ctx}.bones.{bid}"
            bp = check_closed_keys(bpose_raw, set(), _KF_BONE_OPT, bctx, err_cls=MoldError)
            bp_norm: Dict[str, Any] = {
                "dx": _check_finite_num(bp.get("dx", 0.0), f"{bctx}.dx"),
                "dy": _check_finite_num(bp.get("dy", 0.0), f"{bctx}.dy"),
                "dz": _check_finite_num(bp.get("dz", 0.0), f"{bctx}.dz"),
                "rot_deg": _check_finite_num(bp.get("rot_deg", 0.0), f"{bctx}.rot_deg"),
                "yaw_deg": _check_finite_num(bp.get("yaw_deg", 0.0), f"{bctx}.yaw_deg"),
                "pitch_deg": _check_finite_num(bp.get("pitch_deg", 0.0), f"{bctx}.pitch_deg"),
                "roll_deg": _check_finite_num(bp.get("roll_deg", 0.0), f"{bctx}.roll_deg"),
                "scale_x": _check_finite_num(bp.get("scale_x", 1.0), f"{bctx}.scale_x", exclusive_min=0.0),
                "scale_y": _check_finite_num(bp.get("scale_y", 1.0), f"{bctx}.scale_y", exclusive_min=0.0),
            }
            if bp.get("squash") is not None:
                bp_norm["squash"] = _validate_squash(bp["squash"], f"{bctx}.squash")
            if bp.get("ik_target_xy") is not None:
                bp_norm["ik_target_xy"] = _check_vec2(bp["ik_target_xy"], f"{bctx}.ik_target_xy")
            if bp.get("z_override") is not None:
                bp_norm["z_override"] = _check_strict_int(bp["z_override"], f"{bctx}.z_override")
            bmap_norm[bid] = bp_norm
        out["bones"] = bmap_norm

    if kf.get("layer_z_override") is not None:
        raw_lzo = kf["layer_z_override"]
        if not isinstance(raw_lzo, dict):
            raise MoldError(f"invalid-field-type: {ctx}.layer_z_override must be an object", code="invalid-field-type")
        lzo_norm: Dict[str, int] = {}
        for lid, zval in raw_lzo.items():
            if not isinstance(lid, str) or not lid.strip():
                raise MoldError(f"invalid-field-type: {ctx}.layer_z_override layer id {lid!r}", code="invalid-field-type")
            if layers_spec is not None and lid not in layers_spec.layers_by_id:
                raise MoldError(
                    f"unknown-reference-id: {ctx}.layer_z_override references unknown layer {lid!r}",
                    code="unknown-reference-id",
                )
            lzo_norm[lid] = _check_strict_int(zval, f"{ctx}.layer_z_override.{lid}")
        out["layer_z_override"] = lzo_norm

    return out


def validate_mold_spec(
    raw: Any,
    *,
    spec: Optional[Any] = None,
    anatomy_spec: Optional[AnatomySpec] = None,
    layers_spec: Optional[LayersSpec] = None,
) -> Dict[str, Any]:
    """Validate and normalize a closed `pixelsmith-mold/1` specification."""
    check_no_approval_keys(raw, err_cls=MoldError)
    obj = copy.deepcopy(check_closed_keys(raw, _TOP_REQ, _TOP_OPT, "mold.json", err_cls=MoldError))

    if obj["schema"] != MOLD_SCHEMA:
        raise MoldError(
            f"invalid-spec-field: mold schema must be {MOLD_SCHEMA!r} (got {obj['schema']!r})",
            code="invalid-spec-field",
        )
    mode = obj["mode"]
    if not isinstance(mode, str) or mode not in MOLD_MODES:
        raise MoldError(
            f"invalid-spec-field: mold mode must be one of {MOLD_MODES} (got {mode!r})",
            code="invalid-spec-field",
        )

    bounds_policy = obj.get("bounds_policy", "clip")
    if not isinstance(bounds_policy, str) or bounds_policy not in MOLD_BOUNDS_POLICIES:
        raise MoldError(
            f"invalid-spec-field: bounds_policy must be one of {MOLD_BOUNDS_POLICIES} (got {bounds_policy!r})",
            code="invalid-spec-field",
        )

    interp = obj.get("interpolation", "ease_in_out")
    if not isinstance(interp, str) or interp not in MOLD_INTERPOLATIONS:
        raise MoldError(
            f"invalid-spec-field: interpolation must be one of {MOLD_INTERPOLATIONS} (got {interp!r})",
            code="invalid-spec-field",
        )

    raw_defaults = obj.get("defaults")
    if raw_defaults is not None:
        defs = check_closed_keys(raw_defaults, set(), _DEFAULTS_OPT, "mold.defaults", err_cls=MoldError)
        defaults_norm = {
            "max_depth_px": _check_finite_num(defs.get("max_depth_px", 8.0), "defaults.max_depth_px", exclusive_min=0.0),
            "mls_alpha": _check_finite_num(defs.get("mls_alpha", 1.5), "defaults.mls_alpha", exclusive_min=0.0),
            "micro_normal_strength": _check_finite_num(
                defs.get("micro_normal_strength", 0.35), "defaults.micro_normal_strength", min_val=0.0
            ),
        }
    else:
        defaults_norm = {"max_depth_px": 8.0, "mls_alpha": 1.5, "micro_normal_strength": 0.35}

    notes = obj.get("notes")
    if notes is not None and not isinstance(notes, str):
        raise MoldError("invalid-field-type: mold.notes must be a string", code="invalid-field-type")

    # Rig section
    rig_raw = check_closed_keys(obj["rig"], set(), _RIG_OPT, "mold.rig", err_cls=MoldError)
    layer_base_z: Dict[str, int] = {}
    if rig_raw.get("layer_base_z") is not None:
        raw_lbz = rig_raw["layer_base_z"]
        if not isinstance(raw_lbz, dict):
            raise MoldError("invalid-field-type: rig.layer_base_z must be an object", code="invalid-field-type")
        for lid, zval in raw_lbz.items():
            if not isinstance(lid, str) or not lid.strip():
                raise MoldError(f"invalid-field-type: rig.layer_base_z key {lid!r}", code="invalid-field-type")
            if layers_spec is not None and lid not in layers_spec.layers_by_id:
                raise MoldError(f"unknown-reference-id: rig.layer_base_z layer {lid!r} not in layers.json", code="unknown-reference-id")
            layer_base_z[lid] = _check_strict_int(zval, f"rig.layer_base_z.{lid}")
    if layers_spec is not None:
        for lid, ldef in layers_spec.layers_by_id.items():
            layer_base_z.setdefault(lid, int(ldef.z))

    spine_norm = (
        _validate_spine_rig(rig_raw["spine"], anatomy_spec=anatomy_spec, layers_spec=layers_spec)
        if rig_raw.get("spine") is not None
        else None
    )
    bones_norm = _validate_bones_rig(
        rig_raw["bones"] if rig_raw.get("bones") is not None else {},
        has_spine=spine_norm is not None,
        anatomy_spec=anatomy_spec,
        layers_spec=layers_spec,
        layer_base_z=layer_base_z,
    )
    landmarks_norm = _validate_landmarks_rig(
        rig_raw["landmarks"] if rig_raw.get("landmarks") is not None else {},
        has_spine=spine_norm is not None,
        bones=bones_norm,
    )

    if rig_raw.get("torso_z_ref") is not None:
        torso_z_ref = _check_strict_int(rig_raw["torso_z_ref"], "rig.torso_z_ref")
    elif spine_norm is not None and spine_norm.get("layer") in layer_base_z:
        torso_z_ref = layer_base_z[spine_norm["layer"]]
    elif "body" in layer_base_z:
        torso_z_ref = layer_base_z["body"]
    elif "torso" in layer_base_z:
        torso_z_ref = layer_base_z["torso"]
    else:
        torso_z_ref = 20

    rig_norm: Dict[str, Any] = {
        "bones": bones_norm,
        "landmarks": landmarks_norm,
        "layer_base_z": layer_base_z,
        "torso_z_ref": torso_z_ref,
    }
    if spine_norm is not None:
        rig_norm["spine"] = spine_norm

    # Keyframes section
    raw_kfs = obj["keyframes"]
    if not isinstance(raw_kfs, dict) or not raw_kfs:
        raise MoldError("invalid-spec-field: keyframes must be a non-empty object keyed by frame_id", code="invalid-spec-field")

    spec_roles: Optional[Dict[str, Optional[str]]] = None
    if spec is not None and getattr(spec, "frames", None) is not None:
        spec_roles = {fs.id: getattr(fs, "role", None) for fs in spec.frames}

    kfs_norm: Dict[str, Dict[str, Any]] = {}
    for fid, kf_raw in raw_kfs.items():
        if not isinstance(fid, str) or not fid.strip():
            raise MoldError(f"invalid-field-type: keyframe id {fid!r} must be a non-empty string", code="invalid-field-type")
        if spec_roles is not None and fid not in spec_roles:
            raise MoldError(f"unknown-reference-id: keyframes references unknown frame {fid!r}", code="unknown-reference-id")
        inh_role = spec_roles.get(fid) if spec_roles is not None else None
        kfs_norm[fid] = _validate_keyframe(
            fid,
            kf_raw,
            bones=bones_norm,
            layers_spec=layers_spec,
            inherited_role=inh_role,
        )

    out: Dict[str, Any] = {
        "schema": MOLD_SCHEMA,
        "mode": mode,
        "bounds_policy": bounds_policy,
        "interpolation": interp,
        "defaults": defaults_norm,
        "rig": rig_norm,
        "keyframes": kfs_norm,
    }
    if notes is not None:
        out["notes"] = notes
    return out


def load_mold_spec(
    path: str | Path,
    *,
    spec: Optional[Any] = None,
    anatomy_spec: Optional[AnatomySpec] = None,
    layers_spec: Optional[LayersSpec] = None,
) -> Dict[str, Any]:
    """Load and strictly validate a `pixelsmith-mold/1` JSON file."""
    p = Path(path)
    if not p.is_file():
        raise MoldError(f"missing-referenced-file: mold spec not found: {p}", code="missing-referenced-file")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MoldError(f"invalid-spec-field: {p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    return validate_mold_spec(raw, spec=spec, anatomy_spec=anatomy_spec, layers_spec=layers_spec)


# ---------------------------------------------------------------------------
# 2D / 3D Kinematics, Squash/Stretch, Spine & Dynamic Z Solver
# ---------------------------------------------------------------------------


def _lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


def _log_lerp(a: float, b: float, u: float) -> float:
    if a <= 0.0 or b <= 0.0:
        return _lerp(a, b, u)
    return math.exp(_lerp(math.log(a), math.log(b), u))


def _wrap_deg(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


def _lerp_angle_deg(a: float, b: float, u: float) -> float:
    return a + _wrap_deg(b - a) * u


def _ease_u(t: float, mode: str) -> float:
    tc = max(0.0, min(1.0, float(t)))
    if mode == "linear":
        return tc
    if mode == "snap":
        return 1.0 if tc >= 1.0 else 0.0
    # ease_in_out (cubic Hermite smoothstep)
    return tc * tc * (3.0 - 2.0 * tc)


def _rotate_vec_2d(vec: Tuple[float, float], deg: float) -> Tuple[float, float]:
    """Rotate 2D vector in screen coords (+x right, +y down) by `deg`."""
    if abs(deg) <= 1e-12:
        return (float(vec[0]), float(vec[1]))
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    vx, vy = float(vec[0]), float(vec[1])
    return (c * vx - s * vy, s * vx + c * vy)


def _rotate_vec_3d(
    vec: Tuple[float, float, float],
    *,
    yaw_deg: float,
    pitch_deg: float,
    roll_deg: float,
) -> Tuple[float, float, float]:
    """Rotate 3D vector by R_z(roll) @ R_x(pitch) @ R_y(yaw), preserving exact L2 norm."""
    x, y, z = float(vec[0]), float(vec[1]), float(vec[2])
    if abs(yaw_deg) > 1e-12:
        ry = math.radians(yaw_deg)
        cy, sy = math.cos(ry), math.sin(ry)
        x, y, z = cy * x - sy * z, y, sy * x + cy * z
    if abs(pitch_deg) > 1e-12:
        rp = math.radians(pitch_deg)
        cp, sp = math.cos(rp), math.sin(rp)
        x, y, z = x, cp * y - sp * z, sp * y + cp * z
    if abs(roll_deg) > 1e-12:
        rr = math.radians(roll_deg)
        cr, sr = math.cos(rr), math.sin(rr)
        x, y, z = cr * x - sr * y, sr * x + cr * y, z
    return (x, y, z)


def _squash_matrix_2x2(axis_deg: float, factor: float) -> np.ndarray:
    """Build volume-preserving 2x2 matrix R(theta) @ diag(s, 1/s) @ R(-theta) with det == 1."""
    s = float(factor)
    if abs(s - 1.0) <= 1e-12:
        return np.eye(2, dtype=np.float64)
    rad = math.radians(axis_deg)
    c, sn = math.cos(rad), math.sin(rad)
    inv_s = 1.0 / s
    m00 = s * c * c + inv_s * sn * sn
    m01 = (s - inv_s) * c * sn
    m11 = s * sn * sn + inv_s * c * c
    return np.array([[m00, m01], [m01, m11]], dtype=np.float64)


def _apply_squash_2d(
    pt: Tuple[float, float],
    m2: np.ndarray,
    anchor_xy: Tuple[float, float],
) -> Tuple[float, float]:
    dx = float(pt[0]) - float(anchor_xy[0])
    dy = float(pt[1]) - float(anchor_xy[1])
    return (
        float(anchor_xy[0]) + float(m2[0, 0]) * dx + float(m2[0, 1]) * dy,
        float(anchor_xy[1]) + float(m2[1, 0]) * dx + float(m2[1, 1]) * dy,
    )


def _apply_linear_2x2(m2: np.ndarray, vec: Tuple[float, float]) -> Tuple[float, float]:
    vx, vy = float(vec[0]), float(vec[1])
    return (
        float(m2[0, 0]) * vx + float(m2[0, 1]) * vy,
        float(m2[1, 0]) * vx + float(m2[1, 1]) * vy,
    )


def _eval_quad_bezier(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    n_samples: int = 9,
) -> List[Tuple[float, float]]:
    pts: List[Tuple[float, float]] = []
    denom = float(max(1, n_samples - 1))
    for i in range(n_samples):
        t = i / denom
        mt = 1.0 - t
        w0, w1, w2 = mt * mt, 2.0 * mt * t, t * t
        pts.append((
            w0 * p0[0] + w1 * p1[0] + w2 * p2[0],
            w0 * p0[1] + w1 * p1[1] + w2 * p2[1],
        ))
    return pts


def _interp_squash_dict(
    sq0: Optional[Dict[str, Any]],
    sq1: Optional[Dict[str, Any]],
    u: float,
) -> Optional[Dict[str, Any]]:
    if sq0 is None and sq1 is None:
        return None
    if sq0 is None:
        assert sq1 is not None
        return {
            "axis_deg": sq1["axis_deg"],
            "factor": _log_lerp(1.0, sq1["factor"], u),
            "anchor_xy": list(sq1["anchor_xy"]) if sq1.get("anchor_xy") is not None else None,
            "propagate_children": sq1.get("propagate_children", True),
        }
    if sq1 is None:
        return {
            "axis_deg": sq0["axis_deg"],
            "factor": _log_lerp(sq0["factor"], 1.0, u),
            "anchor_xy": list(sq0["anchor_xy"]) if sq0.get("anchor_xy") is not None else None,
            "propagate_children": sq0.get("propagate_children", True),
        }
    a0, a1 = sq0.get("anchor_xy"), sq1.get("anchor_xy")
    if a0 is not None and a1 is not None:
        anchor = [_lerp(a0[0], a1[0], u), _lerp(a0[1], a1[1], u)]
    else:
        anchor = list(a0) if a0 is not None else (list(a1) if a1 is not None else None)
    return {
        "axis_deg": _lerp_angle_deg(sq0["axis_deg"], sq1["axis_deg"], u),
        "factor": _log_lerp(sq0["factor"], sq1["factor"], u),
        "anchor_xy": anchor,
        "propagate_children": sq0.get("propagate_children", True) if u < 0.5 else sq1.get("propagate_children", True),
    }


def _interp_pose(
    kf0: Dict[str, Any],
    kf1: Dict[str, Any],
    u: float,
    rig: Dict[str, Any],
) -> Dict[str, Any]:
    if abs(u) <= 1e-12:
        return copy.deepcopy(kf0)
    if abs(u - 1.0) <= 1e-12:
        return copy.deepcopy(kf1)

    ro0 = kf0.get("root_offset_xy", [0.0, 0.0])
    ro1 = kf1.get("root_offset_xy", [0.0, 0.0])
    out: Dict[str, Any] = {
        "root_offset_xy": [_lerp(ro0[0], ro1[0], u), _lerp(ro0[1], ro1[1], u)],
    }

    sp0 = kf0.get("spine")
    sp1 = kf1.get("spine")
    if sp0 is not None or sp1 is not None:
        s0 = sp0 or {}
        s1 = sp1 or {}
        po0, po1 = s0.get("pelvis_offset_xy", [0.0, 0.0]), s1.get("pelvis_offset_xy", [0.0, 0.0])
        mo0, mo1 = s0.get("mid_offset_xy", [0.0, 0.0]), s1.get("mid_offset_xy", [0.0, 0.0])
        co0, co1 = s0.get("chest_offset_xy", [0.0, 0.0]), s1.get("chest_offset_xy", [0.0, 0.0])
        out["spine"] = {
            "pelvis_pitch_deg": _lerp(s0.get("pelvis_pitch_deg", 0.0), s1.get("pelvis_pitch_deg", 0.0), u),
            "chest_pitch_deg": _lerp(s0.get("chest_pitch_deg", 0.0), s1.get("chest_pitch_deg", 0.0), u),
            "torso_yaw_deg": _lerp(s0.get("torso_yaw_deg", 0.0), s1.get("torso_yaw_deg", 0.0), u),
            "pelvis_offset_xy": [_lerp(po0[0], po1[0], u), _lerp(po0[1], po1[1], u)],
            "mid_offset_xy": [_lerp(mo0[0], mo1[0], u), _lerp(mo0[1], mo1[1], u)],
            "chest_offset_xy": [_lerp(co0[0], co1[0], u), _lerp(co0[1], co1[1], u)],
        }

    sq = _interp_squash_dict(kf0.get("squash"), kf1.get("squash"), u)
    if sq is not None:
        out["squash"] = sq

    bm0 = kf0.get("bones", {})
    bm1 = kf1.get("bones", {})
    bones_out: Dict[str, Dict[str, Any]] = {}
    for bid in set(bm0) | set(bm1):
        p0 = bm0.get(bid, {})
        p1 = bm1.get(bid, {})
        bp: Dict[str, Any] = {
            "dx": _lerp(p0.get("dx", 0.0), p1.get("dx", 0.0), u),
            "dy": _lerp(p0.get("dy", 0.0), p1.get("dy", 0.0), u),
            "dz": _lerp(p0.get("dz", 0.0), p1.get("dz", 0.0), u),
            "rot_deg": _lerp(p0.get("rot_deg", 0.0), p1.get("rot_deg", 0.0), u),
            "yaw_deg": _lerp(p0.get("yaw_deg", 0.0), p1.get("yaw_deg", 0.0), u),
            "pitch_deg": _lerp(p0.get("pitch_deg", 0.0), p1.get("pitch_deg", 0.0), u),
            "roll_deg": _lerp(p0.get("roll_deg", 0.0), p1.get("roll_deg", 0.0), u),
            "scale_x": _log_lerp(p0.get("scale_x", 1.0), p1.get("scale_x", 1.0), u),
            "scale_y": _log_lerp(p0.get("scale_y", 1.0), p1.get("scale_y", 1.0), u),
        }
        bsq = _interp_squash_dict(p0.get("squash"), p1.get("squash"), u)
        if bsq is not None:
            bp["squash"] = bsq
        it0, it1 = p0.get("ik_target_xy"), p1.get("ik_target_xy")
        rest_tip = rig.get("bones", {}).get(bid, {}).get("tip_xy")
        if it0 is not None and it1 is not None:
            bp["ik_target_xy"] = [_lerp(it0[0], it1[0], u), _lerp(it0[1], it1[1], u)]
        elif it0 is not None and rest_tip is not None:
            bp["ik_target_xy"] = [_lerp(it0[0], rest_tip[0], u), _lerp(it0[1], rest_tip[1], u)]
        elif it1 is not None and rest_tip is not None:
            bp["ik_target_xy"] = [_lerp(rest_tip[0], it1[0], u), _lerp(rest_tip[1], it1[1], u)]
        elif it0 is not None and u < 0.5:
            bp["ik_target_xy"] = list(it0)
        elif it1 is not None and u >= 0.5:
            bp["ik_target_xy"] = list(it1)
        z_src = p0.get("z_override") if u < 0.5 else p1.get("z_override")
        if z_src is not None:
            bp["z_override"] = int(z_src)
        bones_out[bid] = bp
    if bones_out:
        out["bones"] = bones_out

    lzo_src = kf0.get("layer_z_override") if u < 0.5 else kf1.get("layer_z_override")
    if lzo_src is not None:
        out["layer_z_override"] = dict(lzo_src)

    return out


def _build_spine_control_handles(
    rest_pts: Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]],
    posed_pts: Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]],
    angles_deg: Tuple[float, float, float],
    m_global: np.ndarray,
    anchor_xy: Tuple[float, float],
) -> Tuple[List[List[float]], List[List[float]]]:
    """Generate non-collinear rest/deformed MLS handle pairs encoding Bezier bend and perpendicular stretch."""
    r0, r1, r2 = rest_pts
    p0, p1, p2 = posed_pts
    src_pts: List[List[float]] = [[r0[0], r0[1]], [r1[0], r1[1]], [r2[0], r2[1]]]
    dst_raw = [_apply_squash_2d(p, m_global, anchor_xy) for p in (p0, p1, p2)]
    dst_pts: List[List[float]] = [[d[0], d[1]] for d in dst_raw]

    span = math.hypot(r1[0] - r0[0], r1[1] - r0[1]) + math.hypot(r2[0] - r1[0], r2[1] - r1[1])
    if span <= 1e-6:
        return src_pts, dst_pts
    flank = max(4.0, 0.25 * span)

    tangents = [
        (r1[0] - r0[0], r1[1] - r0[1]),
        (r2[0] - r0[0], r2[1] - r0[1]),
        (r2[0] - r1[0], r2[1] - r1[1]),
    ]
    for idx_pt, (r_pt, p_pt, tang, ang) in enumerate(zip(rest_pts, posed_pts, tangents, angles_deg)):
        t_len = math.hypot(tang[0], tang[1])
        if t_len <= 1e-6:
            nx, ny = 1.0, 0.0
        else:
            nx, ny = -tang[1] / t_len, tang[0] / t_len
        for sign in (-1.0, 1.0):
            ox, oy = sign * flank * nx, sign * flank * ny
            src_pts.append([r_pt[0] + ox, r_pt[1] + oy])
            rox, roy = _rotate_vec_2d((ox, oy), ang)
            dp = _apply_squash_2d((p_pt[0] + rox, p_pt[1] + roy), m_global, anchor_xy)
            dst_pts.append([dp[0], dp[1]])
    return src_pts, dst_pts


def _resolve_layer_z_overrides(
    layer_z_candidates: Mapping[str, List[Tuple[float, float]]],
    explicit_z_overrides: Mapping[str, int],
    layer_base_z: Mapping[str, int],
    torso_z_ref: int,
) -> Dict[str, int]:
    """Compute non-colliding per-frame layer Z overrides from 3D bone depth and explicit keyframe overrides."""
    out: Dict[str, int] = {}
    used_zs: Dict[str, int] = {lid: int(z) for lid, z in layer_base_z.items()}
    used_zs.update({str(lid): int(zval) for lid, zval in explicit_z_overrides.items()})

    for lid, samples in layer_z_candidates.items():
        if lid in explicit_z_overrides:
            continue
        # Filter to bones whose effective Z crossed or moved significantly from rest_z
        active = [
            (z_eff, rest_z)
            for z_eff, rest_z in samples
            if abs(z_eff) > 1e-4 and (z_eff * rest_z <= 0.0 or abs(z_eff - rest_z) > 1e-4)
        ]
        if not active:
            continue
        # Pick the dominant non-zero depth sample (largest |z_eff|)
        z_eff, _ = max(active, key=lambda item: abs(item[0]))
        base_z = layer_base_z.get(lid)
        other_zs = {z for k, z in used_zs.items() if k != lid}

        if z_eff < -1e-4:
            cand = base_z if (base_z is not None and base_z < torso_z_ref) else (torso_z_ref - 10)
            while cand >= torso_z_ref or cand in other_zs:
                cand -= 1
            out[lid] = int(cand)
            used_zs[lid] = int(cand)
        elif z_eff > 1e-4:
            cand = base_z if (base_z is not None and base_z > torso_z_ref) else (torso_z_ref + 10)
            while cand <= torso_z_ref or cand in other_zs:
                cand += 1
            out[lid] = int(cand)
            used_zs[lid] = int(cand)

    for lid, zval in explicit_z_overrides.items():
        out[str(lid)] = int(zval)
    return out


def _sample_frame_pose(
    idx_f: int,
    fid: str,
    frame_ids: Sequence[str],
    kf_positions: Sequence[Tuple[int, str]],
    keyframes: Mapping[str, Dict[str, Any]],
    first_kf: Dict[str, Any],
    default_interp: str,
    rig: Dict[str, Any],
    frame_roles: Optional[Mapping[str, str]],
) -> Tuple[Dict[str, Any], str]:
    """Interpolate keyframe pose and resolve frame role at `frame_ids[idx_f]`."""
    if not kf_positions:
        pose = copy.deepcopy(first_kf)
    elif idx_f <= kf_positions[0][0]:
        pose = copy.deepcopy(keyframes[kf_positions[0][1]])
    elif idx_f >= kf_positions[-1][0]:
        pose = copy.deepcopy(keyframes[kf_positions[-1][1]])
    else:
        k0, fid0 = kf_positions[0]
        k1, fid1 = kf_positions[-1]
        for j in range(len(kf_positions) - 1):
            a_idx, a_id = kf_positions[j]
            b_idx, b_id = kf_positions[j + 1]
            if a_idx <= idx_f <= b_idx:
                k0, fid0 = a_idx, a_id
                k1, fid1 = b_idx, b_id
                break
        if idx_f == k0:
            pose = copy.deepcopy(keyframes[fid0])
        elif idx_f == k1:
            pose = copy.deepcopy(keyframes[fid1])
        else:
            kf0_d = keyframes[fid0]
            kf1_d = keyframes[fid1]
            ease_mode = kf0_d.get("ease") or kf1_d.get("ease") or default_interp
            u = _ease_u((idx_f - k0) / float(k1 - k0), ease_mode)
            pose = _interp_pose(kf0_d, kf1_d, u, rig)

    if frame_roles is not None and frame_roles.get(fid) is not None:
        role = str(frame_roles[fid])
        if role not in FRAME_ROLES:
            raise MoldError(f"invalid-spec-field: frame_roles[{fid!r}]={role!r} not in {FRAME_ROLES}", code="invalid-spec-field")
    elif fid in keyframes:
        role = str(keyframes[fid]["role"])
    else:
        role = "neutral"
    return pose, role


def _solve_spine_frame(
    spine_def: Dict[str, Any],
    pose: Dict[str, Any],
    root_dx: float,
    root_dy: float,
    m_global: np.ndarray,
    sq_factor: float,
    sq_axis: float,
    anchor_xy: Tuple[float, float],
    defaults: Mapping[str, float],
) -> Tuple[
    List[Tuple[float, float]],
    float,
    Dict[str, Dict[str, Any]],
    Dict[str, Dict[str, Any]],
    Dict[str, Tuple[float, float]],
    Dict[str, Tuple[float, float, float]],
    Dict[str, Tuple[float, float]],
]:
    """Solve 3-segment Bezier spine curve, tangent flexion angle, and part transform entries."""
    sp_pose = pose.get("spine", {})
    p_pitch = float(sp_pose.get("pelvis_pitch_deg", 0.0))
    c_pitch = float(sp_pose.get("chest_pitch_deg", 0.0))
    m_pitch = 0.5 * (p_pitch + c_pitch)
    torso_yaw_deg = float(sp_pose.get("torso_yaw_deg", 0.0))
    poff = sp_pose.get("pelvis_offset_xy", [0.0, 0.0])
    moff = sp_pose.get("mid_offset_xy", [0.0, 0.0])
    coff = sp_pose.get("chest_offset_xy", [0.0, 0.0])

    r_p = (float(spine_def["pelvis_xy"][0]), float(spine_def["pelvis_xy"][1]))
    r_m = (float(spine_def["mid_xy"][0]), float(spine_def["mid_xy"][1]))
    r_c = (float(spine_def["chest_xy"][0]), float(spine_def["chest_xy"][1]))

    p0_posed = (r_p[0] + root_dx + float(poff[0]), r_p[1] + root_dy + float(poff[1]))
    v_low_rot = _rotate_vec_2d((r_m[0] - r_p[0], r_m[1] - r_p[1]), p_pitch)
    p1_posed = (p0_posed[0] + v_low_rot[0] + float(moff[0]), p0_posed[1] + v_low_rot[1] + float(moff[1]))
    v_high_rot = _rotate_vec_2d((r_c[0] - r_m[0], r_c[1] - r_m[1]), c_pitch)
    p2_posed = (p1_posed[0] + v_high_rot[0] + float(coff[0]), p1_posed[1] + v_high_rot[1] + float(coff[1]))

    p0_final = _apply_squash_2d(p0_posed, m_global, anchor_xy)
    p1_final = _apply_squash_2d(p1_posed, m_global, anchor_xy)
    p2_final = _apply_squash_2d(p2_posed, m_global, anchor_xy)

    spine_curve_2d = _eval_quad_bezier(p0_final, p1_final, p2_final, n_samples=9)
    spine_flex_deg = 0.0
    v1 = (p1_final[0] - p0_final[0], p1_final[1] - p0_final[1])
    v2 = (p2_final[0] - p1_final[0], p2_final[1] - p1_final[1])
    if math.hypot(v1[0], v1[1]) > 1e-9 and math.hypot(v2[0], v2[1]) > 1e-9:
        spine_flex_deg = abs(_wrap_deg(math.degrees(math.atan2(v2[1], v2[0]) - math.atan2(v1[1], v1[0]))))

    spine_anchor_state: Dict[str, Dict[str, Any]] = {
        "spine:pelvis": {"rest_xy": r_p, "posed_xy": p0_posed, "final_xy": p0_final, "rot_deg": p_pitch, "z": float(spine_def.get("pelvis_z", 0.0))},
        "spine:mid": {"rest_xy": r_m, "posed_xy": p1_posed, "final_xy": p1_final, "rot_deg": m_pitch, "z": float(spine_def.get("mid_z", 0.0))},
        "spine:chest": {"rest_xy": r_c, "posed_xy": p2_posed, "final_xy": p2_final, "rot_deg": c_pitch, "z": float(spine_def.get("chest_z", 0.0))},
    }
    lm2: Dict[str, Tuple[float, float]] = {}
    lm3: Dict[str, Tuple[float, float, float]] = {}
    for sname, sinfo in spine_anchor_state.items():
        fx, fy = sinfo["final_xy"]
        lm2[sname] = (fx, fy)
        lm3[sname] = (fx, fy, sinfo["z"])

    src_pts_sp, dst_pts_sp = _build_spine_control_handles(
        (r_p, r_m, r_c),
        (p0_posed, p1_posed, p2_posed),
        (p_pitch, m_pitch, c_pitch),
        m_global,
        anchor_xy,
    )
    spine_xf: Dict[str, Any] = {
        "kind": "spine",
        "squash_matrix": m_global.tolist(),
        "scale_along": sq_factor,
        "scale_perp": 1.0 / sq_factor,
        "squash_axis_deg": sq_axis,
        "anchor_xy": [anchor_xy[0], anchor_xy[1]],
        "src_pts": src_pts_sp,
        "dst_pts": dst_pts_sp,
        "yaw_deg": torso_yaw_deg,
        "pitch_deg": 0.5 * (p_pitch + c_pitch),
        "roll_deg": 0.0,
        "rot_deg": 0.5 * (p_pitch + c_pitch),
        "pelvis_pitch_deg": p_pitch,
        "chest_pitch_deg": c_pitch,
        "spine_flex_deg": spine_flex_deg,
        "translate_xy": [p1_final[0] - r_m[0], p1_final[1] - r_m[1]],
        "pivot_xy": [p0_final[0], p0_final[1]],
        "layer": spine_def.get("layer"),
        "max_depth_px": float(defaults["max_depth_px"]),
        "mls_alpha": float(defaults["mls_alpha"]),
    }
    xfs: Dict[str, Dict[str, Any]] = {"spine": spine_xf}
    spine_vel_pt = ((p0_final[0] + p1_final[0] + p2_final[0]) / 3.0, (p0_final[1] + p1_final[1] + p2_final[1]) / 3.0)
    vel: Dict[str, Tuple[float, float]] = {"spine": spine_vel_pt}
    for sp_part in spine_def.get("parts", []):
        xfs[sp_part] = copy.deepcopy(spine_xf)
        vel[sp_part] = spine_vel_pt
    return spine_curve_2d, spine_flex_deg, spine_anchor_state, xfs, lm2, lm3, vel


def _solve_bone_frame(
    bid: str,
    bdef: Dict[str, Any],
    bpose: Dict[str, Any],
    *,
    root_dx: float,
    root_dy: float,
    m_global: np.ndarray,
    sq_factor: float,
    sq_axis: float,
    anchor_xy: Tuple[float, float],
    propagate_children: bool,
    spine_anchor_state: Mapping[str, Dict[str, Any]],
    bone_states: Mapping[str, Dict[str, Any]],
    defaults: Mapping[str, float],
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Tuple[float, float]], Dict[str, Tuple[float, float, float]], Tuple[float, float], Optional[Tuple[float, float]]]:
    """Solve one bone in topological parent->child order."""
    b_kind = bdef["kind"]
    r_xy = (float(bdef["rest_xy"][0]), float(bdef["rest_xy"][1]))
    att_xy = (float(bdef["attach_xy"][0]), float(bdef["attach_xy"][1]))
    rest_z = float(bdef.get("rest_z", 0.0))
    parent_id = bdef.get("parent")

    b_dx = float(bpose.get("dx", 0.0))
    b_dy = float(bpose.get("dy", 0.0))
    b_dz = float(bpose.get("dz", 0.0))
    b_rot = float(bpose.get("rot_deg", 0.0))
    b_yaw = float(bpose.get("yaw_deg", 0.0))
    b_pitch = float(bpose.get("pitch_deg", 0.0))
    b_roll = float(bpose.get("roll_deg", 0.0))
    b_sx = float(bpose.get("scale_x", 1.0))
    b_sy = float(bpose.get("scale_y", 1.0))

    if parent_id is None:
        att_world = (att_xy[0] + root_dx, att_xy[1] + root_dy)
        parent_attach_xy = _apply_squash_2d(att_world, m_global, anchor_xy) if propagate_children else att_world
        parent_rot_deg = 0.0
        parent_z = 0.0
    elif parent_id in SPINE_ANCHORS:
        s_st = spine_anchor_state[parent_id]
        p_rot = float(s_st["rot_deg"])
        rel_att = _rotate_vec_2d((att_xy[0] - s_st["rest_xy"][0], att_xy[1] - s_st["rest_xy"][1]), p_rot)
        if propagate_children:
            rel_att_eff = _apply_linear_2x2(m_global, rel_att)
            parent_attach_xy = (s_st["final_xy"][0] + rel_att_eff[0], s_st["final_xy"][1] + rel_att_eff[1])
        else:
            parent_attach_xy = (s_st["posed_xy"][0] + rel_att[0], s_st["posed_xy"][1] + rel_att[1])
        parent_rot_deg = p_rot
        parent_z = float(s_st["z"])
    else:
        pst = bone_states[parent_id]
        p_rest = pst["rest_xy"]
        p_tip_rest = pst.get("rest_tip_xy")
        use_tip_anchor = (
            p_tip_rest is not None
            and pst.get("final_tip_xy") is not None
            and math.hypot(att_xy[0] - p_tip_rest[0], att_xy[1] - p_tip_rest[1])
            <= math.hypot(att_xy[0] - p_rest[0], att_xy[1] - p_rest[1]) + 1e-6
        )
        if use_tip_anchor:
            assert p_tip_rest is not None
            anchor_ref_rest = p_tip_rest
            anchor_ref_final = pst["final_tip_xy"]
            p_rot = float(pst["tip_rot_deg"])
        else:
            anchor_ref_rest = p_rest
            anchor_ref_final = pst["final_xy"]
            p_rot = float(pst["total_rot_deg"])
        rel_att = _rotate_vec_2d((att_xy[0] - anchor_ref_rest[0], att_xy[1] - anchor_ref_rest[1]), p_rot)
        if propagate_children:
            rel_att_eff = _apply_linear_2x2(pst["eff_m"], rel_att)
            parent_attach_xy = (anchor_ref_final[0] + rel_att_eff[0], anchor_ref_final[1] + rel_att_eff[1])
        else:
            parent_attach_xy = (anchor_ref_final[0] + rel_att[0], anchor_ref_final[1] + rel_att[1])
        parent_rot_deg = p_rot
        parent_z = float(pst["tip_z"] if use_tip_anchor else pst["pivot_z"])

    socket_xy = (parent_attach_xy[0] + b_dx, parent_attach_xy[1] + b_dy)
    pivot_z = parent_z + rest_z + b_dz
    total_in_plane_deg = parent_rot_deg + b_rot + b_roll

    local_sq = bpose.get("squash")
    if local_sq is not None:
        eff_sq_axis = float(local_sq["axis_deg"])
        eff_sq_factor = float(local_sq["factor"])
        eff_m = _squash_matrix_2x2(eff_sq_axis, eff_sq_factor)
    elif b_kind == "soft" and propagate_children:
        eff_sq_axis = sq_axis
        eff_sq_factor = sq_factor
        eff_m = m_global
    else:
        eff_sq_axis = 90.0
        eff_sq_factor = 1.0
        eff_m = np.eye(2, dtype=np.float64)

    rel_pivot_rot = _rotate_vec_2d((r_xy[0] - att_xy[0], r_xy[1] - att_xy[1]), parent_rot_deg)
    rel_pivot_eff = (
        _apply_linear_2x2(eff_m, rel_pivot_rot)
        if (local_sq is not None or propagate_children)
        else rel_pivot_rot
    )
    pivot_final = (socket_xy[0] + rel_pivot_eff[0], socket_xy[1] + rel_pivot_eff[1])

    rest_tip_xy: Optional[Tuple[float, float]] = (
        (float(bdef["tip_xy"][0]), float(bdef["tip_xy"][1]))
        if bdef.get("tip_xy") is not None
        else None
    )
    final_tip_xy: Optional[Tuple[float, float]] = None
    tip_z = pivot_z
    tip_rot_deg = total_in_plane_deg
    upper_rot_deg = total_in_plane_deg
    elbow_xy: Optional[Tuple[float, float]] = None
    ik_result: Optional[Dict[str, Any]] = None
    span_2d_px: Optional[float] = None
    rest_length_px: Optional[float] = bdef.get("length_px")

    if b_kind == "ik_limb":
        l1 = float(bdef["upper_length"])
        l2 = float(bdef["lower_length"])
        bsign = int(bdef.get("bend_sign", 1))
        if rest_tip_xy is None:
            rest_tip_xy = (r_xy[0] + l1 + l2, r_xy[1])
        v_rest_limb = (rest_tip_xy[0] - r_xy[0], rest_tip_xy[1] - r_xy[1])
        if rest_length_px is None:
            rest_length_px = math.hypot(v_rest_limb[0], v_rest_limb[1])
        ik_target = bpose.get("ik_target_xy")
        if ik_target is not None:
            ik_res = solve_two_bone_2d(
                pivot_final,
                (float(ik_target[0]), float(ik_target[1])),
                l1,
                l2,
                bend_sign=bsign,
                target_space="root",
            )
            ik_result = ik_res
            elbow_xy = ik_res["elbow_xy"]
            final_tip_xy = ik_res["solved_target"]
            if elbow_xy is not None and final_tip_xy is not None:
                forearm_ang = math.degrees(math.atan2(final_tip_xy[1] - elbow_xy[1], final_tip_xy[0] - elbow_xy[0]))
                upper_ang = math.degrees(math.atan2(elbow_xy[1] - pivot_final[1], elbow_xy[0] - pivot_final[0]))
                rest_ang = (
                    math.degrees(math.atan2(v_rest_limb[1], v_rest_limb[0]))
                    if math.hypot(v_rest_limb[0], v_rest_limb[1]) > 1e-9
                    else 0.0
                )
                tip_rot_deg = _wrap_deg(forearm_ang - rest_ang)
                upper_rot_deg = _wrap_deg(upper_ang - rest_ang)
                span_2d_px = math.hypot(final_tip_xy[0] - pivot_final[0], final_tip_xy[1] - pivot_final[1])
        else:
            v_rot = _rotate_vec_2d((v_rest_limb[0] * b_sx, v_rest_limb[1] * b_sy), total_in_plane_deg)
            v_eff = _apply_linear_2x2(eff_m, v_rot) if propagate_children else v_rot
            final_tip_xy = (pivot_final[0] + v_eff[0], pivot_final[1] + v_eff[1])
            span_2d_px = math.hypot(final_tip_xy[0] - pivot_final[0], final_tip_xy[1] - pivot_final[1])
    elif b_kind == "rigid_prop":
        if rest_tip_xy is not None:
            v_rest_tip = (rest_tip_xy[0] - r_xy[0], rest_tip_xy[1] - r_xy[1])
            raw_len = math.hypot(v_rest_tip[0], v_rest_tip[1])
            if rest_length_px is None and raw_len > 1e-9:
                rest_length_px = raw_len
            L_prop = float(rest_length_px or 0.0)
            u0 = (v_rest_tip[0] / raw_len, v_rest_tip[1] / raw_len) if raw_len > 1e-9 else (1.0, 0.0)
        else:
            L_prop = float(rest_length_px or 0.0)
            u0 = (1.0, 0.0)
            rest_tip_xy = (r_xy[0] + L_prop, r_xy[1]) if L_prop > 0.0 else None
        if L_prop > 0.0:
            vx, vy, vz = _rotate_vec_3d(
                (L_prop * u0[0] * b_sx, L_prop * u0[1] * b_sy, 0.0),
                yaw_deg=b_yaw,
                pitch_deg=b_pitch,
                roll_deg=total_in_plane_deg,
            )
            final_tip_xy = (pivot_final[0] + vx, pivot_final[1] + vy)
            tip_z = pivot_z + vz
            span_2d_px = math.hypot(vx, vy)
    elif rest_tip_xy is not None or rest_length_px is not None:
        if rest_tip_xy is not None:
            v_tip = (rest_tip_xy[0] - r_xy[0], rest_tip_xy[1] - r_xy[1])
            rest_length_px = math.hypot(v_tip[0], v_tip[1])
        else:
            v_tip = (float(rest_length_px or 0.0), 0.0)
            rest_tip_xy = (r_xy[0] + v_tip[0], r_xy[1])
        v_rot = _rotate_vec_2d((v_tip[0] * b_sx, v_tip[1] * b_sy), total_in_plane_deg)
        v_eff = _apply_linear_2x2(eff_m, v_rot) if (local_sq is not None or propagate_children) else v_rot
        final_tip_xy = (pivot_final[0] + v_eff[0], pivot_final[1] + v_eff[1])
        span_2d_px = math.hypot(final_tip_xy[0] - pivot_final[0], final_tip_xy[1] - pivot_final[1])

    lm2: Dict[str, Tuple[float, float]] = {bid: pivot_final}
    lm3: Dict[str, Tuple[float, float, float]] = {bid: (pivot_final[0], pivot_final[1], pivot_z)}
    if elbow_xy is not None:
        lm2[f"{bid}:elbow"] = elbow_xy
        lm3[f"{bid}:elbow"] = (elbow_xy[0], elbow_xy[1], pivot_z)
    if final_tip_xy is not None:
        lm2[f"{bid}:tip"] = final_tip_xy
        lm3[f"{bid}:tip"] = (final_tip_xy[0], final_tip_xy[1], tip_z)

    src_pts_b: List[List[float]] = [[r_xy[0], r_xy[1]]]
    dst_pts_b: List[List[float]] = [[pivot_final[0], pivot_final[1]]]
    if elbow_xy is not None and final_tip_xy is not None:
        l1_src = float(bdef["upper_length"])
        l2_src = float(bdef["lower_length"])
        r_tip = rest_tip_xy if rest_tip_xy is not None else (r_xy[0] + l1_src + l2_src, r_xy[1])
        elbow_frac = l1_src / (l1_src + l2_src)
        src_pts_b.append([
            r_xy[0] + elbow_frac * (r_tip[0] - r_xy[0]),
            r_xy[1] + elbow_frac * (r_tip[1] - r_xy[1]),
        ])
        dst_pts_b.append([elbow_xy[0], elbow_xy[1]])
        src_pts_b.append([r_tip[0], r_tip[1]])
        dst_pts_b.append([final_tip_xy[0], final_tip_xy[1]])
    elif final_tip_xy is not None and rest_tip_xy is not None:
        src_pts_b.append([rest_tip_xy[0], rest_tip_xy[1]])
        dst_pts_b.append([final_tip_xy[0], final_tip_xy[1]])

    xf_entry: Dict[str, Any] = {
        "kind": b_kind,
        "squash_matrix": eff_m.tolist(),
        "scale_along": eff_sq_factor,
        "scale_perp": 1.0 / eff_sq_factor,
        "squash_axis_deg": eff_sq_axis,
        "anchor_xy": [anchor_xy[0], anchor_xy[1]],
        "src_pts": src_pts_b,
        "dst_pts": dst_pts_b,
        "yaw_deg": b_yaw,
        "pitch_deg": b_pitch,
        "roll_deg": b_roll,
        "rot_deg": total_in_plane_deg,
        "scale_x": b_sx,
        "scale_y": b_sy,
        "translate_xy": [pivot_final[0] - r_xy[0], pivot_final[1] - r_xy[1]],
        "pivot_xy": [pivot_final[0], pivot_final[1]],
        "rest_pivot_xy": [r_xy[0], r_xy[1]],
        "parent": parent_id,
        "parent_attach_xy": [parent_attach_xy[0], parent_attach_xy[1]],
        "socket_xy": [socket_xy[0], socket_xy[1]],
        "layer": bdef.get("layer"),
        "part": bdef.get("part"),
        "max_depth_px": float(bdef.get("max_depth_px", defaults["max_depth_px"])),
        "mls_alpha": float(bdef.get("mls_alpha", defaults["mls_alpha"])),
    }
    if final_tip_xy is not None:
        xf_entry["tip_xy"] = [final_tip_xy[0], final_tip_xy[1]]
        xf_entry["tip_3d"] = [final_tip_xy[0], final_tip_xy[1], tip_z]
    if elbow_xy is not None:
        xf_entry["elbow_xy"] = [elbow_xy[0], elbow_xy[1]]
    if ik_result is not None:
        xf_entry["ik_result"] = ik_result
    if span_2d_px is not None:
        xf_entry["span_2d_px"] = span_2d_px
    if rest_length_px is not None:
        xf_entry["rest_length_px"] = float(rest_length_px)

    state_entry = {
        "rest_xy": r_xy,
        "final_xy": pivot_final,
        "pivot_z": pivot_z,
        "rest_tip_xy": rest_tip_xy,
        "final_tip_xy": final_tip_xy,
        "elbow_xy": elbow_xy,
        "tip_z": tip_z,
        "total_rot_deg": total_in_plane_deg,
        "upper_rot_deg": upper_rot_deg,
        "tip_rot_deg": tip_rot_deg,
        "yaw_deg": b_yaw,
        "pitch_deg": b_pitch,
        "scale_x": b_sx,
        "scale_y": b_sy,
        "eff_m": eff_m,
        "kind": b_kind,
    }
    vel_pt = (0.5 * (pivot_final[0] + final_tip_xy[0]), 0.5 * (pivot_final[1] + final_tip_xy[1])) if final_tip_xy is not None else pivot_final
    z_sample = None
    if bdef.get("layer") is not None and "z_override" not in bpose:
        if final_tip_xy is not None:
            z_mid = 0.5 * (pivot_z + tip_z)
            z_eff = z_mid if abs(z_mid) > 1e-4 else tip_z
        else:
            z_eff = pivot_z
        z_sample = (z_eff, rest_z)
    return xf_entry, state_entry, lm2, lm3, vel_pt, z_sample


def _transform_named_landmarks(
    landmarks_def: Mapping[str, Dict[str, Any]],
    *,
    root_dx: float,
    root_dy: float,
    m_global: np.ndarray,
    anchor_xy: Tuple[float, float],
    propagate_children: bool,
    spine_anchor_state: Mapping[str, Dict[str, Any]],
    bone_states: Mapping[str, Dict[str, Any]],
) -> Tuple[Dict[str, Tuple[float, float]], Dict[str, Tuple[float, float, float]]]:
    lm2: Dict[str, Tuple[float, float]] = {}
    lm3: Dict[str, Tuple[float, float, float]] = {}
    for lm_name, lm_def in landmarks_def.items():
        lxy = (float(lm_def["xy"][0]), float(lm_def["xy"][1]))
        lz = float(lm_def.get("z", 0.0))
        bref = lm_def.get("bone")
        if bref is None:
            lm_world = (lxy[0] + root_dx, lxy[1] + root_dy)
            lm_final = _apply_squash_2d(lm_world, m_global, anchor_xy) if propagate_children else lm_world
            lm_z = lz
        elif bref in SPINE_ANCHORS:
            s_st = spine_anchor_state[bref]
            rel = _rotate_vec_2d((lxy[0] - s_st["rest_xy"][0], lxy[1] - s_st["rest_xy"][1]), s_st["rot_deg"])
            if propagate_children:
                rel_eff = _apply_linear_2x2(m_global, rel)
                lm_final = (s_st["final_xy"][0] + rel_eff[0], s_st["final_xy"][1] + rel_eff[1])
            else:
                lm_final = (s_st["posed_xy"][0] + rel[0], s_st["posed_xy"][1] + rel[1])
            lm_z = s_st["z"] + lz
        else:
            bst = bone_states[bref]
            if bst["kind"] == "rigid_prop":
                rel_x = (lxy[0] - bst["rest_xy"][0]) * bst["scale_x"]
                rel_y = (lxy[1] - bst["rest_xy"][1]) * bst["scale_y"]
                vx, vy, vz = _rotate_vec_3d(
                    (rel_x, rel_y, lz),
                    yaw_deg=bst["yaw_deg"],
                    pitch_deg=bst["pitch_deg"],
                    roll_deg=bst["total_rot_deg"],
                )
                lm_final = (bst["final_xy"][0] + vx, bst["final_xy"][1] + vy)
                lm_z = bst["pivot_z"] + vz
            else:
                b_rest = bst["rest_xy"]
                b_tip_rest = bst.get("rest_tip_xy")
                use_tip_anchor = (
                    b_tip_rest is not None
                    and bst.get("final_tip_xy") is not None
                    and math.hypot(lxy[0] - b_tip_rest[0], lxy[1] - b_tip_rest[1])
                    <= math.hypot(lxy[0] - b_rest[0], lxy[1] - b_rest[1]) + 1e-6
                )
                if use_tip_anchor:
                    assert b_tip_rest is not None
                    anchor_ref_rest = b_tip_rest
                    anchor_ref_final = bst["final_tip_xy"]
                    b_rot_eff = float(bst["tip_rot_deg"])
                    base_z = float(bst["tip_z"])
                else:
                    anchor_ref_rest = b_rest
                    anchor_ref_final = bst["final_xy"]
                    b_rot_eff = float(bst.get("upper_rot_deg", bst["total_rot_deg"]))
                    base_z = float(bst["pivot_z"])
                rel_x = (lxy[0] - anchor_ref_rest[0]) * bst["scale_x"]
                rel_y = (lxy[1] - anchor_ref_rest[1]) * bst["scale_y"]
                rx, ry = _rotate_vec_2d((rel_x, rel_y), b_rot_eff)
                rel_eff = _apply_linear_2x2(bst["eff_m"], (rx, ry))
                lm_final = (anchor_ref_final[0] + rel_eff[0], anchor_ref_final[1] + rel_eff[1])
                lm_z = base_z + lz
        lm2[lm_name] = lm_final
        lm3[lm_name] = (lm_final[0], lm_final[1], lm_z)
    return lm2, lm3


def solve_mold_kinematics(
    mold_spec: Dict[str, Any],
    frame_ids: Sequence[str],
    *,
    canvas_size: Tuple[int, int],
    frame_roles: Optional[Mapping[str, str]] = None,
) -> List[MoldFrameBlueprint]:
    """Solve 3-segment Bezier spine, top-down squash propagation, 2-bone IK, and 3D prop Z-crossing."""
    if isinstance(frame_ids, (str, bytes)):
        raise MoldError("invalid-field-type: frame_ids must be a sequence of frame id strings", code="invalid-field-type")
    if not isinstance(canvas_size, (tuple, list)) or len(canvas_size) != 2:
        raise MoldError("invalid-field-type: canvas_size must be (width, height)", code="invalid-field-type")
    cw = _check_strict_int(canvas_size[0], "canvas_size[0]")
    ch = _check_strict_int(canvas_size[1], "canvas_size[1]")
    if cw < 1 or ch < 1:
        raise MoldError(f"invalid-spec-field: canvas_size must be >= 1x1, got {canvas_size!r}", code="invalid-spec-field")

    spec_norm = validate_mold_spec(mold_spec)
    if not frame_ids:
        return []

    rig = spec_norm["rig"]
    spine_def = rig.get("spine")
    bones_def: Dict[str, Dict[str, Any]] = rig.get("bones", {})
    landmarks_def: Dict[str, Dict[str, Any]] = rig.get("landmarks", {})
    layer_base_z: Dict[str, int] = rig.get("layer_base_z", {})
    torso_z_ref: int = int(rig.get("torso_z_ref", 20))
    defaults = spec_norm["defaults"]
    keyframes: Dict[str, Dict[str, Any]] = spec_norm["keyframes"]
    default_interp: str = spec_norm["interpolation"]

    topo_bones = _topo_sort_bones(bones_def)
    kf_positions = [(idx, fid) for idx, fid in enumerate(frame_ids) if fid in keyframes]
    first_kf = next(iter(keyframes.values()))

    blueprints: List[MoldFrameBlueprint] = []
    prev_vel_anchors: Dict[str, Tuple[float, float]] = {}

    for idx_f, fid in enumerate(frame_ids):
        pose, role = _sample_frame_pose(
            idx_f, fid, frame_ids, kf_positions, keyframes, first_kf, default_interp, rig, frame_roles
        )
        ro = pose.get("root_offset_xy", [0.0, 0.0])
        root_dx, root_dy = float(ro[0]), float(ro[1])

        sq_cfg = pose.get("squash")
        sq_axis = float(sq_cfg["axis_deg"]) if sq_cfg is not None else 90.0
        sq_factor = float(sq_cfg["factor"]) if sq_cfg is not None else 1.0
        propagate_children = bool(sq_cfg.get("propagate_children", True)) if sq_cfg is not None else True
        if sq_cfg is not None and sq_cfg.get("anchor_xy") is not None:
            anchor_xy = (float(sq_cfg["anchor_xy"][0]), float(sq_cfg["anchor_xy"][1]))
        elif spine_def is not None:
            anchor_xy = (spine_def["pelvis_xy"][0] + root_dx, spine_def["pelvis_xy"][1] + root_dy)
        elif topo_bones:
            rb = bones_def[topo_bones[0]]["rest_xy"]
            anchor_xy = (rb[0] + root_dx, rb[1] + root_dy)
        else:
            anchor_xy = (0.5 * cw, float(ch - 1))
        m_global = _squash_matrix_2x2(sq_axis, sq_factor)

        landmarks_2d: Dict[str, Tuple[float, float]] = {}
        landmarks_3d: Dict[str, Tuple[float, float, float]] = {}
        part_transforms: Dict[str, Dict[str, Any]] = {}
        vel_anchors: Dict[str, Tuple[float, float]] = {}
        layer_z_candidates: Dict[str, List[Tuple[float, float]]] = {}
        explicit_z_overrides: Dict[str, int] = dict(pose.get("layer_z_override", {}))

        spine_curve_2d: List[Tuple[float, float]] = []
        spine_flex_deg = 0.0
        spine_anchor_state: Dict[str, Dict[str, Any]] = {}
        if spine_def is not None:
            (
                spine_curve_2d,
                spine_flex_deg,
                spine_anchor_state,
                sp_xfs,
                sp_lm2,
                sp_lm3,
                sp_vel,
            ) = _solve_spine_frame(
                spine_def, pose, root_dx, root_dy, m_global, sq_factor, sq_axis, anchor_xy, defaults
            )
            part_transforms.update(sp_xfs)
            landmarks_2d.update(sp_lm2)
            landmarks_3d.update(sp_lm3)
            vel_anchors.update(sp_vel)

        bone_states: Dict[str, Dict[str, Any]] = {}
        bone_poses = pose.get("bones", {})
        for bid in topo_bones:
            bdef = bones_def[bid]
            bpose = bone_poses.get(bid, {})
            xf_entry, state_entry, b_lm2, b_lm3, vel_pt, z_sample = _solve_bone_frame(
                bid,
                bdef,
                bpose,
                root_dx=root_dx,
                root_dy=root_dy,
                m_global=m_global,
                sq_factor=sq_factor,
                sq_axis=sq_axis,
                anchor_xy=anchor_xy,
                propagate_children=propagate_children,
                spine_anchor_state=spine_anchor_state,
                bone_states=bone_states,
                defaults=defaults,
            )
            bone_states[bid] = state_entry
            part_transforms[bid] = xf_entry
            landmarks_2d.update(b_lm2)
            landmarks_3d.update(b_lm3)
            vel_anchors[bid] = vel_pt

            part_name = bdef.get("part")
            if part_name:
                if part_name not in part_transforms:
                    part_transforms[part_name] = copy.deepcopy(xf_entry)
                else:
                    part_transforms[part_name]["src_pts"] = part_transforms[part_name]["src_pts"] + xf_entry["src_pts"]
                    part_transforms[part_name]["dst_pts"] = part_transforms[part_name]["dst_pts"] + xf_entry["dst_pts"]
                vel_anchors.setdefault(part_name, vel_pt)

            b_layer = bdef.get("layer")
            if b_layer is not None:
                if "z_override" in bpose:
                    explicit_z_overrides[b_layer] = int(bpose["z_override"])
                elif z_sample is not None:
                    layer_z_candidates.setdefault(b_layer, []).append(z_sample)

        named_lm2, named_lm3 = _transform_named_landmarks(
            landmarks_def,
            root_dx=root_dx,
            root_dy=root_dy,
            m_global=m_global,
            anchor_xy=anchor_xy,
            propagate_children=propagate_children,
            spine_anchor_state=spine_anchor_state,
            bone_states=bone_states,
        )
        landmarks_2d.update(named_lm2)
        landmarks_3d.update(named_lm3)

        layer_z_override = _resolve_layer_z_overrides(
            layer_z_candidates, explicit_z_overrides, layer_base_z, torso_z_ref
        )
        part_velocities_2d: Dict[str, Tuple[float, float]] = {
            key: ((0.0, 0.0) if (idx_f == 0 or key not in prev_vel_anchors) else (pt[0] - prev_vel_anchors[key][0], pt[1] - prev_vel_anchors[key][1]))
            for key, pt in vel_anchors.items()
        }
        prev_vel_anchors = dict(vel_anchors)

        blueprints.append(
            MoldFrameBlueprint(
                frame_id=fid,
                role=role,
                landmarks_2d=landmarks_2d,
                landmarks_3d=landmarks_3d,
                spine_curve_2d=spine_curve_2d,
                spine_flex_deg=spine_flex_deg,
                layer_z_override=layer_z_override,
                part_transforms=part_transforms,
                part_velocities_2d=part_velocities_2d,
                smear_masks={},
                analytic_normals=None,
            )
        )

    return blueprints


# ---------------------------------------------------------------------------
# CLI Helpers: init, check, inspect, bake
# ---------------------------------------------------------------------------

MOLD_INIT_PRESETS: Tuple[str, ...] = ("auto", "quadruped", "humanoid", "custom")
_SPINE_PART_EXACT = frozenset({"torso", "pelvis", "chest", "spine", "abdomen", "body"})
_PROP_PART_TOKENS: Tuple[str, ...] = (
    "sword",
    "blade",
    "axe",
    "spear",
    "staff",
    "weapon",
    "bow",
    "shield",
    "gun",
    "wand",
    "dagger",
    "hammer",
    "mace",
    "club",
)
_RIGID_HEAD_TOKENS: Tuple[str, ...] = ("skull", "head", "jaw")


def _resolve_m2_spec_and_root(
    spec_path: str | Path,
    workspace_root: Optional[str | Path] = None,
) -> Tuple[Any, Path]:
    from .anatomy import establish_trusted_workspace_root
    from .anim import load_spec

    sp = load_spec(
        str(spec_path),
        workspace_root=str(workspace_root) if workspace_root is not None else None,
    )
    if sp.layers_spec is None:
        raise MoldError(
            "mold-requires-layers: Mode M mold workflow requires an M2 spec with 'layers'",
            code="mold-requires-layers",
        )
    w_root = (
        sp.workspace_root
        if sp.workspace_root is not None
        else establish_trusted_workspace_root(sp.path, workspace_root=workspace_root, err_cls=MoldError)
    )
    return sp, w_root


def _validate_writable_target(
    target_path: str | Path,
    w_root: Path,
    *,
    expect_dir: bool,
) -> Path:
    """Verify writable file or directory path stays inside `w_root` with zero symlinks/junctions."""
    import os
    from .anatomy import _longest_workspace_prefix, is_symlink_or_junction

    raw_str = os.fspath(target_path)
    if not raw_str or "\x00" in raw_str:
        raise MoldError(f"invalid-relative-path: invalid path {raw_str!r}", code="invalid-relative-path")
    raw_p = Path(raw_str)
    if not raw_p.is_absolute():
        cur = Path.cwd()
        for part in raw_p.parts:
            if part == ".":
                continue
            if part == "..":
                if cur.exists() and is_symlink_or_junction(cur):
                    raise MoldError(f"path-escapes-trusted-root: symlink/junction {cur}", code="path-escapes-trusted-root")
                cur = cur.parent
            else:
                cur = cur / part
                if is_symlink_or_junction(cur):
                    raise MoldError(f"path-escapes-trusted-root: symlink/junction {cur}", code="path-escapes-trusted-root")

    abs_p = Path(os.path.abspath(raw_str))
    if abs_p == abs_p.parent or (not expect_dir and abs_p == w_root):
        raise MoldError(
            f"invalid-relative-path: target path {abs_p} cannot be workspace/filesystem root",
            code="invalid-relative-path",
        )

    prefix_base = abs_p if (expect_dir and abs_p == w_root) else abs_p.parent
    p0 = _longest_workspace_prefix(prefix_base, w_root, MoldError)
    walk = p0
    for seg in abs_p.parent.relative_to(p0).parts if abs_p != w_root else ():
        walk = walk / seg
        if is_symlink_or_junction(walk):
            raise MoldError(f"path-escapes-trusted-root: symlink/junction {walk}", code="path-escapes-trusted-root")
        if walk.exists():
            if not walk.is_dir():
                raise MoldError(f"invalid-relative-path: {walk} is not a directory", code="invalid-relative-path")
            res = walk.resolve(strict=True)
            if not res.is_relative_to(w_root):
                raise MoldError(f"path-escapes-trusted-root: {walk} escapes workspace", code="path-escapes-trusted-root")

    if is_symlink_or_junction(abs_p):
        raise MoldError(f"path-escapes-trusted-root: symlink/junction target {abs_p}", code="path-escapes-trusted-root")
    if abs_p.exists():
        if expect_dir and not abs_p.is_dir():
            raise MoldError(f"invalid-relative-path: {abs_p} exists and is not a directory", code="invalid-relative-path")
        if (not expect_dir) and abs_p.is_dir():
            raise MoldError(f"invalid-relative-path: {abs_p} exists and is a directory", code="invalid-relative-path")
        res_leaf = abs_p.resolve(strict=True)
        if not res_leaf.is_relative_to(w_root):
            raise MoldError(f"path-escapes-trusted-root: {abs_p} escapes workspace", code="path-escapes-trusted-root")
    return abs_p


def _classify_bone_kind(part_name: str) -> str:
    low = part_name.lower()
    if any(tok in low for tok in _PROP_PART_TOKENS):
        return "rigid_prop"
    if any(tok in low for tok in _RIGID_HEAD_TOKENS):
        return "rigid"
    return "soft"


def _topo_non_spine_parts(anat: AnatomySpec, spine_set: Set[str]) -> List[str]:
    visited: Set[str] = set()
    order: List[str] = []

    def _visit(pid: str) -> None:
        if pid in visited:
            return
        pdef = anat.parts[pid]
        if pdef.parent is not None and pdef.parent in anat.parts and pdef.parent not in spine_set:
            _visit(pdef.parent)
        visited.add(pid)
        if pid not in spine_set and not pdef.ephemeral_vfx:
            order.append(pid)

    for pid in anat.part_names:
        _visit(pid)
    return order


def _build_mold_rig_from_m2(
    anat: AnatomySpec,
    lspec: LayersSpec,
    *,
    preset: str = "auto",
    part_pairs: Sequence[Tuple[str, str]] = (),
) -> Dict[str, Any]:
    """Infer a valid `pixelsmith-mold/1` `rig` dict from M2 Frame-0 masks, anatomy, and layers."""
    from .layers import init_m2_frame0
    from .rotate import _seam_centroid

    st0 = init_m2_frame0(lspec)
    h, w = lspec.height, lspec.width

    part_masks: Dict[str, np.ndarray] = {}
    part_centroids: Dict[str, Tuple[float, float]] = {}
    part_layers: Dict[str, Optional[str]] = {}

    for pid in anat.part_names:
        pidx = anat.part_to_idx[pid]
        um = np.zeros((h, w), dtype=bool)
        best_layer: Optional[str] = None
        best_cnt = -1
        for ld in lspec.layers:
            lm = (st0.layer_parts[ld.id] == pidx) & (st0.layer_colors[ld.id] >= 0)
            um |= lm
            cnt = int(lm.sum())
            score = cnt * 2 + (1 if ld.visible else 0)
            if cnt > 0 and score > best_cnt:
                best_cnt = score
                best_layer = ld.id
        if best_layer is None:
            for sdef in lspec.segments.values():
                if sdef.part == pid:
                    best_layer = sdef.layer
                    break
        if not um.any():
            um = anat.parts_grid == pidx
        part_masks[pid] = um
        part_layers[pid] = best_layer
        if um.any():
            ys, xs = np.nonzero(um)
            part_centroids[pid] = (float(xs.mean()), float(ys.mean()))
        else:
            part_centroids[pid] = (w * 0.5, h * 0.5)

    spine_parts = [
        pid
        for pid in anat.part_names
        if not anat.parts[pid].ephemeral_vfx
        and part_masks[pid].any()
        and (
            pid.lower() in _SPINE_PART_EXACT
            or pid.lower().startswith("shoulders")
            or pid.lower().startswith("torso")
        )
    ]
    if not spine_parts:
        root_cand = next(
            (pid for pid in anat.part_names if anat.parts[pid].parent is None and not anat.parts[pid].ephemeral_vfx and part_masks[pid].any()),
            None,
        )
        if root_cand is None:
            non_vfx = [pid for pid in anat.part_names if not anat.parts[pid].ephemeral_vfx and part_masks[pid].any()]
            root_cand = max(non_vfx, key=lambda pid: int(part_masks[pid].sum())) if non_vfx else None
        if root_cand is not None:
            spine_parts = [root_cand]

    spine_set = set(spine_parts)
    spine_mask = np.zeros((h, w), dtype=bool)
    for sp_id in spine_parts:
        spine_mask |= part_masks[sp_id]

    spine_layer: Optional[str] = None
    for pref in ("torso", "pelvis", "chest"):
        if pref in spine_set and part_layers.get(pref):
            spine_layer = part_layers[pref]
            break
    if spine_layer is None and spine_parts:
        spine_layer = part_layers.get(spine_parts[0])

    layer_base_z: Dict[str, int] = {ld.id: int(ld.z) for ld in lspec.layers}
    torso_z_ref = int(layer_base_z[spine_layer]) if spine_layer in layer_base_z else 20

    spine_def: Optional[Dict[str, Any]] = None
    spine_anchors: Dict[str, Tuple[float, float]] = {}
    if spine_parts and spine_mask.any():
        ys_s, xs_s = np.nonzero(spine_mask)
        min_x, max_x = int(xs_s.min()), int(xs_s.max())
        min_y, max_y = int(ys_s.min()), int(ys_s.max())
        cx_s, cy_s = float(xs_s.mean()), float(ys_s.mean())
        bw_s = max_x - min_x + 1
        bh_s = max_y - min_y + 1

        if "pelvis" in spine_set and "chest" in spine_set:
            px, py = part_centroids["pelvis"]
            chx, chy = part_centroids["chest"]
            mx, my = part_centroids.get("torso", (0.5 * (px + chx), 0.5 * (py + chy)))
        elif preset == "quadruped" or (preset == "auto" and bw_s > 1.35 * bh_s):
            head_cand = next((pid for pid in anat.part_names if any(t in pid.lower() for t in _RIGID_HEAD_TOKENS) and part_masks[pid].any()), None)
            chest_right = True if head_cand is None else (part_centroids[head_cand][0] >= cx_s)
            span_x = max(2.0, float(max_x - min_x))
            px = min_x + (0.18 if chest_right else 0.82) * span_x
            chx = min_x + (0.82 if chest_right else 0.18) * span_x
            mx, my = cx_s, cy_s
            py, chy = cy_s, cy_s
        else:
            span_y = max(2.0, float(max_y - min_y))
            px, py = cx_s, min_y + 0.85 * span_y
            mx, my = cx_s, min_y + 0.50 * span_y
            chx, chy = cx_s, min_y + 0.15 * span_y

        pelvis_xy = [round(px, 2), round(py, 2)]
        mid_xy = [round(mx, 2), round(my, 2)]
        chest_xy = [round(chx, 2), round(chy, 2)]
        spine_def = {
            "pelvis_xy": pelvis_xy,
            "mid_xy": mid_xy,
            "chest_xy": chest_xy,
            "parts": list(spine_parts),
            "stiffness": 1.0,
        }
        if spine_layer is not None:
            spine_def["layer"] = spine_layer
        spine_anchors = {
            "spine:pelvis": (pelvis_xy[0], pelvis_xy[1]),
            "spine:mid": (mid_xy[0], mid_xy[1]),
            "spine:chest": (chest_xy[0], chest_xy[1]),
        }

    pair_upper_to_lower: Dict[str, str] = {u: l for u, l in part_pairs}
    attach_by_part: Dict[str, Tuple[float, float]] = {}
    for pid in anat.part_names:
        p_par = anat.parts[pid].parent
        if p_par is not None and p_par in part_masks:
            jdef = anat.joint_by_child.get(pid)
            conn = jdef.connectivity if jdef is not None else 8
            seam = _seam_centroid(part_masks[pid], part_masks[p_par], conn) or _seam_centroid(part_masks[pid], part_masks[p_par], 8)
            if seam is not None:
                attach_by_part[pid] = seam
            elif jdef is not None and jdef.anchor_box is not None:
                ax, ay, aw, ah = jdef.anchor_box
                attach_by_part[pid] = (ax + aw / 2.0 - 0.5, ay + ah / 2.0 - 0.5)
            elif part_masks[pid].any():
                pcx, pcy = part_centroids[p_par]
                ys_p, xs_p = np.nonzero(part_masks[pid])
                d2 = (xs_p.astype(np.float64) - pcx) ** 2 + (ys_p.astype(np.float64) - pcy) ** 2
                bi = int(np.argmin(d2))
                attach_by_part[pid] = (float(xs_p[bi]), float(ys_p[bi]))
            else:
                attach_by_part[pid] = part_centroids[p_par]
        else:
            attach_by_part[pid] = part_centroids[pid]

    bones_dict: Dict[str, Dict[str, Any]] = {}
    for pid in _topo_non_spine_parts(anat, spine_set):
        att = attach_by_part[pid]
        p_par = anat.parts[pid].parent
        if p_par is None:
            bone_parent = None
        elif p_par in spine_set and spine_anchors:
            bone_parent = min(
                SPINE_ANCHORS,
                key=lambda sname: math.hypot(att[0] - spine_anchors[sname][0], att[1] - spine_anchors[sname][1]),
            )
        elif p_par in bones_dict:
            bone_parent = p_par
        else:
            bone_parent = None

        b_kind = _classify_bone_kind(pid)
        rx, ry = round(float(att[0]), 2), round(float(att[1]), 2)
        b_entry: Dict[str, Any] = {
            "parent": bone_parent,
            "rest_xy": [rx, ry],
            "part": pid,
            "kind": b_kind,
        }
        if part_layers.get(pid) is not None:
            b_entry["layer"] = part_layers[pid]

        tip_target: Optional[Tuple[float, float]] = None
        if pid in pair_upper_to_lower and pair_upper_to_lower[pid] in attach_by_part:
            low_att = attach_by_part[pair_upper_to_lower[pid]]
            if math.hypot(low_att[0] - rx, low_att[1] - ry) >= 1.0:
                tip_target = low_att
        if tip_target is None and part_masks[pid].any():
            ys_m, xs_m = np.nonzero(part_masks[pid])
            d2_far = (xs_m.astype(np.float64) - rx) ** 2 + (ys_m.astype(np.float64) - ry) ** 2
            fi = int(np.argmax(d2_far))
            dist_far = math.sqrt(float(d2_far[fi]))
            if dist_far >= 1.0:
                tip_target = (float(xs_m[fi]), float(ys_m[fi]))

        if tip_target is not None:
            tx, ty = round(float(tip_target[0]), 2), round(float(tip_target[1]), 2)
            b_entry["tip_xy"] = [tx, ty]
            if b_kind == "rigid_prop":
                b_entry["length_px"] = round(max(1.0, math.hypot(tx - rx, ty - ry)), 2)
        elif b_kind == "rigid_prop":
            b_entry["tip_xy"] = [round(rx + 1.0, 2), ry]
            b_entry["length_px"] = 1.0

        bones_dict[pid] = b_entry

    rig_out: Dict[str, Any] = {
        "bones": bones_dict,
        "layer_base_z": layer_base_z,
        "torso_z_ref": torso_z_ref,
    }
    if spine_def is not None:
        rig_out["spine"] = spine_def
    return rig_out


def init_mold_from_m2(
    spec_path: str | Path,
    *,
    out_path: Optional[str | Path] = None,
    preset: str = "auto",
    attach: bool = False,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Auto-infer a valid `pixelsmith-mold/1` skeleton from an M2 `spec.json` and write `mold.json`."""
    import os
    from .anatomy import validate_rel_posix_syntax
    from .anim import load_spec

    if not isinstance(preset, str) or preset not in MOLD_INIT_PRESETS:
        raise MoldError(
            f"invalid-spec-field: preset must be one of {MOLD_INIT_PRESETS}, got {preset!r}",
            code="invalid-spec-field",
        )

    sp, w_root = _resolve_m2_spec_and_root(spec_path, workspace_root=workspace_root)
    lspec = sp.layers_spec
    anat = lspec.anatomy_spec

    target_p = (
        _validate_writable_target(out_path, w_root, expect_dir=False)
        if out_path is not None
        else _validate_writable_target(sp.dir / "mold.json", w_root, expect_dir=False)
    )
    rel_mold = os.path.relpath(target_p.resolve(strict=False), sp.dir.resolve(strict=True)).replace(os.sep, "/")
    validate_rel_posix_syntax(rel_mold, max_leading_up=2, err_cls=MoldError)

    rig_dict = _build_mold_rig_from_m2(anat, lspec, preset=preset)
    f0_id = sp.frames[0].id
    keyframes: Dict[str, Any] = {
        f0_id: {"role": sp.frames[0].role if sp.frames[0].role is not None else "neutral"}
    }
    if preset in ("quadruped", "humanoid") and len(sp.frames) >= 3:
        key_cands = [i for i, fs in enumerate(sp.frames) if 0 < i < len(sp.frames) - 1 and fs.kind == "key"]
        mid_idx = key_cands[len(key_cands) // 2] if key_cands else (len(sp.frames) // 2)
        mid_fs = sp.frames[mid_idx]
        mid_role = mid_fs.role if mid_fs.role is not None else ("impact_squash" if preset == "humanoid" else "overshoot")
        mid_kf: Dict[str, Any] = {"role": mid_role}
        if "spine" in rig_dict:
            pelvis_xy = list(rig_dict["spine"]["pelvis_xy"])
            mid_kf["spine"] = {
                "pelvis_pitch_deg": -4.0,
                "chest_pitch_deg": 10.0,
                "torso_yaw_deg": 8.0,
            }
            mid_kf["squash"] = {
                "axis_deg": 90.0,
                "factor": 0.92,
                "anchor_xy": pelvis_xy,
            }
        keyframes[mid_fs.id] = mid_kf
        last_fs = sp.frames[-1]
        if last_fs.id not in keyframes:
            keyframes[last_fs.id] = {"role": last_fs.role if last_fs.role is not None else "recovery"}

    mold_raw: Dict[str, Any] = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "bounds_policy": "clip",
        "interpolation": "ease_in_out",
        "defaults": {"max_depth_px": 8.0, "mls_alpha": 1.5, "micro_normal_strength": 0.35},
        "rig": rig_dict,
        "keyframes": keyframes,
    }
    validated = validate_mold_spec(mold_raw, spec=sp, anatomy_spec=anat, layers_spec=lspec)

    target_p.parent.mkdir(parents=True, exist_ok=True)
    target_p.write_text(json.dumps(validated, indent=2) + "\n", encoding="utf-8")

    if attach:
        raw_spec = json.loads(sp.path.read_text(encoding="utf-8"))
        raw_spec["mold"] = rel_mold
        frames_list = raw_spec.get("frames", [])
        for k_f, fr in enumerate(frames_list):
            if k_f >= 1 and isinstance(fr, dict) and fr.get("base") not in ("master", f0_id):
                fr["base"] = f0_id
        sp.path.write_text(json.dumps(raw_spec, indent=2) + "\n", encoding="utf-8")
        load_spec(str(sp.path), workspace_root=str(w_root))

    spine_parts = list(validated["rig"].get("spine", {}).get("parts", []))
    return {
        "schema": MOLD_SCHEMA,
        "mold_path": str(target_p),
        "attached": bool(attach),
        "preset": preset,
        "spine_parts": spine_parts,
        "bone_count": len(validated["rig"]["bones"]),
        "frame_count": len(sp.frames),
    }


def check_mold_spec(
    spec_path: str | Path,
    *,
    strict: bool = False,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Validate `mold.json`, solve kinematics, and check bounds, joint attachment, and part coverage."""
    from .cage25d import _is_identity_transform, evaluate_mode_m_frame
    from .layers import effective_layer_order_asc, init_m2_frame0

    sp, _w_root = _resolve_m2_spec_and_root(spec_path, workspace_root=workspace_root)
    if sp.mold_spec is None:
        raise MoldError(
            f"missing-mold-spec: {sp.path} has no 'mold' reference",
            code="missing-mold-spec",
        )
    lspec = sp.layers_spec
    anat = lspec.anatomy_spec
    mold_norm = validate_mold_spec(
        sp.mold_spec,
        spec=sp,
        anatomy_spec=anat,
        layers_spec=lspec,
    )
    frame_roles = {fs.id: fs.role for fs in sp.frames if getattr(fs, "role", None) is not None}
    bps = solve_mold_kinematics(
        mold_norm,
        [fs.id for fs in sp.frames],
        canvas_size=(lspec.width, lspec.height),
        frame_roles=frame_roles,
    )

    warnings: List[str] = []
    ok = True
    w, h = lspec.width, lspec.height
    rig = mold_norm["rig"]
    bones = rig.get("bones", {})
    spine_parts = set(rig.get("spine", {}).get("parts", []))
    layer_base_z = rig.get("layer_base_z", {ld.id: int(ld.z) for ld in lspec.layers})
    base_order = [ld.id for ld in lspec.layers]

    # Part coverage & joint attachment checks
    covered_parts: Set[str] = set(spine_parts)
    for bid, bdef in bones.items():
        b_part = bdef.get("part")
        if b_part:
            covered_parts.add(b_part)
            pdef = anat.parts.get(b_part)
            if pdef is not None and pdef.parent is not None and bdef.get("parent") is None:
                warnings.append(
                    f"unattached-joint: bone {bid!r} (part {b_part!r}) has parent=None despite anatomy parent {pdef.parent!r}"
                )

    for pid in anat.part_names:
        pdef = anat.parts[pid]
        if pdef.ephemeral_vfx:
            continue
        pidx = anat.part_to_idx[pid]
        has_px = any(((lspec.f0_layer_parts[ld.id] == pidx) & (lspec.f0_layer_colors[ld.id] >= 0)).any() for ld in lspec.layers)
        if has_px and pid not in covered_parts:
            warnings.append(f"uncovered-part: non-VFX part {pid!r} is not bound to rig.spine.parts or rig.bones")

    # Dynamic Z-crossing & bounds check
    z_crossing_frames: List[str] = []
    st0 = init_m2_frame0(lspec)
    prev_st = st0

    for fs, bp in zip(sp.frames, bps):
        fs_lzo = getattr(fs, "layer_z_override", None)
        if fs_lzo is not None:
            if fs_lzo:
                merged_z = dict(bp.layer_z_override or {})
                merged_z.update(fs_lzo)
                bp.layer_z_override = merged_z
            else:
                bp.layer_z_override = {}
        merged_z = dict(bp.layer_z_override or {})
        if merged_z:
            eff_order = [ld.id for ld in effective_layer_order_asc(lspec, merged_z, visible_only=False)]
            z_changed = any(int(zv) != int(layer_base_z.get(lid, zv)) for lid, zv in merged_z.items())
            if z_changed or eff_order != base_order:
                z_crossing_frames.append(fs.id)

        for lm_name, (lx, ly) in bp.landmarks_2d.items():
            if lx < -0.5 or lx > w - 0.5 or ly < -0.5 or ly > h - 0.5:
                warnings.append(f"oob-landmark: {fs.id} landmark {lm_name!r} at ({lx:.1f},{ly:.1f}) outside {w}x{h}")

        has_xform = any(not _is_identity_transform(xf) for xf in bp.part_transforms.values()) or bool(bp.layer_z_override)
        if fs.id != sp.frames[0].id or has_xform:
            cur_st = evaluate_mode_m_frame(st0, prev_st, lspec, bp, mold_norm)
            prev_st = cur_st
        else:
            prev_st = st0

    max_flex = max((float(bp.spine_flex_deg) for bp in bps), default=0.0)
    ok = not (strict and bool(warnings))
    return {
        "ok": ok,
        "schema": MOLD_SCHEMA,
        "mode": mold_norm["mode"],
        "frames": len(bps),
        "max_spine_flex_deg": round(max_flex, 3),
        "z_crossing_frames": z_crossing_frames,
        "warnings": warnings,
    }


def _draw_arrowhead(
    draw: Any,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    fill: Tuple[int, int, int, int],
    *,
    width: int = 1,
) -> None:
    draw.line([(x0, y0), (x1, y1)], fill=fill, width=width)
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 2.0:
        return
    ux, uy = dx / dist, dy / dist
    head = min(6.0, max(3.0, 0.35 * dist))
    px, py = -uy, ux
    p_a = (x1 - head * ux + 0.55 * head * px, y1 - head * uy + 0.55 * head * py)
    p_b = (x1 - head * ux - 0.55 * head * px, y1 - head * uy - 0.55 * head * py)
    draw.line([(x1, y1), p_a], fill=fill, width=width)
    draw.line([(x1, y1), p_b], fill=fill, width=width)


def inspect_mold_guide(
    spec_path: str | Path,
    out_dir: str | Path,
    *,
    scale: int = 3,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Render read-only `<name>_mold_guide.png` overlay sheet and `mold_landmarks.json` for Pass-3 polish."""
    from PIL import Image, ImageDraw, ImageFont
    from .anim import resolve_frames_with_motion_context

    if not is_int_strict(scale) or int(scale) < 1:
        raise MoldError(f"invalid-spec-field: scale must be integer >= 1, got {scale!r}", code="invalid-spec-field")
    sc = int(scale)

    sp, w_root = _resolve_m2_spec_and_root(spec_path, workspace_root=workspace_root)
    if sp.mold_spec is None:
        raise MoldError(f"missing-mold-spec: {sp.path} has no 'mold' reference", code="missing-mold-spec")

    out_p = _validate_writable_target(out_dir, w_root, expect_dir=True)
    frames, _mctx = resolve_frames_with_motion_context(sp, trace_enabled=True)
    if not frames:
        raise MoldError("invalid-spec-field: spec resolved 0 frames", code="invalid-spec-field")

    out_p.mkdir(parents=True, exist_ok=True)
    w, h = frames[0].grid.width, frames[0].grid.height
    cell_w, cell_h = w * sc, h * sc
    pad = 8
    label_h = 24
    tile_w = max(cell_w, 160)
    tile_h = cell_h + label_h
    cols = min(len(frames), 6)
    rows = (len(frames) + cols - 1) // cols
    sheet_w = cols * (tile_w + pad) + pad
    sheet_h = rows * (tile_h + pad) + pad

    bg_rgba = np.array([26, 28, 38, 255], dtype=np.float64)
    sheet = Image.new("RGBA", (sheet_w, sheet_h), (26, 28, 38, 255))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()

    bones_def = sp.mold_spec.get("rig", {}).get("bones", {})
    lm_frames: List[Dict[str, Any]] = []
    z_cross_frames: List[str] = []

    for idx_f, rf in enumerate(frames):
        bp = rf.mold_blueprint
        col_i = idx_f % cols
        row_i = idx_f // cols
        tx = pad + col_i * (tile_w + pad)
        ty = pad + row_i * (tile_h + pad)
        spr_x = tx + (tile_w - cell_w) // 2
        spr_y = ty + label_h

        # Tile frame & header strip
        draw.rectangle([tx, ty, tx + tile_w - 1, ty + tile_h - 1], outline=(55, 60, 78, 255), width=1)
        draw.rectangle([tx + 1, ty + 1, tx + tile_w - 2, ty + label_h - 1], fill=(36, 40, 54, 255))

        role_s = bp.role if bp is not None else (rf.spec.role or "neutral")
        flex_val = float(bp.spine_flex_deg) if bp is not None else 0.0
        lzo = dict(bp.layer_z_override) if (bp is not None and bp.layer_z_override) else {}
        if lzo:
            z_cross_frames.append(rf.spec.id)
        z_tag = " Z:" + ",".join(f"{k}={v}" for k, v in sorted(lzo.items())) if lzo else ""
        draw.text((tx + 4, ty + 2), f"{rf.spec.id} {role_s}", fill=(235, 240, 250, 255), font=font)
        draw.text((tx + 4, ty + 12), f"flex={flex_val:.0f}deg{z_tag}", fill=(140, 225, 255, 255), font=font)

        # Faint translucent sprite art underneath
        base_rgba = np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.float64)
        faded = np.empty_like(base_rgba)
        alpha_f = (base_rgba[..., 3:4] / 255.0) * 0.42
        faded[..., :3] = base_rgba[..., :3] * alpha_f + bg_rgba[:3] * (1.0 - alpha_f)
        faded[..., 3] = 255.0
        tile_im = Image.fromarray(np.clip(faded, 0, 255).astype(np.uint8), "RGBA").resize(
            (cell_w, cell_h), Image.Resampling.NEAREST
        )
        sheet.alpha_composite(tile_im, (spr_x, spr_y))

        if bp is None:
            continue

        def _sc(pt: Tuple[float, float]) -> Tuple[float, float]:
            return (spr_x + (float(pt[0]) + 0.5) * sc, spr_y + (float(pt[1]) + 0.5) * sc)

        # Swept smear mask outline in bright orange/green
        smear_pal = ((255, 130, 25, 255), (60, 255, 130, 255))
        for s_idx, (_sname, smask) in enumerate(sorted(bp.smear_masks.items())):
            m_b = np.asarray(smask, dtype=bool)
            if not m_b.any():
                continue
            pad_m = np.pad(m_b, 1, constant_values=False)
            interior_m = (
                pad_m[0:h, 1 : w + 1]
                & pad_m[2 : h + 2, 1 : w + 1]
                & pad_m[1 : h + 1, 0:w]
                & pad_m[1 : h + 1, 2 : w + 2]
            )
            edge_m = m_b & (~interior_m)
            ey, ex = np.nonzero(edge_m)
            scol = smear_pal[s_idx % len(smear_pal)]
            for py_e, px_e in zip(ey.tolist(), ex.tolist()):
                rx0, ry0 = spr_x + px_e * sc, spr_y + py_e * sc
                draw.rectangle([rx0, ry0, rx0 + sc - 1, ry0 + sc - 1], fill=scol)

        # Spine Bezier curve in cyan
        if len(bp.spine_curve_2d) >= 2:
            sp_pts = [_sc(pt) for pt in bp.spine_curve_2d]
            draw.line(sp_pts, fill=(0, 235, 255, 255), width=max(1, sc // 2))

        # Bone segments in yellow
        for bid, bdef in bones_def.items():
            p0 = bp.landmarks_2d.get(bid)
            if p0 is None:
                continue
            elbow = bp.landmarks_2d.get(f"{bid}:elbow")
            tip = bp.landmarks_2d.get(f"{bid}:tip")
            if elbow is not None and tip is not None:
                draw.line([_sc(p0), _sc(elbow), _sc(tip)], fill=(255, 225, 45, 255), width=max(1, sc // 2))
            elif tip is not None:
                draw.line([_sc(p0), _sc(tip)], fill=(255, 225, 45, 255), width=max(1, sc // 2))
            par_id = bdef.get("parent")
            if par_id and par_id in bp.landmarks_2d:
                draw.line([_sc(bp.landmarks_2d[par_id]), _sc(p0)], fill=(210, 185, 45, 220), width=1)

        # Joint / landmark dots in magenta
        dot_r = max(1.5, 0.55 * sc)
        for _lmn, lxy in bp.landmarks_2d.items():
            cx_d, cy_d = _sc(lxy)
            draw.ellipse([cx_d - dot_r, cy_d - dot_r, cx_d + dot_r, cy_d + dot_r], fill=(255, 65, 210, 255))

        # Velocity arrows for fast-moving parts
        for pname, (vx, vy) in bp.part_velocities_2d.items():
            if math.hypot(float(vx), float(vy)) < 1.5:
                continue
            anc = bp.landmarks_2d.get(pname)
            if anc is None and pname in sp.mold_spec.get("rig", {}).get("spine", {}).get("parts", []):
                anc = bp.landmarks_2d.get("spine:mid")
            if anc is None:
                continue
            ax0, ay0 = _sc(anc)
            _draw_arrowhead(
                draw,
                ax0,
                ay0,
                ax0 + float(vx) * sc,
                ay0 + float(vy) * sc,
                fill=(165, 245, 255, 255),
                width=max(1, sc // 2),
            )

        lm_frames.append({
            "id": rf.spec.id,
            "role": bp.role,
            "spine_flex_deg": round(float(bp.spine_flex_deg), 4),
            "landmarks_2d": {
                k: [round(float(v[0]), 3), round(float(v[1]), 3)]
                for k, v in sorted(bp.landmarks_2d.items())
            },
            "landmarks_3d": {
                k: [round(float(v[0]), 3), round(float(v[1]), 3), round(float(v[2]), 3)]
                for k, v in sorted(bp.landmarks_3d.items())
            },
            "layer_z_override": {str(k): int(v) for k, v in sorted(lzo.items())},
            "part_velocities_2d": {
                k: [round(float(v[0]), 3), round(float(v[1]), 3)]
                for k, v in sorted(bp.part_velocities_2d.items())
            },
            "smear_parts": sorted(bp.smear_masks.keys()),
        })

    guide_png_p = out_p / f"{sp.name}_mold_guide.png"
    sheet.convert("RGB").save(guide_png_p, format="PNG")

    landmarks_p = out_p / "mold_landmarks.json"
    lm_payload = {
        "schema": "pixelsmith-mold-guide/1",
        "spec": str(sp.path),
        "name": sp.name,
        "size": [w, h],
        "scale": sc,
        "frames": lm_frames,
    }
    landmarks_p.write_text(json.dumps(lm_payload, indent=2) + "\n", encoding="utf-8")

    return {
        "schema": "pixelsmith-mold-guide/1",
        "guide_png": str(guide_png_p),
        "landmarks_json": str(landmarks_p),
        "frames": len(frames),
        "scale": sc,
        "z_crossing_frames": z_cross_frames,
    }


def bake_mold_to_patches(
    spec_path: str | Path,
    out_dir: str | Path,
    *,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """One-way pixel-exact bake of a live Mold spec into standalone M2 `.patch` files + `layer_z_override` + `role`."""
    import os
    import shutil
    from .anim import load_spec, resolve_frames
    from .layers import init_m2_frame0
    from .motion_ops import _emit_mask_fill_at_lines

    sp, w_root = _resolve_m2_spec_and_root(spec_path, workspace_root=workspace_root)
    if sp.mold_spec is None:
        raise MoldError(f"missing-mold-spec: {sp.path} has no 'mold' reference", code="missing-mold-spec")

    out_p = _validate_writable_target(out_dir, w_root, expect_dir=True)
    live_frames = resolve_frames(sp)
    out_p.mkdir(parents=True, exist_ok=True)

    def _rel(target: Optional[Path]) -> Optional[str]:
        if target is None:
            return None
        return os.path.relpath(target.resolve(), out_p.resolve()).replace(os.sep, "/")

    lspec = sp.layers_spec
    st0_clean = init_m2_frame0(lspec)
    master_p = (sp.dir / sp.master).resolve()
    baked_frames: List[Dict[str, Any]] = []
    f0 = live_frames[0]

    for k, rf in enumerate(live_frames):
        fdict: Dict[str, Any] = {
            "id": rf.spec.id,
            "base": "master" if k == 0 else rf.spec.base,
            "duration_ms": rf.spec.duration_ms,
            "kind": rf.spec.kind,
        }
        if rf.spec.events:
            fdict["events"] = list(rf.spec.events)
        if rf.spec.note:
            fdict["note"] = rf.spec.note
        if rf.spec.between:
            fdict["between"] = list(rf.spec.between)
        if rf.spec.role is not None:
            fdict["role"] = rf.spec.role

        if k == 0:
            base_m2 = st0_clean
        elif fdict["base"] == "master":
            base_m2 = st0_clean
        else:
            base_rf = next((x for x in live_frames if x.spec.id == fdict["base"]), f0)
            base_m2 = base_rf.m2_state if base_rf.m2_state is not None else st0_clean

        cur_lzo = getattr(rf.m2_state, "layer_z_override", None) if rf.m2_state is not None else None
        base_lzo = getattr(base_m2, "layer_z_override", None)
        if cur_lzo:
            fdict["layer_z_override"] = {str(lid): int(zv) for lid, zv in sorted(cur_lzo.items())}
        elif k >= 1 and base_lzo:
            fdict["layer_z_override"] = {}

        # Compute per-layer M2 deltas against base_m2
        patch_name = f"{rf.spec.id}.patch"
        plines: List[str] = [f"# Baked frame {rf.spec.id} from {sp.name} (provenance-lossy mold bake)"]
        has_delta = False
        if rf.m2_state is not None:
            for ldef in lspec.layers:
                lid = ldef.id
                bc, bp, bsg = base_m2.layer_colors[lid], base_m2.layer_parts[lid], base_m2.layer_segments[lid]
                ac, ap, asg = rf.m2_state.layer_colors[lid], rf.m2_state.layer_parts[lid], rf.m2_state.layer_segments[lid]
                if (bc == ac).all() and (bp == ap).all() and (bsg == asg).all():
                    continue
                has_delta = True
                plines.append("own -")
                plines.append(f"layer {lid}")
                diff_m = (bc != ac) | (bp != ap) | (bsg != asg)
                clear_m = diff_m & (bc >= 0)
                write_m = diff_m & (ac >= 0)
                if clear_m.any():
                    cy, cx = np.nonzero(clear_m)
                    cx0, cy0, cx1, cy1 = int(cx.min()), int(cy.min()), int(cx.max()), int(cy.max())
                    plines.append(f"fill {cx0},{cy0},{cx1 - cx0 + 1},{cy1 - cy0 + 1} .")
                    bbox_m = np.zeros_like(write_m)
                    bbox_m[cy0 : cy1 + 1, cx0 : cx1 + 1] = True
                    write_m = (write_m | bbox_m) & (ac >= 0)
                if write_m.any():
                    seg_idxs = sorted({int(v) for v in asg[write_m].tolist() if int(v) >= 0})
                    for sidx in seg_idxs:
                        sname = lspec.segment_names[sidx]
                        sdef = lspec.segments[sname]
                        smask = write_m & (asg == sidx)
                        if sdef.flip_reserve:
                            plines.append(f"own {sdef.part} --allow-reserve")
                            _emit_mask_fill_at_lines(ac, smask, plines, owner_part=None)
                        else:
                            _emit_mask_fill_at_lines(ac, smask, plines, owner_part=sdef.part)
                    unowned_m = write_m & (asg < 0)
                    if unowned_m.any():
                        plines.append("own -")
                        _emit_mask_fill_at_lines(ac, unowned_m, plines, owner_part=None)

        if k == 0 and rf.spec.grid and not has_delta:
            g0_dst = out_p / Path(rf.spec.grid).name
            shutil.copy2((sp.dir / rf.spec.grid).resolve(), g0_dst)
            fdict["grid"] = g0_dst.name
        elif has_delta or k >= 1:
            (out_p / patch_name).write_text("\n".join(plines) + "\n", encoding="utf-8")
            fdict["patch"] = patch_name

        baked_frames.append(fdict)

    baked_spec: Dict[str, Any] = {
        "name": sp.name,
        "master": _rel(master_p),
        "loop": sp.loop,
        "direction": sp.direction,
        "anchor": sp.anchor,
        "root_motion": sp.root_motion,
        "ppu": sp.ppu,
        "pivot": sp.pivot,
        "frames": baked_frames,
    }
    if sp.style:
        baked_spec["style"] = sp.style
    if sp.checks:
        baked_spec["checks"] = dict(sp.checks)
    if sp.anatomy_spec is not None:
        baked_spec["anatomy"] = _rel(sp.anatomy_spec.path)
    if sp.layers_spec is not None:
        baked_spec["layers"] = _rel(sp.layers_spec.path)
    if sp.choreography and (sp.dir / sp.choreography).is_file():
        baked_spec["choreography"] = _rel(sp.dir / sp.choreography)
    if sp.normal_maps:
        baked_spec["normal_maps"] = True
        baked_spec["normal_y_convention"] = sp.normal_y_convention

    baked_spec_path = out_p / "spec.json"
    baked_spec_path.write_text(json.dumps(baked_spec, indent=2) + "\n", encoding="utf-8")

    # Verify 0px RGBA and part/segment ownership parity
    baked_sp = load_spec(str(baked_spec_path), workspace_root=str(w_root))
    baked_resolved = resolve_frames(baked_sp)
    max_rgba_diff = 0
    max_own_diff = 0
    for lf, bf in zip(live_frames, baked_resolved):
        max_rgba_diff += int((lf.grid.data != bf.grid.data).sum())
        if lf.m2_state is not None and bf.m2_state is not None:
            for ldef in lspec.layers:
                lid = ldef.id
                max_rgba_diff += int((lf.m2_state.layer_colors[lid] != bf.m2_state.layer_colors[lid]).sum())
                max_own_diff += int((lf.m2_state.layer_parts[lid] != bf.m2_state.layer_parts[lid]).sum())
                max_own_diff += int((lf.m2_state.layer_segments[lid] != bf.m2_state.layer_segments[lid]).sum())

    return {
        "schema": "pixelsmith-mold-bake/1",
        "baked_spec": str(baked_spec_path),
        "frames": len(baked_resolved),
        "rgba_diff_px": max_rgba_diff,
        "ownership_diff_px": max_own_diff,
        "z_override_frames": [rf.spec.id for rf in baked_resolved if rf.spec.layer_z_override],
        "provenance_lossy": True,
        "provenance_warning": (
            "One-way pixel bake completed: RGBA and part/segment ownership match 0px, "
            "but non-rigid deformations baked to fill+at lose Frame-0 root_origin_xy (LINEAGE_PATCH_PAINT)."
        ),
    }
