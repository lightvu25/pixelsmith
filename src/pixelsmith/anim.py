"""Animation specs: resolve frames from a master via patches, then export.

A spec is a small JSON file (see ``pixelsmith anim new``). Every frame is built
from a base frame plus a patch, so the character, palette and proportions stay
identical across frames and only the intended pixels change.
"""
from __future__ import annotations

import io
import json
import math
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import __version__
from .anatomy import (
    PART_NONE,
    AnatomyError,
    AnatomySpec,
    LockError,
    PatchError,
    SpecError,
    apply_m1_patch,
    check_closed_keys,
    check_no_approval_keys,
    establish_trusted_workspace_root,
    inherit_m1_state,
    init_m1_direct_grid,
    init_m1_frame0,
    is_int_strict,
    is_num_strict,
    is_symlink_or_junction,
    load_anatomy,
    load_parts_grid,
    render_failure_crops,
    resolve_contained_file,
    validate_rel_posix_syntax,
    verify_anatomy_lock,
    verify_entry_contained,
)
from .grid import TRANSPARENT, Grid, GridError, load_grid
from .layers import (
    apply_m2_patch,
    inherit_m2_state,
    init_m2_frame0,
    load_layers,
    verify_isolated_layer_replay,
)
from .export_layers import (
    open_isolated_export_session,
    png_bytes,
    scale_png_bytes_nearest,
    validate_export_scale,
    write_failure_crops_in_session,
    write_layered_bundle_in_session,
)
from .palette import to_hex
from .patch import apply_patch
from .provenance import BuildOpTable, PixelLineageLayer, save_trace_bundle, write_mc_diff_sheet

DEFAULT_CHECKS = {
    "max_changed_ratio": 0.45,  # changed pixels / opaque area between neighbouring frames
    "silhouette_tolerance": 0.25,  # allowed area change relative to frame 0
    "baseline_tolerance": 0,  # px the lowest opaque row may move (anchor: bottom)
    "centroid_tolerance": 1.5,  # px the horizontal centre of mass may drift
    "seam_factor": 1.5,  # loop seam vs average step before warning
    "min_frames": 0,  # warn below this many frames (0 = off)
    "ease_check": 0,  # 1 = require slow-in/slow-out where motion reverses
    "ease_hold_factor": 1.4,  # a held extreme lasts this many times the median frame time
    "uniform_check": 0,  # 1 = warn when every frame has the same duration
    "reversal_min_px": 0.15,  # centroid movement below this is not treated as motion
    "reversal_min_range": 0.75,  # minimum peak-to-peak channel amplitude (px) to count as active motion
    "detached_check": 0,  # 1 = warn when a frame splits into more >=3px parts than frame 0
    "detached_tolerance": 0,  # allowed extra >=3px parts beyond frame 0
    "pop_check": 0,  # 1 = warn when >=3 added pixels jump past max_step_px (explicit opt-in)
    "max_step_px": 3.0,  # single-step part reach budget in px (scales up for >=40px sprites)
}

STYLES = ("sketch", "limited", "smooth", "snappy")
PIPELINE_MODES: Tuple[str, ...] = ("pure_2d", "hybrid_3d_2d")
COMBAT_EVENTS_SCHEMA = "pixelsmith-combat-events/1"

# Animation styles. Each one changes how an animation is scaffolded (see templates.py)
# and which checks apply. Explicit values in a spec's `checks` always win.
STYLE_CHECKS: Dict[str, Dict[str, float]] = {
    "sketch": {"max_changed_ratio": 0.9, "silhouette_tolerance": 0.6, "centroid_tolerance": 4.0, "min_frames": 2},
    "limited": {"min_frames": 2, "detached_check": 1},
    "smooth": {"min_frames": 6, "ease_check": 1, "uniform_check": 1, "detached_check": 1},
    "snappy": {"min_frames": 4, "uniform_check": 1},
}


@dataclass
class FrameSpec:
    id: str
    base: Optional[str] = None
    patch: Optional[str] = None
    override_patch: Optional[str] = None
    grid: Optional[str] = None
    duration_ms: int = 100
    events: List[str] = field(default_factory=list)
    note: str = ""
    kind: str = "key"  # key | inbetween
    between: Optional[List[str]] = None  # for in-betweens: the two key ids it sits between
    parts: Optional[str] = None


@dataclass
class AnimSpec:
    name: str
    master: str
    frames: List[FrameSpec]
    path: Path
    loop: bool = True
    direction: str = "forward"
    anchor: str = "bottom"  # bottom | none
    root_motion: bool = False
    ppu: int = 16
    pivot: str = "bottom"  # bottom | center
    checks: Dict[str, float] = field(default_factory=dict)
    style: Optional[str] = None
    anatomy: Optional[str] = None
    layers: Optional[str] = None
    choreography: Optional[str] = None
    motion_plan: Optional[str] = None
    workspace_root: Optional[Path] = None
    anatomy_spec: Optional[AnatomySpec] = None
    layers_spec: Optional[object] = None
    sprite_root: Optional[Path] = None
    motion_plan_spec: Optional[dict] = None
    normal_maps: bool = False
    normal_y_convention: str = "opengl"
    pipeline_mode: Optional[str] = None
    ground_policy: Optional[str] = None
    ground_y: Optional[int] = None
    anchors: Optional[str] = None
    anchors_data: Optional[Dict[str, Any]] = None
    body_lock: Optional[dict] = None

    @property
    def dir(self) -> Path:
        return self.path.parent

    @property
    def cyclic(self) -> bool:
        """True when the last frame leads back into the first (a plain loop)."""
        return self.loop and self.direction != "pingpong"

    def check(self, key: str) -> float:
        if key in self.checks:
            return float(self.checks[key])
        if self.style in STYLE_CHECKS and key in STYLE_CHECKS[self.style]:
            return float(STYLE_CHECKS[self.style][key])
        return float(DEFAULT_CHECKS[key])


@dataclass
class ResolvedFrame:
    spec: FrameSpec
    grid: Grid
    changed_vs_base: int
    empty_patch: bool  # frame has a patch file with no commands (an unfilled stub)
    m1_state: Optional[object] = None
    m2_state: Optional[object] = None
    lineage: Optional[object] = None


def _resolve_contained_anchors_path(
    base_dir: Path,
    rel: str,
    bound_root: Path,
    w_root: Path,
    *,
    max_leading_up: int,
) -> Path:
    """Resolve `spec.anchors` strictly inside `bound_root` and `w_root`, reporting traversal as `path-escapes-trusted-root`."""
    validate_rel_posix_syntax(rel, max_leading_up=64, err_cls=SpecError)
    lexical = Path(os.path.normpath(str(base_dir / rel)))
    lexical_res = lexical.resolve(strict=False)
    if not lexical_res.is_relative_to(bound_root) or not lexical_res.is_relative_to(w_root):
        raise SpecError(
            f"path-escapes-trusted-root: anchors {rel!r} escapes trusted root",
            code="path-escapes-trusted-root",
        )
    return resolve_contained_file(base_dir, rel, bound_root, w_root, max_leading_up=max_leading_up, err_cls=SpecError)


def _resolve_flat_master(
    res_dir_flat: Path,
    master_rel: str,
    w_root: Path,
    standalone_flat: bool,
) -> Path:
    """Resolve `spec.master` for flat-mode specs, strictly bounded inside trusted workspaces."""
    try:
        return resolve_contained_file(
            res_dir_flat, master_rel, w_root, w_root, max_leading_up=2, err_cls=SpecError
        )
    except SpecError as exc:
        if not standalone_flat or exc.code not in ("path-escapes-trusted-root", "invalid-relative-path"):
            raise
        if "symlink/junction" in str(exc):
            raise
        if "\x00" in master_rel or "\\" in master_rel:
            raise SpecError(f"invalid-relative-path: invalid syntax {master_rel!r}", code="invalid-relative-path") from exc
        if os.path.isabs(master_rel):
            cand = Path(master_rel)
        else:
            validate_rel_posix_syntax(master_rel, max_leading_up=32, err_cls=SpecError)
            cand = res_dir_flat / master_rel
        cand_abs = Path(os.path.abspath(cand))
        cur = cand_abs
        while True:
            if is_symlink_or_junction(cur):
                raise SpecError(
                    f"path-escapes-trusted-root: symlink/junction {cur}",
                    code="path-escapes-trusted-root",
                )
            if cur == cur.parent:
                break
            cur = cur.parent
        if not cand_abs.exists() or not cand_abs.is_file():
            raise SpecError(f"missing-referenced-file: {cand_abs}", code="missing-referenced-file")
        return cand_abs.resolve(strict=True)


def load_spec(path: str, workspace_root: Optional[str] = None, *, ignore_anatomy: bool = False) -> AnimSpec:
    p = Path(path)
    if p.is_dir():
        p = p / "spec.json"
    w_root_early: Optional[Path] = None
    res_dir_early: Optional[Path] = None
    if workspace_root is not None:
        w_root_early = establish_trusted_workspace_root(p, workspace_root=workspace_root, err_cls=SpecError)
        p, res_dir_early = verify_entry_contained(p, w_root_early, err_cls=SpecError)
    else:
        if not p.exists():
            raise SpecError(f"spec not found: {p}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SpecError(f"{p}: invalid JSON ({exc})") from exc
    if not isinstance(raw, dict):
        raise SpecError(f"{p}: spec root must be an object", code="invalid-field-type")

    had_anatomy_decl = raw.get("anatomy") is not None
    anat_rel = None if ignore_anatomy else raw.get("anatomy")
    layers_rel = None if ignore_anatomy else raw.get("layers")
    if layers_rel is not None and anat_rel is None:
        raise SpecError("layers-requires-anatomy: 'layers' requires 'anatomy' in spec.json", code="layers-requires-anatomy")

    anatomy_mode = anat_rel is not None or layers_rel is not None
    if anatomy_mode:
        w_root = w_root_early if w_root_early is not None else establish_trusted_workspace_root(p, err_cls=SpecError)
        if res_dir_early is None:
            p, res_dir_early = verify_entry_contained(p, w_root, err_cls=SpecError)
        check_no_approval_keys(raw, err_cls=SpecError)

    for key in ("name", "master", "frames"):
        if key not in raw:
            raise SpecError(f"{p}: missing required field {key!r}")
    if not isinstance(raw["frames"], list) or not raw["frames"]:
        raise SpecError(f"{p}: 'frames' is empty")
    raw_def_ms = raw.get("duration_ms", 100)
    if anatomy_mode and (not is_int_strict(raw_def_ms) or int(raw_def_ms) < 1):
        raise SpecError(f"{p}: invalid duration_ms {raw_def_ms!r}", code="invalid-field-type")
    default_ms = int(raw_def_ms)

    frames: List[FrameSpec] = []
    seen = set()
    for k, f in enumerate(raw["frames"]):
        if not isinstance(f, dict):
            raise SpecError(f"{p}: frame {k} must be an object", code="invalid-field-type")
        fid = str(f.get("id", f"f{k}"))
        if fid in seen:
            raise SpecError(f"{p}: duplicate frame id {fid!r}")
        seen.add(fid)
        if not (f.get("base") or f.get("grid")):
            raise SpecError(f"{p}: frame {fid!r} needs 'base' (master or an earlier frame id) or 'grid'")
        f_dur = f.get("duration_ms", default_ms)
        if anatomy_mode and (not is_int_strict(f_dur) or int(f_dur) < 1):
            raise SpecError(f"{p}: frame {fid!r} invalid duration_ms", code="invalid-field-type")
        if anatomy_mode and f.get("parts") is not None and not isinstance(f.get("parts"), str):
            raise SpecError(f"{p}: frame {fid!r} 'parts' must be a string path", code="invalid-field-type")
        frames.append(
            FrameSpec(
                id=fid,
                base=f.get("base"),
                patch=f.get("patch"),
                override_patch=f.get("override_patch"),
                grid=f.get("grid"),
                duration_ms=int(f_dur),
                events=list(f.get("events", [])),
                note=str(f.get("note", "")),
                kind=str(f.get("kind", "key")),
                between=list(f["between"]) if f.get("between") else None,
                parts=f.get("parts"),
            )
        )
        if frames[-1].kind not in ("key", "inbetween"):
            raise SpecError(f"{p}: frame {fid!r} kind must be 'key' or 'inbetween'")

    raw_checks = raw.get("checks", {})
    if anatomy_mode and not isinstance(raw_checks, dict):
        raise SpecError(f"{p}: 'checks' must be an object", code="invalid-field-type")
    if anatomy_mode:
        for ck, cv in raw_checks.items():
            if not is_num_strict(cv):
                raise SpecError(f"{p}: check {ck!r} must be numeric", code="invalid-field-type")
            if ck == "min_socket_retain" and not (0.0 < float(cv) <= 1.0):
                raise SpecError(f"{p}: min_socket_retain={cv} must be in (0.0, 1.0]", code="invalid-spec-field")

    raw_norm_maps = raw.get("normal_maps", False)
    if not isinstance(raw_norm_maps, bool):
        raise SpecError(f"{p}: normal_maps must be a boolean", code="invalid-field-type")
    raw_norm_conv = raw.get("normal_y_convention", "opengl")
    if not isinstance(raw_norm_conv, str):
        raise SpecError(f"{p}: normal_y_convention must be a string", code="invalid-field-type")
    from .normal_map import NORMAL_Y_CONVENTIONS
    norm_conv_val = raw_norm_conv.strip().lower()
    if norm_conv_val not in NORMAL_Y_CONVENTIONS:
        raise SpecError(
            f"{p}: normal_y_convention must be one of {', '.join(NORMAL_Y_CONVENTIONS)} (got {raw_norm_conv!r})",
            code="invalid-spec-field",
        )

    from .ground import GROUND_POLICIES

    raw_pipeline_mode = raw.get("pipeline_mode")
    pipeline_mode_val: Optional[str] = None
    if raw_pipeline_mode is not None:
        if not isinstance(raw_pipeline_mode, str):
            raise SpecError(f"{p}: pipeline_mode must be a string", code="invalid-field-type")
        pm_norm = raw_pipeline_mode.strip().lower()
        if pm_norm not in PIPELINE_MODES:
            raise SpecError(
                f"{p}: pipeline_mode must be one of {', '.join(PIPELINE_MODES)} (got {raw_pipeline_mode!r})",
                code="invalid-spec-field",
            )
        pipeline_mode_val = pm_norm

    raw_ground_policy = raw.get("ground_policy")
    ground_policy_val: Optional[str] = None
    if raw_ground_policy is not None:
        if not isinstance(raw_ground_policy, str):
            raise SpecError(f"{p}: ground_policy must be a string", code="invalid-field-type")
        gp_norm = raw_ground_policy.strip().lower()
        if gp_norm not in GROUND_POLICIES:
            raise SpecError(
                f"{p}: ground_policy must be one of {', '.join(GROUND_POLICIES)} (got {raw_ground_policy!r})",
                code="invalid-spec-field",
            )
        ground_policy_val = gp_norm

    raw_ground_y = raw.get("ground_y")
    ground_y_val: Optional[int] = None
    if raw_ground_y is not None:
        if not is_int_strict(raw_ground_y):
            raise SpecError(f"{p}: ground_y must be an integer", code="invalid-field-type")
        if int(raw_ground_y) < 0:
            raise SpecError(f"{p}: ground_y must be >= 0 (got {raw_ground_y!r})", code="invalid-spec-field")
        ground_y_val = int(raw_ground_y)

    raw_anchors = raw.get("anchors")
    anchors_val: Optional[str] = None
    if raw_anchors is not None:
        if not isinstance(raw_anchors, str) or not raw_anchors.strip():
            raise SpecError(f"{p}: anchors must be a non-empty string path", code="invalid-field-type")
        anchors_val = raw_anchors

    raw_body_lock = raw.get("body_lock")
    body_lock_val: Optional[dict] = None
    if raw_body_lock is not None:
        from .body_lock import validate_body_lock_dict

        body_lock_val = validate_body_lock_dict(raw_body_lock, ctx=f"{p}: body_lock")

    spec = AnimSpec(
        name=str(raw["name"]),
        master=str(raw["master"]),
        frames=frames,
        path=p,
        loop=bool(raw.get("loop", True)),
        direction=str(raw.get("direction", "forward")),
        anchor=str(raw.get("anchor", "bottom")),
        root_motion=bool(raw.get("root_motion", False)),
        ppu=int(raw.get("ppu", 16)),
        pivot=str(raw.get("pivot", "bottom")),
        checks={k: float(v) for k, v in raw_checks.items()},
        style=raw.get("style"),
        anatomy=anat_rel,
        layers=layers_rel,
        choreography=raw.get("choreography"),
        motion_plan=raw.get("motion_plan"),
        workspace_root=w_root_early,
        normal_maps=raw_norm_maps,
        normal_y_convention=norm_conv_val,
        pipeline_mode=pipeline_mode_val,
        ground_policy=ground_policy_val,
        ground_y=ground_y_val,
        anchors=anchors_val,
        body_lock=body_lock_val,
    )
    if spec.style is not None and spec.style not in STYLES:
        raise SpecError(f"{p}: style must be one of {', '.join(STYLES)} (got {spec.style!r})")
    if spec.direction not in ("forward", "pingpong"):
        raise SpecError(f"{p}: direction must be 'forward' or 'pingpong' (got {spec.direction!r})")
    if frames[0].kind != "key":
        raise SpecError(f"{p}: the first frame must be a key frame")
    known_checks = set(DEFAULT_CHECKS) | ({"min_socket_retain"} if (anatomy_mode or (ignore_anatomy and had_anatomy_decl)) else set())
    for k in spec.checks:
        if k not in known_checks:
            raise SpecError(f"{p}: unknown check {k!r}; valid: {', '.join(DEFAULT_CHECKS)}")

    if anatomy_mode:
        assert w_root is not None and res_dir_early is not None
        validate_rel_posix_syntax(raw["master"], max_leading_up=2, err_cls=SpecError)
        lexical_master = Path(os.path.normpath(str(res_dir_early / raw["master"])))
        if not lexical_master.resolve(strict=False).is_relative_to(w_root):
            raise SpecError(f"path-escapes-trusted-root: master {raw['master']!r}", code="path-escapes-trusted-root")
        master_p = resolve_contained_file(res_dir_early, raw["master"], w_root, w_root, max_leading_up=2, err_cls=SpecError)
        sprite_root = master_p.parent.resolve(strict=True)
        for fs in frames:
            for ref_val in (fs.grid, fs.patch, fs.parts):
                if ref_val is not None:
                    resolve_contained_file(res_dir_early, ref_val, sprite_root, w_root, max_leading_up=2, err_cls=SpecError)
        anat_p = resolve_contained_file(res_dir_early, anat_rel, sprite_root, w_root, max_leading_up=2, err_cls=SpecError)
        anat_spec = load_anatomy(
            str(anat_p),
            workspace_root=w_root,
            valid_frame_ids={fs.id for fs in frames},
            bound_root=sprite_root,
        )
        if layers_rel is not None:
            for k_f, fs in enumerate(frames):
                if k_f >= 1 and fs.grid is not None:
                    raise SpecError(
                        f"frame {fs.id!r}: non-Frame-0 flat 'grid' is forbidden in M2 multi-layer mode",
                        code="invalid-spec-field",
                    )
                if k_f >= 1 and fs.parts is not None:
                    raise SpecError(
                        f"frame {fs.id!r}: 'parts' requires flat full-grid frame (forbidden in M2 multi-layer mode)",
                        code="invalid-spec-field",
                    )
            layers_p = resolve_contained_file(res_dir_early, layers_rel, sprite_root, w_root, max_leading_up=2, err_cls=SpecError)
            layers_spec = load_layers(
                str(layers_p),
                workspace_root=w_root,
                valid_frame_ids={fs.id for fs in frames},
                bound_root=sprite_root,
                anatomy_spec=anat_spec,
            )
            if layers_spec.anatomy_spec.path.resolve(strict=True) != anat_p:
                raise SpecError("invalid-spec-field: layers.json anatomy does not match spec.json anatomy", code="invalid-spec-field")
            spec.layers_spec = layers_spec
        spec.workspace_root = w_root
        spec.anatomy_spec = anat_spec
        spec.sprite_root = sprite_root
        if spec.choreography is not None:
            resolve_contained_file(res_dir_early, spec.choreography, sprite_root, w_root, max_leading_up=2, err_cls=SpecError)
        if spec.anchors is not None:
            from .anchors import load_anchors

            anc_p = _resolve_contained_anchors_path(res_dir_early, spec.anchors, sprite_root, w_root, max_leading_up=2)
            spec.anchors_data = load_anchors(anc_p)
        if spec.motion_plan is not None:
            from .motion_plan import load_motion_plan

            mp_p = resolve_contained_file(res_dir_early, spec.motion_plan, sprite_root, w_root, max_leading_up=2, err_cls=SpecError)
            for fs in frames:
                if fs.override_patch is not None:
                    resolve_contained_file(res_dir_early, fs.override_patch, sprite_root, w_root, max_leading_up=2, err_cls=SpecError)
            vp_obj: Optional[dict] = None
            vp_cand = sprite_root / "visual_plan.json"
            if vp_cand.is_file():
                try:
                    vp_obj = json.loads(vp_cand.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    vp_obj = None
            spec.motion_plan_spec = load_motion_plan(
                mp_p,
                spec=spec,
                visual_plan=vp_obj,
                anatomy_spec=anat_spec,
                layers_spec=spec.layers_spec,
                strict_rigid_veto=True,
            )
    elif (
        spec.choreography is not None
        or spec.motion_plan is not None
        or spec.anchors is not None
        or any(fs.override_patch is not None for fs in frames)
    ):
        from .motion_plan import load_motion_plan

        standalone_flat = False
        if workspace_root is not None:
            w_root = establish_trusted_workspace_root(p, workspace_root=workspace_root, err_cls=SpecError)
        else:
            try:
                w_root = establish_trusted_workspace_root(p, err_cls=SpecError)
            except SpecError as exc:
                if exc.code != "untrusted-workspace-root":
                    raise
                # Standalone flat spec outside a .git/pyproject.toml repo: contain contracts within spec.dir.
                w_root = p.resolve(strict=True).parent
                standalone_flat = True
        _res_sp, res_dir_flat = verify_entry_contained(p, w_root, err_cls=SpecError)
        spec.workspace_root = w_root
        master_p_flat = _resolve_flat_master(res_dir_flat, spec.master, w_root, standalone_flat)
        flat_root = master_p_flat.parent.resolve(strict=True)
        bound_root = flat_root if (not standalone_flat and res_dir_flat.is_relative_to(flat_root)) else res_dir_flat
        max_up = 0 if standalone_flat else 2
        if spec.choreography is not None:
            resolve_contained_file(res_dir_flat, spec.choreography, bound_root, w_root, max_leading_up=max_up, err_cls=SpecError)
        if spec.anchors is not None:
            from .anchors import load_anchors

            anc_p = _resolve_contained_anchors_path(res_dir_flat, spec.anchors, bound_root, w_root, max_leading_up=max_up)
            spec.anchors_data = load_anchors(anc_p)
        for fs in frames:
            if fs.override_patch is not None:
                resolve_contained_file(res_dir_flat, fs.override_patch, bound_root, w_root, max_leading_up=max_up, err_cls=SpecError)
        if spec.motion_plan is not None:
            mp_p = resolve_contained_file(res_dir_flat, spec.motion_plan, bound_root, w_root, max_leading_up=max_up, err_cls=SpecError)
            vp_obj = None
            vp_cand = flat_root / "visual_plan.json"
            if vp_cand.is_file():
                try:
                    vp_obj = json.loads(vp_cand.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    vp_obj = None
            spec.motion_plan_spec = load_motion_plan(mp_p, spec=spec, visual_plan=vp_obj, strict_rigid_veto=True)
    return spec


def _make_op_table(spec: AnimSpec) -> BuildOpTable:
    base_dag = {fs.id: fs.base for fs in spec.frames}
    return BuildOpTable(spec.name, base_dag=base_dag)


def resolve_frames_with_trace(spec: AnimSpec) -> Tuple[List[ResolvedFrame], BuildOpTable]:
    op_table = _make_op_table(spec)
    frames = resolve_frames(spec, trace_enabled=True, op_table=op_table)
    return frames, op_table


def resolve_frames_with_motion_context(
    spec: AnimSpec,
    *,
    trace_enabled: bool = False,
    op_table: Optional[BuildOpTable] = None,
    visual_plan: Optional[dict] = None,
) -> Tuple[List[ResolvedFrame], Optional[object]]:
    """Resolve frames and also return `MotionEvalContext` when motion ops are active."""
    has_motion = (spec.motion_plan_spec is not None) or any(fs.override_patch is not None for fs in spec.frames)
    if not has_motion:
        return resolve_frames(spec, trace_enabled=trace_enabled, op_table=op_table), None
    if trace_enabled and op_table is None:
        op_table = _make_op_table(spec)
    from .motion_ops import evaluate_motion_pipeline

    if visual_plan is None and spec.sprite_root is not None:
        vp_cand = spec.sprite_root / "visual_plan.json"
        if vp_cand.is_file():
            try:
                visual_plan = json.loads(vp_cand.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                visual_plan = None
    return evaluate_motion_pipeline(
        spec,
        spec.motion_plan_spec,
        op_table=op_table if trace_enabled else None,
        visual_plan=visual_plan,
    )


def resolve_frames(
    spec: AnimSpec,
    *,
    trace_enabled: bool = False,
    op_table: Optional[BuildOpTable] = None,
) -> List[ResolvedFrame]:
    if trace_enabled and op_table is None:
        op_table = _make_op_table(spec)
    if spec.motion_plan_spec is not None or any(fs.override_patch is not None for fs in spec.frames):
        frames, _mctx = resolve_frames_with_motion_context(spec, trace_enabled=trace_enabled, op_table=op_table)
        return frames
    if spec.layers_spec is not None:
        return _resolve_frames_m2(spec, op_table=op_table if trace_enabled else None)
    if spec.anatomy_spec is not None:
        return _resolve_frames_m1(spec, op_table=op_table if trace_enabled else None)

    master_path = (spec.dir / spec.master).resolve()
    try:
        master = load_grid(str(master_path))
    except GridError as exc:
        raise SpecError(f"master {spec.master!r}: {exc}") from exc
    from .vfx_ops import resolve_vfx_ground_context, sequential_prev_frame_ids

    anc_data = getattr(spec, "anchors_data", None)
    token_gy, clamp_gy = resolve_vfx_ground_context(spec, master)
    by_id: Dict[str, Grid] = {"master": master}
    lin_by_id: Dict[str, Optional[PixelLineageLayer]] = {
        "master": PixelLineageLayer.init_master(master.data) if (trace_enabled and op_table is not None) else None
    }
    out: List[ResolvedFrame] = []
    for idx_f, fs in enumerate(spec.frames):
        empty = False
        cur_lin: Optional[PixelLineageLayer] = None
        if fs.grid:
            try:
                grid = load_grid(str(spec.dir / fs.grid), master.palette)
            except GridError as exc:
                raise SpecError(f"frame {fs.id!r}: {exc}") from exc
            if (grid.width, grid.height) != (master.width, master.height):
                raise SpecError(
                    f"frame {fs.id!r}: grid is {grid.width}x{grid.height} but master is {master.width}x{master.height}"
                )
            if grid.palette != master.palette:
                raise SpecError(f"frame {fs.id!r}: palette differs from the master's; frames must share one palette")
            base_grid = by_id.get(fs.base, master) if fs.base else master
            changed = int((grid.data != base_grid.data).sum())
            if trace_enabled and op_table is not None:
                if bool((grid.data == master.data).all()):
                    cur_lin = PixelLineageLayer.init_master(grid.data)
                else:
                    oid = op_table.record(
                        frame_id=fs.id, source_file=fs.grid, line_no=0,
                        op_kind="direct_grid", canonical_cmd=f"load {fs.grid}",
                        affected_px=int((grid.data >= 0).sum()),
                    )
                    cur_lin = PixelLineageLayer.init_direct_grid(grid.data, op_id=oid)
        else:
            if fs.base not in by_id:
                raise SpecError(
                    f"frame {fs.id!r}: base {fs.base!r} is not 'master' or an earlier frame id "
                    f"(known: {', '.join(by_id)})"
                )
            base_grid = by_id[fs.base]
            base_lin = lin_by_id.get(fs.base)
            if fs.patch:
                patch_path = spec.dir / fs.patch
                if not patch_path.exists():
                    raise SpecError(f"frame {fs.id!r}: patch file not found: {fs.patch}")
                try:
                    res = apply_patch(
                        base_grid,
                        patch_path.read_text(encoding="utf-8"),
                        base_lineage=base_lin if trace_enabled else None,
                        op_table=op_table if trace_enabled else None,
                        frame_id=fs.id,
                        source_file=fs.patch,
                        anchors_data=anc_data,
                        ground_y=token_gy,
                        clamp_ground_y=clamp_gy,
                        prev_frame_ids=sequential_prev_frame_ids(spec, idx_f),
                    )
                except PatchError as exc:
                    raise PatchError(f"frame {fs.id!r} ({fs.patch}): {exc}", code=exc.code) from exc
                grid, changed, cur_lin = res.grid, res.changed_pixels, res.lineage
                empty = res.commands == 0
            else:
                grid, changed = base_grid.copy(), 0
                if trace_enabled and base_lin is not None:
                    cur_lin = base_lin.copy() if fs.base == "master" else base_lin.inherit()
                else:
                    cur_lin = None
        by_id[fs.id] = grid
        lin_by_id[fs.id] = cur_lin
        out.append(ResolvedFrame(fs, grid, changed, empty, lineage=cur_lin))
    return out


def _resolve_frames_m1(spec: AnimSpec, *, op_table: Optional[BuildOpTable] = None) -> List[ResolvedFrame]:
    from .vfx_ops import resolve_vfx_ground_context, sequential_prev_frame_ids

    anat = spec.anatomy_spec
    assert anat is not None
    master = anat.master_grid
    trace_on = op_table is not None
    st0 = init_m1_frame0(anat, trace_enabled=trace_on)
    anc_data = getattr(spec, "anchors_data", None)
    token_gy, clamp_gy = resolve_vfx_ground_context(
        spec,
        SimpleNamespace(grid=st0.grid, m1_state=st0, m2_state=None, lineage=st0.lineage),
    )
    m0_masks = {name: (anat.parts_grid == idx) for name, idx in anat.part_to_idx.items()}
    by_id = {"master": st0}
    out: List[ResolvedFrame] = []

    for idx_f, fs in enumerate(spec.frames):
        empty = False
        if fs.grid:
            grid = load_grid(str(spec.dir / fs.grid), master.palette)
            if (grid.width, grid.height) != (master.width, master.height):
                raise SpecError(
                    f"frame {fs.id!r}: grid is {grid.width}x{grid.height} but master is {master.width}x{master.height}",
                    code="grid-dimension-mismatch",
                )
            if grid.palette != master.palette:
                raise SpecError(f"frame {fs.id!r}: palette differs from master's")
            p_arr = None
            if fs.parts:
                p_arr, _ = load_parts_grid(str(spec.dir / fs.parts), part_names=anat.part_names)
                if p_arr.shape != (master.height, master.width):
                    raise SpecError("grid-dimension-mismatch", code="grid-dimension-mismatch")
            base_st = by_id.get(fs.base, st0) if fs.base else st0
            if idx_f == 0:
                st = (
                    init_m1_frame0(anat, trace_enabled=trace_on)
                    if bool((grid.data == master.data).all()) and fs.parts is None
                    else init_m1_direct_grid(grid, p_arr, anat, fs.id, op_table=op_table, source_file=fs.grid)
                )
            else:
                st = init_m1_direct_grid(grid, p_arr, anat, fs.id, op_table=op_table, source_file=fs.grid)
            changed = int((st.grid.data != base_st.grid.data).sum())
        else:
            if fs.base not in by_id:
                raise SpecError(
                    f"frame {fs.id!r}: base {fs.base!r} is not 'master' or an earlier frame id (known: {', '.join(by_id)})"
                )
            base_st = by_id[fs.base]
            if fs.patch:
                patch_path = spec.dir / fs.patch
                if not patch_path.exists():
                    raise SpecError(f"frame {fs.id!r}: patch file not found: {fs.patch}")
                try:
                    m1_res = apply_m1_patch(
                        base_st,
                        patch_path.read_text(encoding="utf-8"),
                        anat,
                        by_id,
                        fs.id,
                        m0_masks=m0_masks,
                        op_table=op_table,
                        source_file=fs.patch,
                        anchors_data=anc_data,
                        ground_y=token_gy,
                        clamp_ground_y=clamp_gy,
                        prev_frame_ids=sequential_prev_frame_ids(spec, idx_f),
                    )
                except PatchError as exc:
                    raise PatchError(f"frame {fs.id!r} ({fs.patch}): {exc}", code=exc.code) from exc
                st = m1_res.state
                st.base_id = fs.base
                changed = m1_res.changed_pixels
                empty = m1_res.commands == 0
            else:
                st = inherit_m1_state(base_st, fs.base)
                changed = 0
        by_id[fs.id] = st
        out.append(ResolvedFrame(fs, st.grid, changed, empty, m1_state=st, lineage=st.lineage))
    return out


def _resolve_frames_m2(spec: AnimSpec, *, op_table: Optional[BuildOpTable] = None) -> List[ResolvedFrame]:
    from .vfx_ops import resolve_vfx_ground_context, sequential_prev_frame_ids

    lspec = spec.layers_spec
    assert lspec is not None
    anat = lspec.anatomy_spec
    st0 = init_m2_frame0(lspec, op_table=op_table)
    anc_data = getattr(spec, "anchors_data", None)
    token_gy, clamp_gy = resolve_vfx_ground_context(
        spec,
        SimpleNamespace(grid=st0.grid, m1_state=None, m2_state=st0, lineage=st0.lineage),
    )
    by_id = {"master": st0}
    out: List[ResolvedFrame] = []

    for idx_f, fs in enumerate(spec.frames):
        empty = False
        if fs.grid is not None:
            if idx_f >= 1:
                raise SpecError(f"frame {fs.id!r}: non-Frame-0 flat 'grid' is forbidden in M2", code="invalid-spec-field")
            g = load_grid(str(spec.dir / fs.grid), anat.master_grid.palette)
            if not bool((g.data == anat.master_grid.data).all()):
                raise SpecError("frame 0 grid differs from master.pgrid in M2", code="invalid-spec-field")
            st = init_m2_frame0(lspec, op_table=op_table)
            changed = 0
        else:
            if fs.base not in by_id:
                raise SpecError(
                    f"frame {fs.id!r}: base {fs.base!r} is not 'master' or an earlier frame id (known: {', '.join(by_id)})"
                )
            base_st = by_id[fs.base]
            if fs.patch:
                patch_path = spec.dir / fs.patch
                if not patch_path.exists():
                    raise SpecError(f"frame {fs.id!r}: patch file not found: {fs.patch}")
                try:
                    m2_res = apply_m2_patch(
                        base_st,
                        patch_path.read_text(encoding="utf-8"),
                        lspec,
                        fs.id,
                        op_table=op_table,
                        source_file=fs.patch,
                        f0_state=st0,
                        anchors_data=anc_data,
                        ground_y=token_gy,
                        clamp_ground_y=clamp_gy,
                        prev_frame_ids=sequential_prev_frame_ids(spec, idx_f),
                    )
                except PatchError as exc:
                    raise PatchError(f"frame {fs.id!r} ({fs.patch}): {exc}", code=exc.code) from exc
                st = m2_res.state
                st.base_id = fs.base
                changed = m2_res.changed_pixels
                empty = m2_res.commands == 0
            else:
                st = inherit_m2_state(base_st, fs.base, lspec)
                changed = 0
        by_id[fs.id] = st
        out.append(ResolvedFrame(fs, st.grid, changed, empty, m2_state=st, lineage=st.lineage))
    return out


def keys_only(frames: List[ResolvedFrame]) -> List[ResolvedFrame]:
    """The sketch pass: just the key poses, each holding for its own time plus the in-betweens after it."""
    out: List[ResolvedFrame] = []
    for f in frames:
        if f.spec.kind == "key":
            spec = FrameSpec(**{**f.spec.__dict__})
            out.append(
                ResolvedFrame(
                    spec,
                    f.grid,
                    f.changed_vs_base,
                    f.empty_patch,
                    m1_state=f.m1_state,
                    m2_state=f.m2_state,
                    lineage=f.lineage,
                )
            )
        elif out:
            out[-1].spec.duration_ms += f.spec.duration_ms
    return out


# ------------------------------------------------------------------- exports
def _gif_frame(g: Grid, scale: int) -> Image.Image:
    t = len(g.palette)
    flat: List[int] = []
    for c in g.palette:
        flat.extend(c)
    flat.extend([0, 0, 0])
    flat += [0] * (768 - len(flat))
    im = Image.new("P", (g.width, g.height), t)
    im.putpalette(flat)
    idx = np.where(g.data < 0, t, g.data).astype(np.uint8)
    im.putdata(idx.ravel().tolist())
    if scale > 1:
        im = im.resize((g.width * scale, g.height * scale), Image.Resampling.NEAREST)
    im.info["transparency"] = t
    return im


def _auto_scale(w: int, h: int, target: int = 256) -> int:
    return max(1, target // max(w, h))


def write_gif(
    frames: List[ResolvedFrame], path, scale: int, loop: bool, direction: str = "forward"
) -> int:
    play = (
        list(frames) + list(reversed(frames[1:-1]))
        if (direction == "pingpong" and len(frames) >= 3)
        else list(frames)
    )
    ims = [_gif_frame(f.grid, scale) for f in play]
    kwargs = dict(
        save_all=True,
        append_images=ims[1:],
        duration=[f.spec.duration_ms for f in play],
        disposal=2,
        transparency=len(play[0].grid.palette),
    )
    if loop:
        kwargs["loop"] = 0
    ims[0].save(path, format="GIF", **kwargs)
    return len(play)


def _font() -> ImageFont.ImageFont:
    return ImageFont.load_default()


def write_contact_sheet(frames: List[ResolvedFrame], path, scale: int) -> None:
    g0 = frames[0].grid
    cell_w, cell_h = g0.width * scale, g0.height * scale
    pad, label = 6, 12
    cols = min(len(frames), 8)
    rows = (len(frames) + cols - 1) // cols
    W = cols * (cell_w + pad) + pad
    H = rows * (cell_h + label + pad) + pad
    sheet = Image.new("RGBA", (W, H), (236, 236, 242, 255))
    draw = ImageDraw.Draw(sheet)
    for i, f in enumerate(frames):
        cx, cy = pad + (i % cols) * (cell_w + pad), pad + (i // cols) * (cell_h + label + pad)
        draw.text((cx, cy), f"{i} {f.spec.id} {f.spec.duration_ms}ms", fill=(40, 40, 60, 255), font=_font())
        sheet.alpha_composite(f.grid.to_image(scale), (cx, cy + label))
    sheet.convert("RGB").save(path, format="PNG")


def write_diff_sheet(frames: List[ResolvedFrame], path, scale: int) -> None:
    """Show each frame with what changed since the previous one (magenta=new/changed, cyan=removed)."""
    if len(frames) < 2:
        return
    g0 = frames[0].grid
    cell_w, cell_h = g0.width * scale, g0.height * scale
    pad, label = 6, 12
    n = len(frames) - 1
    cols = min(n, 8)
    rows = (n + cols - 1) // cols
    W = cols * (cell_w + pad) + pad
    H = rows * (cell_h + label + pad) + pad
    sheet = Image.new("RGBA", (W, H), (236, 236, 242, 255))
    draw = ImageDraw.Draw(sheet)
    for k in range(1, len(frames)):
        prev, cur = frames[k - 1].grid, frames[k].grid
        i = k - 1
        cx, cy = pad + (i % cols) * (cell_w + pad), pad + (i // cols) * (cell_h + label + pad)
        changed = prev.data != cur.data
        draw.text((cx, cy), f"{k - 1}->{k}: {int(changed.sum())}px", fill=(40, 40, 60, 255), font=_font())
        base = np.asarray(cur.to_image(1)).astype(np.float64)
        bg = np.array([236, 236, 242, 255], dtype=np.float64)
        faded = base.copy()
        opaque = base[..., 3] > 0
        faded[opaque] = faded[opaque] * 0.45 + bg * 0.55
        faded[~opaque] = bg
        added = changed & (cur.data >= 0)
        removed = changed & (cur.data < 0)
        faded[added] = (255, 0, 255, 255)
        faded[removed] = (0, 200, 255, 255)
        im = Image.fromarray(faded.astype(np.uint8), "RGBA").resize((cell_w, cell_h), Image.Resampling.NEAREST)
        sheet.alpha_composite(im, (cx, cy + label))
    sheet.convert("RGB").save(path, format="PNG")


def write_sheet(frames: List[ResolvedFrame], path, columns: Optional[int]) -> Tuple[int, int, int]:
    g0 = frames[0].grid
    cols = columns or len(frames)
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * g0.width, rows * g0.height), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        sheet.alpha_composite(f.grid.to_image(1), ((i % cols) * g0.width, (i // cols) * g0.height))
    sheet.save(path, format="PNG")
    return sheet.width, sheet.height, cols


def _is_m2_vfx_layer(ld: Any, lspec: Any) -> bool:
    """Return True if visible M2 layer `ld` is an ephemeral VFX layer (excluding `detail_overlay`)."""
    from .ground import is_detail_overlay_layer

    if is_detail_overlay_layer(ld.id):
        return False
    if ld.id in ("vfx_back", "vfx_front"):
        return True
    anat = lspec.anatomy_spec
    segs = [s for s in lspec.segments.values() if s.layer == ld.id]
    if segs and all(s.ephemeral_vfx or anat.parts[s.part].ephemeral_vfx for s in segs):
        return True
    low = str(ld.id).lower()
    return ("vfx" in low) or ("smear" in low)


def _classify_m2_layers(
    lspec: Any,
) -> Tuple[List[Any], List[Any], Optional[Any], List[Any], List[Any]]:
    """Classify visible M2 layers in ascending `z` into `(vfx_back, body, detail_overlay, vfx_front, mid_non_body)`."""
    from .ground import is_detail_overlay_layer

    vis_asc = [ld for ld in lspec.layers if ld.visible]
    body_layers: List[Any] = []
    detail_ld: Optional[Any] = None
    vfx_layers: List[Any] = []
    for ld in vis_asc:
        if is_detail_overlay_layer(ld.id):
            detail_ld = ld
        elif _is_m2_vfx_layer(ld, lspec):
            vfx_layers.append(ld)
        else:
            body_layers.append(ld)

    if body_layers:
        min_body_z = min(ld.z for ld in body_layers)
        max_body_z = max(ld.z for ld in body_layers)
        vfx_back_layers = [ld for ld in vfx_layers if ld.z < min_body_z]
        vfx_front_layers = [ld for ld in vfx_layers if ld.z > max_body_z]
        mid_non_body = [ld for ld in vfx_layers if min_body_z < ld.z < max_body_z]
        if detail_ld is not None and min_body_z < detail_ld.z < max_body_z:
            mid_non_body.append(detail_ld)
            mid_non_body.sort(key=lambda l: l.z)
    else:
        vfx_back_layers = []
        vfx_front_layers = list(vfx_layers)
        mid_non_body = []
    return vfx_back_layers, body_layers, detail_ld, vfx_front_layers, mid_non_body


def compute_m2_body_composite(
    spec: AnimSpec,
    rf: ResolvedFrame,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Return `(body_color_int16, body_part_int16)` composited strictly from non-VFX body layers
    (excluding `ephemeral_vfx` layers and `detail_overlay`).
    """
    m2 = getattr(rf, "m2_state", None)
    lspec = getattr(spec, "layers_spec", None)
    h, w = rf.grid.height, rf.grid.width
    if m2 is not None and lspec is not None:
        _vb, body_layers, _det, _vf, _mid = _classify_m2_layers(lspec)
        body_c = np.full((h, w), TRANSPARENT, dtype=np.int16)
        body_p = np.full((h, w), PART_NONE, dtype=np.int16)
        for ld in body_layers:
            c_arr = m2.layer_colors[ld.id]
            p_arr = m2.layer_parts[ld.id]
            op = c_arr >= 0
            if op.any():
                body_c[op] = c_arr[op]
                body_p[op] = p_arr[op]
        return body_c, body_p

    from .vfx_ops import extract_non_vfx_grid

    nv = extract_non_vfx_grid(rf, spec)
    m1 = getattr(rf, "m1_state", None)
    if m1 is not None:
        bp = np.where(nv.data >= 0, m1.part_grid, PART_NONE).astype(np.int16)
        return nv.data.copy(), bp
    return nv.data.copy(), None


def _load_normal_cache_frames(spec: AnimSpec, conv: str) -> Dict[str, Any]:
    """Load validated `normals/normal_cache.json` frames map if contained and convention matches."""
    cache_path = spec.dir / "normals" / "normal_cache.json"
    if (
        cache_path.is_file()
        and not is_symlink_or_junction(cache_path)
        and not is_symlink_or_junction(cache_path.parent)
    ):
        try:
            cache_obj = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                isinstance(cache_obj, dict)
                and cache_obj.get("schema") == "pixelsmith-normal-cache/1"
                and str(cache_obj.get("y_convention", "")).lower() == conv
                and isinstance(cache_obj.get("frames"), dict)
            ):
                return cache_obj["frames"]
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def _load_contained_normal_png(
    spec: AnimSpec,
    spec_dir_res: Path,
    rel_png: Any,
    expected_diffuse_rgba: np.ndarray,
    label: str,
) -> Optional[Tuple[bytes, np.ndarray]]:
    """Containment-checked, symlink-free normal PNG load with fail-closed alpha/Z/transparent parity."""
    from . import normal_map as _nm

    if not isinstance(rel_png, str):
        return None
    try:
        cand_p = resolve_contained_file(
            spec.dir,
            rel_png,
            spec_dir_res,
            spec_dir_res,
            max_leading_up=0,
            err_cls=SpecError,
        )
    except SpecError:
        return None
    if not cand_p.is_file():
        return None
    try:
        raw_nb = cand_p.read_bytes()
        with Image.open(io.BytesIO(raw_nb)) as nim:
            n_rgba = np.array(nim.convert("RGBA"), dtype=np.uint8)
        par_findings = _nm.verify_normal_map_parity(expected_diffuse_rgba, n_rgba, label=label)
        if not par_findings:
            return raw_nb, n_rgba
    except Exception:
        return None
    return None


def _resolve_single_frame_normal(
    spec: AnimSpec,
    rf: ResolvedFrame,
    *,
    conv: str,
    cache_frames: Dict[str, Any],
    spec_dir_res: Path,
    body_only: bool = False,
) -> Tuple[bytes, np.ndarray]:
    """Resolve one frame's `(png_bytes, rgba_uint8)` using Pass-1/Pass-2 body-keyed cache reconciliation or 2D EDT."""
    import hashlib
    from . import normal_map as _nm
    from .ground import is_detail_overlay_layer

    fid = rf.spec.id
    c_entry = cache_frames.get(fid)
    m2 = getattr(rf, "m2_state", None)
    lspec = getattr(spec, "layers_spec", None)

    if body_only:
        body_c, body_p = compute_m2_body_composite(spec, rf)
        h, w = body_c.shape
        body_op = body_c >= 0
        detail_ld: Optional[Any] = None
        det_c: Optional[np.ndarray] = None
        det_p: Optional[np.ndarray] = None
        det_op = np.zeros((h, w), dtype=bool)
        detail_below_body = False
        detail_mid_body = False
        if m2 is not None and lspec is not None:
            _vb, body_layers, detail_ld, _vf, _mid = _classify_m2_layers(lspec)
            if detail_ld is not None:
                det_c = m2.layer_colors[detail_ld.id]
                det_p = m2.layer_parts.get(detail_ld.id)
                det_op = det_c >= 0
                if body_layers:
                    min_bz = min(ld.z for ld in body_layers)
                    max_bz = max(ld.z for ld in body_layers)
                    detail_below_body = detail_ld.z < min_bz
                    detail_mid_body = min_bz < detail_ld.z < max_bz

        has_det = bool(det_c is not None and det_op.any())
        if has_det and det_c is not None:
            body_plus_det_c = np.where(body_op, body_c, det_c) if detail_below_body else np.where(det_op, det_c, body_c)
        else:
            body_plus_det_c = body_c

        loaded_body: Optional[Tuple[bytes, np.ndarray]] = None
        if m2 is not None and lspec is not None and isinstance(c_entry, dict) and not (has_det and detail_mid_body):
            body_sha = hashlib.sha256(np.ascontiguousarray(body_c, dtype=np.int16).tobytes()).hexdigest()
            body_diff_rgba = np.asarray(Grid(body_c, rf.grid.palette).to_image(1).convert("RGBA"), dtype=np.uint8)
            if c_entry.get("body_sha256") == body_sha and isinstance(c_entry.get("body_normal_png"), str):
                loaded_body = _load_contained_normal_png(
                    spec, spec_dir_res, c_entry["body_normal_png"], body_diff_rgba, f"{fid}_body_normal"
                )
            elif (
                "body_sha256" not in c_entry
                and c_entry.get("sha256") == body_sha
                and isinstance(c_entry.get("normal_png"), str)
            ):
                loaded_body = _load_contained_normal_png(
                    spec, spec_dir_res, c_entry["normal_png"], body_diff_rgba, f"{fid}_body_normal"
                )

        if loaded_body is not None:
            raw_body_nb, body_norm_rgba = loaded_body
            if not has_det:
                return raw_body_nb, body_norm_rgba
            assert det_c is not None
            comp_norm = np.empty((h, w, 4), dtype=np.uint8)
            comp_norm[...] = _nm.TRANSPARENT_NORMAL_RGBA
            det_norm = _nm.synthesize_normal_map_2d(
                Grid(det_c, rf.grid.palette),
                part_grid=det_p,
                vfx_mask=None,
                y_convention=conv,
            )
            if detail_below_body:
                comp_norm[det_op] = det_norm[det_op]
                if body_op.any():
                    comp_norm[body_op] = body_norm_rgba[body_op]
            else:
                if body_op.any():
                    comp_norm[body_op] = body_norm_rgba[body_op]
                comp_norm[det_op] = det_norm[det_op]
            bpd_rgba = np.asarray(Grid(body_plus_det_c, rf.grid.palette).to_image(1).convert("RGBA"), dtype=np.uint8)
            if not _nm.verify_normal_map_parity(bpd_rgba, comp_norm, label=f"{fid}_body_normal"):
                return png_bytes(Image.fromarray(comp_norm, mode="RGBA")), comp_norm

        # Fallback: 2D EDT synthesis on body (+ detail_overlay if non-empty)
        comp_norm = np.empty((h, w, 4), dtype=np.uint8)
        comp_norm[...] = _nm.TRANSPARENT_NORMAL_RGBA
        body_norm_2d: Optional[np.ndarray] = None
        if body_op.any():
            body_norm_2d = _nm.synthesize_normal_map_2d(
                Grid(body_c, rf.grid.palette),
                part_grid=body_p,
                vfx_mask=None,
                y_convention=conv,
            )
        if has_det and det_c is not None:
            det_norm = _nm.synthesize_normal_map_2d(
                Grid(det_c, rf.grid.palette),
                part_grid=det_p,
                vfx_mask=None,
                y_convention=conv,
            )
            if detail_below_body:
                comp_norm[det_op] = det_norm[det_op]
                if body_norm_2d is not None:
                    comp_norm[body_op] = body_norm_2d[body_op]
            else:
                if body_norm_2d is not None:
                    comp_norm[body_op] = body_norm_2d[body_op]
                comp_norm[det_op] = det_norm[det_op]
        elif body_norm_2d is not None:
            comp_norm = body_norm_2d
        return png_bytes(Image.fromarray(comp_norm, mode="RGBA")), comp_norm

    # Full-frame normal resolution
    # 1. Fast path: exact composite SHA-256 hit (100% legacy compatible)
    frame_sha = hashlib.sha256(np.ascontiguousarray(rf.grid.data, dtype=np.int16).tobytes()).hexdigest()
    d_rgba_full: Optional[np.ndarray] = None
    if (
        isinstance(c_entry, dict)
        and c_entry.get("sha256") == frame_sha
        and isinstance(c_entry.get("normal_png"), str)
    ):
        d_rgba_full = np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
        loaded_full = _load_contained_normal_png(
            spec, spec_dir_res, c_entry["normal_png"], d_rgba_full, f"{fid}_normal"
        )
        if loaded_full is not None:
            return loaded_full

    # 2. Body-keyed Pass-1/Pass-2 reconciliation path (M2 with cached body_sha256 & body_normal_png)
    if (
        m2 is not None
        and lspec is not None
        and isinstance(c_entry, dict)
        and isinstance(c_entry.get("body_sha256"), str)
        and isinstance(c_entry.get("body_normal_png"), str)
    ):
        vfx_back_layers, body_layers, detail_ld, vfx_front_layers, mid_non_body = _classify_m2_layers(lspec)
        if body_layers and not mid_non_body:
            body_c, _body_p = compute_m2_body_composite(spec, rf)
            body_sha = hashlib.sha256(np.ascontiguousarray(body_c, dtype=np.int16).tobytes()).hexdigest()
            if body_sha == c_entry["body_sha256"]:
                body_diff_rgba = np.asarray(Grid(body_c, rf.grid.palette).to_image(1).convert("RGBA"), dtype=np.uint8)
                loaded_body = _load_contained_normal_png(
                    spec, spec_dir_res, c_entry["body_normal_png"], body_diff_rgba, f"{fid}_body_normal"
                )
                if loaded_body is not None:
                    _raw_body_nb, body_norm_rgba = loaded_body
                    h, w = body_c.shape
                    comp_norm = np.empty((h, w, 4), dtype=np.uint8)
                    comp_norm[...] = _nm.TRANSPARENT_NORMAL_RGBA

                    min_body_z = min(ld.z for ld in body_layers)
                    max_body_z = max(ld.z for ld in body_layers)
                    below_layers = list(vfx_back_layers)
                    above_layers = list(vfx_front_layers)
                    if detail_ld is not None:
                        if detail_ld.z < min_body_z:
                            below_layers.append(detail_ld)
                            below_layers.sort(key=lambda l: l.z)
                        elif detail_ld.z > max_body_z:
                            above_layers.append(detail_ld)
                            above_layers.sort(key=lambda l: l.z)

                    def _stamp_overlay_layer(ld: Any) -> None:
                        c_l = m2.layer_colors[ld.id]
                        op_l = c_l >= 0
                        if not op_l.any():
                            return
                        if is_detail_overlay_layer(ld.id):
                            det_norm = _nm.synthesize_normal_map_2d(
                                Grid(c_l, rf.grid.palette),
                                part_grid=m2.layer_parts.get(ld.id),
                                vfx_mask=None,
                                y_convention=conv,
                            )
                            comp_norm[op_l] = det_norm[op_l]
                        else:
                            comp_norm[op_l] = _nm.FLAT_NORMAL_RGBA

                    for ld in below_layers:
                        _stamp_overlay_layer(ld)
                    body_op = body_c >= 0
                    if body_op.any():
                        comp_norm[body_op] = body_norm_rgba[body_op]
                    for ld in above_layers:
                        _stamp_overlay_layer(ld)

                    if d_rgba_full is None:
                        d_rgba_full = np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
                    if not _nm.verify_normal_map_parity(d_rgba_full, comp_norm, label=f"{fid}_normal"):
                        return png_bytes(Image.fromarray(comp_norm, mode="RGBA")), comp_norm

    # 3. Fallback: 2D EDT synthesis with Condition C2a top-layer detail_overlay masking
    part_g, vfx_m = _nm.resolve_frame_normal_masks(spec, rf)
    n_rgba = _nm.synthesize_normal_map_2d(
        rf.grid,
        part_grid=part_g,
        vfx_mask=vfx_m,
        y_convention=conv,
    )
    return png_bytes(Image.fromarray(n_rgba, mode="RGBA")), n_rgba


def _resolve_frame_normal_bytes(
    spec: AnimSpec,
    frames: List[ResolvedFrame],
    *,
    columns: Optional[int] = None,
    y_convention: str = "opengl",
) -> Tuple[List[bytes], bytes]:
    """Generate per-frame normal PNG bytes (hitting Pass-1 SHA-256 or body-keyed cache when valid) and packed sheet PNG bytes."""
    from .normal_map import normalize_y_convention, pack_normal_sheet

    conv = normalize_y_convention(y_convention)
    spec_dir_res = spec.dir.resolve(strict=False)
    cache_frames = _load_normal_cache_frames(spec, conv)

    frame_norm_bytes: List[bytes] = []
    frame_norm_arrays: List[np.ndarray] = []
    for rf in frames:
        nb, n_rgba = _resolve_single_frame_normal(
            spec,
            rf,
            conv=conv,
            cache_frames=cache_frames,
            spec_dir_res=spec_dir_res,
            body_only=False,
        )
        frame_norm_bytes.append(nb)
        frame_norm_arrays.append(n_rgba)

    cols = columns or len(frames)
    sheet_png_bytes, _sheet_dims = pack_normal_sheet(frame_norm_arrays, columns=cols)
    return frame_norm_bytes, sheet_png_bytes


def _resolve_body_only_normal_bytes(
    spec: AnimSpec,
    frames: List[ResolvedFrame],
    *,
    columns: Optional[int] = None,
    y_convention: str = "opengl",
) -> Tuple[List[bytes], bytes]:
    """Generate per-frame body-only normal PNG bytes (body + detail_overlay only, VFX transparent) and packed sheet PNG bytes."""
    from .normal_map import normalize_y_convention, pack_normal_sheet

    conv = normalize_y_convention(y_convention)
    spec_dir_res = spec.dir.resolve(strict=False)
    cache_frames = _load_normal_cache_frames(spec, conv)

    frame_norm_bytes: List[bytes] = []
    frame_norm_arrays: List[np.ndarray] = []
    for rf in frames:
        nb, n_rgba = _resolve_single_frame_normal(
            spec,
            rf,
            conv=conv,
            cache_frames=cache_frames,
            spec_dir_res=spec_dir_res,
            body_only=True,
        )
        frame_norm_bytes.append(nb)
        frame_norm_arrays.append(n_rgba)

    cols = columns or len(frames)
    sheet_png_bytes, _sheet_dims = pack_normal_sheet(frame_norm_arrays, columns=cols)
    return frame_norm_bytes, sheet_png_bytes


def _is_hit_event(events: Sequence[str]) -> bool:
    return any("hit" in str(ev).lower() or "impact" in str(ev).lower() for ev in events)


def _classify_split_vfx_layers(lspec: Any) -> Tuple[List[Any], List[Any], List[Any]]:
    """Classify visible M2 layers into `(vfx_back, body_plus_detail, vfx_front)` for 3-sheet `--split-vfx`.

    Verifies strictly non-interleaved depth order so `alpha_composite(vfx_back -> body -> vfx_front)`
    is guaranteed 0px identical to the canonical flattened sheet.
    """
    from .ground import is_detail_overlay_layer

    vis_asc = [ld for ld in lspec.layers if ld.visible]
    body_group: List[Any] = []
    vfx_layers: List[Any] = []
    for ld in vis_asc:
        if is_detail_overlay_layer(ld.id) or not _is_m2_vfx_layer(ld, lspec):
            body_group.append(ld)
        else:
            vfx_layers.append(ld)

    if not body_group:
        return [], [], vfx_layers

    min_bg_z = min(ld.z for ld in body_group)
    max_bg_z = max(ld.z for ld in body_group)
    vfx_back = [ld for ld in vfx_layers if ld.z < min_bg_z]
    vfx_front = [ld for ld in vfx_layers if ld.z > max_bg_z]
    interleaved = [ld for ld in vfx_layers if min_bg_z < ld.z < max_bg_z]
    if interleaved:
        raise SpecError(
            f"split-vfx requires non-interleaved depth order; ephemeral VFX layer(s) "
            f"{[ld.id for ld in interleaved]} fall inside body depth range [{min_bg_z}..{max_bg_z}]",
            code="invalid-spec-field",
        )
    return vfx_back, body_group, vfx_front


def _build_split_vfx_sheet_bytes(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    columns: Optional[int],
) -> Dict[str, bytes]:
    """Pack `<name>_vfx_back.png`, `<name>_body.png`, `<name>_vfx_front.png` with canonical sheet geometry."""
    lspec = spec.layers_spec
    if lspec is None:
        raise SpecError("split-vfx requires an M2 layered spec (layers.json)", code="invalid-spec-field")

    vfx_back_layers, body_group_layers, vfx_front_layers = _classify_split_vfx_layers(lspec)
    g0 = frames[0].grid
    w, h = g0.width, g0.height
    cols = columns or len(frames)
    rows = (len(frames) + cols - 1) // cols

    def _pack_group(group_layers: Sequence[Any]) -> bytes:
        sheet = Image.new("RGBA", (cols * w, rows * h), (0, 0, 0, 0))
        if group_layers:
            for i, rf in enumerate(frames):
                m2 = rf.m2_state
                if m2 is None:
                    raise SpecError(
                        f"frame {rf.spec.id!r}: missing m2_state for --split-vfx export",
                        code="invalid-spec-field",
                    )
                c_arr = np.full((h, w), TRANSPARENT, dtype=np.int16)
                for ld in group_layers:
                    lc = m2.layer_colors[ld.id]
                    op = lc >= 0
                    if op.any():
                        c_arr[op] = lc[op]
                cell_im = Grid(c_arr, rf.grid.palette).to_image(1)
                sheet.alpha_composite(cell_im, ((i % cols) * w, (i // cols) * h))
        return png_bytes(sheet)

    return {
        "vfx_back": _pack_group(vfx_back_layers),
        "body": _pack_group(body_group_layers),
        "vfx_front": _pack_group(vfx_front_layers),
    }


def build_combat_events_dict(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    *,
    ground_y: Optional[int],
) -> Dict[str, Any]:
    """Build closed `pixelsmith-combat-events/1` JSON metadata with ground-aligned Unity pivot & hit frames."""
    from .ground import compute_ground_pivot_norm_unity

    if not frames:
        raise SpecError("build_combat_events_dict requires at least one frame", code="invalid-spec-field")

    g0 = frames[0].grid
    w, h = int(g0.width), int(g0.height)
    gy_int: Optional[int] = int(ground_y) if ground_y is not None else None
    ground_offset_px: Optional[int] = (h - 1 - gy_int) if gy_int is not None else None
    ground_pivot: Optional[List[float]] = (
        compute_ground_pivot_norm_unity(h, gy_int) if gy_int is not None else None
    )

    vfx_layers_meta: List[Dict[str, Any]] = []
    if spec.layers_spec is not None:
        vb_ls, _body_ls, detail_ld, vf_ls, mid_ls = _classify_m2_layers(spec.layers_spec)
        role_entries: List[Tuple[int, Dict[str, Any]]] = []
        for ld in vb_ls:
            role_entries.append((int(ld.z), {"id": str(ld.id), "role": "vfx_back", "z": int(ld.z)}))
        if detail_ld is not None:
            role_entries.append((int(detail_ld.z), {"id": str(detail_ld.id), "role": "detail_overlay", "z": int(detail_ld.z)}))
        for ld in vf_ls:
            role_entries.append((int(ld.z), {"id": str(ld.id), "role": "vfx_front", "z": int(ld.z)}))
        for ld in mid_ls:
            if detail_ld is not None and ld.id == detail_ld.id:
                continue
            role_entries.append((int(ld.z), {"id": str(ld.id), "role": "vfx_mid", "z": int(ld.z)}))
        role_entries.sort(key=lambda pair: pair[0])
        vfx_layers_meta = [entry for _z, entry in role_entries]

    anc_frames = spec.anchors_data.get("frames") if isinstance(spec.anchors_data, dict) else None
    hit_frames: List[int] = []
    frame_entries: List[Dict[str, Any]] = []
    for idx, rf in enumerate(frames):
        evs = [str(ev) for ev in rf.spec.events]
        is_hit = _is_hit_event(evs)
        if is_hit:
            hit_frames.append(int(idx))

        impact_xy: Optional[List[float]] = None
        hitstop_ms = 0
        recoil_px = 0.0
        screen_shake = 0.0

        if is_hit:
            hitstop_ms = int(rf.spec.duration_ms)
            screen_shake = round(min(1.0, max(0.25, float(rf.spec.duration_ms) / 240.0)), 3)
            recoil_px = 2.0
            if isinstance(anc_frames, dict):
                af = anc_frames.get(rf.spec.id)
                pts = af.get("points") if isinstance(af, dict) else None
                wt = pts.get("weapon_tip") if isinstance(pts, dict) else None
                if isinstance(wt, dict) and wt.get("visible", True) is not False and "x" in wt and "y" in wt:
                    impact_xy = [round(float(wt["x"]), 2), round(float(wt["y"]), 2)]
                    vx = float(wt.get("vx", 0.0))
                    vy = float(wt.get("vy", 0.0))
                    spd = math.hypot(vx, vy)
                    if spd > 0.0:
                        recoil_px = round(min(6.0, max(1.0, spd * 0.25)), 2)

        frame_entries.append({
            "index": int(idx),
            "id": str(rf.spec.id),
            "duration_ms": int(rf.spec.duration_ms),
            "kind": str(rf.spec.kind),
            "events": evs,
            "hitstop_ms": hitstop_ms,
            "impact_xy": impact_xy,
            "recoil_px": recoil_px,
            "screen_shake": screen_shake,
        })

    return {
        "schema": COMBAT_EVENTS_SCHEMA,
        "name": str(spec.name),
        "canvas_size": [w, h],
        "ground_y": gy_int,
        "ground_offset_from_bottom_px": ground_offset_px,
        "ground_pivot_norm_unity": ground_pivot,
        "hit_frames": hit_frames,
        "vfx_layers": vfx_layers_meta,
        "frames": frame_entries,
    }


def _validate_beat_strip_out_path(out_path: str | Path, w_root: Optional[Path]) -> Path:
    """Validate writable beat-strip PNG path with strict symlink/junction and optional workspace containment checks."""
    from .normal_map import _validate_writable_out_path

    raw_str = os.fspath(out_path)
    if not raw_str or "\x00" in raw_str:
        raise SpecError(f"invalid-relative-path: invalid output path {out_path!r}", code="invalid-relative-path")
    outp = Path(raw_str)
    if not outp.is_absolute():
        cur = Path.cwd()
        for part in outp.parts:
            if part == ".":
                continue
            if part == "..":
                if cur.exists() and is_symlink_or_junction(cur):
                    raise SpecError(
                        f"path-escapes-trusted-root: symlink/junction {cur}",
                        code="path-escapes-trusted-root",
                    )
                cur = cur.parent
            else:
                cur = cur / part
                if is_symlink_or_junction(cur):
                    raise SpecError(
                        f"path-escapes-trusted-root: symlink/junction {cur}",
                        code="path-escapes-trusted-root",
                    )

    out_abs = _validate_writable_out_path(outp, w_root)
    if w_root is None:
        # Walk every ancestor checking for symlinks/junctions (exempting macOS /tmp and /var system symlinks)
        cur = out_abs
        while True:
            skip_mac_sys = sys.platform == "darwin" and str(cur) in ("/tmp", "/var")
            if not skip_mac_sys and is_symlink_or_junction(cur):
                raise SpecError(
                    f"path-escapes-trusted-root: symlink/junction {cur}",
                    code="path-escapes-trusted-root",
                )
            if cur == cur.parent:
                break
            cur = cur.parent
    return out_abs


def _write_atomic_png_bytes(out_abs: Path, data: bytes, w_root: Optional[Path]) -> None:
    """Atomically write PNG bytes to a validated path with post-mkdir symlink/containment recheck."""
    out_abs.parent.mkdir(parents=True, exist_ok=True)
    res_parent = out_abs.parent.resolve(strict=True)
    if is_symlink_or_junction(out_abs.parent) or (w_root is not None and not res_parent.is_relative_to(w_root)):
        raise SpecError(
            f"path-escapes-trusted-root: output parent {out_abs.parent} escapes trusted root",
            code="path-escapes-trusted-root",
        )
    dst = res_parent / out_abs.name
    if is_symlink_or_junction(dst):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction target {dst}", code="path-escapes-trusted-root")
    fd, tmp_name = tempfile.mkstemp(dir=str(res_parent), prefix=f".{out_abs.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if is_symlink_or_junction(dst):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction target {dst}",
                code="path-escapes-trusted-root",
            )
        os.replace(tmp_path, dst)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _select_beat_strip_indices(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    pen_counts: Sequence[int],
    max_frames: int,
) -> List[int]:
    """Select up to `max_frames` representative frame indices in chronological order."""
    n = len(frames)
    cap = min(max_frames, n)
    if n <= cap:
        return list(range(n))

    selected: List[int] = []
    chosen: set[int] = set()

    def _add(idx: int) -> None:
        if len(selected) < cap and idx not in chosen and 0 <= idx < n:
            chosen.add(idx)
            selected.append(idx)

    # 1. Always include f0
    _add(0)
    # 2. Hit / impact event frames
    for i, rf in enumerate(frames):
        if _is_hit_event(rf.spec.events):
            _add(i)
    # 3. Any ground-penetrating frames (highest penetration count first)
    pen_ranked = sorted(
        (i for i in range(n) if pen_counts[i] > 0),
        key=lambda i: (-pen_counts[i], i),
    )
    for i in pen_ranked:
        _add(i)
    # 4. Any other event frames
    for i, rf in enumerate(frames):
        if rf.spec.events:
            _add(i)
    # 5. Final frame
    _add(n - 1)

    # 6. Peak-velocity frames from anchors_data (weapon_tip first, else max anchor speed)
    anc_frames = spec.anchors_data.get("frames") if isinstance(spec.anchors_data, dict) else None
    if isinstance(anc_frames, dict):
        vel_scores: List[Tuple[float, int]] = []
        for i, rf in enumerate(frames):
            af = anc_frames.get(rf.spec.id)
            pts = af.get("points") if isinstance(af, dict) else None
            if not isinstance(pts, dict):
                continue
            spd = 0.0
            wt = pts.get("weapon_tip")
            if isinstance(wt, dict):
                spd = math.hypot(float(wt.get("vx", 0.0)), float(wt.get("vy", 0.0)))
            else:
                for pt in pts.values():
                    if isinstance(pt, dict):
                        spd = max(spd, math.hypot(float(pt.get("vx", 0.0)), float(pt.get("vy", 0.0))))
            if spd > 0.0:
                vel_scores.append((spd, i))
        vel_scores.sort(key=lambda pair: (-pair[0], pair[1]))
        for _spd, i in vel_scores:
            _add(i)

    # 7 & 8. Key frames and peak pixel-change frames vs previous frame
    deltas = [0] + [int((frames[i].grid.data != frames[i - 1].grid.data).sum()) for i in range(1, n)]
    key_ranked = sorted((i for i in range(n) if frames[i].spec.kind == "key"), key=lambda i: (-deltas[i], i))
    for i in key_ranked:
        _add(i)
    chg_ranked = sorted(range(n), key=lambda i: (-deltas[i], i))
    for i in chg_ranked:
        _add(i)

    return sorted(selected)


def render_beat_strip(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    out_path: str | Path,
    *,
    scale: int = 3,
    max_frames: int = 8,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Render a crisp nearest-neighbor combat beat-strip PNG with `ground_y` line, penetration alerts, and anchor dots."""
    from .ground import _ground_opaque_mask, is_fixed_floor_enforced, resolve_ground_y

    if not is_int_strict(scale) or int(scale) < 1:
        raise SpecError(f"scale must be an integer >= 1, got {scale!r}", code="invalid-spec-field")
    if not is_int_strict(max_frames) or int(max_frames) < 1:
        raise SpecError(f"max_frames must be an integer >= 1, got {max_frames!r}", code="invalid-spec-field")
    if not frames:
        raise SpecError("render_beat_strip requires at least one frame", code="invalid-spec-field")

    w_root: Optional[Path] = None
    if workspace_root is not None:
        w_root = establish_trusted_workspace_root(spec.path, workspace_root=workspace_root, err_cls=SpecError)
    out_abs = _validate_beat_strip_out_path(out_path, w_root)

    sc = int(scale)
    cap = int(max_frames)
    g0 = frames[0].grid
    w, h = int(g0.width), int(g0.height)
    gy = resolve_ground_y(spec, frames)
    floor_enforced = is_fixed_floor_enforced(spec)

    masks: List[np.ndarray] = [_ground_opaque_mask(rf, spec) for rf in frames]
    pen_counts: List[int] = []
    for mask in masks:
        if floor_enforced and gy is not None and gy + 1 < h:
            pen_counts.append(int(mask[gy + 1 :, :].sum()))
        else:
            pen_counts.append(0)

    # Count total penetrating frames across the entire clip (not truncated by max_frames)
    pen_frames_count = sum(1 for c in pen_counts if c > 0)

    sel_indices = _select_beat_strip_indices(spec, frames, pen_counts, cap)
    n_sel = len(sel_indices)

    cell_w = w * sc
    cell_h = h * sc
    pad = 8
    top_h = 26
    bot_h = 16
    W = n_sel * (cell_w + pad) + pad
    H = top_h + cell_h + bot_h + pad * 2

    canvas = Image.new("RGBA", (W, H), (18, 21, 28, 255))
    draw = ImageDraw.Draw(canvas)
    font = _font()

    # Build reusable neutral dark checkerboard tile for cell backdrop
    chk_block = max(4, sc)
    yy_c, xx_c = np.mgrid[0:cell_h, 0:cell_w]
    chk_parity = ((yy_c // chk_block) + (xx_c // chk_block)) & 1
    chk_arr = np.empty((cell_h, cell_w, 4), dtype=np.uint8)
    chk_arr[chk_parity == 0] = (28, 32, 42, 255)
    chk_arr[chk_parity == 1] = (36, 41, 53, 255)
    chk_tile = Image.fromarray(chk_arr, mode="RGBA")

    anc_frames = spec.anchors_data.get("frames") if isinstance(spec.anchors_data, dict) else None
    anc_dot_colors = (
        ("weapon_tip", (255, 210, 40, 255)),
        ("foot_l", (60, 190, 255, 255)),
        ("foot_r", (255, 110, 200, 255)),
    )

    for pos, idx in enumerate(sel_indices):
        rf = frames[idx]
        mask = masks[idx]
        pen_px = pen_counts[idx]

        cx = pad + pos * (cell_w + pad)
        cy = pad
        spr_y = cy + top_h

        # Top header label (frame_id + duration_ms, event tags / kind)
        draw.text((cx, cy), f"{rf.spec.id} {rf.spec.duration_ms}ms", fill=(225, 232, 245, 255), font=font)
        if rf.spec.events:
            ev_txt = ",".join(str(e) for e in rf.spec.events)
            ev_col = (255, 210, 70, 255) if _is_hit_event(rf.spec.events) else (120, 215, 240, 255)
            draw.text((cx, cy + 12), ev_txt, fill=ev_col, font=font)
        else:
            draw.text((cx, cy + 12), str(rf.spec.kind), fill=(135, 145, 168, 255), font=font)

        # Cell checkerboard backdrop + sprite
        canvas.alpha_composite(chk_tile, (cx, spr_y))
        canvas.alpha_composite(rf.grid.to_image(sc), (cx, spr_y))

        # Highlight every penetrating pixel (y > ground_y) in bright red
        if gy is not None and pen_px > 0 and gy + 1 < h:
            rel_ys, xs = np.nonzero(mask[gy + 1 :, :])
            ys = rel_ys + (gy + 1)
            ov = Image.new("RGBA", (cell_w, cell_h), (0, 0, 0, 0))
            ov_draw = ImageDraw.Draw(ov)
            for py_i, px_i in zip(ys.tolist(), xs.tolist()):
                x0 = px_i * sc
                y0 = py_i * sc
                ov_draw.rectangle([x0, y0, x0 + sc - 1, y0 + sc - 1], fill=(255, 32, 32, 220))
            canvas.alpha_composite(ov, (cx, spr_y))

        # Horizontal 1px ground_y floor reference line across full cell
        if gy is not None:
            line_y = spr_y + (gy + 1) * sc - 1
            line_col = (255, 40, 40, 255) if pen_px > 0 else (48, 220, 140, 255)
            draw.line([(cx, line_y), (cx + cell_w - 1, line_y)], fill=line_col, width=1)

        # Optional anchor trajectory dots (weapon_tip, foot_l, foot_r)
        if isinstance(anc_frames, dict):
            af = anc_frames.get(rf.spec.id)
            pts = af.get("points") if isinstance(af, dict) else None
            if isinstance(pts, dict):
                dot_r = max(1, sc // 2)
                for pname, dcol in anc_dot_colors:
                    pt = pts.get(pname)
                    if not isinstance(pt, dict) or pt.get("visible", True) is False:
                        continue
                    if "x" not in pt or "y" not in pt:
                        continue
                    ax = cx + int(round((float(pt["x"]) + 0.5) * sc - 0.5))
                    ay = spr_y + int(round((float(pt["y"]) + 0.5) * sc - 0.5))
                    ax = max(cx, min(cx + cell_w - 1, ax))
                    ay = max(spr_y, min(spr_y + cell_h - 1, ay))
                    draw.rectangle(
                        [ax - dot_r, ay - dot_r, ax + dot_r, ay + dot_r],
                        fill=dcol,
                        outline=(15, 18, 24, 255),
                    )

        # Subtle cell border (bright red if cell has penetration)
        border_col = (255, 48, 48, 255) if pen_px > 0 else (64, 72, 92, 255)
        draw.rectangle([cx - 1, spr_y - 1, cx + cell_w, spr_y + cell_h], outline=border_col, width=1)

        # Bottom footer label
        foot_y = spr_y + cell_h + 3
        if pen_px > 0:
            draw.text((cx, foot_y), f"PEN:{pen_px}px", fill=(255, 64, 64, 255), font=font)
        elif gy is not None:
            draw.text((cx, foot_y), f"gy={gy} OK", fill=(90, 210, 140, 255), font=font)
        else:
            draw.text((cx, foot_y), f"#{idx}", fill=(140, 150, 170, 255), font=font)

    out_buf = io.BytesIO()
    canvas.convert("RGB").save(out_buf, format="PNG")
    _write_atomic_png_bytes(out_abs, out_buf.getvalue(), w_root)

    return {
        "out_path": str(out_path),
        "selected_frames": [frames[i].spec.id for i in sel_indices],
        "ground_y": gy,
        "penetration_frames": pen_frames_count,
        "scale": sc,
    }


def sheet_json(
    spec: AnimSpec,
    frames: List[ResolvedFrame],
    sheet_name: str,
    size: Tuple[int, int, int],
    *,
    normal_maps: bool = False,
    normal_y_convention: str = "opengl",
    split_vfx: bool = False,
    combat_events: bool = False,
    ground_y: Optional[int] = None,
) -> dict:
    g0 = frames[0].grid
    sw, sh, cols = size
    entries = []
    for i, f in enumerate(frames):
        x, y = (i % cols) * g0.width, (i // cols) * g0.height
        entry: Dict[str, Any] = {
            "filename": f"{spec.name} {i}",
            "frame": {"x": x, "y": y, "w": g0.width, "h": g0.height},
            "rotated": False,
            "trimmed": False,
            "spriteSourceSize": {"x": 0, "y": 0, "w": g0.width, "h": g0.height},
            "sourceSize": {"w": g0.width, "h": g0.height},
            "duration": f.spec.duration_ms,
        }
        if normal_maps:
            entry["normalFrame"] = f"frames/{spec.name}_{i:02d}_normal.png"
        entries.append(entry)
    events = [{"frame": i, "name": e} for i, f in enumerate(frames) for e in f.spec.events]
    ps_meta: Dict[str, Any] = {
        "cellWidth": g0.width,
        "cellHeight": g0.height,
        "columns": cols,
        "ppu": spec.ppu,
        "pivot": spec.pivot,
        "loop": spec.loop,
        "events": events,
        "palette": [to_hex(c) for c in g0.palette],
    }
    if normal_maps:
        from .normal_map import convention_label

        norm_sheet_name = f"{spec.name}_normal.png"
        ps_meta["normalSheet"] = norm_sheet_name
        ps_meta["normalConvention"] = convention_label(normal_y_convention)
        ps_meta["unitySecondaryTexture"] = {
            "name": "_NormalMap",
            "file": norm_sheet_name,
        }
    if ground_y is not None:
        from .ground import compute_ground_pivot_norm_unity

        ps_meta["groundY"] = int(ground_y)
        ps_meta["groundPivotNormUnity"] = compute_ground_pivot_norm_unity(g0.height, int(ground_y))
    if split_vfx:
        sv_meta: Dict[str, Any] = {
            "vfxBack": f"{spec.name}_vfx_back.png",
            "body": f"{spec.name}_body.png",
            "vfxFront": f"{spec.name}_vfx_front.png",
        }
        if normal_maps:
            sv_meta["bodyNormal"] = f"{spec.name}_body_normal.png"
        ps_meta["splitVfx"] = sv_meta
    if combat_events:
        ps_meta["combatEvents"] = f"{spec.name}_combat_events.json"
    return {
        "frames": entries,
        "meta": {
            "app": "pixelsmith",
            "version": __version__,
            "image": sheet_name,
            "format": "RGBA8888",
            "size": {"w": sw, "h": sh},
            "scale": "1",
            "frameTags": [
                {"name": spec.name, "from": 0, "to": len(frames) - 1, "direction": spec.direction}
            ],
            "pixelsmith": ps_meta,
        },
    }


def _write_anim_export_scale_sidecars_in_session(
    session: Any,
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    sheet_png_bytes: bytes,
    export_scale: int,
    *,
    normal_frame_bytes: Optional[Sequence[bytes]] = None,
    normal_sheet_bytes: Optional[bytes] = None,
    split_vfx_bytes: Optional[Dict[str, bytes]] = None,
    body_normal_sheet_bytes: Optional[bytes] = None,
) -> None:
    """Write additive nearest-neighbor upscaled PNG/GIF sidecars under export_{K}x/."""
    sub = f"export_{export_scale}x" if export_scale > 1 else None
    if hasattr(session, "prune_export_scale_dirs"):
        session.prune_export_scale_dirs(keep_name=sub)
    if export_scale <= 1 or sub is None:
        return
    keep_names = {f"{spec.name}_{i:02d}.png" for i in range(len(frames))}
    for i, f in enumerate(frames):
        session.write_atomic_bytes((sub, "frames"), f"{spec.name}_{i:02d}.png", png_bytes(f.grid.to_image(export_scale)))
        if normal_frame_bytes is not None:
            n_name = f"{spec.name}_{i:02d}_normal.png"
            keep_names.add(n_name)
            session.write_atomic_bytes(
                (sub, "frames"), n_name, scale_png_bytes_nearest(normal_frame_bytes[i], export_scale)
            )
    if hasattr(session, "prune_stale_files"):
        session.prune_stale_files((sub, "frames"), keep_names, suffix=".png")
    keep_root_pngs = {f"{spec.name}.png"}
    session.write_atomic_bytes((sub,), f"{spec.name}.png", scale_png_bytes_nearest(sheet_png_bytes, export_scale))
    if normal_sheet_bytes is not None:
        keep_root_pngs.add(f"{spec.name}_normal.png")
        session.write_atomic_bytes(
            (sub,), f"{spec.name}_normal.png", scale_png_bytes_nearest(normal_sheet_bytes, export_scale)
        )
    if split_vfx_bytes is not None:
        keep_root_pngs.update(
            {
                f"{spec.name}_vfx_back.png",
                f"{spec.name}_body.png",
                f"{spec.name}_vfx_front.png",
            }
        )
        session.write_atomic_bytes(
            (sub,), f"{spec.name}_vfx_back.png", scale_png_bytes_nearest(split_vfx_bytes["vfx_back"], export_scale)
        )
        session.write_atomic_bytes(
            (sub,), f"{spec.name}_body.png", scale_png_bytes_nearest(split_vfx_bytes["body"], export_scale)
        )
        session.write_atomic_bytes(
            (sub,), f"{spec.name}_vfx_front.png", scale_png_bytes_nearest(split_vfx_bytes["vfx_front"], export_scale)
        )
    if body_normal_sheet_bytes is not None:
        keep_root_pngs.add(f"{spec.name}_body_normal.png")
        session.write_atomic_bytes(
            (sub,), f"{spec.name}_body_normal.png", scale_png_bytes_nearest(body_normal_sheet_bytes, export_scale)
        )
    if hasattr(session, "prune_stale_files"):
        session.prune_stale_files((sub,), keep_root_pngs, suffix=".png")
    k_gif_buf = io.BytesIO()
    write_gif(frames, k_gif_buf, export_scale, spec.loop, direction=spec.direction)
    session.write_atomic_bytes((sub,), f"{spec.name}.gif", k_gif_buf.getvalue())


def build_with_resolved(
    spec_path: str,
    out_dir: Optional[str] = None,
    scale: Optional[int] = None,
    columns: Optional[int] = None,
    only_keys: bool = False,
    workspace_root: Optional[str] = None,
    require_lock: bool = False,
    hide_layers: Optional[Sequence[str]] = None,
    trace_enabled: bool = False,
    aseprite: bool = False,
    export_scale: int = 1,
    normal_maps: Optional[bool] = None,
    normal_y_convention: Optional[str] = None,
    split_vfx: bool = False,
    combat_events: bool = False,
) -> Tuple[dict, AnimSpec, List[ResolvedFrame], Optional[dict]]:
    """Resolve frames once, write all outputs, and return (summary, spec, built_frames, cached_lint_report).

    Note: when `only_keys=True`, all frames in `spec` are resolved before `keys_only(frames)`
    filters to key frames (post-resolution filter, not partial-DAG resolution).
    """
    exp_scale = validate_export_scale(export_scale)
    if require_lock:
        verify_anatomy_lock(spec_path, workspace_root=workspace_root)
    spec = load_spec(spec_path, workspace_root=workspace_root)
    if split_vfx and spec.layers_spec is None:
        raise SpecError("split-vfx requires an M2 layered spec (layers.json)", code="invalid-spec-field")
    eff_normal_maps = spec.normal_maps if normal_maps is None else bool(normal_maps)
    from .normal_map import normalize_y_convention
    eff_norm_conv = normalize_y_convention(
        spec.normal_y_convention if normal_y_convention is None else normal_y_convention
    )
    op_table: Optional[BuildOpTable] = None
    motion_ctx: Optional[object] = None
    need_trace = bool(trace_enabled or eff_normal_maps)
    if spec.motion_plan_spec is not None or any(fs.override_patch is not None for fs in spec.frames):
        internal_op_table = _make_op_table(spec) if need_trace else None
        frames, motion_ctx = resolve_frames_with_motion_context(
            spec, trace_enabled=need_trace, op_table=internal_op_table
        )
        op_table = internal_op_table if trace_enabled else None
    elif need_trace:
        frames, internal_op_table = resolve_frames_with_trace(spec)
        op_table = internal_op_table if trace_enabled else None
    else:
        frames = resolve_frames(spec)
    replay_findings: List[dict] = []
    cached_lint_report: Optional[dict] = None
    hidden_out_dir: Optional[Path] = None
    out = Path(out_dir) if out_dir else spec.dir / "out"
    if only_keys:
        frames = keys_only(frames)
        out = out / "keys"
    g0 = frames[0].grid
    sc = scale or _auto_scale(g0.width, g0.height)
    sheet_png = out / f"{spec.name}.png"
    diff_path = out / f"{spec.name}_diff.png"
    norm_frame_bytes: Optional[List[bytes]] = None
    norm_sheet_bytes: Optional[bytes] = None
    norm_sheet_path: Optional[Path] = (out / f"{spec.name}_normal.png") if eff_normal_maps else None
    if eff_normal_maps:
        norm_frame_bytes, norm_sheet_bytes = _resolve_frame_normal_bytes(
            spec, frames, columns=columns, y_convention=eff_norm_conv
        )

    sheet_ground_y: Optional[int] = None
    combat_events_bytes: Optional[bytes] = None
    combat_events_path: Optional[Path] = (out / f"{spec.name}_combat_events.json") if combat_events else None
    if combat_events or spec.ground_y is not None or spec.ground_policy == "fixed_floor":
        from .ground import resolve_ground_y

        sheet_ground_y = resolve_ground_y(spec, frames)
    if combat_events:
        ce_dict = build_combat_events_dict(spec, frames, ground_y=sheet_ground_y)
        combat_events_bytes = (json.dumps(ce_dict, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    if spec.layers_spec is not None:
        if hide_layers and only_keys:
            raise SpecError("--hide-layer cannot be combined with --keys-only", code="invalid-spec-field")

        split_vfx_bytes: Optional[Dict[str, bytes]] = None
        body_norm_sheet_bytes: Optional[bytes] = None
        if split_vfx:
            split_vfx_bytes = _build_split_vfx_sheet_bytes(spec, frames, columns)
            if eff_normal_maps:
                _bn_frames, body_norm_sheet_bytes = _resolve_body_only_normal_bytes(
                    spec, frames, columns=columns, y_convention=eff_norm_conv
                )

        sheet_buf = io.BytesIO()
        size = write_sheet(frames, sheet_buf, columns)
        sheet_meta_bytes = json.dumps(
            sheet_json(
                spec,
                frames,
                sheet_png.name,
                size,
                normal_maps=eff_normal_maps,
                normal_y_convention=eff_norm_conv,
                split_vfx=split_vfx,
                combat_events=combat_events,
                ground_y=sheet_ground_y,
            ),
            indent=2,
        ).encode("utf-8")
        gif_buf = io.BytesIO()
        gif_frames = write_gif(frames, gif_buf, sc, spec.loop, direction=spec.direction)
        contact_buf = io.BytesIO()
        write_contact_sheet(frames, contact_buf, sc)
        diff_bytes: Optional[bytes] = None
        if len(frames) >= 2:
            diff_buf = io.BytesIO()
            write_diff_sheet(frames, diff_buf, sc)
            diff_bytes = diff_buf.getvalue()

        ase_path: Optional[Path] = (out / f"{spec.name}.aseprite") if aseprite else None
        ase_bytes: Optional[bytes] = None
        if aseprite:
            from .aseprite_io import encode_aseprite_bytes
            ase_bytes = encode_aseprite_bytes(spec, frames)

        with open_isolated_export_session(out) as session:
            write_layered_bundle_in_session(
                session,
                spec,
                frames,
                sheet_png_bytes=sheet_buf.getvalue(),
                sheet_meta_bytes=sheet_meta_bytes,
                gif_bytes=gif_buf.getvalue(),
                contact_bytes=contact_buf.getvalue(),
                diff_bytes=diff_bytes,
                normal_frame_bytes=norm_frame_bytes,
                normal_sheet_bytes=norm_sheet_bytes,
                split_vfx_bytes=split_vfx_bytes,
                body_normal_sheet_bytes=body_norm_sheet_bytes,
                combat_events_bytes=combat_events_bytes,
            )
            if ase_bytes is not None:
                session.write_atomic_bytes((), f"{spec.name}.aseprite", ase_bytes)

            if hide_layers:
                iso_states, replay_findings = verify_isolated_layer_replay(spec, frames, hide_layers)
                hidden_slug = "_".join(hide_layers)
                hidden_dir_name = f"hidden_{hidden_slug}"
                hidden_out_dir = out / hidden_dir_name
                h_frames: List[ResolvedFrame] = []
                for idx_h, (f_orig, st_iso) in enumerate(zip(frames, iso_states)):
                    rf_h = ResolvedFrame(
                        f_orig.spec,
                        st_iso.grid,
                        0 if idx_h == 0 else int((st_iso.grid.data != iso_states[idx_h - 1].grid.data).sum()),
                        f_orig.empty_patch,
                        m2_state=st_iso,
                    )
                    session.write_atomic_bytes(
                        (hidden_dir_name, "frames"),
                        f"{spec.name}_{idx_h:02d}.png",
                        png_bytes(rf_h.grid.to_image(1)),
                    )
                    session.write_atomic_bytes(
                        (hidden_dir_name, "frames"),
                        f"{spec.name}_{idx_h:02d}.pgrid",
                        rf_h.grid.to_text().encode("utf-8"),
                    )
                    h_frames.append(rf_h)
                hs_buf = io.BytesIO()
                h_size = write_sheet(h_frames, hs_buf, columns)
                session.write_atomic_bytes((hidden_dir_name,), f"{spec.name}.png", hs_buf.getvalue())
                session.write_atomic_bytes(
                    (hidden_dir_name,),
                    f"{spec.name}.json",
                    json.dumps(sheet_json(spec, h_frames, sheet_png.name, h_size), indent=2).encode("utf-8"),
                )
                hg_buf = io.BytesIO()
                write_gif(h_frames, hg_buf, sc, spec.loop, direction=spec.direction)
                session.write_atomic_bytes((hidden_dir_name,), f"{spec.name}.gif", hg_buf.getvalue())
                hc_buf = io.BytesIO()
                write_contact_sheet(h_frames, hc_buf, sc)
                session.write_atomic_bytes((hidden_dir_name,), f"{spec.name}_contact.png", hc_buf.getvalue())
                if len(h_frames) >= 2:
                    hd_buf = io.BytesIO()
                    write_diff_sheet(h_frames, hd_buf, sc)
                    session.write_atomic_bytes((hidden_dir_name,), f"{spec.name}_diff.png", hd_buf.getvalue())

            crops: List[Path] = []
            if not only_keys:
                from .animlint import lint_animation

                cached_lint_report = lint_animation(spec, frames)
                crops = write_failure_crops_in_session(
                    session, frames, list(cached_lint_report["findings"]) + replay_findings, out
                )

            trace_info = None
            mc_diff_path: Optional[Path] = None
            if trace_enabled and op_table is not None:
                trace_info = save_trace_bundle(out, spec, frames, op_table, motion_ctx=motion_ctx, session=session)
                if len(frames) >= 2:
                    mc_diff_path = out / f"{spec.name}_mcdiff.png"
                    mc_buf = io.BytesIO()
                    write_mc_diff_sheet(frames, mc_buf, sc)
                    session.write_atomic_bytes((), f"{spec.name}_mcdiff.png", mc_buf.getvalue())

            _write_anim_export_scale_sidecars_in_session(
                session,
                spec,
                frames,
                sheet_buf.getvalue(),
                exp_scale,
                normal_frame_bytes=norm_frame_bytes,
                normal_sheet_bytes=norm_sheet_bytes,
                split_vfx_bytes=split_vfx_bytes,
                body_normal_sheet_bytes=body_norm_sheet_bytes,
            )
            session.verify_isolated_export()

        summary = {
            "name": spec.name,
            "frames": len(frames),
            "gif_frames": gif_frames,
            "export_scale": exp_scale,
            "normal_maps": eff_normal_maps,
            "normal_y_convention": eff_norm_conv if eff_normal_maps else None,
            "split_vfx": bool(split_vfx),
            "combat_events": bool(combat_events),
            "out_dir": str(out),
            "hidden_out_dir": str(hidden_out_dir) if hidden_out_dir else None,
            "replay_findings": replay_findings,
            "op_table": op_table.to_dict() if op_table is not None else None,
            "files": {
                "sheet": str(sheet_png),
                "normal_sheet": str(norm_sheet_path) if norm_sheet_path else None,
                "split_vfx_back": str(out / f"{spec.name}_vfx_back.png") if split_vfx else None,
                "split_body": str(out / f"{spec.name}_body.png") if split_vfx else None,
                "split_vfx_front": str(out / f"{spec.name}_vfx_front.png") if split_vfx else None,
                "body_normal_sheet": str(out / f"{spec.name}_body_normal.png") if (split_vfx and eff_normal_maps) else None,
                "combat_events": str(combat_events_path) if combat_events_path else None,
                "json": str(out / f"{spec.name}.json"),
                "gif": str(out / f"{spec.name}.gif"),
                "contact": str(out / f"{spec.name}_contact.png"),
                "diff": str(diff_path) if len(frames) >= 2 else None,
                "mc_diff": str(mc_diff_path) if mc_diff_path else None,
                "trace_ops": trace_info["op_table"] if trace_info else None,
                "trace_frames": trace_info["frames"] if trace_info else None,
                "frames_dir": str(out / "frames"),
                "manifest": str(out / "manifest.json"),
                "layers_dir": str(out / "layers"),
                "aseprite": str(ase_path) if ase_path else None,
                "anatomy_crops": [str(c) for c in crops],
                "export_scale_dir": str(out / f"export_{exp_scale}x") if exp_scale > 1 else None,
            },
        }
        return summary, spec, frames, cached_lint_report

    if hide_layers:
        raise SpecError("--hide-layer requires layers.json in spec.json", code="invalid-spec-field")

    sheet_buf = io.BytesIO()
    size = write_sheet(frames, sheet_buf, columns)
    sheet_meta_bytes = json.dumps(
        sheet_json(
            spec,
            frames,
            sheet_png.name,
            size,
            normal_maps=eff_normal_maps,
            normal_y_convention=eff_norm_conv,
            split_vfx=False,
            combat_events=combat_events,
            ground_y=sheet_ground_y,
        ),
        indent=2,
    ).encode("utf-8")
    gif_buf = io.BytesIO()
    gif_frames = write_gif(frames, gif_buf, sc, spec.loop, direction=spec.direction)
    contact_buf = io.BytesIO()
    write_contact_sheet(frames, contact_buf, sc)
    diff_bytes: Optional[bytes] = None
    if len(frames) >= 2:
        diff_buf = io.BytesIO()
        write_diff_sheet(frames, diff_buf, sc)
        diff_bytes = diff_buf.getvalue()
    ase_flat_path: Optional[Path] = (out / f"{spec.name}.aseprite") if aseprite else None
    ase_flat_bytes: Optional[bytes] = None
    if aseprite:
        from .aseprite_io import encode_aseprite_bytes
        ase_flat_bytes = encode_aseprite_bytes(spec, frames)

    trace_info = None
    mc_diff_path = None
    crops = []
    with open_isolated_export_session(out) as session:
        for i, f in enumerate(frames):
            f_buf = io.BytesIO()
            f.grid.to_image(1).save(f_buf, format="PNG")
            session.write_atomic_bytes(("frames",), f"{spec.name}_{i:02d}.png", f_buf.getvalue())
            if norm_frame_bytes is not None:
                session.write_atomic_bytes(("frames",), f"{spec.name}_{i:02d}_normal.png", norm_frame_bytes[i])
            pgrid_txt = f.grid.to_text()
            if trace_enabled:
                # Comment-safe header reference ignored by Grid.from_text
                pgrid_txt = pgrid_txt.replace("---\n", f"# trace-ref: trace/{spec.name}_{i:02d}.ptrace.npz\n---\n", 1)
            session.write_atomic_bytes(("frames",), f"{spec.name}_{i:02d}.pgrid", pgrid_txt.encode("utf-8"))
        session.write_atomic_bytes((), f"{spec.name}.png", sheet_buf.getvalue())
        if norm_sheet_bytes is not None:
            session.write_atomic_bytes((), f"{spec.name}_normal.png", norm_sheet_bytes)
        if combat_events_bytes is not None:
            session.write_atomic_bytes((), f"{spec.name}_combat_events.json", combat_events_bytes)
        stale_flat_root: List[str] = []
        if norm_sheet_bytes is None:
            stale_flat_root.append(f"{spec.name}_normal.png")
        if combat_events_bytes is None:
            stale_flat_root.append(f"{spec.name}_combat_events.json")
        if stale_flat_root and hasattr(session, "remove_files"):
            session.remove_files((), stale_flat_root)
        if norm_frame_bytes is None and hasattr(session, "prune_stale_files"):
            session.prune_stale_files(("frames",), set(), suffix="_normal.png")
        session.write_atomic_bytes((), f"{spec.name}.json", sheet_meta_bytes)
        session.write_atomic_bytes((), f"{spec.name}.gif", gif_buf.getvalue())
        session.write_atomic_bytes((), f"{spec.name}_contact.png", contact_buf.getvalue())
        if diff_bytes is not None:
            session.write_atomic_bytes((), f"{spec.name}_diff.png", diff_bytes)
        if ase_flat_bytes is not None:
            session.write_atomic_bytes((), f"{spec.name}.aseprite", ase_flat_bytes)
        if trace_enabled and op_table is not None:
            trace_info = save_trace_bundle(out, spec, frames, op_table, motion_ctx=motion_ctx, session=session)
            if len(frames) >= 2:
                mc_diff_path = out / f"{spec.name}_mcdiff.png"
                mc_buf = io.BytesIO()
                write_mc_diff_sheet(frames, mc_buf, sc)
                session.write_atomic_bytes((), f"{spec.name}_mcdiff.png", mc_buf.getvalue())
        if spec.anatomy_spec is not None and not only_keys:
            from .animlint import lint_animation

            cached_lint_report = lint_animation(spec, frames)
            crops = write_failure_crops_in_session(session, frames, list(cached_lint_report["findings"]), out)
        _write_anim_export_scale_sidecars_in_session(
            session,
            spec,
            frames,
            sheet_buf.getvalue(),
            exp_scale,
            normal_frame_bytes=norm_frame_bytes,
            normal_sheet_bytes=norm_sheet_bytes,
        )
    summary = {
        "name": spec.name,
        "frames": len(frames),
        "gif_frames": gif_frames,
        "export_scale": exp_scale,
        "normal_maps": eff_normal_maps,
        "normal_y_convention": eff_norm_conv if eff_normal_maps else None,
        "split_vfx": False,
        "combat_events": bool(combat_events),
        "out_dir": str(out),
        "hidden_out_dir": None,
        "replay_findings": replay_findings,
        "op_table": op_table.to_dict() if op_table is not None else None,
        "files": {
            "sheet": str(sheet_png),
            "normal_sheet": str(norm_sheet_path) if norm_sheet_path else None,
            "split_vfx_back": None,
            "split_body": None,
            "split_vfx_front": None,
            "body_normal_sheet": None,
            "combat_events": str(combat_events_path) if combat_events_path else None,
            "json": str(out / f"{spec.name}.json"),
            "gif": str(out / f"{spec.name}.gif"),
            "contact": str(out / f"{spec.name}_contact.png"),
            "diff": str(diff_path) if len(frames) >= 2 else None,
            "mc_diff": str(mc_diff_path) if mc_diff_path else None,
            "trace_ops": trace_info["op_table"] if trace_info else None,
            "trace_frames": trace_info["frames"] if trace_info else None,
            "frames_dir": str(out / "frames"),
            "manifest": None,
            "layers_dir": None,
            "aseprite": str(ase_flat_path) if ase_flat_path else None,
            "anatomy_crops": [str(c) for c in crops],
            "export_scale_dir": str(out / f"export_{exp_scale}x") if exp_scale > 1 else None,
        },
    }
    return summary, spec, frames, cached_lint_report


def build(
    spec_path: str,
    out_dir: Optional[str] = None,
    scale: Optional[int] = None,
    columns: Optional[int] = None,
    only_keys: bool = False,
    workspace_root: Optional[str] = None,
    require_lock: bool = False,
    hide_layers: Optional[Sequence[str]] = None,
    trace_enabled: bool = False,
    aseprite: bool = False,
    export_scale: int = 1,
    normal_maps: Optional[bool] = None,
    normal_y_convention: Optional[str] = None,
    split_vfx: bool = False,
    combat_events: bool = False,
) -> dict:
    """Resolve frames and write all outputs. Returns a summary with paths.

    With only_keys=True, builds the rough "sketch" pass (key poses only) into a ``keys/`` subfolder.
    """
    summary, _spec, _frames, _rep = build_with_resolved(
        spec_path,
        out_dir=out_dir,
        scale=scale,
        columns=columns,
        only_keys=only_keys,
        workspace_root=workspace_root,
        require_lock=require_lock,
        hide_layers=hide_layers,
        trace_enabled=trace_enabled,
        aseprite=aseprite,
        export_scale=export_scale,
        normal_maps=normal_maps,
        normal_y_convention=normal_y_convention,
        split_vfx=split_vfx,
        combat_events=combat_events,
    )
    return summary
