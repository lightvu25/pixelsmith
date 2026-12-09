"""Wave 3 (System B) — Two-Level Repair Scope Control & FrameSpec.base DAG Protection.

Implements:
  - Closed schema `pixelsmith-repair-scope/1`.
  - Level-1 direct `(frame, layer)` invariance outside `TargetRegion ∪ PermittedCoupledMask`,
    explicitly permitting valid `UNDERPAINT_REVEAL` when lower-layer bytes are unchanged.
  - Level-2 `FrameSpec.base` DAG transitive closure rebuild & downstream regression detection
    (supporting chains, trees, and star graphs without forcing star topology).
"""
from __future__ import annotations

import copy
import json
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .anatomy import (
    SpecError,
    check_closed_keys,
    check_no_approval_keys,
    is_int_strict,
)
from .layers import load_mask_grid
from .provenance import LINEAGE_UNDERPAINT_REVEAL, _frame_composite_lineage

REPAIR_SCOPE_SCHEMA = "pixelsmith-repair-scope/1"

_SCOPE_REQ = {"schema", "reason"}
_SCOPE_OPT = {
    "target_frames",
    "target_layers",
    "target_parts",
    "target_regions",
    "permitted_coupled_mask",
    "permitted_coupled_parts",
    "allow_underpaint_reveal",
    "isolated_only",
    "static_files_modified",
}


class RepairScopeError(SpecError):
    """Invalid repair_scope.json schema or snapshot mismatch."""


def _validate_rects(rects: Any, label: str) -> List[Tuple[int, int, int, int]]:
    if not isinstance(rects, list):
        raise RepairScopeError(f"invalid-field-type: {label} must be a list of [x,y,w,h]", code="invalid-field-type")
    out: List[Tuple[int, int, int, int]] = []
    for idx, r in enumerate(rects):
        if not isinstance(r, list) or len(r) != 4 or not all(is_int_strict(v) for v in r):
            raise RepairScopeError(f"invalid-field-type: {label}[{idx}] must be [x,y,w,h] ints", code="invalid-field-type")
        if r[2] < 1 or r[3] < 1:
            raise RepairScopeError(f"invalid-spec-field: {label}[{idx}] width/height must be >= 1", code="invalid-spec-field")
        out.append((int(r[0]), int(r[1]), int(r[2]), int(r[3])))
    return out


def validate_repair_scope(raw: Any, *, scope_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Validate closed `pixelsmith-repair-scope/1` schema."""
    check_no_approval_keys(raw, err_cls=RepairScopeError)
    obj = check_closed_keys(raw, _SCOPE_REQ, _SCOPE_OPT, "repair_scope.json", err_cls=RepairScopeError)
    if obj["schema"] != REPAIR_SCOPE_SCHEMA:
        raise RepairScopeError(
            f"invalid-spec-field: repair scope schema must be {REPAIR_SCOPE_SCHEMA!r}",
            code="invalid-spec-field",
        )
    if not isinstance(obj["reason"], str) or not obj["reason"].strip():
        raise RepairScopeError("invalid-field-type: repair_scope.reason must be non-empty string", code="invalid-field-type")

    out = copy.deepcopy(obj)
    tf = out.get("target_frames", "all")
    if tf != "all":
        if not isinstance(tf, list) or not tf or not all(isinstance(x, str) and x.strip() for x in tf):
            raise RepairScopeError("invalid-field-type: target_frames must be 'all' or non-empty list of frame ids", code="invalid-field-type")
    out["target_frames"] = tf

    for list_key in ("target_layers", "target_parts", "permitted_coupled_parts", "static_files_modified"):
        if list_key in out and out[list_key] is not None:
            val = out[list_key]
            if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
                raise RepairScopeError(f"invalid-field-type: {list_key} must be a list of strings", code="invalid-field-type")

    if "target_regions" in out and out["target_regions"] is not None:
        _validate_rects(out["target_regions"], "target_regions")

    pcm = out.get("permitted_coupled_mask")
    if pcm is not None:
        if isinstance(pcm, list):
            _validate_rects(pcm, "permitted_coupled_mask")
        elif isinstance(pcm, str):
            if scope_dir is not None:
                from .anatomy import resolve_contained_file

                sroot = Path(scope_dir).resolve(strict=True)
                resolve_contained_file(sroot, pcm, sroot, sroot, max_leading_up=0, err_cls=RepairScopeError)
        else:
            raise RepairScopeError(
                "invalid-field-type: permitted_coupled_mask must be a list of [x,y,w,h] rects or .mask path",
                code="invalid-field-type",
            )

    for bkey, default_v in (("allow_underpaint_reveal", True), ("isolated_only", False)):
        val = out.get(bkey, default_v)
        if not isinstance(val, bool):
            raise RepairScopeError(f"invalid-field-type: {bkey} must be boolean", code="invalid-field-type")
        out[bkey] = val

    return out


def load_repair_scope(path: str | Path) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise RepairScopeError(f"repair scope not found: {p}", code="missing-referenced-file")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RepairScopeError(f"{p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    return validate_repair_scope(raw, scope_dir=p.parent)


# ---------------------------------------------------------------------------
# Pre-Repair Snapshot Serialization (in-memory & .npz)
# ---------------------------------------------------------------------------


def capture_snapshot(spec, frames: Sequence[Any]) -> Dict[str, Any]:
    """Capture exact pre-repair (frame, layer) raster snapshot for Level-1 & Level-2 checks."""
    snap_frames: Dict[str, Dict[str, Any]] = {}
    for rf in frames:
        fid = rf.spec.id
        entry: Dict[str, Any] = {
            "grid": rf.grid.data.copy(),
            "part_grid": None,
            "layer_colors": {},
            "layer_parts": {},
            "layer_segments": {},
        }
        if rf.m2_state is not None and spec.layers_spec is not None:
            entry["part_grid"] = rf.m2_state.stack.comp_part.copy()
            for ld in spec.layers_spec.layers:
                entry["layer_colors"][ld.id] = rf.m2_state.layer_colors[ld.id].copy()
                entry["layer_parts"][ld.id] = rf.m2_state.layer_parts[ld.id].copy()
                entry["layer_segments"][ld.id] = rf.m2_state.layer_segments[ld.id].copy()
        elif rf.m1_state is not None:
            entry["part_grid"] = rf.m1_state.part_grid.copy()
        snap_frames[fid] = entry
    return {
        "spec_name": spec.name,
        "frame_order": [rf.spec.id for rf in frames],
        "layer_order": [ld.id for ld in spec.layers_spec.layers] if spec.layers_spec is not None else [],
        "frames": snap_frames,
    }


def save_snapshot(snapshot: Dict[str, Any], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "spec_name": snapshot["spec_name"],
        "frame_order": snapshot["frame_order"],
        "layer_order": snapshot["layer_order"],
    }
    arrays: Dict[str, np.ndarray] = {
        "__meta__": np.frombuffer(json.dumps(meta).encode("utf-8"), dtype=np.uint8)
    }
    for i, fid in enumerate(snapshot["frame_order"]):
        f = snapshot["frames"][fid]
        arrays[f"f{i}_grid"] = f["grid"]
        if f["part_grid"] is not None:
            arrays[f"f{i}_part"] = f["part_grid"]
        for j, lid in enumerate(snapshot["layer_order"]):
            if lid in f["layer_colors"]:
                arrays[f"f{i}_l{j}_c"] = f["layer_colors"][lid]
                arrays[f"f{i}_l{j}_p"] = f["layer_parts"][lid]
                arrays[f"f{i}_l{j}_s"] = f["layer_segments"][lid]
    np.savez_compressed(str(p), **arrays)
    return p


def load_snapshot(path: str | Path) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise RepairScopeError(f"snapshot not found: {p}", code="missing-referenced-file")
    with np.load(str(p)) as data:
        meta = json.loads(bytes(data["__meta__"].tolist()).decode("utf-8"))
        snap_frames: Dict[str, Dict[str, Any]] = {}
        for i, fid in enumerate(meta["frame_order"]):
            entry: Dict[str, Any] = {
                "grid": data[f"f{i}_grid"].astype(np.int16),
                "part_grid": data[f"f{i}_part"].astype(np.int16) if f"f{i}_part" in data else None,
                "layer_colors": {},
                "layer_parts": {},
                "layer_segments": {},
            }
            for j, lid in enumerate(meta["layer_order"]):
                if f"f{i}_l{j}_c" in data:
                    entry["layer_colors"][lid] = data[f"f{i}_l{j}_c"].astype(np.int16)
                    entry["layer_parts"][lid] = data[f"f{i}_l{j}_p"].astype(np.int16)
                    entry["layer_segments"][lid] = data[f"f{i}_l{j}_s"].astype(np.int16)
            snap_frames[fid] = entry
        meta["frames"] = snap_frames
        return meta


# ---------------------------------------------------------------------------
# FrameSpec.base DAG Transitive Closure (Level 2)
# ---------------------------------------------------------------------------


def compute_base_dag(spec) -> Dict[str, List[str]]:
    """Return adjacency map: base_frame_id -> direct dependent child frame_ids."""
    children: Dict[str, List[str]] = {"master": []}
    for fs in spec.frames:
        children.setdefault(fs.id, [])
    for fs in spec.frames:
        if fs.base:
            children.setdefault(fs.base, []).append(fs.id)
    return children


def compute_downstream_frames(
    spec,
    seed_frames: Sequence[str],
    *,
    static_files_modified: bool = False,
    temporal_dag: Optional[Dict[str, List[str]]] = None,
) -> Tuple[List[str], Dict[str, List[str]]]:
    """Compute transitive downstream descendants via `FrameSpec.base` DAG union `temporal_dag`."""
    if static_files_modified:
        return [fs.id for fs in spec.frames], {fs.id: ["static", fs.id] for fs in spec.frames}

    children = compute_base_dag(spec)
    if temporal_dag:
        for src_id, deps in temporal_dag.items():
            lst = children.setdefault(src_id, [])
            for d_id in deps:
                if d_id != src_id and d_id not in lst:
                    lst.append(d_id)
    seed_set = set(seed_frames)
    q: deque[Tuple[str, List[str]]] = deque()
    for s in seed_frames:
        q.append((s, [s]))
    visited: Set[str] = set(seed_set)
    paths: Dict[str, List[str]] = {}
    while q:
        cur, path = q.popleft()
        for ch in children.get(cur, []):
            if ch not in visited:
                visited.add(ch)
                p_ch = path + [ch]
                paths[ch] = p_ch
                q.append((ch, p_ch))
    order = [fs.id for fs in spec.frames if fs.id in paths]
    return order, paths


# ---------------------------------------------------------------------------
# Level-1 & Level-2 Verification Engine
# ---------------------------------------------------------------------------


def _build_allowed_mask(
    h: int,
    w: int,
    scope: Dict[str, Any],
    *,
    spec,
    before_entry: Dict[str, Any],
    after_rf: Any,
    layer_id: Optional[str] = None,
    scope_dir: Optional[Path] = None,
) -> np.ndarray:
    """Compute boolean `TargetRegion ∪ PermittedCoupledMask` mask for a frame/layer."""
    mask = np.zeros((h, w), dtype=bool)
    has_spatial_filter = False

    # 1. Explicit target_regions rects
    if scope.get("target_regions"):
        has_spatial_filter = True
        for rx, ry, rw, rh in scope["target_regions"]:
            x0, y0 = max(0, rx), max(0, ry)
            x1, y1 = min(w, rx + rw), min(h, ry + rh)
            if x0 < x1 and y0 < y1:
                mask[y0:y1, x0:x1] = True

    # 2. Permitted coupled mask (rects or .mask file)
    pcm = scope.get("permitted_coupled_mask")
    if pcm is not None:
        has_spatial_filter = True
        if isinstance(pcm, list):
            for rx, ry, rw, rh in pcm:
                x0, y0 = max(0, rx), max(0, ry)
                x1, y1 = min(w, rx + rw), min(h, ry + rh)
                if x0 < x1 and y0 < y1:
                    mask[y0:y1, x0:x1] = True
        elif isinstance(pcm, str):
            mp = (scope_dir / pcm).resolve() if scope_dir is not None else Path(pcm)
            m_arr = load_mask_grid(str(mp))
            if m_arr.shape != (h, w):
                raise RepairScopeError(f"permitted_coupled_mask shape {m_arr.shape} != {(h, w)}", code="grid-dimension-mismatch")
            mask |= m_arr

    # 3. Target parts + permitted coupled parts (union of pre & post ownership footprints)
    allowed_parts = set(scope.get("target_parts") or []) | set(scope.get("permitted_coupled_parts") or [])
    if allowed_parts:
        has_spatial_filter = True
        if spec.anatomy_spec is not None:
            p_indices = {spec.anatomy_spec.part_to_idx[p] for p in allowed_parts if p in spec.anatomy_spec.part_to_idx}
            if layer_id is not None and after_rf.m2_state is not None:
                bp = before_entry["layer_parts"].get(layer_id)
                ap = after_rf.m2_state.layer_parts.get(layer_id)
                for pidx in p_indices:
                    if bp is not None:
                        mask |= (bp == pidx)
                    if ap is not None:
                        mask |= (ap == pidx)
            else:
                bp = before_entry.get("part_grid")
                ap = (
                    after_rf.m2_state.stack.comp_part
                    if after_rf.m2_state is not None
                    else (after_rf.m1_state.part_grid if after_rf.m1_state is not None else None)
                )
                for pidx in p_indices:
                    if bp is not None:
                        mask |= (bp == pidx)
                    if ap is not None:
                        mask |= (ap == pidx)

    # If the scope specifies NO spatial/part restriction (only target_frames / target_layers),
    # then every pixel inside the target frame/layer is permitted.
    if not has_spatial_filter:
        mask[:, :] = True
    return mask


def verify_repair_scope(
    before_snapshot: Dict[str, Any],
    after_frames: Sequence[Any],
    spec,
    scope: Dict[str, Any],
    *,
    op_table: Optional[Any] = None,
    scope_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute Level-1 direct `(frame, layer)` invariance and Level-2 `FrameSpec.base` DAG verification."""
    scope = validate_repair_scope(scope, scope_dir=scope_dir)
    after_by_id = {rf.spec.id: rf for rf in after_frames}
    all_fids = [rf.spec.id for rf in after_frames]
    target_frames: Set[str] = set(all_fids) if scope["target_frames"] == "all" else set(scope["target_frames"])
    target_layers: Optional[Set[str]] = set(scope["target_layers"]) if scope.get("target_layers") else None
    static_mod = bool(scope.get("static_files_modified"))
    allow_reveal = bool(scope.get("allow_underpaint_reveal", True))
    isolated_only = bool(scope.get("isolated_only", False))

    temporal_dag = getattr(op_table, "temporal_dag", None) if op_table is not None else None
    downstream_list, downstream_paths = compute_downstream_frames(
        spec,
        sorted(target_frames),
        static_files_modified=static_mod,
        temporal_dag=temporal_dag,
    )
    downstream_only = [fid for fid in downstream_list if fid not in target_frames]
    downstream_set = set(downstream_only)

    findings: List[Dict[str, Any]] = []
    valid_underpaint_reveals = 0
    total_changed_in_scope = 0

    for rf in after_frames:
        fid = rf.spec.id
        if fid not in before_snapshot["frames"]:
            continue
        b_entry = before_snapshot["frames"][fid]
        h, w = rf.grid.height, rf.grid.width
        is_target = fid in target_frames
        is_downstream = fid in downstream_set
        lin = _frame_composite_lineage(rf)

        # ---- CASE 1: Unrelated frame (neither target nor Level-2 downstream) -> MUST have 0px diff
        if not is_target and not is_downstream:
            diff_g = rf.grid.data != b_entry["grid"]
            if diff_g.any():
                ys, xs = np.nonzero(diff_g)
                coords = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
                findings.append({
                    "level": "fail",
                    "tier": "tier2_contracts",
                    "code": "repair-scope-violation",
                    "frame": fid,
                    "layer": None,
                    "coords": coords[:32],
                    "count": len(coords),
                    "message": f"frame ({fid}): {len(coords)} pixel(s) mutated outside target_frames {sorted(target_frames)}.",
                })
            continue

        # ---- CASE 2: Level-2 Downstream Frame (not directly targeted, inherits via FrameSpec.base)
        if is_downstream:
            diff_g = rf.grid.data != b_entry["grid"]
            chain = " -> ".join(downstream_paths.get(fid, [fid]))
            if diff_g.any():
                if isolated_only:
                    ys, xs = np.nonzero(diff_g)
                    coords = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
                    findings.append({
                        "level": "fail",
                        "tier": "tier2_contracts",
                        "code": "downstream-base-regression",
                        "frame": fid,
                        "base_chain": chain,
                        "coords": coords[:32],
                        "count": len(coords),
                        "message": (
                            f"frame ({fid}) via base chain ({chain}): {len(coords)} pixel(s) mutated downstream "
                            f"while isolated_only=true; isolate frame on base='f0' or widen repair scope."
                        ),
                    })
                else:
                    # Allow propagated mutations strictly inside AllowedMask (or mapped via root_origin_xy)
                    allowed_comp = _build_allowed_mask(
                        h, w, scope, spec=spec, before_entry=b_entry, after_rf=rf, scope_dir=scope_dir
                    )
                    # Also accept displaced pixels whose Frame-0 root_origin_xy falls inside allowed_comp
                    if lin is not None:
                        ys_d, xs_d = np.nonzero(diff_g & (~allowed_comp))
                        illegals: List[Tuple[int, int]] = []
                        for py, px in zip(ys_d.tolist(), xs_d.tolist()):
                            if allow_reveal and int(lin.lineage_class[py, px]) == LINEAGE_UNDERPAINT_REVEAL:
                                valid_underpaint_reveals += 1
                                continue
                            rx, ry = int(lin.root_origin_xy[py, px, 0]), int(lin.root_origin_xy[py, px, 1])
                            if 0 <= rx < w and 0 <= ry < h and bool(allowed_comp[ry, rx]):
                                continue
                            illegals.append((px, py))
                    else:
                        ys_d, xs_d = np.nonzero(diff_g & (~allowed_comp))
                        illegals = [(int(x), int(y)) for y, x in zip(ys_d.tolist(), xs_d.tolist())]
                    if illegals:
                        findings.append({
                            "level": "fail",
                            "tier": "tier2_contracts",
                            "code": "downstream-base-regression",
                            "frame": fid,
                            "base_chain": chain,
                            "coords": illegals[:32],
                            "count": len(illegals),
                            "message": (
                                f"frame ({fid}) via base chain ({chain}): {len(illegals)} downstream pixel(s) mutated "
                                f"outside propagated repair scope."
                            ),
                        })
            continue

        # ---- CASE 3: Level-1 Target Frame Verification
        if rf.m2_state is not None and spec.layers_spec is not None:
            layer_unchanged: Dict[str, np.ndarray] = {}
            for ld in spec.layers_spec.layers:
                lid = ld.id
                b_c = b_entry["layer_colors"][lid]
                b_p = b_entry["layer_parts"][lid]
                b_s = b_entry["layer_segments"][lid]
                a_c = rf.m2_state.layer_colors[lid]
                a_p = rf.m2_state.layer_parts[lid]
                a_s = rf.m2_state.layer_segments[lid]
                changed_l = (a_c != b_c) | (a_p != b_p) | (a_s != b_s)
                layer_unchanged[lid] = ~changed_l

                if target_layers is not None and lid not in target_layers:
                    if changed_l.any():
                        ys, xs = np.nonzero(changed_l)
                        coords = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
                        findings.append({
                            "level": "fail",
                            "tier": "tier2_contracts",
                            "code": "repair-scope-violation",
                            "frame": fid,
                            "layer": lid,
                            "coords": coords[:32],
                            "count": len(coords),
                            "message": f"frame ({fid}) layer {lid!r}: {len(coords)} pixel(s) mutated outside target_layers {sorted(target_layers)}.",
                        })
                else:
                    allowed_l = _build_allowed_mask(
                        h, w, scope, spec=spec, before_entry=b_entry, after_rf=rf, layer_id=lid, scope_dir=scope_dir
                    )
                    bad_l = changed_l & (~allowed_l)
                    total_changed_in_scope += int((changed_l & allowed_l).sum())
                    if bad_l.any():
                        ys, xs = np.nonzero(bad_l)
                        coords = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
                        findings.append({
                            "level": "fail",
                            "tier": "tier2_contracts",
                            "code": "repair-scope-violation",
                            "frame": fid,
                            "layer": lid,
                            "coords": coords[:32],
                            "count": len(coords),
                            "message": f"frame ({fid}) layer {lid!r}: {len(coords)} pixel(s) mutated outside TargetRegion ∪ PermittedCoupledMask.",
                        })

            # Composite check with explicit UNDERPAINT_REVEAL allowance
            allowed_comp = _build_allowed_mask(
                h, w, scope, spec=spec, before_entry=b_entry, after_rf=rf, scope_dir=scope_dir
            )
            diff_comp_all = rf.grid.data != b_entry["grid"]
            if diff_comp_all.any():
                ys, xs = np.nonzero(diff_comp_all)
                illegal_comp: List[Tuple[int, int]] = []
                for py, px in zip(ys.tolist(), xs.tolist()):
                    top_li = int(rf.m2_state.stack.top_layer_idx[py, px])
                    top_lid = spec.layers_spec.layers[top_li].id if 0 <= top_li < len(spec.layers_spec.layers) else None
                    is_valid_reveal = (
                        allow_reveal
                        and lin is not None
                        and int(lin.lineage_class[py, px]) == LINEAGE_UNDERPAINT_REVEAL
                        and top_lid is not None
                        and bool(layer_unchanged[top_lid][py, px])
                    )
                    if is_valid_reveal:
                        valid_underpaint_reveals += 1
                    elif not bool(allowed_comp[py, px]):
                        illegal_comp.append((px, py))
                if illegal_comp:
                    findings.append({
                        "level": "fail",
                        "tier": "tier2_contracts",
                        "code": "repair-scope-violation",
                        "frame": fid,
                        "layer": "composite",
                        "coords": illegal_comp[:32],
                        "count": len(illegal_comp),
                        "message": (
                            f"frame ({fid}) composite: {len(illegal_comp)} pixel(s) changed outside repair scope "
                            f"without valid unchanged-layer UNDERPAINT_REVEAL."
                        ),
                    })
        else:
            # Flat or M1 frame check
            allowed_f = _build_allowed_mask(
                h, w, scope, spec=spec, before_entry=b_entry, after_rf=rf, scope_dir=scope_dir
            )
            changed_f = rf.grid.data != b_entry["grid"]
            if rf.m1_state is not None and b_entry["part_grid"] is not None:
                changed_f = changed_f | (rf.m1_state.part_grid != b_entry["part_grid"])
            total_changed_in_scope += int((changed_f & allowed_f).sum())
            bad_f = changed_f & (~allowed_f)
            if bad_f.any():
                ys, xs = np.nonzero(bad_f)
                coords = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
                findings.append({
                    "level": "fail",
                    "tier": "tier2_contracts",
                    "code": "repair-scope-violation",
                    "frame": fid,
                    "layer": None,
                    "coords": coords[:32],
                    "count": len(coords),
                    "message": f"frame ({fid}): {len(coords)} pixel(s) mutated outside TargetRegion ∪ PermittedCoupledMask.",
                })

    passed = len(findings) == 0
    history_entry = {
        "reason": scope["reason"],
        "target_frames": sorted(target_frames),
        "downstream_frames": downstream_only,
        "changed_in_scope_px": total_changed_in_scope,
        "valid_underpaint_reveals_px": valid_underpaint_reveals,
        "verdict": "PASS" if passed else "FAIL",
        "violation_count": len(findings),
    }
    if op_table is not None:
        op_table.repair_history.append(history_entry)

    return {
        "schema": REPAIR_SCOPE_SCHEMA,
        "state": "PASS" if passed else "FAIL",
        "target_frames": sorted(target_frames),
        "downstream_frames": downstream_only,
        "downstream_paths": downstream_paths,
        "changed_in_scope_px": total_changed_in_scope,
        "valid_underpaint_reveals_px": valid_underpaint_reveals,
        "findings": findings,
        "history_entry": history_entry,
    }
