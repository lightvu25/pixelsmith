"""Hard asymmetric fixed ground-plane engine (`ground_y`) and suite ground parity."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .anatomy import (
    PART_NONE,
    SpecError,
    _longest_workspace_prefix,
    _walk_contained_dir,
    check_no_approval_keys,
    is_int_strict,
    is_symlink_or_junction,
    verify_entry_contained,
)
from .grid import TRANSPARENT
from .layers import SEG_NONE
from .vfx_ops import extract_non_vfx_grid

GROUND_POLICIES: Tuple[str, ...] = ("fixed_floor", "unconstrained")


def is_detail_overlay_layer(layer_id: str) -> bool:
    """Return True iff `layer_id` is the canonical Pass-2 body-detail overlay layer."""
    return layer_id == "detail_overlay"


def is_fixed_floor_enforced(spec: Any) -> bool:
    """Return True when the asymmetric fixed ground plane (`y <= ground_y`) is enforced.

    - `ground_policy == "fixed_floor"` -> True
    - `ground_policy == "unconstrained"` -> False
    - `ground_policy is None` (legacy spec) -> True iff `anchor == "bottom"`
    """
    gp = getattr(spec, "ground_policy", None)
    if gp == "fixed_floor":
        return True
    if gp == "unconstrained":
        return False
    if gp is None:
        return getattr(spec, "anchor", "bottom") == "bottom"
    return False


def _ground_opaque_mask(rf: Any, spec: Any) -> np.ndarray:
    """Return `(H, W)` bool mask of non-VFX body pixels union `detail_overlay` layer pixels."""
    if hasattr(rf, "grid"):
        nv = extract_non_vfx_grid(rf, spec)
        mask = np.asarray(nv.data >= 0, dtype=bool).copy()
        m2 = getattr(rf, "m2_state", None)
        if m2 is not None and isinstance(getattr(m2, "layer_colors", None), dict):
            for lid, c_arr in m2.layer_colors.items():
                if is_detail_overlay_layer(lid):
                    mask |= c_arr >= 0
        return mask
    return np.asarray(rf.data >= 0, dtype=bool).copy()


def _max_opaque_y(mask: np.ndarray) -> Optional[int]:
    ys = np.nonzero(mask.any(axis=1))[0]
    return int(ys.max()) if len(ys) else None


def _validate_ground_y(val: Any, canvas_h: Optional[int], ctx: str) -> int:
    if not is_int_strict(val):
        raise SpecError(f"{ctx}: ground_y must be an integer, got {val!r}", code="invalid-field-type")
    gy = int(val)
    if gy < 0 or (canvas_h is not None and gy >= canvas_h):
        raise SpecError(
            f"{ctx}: ground_y={gy} out of bounds for canvas height {canvas_h}",
            code="invalid-spec-field",
        )
    return gy


def _lookup_workspace_style_ground_y(spec: Any, canvas_h: Optional[int]) -> Optional[int]:
    """Lookup sibling/parent `style.json["ground_y"]` strictly inside trusted `spec.workspace_root`."""
    w_root_raw = getattr(spec, "workspace_root", None)
    spec_path = getattr(spec, "path", None)
    if w_root_raw is None or spec_path is None:
        return None
    w_root_p = Path(w_root_raw)
    if is_symlink_or_junction(w_root_p):
        raise SpecError(
            f"path-escapes-trusted-root: symlink/junction workspace_root {w_root_p}",
            code="path-escapes-trusted-root",
        )
    if not w_root_p.exists() or not w_root_p.is_dir():
        return None
    w_root = w_root_p.resolve(strict=True)

    spec_dir_abs = Path(os.path.abspath(spec_path)).parent
    if not spec_dir_abs.exists():
        return None
    p0 = _longest_workspace_prefix(spec_dir_abs, w_root, SpecError)
    _walk_contained_dir(spec_dir_abs, p0, w_root, w_root, SpecError)

    cur = spec_dir_abs
    while True:
        if is_symlink_or_junction(cur):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction {cur}",
                code="path-escapes-trusted-root",
            )
        cur_res = cur.resolve(strict=True)
        if not cur_res.is_relative_to(w_root):
            break
        cand = cur / "style.json"
        if is_symlink_or_junction(cand):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction {cand}",
                code="path-escapes-trusted-root",
            )
        if cand.exists():
            res_style, _ = verify_entry_contained(cand, w_root, err_cls=SpecError)
            try:
                raw_style = json.loads(res_style.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise SpecError(f"{res_style}: invalid JSON ({exc})", code="invalid-spec-field") from exc
            if isinstance(raw_style, dict):
                check_no_approval_keys(raw_style, err_cls=SpecError)
                if "ground_y" in raw_style and raw_style["ground_y"] is not None:
                    return _validate_ground_y(raw_style["ground_y"], canvas_h, f"{res_style}: ground_y")
        if cur_res == w_root or cur == cur.parent:
            break
        cur = cur.parent
    return None


def resolve_ground_y(
    spec: Any,
    frames: Sequence[Any],
    *,
    style_ground_y: Optional[int] = None,
) -> Optional[int]:
    """Resolve authoritative `ground_y` with strict precedence.

    1. Explicit `spec.ground_y` (validated `0 <= ground_y < canvas_h`).
    2. Explicit `style_ground_y` arg, else containment-checked sibling/parent
       `style.json["ground_y"]` strictly inside trusted `spec.workspace_root`.
    3. Frame-0 lowest opaque row across non-VFX body layers union `detail_overlay`
       (returns `None` if frame 0 is completely empty).
    """
    canvas_h: Optional[int] = None
    if frames:
        g0 = frames[0].grid if hasattr(frames[0], "grid") else frames[0]
        canvas_h = int(g0.height)

    spec_gy = getattr(spec, "ground_y", None)
    if spec_gy is not None:
        return _validate_ground_y(spec_gy, canvas_h, "spec.ground_y")

    if style_ground_y is not None:
        return _validate_ground_y(style_ground_y, canvas_h, "style_ground_y")

    ws_gy = _lookup_workspace_style_ground_y(spec, canvas_h)
    if ws_gy is not None:
        return ws_gy

    if not frames:
        return None
    return _max_opaque_y(_ground_opaque_mask(frames[0], spec))


def evaluate_ground_plane(
    spec: Any,
    frames: Sequence[Any],
    *,
    style_ground_y: Optional[int] = None,
) -> Tuple[Optional[int], List[Dict[str, Any]]]:
    """Evaluate asymmetric ground-plane contract (`0px` downward penetration, upward lift allowed).

    Returns `(ground_y, findings)`. Checks every frame `0..N-1` across non-VFX body pixels
    union `detail_overlay` pixels.
    """
    ground_y = resolve_ground_y(spec, frames, style_ground_y=style_ground_y)
    if not is_fixed_floor_enforced(spec) or ground_y is None:
        return ground_y, []

    findings: List[Dict[str, Any]] = []
    for idx, rf in enumerate(frames):
        mask = _ground_opaque_mask(rf, spec)
        if ground_y + 1 >= mask.shape[0]:
            continue
        below = mask[ground_y + 1 :, :]
        if not below.any():
            continue
        rel_ys, xs = np.nonzero(below)
        ys = rel_ys + (ground_y + 1)
        max_y = int(ys.max())
        pen_px = int(max_y - ground_y)
        coords = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
        fid = rf.spec.id if hasattr(rf, "spec") else f"f{idx}"
        findings.append({
            "level": "fail",
            "tier": "tier2_contracts",
            "code": "ground-plane-penetration",
            "frame": fid,
            "ground_y": int(ground_y),
            "max_y": max_y,
            "penetration_px": pen_px,
            "coords": coords[:32],
            "count": len(coords),
            "message": (
                f"frame {idx} ({fid}): {len(coords)} pixel(s) penetrate below ground_y={ground_y} "
                f"(max_y={max_y}, +{pen_px}px downward penetration)."
            ),
        })
    return ground_y, findings


def evaluate_suite_ground_parity(
    clip_ground_map: Mapping[str, Tuple[bool, Optional[int]]],
) -> List[Dict[str, Any]]:
    """Verify all fixed-floor animation clips in a character suite share one `ground_y`."""
    enforced_clips: Dict[str, int] = {}
    for clip_name, (enforced, gy) in clip_ground_map.items():
        if bool(enforced) and gy is not None:
            enforced_clips[str(clip_name)] = int(gy)
    if len(enforced_clips) < 2:
        return []
    if len(set(enforced_clips.values())) <= 1:
        return []
    ordered = dict(sorted(enforced_clips.items()))
    summary = ", ".join(f"{k}={v}" for k, v in ordered.items())
    return [{
        "level": "fail",
        "tier": "tier2_contracts",
        "code": "suite-ground-plane-mismatch",
        "clips": ordered,
        "message": (
            f"fixed-floor clips disagree on ground_y ({summary}); "
            "all fixed-floor clips in a character suite must share one ground_y."
        ),
    }]


def clamp_grid_to_ground_y(
    layer_colors: Dict[str, np.ndarray],
    layer_parts: Dict[str, np.ndarray],
    layer_segs: Dict[str, np.ndarray],
    ground_y: int,
    *,
    non_vfx_layers: Sequence[str],
    layer_normals: Optional[Dict[str, np.ndarray]] = None,
    composite_normal: Optional[np.ndarray] = None,
) -> int:
    """Shift all `non_vfx_layers` arrays upward in-place when `max_y > ground_y`.

    Clamps upward shift so the top opaque row does not move `< 0`. Returns applied `dy <= 0`.
    """
    min_y: Optional[int] = None
    max_y: Optional[int] = None
    for lid in non_vfx_layers:
        c = layer_colors.get(lid)
        if c is None:
            continue
        ys = np.nonzero((c >= 0).any(axis=1))[0]
        if not len(ys):
            continue
        lo, hi = int(ys.min()), int(ys.max())
        min_y = lo if min_y is None else min(min_y, lo)
        max_y = hi if max_y is None else max(max_y, hi)

    if max_y is None or min_y is None or max_y <= int(ground_y):
        return 0

    excess = max_y - int(ground_y)
    shift_up = min(excess, min_y)
    if shift_up <= 0:
        return 0

    for lid in non_vfx_layers:
        if lid in layer_colors:
            arr = layer_colors[lid]
            arr[:-shift_up, :] = arr[shift_up:, :].copy()
            arr[-shift_up:, :] = TRANSPARENT
        if lid in layer_parts:
            arr = layer_parts[lid]
            arr[:-shift_up, :] = arr[shift_up:, :].copy()
            arr[-shift_up:, :] = PART_NONE
        if lid in layer_segs:
            arr = layer_segs[lid]
            arr[:-shift_up, :] = arr[shift_up:, :].copy()
            arr[-shift_up:, :] = SEG_NONE
        if layer_normals is not None and lid in layer_normals:
            narr = layer_normals[lid]
            narr[:-shift_up, :, :] = narr[shift_up:, :, :].copy()
            narr[-shift_up:, :, 0] = 0.0
            narr[-shift_up:, :, 1] = 0.0
            narr[-shift_up:, :, 2] = 1.0

    if composite_normal is not None:
        composite_normal[:-shift_up, :, :] = composite_normal[shift_up:, :, :].copy()
        composite_normal[-shift_up:, :, 0] = 0.0
        composite_normal[-shift_up:, :, 1] = 0.0
        composite_normal[-shift_up:, :, 2] = 1.0

    return -int(shift_up)


def compute_ground_pivot_norm_unity(canvas_height: int, ground_y: int) -> List[float]:
    """Return Unity bottom-up normalized pivot `[0.5, y_norm]` aligned to the bottom edge of `ground_y`."""
    if not is_int_strict(canvas_height) or int(canvas_height) < 1:
        raise SpecError(
            f"canvas_height must be a positive integer, got {canvas_height!r}",
            code="invalid-spec-field",
        )
    ch = int(canvas_height)
    gy = _validate_ground_y(ground_y, ch, "compute_ground_pivot_norm_unity")
    return [0.5, round((ch - (gy + 1)) / float(ch), 6)]
