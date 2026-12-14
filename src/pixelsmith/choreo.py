"""Wave 4 (WP4.1) — Native Choreography V1 Engine (`pixelsmith-choreography/1`).

Enforces frozen V1 constraints:
  - Closed schema `pixelsmith-choreography/1` (zero `"approved"`/`"approval*"` keys).
  - Preserved V1 phase vocabulary ONLY — explicitly rejects `"impact"` / `"Impact"` as a
    phase enum value or schema key (hit-stop stays in `spec.json` events + `duration_ms`).
  - Hybrid discrete pixel motion default (rigid integer translation + localized discrete
    pixel poses; zero automatic rotation, warping, or motion blur).
  - Action-specific motion contracts (`slash`, `thrust`, `claw_swipe`, `attack_hero`,
    `attack_enemy`, `idle`, `walk`, `run`, `jump`, `hurt`, `death`, `power_up`,
    `stoic_cast`, `custom`) so thrusts never require slash arcs and stoic casts never
    require torso lean.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .anatomy import (
    AnatomySpec,
    SpecError,
    check_closed_keys,
    check_no_approval_keys,
    is_int_strict,
    is_num_strict,
    load_anatomy,
)
from .anim import AnimSpec, ResolvedFrame
from .qa import check_grip_contracts, evaluate_whole_body_and_action_qa

CHOREO_SCHEMA = "pixelsmith-choreography/1"

V1_PHASES = frozenset({
    # Action phases (V1)
    "neutral",
    "anticipation",
    "strike",
    "follow_through",
    "recovery",
    # Jump / aerial phases (V1)
    "takeoff",
    "apex",
    "fall",
    "land",
    # Cyclic / locomotion / breathing phases (V1)
    "contact",
    "down",
    "passing",
    "up",
    "inhale",
    "peak",
    "exhale",
    "settle",
})

ACTION_CLASSES = frozenset({
    "slash",
    "thrust",
    "claw_swipe",
    "attack_hero",
    "attack_enemy",
    "idle",
    "walk",
    "run",
    "jump",
    "hurt",
    "death",
    "power_up",
    "stoic_cast",
    "custom",
})

TRAJECTORY_KINDS = frozenset({"arc", "linear", "oscillatory", "minimal"})

PART_ROLES = frozenset({
    "primary_driver",
    "supporting",
    "counterbalance",
    "secondary_lag",
    "pinned_anchor",
    "quiet",
})

_TOP_REQ = {"schema", "spec", "anatomy", "action_class", "motion_contract", "part_roles", "beats"}
_TOP_OPT = {"layers", "visual_plan", "motion_mode", "notes"}

_MC_REQ = {"trajectory_kind"}
_MC_OPT = {
    "expected_key_iou_max",
    "body_participation_min",
    "grip_contacts",
    "off_action_quiet_parts",
    "off_action_max_px",
    "vfx_layers",
    "notes",
}

_BEAT_REQ = {"frame_id", "phase"}
_BEAT_OPT = {"drivers", "supporting", "secondary_lag", "intent", "hold_emphasis"}

_ACTION_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "slash": {
        "trajectory_kind": "arc",
        "expected_key_iou_max": 0.90,
        "body_participation_min": 0.50,
    },
    "claw_swipe": {
        "trajectory_kind": "arc",
        "expected_key_iou_max": 0.92,
        "body_participation_min": 0.50,
    },
    "thrust": {
        "trajectory_kind": "linear",
        "expected_key_iou_max": 0.93,
        "body_participation_min": 0.35,
    },
    "idle": {
        "trajectory_kind": "oscillatory",
        "expected_key_iou_max": 0.99,
        "body_participation_min": 0.0,
    },
    "walk": {
        "trajectory_kind": "oscillatory",
        "expected_key_iou_max": 0.96,
        "body_participation_min": 0.40,
    },
    "run": {
        "trajectory_kind": "oscillatory",
        "expected_key_iou_max": 0.94,
        "body_participation_min": 0.50,
    },
    "hurt": {
        "trajectory_kind": "linear",
        "expected_key_iou_max": 0.94,
        "body_participation_min": 0.50,
    },
    "death": {
        "trajectory_kind": "arc",
        "expected_key_iou_max": 0.88,
        "body_participation_min": 0.60,
    },
    "attack_hero": {
        "trajectory_kind": "arc",
        "expected_key_iou_max": 0.90,
        "body_participation_min": 0.50,
    },
    "attack_enemy": {
        "trajectory_kind": "arc",
        "expected_key_iou_max": 0.88,
        "body_participation_min": 0.55,
    },
    "jump": {
        "trajectory_kind": "arc",
        "expected_key_iou_max": 0.90,
        "body_participation_min": 0.50,
    },
    "power_up": {
        "trajectory_kind": "oscillatory",
        "expected_key_iou_max": 0.94,
        "body_participation_min": 0.35,
    },
    "stoic_cast": {
        "trajectory_kind": "minimal",
        "expected_key_iou_max": 0.98,
        "body_participation_min": 0.0,
    },
    "custom": {
        "trajectory_kind": "minimal",
        "body_participation_min": 0.0,
    },
}


class ChoreoError(SpecError):
    """Invalid Choreography V1 schema, forbidden Impact phase/field, or rig mismatch."""


def _reject_impact_recursive(obj: Any, path: str = "$") -> None:
    """Strictly reject forbidden 'impact' / 'Impact' as any schema key or beat phase."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and k.strip().lower() == "impact":
                raise ChoreoError(
                    f"forbidden-impact-phase: key {k!r} at {path} violates frozen Choreography V1 vocabulary "
                    "(use spec.json events=['hit'] + duration_ms holds instead)",
                    code="forbidden-impact-phase",
                )
            _reject_impact_recursive(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _reject_impact_recursive(item, f"{path}[{idx}]")


def _expand_part_ref(ref: str, anat: Optional[AnatomySpec]) -> List[str]:
    if anat is None:
        return [ref]
    if ref.startswith("group:"):
        gname = ref[6:]
        if gname not in anat.groups:
            raise ChoreoError(f"unknown-part-in-choreo: unknown group {ref!r}", code="unknown-part-in-choreo")
        return list(anat.groups[gname])
    if ref not in anat.part_to_idx:
        raise ChoreoError(f"unknown-part-in-choreo: unknown part {ref!r}", code="unknown-part-in-choreo")
    return [ref]


def validate_choreography(
    raw: Any,
    *,
    anatomy_spec: Optional[AnatomySpec] = None,
    valid_frame_ids: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Validate closed `pixelsmith-choreography/1` contract preserving V1 constraints."""
    _reject_impact_recursive(raw)
    check_no_approval_keys(raw, err_cls=ChoreoError)
    obj = check_closed_keys(raw, _TOP_REQ, _TOP_OPT, "choreography.json", err_cls=ChoreoError)

    if obj["schema"] != CHOREO_SCHEMA:
        raise ChoreoError(
            f"invalid-spec-field: choreography schema must be {CHOREO_SCHEMA!r}",
            code="invalid-spec-field",
        )
    if obj["action_class"] not in ACTION_CLASSES:
        raise ChoreoError(
            f"invalid-spec-field: action_class {obj['action_class']!r} not in {sorted(ACTION_CLASSES)}",
            code="invalid-spec-field",
        )
    motion_mode = obj.get("motion_mode", "hybrid_discrete")
    if motion_mode != "hybrid_discrete":
        raise ChoreoError(
            f"forbidden-motion-mode: motion_mode must be 'hybrid_discrete' (got {motion_mode!r}; "
            "automatic rotation/warping/motion-blur is prohibited as default)",
            code="forbidden-motion-mode",
        )

    # motion_contract
    mc = check_closed_keys(obj["motion_contract"], _MC_REQ, _MC_OPT, "choreography.motion_contract", err_cls=ChoreoError)
    if mc["trajectory_kind"] not in TRAJECTORY_KINDS:
        raise ChoreoError(
            f"invalid-spec-field: trajectory_kind must be one of {sorted(TRAJECTORY_KINDS)}",
            code="invalid-spec-field",
        )
    for fkey in ("expected_key_iou_max", "body_participation_min"):
        if fkey in mc and mc[fkey] is not None:
            if not is_num_strict(mc[fkey]) or not (0.0 <= float(mc[fkey]) <= 1.0):
                raise ChoreoError(f"invalid-spec-field: {fkey} must be float in [0.0, 1.0]", code="invalid-spec-field")
    if "off_action_max_px" in mc and mc["off_action_max_px"] is not None:
        if not is_int_strict(mc["off_action_max_px"]) or int(mc["off_action_max_px"]) < 0:
            raise ChoreoError("invalid-field-type: off_action_max_px must be non-negative int", code="invalid-field-type")

    # part_roles
    pr = obj["part_roles"]
    if not isinstance(pr, dict) or not pr:
        raise ChoreoError("invalid-field-type: part_roles must be a non-empty object", code="invalid-field-type")
    for pref, role in pr.items():
        if role not in PART_ROLES:
            raise ChoreoError(
                f"invalid-spec-field: part_roles[{pref!r}]={role!r} not in {sorted(PART_ROLES)}",
                code="invalid-spec-field",
            )
        _expand_part_ref(pref, anatomy_spec)

    for qref in mc.get("off_action_quiet_parts") or []:
        _expand_part_ref(str(qref), anatomy_spec)

    for gc in mc.get("grip_contacts") or []:
        if not isinstance(gc, dict) or "hand_part" not in gc or "prop_part" not in gc:
            raise ChoreoError("invalid-field-type: grip_contacts items require hand_part & prop_part", code="invalid-field-type")
        _expand_part_ref(str(gc["hand_part"]), anatomy_spec)
        _expand_part_ref(str(gc["prop_part"]), anatomy_spec)

    # beats
    beats = obj["beats"]
    if not isinstance(beats, list) or not beats:
        raise ChoreoError("invalid-field-type: beats must be a non-empty list", code="invalid-field-type")
    seen_fids: Set[str] = set()
    for idx, b in enumerate(beats):
        bo = check_closed_keys(b, _BEAT_REQ, _BEAT_OPT, f"choreography.beats[{idx}]", err_cls=ChoreoError)
        phase = bo["phase"]
        if isinstance(phase, str) and phase.strip().lower() == "impact":
            raise ChoreoError(
                f"forbidden-impact-phase: beats[{idx}].phase={phase!r} is forbidden in Choreography V1 "
                "(use 'strike' with spec.json events=['hit'] + hold duration_ms)",
                code="forbidden-impact-phase",
            )
        if phase not in V1_PHASES:
            raise ChoreoError(
                f"invalid-spec-field: beats[{idx}].phase={phase!r} not in V1 phases {sorted(V1_PHASES)}",
                code="invalid-spec-field",
            )
        fid = str(bo["frame_id"])
        if fid in seen_fids:
            raise ChoreoError(f"invalid-spec-field: duplicate beat frame_id {fid!r}", code="invalid-spec-field")
        seen_fids.add(fid)
        if valid_frame_ids is not None and fid not in valid_frame_ids:
            raise ChoreoError(
                f"choreo-phase-mismatch: beat frame_id {fid!r} not found in spec.json frames",
                code="choreo-phase-mismatch",
            )
        for lk in ("drivers", "supporting", "secondary_lag"):
            for pref in bo.get(lk) or []:
                _expand_part_ref(str(pref), anatomy_spec)

    out = copy.deepcopy(obj)
    out.setdefault("motion_mode", "hybrid_discrete")
    return out


def load_choreography(
    path: str | Path,
    *,
    anatomy_spec: Optional[AnatomySpec] = None,
    valid_frame_ids: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise ChoreoError(f"choreography file not found: {p}", code="missing-referenced-file")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ChoreoError(f"{p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    return validate_choreography(raw, anatomy_spec=anatomy_spec, valid_frame_ids=valid_frame_ids)


def init_choreography(
    *,
    spec: AnimSpec,
    anatomy_rel: str,
    action_class: str = "slash",
    layers_rel: Optional[str] = None,
    visual_plan_rel: Optional[str] = None,
) -> Dict[str, Any]:
    """Scaffold a starter `pixelsmith-choreography/1` plan from an existing spec + anatomy."""
    if action_class not in ACTION_CLASSES:
        raise ChoreoError(f"unknown action_class {action_class!r}", code="invalid-spec-field")
    defaults = _ACTION_DEFAULTS[action_class]
    anat = spec.anatomy_spec
    part_roles: Dict[str, str] = {}
    if anat is not None:
        for i, pname in enumerate(anat.part_names):
            j = anat.joint_by_child.get(pname)
            if j is not None and j.pin_policy.mode != "none":
                part_roles[pname] = "pinned_anchor"
            elif i == 0:
                part_roles[pname] = "supporting"
            elif i == 1:
                part_roles[pname] = "primary_driver"
            else:
                part_roles[pname] = "secondary_lag"
    else:
        part_roles["body"] = "primary_driver"

    # Assign sensible V1 phases across spec frames (starting point, freely editable)
    fids = [fs.id for fs in spec.frames]
    n = len(fids)
    if action_class in ("idle", "stoic_cast"):
        phase_cycle = ["neutral", "inhale", "peak", "exhale", "settle"]
    elif action_class == "power_up":
        phase_cycle = ["neutral", "anticipation", "inhale", "peak", "exhale", "settle"]
    elif action_class in ("walk", "run"):
        phase_cycle = ["contact", "down", "passing", "up"]
    elif action_class == "jump":
        phase_cycle = ["takeoff", "up", "apex", "fall", "land", "recovery"]
    else:
        phase_cycle = ["neutral", "anticipation", "strike", "follow_through", "recovery"]

    beats: List[Dict[str, Any]] = []
    for k, fid in enumerate(fids):
        if k == 0:
            ph = phase_cycle[0]
        elif n <= len(phase_cycle):
            ph = phase_cycle[min(k, len(phase_cycle) - 1)]
        else:
            frac = k / float(max(1, n - 1))
            idx_p = min(len(phase_cycle) - 1, int(round(frac * (len(phase_cycle) - 1))))
            ph = phase_cycle[idx_p]
        beats.append({"frame_id": fid, "phase": ph, "intent": f"{action_class} {ph} beat"})

    plan: Dict[str, Any] = {
        "schema": CHOREO_SCHEMA,
        "spec": spec.path.name,
        "anatomy": anatomy_rel,
        "action_class": action_class,
        "motion_mode": "hybrid_discrete",
        "motion_contract": copy.deepcopy(defaults),
        "part_roles": part_roles,
        "beats": beats,
    }
    if layers_rel:
        plan["layers"] = layers_rel
    if visual_plan_rel:
        plan["visual_plan"] = visual_plan_rel
    return validate_choreography(plan, anatomy_spec=anat, valid_frame_ids=set(fids))


# ---------------------------------------------------------------------------
# Action-Specific Motion QA (`evaluate_choreo_qa`)
# ---------------------------------------------------------------------------


def _part_mask_on_frame(rf: ResolvedFrame, part_idx: int, spec: AnimSpec) -> np.ndarray:
    if rf.m2_state is not None and spec.layers_spec is not None:
        m = np.zeros((rf.grid.height, rf.grid.width), dtype=bool)
        for ld in spec.layers_spec.vis_layers_desc:
            m |= (rf.m2_state.layer_parts[ld.id] == part_idx)
        return m
    if rf.m1_state is not None:
        return rf.m1_state.part_grid == part_idx
    return np.zeros((rf.grid.height, rf.grid.width), dtype=bool)


def _mask_centroid(mask: np.ndarray) -> Optional[Tuple[float, float]]:
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    return float(xs.mean()), float(ys.mean())


def _silhouette_iou(a: np.ndarray, b: np.ndarray) -> float:
    inter = int((a & b).sum())
    union = int((a | b).sum())
    return (inter / float(union)) if union > 0 else 1.0


def evaluate_choreo_qa(
    choreo: Dict[str, Any],
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    op_table: Optional[Any] = None,
) -> Dict[str, Any]:
    """Evaluate Choreography V1 motion contracts (Tier 2 + Tier 3) without hardcoding to any rig."""
    anat = spec.anatomy_spec
    if anat is None:
        raise ChoreoError("choreography QA requires anatomy.json in spec.json", code="invalid-spec-field")

    choreo = validate_choreography(choreo, anatomy_spec=anat, valid_frame_ids={rf.spec.id for rf in frames})
    rf_by_id = {rf.spec.id: rf for rf in frames}
    f0 = frames[0]
    mc = choreo["motion_contract"]

    # Expand roles -> concrete part names
    role_parts: Dict[str, Set[str]] = {r: set() for r in PART_ROLES}
    for pref, role in choreo["part_roles"].items():
        for pname in _expand_part_ref(pref, anat):
            role_parts[role].add(pname)

    findings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {"action_class": choreo["action_class"], "trajectory_kind": mc["trajectory_kind"]}

    # 1. Phase ordering check (Tier 2: if both anticipation & strike appear, anticipation precedes first strike)
    phases_seq = [b["phase"] for b in choreo["beats"]]
    if "anticipation" in phases_seq and "strike" in phases_seq:
        if phases_seq.index("anticipation") > phases_seq.index("strike"):
            findings.append({
                "level": "fail",
                "tier": "tier2_contracts",
                "code": "choreo-phase-mismatch",
                "message": "anticipation beat appears after strike beat in choreography.beats.",
            })

    # 2. Pinned anchor enforcement (Tier 2)
    for pname in sorted(role_parts["pinned_anchor"]):
        pidx = anat.part_to_idx[pname]
        m0 = _part_mask_on_frame(f0, pidx, spec)
        c0 = _mask_centroid(m0)
        jdef = anat.joint_by_child.get(pname)
        ar = jdef.pin_policy.anchor_region if (jdef and jdef.pin_policy.mode == "tip_contact") else None
        for b in choreo["beats"]:
            fid = b["frame_id"]
            rf = rf_by_id[fid]
            mk = _part_mask_on_frame(rf, pidx, spec)
            if ar is not None:
                ax, ay, aw, ah = ar
                in_anchor = mk[ay : ay + ah, ax : ax + aw].any()
                if not in_anchor:
                    findings.append({
                        "level": "fail",
                        "tier": "tier2_contracts",
                        "code": "choreo-pin-violation",
                        "frame": fid,
                        "part": pname,
                        "message": f"frame ({fid}): pinned_anchor {pname!r} lost contact with anchor_region {ar}.",
                    })
            else:
                ck = _mask_centroid(mk)
                if c0 is not None and ck is not None:
                    dist = math.hypot(ck[0] - c0[0], ck[1] - c0[1])
                    if dist > 0.5:
                        findings.append({
                            "level": "fail",
                            "tier": "tier2_contracts",
                            "code": "choreo-pin-violation",
                            "frame": fid,
                            "part": pname,
                            "drift_px": round(dist, 2),
                            "message": f"frame ({fid}): pinned_anchor {pname!r} drifted {dist:.2f}px from f0.",
                        })

    # 3. Off-action quiet parts budget (Tier 2)
    quiet_parts: Set[str] = set(role_parts["quiet"])
    for qref in mc.get("off_action_quiet_parts") or []:
        quiet_parts.update(_expand_part_ref(str(qref), anat))
    quiet_max = int(mc.get("off_action_max_px", 0))
    if quiet_parts:
        for b in choreo["beats"]:
            fid = b["frame_id"]
            if b["phase"] not in ("neutral", "recovery", "settle"):
                continue
            rf = rf_by_id[fid]
            for pname in sorted(quiet_parts):
                pidx = anat.part_to_idx[pname]
                m0 = _part_mask_on_frame(f0, pidx, spec)
                mk = _part_mask_on_frame(rf, pidx, spec)
                changed_px = int((m0 ^ mk).sum())
                if changed_px > quiet_max:
                    findings.append({
                        "level": "fail",
                        "tier": "tier2_contracts",
                        "code": "choreo-off-action-budget",
                        "frame": fid,
                        "part": pname,
                        "changed_px": changed_px,
                        "budget_px": quiet_max,
                        "message": f"frame ({fid}, {b['phase']}): quiet part {pname!r} mutated {changed_px}px > budget {quiet_max}px.",
                    })

    # 4. Weapon / prop grip contracts across all beats (Tier 2)
    grip_contracts = mc.get("grip_contacts") or []
    if grip_contracts:
        for rf in frames:
            pgrid = rf.m2_state.stack.comp_part if rf.m2_state is not None else (rf.m1_state.part_grid if rf.m1_state is not None else None)
            gf, _ = check_grip_contracts(pgrid, anat.part_names, grip_contracts, frame_id=rf.spec.id)
            findings.extend(gf)

    # 5. Action-specific pose distinctness (Tier 3)
    op0 = f0.grid.data >= 0
    beat_ious: Dict[str, float] = {}
    for b in choreo["beats"]:
        fid = b["frame_id"]
        rf = rf_by_id[fid]
        beat_ious[fid] = round(_silhouette_iou(op0, rf.grid.data >= 0), 4)
    metrics["silhouette_iou_vs_f0"] = beat_ious

    peak_beats = [b for b in choreo["beats"] if b["phase"] in ("strike", "peak", "anticipation", "follow_through", "apex")]
    min_peak_iou = min((beat_ious[b["frame_id"]] for b in peak_beats), default=1.0)
    metrics["min_active_iou_vs_f0"] = min_peak_iou
    iou_cap = mc.get("expected_key_iou_max")
    if iou_cap is not None and peak_beats and min_peak_iou > float(iou_cap):
        findings.append({
            "level": "warn",
            "tier": "tier3_heuristics",
            "code": "pose-distinctness",
            "min_iou": min_peak_iou,
            "expected_max_iou": float(iou_cap),
            "message": (
                f"{choreo['action_class']}: peak silhouette stays {min_peak_iou:.1%} identical to f0 "
                f"(exceeds expected_key_iou_max={float(iou_cap):.1%}; poses look near-static)."
            ),
        })

    # 6. Action-specific body participation (Tier 3 — respects stoic_cast = 0.0!)
    body_min = float(mc.get("body_participation_min", 0.0))
    body_parts = sorted(role_parts["supporting"] | role_parts["counterbalance"])
    active_fids = [b["frame_id"] for b in choreo["beats"] if b["phase"] not in ("neutral",)]
    if body_parts and active_fids:
        moved_body = []
        for pname in body_parts:
            pidx = anat.part_to_idx[pname]
            m0 = _part_mask_on_frame(f0, pidx, spec)
            c0 = _mask_centroid(m0)
            part_moved = False
            for fid in active_fids:
                mk = _part_mask_on_frame(rf_by_id[fid], pidx, spec)
                ck = _mask_centroid(mk)
                if c0 is not None and ck is not None and math.hypot(ck[0] - c0[0], ck[1] - c0[1]) >= 0.5:
                    part_moved = True
                    break
                if int((m0 ^ mk).sum()) >= max(4, int(m0.sum() * 0.05)):
                    part_moved = True
                    break
            if part_moved:
                moved_body.append(pname)
        participation = len(moved_body) / float(len(body_parts))
        metrics["body_participation"] = round(participation, 3)
        metrics["moved_supporting_parts"] = moved_body
        if body_min > 0.0 and participation + 1e-9 < body_min:
            findings.append({
                "level": "warn",
                "tier": "tier3_heuristics",
                "code": "body-participation",
                "participation": round(participation, 3),
                "required_min": body_min,
                "supporting_parts": body_parts,
                "moved_parts": moved_body,
                "message": (
                    f"{choreo['action_class']}: only {len(moved_body)}/{len(body_parts)} supporting/counterbalance "
                    f"parts participated ({participation:.0%} < {body_min:.0%}; body looks frozen)."
                ),
            })

    # 7. Arc continuity (Tier 3 — ONLY when trajectory_kind == "arc", NEVER on linear/oscillatory/minimal!)
    if mc["trajectory_kind"] == "arc" and role_parts["primary_driver"]:
        drv_indices = [anat.part_to_idx[p] for p in sorted(role_parts["primary_driver"])]
        pts: List[Tuple[str, float, float]] = []
        for b in choreo["beats"]:
            fid = b["frame_id"]
            if b["phase"] in ("anticipation", "strike", "follow_through"):
                rf = rf_by_id[fid]
                comb = np.zeros((rf.grid.height, rf.grid.width), dtype=bool)
                for pidx in drv_indices:
                    comb |= _part_mask_on_frame(rf, pidx, spec)
                c = _mask_centroid(comb)
                if c is not None:
                    pts.append((fid, c[0], c[1]))
        if len(pts) >= 3:
            total_travel = sum(
                math.hypot(pts[i + 1][1] - pts[i][1], pts[i + 1][2] - pts[i][2])
                for i in range(len(pts) - 1)
            )
            metrics["primary_driver_arc_travel_px"] = round(total_travel, 2)
            if total_travel < 3.0:
                findings.append({
                    "level": "warn",
                    "tier": "tier3_heuristics",
                    "code": "arc-continuity",
                    "travel_px": round(total_travel, 2),
                    "message": (
                        f"{choreo['action_class']} (trajectory_kind='arc'): primary driver moved only "
                        f"{total_travel:.1f}px across anticipation->strike->follow_through (< 3.0px)."
                    ),
                })

    findings.extend(evaluate_whole_body_and_action_qa(spec, frames, choreo=choreo, op_table=op_table))
    t2_fails = [f for f in findings if f["tier"] == "tier2_contracts"]
    t3_warns = [f for f in findings if f["tier"] == "tier3_heuristics"]
    return {
        "schema": CHOREO_SCHEMA,
        "action_class": choreo["action_class"],
        "tier2_state": "FAIL" if t2_fails else "PASS",
        "tier3_state": "WARNING" if t3_warns else "PASS",
        "findings": findings,
        "metrics": metrics,
    }


# ---------------------------------------------------------------------------
# Key-Pose Silhouette Strip Renderer (`*_silhouettes.png`)
# ---------------------------------------------------------------------------


def write_silhouette_strip(
    frames: Sequence[ResolvedFrame],
    path: str | Path,
    *,
    scale: int = 4,
    choreo: Optional[Dict[str, Any]] = None,
) -> Path:
    """Render 1x native AND zoomed solid silhouettes with phase labels and IoU vs Frame 0."""
    g0 = frames[0].grid
    op0 = g0.data >= 0
    phase_by_fid: Dict[str, str] = {}
    if choreo:
        for b in choreo.get("beats") or []:
            phase_by_fid[str(b["frame_id"])] = str(b["phase"])

    cell_w, cell_h = g0.width * scale, g0.height * scale
    pad, label_h = 8, 24
    strip_1x_h = g0.height + 16
    n = len(frames)
    cols = min(n, 8)
    rows = (n + cols - 1) // cols
    W = cols * (cell_w + pad) + pad
    H = rows * (cell_h + label_h + pad) + strip_1x_h + pad * 2
    canvas = Image.new("RGBA", (W, H), (236, 236, 242, 255))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    # Top row: 1x native silhouettes side-by-side
    draw.text((pad, 4), "1x native silhouettes:", fill=(40, 40, 60, 255), font=font)
    for i, rf in enumerate(frames):
        op = rf.grid.data >= 0
        sil = np.zeros((g0.height, g0.width, 4), dtype=np.uint8)
        sil[op] = (20, 20, 30, 255)
        sil_im = Image.fromarray(sil, "RGBA")
        x1 = pad + i * (g0.width + 6)
        if x1 + g0.width <= W:
            canvas.alpha_composite(sil_im, (x1, 18))

    # Zoomed grid with phase + IoU labels
    y_off = strip_1x_h + pad
    for i, rf in enumerate(frames):
        cx = pad + (i % cols) * (cell_w + pad)
        cy = y_off + (i // cols) * (cell_h + label_h + pad)
        op = rf.grid.data >= 0
        iou = _silhouette_iou(op0, op)
        ph = phase_by_fid.get(rf.spec.id, rf.spec.kind)
        draw.text((cx, cy), f"{rf.spec.id} [{ph}]", fill=(25, 25, 40, 255), font=font)
        draw.text((cx, cy + 11), f"IoU={iou:.2f} {rf.spec.duration_ms}ms", fill=(70, 70, 95, 255), font=font)
        sil = np.zeros((g0.height, g0.width, 4), dtype=np.uint8)
        sil[op] = (20, 20, 30, 255)
        sil_zoom = Image.fromarray(sil, "RGBA").resize((cell_w, cell_h), Image.Resampling.NEAREST)
        canvas.alpha_composite(sil_zoom, (cx, cy + label_h))

    out_p = Path(path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(out_p), format="PNG")
    return out_p
