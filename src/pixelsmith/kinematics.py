"""Derived two-bone kinematics, three-space foot-plant, and temporal contact diagnostics.

Diagnostic-only helpers adhering strictly to Pixelsmith Revision 2.2.1:
  - Coordinate spaces: ground/world (+x right, +y up), character/root (+x right, +y up),
    and canvas/render (+x right, +y down). Angles in CCW radians in ground/root space.
  - 2D homogeneous 3x1 column vectors; p_A = T_{A<-B} @ p_B; T_{A<-C} = T_{A<-B} @ T_{B<-C}.
  - Does NOT modify closed V1 schemas or M1/M2 sprite rendering output.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .anatomy import canonical_sha256

COORDINATE_CONVENTIONS: Dict[str, Any] = {
    "units": "px",
    "ground_root_axes": {"+x": "right", "+y": "up"},
    "canvas_axes": {"+x": "right", "+y": "down"},
    "angle_unit": "radians_ccw_in_ground_root_space",
    "matrix_convention": "homogeneous_3x3_column_vectors_premultiply",
    "transform_direction": "T_target_from_source(t)",
    "physical_root_to_ground_default": "rigid_translation_and_rotation",
}


def rigid_transform(tx: float = 0.0, ty: float = 0.0, theta_rad: float = 0.0) -> np.ndarray:
    """Build 3x3 rigid 2D homogeneous transform (rotation CCW in radians then translation)."""
    c = math.cos(float(theta_rad))
    s = math.sin(float(theta_rad))
    return np.array(
        [
            [c, -s, float(tx)],
            [s, c, float(ty)],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def similarity_or_reflection_transform(
    tx: float = 0.0,
    ty: float = 0.0,
    theta_rad: float = 0.0,
    scale: float = 1.0,
    reflect_x: bool = False,
) -> np.ndarray:
    """Build 3x3 2D homogeneous transform with optional uniform scale and/or X reflection."""
    c = math.cos(float(theta_rad))
    s = math.sin(float(theta_rad))
    rx = -1.0 if reflect_x else 1.0
    sc = float(scale)
    r = np.array([[c * sc * rx, -s * sc], [s * sc * rx, c * sc]], dtype=np.float64)
    return np.array(
        [
            [r[0, 0], r[0, 1], float(tx)],
            [r[1, 0], r[1, 1], float(ty)],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def ground_to_canvas_transform(
    canvas_height: float,
    camera_tx: float = 0.0,
    camera_ty: float = 0.0,
    scale: float = 1.0,
) -> np.ndarray:
    """Build explicit `T_canvas_from_ground` accounting for +y-up -> +y-down handedness flip.

    Maps ground point (x_g, y_g) with ground y=0 at bottom row (y_canvas = canvas_height - 1):
      x_c = scale * (x_g - camera_tx)
      y_c = (canvas_height - 1.0) - scale * (y_g - camera_ty)
    """
    sc = float(scale)
    return np.array(
        [
            [sc, 0.0, -sc * float(camera_tx)],
            [0.0, -sc, (float(canvas_height) - 1.0) + sc * float(camera_ty)],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def compose_transforms(t_ab: np.ndarray, t_bc: np.ndarray) -> np.ndarray:
    """Compose `T_{A<-C} = T_{A<-B} @ T_{B<-C}` for column-vector points."""
    return np.asarray(t_ab, dtype=np.float64) @ np.asarray(t_bc, dtype=np.float64)


def invert_transform(t_ab: np.ndarray) -> np.ndarray:
    """Invert a 3x3 homogeneous affine transform."""
    arr = np.asarray(t_ab, dtype=np.float64)
    if arr.shape != (3, 3) or not np.all(np.isfinite(arr)):
        raise ValueError("transform must be finite 3x3 matrix")
    det = float(np.linalg.det(arr[:2, :2]))
    if abs(det) <= 1e-12:
        raise ValueError("singular transform cannot be inverted")
    return np.linalg.inv(arr)


def transform_point(t_ab: np.ndarray, xy: Tuple[float, float]) -> Tuple[float, float]:
    """Apply `p_A = T_{A<-B} @ [x, y, 1]^T`."""
    arr = np.asarray(t_ab, dtype=np.float64)
    vec = np.array([float(xy[0]), float(xy[1]), 1.0], dtype=np.float64)
    res = arr @ vec
    return (float(res[0]), float(res[1]))


def classify_transform(
    t_ab: Optional[np.ndarray],
    *,
    declared_uniform_scale: Optional[float] = None,
    declared_reflection: bool = False,
    tol: float = 1e-6,
) -> Dict[str, Any]:
    """Classify 3x3 2D homogeneous transform admissibility for physical root->ground checks.

    Rigid (det=+1, s1=s2=1) is admissible by default. Uniform scale or reflection is
    admissible ONLY when explicitly declared. Non-uniform scale, shear, undeclared scaling,
    undeclared reflection, or bottom-row projective distortion returns admissible=False.
    """
    if t_ab is None:
        return {"admissible": False, "classification": "MISSING", "reason": "transform not provided"}
    arr = np.asarray(t_ab, dtype=np.float64)
    if arr.shape != (3, 3) or not np.all(np.isfinite(arr)):
        return {"admissible": False, "classification": "NON_ADMISSIBLE", "reason": "transform must be finite 3x3 matrix"}
    if not np.allclose(arr[2], np.array([0.0, 0.0, 1.0]), atol=tol, rtol=0.0):
        return {"admissible": False, "classification": "NON_ADMISSIBLE", "reason": "non-affine bottom row"}

    lin = arr[:2, :2]
    det = float(np.linalg.det(lin))
    if abs(det) <= 1e-12:
        return {"admissible": False, "classification": "NON_ADMISSIBLE", "det": det, "reason": "singular linear block"}

    svals = np.linalg.svd(lin, compute_uv=False)
    s1, s2 = float(svals[0]), float(svals[1])
    if abs(s1 - s2) > tol * max(1.0, s1):
        return {
            "admissible": False,
            "classification": "NON_ADMISSIBLE",
            "det": det,
            "singular_values": [s1, s2],
            "reason": f"non-uniform scale or shear detected (singular values {s1:.6g}, {s2:.6g})",
        }

    is_reflected = det < 0.0
    if is_reflected and not declared_reflection:
        return {
            "admissible": False,
            "classification": "NON_ADMISSIBLE",
            "det": det,
            "singular_values": [s1, s2],
            "reason": "undeclared reflection (det < 0)",
        }
    if not is_reflected and declared_reflection:
        return {
            "admissible": False,
            "classification": "NON_ADMISSIBLE",
            "det": det,
            "singular_values": [s1, s2],
            "reason": "declared_reflection=True but matrix has positive determinant",
        }

    if abs(s1 - 1.0) > tol:
        if declared_uniform_scale is None:
            return {
                "admissible": False,
                "classification": "NON_ADMISSIBLE",
                "det": det,
                "singular_values": [s1, s2],
                "reason": f"implicit/undeclared scale factor {s1:.6g}",
            }
        if abs(s1 - float(declared_uniform_scale)) > tol * max(1.0, abs(float(declared_uniform_scale))):
            return {
                "admissible": False,
                "classification": "NON_ADMISSIBLE",
                "det": det,
                "singular_values": [s1, s2],
                "reason": f"scale factor {s1:.6g} mismatches declared_uniform_scale={declared_uniform_scale}",
            }
        kind = "DECLARED_REFLECTION" if is_reflected else "DECLARED_SIMILARITY"
        return {"admissible": True, "classification": kind, "det": det, "scale": s1, "singular_values": [s1, s2]}

    kind = "DECLARED_REFLECTION" if is_reflected else "RIGID"
    return {"admissible": True, "classification": kind, "det": det, "scale": 1.0, "singular_values": [s1, s2]}


def quantize_point(xy: Tuple[float, float], mode: str = "round_half_even") -> Tuple[int, int]:
    """Quantize continuous float coordinates to integer pixel centers at the render boundary."""
    x, y = float(xy[0]), float(xy[1])
    if mode == "round_half_even":
        return (int(round(x)), int(round(y)))
    if mode == "round_half_up":
        return (int(math.floor(x + 0.5)), int(math.floor(y + 0.5)))
    if mode == "floor":
        return (int(math.floor(x)), int(math.floor(y)))
    raise ValueError(f"unsupported quantize_mode {mode!r}")


def solve_two_bone_2d(
    origin_xy: Tuple[float, float],
    target_xy: Tuple[float, float],
    l1: float,
    l2: float,
    *,
    bend_sign: Optional[int] = 1,
    prev_bend_sign: Optional[int] = None,
    effective_target_xy: Optional[Tuple[float, float]] = None,
    override_reason: Optional[str] = None,
    target_space: str = "root",
    t_ground_from_root: Optional[np.ndarray] = None,
    t_canvas_from_ground: Optional[np.ndarray] = None,
    declared_uniform_scale: Optional[float] = None,
    declared_reflection: bool = False,
    reference_scale: Optional[float] = None,
    near_singular_eps: float = 1e-3,
    quantize_mode: str = "round_half_even",
) -> Dict[str, Any]:
    """Solve a 2D two-bone chain analytically without silent target clamping.

    `origin_xy` is specified in character/root space (+x right, +y up).
    `target_xy` (and optional `effective_target_xy`) may be in `"root"` or `"ground"` space;
    `"ground"` targets are converted into root space via `T_ground_from_root^{-1}`.
    """
    ox, oy = float(origin_xy[0]), float(origin_xy[1])
    req_in = (float(target_xy[0]), float(target_xy[1]))
    eff_in = (float(effective_target_xy[0]), float(effective_target_xy[1])) if effective_target_xy is not None else req_in
    override_applied = effective_target_xy is not None and (
        abs(eff_in[0] - req_in[0]) > 1e-12 or abs(eff_in[1] - req_in[1]) > 1e-12
    )

    if not all(math.isfinite(v) for v in (ox, oy, req_in[0], req_in[1], eff_in[0], eff_in[1], float(l1), float(l2))):
        return {
            "requested_target": req_in,
            "effective_target": eff_in,
            "target_space": target_space,
            "solved_target": None,
            "elbow_xy": None,
            "raw_residual_px": None,
            "requested_residual_px": None,
            "normalized_residual": None,
            "reachability_state": "DEGENERATE_INPUT",
            "constraints_status": "VIOLATED",
            "selected_bend_sign": None,
            "override_applied": override_applied,
            "override_reason": override_reason,
            "fallback": "non_finite_input",
            "quantize_mode": quantize_mode,
        }

    l1_f, l2_f = float(l1), float(l2)
    ref_scale = float(reference_scale) if (reference_scale is not None and reference_scale > 0.0) else (
        max(abs(l1_f) + abs(l2_f), 1e-9)
    )

    if l1_f <= 0.0 or l2_f <= 0.0:
        return {
            "requested_target": req_in,
            "effective_target": eff_in,
            "target_space": target_space,
            "solved_target": None,
            "elbow_xy": None,
            "raw_residual_px": None,
            "requested_residual_px": None,
            "normalized_residual": None,
            "reachability_state": "DEGENERATE_LENGTHS",
            "constraints_status": "VIOLATED",
            "selected_bend_sign": None,
            "override_applied": override_applied,
            "override_reason": override_reason,
            "fallback": "non_positive_segment_length",
            "quantize_mode": quantize_mode,
        }

    # Resolve targets into character/root space
    if target_space == "root":
        req_root = req_in
        eff_root = eff_in
        if t_ground_from_root is not None:
            cls = classify_transform(
                t_ground_from_root,
                declared_uniform_scale=declared_uniform_scale,
                declared_reflection=declared_reflection,
            )
            if not cls["admissible"]:
                return {
                    "requested_target": req_in,
                    "effective_target": eff_in,
                    "target_space": target_space,
                    "solved_target": None,
                    "elbow_xy": None,
                    "raw_residual_px": None,
                    "requested_residual_px": None,
                    "normalized_residual": None,
                    "reachability_state": "INDETERMINATE",
                    "constraints_status": "INDETERMINATE",
                    "selected_bend_sign": None,
                    "override_applied": override_applied,
                    "override_reason": override_reason,
                    "fallback": cls["reason"],
                    "quantize_mode": quantize_mode,
                }
    elif target_space == "ground":
        cls = classify_transform(
            t_ground_from_root,
            declared_uniform_scale=declared_uniform_scale,
            declared_reflection=declared_reflection,
        )
        if not cls["admissible"] or t_ground_from_root is None:
            return {
                "requested_target": req_in,
                "effective_target": eff_in,
                "target_space": target_space,
                "solved_target": None,
                "elbow_xy": None,
                "raw_residual_px": None,
                "requested_residual_px": None,
                "normalized_residual": None,
                "reachability_state": "INDETERMINATE",
                "constraints_status": "INDETERMINATE",
                "selected_bend_sign": None,
                "override_applied": override_applied,
                "override_reason": override_reason,
                "fallback": cls.get("reason", "invalid_t_ground_from_root"),
                "quantize_mode": quantize_mode,
            }
        t_root_from_ground = invert_transform(t_ground_from_root)
        req_root = transform_point(t_root_from_ground, req_in)
        eff_root = transform_point(t_root_from_ground, eff_in)
    else:
        raise ValueError(f"unsupported target_space {target_space!r}; expected 'root' or 'ground'")

    # Bend sign continuity: preserve prev_bend_sign if bend_sign omitted, and flag flips
    if bend_sign is None:
        sel_bend = prev_bend_sign if prev_bend_sign in (-1, 1) else 1
    else:
        if bend_sign not in (-1, 1):
            raise ValueError(f"bend_sign must be +1, -1, or None (got {bend_sign!r})")
        sel_bend = int(bend_sign)
    bend_continuity = "UNCHANGED" if (prev_bend_sign is None or prev_bend_sign == sel_bend) else "FLIPPED"

    dx = eff_root[0] - ox
    dy = eff_root[1] - oy
    dist = math.hypot(dx, dy)
    r_max = l1_f + l2_f
    r_min = abs(l1_f - l2_f)
    tol = 1e-9

    fallback: Optional[str] = None
    if dist <= tol:
        reach_state = "AT_ORIGIN"
        base_angle = 0.0
        clamped_dist = r_min
        if r_min <= tol:
            # Exact equal-length limb folded onto origin is geometrically exact
            elbow = (ox + l1_f, oy)
            solved_root = (ox, oy)
            constraints_status = "SATISFIED"
        else:
            elbow = (ox + l1_f, oy)
            solved_root = (ox + (l1_f - l2_f), oy)
            constraints_status = "VIOLATED"
            fallback = "clamped_to_min_reach_at_origin"
    elif dist > r_max + tol:
        reach_state = "BEYOND_MAX_REACH"
        ux, uy = dx / dist, dy / dist
        elbow = (ox + l1_f * ux, oy + l1_f * uy)
        solved_root = (ox + r_max * ux, oy + r_max * uy)
        constraints_status = "VIOLATED"
        fallback = "ray_clamped_to_max_reach"
    elif dist < r_min - tol:
        reach_state = "BELOW_MIN_REACH"
        ux, uy = dx / dist, dy / dist
        # Place elbow along +u when l1 >= l2, or -u when l2 > l1 so |l1*dir1 + l2*dir2| == r_min along +u
        if l1_f >= l2_f:
            elbow = (ox + l1_f * ux, oy + l1_f * uy)
        else:
            elbow = (ox - l1_f * ux, oy - l1_f * uy)
        solved_root = (ox + r_min * ux, oy + r_min * uy)
        constraints_status = "VIOLATED"
        fallback = "ray_clamped_to_min_reach"
    else:
        if abs(dist - r_max) <= tol:
            reach_state = "EXACT_MAX_REACH"
        elif (r_max - dist) <= near_singular_eps:
            reach_state = "NEAR_SINGULAR_STRAIGHT"
        elif (dist - r_min) <= near_singular_eps:
            reach_state = "NEAR_SINGULAR_FOLDED"
        else:
            reach_state = "REACHABLE"

        base_angle = math.atan2(dy, dx)
        cos_alpha = (l1_f * l1_f + dist * dist - l2_f * l2_f) / (2.0 * l1_f * dist)
        cos_alpha = max(-1.0, min(1.0, cos_alpha))
        alpha = math.acos(cos_alpha)
        theta1 = base_angle - sel_bend * alpha
        elbow = (ox + l1_f * math.cos(theta1), oy + l1_f * math.sin(theta1))
        # Exact forward kinematics for end effector using angle at elbow
        cos_beta = (l1_f * l1_f + l2_f * l2_f - dist * dist) / (2.0 * l1_f * l2_f)
        cos_beta = max(-1.0, min(1.0, cos_beta))
        theta2_rel = sel_bend * (math.pi - math.acos(cos_beta))
        solved_root = (
            elbow[0] + l2_f * math.cos(theta1 + theta2_rel),
            elbow[1] + l2_f * math.sin(theta1 + theta2_rel),
        )
        constraints_status = "RELAXED_OVERRIDE" if override_applied else "SATISFIED"

    raw_res = math.hypot(solved_root[0] - eff_root[0], solved_root[1] - eff_root[1])
    req_res = math.hypot(solved_root[0] - req_root[0], solved_root[1] - req_root[1])
    norm_res = raw_res / ref_scale
    norm_req_res = req_res / ref_scale

    solved_ground = (
        transform_point(t_ground_from_root, solved_root) if t_ground_from_root is not None else None
    )
    elbow_ground = (
        transform_point(t_ground_from_root, elbow) if t_ground_from_root is not None else None
    )
    solved_canvas = (
        transform_point(t_canvas_from_ground, solved_ground)
        if (t_canvas_from_ground is not None and solved_ground is not None)
        else None
    )
    elbow_canvas = (
        transform_point(t_canvas_from_ground, elbow_ground)
        if (t_canvas_from_ground is not None and elbow_ground is not None)
        else None
    )

    return {
        "requested_target": req_in,
        "requested_target_root": req_root,
        "effective_target": eff_in,
        "effective_target_root": eff_root,
        "target_space": target_space,
        "origin_root": (ox, oy),
        "elbow_xy": elbow,
        "solved_target": solved_root,
        "solved_ground": solved_ground,
        "solved_canvas": solved_canvas,
        "elbow_ground": elbow_ground,
        "elbow_canvas": elbow_canvas,
        "quantized_root": {
            "elbow": quantize_point(elbow, quantize_mode),
            "end": quantize_point(solved_root, quantize_mode),
        },
        "quantized_canvas": (
            {
                "elbow": quantize_point(elbow_canvas, quantize_mode),
                "end": quantize_point(solved_canvas, quantize_mode),
            }
            if (elbow_canvas is not None and solved_canvas is not None)
            else None
        ),
        "quantize_mode": quantize_mode,
        "raw_residual_px": raw_res,
        "requested_residual_px": req_res,
        "normalized_residual": norm_res,
        "normalized_requested_residual": norm_req_res,
        "reachability_state": reach_state,
        "constraints_status": constraints_status,
        "selected_bend_sign": sel_bend,
        "bend_continuity": bend_continuity,
        "override_applied": override_applied,
        "override_reason": override_reason,
        "fallback": fallback,
    }


def create_landmark_registration(
    character_id: str,
    asset_files: Sequence[str],
    landmarks: Dict[str, Dict[str, Any]],
    *,
    base_dir: Path,
    author: str,
    rationale: str = "",
) -> Dict[str, Any]:
    """Create a diagnostic-only reference landmark registration bound by canonical SHA-256."""
    hashes: Dict[str, str] = {}
    root = Path(base_dir)
    for rel in asset_files:
        p = (root / rel).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"missing asset for landmark registration: {p}")
        hashes[rel.replace("\\", "/")] = canonical_sha256(p)
    return {
        "kind": "diagnostic_landmark_registration",
        "character_id": character_id,
        "author": author,
        "rationale": rationale,
        "coordinate_conventions": dict(COORDINATE_CONVENTIONS),
        "bound_asset_hashes": hashes,
        "landmarks": dict(landmarks),
    }


def verify_landmark_registration(reg: Dict[str, Any], *, base_dir: Path) -> Dict[str, Any]:
    """Verify source asset SHA-256 hashes; returns VALID or STALE without shifting points."""
    root = Path(base_dir)
    drifted: List[str] = []
    for rel, expected in sorted(reg.get("bound_asset_hashes", {}).items()):
        p = (root / rel).resolve()
        if not p.is_file() or canonical_sha256(p) != expected:
            drifted.append(rel)
    if drifted:
        return {
            "state": "STALE",
            "drifted_assets": drifted,
            "message": f"landmark registration invalidated by source changes: {', '.join(drifted)}",
        }
    return {"state": "VALID", "drifted_assets": [], "message": "all bound assets match"}


def _slice_half_open_frames(
    frame_ids: Sequence[str],
    start_frame: str,
    end_frame: Optional[str],
    *,
    allow_wrap: bool = False,
) -> Tuple[List[str], bool]:
    """Select half-open discrete interval `[start_frame, end_frame)`.

    If `end_frame` is None, evaluates `[start_frame, end_of_sequence]`.
    If `allow_wrap=True` and index(end_frame) <= index(start_frame), wraps across loop boundary.
    """
    ids = list(frame_ids)
    if start_frame not in ids:
        raise ValueError(f"start_frame {start_frame!r} not in frame_ids")
    i0 = ids.index(start_frame)
    if end_frame is None:
        return ids[i0:], False
    if end_frame not in ids:
        raise ValueError(f"end_frame {end_frame!r} not in frame_ids")
    i1 = ids.index(end_frame)
    if i0 < i1:
        return ids[i0:i1], False
    if not allow_wrap:
        return [], False
    return ids[i0:] + ids[:i1], True


def evaluate_foot_plant_interval(
    frame_ids: Sequence[str],
    start_frame: str,
    end_frame: Optional[str],
    root_points_by_frame: Dict[str, Tuple[float, float]],
    t_ground_from_root_by_frame: Optional[Dict[str, Optional[np.ndarray]]],
    p_plant_ground: Tuple[float, float],
    *,
    eps_px: Optional[float] = None,
    t_canvas_from_ground_by_frame: Optional[Dict[str, np.ndarray]] = None,
    declared_uniform_scale: Optional[float] = None,
    declared_reflection: bool = False,
    locomotion_mode: str = "root_motion",
    allow_wrap: bool = False,
    wrap_displacement_ground: Optional[Tuple[float, float]] = None,
) -> Dict[str, Any]:
    """Evaluate three-space ground-invariant foot planting on `[start_frame, end_frame)`."""
    if not t_ground_from_root_by_frame:
        return {
            "state": "INDETERMINATE",
            "reason": f"missing T_ground_from_root transforms for locomotion_mode={locomotion_mode!r}",
            "evaluated_frames": [],
        }

    interval_frames, did_wrap = _slice_half_open_frames(
        frame_ids, start_frame, end_frame, allow_wrap=allow_wrap
    )
    if not interval_frames:
        return {
            "state": "INDETERMINATE",
            "reason": f"empty half-open interval [{start_frame}, {end_frame})",
            "evaluated_frames": [],
        }

    plant_g = (float(p_plant_ground[0]), float(p_plant_ground[1]))
    ids_list = list(frame_ids)
    i0 = ids_list.index(start_frame)
    per_frame: List[Dict[str, Any]] = []
    max_err = 0.0

    for seq_pos, fid in enumerate(interval_frames):
        t_gr = t_ground_from_root_by_frame.get(fid)
        cls = classify_transform(
            t_gr,
            declared_uniform_scale=declared_uniform_scale,
            declared_reflection=declared_reflection,
        )
        if not cls["admissible"] or t_gr is None:
            return {
                "state": "INDETERMINATE",
                "reason": f"frame {fid}: non-admissible transform ({cls.get('reason')})",
                "evaluated_frames": [p["frame_id"] for p in per_frame],
            }
        if fid not in root_points_by_frame:
            return {
                "state": "INDETERMINATE",
                "reason": f"frame {fid}: missing root-space foot point",
                "evaluated_frames": [p["frame_id"] for p in per_frame],
            }
        p_root = root_points_by_frame[fid]
        p_ground = transform_point(t_gr, p_root)

        # Apply cycle wrap displacement for frames after wrap boundary on forward-traveling loops
        idx_in_list = ids_list.index(fid)
        wrapped_here = did_wrap and idx_in_list < i0
        eff_target_g = plant_g
        if wrapped_here and wrap_displacement_ground is not None:
            eff_target_g = (
                plant_g[0] + float(wrap_displacement_ground[0]),
                plant_g[1] + float(wrap_displacement_ground[1]),
            )

        err = math.hypot(p_ground[0] - eff_target_g[0], p_ground[1] - eff_target_g[1])
        max_err = max(max_err, err)

        p_canvas = None
        if t_canvas_from_ground_by_frame and fid in t_canvas_from_ground_by_frame:
            p_canvas = transform_point(t_canvas_from_ground_by_frame[fid], p_ground)

        per_frame.append({
            "frame_id": fid,
            "seq_pos": seq_pos,
            "wrapped_cycle": wrapped_here,
            "p_root": (float(p_root[0]), float(p_root[1])),
            "p_ground": p_ground,
            "expected_ground": eff_target_g,
            "p_canvas": p_canvas,
            "error_px": err,
            "transform_class": cls["classification"],
        })

    if eps_px is None:
        state = "MEASURED_NO_THRESHOLD"
    elif max_err <= float(eps_px):
        state = "PASS"
    else:
        state = "FAIL"

    return {
        "state": state,
        "locomotion_mode": locomotion_mode,
        "interval": f"[{start_frame}, {end_frame})",
        "did_wrap": did_wrap,
        "max_error_px": max_err,
        "eps_px": eps_px,
        "evaluated_frames": [r["frame_id"] for r in per_frame],
        "per_frame": per_frame,
    }


def evaluate_temporal_contact_intervals(
    frame_ids: Sequence[str],
    contact_edges_by_frame: Dict[str, int],
    intervals: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    """Evaluate discrete half-open `[start_frame, end_frame)` hand/prop contact intervals.

    Interval states:
      - `grip` / `maintained` / `attached`: requires `edges >= min_contact_edges`
      - `approach` / `release` / `replant`: transition interval (no grip failure)
      - `detached` / `free`: requires `edges == 0` when `require_detached=True`
    """
    findings: List[Dict[str, Any]] = []
    evaluated: List[Dict[str, Any]] = []
    for iv in intervals:
        sf = iv["start_frame"]
        ef = iv.get("end_frame")
        state = iv["state"]
        min_edges = int(iv.get("min_contact_edges", 1))
        req_detached = bool(iv.get("require_detached", False))
        fids, _ = _slice_half_open_frames(frame_ids, sf, ef, allow_wrap=bool(iv.get("allow_wrap", False)))
        iv_ok = True
        for fid in fids:
            edges = int(contact_edges_by_frame.get(fid, 0))
            if state in ("grip", "maintained", "attached"):
                if edges < min_edges:
                    iv_ok = False
                    findings.append({
                        "code": "temporal-grip-insufficient",
                        "frame": fid,
                        "interval": f"[{sf}, {ef})",
                        "state": state,
                        "edges": edges,
                        "min_contact_edges": min_edges,
                    })
            elif state in ("detached", "free") and req_detached:
                if edges > 0:
                    iv_ok = False
                    findings.append({
                        "code": "temporal-detach-violated",
                        "frame": fid,
                        "interval": f"[{sf}, {ef})",
                        "state": state,
                        "edges": edges,
                    })
        evaluated.append({
            "interval": f"[{sf}, {ef})",
            "state": state,
            "frames": fids,
            "passed": iv_ok,
        })

    return {
        "state": "FAIL" if findings else "PASS",
        "evaluated_intervals": evaluated,
        "findings": findings,
    }


def _principal_axis_length(mask: np.ndarray) -> Optional[float]:
    """Major principal-axis span (diagnostic only; NEVER standalone anatomy truth)."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    if len(xs) == 1:
        return 1.0
    pts = np.column_stack([xs.astype(np.float64), ys.astype(np.float64)])
    cov = np.cov(pts, rowvar=False)
    eigvals, eigvecs = np.linalg.eigh(cov)
    major = eigvecs[:, int(np.argmax(eigvals))]
    proj = (pts - pts.mean(axis=0)) @ major
    return float(proj.max() - proj.min() + 1.0)


def extract_part_motion_diagnostics(
    spec: Any,
    frames: Sequence[Any],
    *,
    grip_contracts: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Compute B20-valid M1/M2 per-part mask/centroid/extent/grip telemetry without inventing pivots."""
    from .qa import check_grip_contracts

    anat = getattr(spec, "anatomy_spec", None)
    if anat is None:
        return {"state": "NOT_APPLICABLE", "reason": "spec has no anatomy_spec"}

    part_names = list(anat.part_names)
    per_frame: List[Dict[str, Any]] = []
    f0_centroids: Dict[str, Optional[Tuple[float, float]]] = {}

    for idx_f, rf in enumerate(frames):
        pgrid = (
            rf.m2_state.stack.comp_part
            if getattr(rf, "m2_state", None) is not None
            else (rf.m1_state.part_grid if getattr(rf, "m1_state", None) is not None else None)
        )
        parts_info: Dict[str, Any] = {}
        if pgrid is not None:
            for pname in part_names:
                pidx = anat.part_to_idx[pname]
                mask = pgrid == pidx
                area = int(mask.sum())
                if area > 0:
                    ys, xs = np.nonzero(mask)
                    cx, cy = float(xs.mean()), float(ys.mean())
                    bbox = [int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]
                    paxis = _principal_axis_length(mask)
                else:
                    cx, cy, bbox, paxis = None, None, None, None
                if idx_f == 0:
                    f0_centroids[pname] = (cx, cy) if cx is not None else None
                c0 = f0_centroids.get(pname)
                disp = math.hypot(cx - c0[0], cy - c0[1]) if (cx is not None and c0 is not None) else None
                parts_info[pname] = {
                    "area_px": area,
                    "bbox": bbox,
                    "centroid": [round(cx, 3), round(cy, 3)] if cx is not None else None,
                    "centroid_disp_from_f0_px": round(disp, 3) if disp is not None else None,
                    "principal_axis_extent_px": round(paxis, 3) if paxis is not None else None,
                }
        g_findings, _ = check_grip_contracts(pgrid, part_names, grip_contracts, frame_id=rf.spec.id)
        per_frame.append({
            "frame_id": rf.spec.id,
            "kind": rf.spec.kind,
            "parts": parts_info,
            "grip_failures": g_findings,
        })

    return {
        "schema": "pixelsmith-derived-part-diagnostics/1",
        "subject": spec.name,
        "mask_extent_warning": "diagnostic_only_not_anatomy_truth",
        "coordinate_conventions": dict(COORDINATE_CONVENTIONS),
        "frames": per_frame,
    }
