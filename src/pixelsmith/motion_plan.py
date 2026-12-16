"""Wave 0 — Canonical Motion Plan Schema (`pixelsmith-motion-plan/1`) & `MotionEvalContext`.

Keeps procedural motion contracts explicit, closed-schema, and strictly separated
from `M1FrameState`/`M2FrameState` and from `visual_plan.materials` rendering rules.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .anatomy import (
    SpecError,
    check_closed_keys,
    check_no_approval_keys,
    is_int_strict,
    is_num_strict,
)
from .masks import validate_mask_spec_structure
from .palette import CHARSET
from .vfx_ops import VFX_DUST_DIRECTIONS, VFX_PRIMITIVES

MOTION_PLAN_SCHEMA = "pixelsmith-motion-plan/1"

EXECUTION_PROFILES = (
    "character_cyclic",
    "character_action",
    "organic_environment",
    "liquid_vfx",
)

MOTION_LAYERS = (
    "primary",
    "secondary_follow_through",
    "micro_detail",
    "environment_field",
)

OPERATOR_KINDS = (
    "cycle_driver",
    "spring_follow",
    "anchored_shear",
    "squash_stretch",
    "wave_ripple",
    "micro_motion",
    "pivot_rotate",
    "vfx_emit",
)

FIELD_KINDS = ("wind", "gravity", "impulse", "water_current")

RIGID_MATERIAL_CLASSES = frozenset({"metal", "stone", "bone", "glass"})

COMPLIANCE_CLASSES = (
    "rigid_skeleton",
    "flexible_drape",
    "elastic_body",
    "pinned_anchor",
    "vfx_emissive",
    "articulated_armor",
)

TRAJECTORY_SOURCES = ("auto", "rigid_transform", "joint_socket", "silhouette_centroid")

PINGPONG_EVENT_MODES = ("both_passes", "forward_only")

MICRO_MODES = ("cluster_shift", "ramp_shimmer", "micro_beat", "pixel_pulse")


class MotionPlanError(SpecError):
    """Invalid pixelsmith-motion-plan/1 schema, contract veto, or solver failure."""


_TOP_REQ = {"schema", "execution_profile", "operators"}
_TOP_OPT = {
    "motion_layers",
    "part_compliance",
    "fields",
    "reference_guidance",
    "skip_primary_ops_on_frames",
    "notes",
}

_FIELD_REQ = {"id", "kind"}
_FIELD_OPT = {
    "axis",
    "strength",
    "gust_amp",
    "gust_freq_hz",
    "phase_rad",
    "trigger_event",
    "offset_ms",
    "time_ms",
    "tau_s",
    "recurrence",
    "pingpong_event_mode",
    "wavelength_px",
    "speed_hz",
    "cycles_per_loop",
    "direction_deg",
    "origin_xy",
}

_COMPLIANCE_REQ = {"class"}
_COMPLIANCE_OPT = {"anchor_part", "layer", "notes"}

_OP_COMMON_REQ = {"id", "kind"}
_OP_COMMON_OPT = {
    "layer",
    "part",
    "segment",
    "target_layer",
    "allow_rigid_override",
    "reason",
    "frames",
    "notes",
}

_CYCLE_REQ = {"offsets"}
_CYCLE_OPT = {"with_children", "collision_policy"}

_SPRING_REQ = {"driver_part", "axis", "omega0", "zeta_rel", "zeta_drag", "gain", "max_disp_px"}
_SPRING_OPT = {
    "hysteresis_px",
    "dt_q_ms",
    "dt_max_ms",
    "p_max",
    "eps_conv_px",
    "trajectory_source",
    "driver_anchor_points",
    "field_ids",
    "events",
    "apply_rigid_shift",
    "with_children",
    "collision_policy",
    "y0",
    "u0",
}

_EVENT_OPT = {
    "trigger_event",
    "offset_ms",
    "time_ms",
    "amp",
    "tau_s",
    "recurrence",
    "pingpong_event_mode",
}

_SHEAR_REQ = {"axis", "anchor_edge", "anchor_lock_lines"}
_SHEAR_OPT = {
    "curve",
    "source_spring_id",
    "field_id",
    "field_gain",
    "frame_q",
    "max_disp_px",
    "slope_clamp",
    "bounds_policy",
    "layer_collision",
    "permitted_occluded_parts",
}

_SQUASH_REQ = {"anchor", "frame_scales"}
_SQUASH_OPT = {
    "preserve_volume",
    "max_scale_delta",
    "bounds_policy",
    "layer_collision",
    "permitted_occluded_parts",
}

_WAVE_REQ = {"axis", "anchor_edge", "anchor_lock_lines", "amplitude_px", "wavelength_px"}
_WAVE_OPT = {
    "speed_hz",
    "cycles_per_loop",
    "phase_rad",
    "field_id",
    "slope_clamp",
    "bounds_policy",
    "layer_collision",
    "permitted_occluded_parts",
}

_MICRO_REQ = {"mode", "ramp_chars"}
_MICRO_OPT = {
    "axis",
    "min_cluster_px",
    "max_pixels_ratio",
    "shift_px",
    "field_id",
    "period_frames",
    "phase_offset",
    "cycles_per_loop",
    "phase_rad",
    "phase_spread_rad",
    "coords",
    "region",
}

_PIVOT_ROTATE_REQ: Set[str] = set()
_PIVOT_ROTATE_OPT = {
    "joint_id",
    "pivot",
    "angle_deg",
    "frame_angles",
    "mode",
    "curve",
    "duty_cycle",
    "cycles_per_loop",
    "phase_rad",
    "angle_step_deg",
    "angle_hysteresis_deg",
    "max_angle_deg",
    "field_id",
    "source_spring_id",
    "field_gain",
    "with_children",
    "layer_collision",
    "collision_policy",
    "permitted_occluded_parts",
    "bounds_policy",
}

_VFX_EMIT_REQ = {"primitive", "colors"}
_VFX_FRAME_KEYS = {
    "primitive",
    "colors",
    "center",
    "radius",
    "r_in",
    "r_out",
    "inner_radius",
    "angle0_deg",
    "angle1_deg",
    "angle_deg",
    "thickness",
    "p0",
    "p1",
    "ctrl",
    "width_px",
    "rays",
    "direction",
    "seed",
    "style",
    "serration",
    "taper_power",
    "count",
    "spread",
    "over",
    "clear_before",
}
_VFX_EMIT_OPT = (_VFX_FRAME_KEYS - _VFX_EMIT_REQ) | {"frame_params"}

_OP_SPECIFIC_REQ = {
    "cycle_driver": _CYCLE_REQ,
    "spring_follow": _SPRING_REQ,
    "anchored_shear": _SHEAR_REQ,
    "squash_stretch": _SQUASH_REQ,
    "wave_ripple": _WAVE_REQ,
    "micro_motion": _MICRO_REQ,
    "pivot_rotate": _PIVOT_ROTATE_REQ,
    "vfx_emit": _VFX_EMIT_REQ,
}
_OP_SPECIFIC_OPT = {
    "cycle_driver": _CYCLE_OPT,
    "spring_follow": _SPRING_OPT,
    "anchored_shear": _SHEAR_OPT,
    "squash_stretch": _SQUASH_OPT,
    "wave_ripple": _WAVE_OPT,
    "micro_motion": _MICRO_OPT,
    "pivot_rotate": _PIVOT_ROTATE_OPT,
    "vfx_emit": _VFX_EMIT_OPT,
}


@dataclass
class MotionEvalContext:
    """Separate evaluation context owning continuous physics state & temporal dependencies.

    Never embedded inside `M1FrameState` or `M2FrameState` raster state.
    """

    plan_path: Optional[str] = None
    plan_sha256: Optional[str] = None
    execution_profile: Optional[str] = None
    spring_states: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    field_samples: Dict[str, List[float]] = field(default_factory=dict)
    deform_stats: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    temporal_dag: Dict[str, List[str]] = field(default_factory=dict)
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    post_validation_findings: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema": "pixelsmith-motion-state/1",
            "plan_path": self.plan_path,
            "plan_sha256": self.plan_sha256,
            "execution_profile": self.execution_profile,
            "spring_states": copy.deepcopy(self.spring_states),
            "field_samples": copy.deepcopy(self.field_samples),
            "deform_stats": copy.deepcopy(self.deform_stats),
            "temporal_dag": {k: list(v) for k, v in sorted(self.temporal_dag.items())},
            "warnings": list(self.warnings),
            "post_validation_findings": list(self.post_validation_findings),
        }


def _part_material_map(visual_plan: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Return mapping `part_id -> surface_class` from `visual_plan.materials`."""
    out: Dict[str, str] = {}
    if not isinstance(visual_plan, dict):
        return out
    mats = visual_plan.get("materials")
    if not isinstance(mats, dict):
        return out
    for _mname, mdef in mats.items():
        if not isinstance(mdef, dict):
            continue
        scls = str(mdef.get("surface_class", "")).strip().lower()
        for pid in mdef.get("assigned_parts") or []:
            if isinstance(pid, str) and pid:
                out[pid] = scls
    return out


_DEFORM_EXEMPT_ROLES = frozenset({"breakdown_smear", "impact_squash", "overshoot"})


def _is_non_identity_scale(val: Any) -> bool:
    if isinstance(val, (list, tuple)) and len(val) == 2:
        return abs(float(val[0]) - 1.0) > 1e-6 or abs(float(val[1]) - 1.0) > 1e-6
    return abs(float(val) - 1.0) > 1e-6


def _op_active_target_frames(op: Dict[str, Any], spec: Any) -> List[str]:
    spec_frames = list(getattr(spec, "frames", []) or [])
    all_fids = [fs.id for fs in spec_frames]
    scoped = [str(f) for f in op["frames"]] if op.get("frames") is not None else all_fids

    if isinstance(op.get("frame_scales"), dict):
        fscales = op["frame_scales"]
        return [fid for fid in scoped if fid in fscales and _is_non_identity_scale(fscales[fid])]
    if isinstance(op.get("frame_q"), dict) and not op.get("source_spring_id") and not op.get("field_id"):
        fq = op["frame_q"]
        return [fid for fid in scoped if fid in fq and int(fq[fid]) != 0]
    if isinstance(op.get("frame_angles"), dict) and not op.get("source_spring_id") and not op.get("field_id"):
        fa = op["frame_angles"]
        return [fid for fid in scoped if fid in fa and abs(float(fa[fid])) > 1e-6]
    if isinstance(op.get("frame_offsets"), dict):
        fo = op["frame_offsets"]
        return [
            fid
            for fid in scoped
            if fid in fo and isinstance(fo[fid], (list, tuple)) and any(abs(float(v)) > 1e-6 for v in fo[fid])
        ]
    return scoped


def _op_exempt_by_frame_roles(op: Dict[str, Any], spec: Optional[Any]) -> bool:
    if spec is None:
        return False
    spec_frames = list(getattr(spec, "frames", []) or [])
    if not spec_frames:
        return False
    role_by_fid = {fs.id: getattr(fs, "role", None) for fs in spec_frames}
    active_fids = _op_active_target_frames(op, spec)
    if not active_fids:
        return False
    return all(role_by_fid.get(fid) in _DEFORM_EXEMPT_ROLES for fid in active_fids)


def check_rigid_material_vetoes(
    plan: Dict[str, Any],
    visual_plan: Optional[Dict[str, Any]],
    *,
    spec: Optional[Any] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Check `visual_plan.materials` hard-rigid vetoes against deformable operators."""
    if visual_plan is None:
        return [], [{
            "check": "material-deform-violation",
            "tier": "tier2_contracts",
            "reason": "no visual_plan.json supplied; cannot verify rigid-material veto compliance",
        }]

    part_mats = _part_material_map(visual_plan)
    part_comp = plan.get("part_compliance")
    comp_map = part_comp if isinstance(part_comp, dict) else {}
    findings: List[Dict[str, Any]] = []
    deform_kinds = {"anchored_shear", "squash_stretch", "wave_ripple"}
    for op in plan.get("operators", []):
        if op.get("kind") not in deform_kinds:
            continue
        target_part = op.get("part")
        if not target_part:
            continue
        scls = part_mats.get(target_part)
        if scls in RIGID_MATERIAL_CLASSES:
            pc_entry = comp_map.get(target_part)
            if isinstance(pc_entry, dict) and pc_entry.get("class") == "articulated_armor":
                continue
            if _op_exempt_by_frame_roles(op, spec):
                continue
            if op.get("allow_rigid_override") is True and str(op.get("reason", "")).strip():
                continue
            findings.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "material-deform-violation",
                "op_id": op.get("id"),
                "part": target_part,
                "surface_class": scls,
                "message": (
                    f"operator {op.get('id')!r} ({op.get('kind')}) targets rigid material part "
                    f"{target_part!r} (surface_class={scls!r}) without allow_rigid_override=true and reason."
                ),
            })
    return findings, []


def _validate_event_dict(
    ev: Any,
    label: str,
    *,
    spec: Optional[Any],
    require_amp: bool,
) -> Dict[str, Any]:
    if not isinstance(ev, dict):
        raise MotionPlanError(f"{label} must be an object", code="invalid-field-type")
    check_closed_keys(ev, set(), _EVENT_OPT | ({"amp", "tau_s"} if require_amp else set()), label, err_cls=MotionPlanError)
    obj = copy.deepcopy(ev)
    has_trig = "trigger_event" in obj and obj["trigger_event"] is not None
    has_time = "time_ms" in obj and obj["time_ms"] is not None
    if not has_trig and not has_time:
        raise MotionPlanError(f"{label} requires 'trigger_event' or 'time_ms'", code="invalid-spec-field")
    if has_trig and (not isinstance(obj["trigger_event"], str) or not obj["trigger_event"].strip()):
        raise MotionPlanError(f"{label}.trigger_event must be non-empty string", code="invalid-field-type")
    if has_time and (not is_num_strict(obj["time_ms"]) or float(obj["time_ms"]) < 0.0):
        raise MotionPlanError(f"{label}.time_ms must be numeric >= 0", code="invalid-spec-field")
    if "offset_ms" in obj and obj["offset_ms"] is not None and not is_num_strict(obj["offset_ms"]):
        raise MotionPlanError(f"{label}.offset_ms must be numeric", code="invalid-field-type")

    if require_amp:
        if "amp" not in obj or not is_num_strict(obj["amp"]):
            raise MotionPlanError(f"{label}.amp must be numeric", code="invalid-field-type")
        if "tau_s" not in obj or not is_num_strict(obj["tau_s"]) or float(obj["tau_s"]) <= 0.0:
            raise MotionPlanError(f"{label}.tau_s must be > 0", code="invalid-spec-field")

    default_rec = "periodic" if (spec is not None and bool(getattr(spec, "loop", False))) else "one_shot"
    rec = obj.get("recurrence", default_rec)
    if rec not in ("periodic", "one_shot"):
        raise MotionPlanError(f"{label}.recurrence must be 'periodic' or 'one_shot' (got {rec!r})", code="invalid-spec-field")
    obj["recurrence"] = rec

    if spec is not None:
        is_loop = bool(getattr(spec, "loop", False))
        if is_loop and rec == "one_shot":
            raise MotionPlanError(
                f"{label}: one_shot event is forbidden on cyclic spec ({getattr(spec, 'name', 'spec')!r})",
                code="oneshot-event-in-cyclic-spec",
            )
        if not is_loop and rec == "periodic":
            raise MotionPlanError(
                f"{label}: periodic event is forbidden on non-looping one-shot spec ({getattr(spec, 'name', 'spec')!r})",
                code="periodic-event-in-oneshot-spec",
            )
        if has_trig:
            known_events = {str(e) for fs in spec.frames for e in getattr(fs, "events", [])}
            if obj["trigger_event"] not in known_events:
                raise MotionPlanError(
                    f"{label}.trigger_event {obj['trigger_event']!r} not found in spec frames (known: {sorted(known_events)})",
                    code="unknown-reference-id",
                )

    pp_mode = obj.get("pingpong_event_mode", "both_passes")
    if pp_mode not in PINGPONG_EVENT_MODES:
        raise MotionPlanError(
            f"{label}.pingpong_event_mode must be one of {PINGPONG_EVENT_MODES}",
            code="invalid-spec-field",
        )
    obj["pingpong_event_mode"] = pp_mode
    return obj


def validate_field_definition(
    raw: Any,
    idx: int,
    *,
    spec: Optional[Any] = None,
    label_prefix: str = "motion_plan.fields",
    err_cls: type[SpecError] = MotionPlanError,
) -> Dict[str, Any]:
    """Canonical validator for one motion field definition (shared by `motion_plan.py` and `scene.py`)."""
    label = f"{label_prefix}[{idx}]"
    check_no_approval_keys(raw, err_cls=err_cls)
    obj = copy.deepcopy(check_closed_keys(raw, _FIELD_REQ, _FIELD_OPT, label, err_cls=err_cls))
    fid = obj["id"]
    kind = obj["kind"]
    if not isinstance(fid, str) or not fid.strip():
        raise err_cls(f"{label}.id must be non-empty string", code="invalid-field-type")
    if kind not in FIELD_KINDS:
        raise err_cls(f"{label}.kind must be one of {FIELD_KINDS} (got {kind!r})", code="invalid-spec-field")
    axis = obj.get("axis", "y" if kind == "gravity" else "x")
    if axis not in ("x", "y"):
        raise err_cls(f"{label}.axis must be 'x' or 'y'", code="invalid-spec-field")
    obj["axis"] = axis
    for nk in ("strength", "gust_amp", "gust_freq_hz", "phase_rad", "wavelength_px", "speed_hz", "direction_deg"):
        if nk in obj and obj[nk] is not None:
            if not is_num_strict(obj[nk]) or not math.isfinite(float(obj[nk])):
                raise err_cls(f"{label}.{nk} must be finite numeric", code="invalid-field-type")
            obj[nk] = float(obj[nk])
    if "wavelength_px" in obj and obj["wavelength_px"] is not None and float(obj["wavelength_px"]) <= 0.0:
        raise err_cls(f"{label}.wavelength_px must be > 0", code="invalid-spec-field")
    if "origin_xy" in obj and obj["origin_xy"] is not None:
        oxy = obj["origin_xy"]
        if (
            not isinstance(oxy, (list, tuple))
            or len(oxy) != 2
            or not all(is_num_strict(v) and math.isfinite(float(v)) for v in oxy)
        ):
            raise err_cls(f"{label}.origin_xy must be [x, y] finite numbers", code="invalid-field-type")
        obj["origin_xy"] = [float(oxy[0]), float(oxy[1])]
    if "cycles_per_loop" in obj and obj["cycles_per_loop"] is not None:
        if not is_int_strict(obj["cycles_per_loop"]) or int(obj["cycles_per_loop"]) < 1:
            raise err_cls(f"{label}.cycles_per_loop must be int >= 1", code="invalid-spec-field")
        obj["cycles_per_loop"] = int(obj["cycles_per_loop"])
    if kind == "impulse":
        if "tau_s" not in obj or not is_num_strict(obj["tau_s"]) or float(obj["tau_s"]) <= 0.0:
            raise err_cls(f"{label} (impulse) requires tau_s > 0", code="invalid-spec-field")
        ev_stub = {
            k: obj[k]
            for k in ("trigger_event", "offset_ms", "time_ms", "tau_s", "recurrence", "pingpong_event_mode")
            if k in obj
        }
        if "strength" in obj and is_num_strict(obj["strength"]):
            ev_stub["amp"] = obj["strength"]
        elif "gust_amp" in obj and is_num_strict(obj["gust_amp"]):
            ev_stub["amp"] = obj["gust_amp"]
        else:
            ev_stub["amp"] = 0.0
        try:
            ev_checked = _validate_event_dict(ev_stub, label, spec=spec, require_amp=True)
        except MotionPlanError as exc:
            if err_cls is MotionPlanError:
                raise
            raise err_cls(str(exc), code=exc.code) from exc
        obj["recurrence"] = ev_checked["recurrence"]
        obj["pingpong_event_mode"] = ev_checked["pingpong_event_mode"]
    return obj


def validate_fields_list(
    raw_fields: Any,
    *,
    spec: Optional[Any] = None,
    label: str = "motion_plan.fields",
    err_cls: type[SpecError] = MotionPlanError,
) -> List[Dict[str, Any]]:
    """Validate a list of canonical field definitions and enforce unique IDs."""
    if not isinstance(raw_fields, list):
        raise err_cls(f"{label} must be a list", code="invalid-field-type")
    seen: Set[str] = set()
    checked: List[Dict[str, Any]] = []
    for idx, fld in enumerate(raw_fields):
        cf = validate_field_definition(fld, idx, spec=spec, label_prefix=label, err_cls=err_cls)
        if cf["id"] in seen:
            raise err_cls(f"duplicate field id {cf['id']!r}", code="invalid-spec-field")
        seen.add(cf["id"])
        checked.append(cf)
    return checked


def _validate_field(raw: Any, idx: int, *, spec: Optional[Any]) -> Dict[str, Any]:
    return validate_field_definition(raw, idx, spec=spec, label_prefix="motion_plan.fields", err_cls=MotionPlanError)


def _check_vfx_req_geom(cfg: Dict[str, Any], ctx_lbl: str) -> None:
    from .vfx_ops import (
        VFX_DUST_STYLES,
        VFX_IMPACT_STYLES,
        VFX_SMEAR_ARC_STYLES,
        VFX_SMEAR_FAN_STYLES,
    )

    prim = cfg.get("primitive")
    req_by_prim = {
        "smear_arc": ("center", "radius", "angle0_deg", "angle1_deg"),
        "smear_fan": ("center", "r_in", "r_out", "angle0_deg", "angle1_deg"),
        "swoosh": ("p0", "p1"),
        "speed_lines": ("p0", "p1"),
        "impact": ("center", "radius"),
        "dust": ("center", "radius"),
    }
    for req_k in req_by_prim.get(str(prim), ()):
        if cfg.get(req_k) is None:
            raise MotionPlanError(
                f"{ctx_lbl} (vfx_emit primitive={prim!r}) missing required {req_k!r}",
                code="invalid-spec-field",
            )
    if prim == "smear_fan" and float(cfg["r_in"]) >= float(cfg["r_out"]):
        raise MotionPlanError(
            f"{ctx_lbl} (smear_fan) requires r_in < r_out",
            code="invalid-spec-field",
        )
    if prim == "smear_arc" and cfg.get("inner_radius") is not None and float(cfg["inner_radius"]) >= float(cfg["radius"]):
        raise MotionPlanError(
            f"{ctx_lbl} (smear_arc) requires inner_radius < radius",
            code="invalid-spec-field",
        )
    style_val = cfg.get("style")
    if style_val is not None:
        valid_styles = {
            "smear_arc": VFX_SMEAR_ARC_STYLES,
            "smear_fan": VFX_SMEAR_FAN_STYLES,
            "impact": VFX_IMPACT_STYLES,
            "dust": VFX_DUST_STYLES,
        }.get(str(prim))
        if valid_styles is None or style_val not in valid_styles:
            raise MotionPlanError(
                f"{ctx_lbl} (vfx_emit primitive={prim!r}) invalid style {style_val!r}",
                code="invalid-spec-field",
            )


def validate_motion_plan(
    raw: Any,
    *,
    spec: Optional[Any] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    anatomy_spec: Optional[Any] = None,
    layers_spec: Optional[Any] = None,
    strict_rigid_veto: bool = True,
) -> Dict[str, Any]:
    """Validate and normalize a closed `pixelsmith-motion-plan/1` specification."""
    check_no_approval_keys(raw, err_cls=MotionPlanError)
    obj = copy.deepcopy(check_closed_keys(raw, _TOP_REQ, _TOP_OPT, "motion_plan.json", err_cls=MotionPlanError))

    if obj["schema"] != MOTION_PLAN_SCHEMA:
        raise MotionPlanError(
            f"motion_plan.schema must be {MOTION_PLAN_SCHEMA!r} (got {obj['schema']!r})",
            code="invalid-spec-field",
        )
    if obj["execution_profile"] not in EXECUTION_PROFILES:
        raise MotionPlanError(
            f"execution_profile must be one of {EXECUTION_PROFILES} (got {obj['execution_profile']!r})",
            code="invalid-spec-field",
        )

    if "motion_layers" in obj and obj["motion_layers"] is not None:
        ml = obj["motion_layers"]
        if not isinstance(ml, list) or not ml or any(x not in MOTION_LAYERS for x in ml):
            raise MotionPlanError(
                f"motion_layers must be non-empty list subset of {MOTION_LAYERS}",
                code="invalid-spec-field",
            )

    if "part_compliance" in obj and obj["part_compliance"] is not None:
        pc = obj["part_compliance"]
        if not isinstance(pc, dict):
            raise MotionPlanError("part_compliance must be an object", code="invalid-field-type")
        for pid, cdef in pc.items():
            cobj = check_closed_keys(
                cdef, _COMPLIANCE_REQ, _COMPLIANCE_OPT, f"part_compliance.{pid}", err_cls=MotionPlanError
            )
            if cobj["class"] not in COMPLIANCE_CLASSES:
                raise MotionPlanError(
                    f"part_compliance.{pid}.class must be one of {COMPLIANCE_CLASSES}",
                    code="invalid-spec-field",
                )
            if anatomy_spec is not None and pid not in anatomy_spec.parts:
                raise MotionPlanError(
                    f"part_compliance references unknown anatomy part {pid!r}",
                    code="unknown-reference-id",
                )

    field_ids: Set[str] = set()
    if "fields" in obj and obj["fields"] is not None:
        checked_fields = validate_fields_list(
            obj["fields"], spec=spec, label="motion_plan.fields", err_cls=MotionPlanError
        )
        field_ids = {cf["id"] for cf in checked_fields}
        obj["fields"] = checked_fields

    if "skip_primary_ops_on_frames" in obj and obj["skip_primary_ops_on_frames"] is not None:
        sk = obj["skip_primary_ops_on_frames"]
        if not isinstance(sk, dict):
            raise MotionPlanError("skip_primary_ops_on_frames must be an object", code="invalid-field-type")
        valid_fids = {fs.id for fs in spec.frames} if spec is not None else None
        for fid, plist in sk.items():
            if valid_fids is not None and fid not in valid_fids:
                raise MotionPlanError(
                    f"skip_primary_ops_on_frames references unknown frame {fid!r}",
                    code="unknown-reference-id",
                )
            if not isinstance(plist, list) or any(not isinstance(x, str) or not x for x in plist):
                raise MotionPlanError(
                    f"skip_primary_ops_on_frames[{fid!r}] must be a list of part ids",
                    code="invalid-field-type",
                )

    if not isinstance(obj["operators"], list):
        raise MotionPlanError("motion_plan.operators must be a list", code="invalid-field-type")

    op_ids: Set[str] = set()
    spring_ids: Set[str] = set()
    known_parts = set(anatomy_spec.parts) if anatomy_spec is not None else None
    known_layers = {ld.id for ld in layers_spec.layers} if layers_spec is not None else None
    known_fids = {fs.id for fs in spec.frames} if spec is not None else None

    norm_ops: List[Dict[str, Any]] = []
    for idx, raw_op in enumerate(obj["operators"]):
        label = f"motion_plan.operators[{idx}]"
        check_no_approval_keys(raw_op, err_cls=MotionPlanError)
        if not isinstance(raw_op, dict) or "kind" not in raw_op:
            raise MotionPlanError(f"{label} must be an object with 'kind'", code="invalid-field-type")
        kind = raw_op["kind"]
        if kind not in OPERATOR_KINDS:
            raise MotionPlanError(f"{label}.kind must be one of {OPERATOR_KINDS} (got {kind!r})", code="invalid-spec-field")

        req = _OP_COMMON_REQ | _OP_SPECIFIC_REQ[kind]
        opt = _OP_COMMON_OPT | _OP_SPECIFIC_OPT[kind]
        op = copy.deepcopy(check_closed_keys(raw_op, req, opt, label, err_cls=MotionPlanError))

        oid = op["id"]
        if not isinstance(oid, str) or not oid.strip():
            raise MotionPlanError(f"{label}.id must be a non-empty string", code="invalid-field-type")
        if oid in op_ids:
            raise MotionPlanError(f"duplicate operator id {oid!r}", code="invalid-spec-field")
        op_ids.add(oid)

        if op.get("layer") is not None and op["layer"] not in MOTION_LAYERS:
            raise MotionPlanError(f"{label}.layer must be one of {MOTION_LAYERS}", code="invalid-spec-field")
        if op.get("part") is not None and known_parts is not None and op["part"] not in known_parts:
            raise MotionPlanError(f"{label}.part {op['part']!r} not in anatomy.json", code="unknown-reference-id")
        if op.get("target_layer") is not None and known_layers is not None and op["target_layer"] not in known_layers:
            raise MotionPlanError(
                f"{label}.target_layer {op['target_layer']!r} not in layers.json",
                code="unknown-reference-id",
            )
        if op.get("frames") is not None:
            if not isinstance(op["frames"], list) or any(not isinstance(f, str) for f in op["frames"]):
                raise MotionPlanError(f"{label}.frames must be a list of frame ids", code="invalid-field-type")
            if known_fids is not None:
                for fid in op["frames"]:
                    if fid not in known_fids:
                        raise MotionPlanError(f"{label}.frames references unknown frame {fid!r}", code="unknown-reference-id")

        if kind == "cycle_driver":
            offsets = op["offsets"]
            if not isinstance(offsets, dict) or not offsets:
                raise MotionPlanError(f"{label}.offsets must be a non-empty frame->[dx,dy] map", code="invalid-spec-field")
            for fid, vec in offsets.items():
                if known_fids is not None and fid not in known_fids:
                    raise MotionPlanError(f"{label}.offsets unknown frame {fid!r}", code="unknown-reference-id")
                if not isinstance(vec, list) or len(vec) != 2 or not all(is_int_strict(v) for v in vec):
                    raise MotionPlanError(f"{label}.offsets[{fid!r}] must be [dx, dy] ints", code="invalid-field-type")

        elif kind == "spring_follow":
            spring_ids.add(oid)
            if op["axis"] not in ("x", "y"):
                raise MotionPlanError(f"{label}.axis must be 'x' or 'y'", code="invalid-spec-field")
            if not is_num_strict(op["omega0"]) or not (1.0 <= float(op["omega0"]) <= 60.0):
                raise MotionPlanError(f"{label}.omega0 must be in [1.0, 60.0]", code="invalid-spec-field")
            for dk in ("zeta_rel", "zeta_drag"):
                if not is_num_strict(op[dk]) or float(op[dk]) < 0.0:
                    raise MotionPlanError(f"{label}.{dk} must be >= 0", code="invalid-spec-field")
            if spec is not None and bool(getattr(spec, "loop", False)):
                if float(op["zeta_rel"]) + float(op["zeta_drag"]) < 0.05:
                    raise MotionPlanError(
                        f"{label}: cyclic loop requires zeta_rel + zeta_drag >= 0.05",
                        code="invalid-spec-field",
                    )
            if not is_num_strict(op["gain"]) or float(op["gain"]) <= 0.0:
                raise MotionPlanError(f"{label}.gain must be > 0", code="invalid-spec-field")
            if not is_int_strict(op["max_disp_px"]) or int(op["max_disp_px"]) < 1:
                raise MotionPlanError(f"{label}.max_disp_px must be int >= 1", code="invalid-spec-field")
            h_val = float(op.get("hysteresis_px", 0.25))
            if not is_num_strict(op.get("hysteresis_px", 0.25)) or not (0.0 <= h_val <= 0.45):
                raise MotionPlanError(f"{label}.hysteresis_px must be in [0.0, 0.45]", code="invalid-spec-field")
            op["hysteresis_px"] = h_val
            dt_q = op.get("dt_q_ms", 5.0)
            if dt_q is not None and (not is_num_strict(dt_q) or float(dt_q) <= 0.0):
                raise MotionPlanError(f"{label}.dt_q_ms must be > 0 or null", code="invalid-spec-field")
            op["dt_q_ms"] = float(dt_q) if dt_q is not None else None
            dt_max = float(op.get("dt_max_ms", 5.0))
            if not is_num_strict(op.get("dt_max_ms", 5.0)) or not (0.0 < dt_max <= 10.0):
                raise MotionPlanError(f"{label}.dt_max_ms must be in (0.0, 10.0]", code="invalid-spec-field")
            op["dt_max_ms"] = dt_max
            tsrc = op.get("trajectory_source", "auto")
            if tsrc not in TRAJECTORY_SOURCES:
                raise MotionPlanError(f"{label}.trajectory_source must be one of {TRAJECTORY_SOURCES}", code="invalid-spec-field")
            op["trajectory_source"] = tsrc
            for rfid in op.get("field_ids") or []:
                if rfid not in field_ids:
                    raise MotionPlanError(f"{label}.field_ids references unknown field {rfid!r}", code="unknown-reference-id")
            if "events" in op and op["events"] is not None:
                if not isinstance(op["events"], list):
                    raise MotionPlanError(f"{label}.events must be a list", code="invalid-field-type")
                op["events"] = [
                    _validate_event_dict(ev, f"{label}.events[{ei}]", spec=spec, require_amp=True)
                    for ei, ev in enumerate(op["events"])
                ]

        elif kind == "anchored_shear":
            if op["axis"] not in ("x", "y"):
                raise MotionPlanError(
                    f"{label}.axis must be 'x' or 'y' (biaxial 2D shear rejected)",
                    code="invalid-spec-field",
                )
            valid_edges = ("top", "bottom") if op["axis"] == "x" else ("left", "right")
            if op["anchor_edge"] not in valid_edges:
                raise MotionPlanError(
                    f"{label}.anchor_edge must be one of {valid_edges} for axis={op['axis']!r}",
                    code="invalid-spec-field",
                )
            if not is_int_strict(op["anchor_lock_lines"]) or int(op["anchor_lock_lines"]) < 1:
                raise MotionPlanError(f"{label}.anchor_lock_lines must be int >= 1", code="invalid-spec-field")
            if op.get("curve", "quadratic") not in ("linear", "quadratic"):
                raise MotionPlanError(f"{label}.curve must be 'linear' or 'quadratic'", code="invalid-spec-field")
            op.setdefault("curve", "quadratic")
            if op.get("bounds_policy", "error") not in ("error", "clip"):
                raise MotionPlanError(f"{label}.bounds_policy must be 'error' or 'clip'", code="invalid-spec-field")
            op.setdefault("bounds_policy", "error")
            if op.get("layer_collision", "forbid") not in ("forbid", "under", "over"):
                raise MotionPlanError(f"{label}.layer_collision must be 'forbid', 'under', or 'over'", code="invalid-spec-field")
            op.setdefault("layer_collision", "forbid")
            op.setdefault("slope_clamp", 1)
            if op.get("source_spring_id") is not None and op["source_spring_id"] not in spring_ids:
                raise MotionPlanError(
                    f"{label}.source_spring_id {op['source_spring_id']!r} must reference an earlier spring_follow op",
                    code="unknown-reference-id",
                )
            if op.get("field_id") is not None and op["field_id"] not in field_ids:
                raise MotionPlanError(f"{label}.field_id references unknown field {op['field_id']!r}", code="unknown-reference-id")

        elif kind == "squash_stretch":
            if op["anchor"] not in ("bottom", "top", "center"):
                raise MotionPlanError(f"{label}.anchor must be 'bottom', 'top', or 'center'", code="invalid-spec-field")
            fscales = op["frame_scales"]
            if not isinstance(fscales, dict) or not fscales:
                raise MotionPlanError(f"{label}.frame_scales must be a non-empty frame->scale map", code="invalid-spec-field")
            for fid, scv in fscales.items():
                if known_fids is not None and fid not in known_fids:
                    raise MotionPlanError(f"{label}.frame_scales unknown frame {fid!r}", code="unknown-reference-id")
                if isinstance(scv, list):
                    if len(scv) != 2 or not all(is_num_strict(x) and float(x) > 0.0 for x in scv):
                        raise MotionPlanError(f"{label}.frame_scales[{fid!r}] list must be [sx, sy] > 0", code="invalid-spec-field")
                elif not is_num_strict(scv) or float(scv) <= 0.0:
                    raise MotionPlanError(f"{label}.frame_scales[{fid!r}] must be numeric > 0 or [sx, sy]", code="invalid-spec-field")
            op.setdefault("preserve_volume", True)
            op.setdefault("bounds_policy", "error")
            op.setdefault("layer_collision", "forbid")

        elif kind == "wave_ripple":
            if op["axis"] not in ("x", "y"):
                raise MotionPlanError(f"{label}.axis must be 'x' or 'y'", code="invalid-spec-field")
            valid_edges = ("top", "bottom") if op["axis"] == "x" else ("left", "right")
            if op["anchor_edge"] not in valid_edges:
                raise MotionPlanError(f"{label}.anchor_edge must be one of {valid_edges}", code="invalid-spec-field")
            if not is_int_strict(op["anchor_lock_lines"]) or int(op["anchor_lock_lines"]) < 1:
                raise MotionPlanError(f"{label}.anchor_lock_lines must be int >= 1", code="invalid-spec-field")
            if not is_num_strict(op["amplitude_px"]) or float(op["amplitude_px"]) < 0.0:
                raise MotionPlanError(f"{label}.amplitude_px must be >= 0", code="invalid-spec-field")
            if not is_num_strict(op["wavelength_px"]) or float(op["wavelength_px"]) <= 0.0:
                raise MotionPlanError(f"{label}.wavelength_px must be > 0", code="invalid-spec-field")
            if "cycles_per_loop" in op and op["cycles_per_loop"] is not None:
                if not is_int_strict(op["cycles_per_loop"]) or int(op["cycles_per_loop"]) < 1:
                    raise MotionPlanError(f"{label}.cycles_per_loop must be int >= 1", code="invalid-spec-field")
            if op.get("field_id") is not None and op["field_id"] not in field_ids:
                raise MotionPlanError(f"{label}.field_id unknown field {op['field_id']!r}", code="unknown-reference-id")
            op.setdefault("slope_clamp", 1)
            op.setdefault("bounds_policy", "error")
            op.setdefault("layer_collision", "forbid")

        elif kind == "micro_motion":
            if op["mode"] not in MICRO_MODES:
                raise MotionPlanError(f"{label}.mode must be one of {MICRO_MODES}", code="invalid-spec-field")
            rc = op["ramp_chars"]
            if not isinstance(rc, list) or len(rc) < 2 or any(not isinstance(c, str) or len(c) != 1 for c in rc):
                raise MotionPlanError(f"{label}.ramp_chars must be list of >=2 single-char palette symbols", code="invalid-spec-field")
            if op.get("field_id") is not None and op["field_id"] not in field_ids:
                raise MotionPlanError(f"{label}.field_id unknown field {op['field_id']!r}", code="unknown-reference-id")
            if "cycles_per_loop" in op and op["cycles_per_loop"] is not None:
                if not is_int_strict(op["cycles_per_loop"]) or int(op["cycles_per_loop"]) < 1:
                    raise MotionPlanError(f"{label}.cycles_per_loop must be int >= 1", code="invalid-spec-field")
            if "phase_rad" in op and op["phase_rad"] is not None:
                if not is_num_strict(op["phase_rad"]):
                    raise MotionPlanError(f"{label}.phase_rad must be numeric", code="invalid-field-type")
            if "phase_spread_rad" in op and op["phase_spread_rad"] is not None:
                if not is_num_strict(op["phase_spread_rad"]) or float(op["phase_spread_rad"]) < 0.0:
                    raise MotionPlanError(f"{label}.phase_spread_rad must be numeric >= 0.0", code="invalid-spec-field")
            if "coords" in op and op["coords"] is not None:
                coords = op["coords"]
                if not isinstance(coords, list):
                    raise MotionPlanError(f"{label}.coords must be a list of [x, y] ints", code="invalid-field-type")
                for ci, pt in enumerate(coords):
                    if not isinstance(pt, (list, tuple)) or len(pt) != 2 or not all(is_int_strict(v) for v in pt):
                        raise MotionPlanError(f"{label}.coords[{ci}] must be [x, y] ints", code="invalid-field-type")
                    if int(pt[0]) < 0 or int(pt[1]) < 0:
                        raise MotionPlanError(
                            f"{label}.coords[{ci}]={list(pt)} must have x >= 0 and y >= 0",
                            code="coord-out-of-bounds",
                        )
            if "region" in op and op["region"] is not None:
                validate_mask_spec_structure(op["region"], label=f"{label}.region", err_cls=MotionPlanError)
            op.setdefault("axis", "x")
            op.setdefault("min_cluster_px", 4)
            op.setdefault("max_pixels_ratio", 0.15)
            op.setdefault("shift_px", 1)
            op.setdefault("period_frames", 2)
            op.setdefault("phase_offset", 0)

        elif kind == "pivot_rotate":
            if op.get("segment") is not None and layers_spec is not None and op["segment"] not in layers_spec.segments:
                raise MotionPlanError(
                    f"{label}.segment {op['segment']!r} not in layers.json",
                    code="unknown-reference-id",
                )
            if op.get("joint_id") is not None:
                if not isinstance(op["joint_id"], str) or not op["joint_id"].strip():
                    raise MotionPlanError(f"{label}.joint_id must be a non-empty string", code="invalid-field-type")
                if anatomy_spec is not None and op["joint_id"] not in anatomy_spec.joints:
                    raise MotionPlanError(
                        f"{label}.joint_id references unknown joint {op['joint_id']!r}",
                        code="unknown-reference-id",
                    )
            if "pivot" in op and op["pivot"] is not None:
                pv = op["pivot"]
                if isinstance(pv, str):
                    if pv != "center" and anatomy_spec is not None and pv not in anatomy_spec.joints:
                        raise MotionPlanError(
                            f"{label}.pivot {pv!r} must be 'center', [x, y], or a valid joint_id",
                            code="unknown-reference-id",
                        )
                elif isinstance(pv, (list, tuple)):
                    if len(pv) != 2 or not all(is_num_strict(v) and math.isfinite(float(v)) for v in pv):
                        raise MotionPlanError(f"{label}.pivot coordinates must be [x, y] finite numbers", code="invalid-field-type")
                    op["pivot"] = [float(pv[0]), float(pv[1])]
                else:
                    raise MotionPlanError(f"{label}.pivot must be [x, y], 'center', or joint_id", code="invalid-field-type")

            has_driver = any(op.get(k) is not None for k in ("frame_angles", "angle_deg", "source_spring_id", "field_id"))
            if not has_driver:
                raise MotionPlanError(
                    f"{label} (pivot_rotate) requires frame_angles, angle_deg, source_spring_id, or field_id",
                    code="invalid-spec-field",
                )
            if op.get("frame_angles") is not None:
                fa = op["frame_angles"]
                if not isinstance(fa, dict) or not fa:
                    raise MotionPlanError(f"{label}.frame_angles must be a non-empty frame->deg map", code="invalid-spec-field")
                for fid, deg_v in fa.items():
                    if known_fids is not None and fid not in known_fids:
                        raise MotionPlanError(f"{label}.frame_angles unknown frame {fid!r}", code="unknown-reference-id")
                    if not is_num_strict(deg_v) or not math.isfinite(float(deg_v)):
                        raise MotionPlanError(f"{label}.frame_angles[{fid!r}] must be a finite number", code="invalid-field-type")
            if op.get("angle_deg") is not None:
                if not is_num_strict(op["angle_deg"]) or not math.isfinite(float(op["angle_deg"])):
                    raise MotionPlanError(f"{label}.angle_deg must be a finite number", code="invalid-field-type")
            if op.get("max_angle_deg") is not None:
                if not is_num_strict(op["max_angle_deg"]) or float(op["max_angle_deg"]) <= 0.0:
                    raise MotionPlanError(f"{label}.max_angle_deg must be > 0", code="invalid-spec-field")
            if op.get("mode", "oscillate") not in ("oscillate", "spin", "explicit"):
                raise MotionPlanError(f"{label}.mode must be 'oscillate', 'spin', or 'explicit'", code="invalid-spec-field")
            if op.get("curve", "sine") not in ("sine", "triangle", "step", "ease_in_out"):
                raise MotionPlanError(f"{label}.curve must be 'sine', 'triangle', 'step', or 'ease_in_out'", code="invalid-spec-field")
            dc = op.get("duty_cycle", 0.5)
            if not is_num_strict(dc) or not (0.0 < float(dc) < 1.0):
                raise MotionPlanError(f"{label}.duty_cycle must be in (0.0, 1.0)", code="invalid-spec-field")
            cyc = op.get("cycles_per_loop", 1)
            if not is_int_strict(cyc) or int(cyc) < 1:
                raise MotionPlanError(f"{label}.cycles_per_loop must be int >= 1", code="invalid-spec-field")
            if op.get("phase_rad") is not None and (not is_num_strict(op["phase_rad"]) or not math.isfinite(float(op["phase_rad"]))):
                raise MotionPlanError(f"{label}.phase_rad must be finite numeric", code="invalid-field-type")
            if op.get("angle_step_deg") is not None:
                sd = op["angle_step_deg"]
                if not is_num_strict(sd) or float(sd) <= 0.0:
                    raise MotionPlanError(f"{label}.angle_step_deg must be > 0", code="invalid-spec-field")
                if op.get("angle_hysteresis_deg") is not None:
                    hd = op["angle_hysteresis_deg"]
                    if not is_num_strict(hd) or not (0.0 <= float(hd) < 0.5 * float(sd)):
                        raise MotionPlanError(
                            f"{label}.angle_hysteresis_deg must be in [0.0, 0.5 * angle_step_deg)",
                            code="invalid-spec-field",
                        )
            elif op.get("angle_hysteresis_deg") is not None:
                hd = op["angle_hysteresis_deg"]
                if not is_num_strict(hd) or not (0.0 <= float(hd) < 0.5):
                    raise MotionPlanError(
                        f"{label}.angle_hysteresis_deg without angle_step_deg must be in [0.0, 0.5)",
                        code="invalid-spec-field",
                    )
                op["angle_step_deg"] = 1.0
            if op.get("source_spring_id") is not None and op["source_spring_id"] not in spring_ids:
                raise MotionPlanError(
                    f"{label}.source_spring_id {op['source_spring_id']!r} must reference an earlier spring_follow op",
                    code="unknown-reference-id",
                )
            if op.get("field_id") is not None and op["field_id"] not in field_ids:
                raise MotionPlanError(f"{label}.field_id references unknown field {op['field_id']!r}", code="unknown-reference-id")
            col_pol = op.get("layer_collision") or op.get("collision_policy") or "forbid"
            if col_pol not in ("forbid", "under", "over"):
                raise MotionPlanError(f"{label}.layer_collision must be 'forbid', 'under', or 'over'", code="invalid-spec-field")
            if op.get("bounds_policy", "error") not in ("error", "clip"):
                raise MotionPlanError(f"{label}.bounds_policy must be 'error' or 'clip'", code="invalid-spec-field")
            op.setdefault("with_children", False)
            op["layer_collision"] = col_pol
            op.setdefault("bounds_policy", "error")
            op.setdefault("curve", "sine")

        elif kind == "vfx_emit":
            if op.get("segment") is not None and layers_spec is not None and op["segment"] not in layers_spec.segments:
                raise MotionPlanError(
                    f"{label}.segment {op['segment']!r} not in layers.json",
                    code="unknown-reference-id",
                )
            if layers_spec is not None and anatomy_spec is not None:
                cands = list(layers_spec.segments.values())
                if op.get("target_layer") is not None:
                    cands = [s for s in cands if s.layer == op["target_layer"]]
                if op.get("part") is not None:
                    cands = [s for s in cands if s.part == op["part"]]
                if op.get("segment") is not None:
                    cands = [s for s in cands if s.id == op["segment"]]
                has_t = any(op.get(k) is not None for k in ("target_layer", "part", "segment"))
                if has_t and not cands:
                    raise MotionPlanError(f"{label}: no segment matches target layer/part/segment", code="invalid-spec-field")
                eph_c = [s for s in cands if s.ephemeral_vfx or anatomy_spec.parts[s.part].ephemeral_vfx]
                if not eph_c:
                    raise MotionPlanError(
                        f"{label} (vfx_emit): target must be a segment/part declared with ephemeral_vfx=true",
                        code="non-ephemeral-vfx-target",
                    )
            elif anatomy_spec is not None:
                if op.get("part") is not None:
                    if not anatomy_spec.parts[op["part"]].ephemeral_vfx:
                        raise MotionPlanError(
                            f"{label} (vfx_emit): part {op['part']!r} is not declared with ephemeral_vfx=true",
                            code="non-ephemeral-vfx-target",
                        )
                elif not any(p.ephemeral_vfx for p in anatomy_spec.parts.values()):
                    raise MotionPlanError(
                        f"{label} (vfx_emit): requires an anatomy part declared with ephemeral_vfx=true",
                        code="missing-ephemeral-vfx-target",
                    )

            def _validate_vfx_fields(cfg: Dict[str, Any], ctx_lbl: str) -> None:
                if "primitive" in cfg and cfg["primitive"] not in VFX_PRIMITIVES:
                    raise MotionPlanError(f"{ctx_lbl}.primitive must be one of {VFX_PRIMITIVES}", code="invalid-spec-field")
                if "colors" in cfg:
                    cols = cfg["colors"]
                    if not isinstance(cols, list) or not cols:
                        raise MotionPlanError(f"{ctx_lbl}.colors must be a non-empty list", code="invalid-spec-field")
                    for ci, cv in enumerate(cols):
                        if isinstance(cv, str):
                            if len(cv) != 1 or cv in (".", "~") or CHARSET.find(cv) < 0:
                                raise MotionPlanError(f"{ctx_lbl}.colors[{ci}] invalid palette char {cv!r}", code="invalid-spec-field")
                        elif is_int_strict(cv):
                            if int(cv) < 0:
                                raise MotionPlanError(f"{ctx_lbl}.colors[{ci}] must be >= 0", code="invalid-spec-field")
                        else:
                            raise MotionPlanError(f"{ctx_lbl}.colors[{ci}] must be palette char or int", code="invalid-field-type")
                for pk in ("center", "p0", "p1", "ctrl"):
                    if pk in cfg and cfg[pk] is not None:
                        pt = cfg[pk]
                        if not isinstance(pt, (list, tuple)) or len(pt) != 2 or not all(is_num_strict(v) and math.isfinite(float(v)) for v in pt):
                            raise MotionPlanError(f"{ctx_lbl}.{pk} must be [x, y] finite numbers", code="invalid-field-type")
                for pk in ("radius", "r_out", "taper_power"):
                    if pk in cfg and cfg[pk] is not None:
                        if not is_num_strict(cfg[pk]) or not math.isfinite(float(cfg[pk])) or float(cfg[pk]) <= 0.0:
                            raise MotionPlanError(f"{ctx_lbl}.{pk} must be > 0", code="invalid-spec-field")
                for nk in ("r_in", "inner_radius", "spread"):
                    if nk in cfg and cfg[nk] is not None:
                        if not is_num_strict(cfg[nk]) or not math.isfinite(float(cfg[nk])) or float(cfg[nk]) < 0.0:
                            raise MotionPlanError(f"{ctx_lbl}.{nk} must be >= 0", code="invalid-spec-field")
                for ak in ("angle0_deg", "angle1_deg", "angle_deg"):
                    if ak in cfg and cfg[ak] is not None:
                        if not is_num_strict(cfg[ak]) or not math.isfinite(float(cfg[ak])):
                            raise MotionPlanError(f"{ctx_lbl}.{ak} must be finite number", code="invalid-field-type")
                for ik in ("thickness", "width_px", "rays", "serration", "count"):
                    if ik in cfg and cfg[ik] is not None:
                        if not is_int_strict(cfg[ik]) or int(cfg[ik]) < 1:
                            raise MotionPlanError(f"{ctx_lbl}.{ik} must be int >= 1", code="invalid-spec-field")
                if "style" in cfg and cfg["style"] is not None and not isinstance(cfg["style"], str):
                    raise MotionPlanError(f"{ctx_lbl}.style must be string", code="invalid-field-type")
                if "direction" in cfg and cfg["direction"] is not None:
                    if cfg["direction"] not in VFX_DUST_DIRECTIONS:
                        raise MotionPlanError(f"{ctx_lbl}.direction must be one of {VFX_DUST_DIRECTIONS}", code="invalid-spec-field")
                if "seed" in cfg and cfg["seed"] is not None and not is_int_strict(cfg["seed"]):
                    raise MotionPlanError(f"{ctx_lbl}.seed must be int", code="invalid-field-type")
                for bk in ("over", "clear_before"):
                    if bk in cfg and cfg[bk] is not None and not isinstance(cfg[bk], bool):
                        raise MotionPlanError(f"{ctx_lbl}.{bk} must be bool", code="invalid-field-type")

            _validate_vfx_fields(op, label)
            fparams = op.get("frame_params")
            if fparams is not None:
                if not isinstance(fparams, dict) or not fparams:
                    raise MotionPlanError(f"{label}.frame_params must be a non-empty object", code="invalid-spec-field")
                for fid_fp, fp_obj in fparams.items():
                    if known_fids is not None and fid_fp not in known_fids:
                        raise MotionPlanError(f"{label}.frame_params unknown frame {fid_fp!r}", code="unknown-reference-id")
                    fp_checked = check_closed_keys(fp_obj, set(), _VFX_FRAME_KEYS, f"{label}.frame_params[{fid_fp!r}]", err_cls=MotionPlanError)
                    _validate_vfx_fields(fp_checked, f"{label}.frame_params[{fid_fp!r}]")
                    merged = {**op, **fp_checked}
                    _check_vfx_req_geom(merged, f"{label}.frame_params[{fid_fp!r}]")
            else:
                _check_vfx_req_geom(op, label)

        norm_ops.append(op)

    obj["operators"] = norm_ops

    if strict_rigid_veto and visual_plan is not None:
        veto_f, _ = check_rigid_material_vetoes(obj, visual_plan, spec=spec)
        if veto_f:
            raise MotionPlanError(veto_f[0]["message"], code="material-deform-violation")

    return obj


def load_motion_plan(
    path: str | Path,
    *,
    spec: Optional[Any] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    anatomy_spec: Optional[Any] = None,
    layers_spec: Optional[Any] = None,
    strict_rigid_veto: bool = True,
) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise MotionPlanError(f"motion plan not found: {p}", code="missing-referenced-file")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MotionPlanError(f"{p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    return validate_motion_plan(
        raw,
        spec=spec,
        visual_plan=visual_plan,
        anatomy_spec=anatomy_spec,
        layers_spec=layers_spec,
        strict_rigid_veto=strict_rigid_veto,
    )


def save_motion_plan(plan: Dict[str, Any], out_path: str | Path) -> Path:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return p


def motion_plan_sha256(path: str | Path) -> str:
    p = Path(path)
    raw = json.loads(p.read_text(encoding="utf-8"))
    canon = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canon).hexdigest()
