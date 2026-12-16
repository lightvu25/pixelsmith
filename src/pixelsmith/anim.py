"""Animation specs: resolve frames from a master via patches, then export.

A spec is a small JSON file (see ``pixelsmith anim new``). Every frame is built
from a base frame plus a patch, so the character, palette and proportions stay
identical across frames and only the intended pixels change.
"""
from __future__ import annotations

import io
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import __version__
from .anatomy import (
    AnatomyError,
    AnatomySpec,
    LockError,
    PatchError,
    SpecError,
    apply_m1_patch,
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
from .grid import Grid, GridError, load_grid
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
    layer_z_override: Optional[Dict[str, int]] = None
    role: Optional[str] = None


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
    mold: Optional[str] = None
    workspace_root: Optional[Path] = None
    anatomy_spec: Optional[AnatomySpec] = None
    layers_spec: Optional[object] = None
    sprite_root: Optional[Path] = None
    motion_plan_spec: Optional[dict] = None
    mold_spec: Optional[Dict[str, Any]] = None
    normal_maps: bool = False
    normal_y_convention: str = "opengl"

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
    mold_blueprint: Optional[Any] = None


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
    had_layers_decl = raw.get("layers") is not None
    anat_rel = None if ignore_anatomy else raw.get("anatomy")
    layers_rel = None if ignore_anatomy else raw.get("layers")
    mold_rel = None if ignore_anatomy else raw.get("mold")
    if layers_rel is not None and anat_rel is None:
        raise SpecError("layers-requires-anatomy: 'layers' requires 'anatomy' in spec.json", code="layers-requires-anatomy")
    if mold_rel is not None and layers_rel is None:
        raise SpecError("mold-requires-layers: 'mold' requires M2 'layers' in spec.json", code="mold-requires-layers")
    if mold_rel is not None and (not isinstance(mold_rel, str) or not mold_rel.strip()):
        raise SpecError(f"{p}: 'mold' must be a non-empty string path", code="invalid-field-type")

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
        raw_lzo = f.get("layer_z_override")
        parsed_lzo: Optional[Dict[str, int]] = None
        if raw_lzo is not None:
            if not isinstance(raw_lzo, dict):
                raise SpecError(
                    f"{p}: frame {fid!r} 'layer_z_override' must be an object mapping layer_id -> int",
                    code="invalid-spec-field",
                )
            parsed_lzo = {}
            for lzo_k, lzo_v in raw_lzo.items():
                if not isinstance(lzo_k, str) or not lzo_k:
                    raise SpecError(
                        f"{p}: frame {fid!r} 'layer_z_override' keys must be non-empty layer id strings",
                        code="invalid-spec-field",
                    )
                if not is_int_strict(lzo_v):
                    raise SpecError(
                        f"{p}: frame {fid!r} layer_z_override[{lzo_k!r}] must be an integer (got {lzo_v!r})",
                        code="invalid-spec-field",
                    )
                parsed_lzo[lzo_k] = int(lzo_v)
        raw_role = f.get("role")
        parsed_role: Optional[str] = None
        if raw_role is not None:
            from .mold import FRAME_ROLES

            if not isinstance(raw_role, str) or raw_role not in FRAME_ROLES:
                raise SpecError(
                    f"{p}: frame {fid!r} role must be one of {', '.join(FRAME_ROLES)} (got {raw_role!r})",
                    code="invalid-spec-field",
                )
            parsed_role = raw_role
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
                layer_z_override=parsed_lzo,
                role=parsed_role,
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
        mold=mold_rel,
        normal_maps=raw_norm_maps,
        normal_y_convention=norm_conv_val,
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
            for ref_val in (fs.grid, fs.patch, fs.override_patch, fs.parts):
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
            for fs in frames:
                if fs.layer_z_override is not None:
                    for lid in fs.layer_z_override:
                        if lid not in layers_spec.layers_by_id:
                            raise SpecError(
                                f"{p}: frame {fs.id!r} layer_z_override references unknown layer {lid!r}",
                                code="invalid-spec-field",
                            )
            spec.layers_spec = layers_spec
        if spec.mold is not None:
            from .mold import MoldError, load_mold_spec

            mold_p = resolve_contained_file(
                res_dir_early, spec.mold, sprite_root, w_root, max_leading_up=2, err_cls=SpecError
            )
            spec.mold_spec = load_mold_spec(
                mold_p,
                spec=spec,
                anatomy_spec=anat_spec,
                layers_spec=spec.layers_spec,
            )
            f0_id = frames[0].id
            for k_f, fs in enumerate(frames):
                if k_f >= 1 and fs.base not in ("master", f0_id):
                    raise MoldError(
                        f"frame {fs.id!r}: Mode M requires base 'master' or {f0_id!r} (got {fs.base!r})",
                        code="invalid-spec-field",
                    )
        spec.workspace_root = w_root
        spec.anatomy_spec = anat_spec
        spec.sprite_root = sprite_root
        if spec.choreography is not None:
            resolve_contained_file(res_dir_early, spec.choreography, sprite_root, w_root, max_leading_up=2, err_cls=SpecError)
        if spec.motion_plan is not None:
            from .motion_plan import load_motion_plan

            mp_p = resolve_contained_file(res_dir_early, spec.motion_plan, sprite_root, w_root, max_leading_up=2, err_cls=SpecError)
            vp_obj: Optional[dict] = None
            vp_cand = sprite_root / "visual_plan.json"
            if not is_symlink_or_junction(vp_cand) and vp_cand.is_file():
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
    elif spec.choreography is not None or spec.motion_plan is not None or any(fs.override_patch is not None for fs in frames):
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
        master_p_flat = _resolve_flat_master(res_dir_flat, spec.master, w_root, standalone_flat)
        flat_root = master_p_flat.parent.resolve(strict=True)
        bound_root = flat_root if (not standalone_flat and res_dir_flat.is_relative_to(flat_root)) else res_dir_flat
        max_up = 0 if standalone_flat else 2
        if spec.choreography is not None:
            resolve_contained_file(res_dir_flat, spec.choreography, bound_root, w_root, max_leading_up=max_up, err_cls=SpecError)
        for fs in frames:
            if fs.override_patch is not None:
                resolve_contained_file(res_dir_flat, fs.override_patch, bound_root, w_root, max_leading_up=max_up, err_cls=SpecError)
        if spec.motion_plan is not None:
            mp_p = resolve_contained_file(res_dir_flat, spec.motion_plan, bound_root, w_root, max_leading_up=max_up, err_cls=SpecError)
            vp_obj = None
            vp_cand = flat_root / "visual_plan.json"
            if not is_symlink_or_junction(vp_cand) and vp_cand.is_file():
                try:
                    vp_obj = json.loads(vp_cand.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    vp_obj = None
            spec.motion_plan_spec = load_motion_plan(mp_p, spec=spec, visual_plan=vp_obj, strict_rigid_veto=True)
    if spec.layers_spec is None and not (ignore_anatomy and had_layers_decl):
        for fs in frames:
            if fs.layer_z_override is not None:
                raise SpecError(
                    f"{p}: frame {fs.id!r} 'layer_z_override' requires M2 multi-layer mode ('layers' in spec.json)",
                    code="invalid-spec-field",
                )
    return spec


def _make_op_table(spec: AnimSpec) -> BuildOpTable:
    base_dag = {fs.id: fs.base for fs in spec.frames}
    return BuildOpTable(spec.name, base_dag=base_dag)


def resolve_frames_with_trace(spec: AnimSpec) -> Tuple[List[ResolvedFrame], BuildOpTable]:
    op_table = _make_op_table(spec)
    frames = resolve_frames(spec, trace_enabled=True, op_table=op_table)
    return frames, op_table


def spec_uses_layered_pipeline(spec: AnimSpec) -> bool:
    """Return True when `spec` activates Mold, MotionPlan, or Pass-3 `override_patch` evaluation."""
    return (
        (getattr(spec, "mold_spec", None) is not None)
        or (getattr(spec, "motion_plan_spec", None) is not None)
        or any(getattr(fs, "override_patch", None) is not None for fs in spec.frames)
    )


def resolve_frames_with_motion_context(
    spec: AnimSpec,
    *,
    trace_enabled: bool = False,
    op_table: Optional[BuildOpTable] = None,
    visual_plan: Optional[dict] = None,
) -> Tuple[List[ResolvedFrame], Optional[object]]:
    """Resolve frames and also return `MotionEvalContext` when motion ops are active."""
    has_motion = spec_uses_layered_pipeline(spec)
    if not has_motion:
        return resolve_frames(spec, trace_enabled=trace_enabled, op_table=op_table), None
    if trace_enabled and op_table is None:
        op_table = _make_op_table(spec)
    from .motion_ops import evaluate_motion_pipeline

    if visual_plan is None and spec.sprite_root is not None:
        vp_cand = spec.sprite_root / "visual_plan.json"
        if not is_symlink_or_junction(vp_cand) and vp_cand.is_file():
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
    if spec_uses_layered_pipeline(spec):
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
    by_id: Dict[str, Grid] = {"master": master}
    lin_by_id: Dict[str, Optional[PixelLineageLayer]] = {
        "master": PixelLineageLayer.init_master(master.data) if (trace_enabled and op_table is not None) else None
    }
    out: List[ResolvedFrame] = []
    for fs in spec.frames:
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
    anat = spec.anatomy_spec
    assert anat is not None
    master = anat.master_grid
    trace_on = op_table is not None
    st0 = init_m1_frame0(anat, trace_enabled=trace_on)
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
    lspec = spec.layers_spec
    assert lspec is not None
    anat = lspec.anatomy_spec
    st0 = init_m2_frame0(lspec, op_table=op_table)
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
            base_st = st0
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
        if fs.layer_z_override is not None:
            st.layer_z_override = dict(fs.layer_z_override) or None
            st.recompute_composite(lspec)
            if st.layer_lineage is not None:
                from .provenance import compute_m2_composite_lineage

                st.lineage = compute_m2_composite_lineage(
                    st.layer_lineage,
                    st.stack,
                    lspec,
                    f0_stack=(None if idx_f == 0 else st0.stack),
                    base_stack=(None if idx_f == 0 else base_st.stack),
                    z_override=st.layer_z_override,
                    ref_z_override=(None if idx_f == 0 else st0.layer_z_override),
                )
            changed = int((st.grid.data != base_st.grid.data).sum())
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
                    mold_blueprint=getattr(f, "mold_blueprint", None),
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


def _resolve_frame_normal_bytes(
    spec: AnimSpec,
    frames: List[ResolvedFrame],
    *,
    columns: Optional[int],
    y_convention: str,
) -> Tuple[List[bytes], bytes]:
    """Generate per-frame normal PNG bytes (hitting rig25d SHA-256 analytic cache when valid) and packed sheet PNG bytes."""
    import hashlib
    from .anatomy import is_symlink_or_junction
    from .normal_map import (
        encode_normal_rgba,
        normalize_y_convention,
        pack_normal_sheet,
        resolve_frame_normal_masks,
        synthesize_normal_map_2d,
        verify_normal_map_parity,
    )

    conv = normalize_y_convention(y_convention)
    spec_dir_res = spec.dir.resolve(strict=False)
    cache_frames: Dict[str, Any] = {}
    cache_path = spec.dir / "normals" / "normal_cache.json"
    if cache_path.is_file() and not is_symlink_or_junction(cache_path) and not is_symlink_or_junction(cache_path.parent):
        try:
            cache_obj = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                isinstance(cache_obj, dict)
                and cache_obj.get("schema") == "pixelsmith-normal-cache/1"
                and str(cache_obj.get("y_convention", "")).lower() == conv
                and isinstance(cache_obj.get("frames"), dict)
            ):
                cache_frames = cache_obj["frames"]
        except (OSError, json.JSONDecodeError):
            cache_frames = {}

    frame_norm_bytes: List[bytes] = []
    frame_norm_arrays: List[np.ndarray] = []
    for rf in frames:
        fid = rf.spec.id
        data = rf.grid.data
        frame_sha = hashlib.sha256(np.ascontiguousarray(data, dtype=np.int16).tobytes()).hexdigest()

        used_cache = False
        c_entry = cache_frames.get(fid)
        if (
            isinstance(c_entry, dict)
            and c_entry.get("sha256") == frame_sha
            and isinstance(c_entry.get("normal_png"), str)
        ):
            try:
                cand_p = resolve_contained_file(
                    spec.dir,
                    c_entry["normal_png"],
                    spec_dir_res,
                    spec_dir_res,
                    max_leading_up=0,
                    err_cls=SpecError,
                )
            except SpecError:
                cand_p = None
            if cand_p is not None and cand_p.is_file():
                try:
                    raw_nb = cand_p.read_bytes()
                    with Image.open(io.BytesIO(raw_nb)) as nim:
                        n_rgba = np.array(nim.convert("RGBA"), dtype=np.uint8)
                    d_rgba = np.array(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
                    par_findings = verify_normal_map_parity(d_rgba, n_rgba, label=f"{fid}_normal")
                    if not par_findings:
                        frame_norm_bytes.append(raw_nb)
                        frame_norm_arrays.append(n_rgba)
                        used_cache = True
                except Exception:
                    used_cache = False

        if not used_cache:
            part_g, vfx_m = resolve_frame_normal_masks(spec, rf)
            bp_obj = getattr(rf, "mold_blueprint", None)
            bp_norms = getattr(bp_obj, "analytic_normals", None) if bp_obj is not None else None
            if bp_norms is not None:
                op = rf.grid.data >= 0
                vm = (np.asarray(vfx_m, dtype=bool) & op) if vfx_m is not None else np.zeros(op.shape, dtype=bool)
                bp_arr = np.asarray(bp_norms, dtype=np.float32)
                bp_valid = (np.linalg.norm(bp_arr, axis=-1) > 0.1) & op & (~vm)
                need_fb = op & (~vm) & (~bp_valid)
                final_normals = np.zeros((op.shape[0], op.shape[1], 3), dtype=np.float32)
                final_normals[..., 2] = 1.0
                if bp_valid.any():
                    final_normals[bp_valid] = bp_arr[bp_valid]
                if need_fb.any():
                    fb_rgba = synthesize_normal_map_2d(
                        rf.grid, part_grid=part_g, vfx_mask=vfx_m, y_convention="opengl"
                    )
                    fb_xyz = (fb_rgba[..., :3].astype(np.float32) / 255.0) * 2.0 - 1.0
                    final_normals[need_fb] = fb_xyz[need_fb]
                if vm.any():
                    final_normals[vm] = (0.0, 0.0, 1.0)
                n_rgba = encode_normal_rgba(final_normals, op, y_convention=conv)
            else:
                n_rgba = synthesize_normal_map_2d(
                    rf.grid,
                    part_grid=part_g,
                    vfx_mask=vfx_m,
                    y_convention=conv,
                )
            frame_norm_bytes.append(png_bytes(Image.fromarray(n_rgba, mode="RGBA")))
            frame_norm_arrays.append(n_rgba)

    cols = columns or len(frames)
    sheet_png_bytes, _sheet_dims = pack_normal_sheet(frame_norm_arrays, columns=cols)
    return frame_norm_bytes, sheet_png_bytes


def sheet_json(
    spec: AnimSpec,
    frames: List[ResolvedFrame],
    sheet_name: str,
    size: Tuple[int, int, int],
    *,
    normal_maps: bool = False,
    normal_y_convention: str = "opengl",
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
    session.write_atomic_bytes((sub,), f"{spec.name}.png", scale_png_bytes_nearest(sheet_png_bytes, export_scale))
    if normal_sheet_bytes is not None:
        session.write_atomic_bytes(
            (sub,), f"{spec.name}_normal.png", scale_png_bytes_nearest(normal_sheet_bytes, export_scale)
        )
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
) -> Tuple[dict, AnimSpec, List[ResolvedFrame], Optional[dict]]:
    """Resolve frames once, write all outputs, and return (summary, spec, built_frames, cached_lint_report).

    Note: when `only_keys=True`, all frames in `spec` are resolved before `keys_only(frames)`
    filters to key frames (post-resolution filter, not partial-DAG resolution).
    """
    exp_scale = validate_export_scale(export_scale)
    if require_lock:
        verify_anatomy_lock(spec_path, workspace_root=workspace_root)
    spec = load_spec(spec_path, workspace_root=workspace_root)
    eff_normal_maps = spec.normal_maps if normal_maps is None else bool(normal_maps)
    from .normal_map import normalize_y_convention
    eff_norm_conv = normalize_y_convention(
        spec.normal_y_convention if normal_y_convention is None else normal_y_convention
    )
    op_table: Optional[BuildOpTable] = None
    motion_ctx: Optional[object] = None
    need_trace = bool(trace_enabled or eff_normal_maps)
    if spec_uses_layered_pipeline(spec):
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

    if spec.layers_spec is not None:
        if hide_layers and only_keys:
            raise SpecError("--hide-layer cannot be combined with --keys-only", code="invalid-spec-field")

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
            )
            session.verify_isolated_export()

        summary = {
            "name": spec.name,
            "frames": len(frames),
            "gif_frames": gif_frames,
            "export_scale": exp_scale,
            "normal_maps": eff_normal_maps,
            "normal_y_convention": eff_norm_conv if eff_normal_maps else None,
            "out_dir": str(out),
            "hidden_out_dir": str(hidden_out_dir) if hidden_out_dir else None,
            "replay_findings": replay_findings,
            "op_table": op_table.to_dict() if op_table is not None else None,
            "files": {
                "sheet": str(sheet_png),
                "normal_sheet": str(norm_sheet_path) if norm_sheet_path else None,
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
        "out_dir": str(out),
        "hidden_out_dir": None,
        "replay_findings": replay_findings,
        "op_table": op_table.to_dict() if op_table is not None else None,
        "files": {
            "sheet": str(sheet_png),
            "normal_sheet": str(norm_sheet_path) if norm_sheet_path else None,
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
    )
    return summary
