"""Unified Read-Only Definition-of-Done Gate (`pixelsmith-gate-report/1`).

Enforces Pixelsmith's 12+f production frame floor, Tier-1 invariants, Tier-2
contracts (`visual_plan`, `choreography`/`motion_plan`, Policy B `anatomy.lock.json`),
M2/scene manifest parity, optional `build_missing=True` synthesis, and honest
Tier-4 human acceptance disclosure (`PENDING_HUMAN_REVIEW`) without faking sign-off.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .anatomy import (
    LockError,
    SpecError,
    _longest_workspace_prefix,
    _walk_contained_dir,
    check_anatomy_f0,
    check_no_approval_keys,
    establish_trusted_workspace_root,
    is_symlink_or_junction,
    load_anatomy,
    resolve_contained_file,
    validate_rel_posix_syntax,
    verify_anatomy_lock,
    verify_entry_contained,
)
from .anim import (
    _make_op_table,
    build as build_anim,
    load_spec,
    resolve_frames_with_motion_context,
    resolve_frames_with_trace,
)
from .choreo import evaluate_choreo_qa, load_choreography
from .export_layers import verify_standalone_manifest
from .grid import GridError, load_grid
from .ground import evaluate_suite_ground_parity, is_fixed_floor_enforced
from .layers import check_layers_f0, load_layers
from .normal_map import verify_normal_map_parity
from .output_package import verify_output_package
from .qa import evaluate_anim_qa, evaluate_scene_qa, evaluate_static_qa
from .review_pack import (
    AcceptanceError,
    verify_scene_acceptance,
)
from .safety import assert_tree_no_symlinks_or_junctions
from .scene import (
    SCENE_SCHEMA,
    build_scene_package,
    composite_scene_frames,
    load_scene_spec,
    render_scene_layers,
)
from .showcase import verify_showcase_gif
from .spec_compiler import WORK_ORDER_SCHEMA, validate_work_order
from .visual_plan import (
    VISUAL_PLAN_SCHEMA,
    load_visual_plan,
    verify_master_acceptance,
)

GATE_REPORT_SCHEMA = "pixelsmith-gate-report/1"
PRODUCTION_MIN_FRAMES_FLOOR = 12
EXEMPT_FRAME_FLOOR_STYLES = frozenset({"sketch", "limited"})
VALID_GATE_PROFILES = frozenset({"deliver", "review"})

_SECURITY_ERROR_CODES = frozenset({
    "path-escapes-trusted-root",
    "untrusted-workspace-root",
    "invalid-relative-path",
    "ai-approval-field-forbidden",
})

_T12_SEVERITY = {"PASS": 0, "INDETERMINATE": 1, "FAIL": 2}
_T3_SEVERITY = {"PASS": 0, "INDETERMINATE": 1, "WARNING": 2}
_T4_SEVERITY = {"PASS": 0, "PENDING_HUMAN_REVIEW": 1, "FAIL": 2}


def _normalize_profile(profile: str) -> str:
    key = str(profile).strip().lower()
    if key in ("deliver", "export"):
        return "deliver"
    if key in ("review", "advanced"):
        return "review"
    raise SpecError(
        f"unknown gate profile {profile!r}; choose from: deliver, review",
        code="invalid-spec-field",
    )


def _worst_state(states: Sequence[str], ranking: Dict[str, int], default: str = "PASS") -> str:
    if not states:
        return default
    best = states[0]
    best_rank = ranking.get(best, 0)
    for st in states[1:]:
        r = ranking.get(st, 0)
        if r > best_rank:
            best = st
            best_rank = r
    return best


def _append_unique(items: List[str], val: str) -> None:
    if val and val not in items:
        items.append(val)


def _establish_root_with_standalone_fallback(
    entry_file: Path,
    workspace_root: Optional[str],
) -> Tuple[Path, bool]:
    """Establish trusted workspace root, falling back to `entry_file.parent` outside repos."""
    if workspace_root is not None:
        return establish_trusted_workspace_root(entry_file, workspace_root=workspace_root, err_cls=SpecError), False
    try:
        return establish_trusted_workspace_root(entry_file, err_cls=SpecError), False
    except SpecError as exc:
        if exc.code != "untrusted-workspace-root":
            raise
        entry_abs = Path(os.path.abspath(entry_file))
        if is_symlink_or_junction(entry_abs) or is_symlink_or_junction(entry_abs.parent):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction target {entry_file}",
                code="path-escapes-trusted-root",
            ) from exc
        if entry_abs.parent == entry_abs.parent.parent:
            raise SpecError(
                "untrusted-workspace-root: filesystem root is forbidden",
                code="untrusted-workspace-root",
            ) from exc
        return entry_abs.parent.resolve(strict=True), True


def _discover_character_dir_anim_specs(
    char_dir: Path,
    w_root: Optional[Path] = None,
) -> List[Path]:
    """Discover `anims/*/spec.json` under `char_dir`, rejecting symlinks/junctions."""
    anims_dir = char_dir / "anims"
    if is_symlink_or_junction(anims_dir):
        raise SpecError(
            f"path-escapes-trusted-root: symlink/junction {anims_dir}",
            code="path-escapes-trusted-root",
        )
    if not anims_dir.exists() or not anims_dir.is_dir():
        return []
    if w_root is not None:
        _verify_contained_dir(anims_dir, char_dir, w_root)
    found: List[Path] = []
    for child in sorted(anims_dir.iterdir(), key=lambda p: p.name.lower()):
        if is_symlink_or_junction(child):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction {child}",
                code="path-escapes-trusted-root",
            )
        if not child.is_dir():
            continue
        cand = child / "spec.json"
        if is_symlink_or_junction(cand):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction {cand}",
                code="path-escapes-trusted-root",
            )
        if cand.is_file():
            if w_root is not None:
                res_sp, _ = verify_entry_contained(cand, w_root, err_cls=SpecError)
                found.append(res_sp)
            else:
                found.append(cand)
    return found


def _verify_contained_entry_dir(dir_path: Path, w_root: Path) -> Path:
    abs_dir = Path(os.path.abspath(dir_path))
    if is_symlink_or_junction(abs_dir):
        raise SpecError(
            f"path-escapes-trusted-root: symlink/junction {abs_dir}",
            code="path-escapes-trusted-root",
        )
    p0 = _longest_workspace_prefix(abs_dir, w_root, SpecError)
    return _walk_contained_dir(abs_dir, p0, w_root, w_root, SpecError)


def _resolve_target_entry(target_path: str | Path) -> Path:
    raw = Path(target_path)
    if is_symlink_or_junction(raw):
        raise SpecError(
            f"path-escapes-trusted-root: symlink/junction target {raw}",
            code="path-escapes-trusted-root",
        )
    if not raw.exists():
        raise SpecError(f"missing-referenced-file: target not found: {raw}", code="missing-referenced-file")
    if raw.is_dir():
        for name in ("work_order.json", "spec.json", "scene.json", "visual_plan.json"):
            cand = raw / name
            if is_symlink_or_junction(cand):
                raise SpecError(
                    f"path-escapes-trusted-root: symlink/junction entry {cand}",
                    code="path-escapes-trusted-root",
                )
            if cand.is_file():
                return cand
        if _discover_character_dir_anim_specs(raw):
            return raw
        raise SpecError(
            f"missing-referenced-file: no work_order.json, spec.json, scene.json, visual_plan.json, or anims/*/spec.json in {raw}",
            code="missing-referenced-file",
        )
    return raw


def _validate_writable_report_path(report_out: str | Path, w_root: Path) -> Path:
    """Verify writable report path stays inside `w_root` with zero symlinks/junctions (never creates dirs)."""
    raw_str = os.fspath(report_out)
    if not raw_str or "\x00" in raw_str:
        raise SpecError(f"invalid-relative-path: invalid report path {raw_str!r}", code="invalid-relative-path")
    raw_p = Path(raw_str)
    if not raw_p.is_absolute():
        cur = Path.cwd()
        for part in raw_p.parts:
            if part == ".":
                continue
            if part == "..":
                if cur.exists() and is_symlink_or_junction(cur):
                    raise SpecError(f"path-escapes-trusted-root: symlink/junction {cur}", code="path-escapes-trusted-root")
                cur = cur.parent
            else:
                cur = cur / part
                if is_symlink_or_junction(cur):
                    raise SpecError(f"path-escapes-trusted-root: symlink/junction {cur}", code="path-escapes-trusted-root")

    abs_out = Path(os.path.abspath(raw_str))
    if abs_out == w_root or abs_out == abs_out.parent:
        raise SpecError("invalid-relative-path: report_out cannot be workspace/filesystem root", code="invalid-relative-path")

    p0 = _longest_workspace_prefix(abs_out.parent, w_root, SpecError)
    walk = p0
    for seg in abs_out.parent.relative_to(p0).parts:
        walk = walk / seg
        if is_symlink_or_junction(walk):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {walk}", code="path-escapes-trusted-root")
        if walk.exists():
            if not walk.is_dir():
                raise SpecError(f"invalid-relative-path: {walk} is not a directory", code="invalid-relative-path")
            res = walk.resolve(strict=True)
            if not res.is_relative_to(w_root):
                raise SpecError(f"path-escapes-trusted-root: {walk} escapes workspace", code="path-escapes-trusted-root")

    if is_symlink_or_junction(abs_out):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction report path {abs_out}", code="path-escapes-trusted-root")
    if abs_out.exists():
        if abs_out.is_dir():
            raise SpecError(f"invalid-relative-path: report_out {abs_out} is a directory", code="invalid-relative-path")
        res_leaf = abs_out.resolve(strict=True)
        if not res_leaf.is_relative_to(w_root):
            raise SpecError(f"path-escapes-trusted-root: {abs_out} escapes workspace", code="path-escapes-trusted-root")
    return abs_out


def _verify_contained_dir(dir_path: Path, bound_root: Path, w_root: Path) -> Optional[Path]:
    """Verify directory (if present) stays inside `bound_root` and `w_root` with zero symlinks/junctions."""
    abs_dir = Path(os.path.abspath(dir_path))
    try:
        rel_parts = abs_dir.relative_to(bound_root).parts
    except ValueError as exc:
        raise SpecError(
            f"path-escapes-trusted-root: {abs_dir} escapes {bound_root}",
            code="path-escapes-trusted-root",
        ) from exc

    walk = bound_root
    for seg in rel_parts:
        walk = walk / seg
        if is_symlink_or_junction(walk):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {walk}", code="path-escapes-trusted-root")
        if walk.exists():
            res = walk.resolve(strict=True)
            if not res.is_relative_to(bound_root) or not res.is_relative_to(w_root):
                raise SpecError(f"path-escapes-trusted-root: {walk} escapes trusted root", code="path-escapes-trusted-root")
    if is_symlink_or_junction(abs_dir):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction {abs_dir}", code="path-escapes-trusted-root")
    if not abs_dir.exists():
        return None
    if not abs_dir.is_dir():
        raise SpecError(f"invalid-relative-path: {abs_dir} is not a directory", code="invalid-relative-path")
    res_dir = abs_dir.resolve(strict=True)
    if not res_dir.is_relative_to(bound_root) or not res_dir.is_relative_to(w_root):
        raise SpecError(f"path-escapes-trusted-root: {res_dir} escapes trusted root", code="path-escapes-trusted-root")
    assert_tree_no_symlinks_or_junctions(res_dir)
    return res_dir


def _read_json_contained(path: Path, w_root: Path) -> Tuple[Any, Path]:
    res_p, _ = verify_entry_contained(path, w_root, err_cls=SpecError)
    try:
        raw = json.loads(res_p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SpecError(f"{res_p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    check_no_approval_keys(raw, err_cls=SpecError)
    return raw, res_p


def _reraises_security_error(exc: BaseException) -> None:
    if getattr(exc, "code", None) in _SECURITY_ERROR_CODES:
        raise exc


def _exc_code(exc: BaseException, fallback: str = "spec-error") -> str:
    code = getattr(exc, "code", None)
    if code:
        return str(code)
    if isinstance(exc, GridError):
        return "invalid-grid"
    return fallback


def _resolve_acceptance_file(base_dir: Path, filename: str, w_root: Path) -> Optional[Path]:
    """Locate an acceptance JSON under `base_dir` or `base_dir/out/review_pack/` with containment checks."""
    cand = base_dir / filename
    if not cand.exists() and not is_symlink_or_junction(cand):
        rp_cand = base_dir / "out" / "review_pack" / filename
        if is_symlink_or_junction(rp_cand):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {rp_cand}", code="path-escapes-trusted-root")
        if rp_cand.exists():
            cand = rp_cand
    if is_symlink_or_junction(cand):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction {cand}", code="path-escapes-trusted-root")
    if not cand.exists():
        return None
    _read_json_contained(cand, w_root)
    return cand


def _merge_qa_report(
    qa_rep: Dict[str, Any],
    *,
    t1_state: str,
    t2_state: str,
    t3_state: str,
    codes: List[str],
    tier3_warnings: List[str],
    messages: List[str],
) -> Tuple[str, str, str]:
    """Merge a `pixelsmith-qa-report/1` dict into running tier states and diagnostic lists."""
    t1_out = _worst_state([t1_state, qa_rep["tier1_invariants"]["state"]], _T12_SEVERITY)
    t2_out = _worst_state([t2_state, qa_rep["tier2_contracts"]["state"]], _T12_SEVERITY)
    t3_out = _worst_state([t3_state, qa_rep["tier3_heuristics"]["state"]], _T3_SEVERITY)
    for f in qa_rep["findings"]:
        tier = f.get("tier")
        code = str(f.get("code", ""))
        if tier in ("tier1_invariants", "tier2_contracts"):
            _append_unique(codes, code)
            if f.get("message"):
                _append_unique(messages, str(f["message"]))
        elif tier == "tier3_heuristics" and f.get("level") in ("fail", "warn"):
            _append_unique(tier3_warnings, code)
    for ind in qa_rep["indeterminate_checks"]:
        if ind.get("tier") in ("tier1_invariants", "tier2_contracts"):
            _append_unique(codes, str(ind["check"]))
            _append_unique(messages, f"{ind['check']}: {ind['reason']}")
    return t1_out, t2_out, t3_out


def _compute_deliverable_passed(
    *,
    profile: str,
    t1_state: str,
    t2_state: str,
    t4_state: str,
    codes: Sequence[str],
    manifest_verified: Optional[bool],
    require_human_acceptance: bool,
) -> bool:
    if t1_state == "FAIL" or t2_state == "FAIL" or t4_state == "FAIL":
        return False
    if manifest_verified is False:
        return False
    if require_human_acceptance and t4_state != "PASS":
        return False
    if any(
        c in codes
        for c in (
            "missing-build-output",
            "missing-manifest",
            "missing-export-scale-sidecar",
            "package-verify-failed",
            "manifest-frame-count-mismatch",
            "build-output-stale",
            "work-order-needs-clarification",
            "deliverable-not-materialized",
            "missing-scene-spec",
            "missing-animation-spec",
            "missing-deliverable-artifact",
            "human-acceptance-required",
            "acceptance-scope-mismatch",
        )
    ):
        return False
    if profile == "deliver":
        if t1_state != "PASS" or t2_state != "PASS":
            return False
        if any(
            c in codes
            for c in (
                "production-frame-floor-unmet",
                "missing-visual-plan",
                "missing-motion-contract",
            )
        ):
            return False
    return True


def _make_deliverable_record(
    *,
    did: str,
    kind: str,
    path: Path,
    passed: bool,
    t1_state: str,
    t2_state: str,
    t3_state: str,
    t4_state: str,
    codes: List[str],
    tier3_warnings: List[str],
    messages: List[str],
    build_performed: bool,
    manifest_verified: Optional[bool],
) -> Dict[str, Any]:
    return {
        "id": did,
        "kind": kind,
        "path": str(path),
        "passed": passed,
        "tier1_state": t1_state,
        "tier2_state": t2_state,
        "tier3_state": t3_state,
        "tier4_state": t4_state,
        "codes": codes,
        "tier3_warnings": tier3_warnings,
        "messages": messages,
        "build_performed": build_performed,
        "manifest_verified": manifest_verified,
    }


def _evaluate_animation_target(
    spec_path: Path,
    w_root: Path,
    *,
    profile: str,
    build_missing: bool,
    require_human_acceptance: bool,
    is_standalone: bool = False,
    visual_plan_override: Optional[Path] = None,
    expected_min_frames: Optional[int] = None,
    expected_export_scale: int = 1,
    expected_normal_maps: bool = False,
    deliverable_id: Optional[str] = None,
    deliverable_kind: str = "animation",
    ground_info_out: Optional[Dict[str, Tuple[bool, Optional[int]]]] = None,
    ground_info_key: Optional[str] = None,
) -> Dict[str, Any]:
    codes: List[str] = []
    tier3_warnings: List[str] = []
    messages: List[str] = []
    t1_state = "PASS"
    t2_state = "PASS"
    t3_state = "PASS"
    t4_state = "PENDING_HUMAN_REVIEW"
    build_performed = False
    manifest_verified: Optional[bool] = None

    def _add(code: str, msg: Optional[str] = None) -> None:
        _append_unique(codes, code)
        if msg:
            _append_unique(messages, msg)

    _, res_sp = _read_json_contained(spec_path, w_root)
    spec = load_spec(str(res_sp), workspace_root=str(w_root))
    did = deliverable_id or spec.name

    # Verify flat spec references cannot escape w_root
    if spec.anatomy_spec is None:
        max_up = 0 if (is_standalone and spec.dir == w_root) else 2
        resolve_contained_file(spec.dir, spec.master, w_root, w_root, max_leading_up=max_up, err_cls=SpecError)
        for fs in spec.frames:
            for ref in (fs.grid, fs.patch, fs.override_patch, fs.parts):
                if ref is not None:
                    resolve_contained_file(spec.dir, ref, w_root, w_root, max_leading_up=max_up, err_cls=SpecError)

    # 1. Production 12+f frame floor check (sketch / limited exempt)
    style_norm = (spec.style or "").strip().lower()
    floor_exempt = style_norm in EXEMPT_FRAME_FLOOR_STYLES
    min_req = max(PRODUCTION_MIN_FRAMES_FLOOR, int(expected_min_frames or PRODUCTION_MIN_FRAMES_FLOOR))
    if profile == "deliver" and not floor_exempt and len(spec.frames) < min_req:
        _add(
            "production-frame-floor-unmet",
            f"{spec.name}: {len(spec.frames)} frame(s) < required {min_req}f production floor (style={spec.style or 'unset'}).",
        )
        t2_state = "FAIL"

    # 2. Policy B Anatomy Lock check
    if spec.anatomy is not None:
        try:
            verify_anatomy_lock(str(res_sp), workspace_root=str(w_root))
        except LockError as exc:
            anat_p = (spec.dir / spec.anatomy).resolve()
            lock_cand = anat_p.parent / "anatomy.lock.json"
            if profile == "review" and not lock_cand.exists() and not is_symlink_or_junction(lock_cand):
                _add("missing-anatomy-lock", str(exc))
                t2_state = _worst_state([t2_state, "INDETERMINATE"], _T12_SEVERITY)
            else:
                _add(exc.code or "lock-invalidated", str(exc))
                t1_state = "FAIL"

    # 3. Visual Plan contract
    vp_obj: Optional[Dict[str, Any]] = None
    if visual_plan_override is not None:
        vp_cand = visual_plan_override
    elif spec.sprite_root is not None:
        vp_cand = spec.sprite_root / "visual_plan.json"
    else:
        vp_cand = spec.dir / "visual_plan.json"
    if is_symlink_or_junction(vp_cand):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction {vp_cand}", code="path-escapes-trusted-root")
    if vp_cand.exists():
        verify_entry_contained(vp_cand, w_root, err_cls=SpecError)
        vp_obj = load_visual_plan(vp_cand, workspace_root=str(w_root))
    else:
        _add("missing-visual-plan", f"{spec.name}: missing visual_plan.json contract.")
        t2_state = _worst_state([t2_state, "INDETERMINATE"], _T12_SEVERITY)

    # 4. Choreography / Motion Plan contracts
    choreo_obj: Optional[Dict[str, Any]] = None
    choreo_path: Optional[Path] = None
    if spec.choreography is not None:
        choreo_path = resolve_contained_file(
            spec.dir, spec.choreography, spec.sprite_root or w_root, w_root, max_leading_up=2, err_cls=SpecError
        )
        _read_json_contained(choreo_path, w_root)
        choreo_obj = load_choreography(
            str(choreo_path),
            anatomy_spec=spec.anatomy_spec,
            valid_frame_ids={f.id for f in spec.frames},
        )
    if choreo_obj is None and spec.motion_plan_spec is None:
        _add("missing-motion-contract", f"{spec.name}: missing choreography.json or motion_plan.json contract.")
        t2_state = _worst_state([t2_state, "INDETERMINATE"], _T12_SEVERITY)

    # 5. Resolve frames & run Four-Tier QA + Choreo QA (purely in-memory)
    op_table = _make_op_table(spec)
    frames_ok = True
    try:
        if spec.motion_plan_spec is not None or any(fs.override_patch is not None for fs in spec.frames):
            frames, motion_ctx = resolve_frames_with_motion_context(
                spec, trace_enabled=True, op_table=op_table, visual_plan=vp_obj
            )
        else:
            frames, op_table = resolve_frames_with_trace(spec)
            motion_ctx = None
    except (SpecError, GridError) as exc:
        _reraises_security_error(exc)
        frames_ok = False
        frames = []
        motion_ctx = None
        t1_state = "FAIL"
        _add(_exc_code(exc, "frame-resolution-failed"), str(exc))

    acc_p = _resolve_acceptance_file(spec.dir, "acceptance.json", w_root)

    if frames_ok:
        grips = choreo_obj.get("motion_contract", {}).get("grip_contacts") if isinstance(choreo_obj, dict) else None
        qa_rep = evaluate_anim_qa(
            spec,
            frames,
            op_table=op_table,
            visual_plan=vp_obj,
            grip_contracts=grips,
            acceptance_path=acc_p,
            motion_ctx=motion_ctx,
            choreo=choreo_obj,
        )
        if ground_info_out is not None:
            ground_info_out[ground_info_key or did] = (
                is_fixed_floor_enforced(spec),
                qa_rep.get("metrics", {}).get("ground_y"),
            )
        t1_state, t2_state, t3_state = _merge_qa_report(
            qa_rep,
            t1_state=t1_state,
            t2_state=t2_state,
            t3_state=t3_state,
            codes=codes,
            tier3_warnings=tier3_warnings,
            messages=messages,
        )

        if choreo_obj is not None:
            ch_rep = evaluate_choreo_qa(choreo_obj, spec, frames, op_table=op_table)
            t2_state = _worst_state([t2_state, ch_rep["tier2_state"]], _T12_SEVERITY)
            t3_state = _worst_state([t3_state, ch_rep["tier3_state"]], _T3_SEVERITY)
            for f in ch_rep["findings"]:
                code = str(f.get("code", ""))
                if f.get("tier") == "tier2_contracts":
                    _add(code, str(f.get("message", "")))
                elif f.get("tier") == "tier3_heuristics":
                    _append_unique(tier3_warnings, code)

        # 6. Tier-4 Human Acceptance check (never self-certified)
        t4_rec = qa_rep["tier4_artistic"]
        t4_state = str(t4_rec.get("state", "PENDING_HUMAN_REVIEW"))
        if t4_state == "PASS" and t4_rec.get("is_complete_animation_acceptance") is False:
            t4_state = "FAIL"
            _add("acceptance-scope-mismatch", f"{spec.name}: keys_only_gate acceptance does not satisfy complete delivery.")
        elif t4_state == "FAIL":
            _add(str(t4_rec.get("code", "human-acceptance-failed")), str(t4_rec.get("message", "")))
        elif require_human_acceptance and t4_state != "PASS":
            _add("human-acceptance-required", f"{spec.name}: require_human_acceptance=True but Tier-4 is {t4_state}.")
    elif require_human_acceptance:
        _add("human-acceptance-required", f"{spec.name}: require_human_acceptance=True but Tier-4 is {t4_state}.")

    # 7. Output package check (read-only unless build_missing=True)
    out_dir = spec.dir / "out"
    _verify_contained_dir(out_dir, spec.dir, w_root)
    needs_manifest = spec.layers_spec is not None
    has_core_out = (
        out_dir.is_dir()
        and (out_dir / f"{spec.name}.png").is_file()
        and (out_dir / f"{spec.name}.json").is_file()
        and (out_dir / f"{spec.name}.gif").is_file()
        and (out_dir / "frames").is_dir()
    )
    needs_normal_maps = bool(spec.normal_maps or expected_normal_maps)
    has_manifest = (not needs_manifest) or (out_dir / "manifest.json").is_file()
    has_scale_dir = (expected_export_scale <= 1) or (out_dir / f"export_{expected_export_scale}x").is_dir()
    has_normal_out = (not needs_normal_maps) or (
        (out_dir / f"{spec.name}_normal.png").is_file()
        and all((out_dir / "frames" / f"{spec.name}_{i:02d}_normal.png").is_file() for i in range(len(spec.frames)))
        and (
            expected_export_scale <= 1
            or (
                (out_dir / f"export_{expected_export_scale}x" / f"{spec.name}_normal.png").is_file()
                and all(
                    (out_dir / f"export_{expected_export_scale}x" / "frames" / f"{spec.name}_{i:02d}_normal.png").is_file()
                    for i in range(len(spec.frames))
                )
            )
        )
    )
    output_ready = has_core_out and has_manifest and has_scale_dir and has_normal_out

    if not output_ready:
        if build_missing and frames_ok:
            build_anim(
                str(res_sp),
                out_dir=str(out_dir),
                workspace_root=str(w_root),
                require_lock=False,
                trace_enabled=True,
                export_scale=expected_export_scale,
                normal_maps=True if needs_normal_maps else None,
            )
            build_performed = True
        else:
            _add("missing-build-output", f"{spec.name}: missing built artifacts at {out_dir}.")
            if needs_manifest and not (out_dir / "manifest.json").is_file():
                _add("missing-manifest", f"{spec.name}: missing manifest.json at {out_dir}.")
            if needs_normal_maps and not has_normal_out:
                t1_state = "FAIL"
                _add(
                    "missing-normal-maps",
                    f"{spec.name}: normal maps required but {spec.name}_normal.png or frame *_normal.png missing at {out_dir}.",
                )

    if out_dir.is_dir() and (output_ready or build_performed):
        _verify_contained_dir(out_dir, spec.dir, w_root)
        if needs_manifest:
            try:
                m_rep = verify_standalone_manifest(out_dir / "manifest.json", workspace_root=str(out_dir))
                if int(m_rep["frames"]) != len(spec.frames):
                    manifest_verified = False
                    t1_state = "FAIL"
                    _add(
                        "manifest-frame-count-mismatch",
                        f"{spec.name}: manifest has {m_rep['frames']} frame(s) != spec {len(spec.frames)}.",
                    )
                else:
                    manifest_verified = True
            except SpecError as exc:
                _reraises_security_error(exc)
                manifest_verified = False
                t1_state = "FAIL"
                _add(exc.code or "manifest-verification-failed", str(exc))
        else:
            frame_pngs = [p for p in (out_dir / "frames").glob("*.png") if not p.name.endswith("_normal.png")]
            if len(frame_pngs) != len(spec.frames):
                manifest_verified = False
                t1_state = "FAIL"
                _add(
                    "build-output-stale",
                    f"{spec.name}: out/frames has {len(frame_pngs)} PNG(s) != spec {len(spec.frames)}.",
                )
        if expected_export_scale > 1 and not (out_dir / f"export_{expected_export_scale}x").is_dir():
            _add(
                "missing-export-scale-sidecar",
                f"{spec.name}: missing export_{expected_export_scale}x/ sidecar.",
            )
        for n_code, n_msg in _verify_out_normal_maps(
            spec.name,
            len(spec.frames),
            out_dir,
            required=needs_normal_maps,
            expected_export_scale=expected_export_scale,
        ):
            t1_state = "FAIL"
            _add(n_code, n_msg)

    passed = _compute_deliverable_passed(
        profile=profile,
        t1_state=t1_state,
        t2_state=t2_state,
        t4_state=t4_state,
        codes=codes,
        manifest_verified=manifest_verified,
        require_human_acceptance=require_human_acceptance,
    )
    return _make_deliverable_record(
        did=did,
        kind=deliverable_kind,
        path=res_sp,
        passed=passed,
        t1_state=t1_state,
        t2_state=t2_state,
        t3_state=t3_state,
        t4_state=t4_state,
        codes=codes,
        tier3_warnings=tier3_warnings,
        messages=messages,
        build_performed=build_performed,
        manifest_verified=manifest_verified,
    )


def _evaluate_scene_target(
    scene_path: Path,
    w_root: Path,
    *,
    profile: str,
    build_missing: bool,
    require_human_acceptance: bool,
    visual_plan_override: Optional[Path] = None,
    expected_export_scale: int = 1,
    deliverable_id: Optional[str] = None,
    deliverable_kind: str = "scene",
) -> Dict[str, Any]:
    codes: List[str] = []
    tier3_warnings: List[str] = []
    messages: List[str] = []
    t1_state = "PASS"
    t2_state = "PASS"
    t3_state = "PASS"
    t4_state = "PENDING_HUMAN_REVIEW"
    build_performed = False
    manifest_verified: Optional[bool] = None

    def _add(code: str, msg: Optional[str] = None) -> None:
        _append_unique(codes, code)
        if msg:
            _append_unique(messages, msg)

    _, res_sc = _read_json_contained(scene_path, w_root)
    spec, bdir = load_scene_spec(res_sc)
    if not bdir.resolve(strict=True).is_relative_to(w_root):
        raise SpecError(f"path-escapes-trusted-root: {bdir} escapes {w_root}", code="path-escapes-trusted-root")
    did = deliverable_id or str(spec.get("name", res_sc.stem))

    # 1. Visual Plan contract
    vp_obj: Optional[Dict[str, Any]] = None
    vp_cand = visual_plan_override if visual_plan_override is not None else (bdir / "visual_plan.json")
    if is_symlink_or_junction(vp_cand):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction {vp_cand}", code="path-escapes-trusted-root")
    if vp_cand.exists():
        verify_entry_contained(vp_cand, w_root, err_cls=SpecError)
        vp_obj = load_visual_plan(vp_cand, workspace_root=str(w_root))
    else:
        _add("missing-visual-plan", f"{did}: missing visual_plan.json contract.")
        t2_state = _worst_state([t2_state, "INDETERMINATE"], _T12_SEVERITY)

    # 2. Output package verification (read-only unless build_missing=True)
    out_dir = bdir / "out"
    _verify_contained_dir(out_dir, bdir, w_root)
    has_manifest = out_dir.is_dir() and (out_dir / "manifest.json").is_file()
    has_scale_dir = (expected_export_scale <= 1) or (out_dir / f"export_{expected_export_scale}x").is_dir()
    output_ready = has_manifest and has_scale_dir

    if not output_ready:
        if build_missing:
            build_scene_package(res_sc, out_dir, export_scale=expected_export_scale, verify=True)
            build_performed = True
        else:
            _add("missing-build-output", f"{did}: missing built scene package at {out_dir}.")
            if not has_manifest:
                _add("missing-manifest", f"{did}: missing manifest.json at {out_dir}.")

    if out_dir.is_dir() and (output_ready or build_performed):
        _verify_contained_dir(out_dir, bdir, w_root)
        try:
            pkg_ver = verify_output_package(out_dir)
            if not pkg_ver["passed"]:
                manifest_verified = False
                t1_state = "FAIL"
                _add("package-verify-failed", f"{did}: three-form package verification failed.")
                for pf in pkg_ver["findings"]:
                    _add(str(pf.get("code", "package-verify-failed")), str(pf.get("message", "")))
            elif int(pkg_ver.get("frames", -1)) != int(spec.get("frames", 0)):
                manifest_verified = False
                t1_state = "FAIL"
                _add(
                    "manifest-frame-count-mismatch",
                    f"{did}: manifest has {pkg_ver.get('frames')} frame(s) != scene {spec.get('frames')}.",
                )
            else:
                manifest_verified = True
        except (SpecError, GridError) as exc:
            _reraises_security_error(exc)
            manifest_verified = False
            t1_state = "FAIL"
            _add(_exc_code(exc, "package-verify-failed"), str(exc))
        if expected_export_scale > 1 and not (out_dir / f"export_{expected_export_scale}x").is_dir():
            _add(
                "missing-export-scale-sidecar",
                f"{did}: missing export_{expected_export_scale}x/ sidecar.",
            )

    # 3. Scene QA (QA-1..QA-7) in-memory
    rendered = render_scene_layers(spec, base_dir=bdir)
    comp_frames, lframes = composite_scene_frames(spec, rendered)
    qa_rep = evaluate_scene_qa(
        spec,
        comp_frames,
        layer_frames=lframes,
        layer_meta=rendered["layer_meta"],
        visual_plan=vp_obj,
        detail_telemetry=rendered,
        base_dir=bdir,
        plan_dir=vp_cand.parent if vp_obj else None,
    )
    t1_state, t2_state, t3_state = _merge_qa_report(
        qa_rep,
        t1_state=t1_state,
        t2_state=t2_state,
        t3_state=t3_state,
        codes=codes,
        tier3_warnings=tier3_warnings,
        messages=messages,
    )

    # 4. Tier-4 Scene Human Acceptance check
    acc_p = _resolve_acceptance_file(bdir, "scene_acceptance.json", w_root)
    if acc_p is not None:
        try:
            t4_rec = verify_scene_acceptance(
                res_sc,
                spec,
                acc_p,
                base_dir=bdir,
                visual_plan_path=vp_cand if vp_obj else None,
            )
        except AcceptanceError as exc:
            t4_rec = {"state": "FAIL", "code": exc.code, "message": str(exc)}
    else:
        t4_rec = qa_rep["tier4_artistic"]

    t4_state = str(t4_rec.get("state", "PENDING_HUMAN_REVIEW"))
    if t4_state == "FAIL":
        _add(str(t4_rec.get("code", "human-acceptance-failed")), str(t4_rec.get("message", "")))
    elif require_human_acceptance and t4_state != "PASS":
        _add("human-acceptance-required", f"{did}: require_human_acceptance=True but Tier-4 is {t4_state}.")

    passed = _compute_deliverable_passed(
        profile=profile,
        t1_state=t1_state,
        t2_state=t2_state,
        t4_state=t4_state,
        codes=codes,
        manifest_verified=manifest_verified,
        require_human_acceptance=require_human_acceptance,
    )
    return _make_deliverable_record(
        did=did,
        kind=deliverable_kind,
        path=res_sc,
        passed=passed,
        t1_state=t1_state,
        t2_state=t2_state,
        t3_state=t3_state,
        t4_state=t4_state,
        codes=codes,
        tier3_warnings=tier3_warnings,
        messages=messages,
        build_performed=build_performed,
        manifest_verified=manifest_verified,
    )


def _evaluate_character_suite_target(
    char_dir: Path,
    w_root: Path,
    *,
    anim_specs: Sequence[Path],
    profile: str,
    build_missing: bool,
    require_human_acceptance: bool,
    visual_plan_path: Optional[Path] = None,
    deliverable_id: Optional[str] = None,
    deliverable_kind: str = "character_suite",
) -> Dict[str, Any]:
    """Evaluate all `anims/*/spec.json` clips in `<character_dir>` and enforce suite-wide `ground_y` parity."""
    vp_obj = None
    if visual_plan_path is not None:
        vp_obj = load_visual_plan(visual_plan_path, workspace_root=str(w_root))
    did = deliverable_id or (
        str((vp_obj.get("intent") or {}).get("subject") or char_dir.name)
        if isinstance(vp_obj, dict)
        else char_dir.name
    )

    sub_reports: List[Dict[str, Any]] = []
    agg_codes: List[str] = []
    agg_t3: List[str] = []
    agg_msgs: List[str] = []
    clip_ground_map: Dict[str, Tuple[bool, Optional[int]]] = {}

    for sp in anim_specs:
        clip_name = sp.parent.name
        gkey = clip_name if clip_name not in clip_ground_map else f"{clip_name}_{len(clip_ground_map)}"
        clip_vp = sp.parent / "visual_plan.json"
        if is_symlink_or_junction(clip_vp):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction {clip_vp}",
                code="path-escapes-trusted-root",
            )
        eff_vp_override = clip_vp if clip_vp.is_file() else visual_plan_path
        try:
            sub_reports.append(
                _evaluate_animation_target(
                    sp,
                    w_root,
                    profile=profile,
                    build_missing=build_missing,
                    require_human_acceptance=require_human_acceptance,
                    visual_plan_override=eff_vp_override,
                    deliverable_id=f"{did}:{clip_name}",
                    deliverable_kind=deliverable_kind,
                    ground_info_out=clip_ground_map,
                    ground_info_key=gkey,
                )
            )
        except (SpecError, GridError) as exc:
            _reraises_security_error(exc)
            ecode = _exc_code(exc)
            sub_reports.append(
                _make_deliverable_record(
                    did=f"{did}:{clip_name}",
                    kind=deliverable_kind,
                    path=sp,
                    passed=False,
                    t1_state="FAIL",
                    t2_state="FAIL" if ecode == "production-frame-floor-unmet" else "INDETERMINATE",
                    t3_state="PASS",
                    t4_state="PENDING_HUMAN_REVIEW",
                    codes=[ecode],
                    tier3_warnings=[],
                    messages=[str(exc)],
                    build_performed=False,
                    manifest_verified=False,
                )
            )

    t1 = _worst_state([r["tier1_state"] for r in sub_reports], _T12_SEVERITY)
    t2 = _worst_state([r["tier2_state"] for r in sub_reports], _T12_SEVERITY)
    t3 = _worst_state([r["tier3_state"] for r in sub_reports], _T3_SEVERITY)
    t4 = _worst_state([r["tier4_state"] for r in sub_reports], _T4_SEVERITY, default="PENDING_HUMAN_REVIEW")
    for r in sub_reports:
        for c in r["codes"]:
            _append_unique(agg_codes, c)
        for w in r["tier3_warnings"]:
            _append_unique(agg_t3, w)
        for m in r["messages"]:
            _append_unique(agg_msgs, m)

    parity_findings = evaluate_suite_ground_parity(clip_ground_map)
    for pf in parity_findings:
        t2 = _worst_state([t2, "FAIL"], _T12_SEVERITY)
        _append_unique(agg_codes, str(pf["code"]))
        _append_unique(agg_msgs, str(pf["message"]))

    man_vals = [r["manifest_verified"] for r in sub_reports if r["manifest_verified"] is not None]
    man_ver: Optional[bool] = all(man_vals) if man_vals else None
    passed = bool(sub_reports) and all(r["passed"] for r in sub_reports) and (not parity_findings)
    return _make_deliverable_record(
        did=did,
        kind=deliverable_kind,
        path=char_dir,
        passed=passed,
        t1_state=t1,
        t2_state=t2,
        t3_state=t3,
        t4_state=t4,
        codes=agg_codes,
        tier3_warnings=agg_t3,
        messages=agg_msgs,
        build_performed=any(r["build_performed"] for r in sub_reports),
        manifest_verified=man_ver,
    )


def _evaluate_static_visual_plan_target(
    vp_path: Path,
    w_root: Path,
    *,
    profile: str,
    build_missing: bool,
    require_human_acceptance: bool,
    deliverable_id: Optional[str] = None,
    deliverable_kind: str = "visual_plan",
) -> Dict[str, Any]:
    _, res_vp = _read_json_contained(vp_path, w_root)
    vp_obj = load_visual_plan(res_vp, workspace_root=str(w_root))
    vp_dir = res_vp.parent

    # Dispatch if directory actually hosts a scene.json, spec.json, or anims/*/spec.json suite
    if (vp_dir / "scene.json").is_file() and deliverable_kind == "visual_plan":
        return _evaluate_scene_target(
            vp_dir / "scene.json",
            w_root,
            profile=profile,
            build_missing=build_missing,
            require_human_acceptance=require_human_acceptance,
            visual_plan_override=res_vp,
            deliverable_id=deliverable_id,
        )
    if (vp_dir / "spec.json").is_file() and deliverable_kind == "visual_plan":
        return _evaluate_animation_target(
            vp_dir / "spec.json",
            w_root,
            profile=profile,
            build_missing=build_missing,
            require_human_acceptance=require_human_acceptance,
            visual_plan_override=res_vp,
            deliverable_id=deliverable_id,
        )
    if deliverable_kind == "visual_plan":
        suite_specs = _discover_character_dir_anim_specs(vp_dir, w_root)
        if suite_specs:
            return _evaluate_character_suite_target(
                vp_dir,
                w_root,
                anim_specs=suite_specs,
                profile=profile,
                build_missing=build_missing,
                require_human_acceptance=require_human_acceptance,
                visual_plan_path=res_vp,
                deliverable_id=deliverable_id,
                deliverable_kind="character_suite",
            )

    codes: List[str] = []
    tier3_warnings: List[str] = []
    messages: List[str] = []
    t1_state = "PASS"
    t2_state = "PASS" if (vp_obj.get("materials") or {}) else "INDETERMINATE"
    t3_state = "PASS"
    t4_state = "PENDING_HUMAN_REVIEW"
    did = deliverable_id or str((vp_obj.get("intent") or {}).get("subject") or vp_dir.name)

    master_p = vp_dir / "master.pgrid"
    if is_symlink_or_junction(master_p):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction {master_p}", code="path-escapes-trusted-root")
    if master_p.is_file():
        verify_entry_contained(master_p, w_root, err_cls=SpecError)
        grid = load_grid(str(master_p))
        anat = None
        lspec = None
        anat_p = vp_dir / "anatomy.json"
        if is_symlink_or_junction(anat_p):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {anat_p}", code="path-escapes-trusted-root")
        if anat_p.is_file():
            anat = load_anatomy(str(anat_p), workspace_root=str(w_root))
            a_rep = check_anatomy_f0(str(anat_p), workspace_root=str(w_root))
            for f in a_rep["findings"]:
                if f.get("level") in ("fail", "warn"):
                    _append_unique(codes, str(f.get("code", "")))
        layers_p = vp_dir / "layers.json"
        if is_symlink_or_junction(layers_p):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {layers_p}", code="path-escapes-trusted-root")
        if layers_p.is_file() and anat is not None:
            lspec = load_layers(str(layers_p), workspace_root=str(w_root), anatomy_spec=anat)
            l_rep = check_layers_f0(str(layers_p), workspace_root=str(w_root))
            for f in l_rep["findings"]:
                if f.get("level") in ("fail", "warn"):
                    _append_unique(codes, str(f.get("code", "")))

        m_acc_p = vp_dir / "master_acceptance.json"
        if is_symlink_or_junction(m_acc_p):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction {m_acc_p}",
                code="path-escapes-trusted-root",
            )
        if m_acc_p.exists():
            _read_json_contained(m_acc_p, w_root)

        qa_rep = evaluate_static_qa(
            grid,
            grid_path=master_p,
            visual_plan=vp_obj,
            anatomy_spec=anat,
            layers_spec=lspec,
            acceptance_path=m_acc_p if m_acc_p.exists() else None,
        )
        t1_state, t2_state, t3_state = _merge_qa_report(
            qa_rep,
            t1_state=t1_state,
            t2_state=t2_state,
            t3_state=t3_state,
            codes=codes,
            tier3_warnings=tier3_warnings,
            messages=messages,
        )
        t4_rec = verify_master_acceptance(
            master_p,
            acceptance_path=m_acc_p if m_acc_p.exists() else None,
            visual_plan_path=res_vp,
        )
        t4_state = "PENDING_HUMAN_REVIEW" if t4_rec["state"] == "INDETERMINATE" else str(t4_rec["state"])
        if t4_state == "FAIL":
            _append_unique(codes, str(t4_rec.get("code", "master-acceptance-failed")))
            _append_unique(messages, str(t4_rec.get("message", "")))
        elif require_human_acceptance and t4_state != "PASS":
            _append_unique(codes, "human-acceptance-required")
            _append_unique(messages, f"{did}: require_human_acceptance=True but Tier-4 is {t4_state}.")
    else:
        if profile == "deliver":
            _append_unique(codes, "missing-deliverable-artifact")
            _append_unique(messages, f"{did}: visual_plan.json has no master.pgrid, spec.json, or scene.json artifact.")
            t1_state = "INDETERMINATE"
        elif require_human_acceptance:
            _append_unique(codes, "human-acceptance-required")
            _append_unique(messages, f"{did}: require_human_acceptance=True but Tier-4 is {t4_state}.")

    passed = _compute_deliverable_passed(
        profile=profile,
        t1_state=t1_state,
        t2_state=t2_state,
        t4_state=t4_state,
        codes=codes,
        manifest_verified=None,
        require_human_acceptance=require_human_acceptance,
    )
    return _make_deliverable_record(
        did=did,
        kind=deliverable_kind,
        path=res_vp,
        passed=passed,
        t1_state=t1_state,
        t2_state=t2_state,
        t3_state=t3_state,
        t4_state=t4_state,
        codes=codes,
        tier3_warnings=tier3_warnings,
        messages=messages,
        build_performed=False,
        manifest_verified=None,
    )


def _evaluate_work_order(
    wo_path: Path,
    w_root: Path,
    *,
    profile: str,
    build_missing: bool,
    require_human_acceptance: bool,
) -> List[Dict[str, Any]]:
    raw_wo, res_wo = _read_json_contained(wo_path, w_root)
    wo = validate_work_order(raw_wo)
    wo_dir = res_wo.parent
    results: List[Dict[str, Any]] = []

    for d in wo["deliverables"]:
        did = d["id"]
        kind = d["kind"]
        d_dir = wo_dir / d["dir_name"]
        # Enforce strict containment & zero symlinks on every deliverable dir
        res_d_dir = _verify_contained_dir(d_dir, wo_dir, w_root)

        vp_rel = d.get("visual_plan_path") or f"{d['dir_name']}/visual_plan.json"
        vp_p = wo_dir / vp_rel
        if is_symlink_or_junction(vp_p):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {vp_p}", code="path-escapes-trusted-root")
        if d.get("brief_path"):
            brief_p = wo_dir / d["brief_path"]
            if is_symlink_or_junction(brief_p):
                raise SpecError(f"path-escapes-trusted-root: symlink/junction {brief_p}", code="path-escapes-trusted-root")
            if brief_p.exists():
                verify_entry_contained(brief_p, w_root, err_cls=SpecError)

        if wo["status"] != "ready" or not d.get("materialized") or res_d_dir is None:
            codes = []
            msgs = []
            if wo["status"] != "ready":
                _append_unique(codes, "work-order-needs-clarification")
                _append_unique(msgs, f"{did}: work_order.json status is {wo['status']!r}.")
            if not d.get("materialized") or res_d_dir is None:
                _append_unique(codes, "deliverable-not-materialized")
                _append_unique(msgs, f"{did}: deliverable directory {d['dir_name']!r} is not materialized.")
            results.append(
                _make_deliverable_record(
                    did=did,
                    kind=kind,
                    path=d_dir,
                    passed=False,
                    t1_state="FAIL",
                    t2_state="INDETERMINATE",
                    t3_state="PASS",
                    t4_state="PENDING_HUMAN_REVIEW",
                    codes=codes,
                    tier3_warnings=[],
                    messages=msgs,
                    build_performed=False,
                    manifest_verified=False,
                )
            )
            continue

        exp_scale = int(d.get("export_scale", 1))
        vp_override = vp_p if vp_p.exists() else (res_d_dir / "visual_plan.json")
        if is_symlink_or_junction(vp_override):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {vp_override}", code="path-escapes-trusted-root")

        try:
            if kind == "scene_background" or (not d["animations"] and (res_d_dir / "scene.json").is_file()):
                sc_p = res_d_dir / "scene.json"
                if is_symlink_or_junction(sc_p):
                    raise SpecError(f"path-escapes-trusted-root: symlink/junction {sc_p}", code="path-escapes-trusted-root")
                if sc_p.is_file():
                    results.append(
                        _evaluate_scene_target(
                            sc_p,
                            w_root,
                            profile=profile,
                            build_missing=build_missing,
                            require_human_acceptance=require_human_acceptance,
                            visual_plan_override=vp_override,
                            expected_export_scale=exp_scale,
                            deliverable_id=did,
                            deliverable_kind=kind,
                        )
                    )
                else:
                    codes = ["missing-scene-spec"]
                    msgs = [f"{did}: missing scene.json in {res_d_dir}."]
                    if not vp_override.is_file():
                        codes.append("missing-visual-plan")
                        msgs.append(f"{did}: missing visual_plan.json.")
                    if not (res_d_dir / "out" / "manifest.json").is_file():
                        codes.append("missing-build-output")
                        msgs.append(f"{did}: missing out/manifest.json.")
                    results.append(
                        _make_deliverable_record(
                            did=did,
                            kind=kind,
                            path=res_d_dir,
                            passed=False,
                            t1_state="FAIL",
                            t2_state="INDETERMINATE",
                            t3_state="PASS",
                            t4_state="PENDING_HUMAN_REVIEW",
                            codes=codes,
                            tier3_warnings=[],
                            messages=msgs,
                            build_performed=False,
                            manifest_verified=False,
                        )
                    )
                continue

            if d["animations"]:
                anims_dir = res_d_dir / "anims"
                if anims_dir.exists():
                    _verify_contained_dir(anims_dir, res_d_dir, w_root)
                sub_reports: List[Dict[str, Any]] = []
                agg_codes: List[str] = []
                agg_t3: List[str] = []
                agg_msgs: List[str] = []
                clip_ground_map: Dict[str, Tuple[bool, Optional[int]]] = {}
                for anim_name in d["animations"]:
                    validate_rel_posix_syntax(anim_name, max_leading_up=0, err_cls=SpecError)
                    cand = anims_dir / anim_name / "spec.json"
                    if not cand.exists() and len(d["animations"]) == 1 and (res_d_dir / "spec.json").is_file():
                        cand = res_d_dir / "spec.json"
                    if is_symlink_or_junction(cand):
                        raise SpecError(f"path-escapes-trusted-root: symlink/junction {cand}", code="path-escapes-trusted-root")
                    if not cand.is_file():
                        _append_unique(agg_codes, "missing-animation-spec")
                        _append_unique(agg_msgs, f"{did}: missing spec.json for animation {anim_name!r}.")
                        continue
                    sub_reports.append(
                        _evaluate_animation_target(
                            cand,
                            w_root,
                            profile=profile,
                            build_missing=build_missing,
                            require_human_acceptance=require_human_acceptance,
                            visual_plan_override=vp_override,
                            expected_min_frames=d.get("min_frames"),
                            expected_export_scale=exp_scale,
                            expected_normal_maps=bool(d.get("normal_maps", False)),
                            deliverable_id=f"{did}:{anim_name}",
                            deliverable_kind=kind,
                            ground_info_out=clip_ground_map,
                            ground_info_key=anim_name,
                        )
                    )

                t1 = _worst_state([r["tier1_state"] for r in sub_reports] + (["FAIL"] if "missing-animation-spec" in agg_codes else []), _T12_SEVERITY)
                t2 = _worst_state([r["tier2_state"] for r in sub_reports], _T12_SEVERITY)
                t3 = _worst_state([r["tier3_state"] for r in sub_reports], _T3_SEVERITY)
                t4 = _worst_state([r["tier4_state"] for r in sub_reports], _T4_SEVERITY, default="PENDING_HUMAN_REVIEW")
                for r in sub_reports:
                    for c in r["codes"]:
                        _append_unique(agg_codes, c)
                    for w in r["tier3_warnings"]:
                        _append_unique(agg_t3, w)
                    for m in r["messages"]:
                        _append_unique(agg_msgs, m)
                parity_findings = evaluate_suite_ground_parity(clip_ground_map)
                for pf in parity_findings:
                    t2 = _worst_state([t2, "FAIL"], _T12_SEVERITY)
                    _append_unique(agg_codes, str(pf["code"]))
                    _append_unique(agg_msgs, str(pf["message"]))
                man_vals = [r["manifest_verified"] for r in sub_reports if r["manifest_verified"] is not None]
                man_ver: Optional[bool] = all(man_vals) if man_vals else None
                passed = (
                    bool(sub_reports)
                    and all(r["passed"] for r in sub_reports)
                    and ("missing-animation-spec" not in agg_codes)
                    and (not parity_findings)
                )
                results.append(
                    _make_deliverable_record(
                        did=did,
                        kind=kind,
                        path=res_d_dir,
                        passed=passed,
                        t1_state=t1,
                        t2_state=t2,
                        t3_state=t3,
                        t4_state=t4,
                        codes=agg_codes,
                        tier3_warnings=agg_t3,
                        messages=agg_msgs,
                        build_performed=any(r["build_performed"] for r in sub_reports),
                        manifest_verified=man_ver,
                    )
                )
                continue

            # Static sprite / fallback deliverable
            if (res_d_dir / "spec.json").is_file():
                results.append(
                    _evaluate_animation_target(
                        res_d_dir / "spec.json",
                        w_root,
                        profile=profile,
                        build_missing=build_missing,
                        require_human_acceptance=require_human_acceptance,
                        visual_plan_override=vp_override,
                        expected_min_frames=d.get("min_frames"),
                        expected_export_scale=exp_scale,
                        expected_normal_maps=bool(d.get("normal_maps", False)),
                        deliverable_id=did,
                        deliverable_kind=kind,
                    )
                )
            elif vp_override.is_file():
                results.append(
                    _evaluate_static_visual_plan_target(
                        vp_override,
                        w_root,
                        profile=profile,
                        build_missing=build_missing,
                        require_human_acceptance=require_human_acceptance,
                        deliverable_id=did,
                        deliverable_kind=kind,
                    )
                )
            else:
                results.append(
                    _make_deliverable_record(
                        did=did,
                        kind=kind,
                        path=res_d_dir,
                        passed=False,
                        t1_state="INDETERMINATE",
                        t2_state="INDETERMINATE",
                        t3_state="PASS",
                        t4_state="PENDING_HUMAN_REVIEW",
                        codes=["missing-visual-plan", "missing-deliverable-artifact"],
                        tier3_warnings=[],
                        messages=[f"{did}: missing visual_plan.json and deliverable artifacts."],
                        build_performed=False,
                        manifest_verified=None,
                    )
                )
        except (SpecError, GridError) as exc:
            _reraises_security_error(exc)
            ecode = _exc_code(exc)
            results.append(
                _make_deliverable_record(
                    did=did,
                    kind=kind,
                    path=res_d_dir,
                    passed=False,
                    t1_state="FAIL",
                    t2_state="FAIL" if ecode == "production-frame-floor-unmet" else "INDETERMINATE",
                    t3_state="PASS",
                    t4_state="PENDING_HUMAN_REVIEW",
                    codes=[ecode],
                    tier3_warnings=[],
                    messages=[str(exc)],
                    build_performed=False,
                    manifest_verified=False,
                )
            )
    return results


def render_validation_markdown(report: Dict[str, Any]) -> str:
    """Render compact, factual `VALIDATION_REPORT.md` without self-certifying Tier-4."""
    overall_lbl = "PASS" if report["overall_passed"] else "FAIL"
    lines = [
        "# Pixelsmith Validation Report",
        "",
        f"- **Schema:** `{report['schema']}`",
        f"- **Target:** `{report['target']}` (`{report['target_kind']}`)",
        f"- **Profile:** `{report['profile']}` (`build_missing={report['build_missing']}`)",
        f"- **Overall Result:** **{overall_lbl}** (`exit_code={report['exit_code']}`)",
        f"- **Tier-4 Human Acceptance:** `{report['tier4_human_acceptance']}`",
        "",
        "## Deliverables",
        "",
        "| Deliverable | Kind | Tier-1 | Tier-2 | Tier-3 | Tier-4 | Manifest | Result | Codes |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for d in report["deliverables"]:
        man_s = "PASS" if d["manifest_verified"] is True else ("FAIL" if d["manifest_verified"] is False else "N/A")
        res_s = "PASS" if d["passed"] else "FAIL"
        codes_s = ", ".join(f"`{c}`" for c in d["codes"]) if d["codes"] else "-"
        lines.append(
            f"| `{d['id']}` | `{d['kind']}` | {d['tier1_state']} | {d['tier2_state']} | "
            f"{d['tier3_state']} | {d['tier4_state']} | {man_s} | **{res_s}** | {codes_s} |"
        )
    detail_lines: List[str] = []
    for d in report["deliverables"]:
        if not d["messages"] and not d["tier3_warnings"]:
            continue
        detail_lines.append(f"### `{d['id']}` (`{d['kind']}`)")
        if d["tier3_warnings"]:
            detail_lines.append("- Tier-3 warnings: " + ", ".join(f"`{w}`" for w in d["tier3_warnings"]))
        for m in d["messages"]:
            detail_lines.append(f"- {m}")
    if detail_lines:
        lines.extend(["", "## Findings", ""] + detail_lines)
    if report.get("showcase_checks"):
        lines.extend(["", "## Showcase Checks", ""])
        for sc in report["showcase_checks"]:
            st = "PASS" if sc.get("passed") else "FAIL"
            lines.append(f"- `{Path(sc['path']).name}`: **{st}** — {sc.get('message', '')}")
    lines.append("")
    return "\n".join(lines)


def _verify_out_normal_maps(
    spec_name: str,
    n_frames: int,
    out_dir: Path,
    *,
    required: bool,
    expected_export_scale: int = 1,
) -> List[Tuple[str, str]]:
    """Verify presence (when required) and Tier-1 alpha/size/unit-vector parity of normal maps in `out_dir`."""
    findings: List[Tuple[str, str]] = []
    sheet_diff = out_dir / f"{spec_name}.png"
    sheet_norm = out_dir / f"{spec_name}_normal.png"
    frames_dir = out_dir / "frames"

    if required:
        missing_any = not sheet_norm.is_file() or any(
            not (frames_dir / f"{spec_name}_{i:02d}_normal.png").is_file()
            for i in range(n_frames)
        )
        if not missing_any and expected_export_scale > 1:
            sdir = out_dir / f"export_{expected_export_scale}x"
            sframes_dir = sdir / "frames"
            if not (sdir / f"{spec_name}_normal.png").is_file() or any(
                not (sframes_dir / f"{spec_name}_{i:02d}_normal.png").is_file()
                for i in range(n_frames)
            ):
                missing_any = True
        if missing_any:
            findings.append(
                (
                    "missing-normal-maps",
                    f"{spec_name}: missing expected normal map outputs under {out_dir}.",
                )
            )
            return findings

    pairs: List[Tuple[Path, Path]] = []
    if sheet_diff.is_file() and sheet_norm.is_file():
        pairs.append((sheet_diff, sheet_norm))
    if frames_dir.is_dir():
        for i in range(n_frames):
            fd = frames_dir / f"{spec_name}_{i:02d}.png"
            fn = frames_dir / f"{spec_name}_{i:02d}_normal.png"
            if fd.is_file() and fn.is_file():
                pairs.append((fd, fn))
    if expected_export_scale > 1:
        sdir = out_dir / f"export_{expected_export_scale}x"
        sd = sdir / f"{spec_name}.png"
        sn = sdir / f"{spec_name}_normal.png"
        if sd.is_file() and sn.is_file():
            pairs.append((sd, sn))
        sframes_dir = sdir / "frames"
        if sframes_dir.is_dir():
            for i in range(n_frames):
                sfd = sframes_dir / f"{spec_name}_{i:02d}.png"
                sfn = sframes_dir / f"{spec_name}_{i:02d}_normal.png"
                if sfd.is_file() and sfn.is_file():
                    pairs.append((sfd, sfn))

    for diff_p, norm_p in pairs:
        try:
            with Image.open(diff_p) as d_im:
                d_rgba = np.array(d_im.convert("RGBA"), dtype=np.uint8)
            with Image.open(norm_p) as n_im:
                n_rgba = np.array(n_im.convert("RGBA"), dtype=np.uint8)
        except Exception as exc:
            findings.append(
                (
                    "normal-map-parity-mismatch",
                    f"{spec_name}: failed to read {norm_p.name} for parity check: {exc}",
                )
            )
            return findings
        issues = verify_normal_map_parity(d_rgba, n_rgba, label=norm_p.name)
        if issues:
            msg0 = str(issues[0].get("message", f"{norm_p.name} failed parity check"))
            findings.append(("normal-map-parity-mismatch", f"{spec_name}: {msg0}"))
            return findings

    # Verify optional 3-sheet --split-vfx composite parity and _body_normal.png alpha parity (root & export_*x/)
    split_dirs: List[Path] = [out_dir]
    if out_dir.is_dir():
        for child in sorted(out_dir.iterdir(), key=lambda p: p.name):
            if child.is_dir() and child.name.startswith("export_") and child.name.endswith("x"):
                split_dirs.append(child)

    for s_dir in split_dirs:
        vb_p = s_dir / f"{spec_name}_vfx_back.png"
        bd_p = s_dir / f"{spec_name}_body.png"
        vf_p = s_dir / f"{spec_name}_vfx_front.png"
        bn_p = s_dir / f"{spec_name}_body_normal.png"
        cn_p = s_dir / f"{spec_name}.png"
        rel_lbl = f"{s_dir.name}/" if s_dir != out_dir else ""

        if required and bd_p.is_file() and not bn_p.is_file():
            findings.append(
                (
                    "missing-normal-maps",
                    f"{spec_name}: {rel_lbl}{bd_p.name} present with normal_maps required, but {rel_lbl}{bn_p.name} is missing.",
                )
            )
            return findings

        if bn_p.is_file() and not bd_p.is_file():
            findings.append(
                (
                    "normal-map-parity-mismatch",
                    f"{spec_name}: {rel_lbl}{bn_p.name} present without matching {rel_lbl}{bd_p.name}.",
                )
            )
            return findings

        if bd_p.is_file() and bn_p.is_file():
            try:
                with Image.open(bd_p) as b_im:
                    bd_rgba = np.array(b_im.convert("RGBA"), dtype=np.uint8)
                with Image.open(bn_p) as bn_im:
                    bn_rgba = np.array(bn_im.convert("RGBA"), dtype=np.uint8)
            except Exception as exc:
                findings.append(
                    (
                        "normal-map-parity-mismatch",
                        f"{spec_name}: failed to read {rel_lbl}{bn_p.name} for parity check: {exc}",
                    )
                )
                return findings
            b_issues = verify_normal_map_parity(bd_rgba, bn_rgba, label=f"{rel_lbl}{bn_p.name}")
            if b_issues:
                msg0 = str(b_issues[0].get("message", f"{rel_lbl}{bn_p.name} failed parity check"))
                findings.append(("normal-map-parity-mismatch", f"{spec_name}: {msg0}"))
                return findings

        split_present = [p for p in (vb_p, bd_p, vf_p) if p.is_file()]
        if split_present:
            if len(split_present) != 3 or not cn_p.is_file():
                findings.append(
                    (
                        "split-vfx-composite-mismatch",
                        f"{spec_name}: incomplete 3-sheet split-VFX set under {rel_lbl or 'out/'}.",
                    )
                )
                return findings
            try:
                with (
                    Image.open(vb_p) as im_vb,
                    Image.open(bd_p) as im_bd,
                    Image.open(vf_p) as im_vf,
                    Image.open(cn_p) as im_cn,
                ):
                    vb_im = im_vb.convert("RGBA")
                    bd_im = im_bd.convert("RGBA")
                    vf_im = im_vf.convert("RGBA")
                    cn_im = im_cn.convert("RGBA")
            except Exception as exc:
                findings.append(
                    (
                        "split-vfx-composite-mismatch",
                        f"{spec_name}: failed to read split-VFX sheets under {rel_lbl or 'out/'}: {exc}",
                    )
                )
                return findings
            if vb_im.size != cn_im.size or bd_im.size != cn_im.size or vf_im.size != cn_im.size:
                findings.append(
                    (
                        "split-vfx-composite-mismatch",
                        f"{spec_name}: split-VFX sheet dimensions disagree with {rel_lbl}{cn_p.name}.",
                    )
                )
                return findings
            comp_arr = np.asarray(
                Image.alpha_composite(Image.alpha_composite(vb_im, bd_im), vf_im),
                dtype=np.uint8,
            )
            cn_arr = np.asarray(cn_im, dtype=np.uint8)
            diff_px = int((comp_arr != cn_arr).any(axis=-1).sum())
            if diff_px > 0:
                findings.append(
                    (
                        "split-vfx-composite-mismatch",
                        f"{spec_name}: {rel_lbl}vfx_back->body->vfx_front differs from {rel_lbl}{cn_p.name} by {diff_px} px.",
                    )
                )
                return findings

    return findings


def _discover_showcase_gifs(
    res_entry: Path,
    w_root: Path,
    extra_roots: Sequence[Path] = (),
) -> List[Path]:
    """Discover `showcase.gif` / `*_showcase.gif` strictly within `w_root` (no symlinks/junctions)."""
    entry_base = res_entry if res_entry.is_dir() else res_entry.parent
    roots: List[Path] = [entry_base]
    p1 = entry_base
    if p1.parent.name == "anims":
        proj_cand = p1.parent.parent
        if proj_cand.is_relative_to(w_root):
            roots.append(proj_cand)
            if proj_cand.name == "source" and proj_cand.parent.is_relative_to(w_root):
                roots.append(proj_cand.parent)
    for er in extra_roots:
        if er.is_relative_to(w_root):
            roots.append(er)

    scan_dirs: List[Path] = []
    seen_dirs: set[Path] = set()
    for r in roots:
        for d in (r, r / "exports"):
            if is_symlink_or_junction(d):
                raise SpecError(
                    f"path-escapes-trusted-root: symlink/junction {d}",
                    code="path-escapes-trusted-root",
                )
            if not d.is_dir():
                continue
            rd = d.resolve(strict=True)
            if not rd.is_relative_to(w_root):
                continue
            if rd not in seen_dirs:
                seen_dirs.add(rd)
                scan_dirs.append(rd)

    found: List[Path] = []
    seen_files: set[Path] = set()
    for sd in scan_dirs:
        for child in sorted(sd.iterdir(), key=lambda p: p.name.lower()):
            nl = child.name.lower()
            if nl != "showcase.gif" and not nl.endswith("_showcase.gif"):
                continue
            if is_symlink_or_junction(child):
                raise SpecError(
                    f"path-escapes-trusted-root: symlink/junction showcase GIF {child}",
                    code="path-escapes-trusted-root",
                )
            if not child.is_file():
                continue
            rc = child.resolve(strict=True)
            if not rc.is_relative_to(w_root):
                raise SpecError(
                    f"path-escapes-trusted-root: showcase GIF {child} escapes trusted root",
                    code="path-escapes-trusted-root",
                )
            if rc not in seen_files:
                seen_files.add(rc)
                found.append(rc)
    return found


def format_gate_report(report: Dict[str, Any]) -> str:
    """Compact LLM-readable summary of `run_gate` results."""
    sm = report["summary"]
    overall_lbl = "PASS" if report["overall_passed"] else "FAIL"
    lines = [
        f"gate [{report['profile']}]: {overall_lbl} "
        f"(exit={report['exit_code']}, deliverables={sm['passed']}/{sm['total']}, "
        f"T4={report['tier4_human_acceptance']})"
    ]
    for d in report["deliverables"]:
        st = "PASS" if d["passed"] else "FAIL"
        man_s = f" man={'PASS' if d['manifest_verified'] else 'FAIL'}" if d["manifest_verified"] is not None else ""
        lines.append(
            f"  - {d['id']} ({d['kind']}): {st} "
            f"[T1={d['tier1_state']} T2={d['tier2_state']} T3={d['tier3_state']} T4={d['tier4_state']}{man_s}]"
        )
        if d["codes"]:
            lines.append("    codes: " + ", ".join(d["codes"]))
        for m in d["messages"][:4]:
            lines.append(f"    {m}")
    if report.get("showcase_checks"):
        sc_ok = sum(1 for s in report["showcase_checks"] if s.get("passed"))
        lines.append(f"showcase: {sc_ok}/{len(report['showcase_checks'])} PASS")
    if report.get("report_path"):
        lines.append(f"report: {report['report_path']}")
    return "\n".join(lines)


def run_gate(
    target_path: str | Path,
    *,
    profile: str = "deliver",
    build_missing: bool = False,
    require_human_acceptance: bool = False,
    report_out: Optional[str | Path] = None,
    workspace_root: Optional[str] = None,
) -> Dict[str, Any]:
    """Run the unified read-only-by-default Definition-of-Done gate across a target."""
    prof = _normalize_profile(profile)
    entry_file = _resolve_target_entry(target_path)

    validated_report_out: Optional[Path] = None
    if entry_file.is_dir():
        w_root, is_standalone = _establish_root_with_standalone_fallback(entry_file / "anims", workspace_root)
        res_entry = _verify_contained_entry_dir(entry_file, w_root)
        if report_out is not None:
            validated_report_out = _validate_writable_report_path(report_out, w_root)
        suite_specs = _discover_character_dir_anim_specs(res_entry, w_root)
        if not suite_specs:
            raise SpecError(
                f"missing-referenced-file: no anims/*/spec.json found in {res_entry}",
                code="missing-referenced-file",
            )
        target_kind = "character_suite"
        try:
            deliverables = [
                _evaluate_character_suite_target(
                    res_entry,
                    w_root,
                    anim_specs=suite_specs,
                    profile=prof,
                    build_missing=bool(build_missing),
                    require_human_acceptance=bool(require_human_acceptance),
                )
            ]
        except (SpecError, GridError) as exc:
            _reraises_security_error(exc)
            deliverables = [
                _make_deliverable_record(
                    did=res_entry.name,
                    kind="character_suite",
                    path=res_entry,
                    passed=False,
                    t1_state="FAIL",
                    t2_state="INDETERMINATE",
                    t3_state="PASS",
                    t4_state="PENDING_HUMAN_REVIEW",
                    codes=[_exc_code(exc)],
                    tier3_warnings=[],
                    messages=[str(exc)],
                    build_performed=False,
                    manifest_verified=False,
                )
            ]
    else:
        w_root, is_standalone = _establish_root_with_standalone_fallback(entry_file, workspace_root)
        res_entry, _ = verify_entry_contained(entry_file, w_root, err_cls=SpecError)

        if report_out is not None:
            validated_report_out = _validate_writable_report_path(report_out, w_root)

        raw_entry, res_entry = _read_json_contained(res_entry, w_root)
        if not isinstance(raw_entry, dict):
            raise SpecError(f"{res_entry}: gate target must be a JSON object", code="invalid-field-type")

        schema = raw_entry.get("schema")
        if schema == WORK_ORDER_SCHEMA:
            target_kind = "work_order"
            deliverables = _evaluate_work_order(
                res_entry,
                w_root,
                profile=prof,
                build_missing=bool(build_missing),
                require_human_acceptance=bool(require_human_acceptance),
            )
        elif schema == SCENE_SCHEMA:
            target_kind = "scene"
            try:
                deliverables = [
                    _evaluate_scene_target(
                        res_entry,
                        w_root,
                        profile=prof,
                        build_missing=bool(build_missing),
                        require_human_acceptance=bool(require_human_acceptance),
                    )
                ]
            except (SpecError, GridError) as exc:
                _reraises_security_error(exc)
                deliverables = [
                    _make_deliverable_record(
                        did=str(raw_entry.get("name", res_entry.stem)),
                        kind="scene",
                        path=res_entry,
                        passed=False,
                        t1_state="FAIL",
                        t2_state="INDETERMINATE",
                        t3_state="PASS",
                        t4_state="PENDING_HUMAN_REVIEW",
                        codes=[_exc_code(exc)],
                        tier3_warnings=[],
                        messages=[str(exc)],
                        build_performed=False,
                        manifest_verified=False,
                    )
                ]
        elif schema == VISUAL_PLAN_SCHEMA:
            target_kind = "visual_plan"
            try:
                deliverables = [
                    _evaluate_static_visual_plan_target(
                        res_entry,
                        w_root,
                        profile=prof,
                        build_missing=bool(build_missing),
                        require_human_acceptance=bool(require_human_acceptance),
                    )
                ]
                if deliverables and deliverables[0].get("kind") == "character_suite":
                    target_kind = "character_suite"
            except (SpecError, GridError) as exc:
                _reraises_security_error(exc)
                deliverables = [
                    _make_deliverable_record(
                        did=res_entry.parent.name,
                        kind="visual_plan",
                        path=res_entry,
                        passed=False,
                        t1_state="FAIL",
                        t2_state="INDETERMINATE",
                        t3_state="PASS",
                        t4_state="PENDING_HUMAN_REVIEW",
                        codes=[_exc_code(exc)],
                        tier3_warnings=[],
                        messages=[str(exc)],
                        build_performed=False,
                        manifest_verified=None,
                    )
                ]
        elif "frames" in raw_entry and "master" in raw_entry and "name" in raw_entry:
            target_kind = "animation"
            try:
                deliverables = [
                    _evaluate_animation_target(
                        res_entry,
                        w_root,
                        profile=prof,
                        build_missing=bool(build_missing),
                        require_human_acceptance=bool(require_human_acceptance),
                        is_standalone=is_standalone,
                    )
                ]
            except (SpecError, GridError) as exc:
                _reraises_security_error(exc)
                ecode = _exc_code(exc)
                deliverables = [
                    _make_deliverable_record(
                        did=str(raw_entry.get("name", res_entry.stem)),
                        kind="animation",
                        path=res_entry,
                        passed=False,
                        t1_state="FAIL",
                        t2_state="FAIL" if ecode == "production-frame-floor-unmet" else "INDETERMINATE",
                        t3_state="PASS",
                        t4_state="PENDING_HUMAN_REVIEW",
                        codes=[ecode],
                        tier3_warnings=[],
                        messages=[str(exc)],
                        build_performed=False,
                        manifest_verified=False,
                    )
                ]
        else:
            raise SpecError(
                f"unsupported gate target schema {schema!r} in {res_entry.name}",
                code="invalid-spec-field",
            )

    extra_showcase_roots: List[Path] = []
    for d in deliverables:
        dp = Path(d["path"])
        extra_showcase_roots.append(dp if dp.is_dir() else dp.parent)
    showcase_checks: List[Dict[str, Any]] = []
    for gif_p in _discover_showcase_gifs(res_entry, w_root, extra_roots=extra_showcase_roots):
        sc = verify_showcase_gif(gif_p)
        showcase_checks.append({"path": str(gif_p), **sc})
        if not sc["passed"]:
            deliverables.append(
                _make_deliverable_record(
                    did=gif_p.stem,
                    kind="showcase",
                    path=gif_p,
                    passed=False,
                    t1_state="PASS",
                    t2_state="FAIL",
                    t3_state="PASS",
                    t4_state="PENDING_HUMAN_REVIEW",
                    codes=[str(sc.get("code") or "showcase-frame0-blank")],
                    tier3_warnings=[],
                    messages=[str(sc.get("message") or f"{gif_p.name}: Frame 0 failed showcase check.")],
                    build_performed=False,
                    manifest_verified=None,
                )
            )

    tier4_overall = _worst_state(
        [d["tier4_state"] for d in deliverables],
        _T4_SEVERITY,
        default="PENDING_HUMAN_REVIEW",
    )
    overall_passed = bool(deliverables) and all(d["passed"] for d in deliverables)
    if tier4_overall == "FAIL":
        overall_passed = False
    if require_human_acceptance and tier4_overall != "PASS":
        overall_passed = False
    exit_code = 0 if overall_passed else 1

    report: Dict[str, Any] = {
        "schema": GATE_REPORT_SCHEMA,
        "target": str(res_entry),
        "target_kind": target_kind,
        "profile": prof,
        "build_missing": bool(build_missing),
        "require_human_acceptance": bool(require_human_acceptance),
        "overall_passed": overall_passed,
        "exit_code": exit_code,
        "tier4_human_acceptance": tier4_overall,
        "deliverables": deliverables,
        "showcase_checks": showcase_checks,
        "summary": {
            "total": len(deliverables),
            "passed": sum(1 for d in deliverables if d["passed"]),
            "failed": sum(1 for d in deliverables if not d["passed"]),
            "tier3_warnings": sum(len(d["tier3_warnings"]) for d in deliverables),
        },
        "report_path": str(validated_report_out) if validated_report_out is not None else None,
    }
    check_no_approval_keys(report, err_cls=SpecError)

    if validated_report_out is not None:
        md = render_validation_markdown(report)
        validated_report_out.parent.mkdir(parents=True, exist_ok=True)
        _validate_writable_report_path(validated_report_out, w_root)
        validated_report_out.write_text(md, encoding="utf-8")

    return report
