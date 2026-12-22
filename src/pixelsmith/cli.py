"""Command line interface: `pixelsmith <command>`."""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from . import __version__
from . import blender_bridge as _blender_bridge
from . import brief as briefmod
from .body_lock import lock_body_layers, unlock_body_layers
from .anatomy import (
    AnatomyError,
    LockError,
    check_anatomy_f0,
    load_anatomy,
    preview_anatomy,
    verify_anatomy_lock,
    write_anatomy_lock,
)
from .anim import (
    SpecError,
    _make_op_table,
    build,
    build_with_resolved,
    keys_only,
    load_spec,
    render_beat_strip,
    resolve_frames,
    resolve_frames_with_motion_context,
    resolve_frames_with_trace,
)
from .motion_ops import bake_motion_to_patches
from .motion_plan import MotionPlanError, load_motion_plan, validate_motion_plan
from .animlint import format_anim_report, lint_animation, lint_png_frames, read_json_durations
from .clean import clean_image
from .choreo import (
    ACTION_CLASSES,
    ChoreoError,
    evaluate_choreo_qa,
    init_choreography,
    load_choreography,
    write_silhouette_strip,
)
from .export_layers import verify_standalone_manifest
from .gate import format_gate_report, run_gate
from .grid import Grid, GridError, load_grid
from .inbetween import draft_inbetweens
from .layers import (
    LayerError,
    check_layers_f0,
    load_layers,
    preview_layers,
    propose_layers,
    verify_isolated_layer_replay,
)
from .lint import format_report, lint_grid
from .palette import PRESETS, extract_palette, load_palette, to_hex
from .patch import PatchError, apply_patch
from .profiles import (
    PROFILE_CHOICES,
    PROFILES,
    WORKFLOWS,
    compute_export_bundle_digest,
    get_profile,
    inspect_spec_for_routing,
    route_task,
)
from .provenance import format_trace_query, query_trace
from .qa import evaluate_anim_qa, evaluate_scene_qa, evaluate_static_qa, format_qa_report
from .qa_evidence import export_qa_evidence
from .output_package import verify_output_package
from .scene import build_scene_package, composite_scene_frames, load_scene_spec, render_scene_layers
from .showcase import build_showcase, verify_showcase_gif
from .aseprite_io import import_aseprite_to_dir
from .game_workflows import check_background, check_tileset, check_ui_sprite, check_vfx
from .ref_intel import (
    RefIntelError,
    analyze_reference,
    convert_ref_analysis,
    pick_visual_references,
)
from .repair import (
    RepairScopeError,
    capture_snapshot,
    load_repair_scope,
    load_snapshot,
    save_snapshot,
    verify_repair_scope,
)
from .review_pack import (
    KEYS_ONLY_EVALUATION_SCOPE,
    AcceptanceError,
    generate_review_pack,
    generate_scene_review_pack,
    verify_acceptance,
    verify_scene_acceptance,
)
from .retime import CURVES, retime
from .normal_map import NORMAL_Y_CONVENTIONS, generate_normal_map_file
from .rig25d import (
    ARCHETYPES,
    Rig25DError,
    _assert_safe_path_components,
    draft_rig25d_animation,
    init_rig25d,
    validate_rig25d,
)
from .spec_compiler import (
    compile_prompt_to_work_order,
    format_work_order_summary,
    resolve_work_order,
)
from .templates import (
    MOTION_LAYER_PROFILES,
    PRODUCTION_MIN_FRAMES,
    STYLE_HELP,
    TEMPLATES,
    init_motion_plan_for_spec,
    list_templates,
    scaffold,
)
from .visual_plan import (
    VisualPlanError,
    format_visual_plan,
    init_visual_plan_from_brief,
    load_visual_plan,
    save_visual_plan,
    verify_master_acceptance,
)

STYLE_FILE = "style.json"


# ------------------------------------------------------------------ helpers
def _parse_size(s: str) -> Tuple[int, int]:
    try:
        w, h = s.lower().split("x")
        size = int(w), int(h)
    except ValueError:
        raise argparse.ArgumentTypeError(f"size must look like 32x32, got {s!r}")
    if size[0] < 1 or size[1] < 1:
        raise argparse.ArgumentTypeError("size must be positive")
    return size


def _parse_region(s: str) -> Tuple[int, int, int, int]:
    try:
        x, y, w, h = (int(v) for v in s.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"region must look like X,Y,W,H, got {s!r}")
    return x, y, w, h


def _parse_point(s: str) -> Tuple[int, int]:
    try:
        x, y = (int(v) for v in s.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"point must look like X,Y, got {s!r}")
    return x, y


def _load_style(path: Optional[str]) -> dict:
    if not path:
        return {}
    p = Path(path)
    if p.is_dir():
        p = p / STYLE_FILE
    if not p.exists():
        raise GridError(f"style file not found: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def _palette_from_style(style: dict):
    pal = style.get("palette")
    if not pal:
        return None
    return load_palette(",".join(pal) if isinstance(pal, list) else str(pal))


def _print(*args) -> None:
    print(*args)


_NON_IGNORABLE_CODES = {"lock-invalidated"}


def _drop_ignored(report: dict, ignore: Optional[List[str]]) -> dict:
    """Remove findings whose code the user chose to ignore (never drops lock-invalidated)."""
    if ignore:
        drop = set(ignore) - _NON_IGNORABLE_CODES
        if drop:
            report["findings"] = [f for f in report["findings"] if f["code"] not in drop]
    return report


# ----------------------------------------------------------------- commands
def cmd_init(a: argparse.Namespace) -> int:
    root = Path(a.dir)
    root.mkdir(parents=True, exist_ok=True)
    style_path = root / STYLE_FILE
    if style_path.exists() and not a.force:
        raise GridError(f"{style_path} already exists (use --force to overwrite)")
    pal = [to_hex(c) for c in load_palette(a.palette)]
    style = {
        "palette": pal,
        "size": list(a.size),
        "ppu": a.ppu,
        "light": a.light,
        "outline": a.outline,
        "notes": "Edit freely. Agents read this before drawing so every sprite in the game matches.",
    }
    style_path.write_text(json.dumps(style, indent=2) + "\n", encoding="utf-8")
    for sub in ("sprites", "anims", "refs"):
        (root / sub).mkdir(exist_ok=True)
    _print(f"wrote {style_path} ({len(pal)} colors, {a.size[0]}x{a.size[1]}, ppu {a.ppu})")
    return 0


def cmd_palette_list(a: argparse.Namespace) -> int:
    for name, cols in PRESETS.items():
        _print(f"{name} ({len(cols)}): {' '.join(cols)}")
    return 0


def cmd_palette_extract(a: argparse.Namespace) -> int:
    img = Image.open(a.image)
    cols = extract_palette(img, a.n)
    for c in cols:
        _print(to_hex(c))
    sys.stderr.write(
        f"# {len(cols)} suggested colors (a heuristic). Review them, then pass the final list to `clean --palette`.\n"
    )
    return 0


def _find_visual_plan_path(
    explicit: Optional[str],
    *search_dirs: Path,
    spec_vp_ref: Optional[str] = None,
    spec_dir: Optional[Path] = None,
) -> Optional[Path]:
    if explicit:
        return Path(explicit)
    if spec_vp_ref and spec_dir is not None:
        return (spec_dir / spec_vp_ref).resolve()
    for d in search_dirs:
        cand = d / "visual_plan.json"
        if cand.is_file():
            return cand
    return None


def _resolve_anim_profile(a: argparse.Namespace):
    """Single unified execution-profile resolver shared by `anim build` and `anim lint`."""
    prof_arg = getattr(a, "profile", None)
    if not prof_arg:
        return None, None
    sig = inspect_spec_for_routing(a.spec)
    spec_dir = Path(a.spec).resolve().parent
    master_ref = sig.get("master")
    master_dir = (spec_dir / master_ref).resolve().parent if master_ref else spec_dir
    vp_path = _find_visual_plan_path(
        getattr(a, "visual_plan", None),
        spec_dir,
        master_dir,
        spec_vp_ref=sig.get("visual_plan"),
        spec_dir=spec_dir,
    )
    vp_obj = (
        load_visual_plan(str(vp_path), workspace_root=getattr(a, "workspace_root", None))
        if vp_path and vp_path.is_file()
        else None
    )
    canvas = None
    if master_ref:
        mp = (spec_dir / master_ref).resolve()
        if mp.is_file():
            try:
                mg = load_grid(str(mp))
                canvas = (mg.width, mg.height)
            except GridError:
                canvas = None
    decision = route_task(
        canvas=canvas,
        has_animation_spec=True,
        has_anatomy=bool(sig.get("has_anatomy")),
        has_layers=bool(sig.get("has_layers")),
        has_choreography=bool(sig.get("has_choreography")),
        has_repair_scope=bool(getattr(a, "repair_scope", None)),
        visual_plan=vp_obj,
        explicit_profile=prof_arg,
    )
    if decision.config.require_visual_plan and vp_obj is None:
        raise VisualPlanError(
            "missing-visual-plan: advanced profile requires visual_plan.json "
            "(pass --visual-plan or create one with `pixelsmith plan init`)",
            code="missing-visual-plan",
        )
    return decision, vp_path


def _check_master_gate_for_anim(
    spec,
    vp_path: Optional[Path],
    *,
    require_gate: bool,
    export_profile: bool,
) -> Optional[dict]:
    if not (require_gate or export_profile):
        return None
    master_path = (spec.dir / spec.master).resolve()
    if not master_path.is_file():
        return None
    gate = verify_master_acceptance(
        master_path,
        visual_plan_path=vp_path if (vp_path and vp_path.is_file()) else None,
    )
    if gate["state"] == "FAIL":
        raise VisualPlanError(f"{gate['code']}: {gate['message']}", code=gate["code"])
    if gate["state"] == "INDETERMINATE" and require_gate:
        raise VisualPlanError(f"{gate['code']}: {gate['message']}", code=gate["code"])
    return gate


def cmd_clean(a: argparse.Namespace) -> int:
    if getattr(a, "profile", None):
        prof = get_profile(a.profile)
        _print(f"profile: {prof.name} (workflow: reference_assisted)")
    style = _load_style(a.style)
    brief = briefmod.apply_style(briefmod.load_brief(a.brief), style) if a.brief else None
    palette = load_palette(a.palette) if a.palette else _palette_from_style(style)
    size = a.size
    colors = a.colors if a.colors is not None else 16
    remove_bg = bool(a.remove_bg) if a.remove_bg is not None else False
    image_path = a.image
    if brief:
        eff = briefmod.effective(brief)
        gen = eff["general"]
        if image_path is None and eff["init_image"].get("use") and eff["init_image"].get("path"):
            cand = Path(str(eff["init_image"]["path"]))
            if not cand.is_absolute():
                rel = Path(a.brief).resolve().parent / cand
                if rel.exists():
                    cand = rel
            image_path = str(cand)
        if a.colors is None and gen.get("advanced", {}).get("colors"):
            colors = int(gen["advanced"]["colors"])
        if palette is None and gen.get("palette") and not str(gen["palette"]).lower().startswith("extract:"):
            palette = load_palette(str(gen["palette"]))
        if palette is None and str(gen.get("palette") or "").lower().startswith("extract:"):
            if a.colors is None:
                colors = int(str(gen["palette"]).split(":", 1)[1])
        if size is None and a.scale is None and gen.get("size"):
            size = tuple(gen["size"])  # type: ignore[assignment]
        if a.remove_bg is None:
            remove_bg = bool(gen.get("remove_background"))
    if not image_path:
        raise GridError("missing input image: pass IMAGE or set init=PATH in brief.json")
    if not Path(image_path).exists():
        raise FileNotFoundError(f"image not found: {image_path}")
    if size is None and a.scale is None and style.get("size") and a.use_style_size:
        size = tuple(style["size"])  # type: ignore[assignment]
    with Image.open(image_path) as raw_img:
        img = raw_img.copy()
    grid, report = clean_image(
        img,
        palette=palette,
        colors=colors,
        size=size,
        scale=a.scale,
        despeckle=a.despeckle,
        remove_bg=remove_bg,
        bg_tolerance=a.bg_tol,
        core=a.core,
    )
    grid.save(a.output)
    if a.preview:
        grid.to_image(a.preview_scale).save(a.preview)
    parts = [f"{report['source_size'][0]}x{report['source_size'][1]} -> {report['output_size'][0]}x{report['output_size'][1]}"]
    parts.append(f"{report['method']}")
    parts.append(f"{len(grid.palette)} colors")
    if "background" in report:
        parts.append(f"background {report['background']}")
    if "orphans_removed" in report:
        parts.append(f"{report['orphans_removed']} orphan px removed")
    _print("cleaned: " + ", ".join(parts) + f" -> {a.output}")
    return 0


def cmd_to_grid(a: argparse.Namespace) -> int:
    pal = load_palette(a.palette) if a.palette else None
    g = Grid.from_image(Image.open(a.image), pal)
    g.save(a.output)
    _print(f"{g.width}x{g.height}, {len(g.palette)} colors -> {a.output}")
    return 0


def cmd_from_grid(a: argparse.Namespace) -> int:
    g = load_grid(a.grid)
    g.save(a.output, scale=a.scale)
    _print(f"{g.width}x{g.height} x{a.scale} -> {a.output}")
    return 0


def cmd_show(a: argparse.Namespace) -> int:
    g = load_grid(a.grid)
    x, y, w, h = a.region if a.region else (0, 0, g.width, g.height)
    _print(f"{g.width}x{g.height}  palette: " + "  ".join(f"{ch}={to_hex(c)}" for ch, c in zip(
        "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ", g.palette)) + "  .=transparent")
    _print(g.region_text(x, y, w, h))
    return 0


def cmd_lint(a: argparse.Namespace) -> int:
    g = load_grid(a.grid)
    prof_arg = getattr(a, "profile", None)
    vp_path = _find_visual_plan_path(getattr(a, "visual_plan", None), Path(a.grid).resolve().parent)
    vp_obj = None
    if vp_path and vp_path.is_file():
        vp_obj = load_visual_plan(str(vp_path), palette=g.palette)
    decision = None
    if prof_arg:
        decision = route_task(
            canvas=(g.width, g.height),
            visual_plan=vp_obj,
            explicit_profile=prof_arg,
        )
        if decision.config.require_visual_plan and vp_obj is None:
            raise VisualPlanError(
                "missing-visual-plan: advanced profile requires visual_plan.json",
                code="missing-visual-plan",
            )
    rep = _drop_ignored(lint_grid(g), a.ignore)
    if decision is not None:
        rep["profile"] = decision.effective_profile
        rep["escalations"] = list(decision.escalations)
        rep["skipped_operations"] = list(decision.config.skipped_operations)
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        if decision is not None:
            esc = f" (escalated: {'; '.join(decision.escalations)})" if decision.escalations else ""
            _print(f"profile: {decision.effective_profile}{esc}")
        _print(format_report(rep, Path(a.grid).name))
    warns = [f for f in rep["findings"] if f["level"] == "warn"]
    return 1 if (a.strict and warns) else 0


def cmd_diff(a: argparse.Namespace) -> int:
    ga, gb = load_grid(a.a), load_grid(a.b)
    if ga.data.shape != gb.data.shape:
        raise GridError(f"size mismatch: {ga.width}x{ga.height} vs {gb.width}x{gb.height}")
    changed = ga.data != gb.data
    n = int(changed.sum())
    added = int((changed & (ga.data < 0)).sum())
    removed = int((changed & (gb.data < 0)).sum())
    recolored = n - added - removed
    if n == 0:
        _print("identical")
    else:
        ys, xs = np.nonzero(changed)
        _print(
            f"{n} px changed (added {added}, removed {removed}, recolored {recolored}); "
            f"bbox x{xs.min()}-{xs.max()}, y{ys.min()}-{ys.max()}"
        )
    if a.output:
        base = np.asarray(gb.to_image(1)).astype(np.float64)
        faded = base.copy()
        bg = np.array([236, 236, 242, 255], dtype=np.float64)
        op = base[..., 3] > 0
        faded[op] = faded[op] * 0.45 + bg * 0.55
        faded[~op] = bg
        faded[changed & (gb.data >= 0)] = (255, 0, 255, 255)
        faded[changed & (gb.data < 0)] = (0, 200, 255, 255)
        Image.fromarray(faded.astype(np.uint8), "RGBA").resize(
            (gb.width * a.scale, gb.height * a.scale), Image.Resampling.NEAREST
        ).convert("RGB").save(a.output)
        _print(f"diff image -> {a.output}")
    return 0


def cmd_patch(a: argparse.Namespace) -> int:
    g = load_grid(a.grid)
    res = apply_patch(g, Path(a.patch).read_text(encoding="utf-8"))
    res.grid.save(a.output)
    _print(f"{res.commands} command(s), {res.changed_pixels} px changed -> {a.output}")
    return 0


def cmd_anim_new(a: argparse.Namespace) -> int:
    st = _load_style(a.style_file) if a.style_file else None
    raw_b = briefmod.load_brief(a.brief) if a.brief else None
    b = briefmod.effective(briefmod.apply_style(raw_b, st)) if raw_b is not None else None
    anim = b["animation"] if b else {}
    template = a.template or anim.get("type") or "idle"
    style = a.style or anim.get("style") or "smooth"
    playback = a.playback or (anim.get("playback") if b else None)
    frames = a.frames if a.frames is not None else anim.get("frames")
    brief_inb = raw_b["animation"].get("inbetweens") if raw_b else None
    inbetweens = a.inbetweens if a.inbetweens is not None else (brief_inb if style in ("smooth", "snappy") else None)
    ppu = a.ppu or (b["general"].get("ppu") if b else None) or (int(st["ppu"]) if st and st.get("ppu") else None) or 16
    fps = anim.get("fps") if b else None
    anchor = "none" if (b and b["guidance"].get("camera_view") == "top-down") else None
    role = b.get("asset_role") if b else None
    with_contracts = bool(getattr(a, "with_contracts", False))
    brief_nm = bool(b["general"].get("normal_maps")) if b else False
    brief_nc = (b["general"].get("normal_y_convention") or "opengl") if b else "opengl"
    eff_nm = bool(getattr(a, "normal_maps", False) or brief_nm)
    eff_nc = getattr(a, "normal_y_convention", None) or brief_nc
    brief_pm = raw_b.get("pipeline_mode") if raw_b else None
    brief_gp = raw_b.get("ground_policy") if raw_b else None
    brief_gy = raw_b.get("ground_y") if raw_b else None
    eff_pipeline_mode = getattr(a, "pipeline_mode", None) or brief_pm
    eff_ground_policy = getattr(a, "ground_policy", None) or brief_gp
    arg_gy = getattr(a, "ground_y", None)
    eff_ground_y = arg_gy if arg_gy is not None else brief_gy
    spec = scaffold(
        a.name,
        template,
        a.master,
        a.out,
        frames,
        ppu,
        style=style,
        inbetweens=inbetweens,
        playback=playback,
        fps=fps,
        anchor=anchor,
        role=role,
        with_contracts=with_contracts,
        normal_maps=eff_nm,
        normal_y_convention=eff_nc,
        pipeline_mode=eff_pipeline_mode,
        ground_policy=eff_ground_policy,
        ground_y=eff_ground_y,
    )
    keys = sum(1 for f in spec["frames"] if f["kind"] == "key")
    between = len(spec["frames"]) - keys
    fps_note = f" (constant {fps} fps: disabled uniform-timing and no-ease checks)" if fps else ""
    contracts_note = " + choreography/motion_plan" if with_contracts else ""
    _print(
        f"wrote {Path(a.out) / 'spec.json'}: {template}, {style} style, {keys} key frames"
        + (f" + {between} in-betweens" if between else "")
        + f"{contracts_note}{fps_note}. Fill the {len(spec['frames']) - 1} patch stubs (keys first, then in-betweens)."
    )
    return 0


def cmd_anim_templates(a: argparse.Namespace) -> int:
    for name in sorted(TEMPLATES):
        t = TEMPLATES[name]
        prod_min = PRODUCTION_MIN_FRAMES.get(name, 12)
        _print(f"{name} ({len(t['frames'])} keys, {prod_min}+ prod): {t['description']}")
    _print("custom (N frames): blank template; pass --frames N")
    _print("")
    _print("styles (--style):")
    for name, text in STYLE_HELP.items():
        _print(f"  {name}: {text}")
    return 0


def cmd_anim_retime(a: argparse.Namespace) -> int:
    res = retime(a.spec, fps=a.fps, hold_extremes=a.hold_extremes, curve=a.curve, seg_from=a.seg_from,
                 seg_to=a.seg_to, total_ms=a.total_ms, dry_run=a.dry_run)
    _print("before: " + " ".join(str(v) for v in res["before"]) + f"  (total {sum(res['before'])}ms)")
    _print("after:  " + " ".join(str(v) for v in res["after"]) + f"  (total {sum(res['after'])}ms)")
    _print("(dry run, nothing written)" if a.dry_run else f"updated {a.spec}")
    return 0


def cmd_anim_draft(a: argparse.Namespace) -> int:
    rep = draft_inbetweens(
        a.spec,
        curve=a.curve,
        arc_lift_px=a.arc_lift,
        overwrite=bool(a.overwrite),
        workspace_root=getattr(a, "workspace_root", None),
    )
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        _print(
            f"drafted {rep['drafted_count']} in-between(s) "
            f"(skipped_nonempty={rep['skipped_nonempty']}, curve={rep['curve']}, arc_lift_px={rep['arc_lift_px']})"
        )
        for d in rep["diagnostics"]:
            _print(f"{d['level'].upper()} [{d['code']}] {d['message']}")
    return 0


def cmd_anim_lock_body(a: argparse.Namespace) -> int:
    if a.unlock:
        rep = unlock_body_layers(a.spec, workspace_root=a.workspace_root)
        if a.json:
            _print(json.dumps(rep, indent=2))
        else:
            state = "unlocked" if rep["had_body_lock"] else "already unlocked"
            _print(f"body-lock {state}: {rep['spec']}")
        return 0
    rep = lock_body_layers(a.spec, workspace_root=a.workspace_root)
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        added = ",".join(rep["overlay_layers_added"]) if rep["overlay_layers_added"] else "none"
        z_seq = ",".join(f"{it['id']}={it['z']}" for it in rep["layer_z_order"])
        _print(
            f"locked {len(rep['locked_layers'])} layer(s) ({','.join(rep['locked_layers'])}) "
            f"across {rep['frames_locked']} frame(s); added={added}; z=[{z_seq}]"
        )
    return 0


def cmd_anim_beat_strip(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    if spec.motion_plan_spec is not None or any(fs.override_patch is not None for fs in spec.frames):
        frames, _mctx = resolve_frames_with_motion_context(spec, trace_enabled=False)
    else:
        frames = resolve_frames(spec)
    rep = render_beat_strip(
        spec,
        frames,
        a.output,
        scale=int(a.scale),
        max_frames=int(a.max_frames),
        workspace_root=a.workspace_root,
    )
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        gy_s = f"ground_y={rep['ground_y']}" if rep["ground_y"] is not None else "ground_y=none"
        _print(
            f"beat-strip ({len(rep['selected_frames'])} frame(s), x{rep['scale']}, "
            f"{gy_s}, penetration_frames={rep['penetration_frames']}) -> {rep['out_path']}"
        )
    return 0


def cmd_anim_build(a: argparse.Namespace) -> int:
    decision, vp_path = _resolve_anim_profile(a)
    spec_sig = inspect_spec_for_routing(a.spec) if decision is not None else {}
    eff_require_lock = bool(
        a.require_lock or (decision is not None and decision.config.require_lock and spec_sig.get("has_anatomy"))
    )
    eff_trace = bool(
        getattr(a, "trace", False)
        or (decision is not None and decision.config.enable_trace)
        or getattr(a, "repair_scope", None)
    )
    hide_layers = list(a.hide_layers) if getattr(a, "hide_layers", None) else None
    summary, spec, built_frames, cached_rep = build_with_resolved(
        a.spec,
        a.out,
        a.scale,
        a.columns,
        only_keys=a.keys_only,
        workspace_root=a.workspace_root,
        require_lock=eff_require_lock,
        hide_layers=hide_layers,
        trace_enabled=eff_trace,
        aseprite=bool(getattr(a, "aseprite", False)),
        export_scale=int(getattr(a, "export_scale", 1)),
        normal_maps=getattr(a, "normal_maps", None),
        normal_y_convention=getattr(a, "normal_y_convention", None),
        split_vfx=bool(getattr(a, "split_vfx", False)),
        combat_events=bool(getattr(a, "combat_events", False)),
    )
    if decision is not None:
        esc = f" (escalated from {decision.requested_profile}: {'; '.join(decision.escalations)})" if decision.escalations else ""
        _print(f"profile: {decision.effective_profile}{esc}")
    gate = _check_master_gate_for_anim(
        spec,
        vp_path,
        require_gate=bool(getattr(a, "require_master_acceptance", False)),
        export_profile=bool(decision is not None and decision.effective_profile == "export"),
    )
    kind = "key frames (sketch pass)" if a.keys_only else "frames"
    _print(f"built {summary['frames']} {kind} -> {summary['out_dir']}")
    for k in (
        "gif",
        "contact",
        "diff",
        "mc_diff",
        "sheet",
        "normal_sheet",
        "split_vfx_back",
        "split_body",
        "split_vfx_front",
        "body_normal_sheet",
        "combat_events",
        "json",
        "manifest",
        "layers_dir",
        "aseprite",
        "trace_ops",
    ):
        if summary["files"].get(k):
            extra = (
                f" (pingpong preview, {summary['gif_frames']} frames)"
                if k == "gif" and summary.get("gif_frames") and summary["gif_frames"] != summary["frames"]
                else ""
            )
            _print(f"  {k}: {summary['files'][k]}{extra}")
    if summary.get("hidden_out_dir"):
        _print(f"  hidden: {summary['hidden_out_dir']}")
    if summary.get("files", {}).get("export_scale_dir"):
        _print(f"  export_{summary['export_scale']}x: {summary['files']['export_scale_dir']}")
    if decision is not None and decision.config.verify_deterministic_digest:
        digest = compute_export_bundle_digest(summary["out_dir"], summary["files"])
        summary["export_digest"] = digest
        _print(f"  digest: sha256:{digest}")
    if gate is not None and gate["state"] == "INDETERMINATE":
        _print(f"INDETERMINATE [{gate['code']}] {gate['message']}")
    if getattr(a, "repair_scope", None) and getattr(a, "before", None):
        rscope = load_repair_scope(a.repair_scope)
        bsnap = load_snapshot(a.before)
        rrep = verify_repair_scope(
            bsnap, built_frames, spec, rscope, scope_dir=Path(a.repair_scope).resolve().parent
        )
        _print(f"repair_scope: {rrep['state']} (in_scope={rrep['changed_in_scope_px']}px, underpaint_reveals={rrep['valid_underpaint_reveals_px']}px)")
        for rf_f in rrep["findings"]:
            _print(f"FAIL [{rf_f['code']}] {rf_f['message']}")
        if rrep["state"] == "FAIL":
            return 1
    if a.lint:
        if cached_rep is not None and not a.keys_only:
            rep = {
                "name": cached_rep["name"],
                "metrics": dict(cached_rep["metrics"]),
                "findings": [dict(f) for f in cached_rep["findings"]],
            }
        else:
            lint_spec = dataclasses.replace(spec, style="sketch") if a.keys_only else spec
            rep = lint_animation(lint_spec, built_frames)
        if summary.get("replay_findings"):
            rep["findings"].extend(summary["replay_findings"])
        rep = _drop_ignored(rep, a.ignore)
        _print(format_anim_report(rep))
        warns = [f for f in rep["findings"] if f["level"] == "warn"]
        return 1 if (a.strict and warns) else 0
    if summary.get("replay_findings"):
        rwarns = [f for f in summary["replay_findings"] if f["level"] == "warn"]
        for f in rwarns:
            _print(f"WARN [{f['code']}] {f['message']}")
        if a.strict and rwarns:
            return 1
    return 0


def cmd_anim_lint(a: argparse.Namespace) -> int:
    decision, vp_path = _resolve_anim_profile(a)
    spec_sig = inspect_spec_for_routing(a.spec) if decision is not None else {}
    eff_require_lock = bool(
        a.require_lock or (decision is not None and decision.config.require_lock and spec_sig.get("has_anatomy"))
    )
    if eff_require_lock:
        verify_anatomy_lock(a.spec, workspace_root=a.workspace_root)
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    gate = _check_master_gate_for_anim(
        spec,
        vp_path,
        require_gate=bool(getattr(a, "require_master_acceptance", False)),
        export_profile=bool(decision is not None and decision.effective_profile == "export"),
    )
    need_trace = bool(
        getattr(a, "trace", False)
        or getattr(a, "repair_scope", None)
        or (decision is not None and decision.config.enable_trace)
    )
    op_table = None
    if need_trace:
        resolved, op_table = resolve_frames_with_trace(spec)
    else:
        resolved = resolve_frames(spec)
    rep = lint_animation(spec, resolved)
    if getattr(a, "hide_layers", None):
        if spec.layers_spec is None:
            raise SpecError("--hide-layer requires layers.json in spec.json", code="invalid-spec-field")
        _iso, replay_findings = verify_isolated_layer_replay(spec, resolved, a.hide_layers)
        rep["findings"].extend(replay_findings)

    repair_failed = False
    if getattr(a, "repair_scope", None):
        if not getattr(a, "before", None):
            raise SpecError("--repair-scope requires --before <snapshot.npz>", code="invalid-spec-field")
        rscope = load_repair_scope(a.repair_scope)
        bsnap = load_snapshot(a.before)
        rrep = verify_repair_scope(
            bsnap,
            resolved,
            spec,
            rscope,
            op_table=op_table,
            scope_dir=Path(a.repair_scope).resolve().parent,
        )
        rep["repair_scope"] = rrep
        rep["findings"].extend(rrep["findings"])
        repair_failed = rrep["state"] == "FAIL"

    rep = _drop_ignored(rep, a.ignore)
    if decision is not None:
        rep["profile"] = decision.effective_profile
        rep["tier"] = decision.config.tier
        rep["escalations"] = list(decision.escalations)
        rep["skipped_operations"] = list(decision.config.skipped_operations)
    if gate is not None:
        rep["master_acceptance"] = gate
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        if decision is not None:
            esc = f" (escalated from {decision.requested_profile}: {'; '.join(decision.escalations)})" if decision.escalations else ""
            _print(f"profile: {decision.effective_profile}{esc}")
        if gate is not None and gate["state"] == "INDETERMINATE":
            _print(f"INDETERMINATE [{gate['code']}] {gate['message']}")
        if rep.get("repair_scope") is not None:
            rrep = rep["repair_scope"]
            _print(
                f"repair_scope: {rrep['state']} (in_scope={rrep['changed_in_scope_px']}px, "
                f"underpaint_reveals={rrep['valid_underpaint_reveals_px']}px)"
            )
        _print(format_anim_report(rep))
    if repair_failed:
        return 1
    warns = [f for f in rep["findings"] if f["level"] == "warn"]
    return 1 if (a.strict and warns) else 0


def cmd_anatomy_check(a: argparse.Namespace) -> int:
    rep = check_anatomy_f0(a.anatomy, workspace_root=a.workspace_root)
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        w, h = rep["size"]
        _print(f"anatomy {w}x{h}: {rep['parts']} parts, {rep['joints']} joints")
        warns = [f for f in rep["findings"] if f["level"] == "warn"]
        if not warns:
            _print("OK: Frame-0 anatomy checks passed")
        for f in warns:
            _print(f"WARN [{f['code']}] {f['message']}")
    warns = [f for f in rep["findings"] if f["level"] == "warn"]
    return 1 if (a.strict and warns) else 0


def cmd_anatomy_preview(a: argparse.Namespace) -> int:
    meta = preview_anatomy(a.anatomy, a.out, scale=a.scale, workspace_root=a.workspace_root)
    _print(f"preview {meta['size'][0]}x{meta['size'][1]} x{meta['scale']} ({len(meta['parts'])} parts) -> {meta['preview']}")
    return 0


def cmd_anatomy_lock(a: argparse.Namespace) -> int:
    lp = write_anatomy_lock(
        a.anatomy,
        out_lock_path=a.out,
        workspace_root=a.workspace_root,
        layers_path=a.layers,
    )
    _print(f"locked {lp}")
    return 0


def cmd_layers_propose(a: argparse.Namespace) -> int:
    payload = propose_layers(a.anatomy, out_path=a.out, workspace_root=a.workspace_root)
    if a.out:
        _print(f"proposed layers ({len(payload['layers'])} layers, {len(payload['segments'])} segments) -> {a.out}")
    else:
        _print(json.dumps(payload, indent=2))
    return 0


def cmd_layers_check(a: argparse.Namespace) -> int:
    rep = check_layers_f0(a.layers, workspace_root=a.workspace_root)
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        w, h = rep["size"]
        _print(f"layers {w}x{h}: {rep['layers']} layers, {rep['segments']} segments, {rep['contracts']} contracts")
        warns = [f for f in rep["findings"] if f["level"] == "warn"]
        if not warns:
            _print("OK: Frame-0 layers & underpainting checks passed")
        for f in warns:
            _print(f"WARN [{f['code']}] {f['message']}")
    warns = [f for f in rep["findings"] if f["level"] == "warn"]
    return 1 if (a.strict and warns) else 0


def cmd_layers_preview(a: argparse.Namespace) -> int:
    meta = preview_layers(a.layers, out_dir=a.out, scale=a.scale, workspace_root=a.workspace_root)
    _print(
        f"layers preview {meta['size'][0]}x{meta['size'][1]} x{meta['scale']} "
        f"(comp diff={meta['composite_diff_px']}px) -> {meta['panels']['overview_5panel']}"
    )
    return 0


def cmd_layers_check_manifest(a: argparse.Namespace) -> int:
    rep = verify_standalone_manifest(a.manifest, workspace_root=a.workspace_root)
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        w, h = rep["size"]
        _print(
            f"manifest {w}x{h}: {rep['layers']} layers, {rep['frames']} frames "
            f"(rgba diff={rep['rgba_diff_px']}px)"
        )
        _print("OK: manifest and layered RGBA composite checks passed")
    return 0


def cmd_anim_lint_frames(a: argparse.Namespace) -> int:
    paths: List[str] = []
    for item in a.frames:
        p = Path(item)
        if p.is_dir():
            paths.extend(str(x) for x in sorted(p.glob("*.png")))
        else:
            paths.append(str(p))
    durs = None
    if a.timings:
        durs = read_json_durations(a.timings)
        if durs is None:
            raise SpecError(f"could not read frame durations from {a.timings}")
    rep = _drop_ignored(
        lint_png_frames(
            paths,
            loop=a.loop,
            anchor=a.anchor,
            root_motion=a.root_motion,
            duration_ms=a.duration_ms,
            style=a.style,
            durations=durs,
        ),
        a.ignore,
    )
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        _print(format_anim_report(rep))
        _print(f"colors: {rep['metrics']['colors_total']} distinct across {rep['metrics']['frames']} frames")
    warns = [f for f in rep["findings"] if f["level"] == "warn"]
    return 1 if (a.strict and warns) else 0


def _brief_path(a: argparse.Namespace) -> str:
    return a.file or briefmod.BRIEF_FILE


def cmd_brief_init(a: argparse.Namespace) -> int:
    path = Path(_brief_path(a))
    if path.exists() and not a.force:
        raise briefmod.BriefError(f"{path} already exists (use --force to overwrite)")
    brief = briefmod.new_brief()
    briefmod.save_brief(brief, str(path))
    _print(f"wrote {path} with every field unset. Next: `pixelsmith brief ask` (or `brief fill` in a terminal)")
    return 0


def cmd_brief_set(a: argparse.Namespace) -> int:
    path = _brief_path(a)
    brief = briefmod.load_brief(path)
    for pair in a.pairs:
        if "=" not in pair:
            raise briefmod.BriefError(f"expected key=value, got {pair!r}")
        key, value = pair.split("=", 1)
        dotted = briefmod.set_value(brief, key, value)
        _print(f"set {dotted} = {value}")
    briefmod.save_brief(brief, path)
    return 0


def cmd_brief_show(a: argparse.Namespace) -> int:
    brief = briefmod.apply_style(briefmod.load_brief(_brief_path(a)), _load_style(a.style) if a.style else None)
    _print(briefmod.format_effective(brief))
    return 0


def cmd_brief_ask(a: argparse.Namespace) -> int:
    brief = briefmod.apply_style(briefmod.load_brief(_brief_path(a)), _load_style(a.style) if a.style else None)
    _print(
        briefmod.render_ask(
            brief,
            required_only=a.required_only,
            include_defaults=bool(getattr(a, "include_defaults", False)),
        )
    )
    return 0


def cmd_brief_check(a: argparse.Namespace) -> int:
    brief = briefmod.apply_style(briefmod.load_brief(_brief_path(a)), _load_style(a.style) if a.style else None)
    todo = [k for k, req in briefmod.missing(brief) if req]
    if todo:
        _print("missing required: " + ", ".join(briefmod._field_name(k) for k in todo))
        return 1
    _print("brief has everything required")
    return 0


def cmd_brief_prompt(a: argparse.Namespace) -> int:
    brief = briefmod.load_brief(_brief_path(a))
    _print(briefmod.image_prompt(brief, _load_style(a.style) if a.style else None))
    return 0


def cmd_brief_fill(a: argparse.Namespace) -> int:
    path = Path(_brief_path(a))
    brief = briefmod.load_brief(str(path)) if path.exists() else briefmod.new_brief()
    brief = briefmod.fill_interactive(brief)
    briefmod.save_brief(brief, str(path))
    _print(f"\nsaved {path}")
    return 0


def cmd_plan_init(a: argparse.Namespace) -> int:
    out_p = Path(a.output)
    if out_p.exists() and not a.force:
        raise VisualPlanError(f"{out_p} already exists (use --force to overwrite)", code="existing-file")
    plan = init_visual_plan_from_brief(
        brief_path=a.brief,
        style_path=a.style,
        anatomy_ref=a.anatomy,
        layers_ref=a.layers,
        profile=a.profile,
    )
    saved = save_visual_plan(plan, out_p)
    _print(f"wrote {saved} ({plan['schema']}, profile={a.profile})")
    return 0


def cmd_plan_check(a: argparse.Namespace) -> int:
    pal = load_palette(a.palette) if a.palette else None
    plan = load_visual_plan(a.plan, palette=pal, workspace_root=a.workspace_root)
    if a.json:
        from .visual_plan import active_and_skipped_domains
        active, skipped = active_and_skipped_domains(plan)
        _print(json.dumps({
            "schema": plan["schema"],
            "valid": True,
            "active_domains": active,
            "skipped_domains": skipped,
            "materials": sorted(plan["materials"].keys()),
        }, indent=2))
    else:
        _print("OK: " + format_visual_plan(plan).splitlines()[0])
    return 0


def cmd_plan_show(a: argparse.Namespace) -> int:
    plan = load_visual_plan(a.plan, workspace_root=a.workspace_root)
    if a.json:
        _print(json.dumps(plan, indent=2))
    else:
        _print(format_visual_plan(plan))
    return 0


def cmd_plan_route(a: argparse.Namespace) -> int:
    canvas = a.size
    has_ref = bool(a.has_ref)
    has_anim = bool(a.spec)
    has_anat = bool(a.anatomy)
    has_layers = bool(a.layers)
    has_choreo = bool(a.choreography)
    vp_obj = load_visual_plan(a.visual_plan, workspace_root=a.workspace_root) if a.visual_plan else None
    if a.brief:
        b = briefmod.effective(briefmod.load_brief(a.brief))
        if canvas is None and b["general"].get("size"):
            canvas = tuple(b["general"]["size"])
        if b["init_image"].get("use"):
            has_ref = True
        if b["animation"].get("type"):
            has_anim = True
    if a.style and canvas is None:
        st = _load_style(a.style)
        if st.get("size"):
            canvas = tuple(st["size"])
    if a.spec:
        sig = inspect_spec_for_routing(a.spec)
        has_anat = has_anat or bool(sig.get("has_anatomy"))
        has_layers = has_layers or bool(sig.get("has_layers"))
        has_choreo = has_choreo or bool(sig.get("has_choreography"))
    if vp_obj is not None:
        if canvas is None and vp_obj["intent"].get("canvas"):
            canvas = tuple(vp_obj["intent"]["canvas"])
        if vp_obj["planes"]["mode"] in ("layered", "parallax"):
            has_layers = True
        if vp_obj["anatomy"]["mode"] in ("semantic_parts", "rigged"):
            has_anat = True
        if vp_obj["motion"]["mode"] == "animated":
            has_anim = True
    decision = route_task(
        canvas=canvas,
        has_reference_image=has_ref,
        has_animation_spec=has_anim,
        has_anatomy=has_anat,
        has_layers=has_layers,
        has_choreography=has_choreo,
        has_repair_scope=bool(a.repair_scope),
        visual_plan=vp_obj,
        explicit_workflow=a.workflow,
        explicit_profile=a.profile,
        prior_qa_failed=bool(a.prior_qa_failed),
    )
    if a.json:
        _print(json.dumps(decision.to_dict(), indent=2))
    else:
        esc = f" (escalated: {'; '.join(decision.escalations)})" if decision.escalations else ""
        _print(f"workflow={decision.workflow} profile={decision.effective_profile}{esc}")
        _print(f"active_domains ({len(decision.active_domains)}/9): {', '.join(decision.active_domains)}")
        if decision.skipped_domains:
            _print(f"skipped_domains: {', '.join(decision.skipped_domains)}")
        _print(f"stages: {' -> '.join(decision.stages)}")
    return 0


def cmd_plan_verify_master_gate(a: argparse.Namespace) -> int:
    res = verify_master_acceptance(
        a.master,
        acceptance_path=a.acceptance,
        visual_plan_path=a.visual_plan,
    )
    if a.json:
        _print(json.dumps(res, indent=2))
    else:
        _print(f"{res['state']} [{res['code']}] {res['message']}")
    if res["state"] == "FAIL":
        return 1
    if res["state"] == "INDETERMINATE" and a.strict:
        return 1
    return 0


def cmd_trace(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    frames, op_table = resolve_frames_with_trace(spec)
    res = query_trace(
        spec, frames, op_table, a.frame,
        at=a.at, region=a.region, layer=a.layer,
    )
    if a.json:
        _print(json.dumps(res, indent=2))
    else:
        _print(format_trace_query(res))
    return 0


def cmd_repair_snapshot(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    frames = resolve_frames(spec)
    snap = capture_snapshot(spec, frames)
    out_p = save_snapshot(snap, a.output)
    _print(f"snapshot ({len(frames)} frames, {len(snap['layer_order'])} layers) -> {out_p}")
    return 0


def cmd_repair_check(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    frames, op_table = resolve_frames_with_trace(spec)
    scope = load_repair_scope(a.scope)
    before = load_snapshot(a.before)
    rep = verify_repair_scope(
        before, frames, spec, scope,
        op_table=op_table,
        scope_dir=Path(a.scope).resolve().parent,
    )
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        _print(
            f"repair check: {rep['state']} (targets={rep['target_frames']}, "
            f"downstream={rep['downstream_frames']}, in_scope={rep['changed_in_scope_px']}px, "
            f"underpaint_reveals={rep['valid_underpaint_reveals_px']}px)"
        )
        for f in rep["findings"]:
            _print(f"FAIL [{f['code']}] {f['message']}")
    return 0 if rep["state"] == "PASS" else 1


def _validate_evidence_args(a: argparse.Namespace) -> Tuple[Optional[str], int, int]:
    edir = getattr(a, "evidence_dir", None)
    escale = int(getattr(a, "evidence_scale", 6))
    emax = int(getattr(a, "evidence_max_clusters", 0))
    if escale < 1:
        raise SpecError(f"--evidence-scale must be >= 1 (got {escale})", code="invalid-spec-field")
    if emax < 0:
        raise SpecError(f"--evidence-max-clusters must be >= 0 (got {emax})", code="invalid-spec-field")
    return edir, escale, emax


def cmd_qa(a: argparse.Namespace) -> int:
    ev_dir, ev_scale, ev_max = _validate_evidence_args(a)
    ev_store: Optional[dict] = {} if ev_dir else None
    ev_comp_frames: Optional[Sequence[np.ndarray]] = None
    ev_layer_frames = None
    ev_frame_map = None

    target = Path(a.target)
    if target.is_dir():
        if (target / "spec.json").is_file():
            target = target / "spec.json"
        elif (target / "scene.json").is_file():
            target = target / "scene.json"
    is_json = target.suffix.lower() == ".json"
    is_scene = False
    if is_json and target.is_file():
        try:
            raw_probe = json.loads(target.read_text(encoding="utf-8"))
            is_scene = isinstance(raw_probe, dict) and raw_probe.get("schema") == "pixelsmith-scene/1"
        except Exception:
            is_scene = False
    vp_obj = load_visual_plan(a.visual_plan, workspace_root=a.workspace_root) if a.visual_plan else None
    vp_dir = Path(a.visual_plan).resolve().parent if a.visual_plan else None
    if is_scene:
        sc_spec, bdir = load_scene_spec(str(target))
        if vp_obj is None and (bdir / "visual_plan.json").is_file():
            vp_obj = load_visual_plan(str(bdir / "visual_plan.json"), workspace_root=a.workspace_root)
            vp_dir = bdir
        rendered = render_scene_layers(sc_spec, base_dir=bdir)
        comp_frames, lframes = composite_scene_frames(sc_spec, rendered)
        rep = evaluate_scene_qa(
            sc_spec,
            comp_frames,
            layer_frames=lframes,
            layer_meta=rendered["layer_meta"],
            visual_plan=vp_obj,
            detail_telemetry=rendered,
            base_dir=bdir,
            plan_dir=vp_dir,
            ignored_codes=a.ignore or (),
            evidence_store=ev_store,
        )
        ev_comp_frames = comp_frames
        ev_layer_frames = lframes
    elif is_json:
        spec = load_spec(str(target), workspace_root=a.workspace_root)
        if vp_obj is None and spec.sprite_root is not None:
            vp_cand = spec.sprite_root / "visual_plan.json"
            if vp_cand.is_file():
                vp_obj = load_visual_plan(str(vp_cand), workspace_root=a.workspace_root)

        choreo_obj = None
        ch_arg = getattr(a, "choreography", None) or spec.choreography
        if ch_arg:
            ch_p = Path(ch_arg) if getattr(a, "choreography", None) else (spec.dir / ch_arg)
            if ch_p.is_file():
                choreo_obj = load_choreography(
                    str(ch_p),
                    anatomy_spec=spec.anatomy_spec,
                    valid_frame_ids={f.id for f in spec.frames},
                )

        motion_ctx = None
        if spec.motion_plan_spec is not None:
            op_table = _make_op_table(spec)
            frames, motion_ctx = resolve_frames_with_motion_context(
                spec, trace_enabled=True, op_table=op_table, visual_plan=vp_obj
            )
        else:
            frames, op_table = resolve_frames_with_trace(spec)

        rscope = load_repair_scope(a.repair_scope) if a.repair_scope else None
        bsnap = load_snapshot(a.before) if a.before else None
        grips = (
            choreo_obj.get("motion_contract", {}).get("grip_contacts")
            if isinstance(choreo_obj, dict)
            else None
        )
        rep = evaluate_anim_qa(
            spec,
            frames,
            op_table=op_table,
            visual_plan=vp_obj,
            grip_contracts=grips,
            repair_scope=rscope,
            before_snapshot=bsnap,
            scope_dir=Path(a.repair_scope).resolve().parent if a.repair_scope else None,
            acceptance_path=a.acceptance,
            ignored_codes=a.ignore or (),
            motion_ctx=motion_ctx,
            choreo=choreo_obj,
            evidence_store=ev_store,
        )
        if ev_dir:
            ev_comp_frames = [np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8) for rf in frames]
            ev_frame_map = {rf.spec.id: idx for idx, rf in enumerate(frames)}
    else:
        grid = load_grid(str(target))
        anat = load_anatomy(a.anatomy, workspace_root=a.workspace_root) if a.anatomy else None
        lspec = load_layers(a.layers, workspace_root=a.workspace_root, anatomy_spec=anat) if a.layers else None
        rep = evaluate_static_qa(
            grid,
            grid_path=target,
            visual_plan=vp_obj,
            anatomy_spec=anat,
            layers_spec=lspec,
            acceptance_path=a.acceptance,
            ignored_codes=a.ignore or (),
            evidence_store=ev_store,
        )
        if ev_dir:
            ev_comp_frames = [np.asarray(grid.to_image(1).convert("RGBA"), dtype=np.uint8)]
            ev_frame_map = {"master": 0}

    ev_index = None
    if ev_dir and ev_comp_frames is not None:
        ev_index = export_qa_evidence(
            rep,
            out_dir=ev_dir,
            comp_frames=ev_comp_frames,
            layer_frames=ev_layer_frames,
            frame_id_to_index=ev_frame_map,
            evidence_store=ev_store,
            scale=ev_scale,
            max_clusters=ev_max,
        )

    if a.json:
        out_rep = dict(rep)
        if ev_index is not None:
            out_rep["evidence_dir"] = ev_index["out_dir"]
            out_rep["evidence_index"] = ev_index
        _print(json.dumps(out_rep, indent=2))
    else:
        _print(format_qa_report(rep))
        if ev_index is not None:
            _print(
                f"EVIDENCE: {ev_index['out_dir']} ({ev_index['crop_count']} crop(s), "
                f"{ev_index['overview_count']} overview(s), index=evidence_index.json)"
            )
    t1_fail = rep["tier1_invariants"]["state"] == "FAIL"
    t2_fail = rep["tier2_contracts"]["state"] == "FAIL"
    t3_warn = rep["tier3_heuristics"]["state"] == "WARNING"
    if t1_fail or t2_fail:
        return 1
    if a.strict and t3_warn:
        return 1
    return 0


def cmd_choreo_init(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    if spec.anatomy is None:
        raise ChoreoError("choreo init requires 'anatomy' in spec.json", code="invalid-spec-field")
    out_p = Path(a.output) if a.output else (spec.dir / "choreography.json")
    if out_p.exists() and not a.force:
        raise ChoreoError(f"{out_p} already exists (use --force to overwrite)", code="existing-file")
    plan = init_choreography(
        spec=spec,
        anatomy_rel=spec.anatomy,
        action_class=a.action_class,
        layers_rel=spec.layers,
        visual_plan_rel=a.visual_plan,
    )
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    _print(f"wrote {out_p} ({plan['schema']}, action_class={plan['action_class']}, {len(plan['beats'])} beats)")
    return 0


def cmd_choreo_check(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    choreo_p = Path(a.choreography) if a.choreography else (spec.dir / (spec.choreography or "choreography.json"))
    frames = resolve_frames(spec)
    choreo = load_choreography(
        choreo_p,
        anatomy_spec=spec.anatomy_spec,
        valid_frame_ids={rf.spec.id for rf in frames},
    )
    rep = evaluate_choreo_qa(choreo, spec, frames)
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        _print(
            f"choreo ({rep['action_class']}): T2={rep['tier2_state']} T3={rep['tier3_state']} "
            f"min_active_iou={rep['metrics'].get('min_active_iou_vs_f0')} "
            f"body_part={rep['metrics'].get('body_participation')}"
        )
        for f in rep["findings"]:
            _print(f"{f['level'].upper()} [{f['code']}] {f['message']}")
    if rep["tier2_state"] == "FAIL":
        return 1
    if a.strict and rep["tier3_state"] == "WARNING":
        return 1
    return 0


def cmd_choreo_silhouettes(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    frames = resolve_frames(spec)
    choreo = None
    if a.choreography or spec.choreography:
        cp = Path(a.choreography) if a.choreography else (spec.dir / str(spec.choreography))
        if cp.is_file():
            choreo = load_choreography(cp, anatomy_spec=spec.anatomy_spec, valid_frame_ids={rf.spec.id for rf in frames})
    out_p = write_silhouette_strip(frames, a.output, scale=a.scale, choreo=choreo)
    _print(f"silhouettes ({len(frames)} frames, x{a.scale}) -> {out_p}")
    return 0


def cmd_choreo_review_pack(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    all_frames, op_table = resolve_frames_with_trace(spec)
    only_keys = bool(getattr(a, "keys_only", False))
    # Filter viewed frames post-resolution; QA/choreo/hash binding still evaluate against full spec inputs
    view_frames = keys_only(all_frames) if only_keys else all_frames
    choreo_p = None
    choreo = None
    if a.choreography or spec.choreography:
        cand = Path(a.choreography) if a.choreography else (spec.dir / str(spec.choreography))
        if cand.is_file():
            choreo_p = cand
            choreo = load_choreography(cand, anatomy_spec=spec.anatomy_spec, valid_frame_ids={rf.spec.id for rf in all_frames})
    vp = load_visual_plan(a.visual_plan, workspace_root=a.workspace_root) if a.visual_plan else None
    grips = (choreo or {}).get("motion_contract", {}).get("grip_contacts") if choreo else None
    qa_rep = evaluate_anim_qa(spec, all_frames, op_table=op_table, visual_plan=vp, grip_contracts=grips)
    if choreo is not None:
        ch_rep = evaluate_choreo_qa(choreo, spec, all_frames, op_table=op_table)
        seen_ch = {
            (str(f.get("tier") or ""), str(f.get("code") or ""), f.get("frame"), str(f.get("message") or ""))
            for f in qa_rep["findings"]
        }
        new_ch_findings = [
            f
            for f in ch_rep["findings"]
            if (str(f.get("tier") or ""), str(f.get("code") or ""), f.get("frame"), str(f.get("message") or "")) not in seen_ch
        ]
        qa_rep["findings"].extend(new_ch_findings)
        if any(f.get("tier") == "tier2_contracts" for f in new_ch_findings):
            qa_rep["tier2_contracts"]["state"] = "FAIL"
            qa_rep["tier2_contracts"]["count"] += sum(1 for f in new_ch_findings if f["tier"] == "tier2_contracts")
        if any(f.get("tier") == "tier3_heuristics" for f in new_ch_findings) and qa_rep["tier3_heuristics"]["state"] != "FAIL":
            qa_rep["tier3_heuristics"]["state"] = "WARNING"
            qa_rep["tier3_heuristics"]["count"] += sum(1 for f in new_ch_findings if f["tier"] == "tier3_heuristics")
    default_out = (spec.dir / "out" / "review_pack_keys") if only_keys else (spec.dir / "out" / "review_pack")
    out_dir = Path(a.out) if a.out else default_out
    eval_scope = KEYS_ONLY_EVALUATION_SCOPE if only_keys else "exploratory_gate_q_not_formal_c2"
    meta = generate_review_pack(
        spec, view_frames, out_dir,
        qa_report=qa_rep, choreo=choreo, choreo_path=choreo_p,
        op_table=op_table, scale=a.scale, evaluation_scope=eval_scope,
    )
    _print(f"review_pack ({eval_scope}) -> {meta['index_html']}")
    return 0


def cmd_choreo_verify_acceptance(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    choreo_p = Path(a.choreography) if a.choreography else ((spec.dir / spec.choreography) if spec.choreography else None)
    res = verify_acceptance(spec, a.acceptance, choreo_path=choreo_p, expected_scope=getattr(a, "expected_scope", None))
    if a.json:
        _print(json.dumps(res, indent=2))
    else:
        _print(f"{res['state']} [{res['code']}] {res['message']}")
    return 0 if res["state"] == "PASS" else 1


def cmd_ref_analyze(a: argparse.Namespace) -> int:
    style = _load_style(a.style) if a.style else {}
    if a.palette:
        p_cand = Path(a.palette)
        pal = load_grid(str(p_cand)).palette if (p_cand.is_file() and p_cand.suffix.lower() == ".pgrid") else load_palette(a.palette)
    else:
        pal = _palette_from_style(style)
    pal_src = a.palette or (",".join(style["palette"]) if isinstance(style.get("palette"), list) else style.get("palette"))
    size = a.size
    remove_bg = bool(a.remove_bg)
    if a.brief:
        b = briefmod.effective(briefmod.apply_style(briefmod.load_brief(a.brief), style))
        if size is None and b["general"].get("size"):
            size = tuple(b["general"]["size"])
        if pal is None and b["general"].get("palette") and not str(b["general"]["palette"]).lower().startswith("extract:"):
            pal = load_palette(str(b["general"]["palette"]))
            pal_src = str(b["general"]["palette"])
        if not a.remove_bg and b["general"].get("remove_background"):
            remove_bg = True
    rep = analyze_reference(
        a.image,
        a.out,
        palette=pal,
        palette_source=pal_src,
        colors=a.colors,
        size=size,
        scale=a.scale,
        remove_bg=remove_bg,
    )
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        _print(
            f"ref analyze ({rep['ingestion_verdict']}): {rep['ingestion']['source_size']} -> {rep['output_size']} "
            f"| ramps={len(rep['materials'])} parts={len(rep['part_hypotheses'])} "
            f"low_conf_px={rep['low_confidence_pixels']} light={rep['lighting']['value']}({rep['lighting']['band']})"
        )
        _print(f"  preview: {Path(a.out) / rep['artifacts']['preview_4panel']}")
    return 0


def cmd_ref_convert(a: argparse.Namespace) -> int:
    meta = convert_ref_analysis(a.analysis, a.out, subject=a.subject)
    if a.json:
        _print(json.dumps(meta, indent=2))
    else:
        _print(
            f"ref convert -> {a.out} (low_conf_px={meta['low_confidence_pixels']} marked '?' in master.parts, "
            f"todos={meta['todo_count']})"
        )
    return 0


def cmd_ref_pick(a: argparse.Namespace) -> int:
    from .ref_intel import _default_visual_index_path

    idx_p = a.index or _default_visual_index_path()
    if idx_p is None:
        idx_p = Path(__file__).resolve().parents[2] / "skills" / "pixelsmith" / "references" / "visual-index.md"
    res = pick_visual_references(a.task, index_path=str(idx_p), max_results=a.max)
    if a.json:
        _print(json.dumps(res, indent=2))
    else:
        if not res["matches"]:
            _print(f"ref pick ({res['status']}): 0 matches for {a.task!r}")
        for m in res["matches"]:
            _print(f"{m['id']} [{m['category']}] ({m['redistribution']}): {m['image']} — {m['visual_lessons']}")
    return 0


def cmd_import_aseprite(a: argparse.Namespace) -> int:
    meta = import_aseprite_to_dir(a.file, a.out, flatten_groups=bool(a.flatten_groups))
    if a.json:
        _print(json.dumps(meta, indent=2))
    else:
        w, h = meta["size"]
        _print(
            f"import-aseprite {w}x{h} ({meta['color_depth']}bpp, {len(meta['palette'])} colors, "
            f"{meta['frames']} frames, {len(meta['layers'])} layers) -> {a.out}"
        )
    return 0


def _print_domain_qa(rep: dict, *, as_json: bool, strict: bool) -> int:
    if as_json:
        _print(json.dumps(rep, indent=2))
    else:
        sm = rep["summary"]
        _print(
            f"QA[{rep['kind']}] T1={sm['tier1_state']} T2={sm['tier2_state']} "
            f"T3_warns={sm['tier3_warnings']} T4={sm['tier4_artistic']} indet={sm['indeterminate_count']}"
        )
        for f in rep["tier1_invariants"]:
            _print(f"FAIL [T1:{f['code']}] {f['message']}")
        for f in rep["tier2_contracts"]:
            _print(f"FAIL [T2:{f['code']}] {f['message']}")
        for f in rep["tier3_heuristics"]:
            _print(f"WARN [T3:{f['code']}] {f['message']}")
    if rep["summary"]["tier1_state"] == "FAIL" or rep["summary"]["tier2_state"] == "FAIL":
        return 1
    if strict and rep["summary"]["tier3_warnings"] > 0:
        return 1
    return 0


def cmd_tile_check(a: argparse.Namespace) -> int:
    g = load_grid(a.grid)
    rep = check_tileset(g, tile_size=a.tile_size, seamless=not a.no_seamless, target_label=a.grid)
    return _print_domain_qa(rep, as_json=a.json, strict=a.strict)


def _parse_nine_slice(value: str) -> Tuple[int, int, int, int]:
    parts = [p.strip() for p in value.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("expected L,R,T,B (4 integers)")
    return tuple(int(p) for p in parts)  # type: ignore[return-value]


def cmd_ui_check(a: argparse.Namespace) -> int:
    g = load_grid(a.grid)
    states = [(Path(sp).stem, load_grid(sp)) for sp in (a.states or [])]
    rep = check_ui_sprite(g, nine_slice=a.nine_slice, state_grids=states or None, target_label=a.grid)
    return _print_domain_qa(rep, as_json=a.json, strict=a.strict)


def cmd_bg_check(a: argparse.Namespace) -> int:
    layers = [(Path(lp).stem, load_grid(lp)) for lp in a.layers]
    rep = check_background(layers, seamless_x=not a.no_seamless_x, target_label=",".join(a.layers))
    return _print_domain_qa(rep, as_json=a.json, strict=a.strict)


def cmd_vfx_check(a: argparse.Namespace) -> int:
    rep = check_vfx(a.target, oneshot=not a.looping, workspace_root=a.workspace_root)
    return _print_domain_qa(rep, as_json=a.json, strict=a.strict)


def cmd_motion_init(a: argparse.Namespace) -> int:
    sp = load_spec(a.spec, workspace_root=a.workspace_root)
    vp = None
    if sp.sprite_root is not None:
        vp_p = sp.sprite_root / "visual_plan.json"
        if vp_p.is_file():
            vp = json.loads(vp_p.read_text(encoding="utf-8"))
    plan = init_motion_plan_for_spec(sp, preset=a.preset, visual_plan=vp)
    out_p = Path(a.out) if a.out else (sp.dir / "motion_plan.json")
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    attached = False
    if a.attach:
        raw_spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
        rel = os.path.relpath(out_p.resolve(), Path(a.spec).resolve().parent).replace(os.sep, "/")
        raw_spec["motion_plan"] = rel
        Path(a.spec).write_text(json.dumps(raw_spec, indent=2) + "\n", encoding="utf-8")
        attached = True
    payload = {
        "schema": plan["schema"],
        "output": str(out_p),
        "attached": attached,
        "execution_profile": plan["execution_profile"],
        "operators": [op["id"] for op in plan["operators"]],
    }
    if a.json:
        _print(json.dumps(payload, indent=2))
    else:
        _print(f"motion init -> {out_p} ({len(plan['operators'])} op(s), attached={attached})")
    return 0


def cmd_motion_check(a: argparse.Namespace) -> int:
    sp = load_spec(a.spec, workspace_root=a.workspace_root)
    vp = None
    vp_arg = getattr(a, "visual_plan", None)
    if vp_arg:
        vp = json.loads(Path(vp_arg).read_text(encoding="utf-8"))
    elif sp.sprite_root is not None:
        vp_p = sp.sprite_root / "visual_plan.json"
        if vp_p.is_file():
            vp = json.loads(vp_p.read_text(encoding="utf-8"))

    choreo = None
    ch_arg = getattr(a, "choreography", None) or sp.choreography
    if ch_arg:
        ch_p = Path(ch_arg) if getattr(a, "choreography", None) else (sp.dir / ch_arg)
        if ch_p.is_file():
            choreo = load_choreography(
                str(ch_p),
                anatomy_spec=sp.anatomy_spec,
                valid_frame_ids={f.id for f in sp.frames},
            )

    op_table = _make_op_table(sp)
    frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True, op_table=op_table, visual_plan=vp)
    grips = choreo.get("motion_contract", {}).get("grip_contacts") if isinstance(choreo, dict) else None
    qa = evaluate_anim_qa(
        sp, frames, op_table=op_table, motion_ctx=mctx, visual_plan=vp, grip_contracts=grips, choreo=choreo
    )
    if a.json:
        _print(json.dumps(qa, indent=2))
    else:
        _print(format_qa_report(qa))
    if qa["tier1_invariants"]["state"] == "FAIL" or qa["tier2_contracts"]["state"] == "FAIL":
        return 2
    if a.strict and qa["tier3_heuristics"]["state"] == "WARNING":
        return 1
    return 0


def cmd_motion_bake(a: argparse.Namespace) -> int:
    res = bake_motion_to_patches(a.spec, a.out_dir, workspace_root=a.workspace_root)
    if a.json:
        _print(json.dumps(res, indent=2))
    else:
        _print(
            f"motion bake -> {res['baked_spec']} ({res['frames']}f, "
            f"rgba_diff={res['rgba_diff_px']}px, own_diff={res['ownership_diff_px']}px)"
        )
        _print(f"WARNING: {res['provenance_warning']}")
    return 0


def cmd_scene_build(a: argparse.Namespace) -> int:
    if getattr(a, "evidence_dir", None) and not getattr(a, "qa", False):
        raise SpecError("--evidence-dir requires --qa on scene build", code="invalid-spec-field")
    ev_dir, ev_scale, ev_max = _validate_evidence_args(a)

    res = build_scene_package(
        a.scene,
        a.out,
        emit_sheet=bool(a.sheet),
        emit_apng=bool(a.apng),
        preview_scale=int(a.preview_scale),
        verify=bool(a.verify),
        aseprite_cli=a.aseprite_cli,
        export_scale=int(getattr(a, "export_scale", 1)),
    )
    qa_rep = None
    ev_index = None
    if a.qa:
        spec = res["spec"]
        bdir = res["base_dir"]
        rendered = res["rendered"]
        comp_frames, lframes = composite_scene_frames(spec, rendered)
        vp = load_visual_plan(a.visual_plan) if getattr(a, "visual_plan", None) else None
        vp_dir = Path(a.visual_plan).resolve().parent if getattr(a, "visual_plan", None) else None
        ev_store: Optional[dict] = {} if ev_dir else None
        qa_rep = evaluate_scene_qa(
            spec,
            comp_frames,
            layer_frames=lframes,
            layer_meta=rendered["layer_meta"],
            visual_plan=vp,
            detail_telemetry=rendered,
            base_dir=bdir,
            plan_dir=vp_dir,
            ignored_codes=getattr(a, "ignore", None) or (),
            evidence_store=ev_store,
        )
        if ev_dir:
            ev_index = export_qa_evidence(
                qa_rep,
                out_dir=ev_dir,
                comp_frames=comp_frames,
                layer_frames=lframes,
                frame_id_to_index=None,
                evidence_store=ev_store,
                scale=ev_scale,
                max_clusters=ev_max,
            )

    ver = res.get("verification")
    payload = {
        "out_dir": str(Path(a.out).resolve()),
        "manifest": res["package"]["manifest_path"],
        "deliverables": list(res["package"]["manifest"]["deliverables"].keys()),
        "warnings": res["package"]["manifest"]["warnings"],
        "verification": ver,
        "qa": qa_rep,
    }
    if ev_index is not None:
        payload["evidence_dir"] = ev_index["out_dir"]
        payload["evidence_index"] = ev_index
    if res.get("export_scale_dir"):
        payload["export_scale"] = res["export_scale"]
        payload["export_scale_dir"] = res["export_scale_dir"]
    if a.json:
        _print(json.dumps(payload, indent=2))
    else:
        m = res["package"]["manifest"]
        status = "VERIFIED" if (ver and ver["passed"]) else ("FAILED" if ver else "UNVERIFIED")
        _print(
            f"scene build ({m['name']}, {m['asset_kind']}, {m['color_mode']}, "
            f"{m['canvas_size'][0]}x{m['canvas_size'][1]}, {len(m['layers'])}L/{len(m['frames'])}F) "
            f"-> {a.out} [{status}]"
        )
        if res.get("export_scale_dir"):
            _print(f"  export_{res['export_scale']}x: {res['export_scale_dir']}")
        for wmsg in m["warnings"]:
            _print(f"WARN: {wmsg}")
        if ver and not ver["passed"]:
            for f in ver["findings"]:
                _print(f"FAIL [{f['code']}] {f['message']}")
        if qa_rep is not None:
            _print(format_qa_report(qa_rep))
        if ev_index is not None:
            _print(
                f"EVIDENCE: {ev_index['out_dir']} ({ev_index['crop_count']} crop(s), "
                f"{ev_index['overview_count']} overview(s), index=evidence_index.json)"
            )
    if ver and not ver["passed"]:
        return 1
    if qa_rep is not None and (
        qa_rep["tier1_invariants"]["state"] == "FAIL" or qa_rep["tier2_contracts"]["state"] == "FAIL"
    ):
        return 1
    if qa_rep is not None and getattr(a, "strict", False) and qa_rep["tier3_heuristics"]["state"] == "WARNING":
        return 1
    return 0


def cmd_scene_check(a: argparse.Namespace) -> int:
    ev_dir, ev_scale, ev_max = _validate_evidence_args(a)
    spec, bdir = load_scene_spec(a.scene)
    rendered = render_scene_layers(spec, base_dir=bdir)
    comp_frames, lframes = composite_scene_frames(spec, rendered)
    vp = load_visual_plan(a.visual_plan) if getattr(a, "visual_plan", None) else None
    vp_dir = Path(a.visual_plan).resolve().parent if getattr(a, "visual_plan", None) else None
    ev_store: Optional[dict] = {} if ev_dir else None
    qa_rep = evaluate_scene_qa(
        spec,
        comp_frames,
        layer_frames=lframes,
        layer_meta=rendered["layer_meta"],
        visual_plan=vp,
        detail_telemetry=rendered,
        base_dir=bdir,
        plan_dir=vp_dir,
        ignored_codes=getattr(a, "ignore", None) or (),
        evidence_store=ev_store,
    )
    ev_index = None
    if ev_dir:
        ev_index = export_qa_evidence(
            qa_rep,
            out_dir=ev_dir,
            comp_frames=comp_frames,
            layer_frames=lframes,
            frame_id_to_index=None,
            evidence_store=ev_store,
            scale=ev_scale,
            max_clusters=ev_max,
        )
    if a.json:
        out_rep = dict(qa_rep)
        if ev_index is not None:
            out_rep["evidence_dir"] = ev_index["out_dir"]
            out_rep["evidence_index"] = ev_index
        _print(json.dumps(out_rep, indent=2))
    else:
        _print(format_qa_report(qa_rep))
        if ev_index is not None:
            _print(
                f"EVIDENCE: {ev_index['out_dir']} ({ev_index['crop_count']} crop(s), "
                f"{ev_index['overview_count']} overview(s), index=evidence_index.json)"
            )
    if qa_rep["tier1_invariants"]["state"] == "FAIL" or qa_rep["tier2_contracts"]["state"] == "FAIL":
        return 1
    if a.strict and qa_rep["tier3_heuristics"]["state"] == "WARNING":
        return 1
    return 0


def cmd_scene_review_pack(a: argparse.Namespace) -> int:
    spec, bdir = load_scene_spec(a.scene)
    rendered = render_scene_layers(spec, base_dir=bdir)
    comp_frames, lframes = composite_scene_frames(spec, rendered)
    vp_path = Path(a.visual_plan).resolve() if getattr(a, "visual_plan", None) else None
    vp = load_visual_plan(vp_path) if vp_path else None
    qa_rep = None
    if getattr(a, "qa", True):
        qa_rep = evaluate_scene_qa(
            spec,
            comp_frames,
            layer_frames=lframes,
            layer_meta=rendered["layer_meta"],
            visual_plan=vp,
            detail_telemetry=rendered,
            base_dir=bdir,
            plan_dir=vp_path.parent if vp_path else None,
            ignored_codes=getattr(a, "ignore", None) or (),
        )
    out_dir = Path(a.out) if a.out else (bdir / "out" / "review_pack")
    meta = generate_scene_review_pack(
        spec,
        comp_frames,
        out_dir,
        scene_path=a.scene,
        base_dir=bdir,
        layer_frames=lframes,
        layer_meta=rendered["layer_meta"],
        qa_report=qa_rep,
        visual_plan_path=vp_path,
        include_layer_frames=not bool(getattr(a, "no_layer_frames", False)),
    )
    if a.json:
        _print(json.dumps(meta, indent=2))
    else:
        _print(
            f"scene review-pack -> {meta['index_html']} "
            f"(assets={meta['unique_embedded_assets']}, hashes={meta['input_hashes_count']})"
        )
    return 0


def cmd_scene_verify_acceptance(a: argparse.Namespace) -> int:
    spec, bdir = load_scene_spec(a.scene)
    vp_path = Path(a.visual_plan).resolve() if getattr(a, "visual_plan", None) else None
    res = verify_scene_acceptance(a.scene, spec, a.acceptance, base_dir=bdir, visual_plan_path=vp_path)
    if a.json:
        _print(json.dumps(res, indent=2))
    else:
        _print(f"scene verify-acceptance: {res['state']} [{res['code']}] {res['message']}")
    return 0 if res["state"] == "PASS" else 1


def cmd_package_verify(a: argparse.Namespace) -> int:
    res = verify_output_package(a.out_dir, aseprite_exe=a.aseprite_cli)
    if a.json:
        _print(json.dumps(res, indent=2))
    else:
        status = "PASS" if res["passed"] else "FAIL"
        passed_n = sum(1 for v in res["checks"].values() if v)
        _print(
            f"package verify ({a.out_dir}): {status} "
            f"({passed_n}/{len(res['checks'])} checks, {res['asset_kind']}, {res['color_mode']}, "
            f"{res['layers']}L/{res['frames']}F)"
        )
        for f in res["findings"]:
            _print(f"FAIL [{f['code']}] {f['message']}")
    return 0 if res["passed"] else 1


def cmd_spec_compile(a: argparse.Namespace) -> int:
    prompt = a.prompt if a.prompt is not None else a.prompt_opt
    if prompt is None:
        raise SpecError("invalid-prompt: prompt is required", code="invalid-spec-field")
    existing = briefmod.load_brief(a.brief) if getattr(a, "brief", None) else None
    wo = compile_prompt_to_work_order(
        prompt,
        out_path=a.out,
        existing_brief=existing,
        non_interactive=bool(getattr(a, "non_interactive", False)),
    )
    if a.json:
        _print(json.dumps(wo, indent=2, ensure_ascii=False))
    else:
        _print(format_work_order_summary(wo, a.out))
    return 0


def cmd_spec_resolve(a: argparse.Namespace) -> int:
    answers = {}
    for pair in getattr(a, "answers", None) or []:
        if "=" not in pair:
            raise SpecError(f"expected KEY=VALUE for --answer, got {pair!r}", code="invalid-spec-field")
        k, v = pair.split("=", 1)
        answers[k] = v
    wo = resolve_work_order(
        a.work_order,
        answers=answers or None,
        accept_defaults=bool(getattr(a, "accept_defaults", False)),
    )
    if a.json:
        _print(json.dumps(wo, indent=2, ensure_ascii=False))
    else:
        _print(format_work_order_summary(wo, a.work_order))
    return 0


def cmd_gate(a: argparse.Namespace) -> int:
    rep = run_gate(
        a.target,
        profile=a.profile,
        build_missing=bool(getattr(a, "build", False)),
        require_human_acceptance=bool(getattr(a, "require_human_acceptance", False)),
        report_out=getattr(a, "report", None),
        workspace_root=getattr(a, "workspace_root", None),
    )
    if a.json:
        _print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        _print(format_gate_report(rep))
    return int(rep["exit_code"])


def cmd_rig_init(a: argparse.Namespace) -> int:
    out_p = Path(a.out)
    _assert_safe_path_components(out_p)
    if out_p.is_dir():
        raise Rig25DError(f"output path {out_p} is a directory", code="invalid-relative-path")
    if out_p.exists() and not a.force:
        raise Rig25DError(f"{out_p} already exists (use --force to overwrite)", code="existing-file")
    pal = load_palette(a.palette) if a.palette else None
    rig = init_rig25d(archetype=a.archetype, canvas_size=a.size, palette=pal)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(rig, indent=2) + "\n", encoding="utf-8")
    w, h = rig["canvas_size"]
    _print(
        f"wrote {out_p} ({rig['schema']}, archetype={rig['archetype']}, "
        f"{w}x{h}, {len(rig['actions'])} actions)"
    )
    return 0


def cmd_rig_check(a: argparse.Namespace) -> int:
    p = Path(a.rig)
    _assert_safe_path_components(p)
    if not p.exists():
        raise FileNotFoundError(f"rig file not found: {p}")
    if not p.is_file():
        raise Rig25DError(f"rig path is not a file: {p}", code="invalid-relative-path")
    raw = json.loads(p.read_text(encoding="utf-8"))
    rep = validate_rig25d(raw)
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        _print(
            f"rig25d ({rep['archetype']}): ok={rep['ik_ok']} "
            f"ik_checks={len(rep['ik_diagnostics'])} unreachable={rep['unreachable_count']}"
        )
        for d in rep["ik_diagnostics"]:
            if d["constraints_status"] != "SATISFIED":
                res_s = f"{d['raw_residual_px']:.3f}px" if d["raw_residual_px"] is not None else "n/a"
                _print(
                    f"FAIL [ik-unreachable] {d['action']}[{d['frame_index']}].{d['chain']}: "
                    f"{d['reachability_state']} residual={res_s}"
                )
    return 0 if rep["ik_ok"] else 1


def cmd_rig_draft(a: argparse.Namespace) -> int:
    rep = draft_rig25d_animation(
        a.rig,
        action=a.action,
        out_dir=a.out,
        frames=a.frames,
        normal_maps=bool(a.normal_maps),
        normal_y_convention=a.normal_y_convention,
        skin_master=a.skin_master,
        skin_anatomy=a.anatomy,
        skin_layers=a.layers,
        part_map=a.part_map,
        backend=a.backend,
        blender_path=a.blender,
    )
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        mode = " skin-master" if rep.get("skin_mode") else ""
        b_tag = f", backend={rep.get('backend', 'python_25d')}"
        _print(
            f"drafted {rep['out_dir']} ({rep['archetype']}.{rep['action']}{mode}, "
            f"{rep['frames']}f, swaps={len(rep.get('depth_swaps', []))}, vfx={len(rep.get('vfx_frames', []))}{b_tag})"
        )
    return 0


def cmd_backend_detect(a: argparse.Namespace) -> int:
    rep = _blender_bridge.detect_blender(a.blender)
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        if rep["available"]:
            _print(
                f"backend: blender {rep['version']} (supported={str(rep['supported']).lower()}, "
                f"recommended={rep['recommended_backend']}, source={rep['source']}, path={rep['path']})"
            )
        else:
            _print(
                f"backend: python_25d (blender=unavailable, recommended={rep['recommended_backend']})"
            )
    return 0


def cmd_render3d_ingest(a: argparse.Namespace) -> int:
    rep = _blender_bridge.ingest_blender_asset(
        a.model,
        action=a.action,
        out_dir=a.out,
        size=a.size,
        palette=a.palette,
        frames=a.frames,
        camera_view=a.camera_view,
        outline=a.outline,
        joint_shading=a.joint_shading,
        ground_y=a.ground_y,
        normal_maps=bool(a.normal_maps),
        normal_y_convention=a.normal_y_convention,
        blender_path=a.blender,
        timeout_sec=a.timeout,
        workspace_root=a.workspace_root,
    )
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        w, h = rep["size"]
        _print(
            f"ingested {rep['out_dir']} ({rep['action']}, {w}x{h}, {rep['frames']}f, "
            f"ground_y={rep['ground_y']}, backend=blender {rep['blender_version']})"
        )
    return 0


def cmd_normal_map(a: argparse.Namespace) -> int:
    rep = generate_normal_map_file(
        a.input,
        a.output,
        anatomy_path=a.anatomy,
        layers_path=a.layers,
        y_convention=a.y_convention,
        micro_strength=a.micro_strength,
        quantize_steps=a.quantize,
        workspace_root=a.workspace_root,
    )
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        _print(
            f"normal-map: {rep['output']} ({rep['width']}x{rep['height']}, "
            f"{rep['convention']}, opaque={rep['opaque_px']}px)"
        )
    return 0


def cmd_showcase(a: argparse.Namespace) -> int:
    rep = build_showcase(
        a.targets,
        a.out,
        name=a.name,
        title=a.title,
        scale=a.scale,
        bg_hex=a.bg,
        normal_side_by_side=bool(a.normal_side_by_side),
        workspace_root=a.workspace_root,
    )
    rc = 0
    if a.verify:
        vrep = verify_showcase_gif(rep["gif"], bg_rgb=tuple(rep["bg_rgb"]))
        rep["verification"] = vrep
        if not vrep["passed"]:
            rc = 1
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        split = " diffuse+normal" if rep["normal_side_by_side"] else ""
        _print(
            f"showcase: {rep['gif']} ({len(rep['clips'])} clip(s), {rep['total_frames']}f, "
            f"{rep['size'][0]}x{rep['size'][1]}{split})"
        )
        _print(f"  contact: {rep['contact']}")
        if "verification" in rep:
            v = rep["verification"]
            _print(f"  verify: {'PASS' if v['passed'] else 'FAIL'} {v['message']}")
    return rc


# ------------------------------------------------------------------ parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pixelsmith",
        description="Deterministic tools that let AI agents draw clean, consistent, animated pixel art.",
    )
    p.add_argument("--version", action="version", version=f"pixelsmith {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="create a project style file (palette, size, ppu)")
    s.add_argument("dir", nargs="?", default=".")
    s.add_argument("--palette", default="sweetie16", help="preset name, file, or comma-separated hex")
    s.add_argument("--size", type=_parse_size, default=(32, 32))
    s.add_argument("--ppu", type=int, default=16, help="Unity pixels per unit")
    s.add_argument("--light", default="top-left")
    s.add_argument("--outline", default="1px dark outline")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("brief", help="settings file (like an AI sprite tool's Create Image dialog)")
    bs = s.add_subparsers(dest="bcmd", required=True)

    def _bf(parser):
        parser.add_argument("--file", help=f"brief file (default {briefmod.BRIEF_FILE})")
        return parser

    x = _bf(bs.add_parser("init", help="create a brief with every field unset"))
    x.add_argument("--force", action="store_true")
    x.set_defaults(func=cmd_brief_init)
    x = _bf(bs.add_parser("set", help="set fields: key=value ..."))
    x.add_argument("pairs", nargs="+", metavar="key=value")
    x.set_defaults(func=cmd_brief_set)
    x = _bf(bs.add_parser("show", help="print the effective settings, with defaults filled in"))
    x.add_argument("--style", help="style.json (or folder) to fill size/palette/ppu from")
    x.set_defaults(func=cmd_brief_show)
    x = _bf(bs.add_parser("ask", help="list unset fields as questions to put to the user"))
    x.add_argument("--required-only", action="store_true")
    x.add_argument("--include-defaults", action="store_true", help="include recommended default values summary")
    x.add_argument("--style", help="style.json (or folder) to fill size/palette/ppu from")
    x.set_defaults(func=cmd_brief_ask)
    x = _bf(bs.add_parser("check", help="exit 1 if a required field is unset"))
    x.add_argument("--style", help="style.json (or folder) to fill size/palette/ppu from")
    x.set_defaults(func=cmd_brief_check)
    x = _bf(bs.add_parser("prompt", help="compose an image-generation prompt from the brief"))
    x.add_argument("--style", help="style.json (or folder) to fill size/palette from")
    x.set_defaults(func=cmd_brief_prompt)
    x = _bf(bs.add_parser("fill", help="answer every unset field interactively in the terminal"))
    x.set_defaults(func=cmd_brief_fill)

    s = sub.add_parser("palette", help="palette helpers")
    ps = s.add_subparsers(dest="pcmd", required=True)
    x = ps.add_parser("list", help="list built-in presets")
    x.set_defaults(func=cmd_palette_list)
    x = ps.add_parser("extract", help="suggest a palette from an image")
    x.add_argument("image")
    x.add_argument("-n", type=int, default=8, help="number of colors")
    x.set_defaults(func=cmd_palette_extract)

    s = sub.add_parser("clean", help="turn a noisy image into a clean indexed sprite")
    s.add_argument("image", nargs="?", help="source image (optional when --brief sets init=...)")
    s.add_argument("-o", "--output", required=True, help=".pgrid or .png")
    s.add_argument("--palette", help="preset, .hex/.gpl file, or comma-separated hex (recommended)")
    s.add_argument("--colors", type=int, default=None, help="if no palette: extract this many (default 16)")
    s.add_argument("--size", type=_parse_size, help="target sprite size, e.g. 32x32")
    s.add_argument("--scale", type=int, help="source pixels per sprite pixel")
    s.add_argument("--style", help="style.json (or its folder) supplying palette")
    s.add_argument("--brief", help="brief.json: take init image, palette, colors, size and remove-background from it")
    s.add_argument("--use-style-size", action="store_true", help="also take the target size from the style file")
    s.add_argument("--despeckle", action="store_true",
                   help="recolor isolated pixels. Careful: one-pixel details (pupils, glints) are isolated "
                        "pixels too; prefer reviewing `lint` output and fixing real noise with a patch")
    s.add_argument("--core", type=float, default=0.5,
                   help="fraction of each block used for the color vote (default 0.5; 1.0 = whole block)")
    bg_grp = s.add_mutually_exclusive_group()
    bg_grp.add_argument("--remove-bg", dest="remove_bg", action="store_true", default=None,
                        help="make the solid background (found from the corners) transparent")
    bg_grp.add_argument("--no-remove-bg", dest="remove_bg", action="store_false",
                        help="keep the background even if brief.json enables remove_background")
    s.add_argument("--bg-tol", type=int, default=40, help="background color tolerance (0-255, default 40)")
    s.add_argument("--preview", help="also write a scaled PNG preview here")
    s.add_argument("--preview-scale", type=int, default=8, help="scale for the --preview image")
    s.add_argument("--profile", choices=list(PROFILE_CHOICES), help="execution tier (iterate | review | deliver; legacy: quick | standard | advanced | export)")
    s.set_defaults(func=cmd_clean)

    s = sub.add_parser("to-grid", help="convert a sprite-resolution PNG to a .pgrid")
    s.add_argument("image")
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--palette")
    s.set_defaults(func=cmd_to_grid)

    s = sub.add_parser("from-grid", help="render a .pgrid to PNG")
    s.add_argument("grid")
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--scale", type=int, default=1)
    s.set_defaults(func=cmd_from_grid)

    s = sub.add_parser("show", help="print a grid (or a window of it) with coordinate rulers")
    s.add_argument("grid")
    s.add_argument("--region", type=_parse_region, help="X,Y,W,H window")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("lint", help="static checks on a sprite")
    s.add_argument("grid")
    s.add_argument("--json", action="store_true")
    s.add_argument("--strict", action="store_true", help="exit 1 on warnings")
    s.add_argument("--profile", choices=list(PROFILE_CHOICES), help="execution tier (iterate | review | deliver; legacy: quick | standard | advanced | export)")
    s.add_argument("--visual-plan", help="optional visual_plan.json contract to validate against")
    s.add_argument("--ignore", action="append", metavar="CODE", help="ignore a finding code (repeatable), e.g. orphan-pixels")
    s.set_defaults(func=cmd_lint)

    s = sub.add_parser("diff", help="compare two sprites of the same size")
    s.add_argument("a")
    s.add_argument("b")
    s.add_argument("-o", "--output", help="write a highlighted PNG")
    s.add_argument("--scale", type=int, default=8)
    s.set_defaults(func=cmd_diff)

    s = sub.add_parser("patch", help="apply one patch file to a sprite")
    s.add_argument("grid")
    s.add_argument("patch")
    s.add_argument("-o", "--output", required=True)
    s.set_defaults(func=cmd_patch)

    s = sub.add_parser("anim", help="animation workflow")
    asub = s.add_subparsers(dest="acmd", required=True)
    x = asub.add_parser("templates", help="list animation templates")
    x.set_defaults(func=cmd_anim_templates)
    x = asub.add_parser("new", help="scaffold a spec and patch stubs")
    x.add_argument("name")
    x.add_argument("--template", choices=list_templates(), help="animation type (default: from --brief, else idle)")
    x.add_argument("--style", choices=list(STYLE_HELP), help="sketch | limited | smooth | snappy (default: smooth)")
    x.add_argument("--playback", choices=["loop", "once", "pingpong"], help="default: the template's own")
    x.add_argument("--inbetweens", type=int, help="in-betweens per gap, smooth/snappy styles (default: auto 12+ frames)")
    x.add_argument("--brief", help="brief.json to take type, style, playback, fps, camera and ppu from")
    x.add_argument("--style-file", help="style.json (or folder) supplying fallback ppu")
    x.add_argument("--master", required=True, help="the approved master sprite (.pgrid)")
    x.add_argument("--out", required=True, help="output folder for spec.json and patches")
    x.add_argument("--frames", type=int, help="target total frame count (distributes in-betweens when >= key poses)")
    x.add_argument("--ppu", type=int, help="Unity pixels per unit (default: from --brief, else 16)")
    x.add_argument("--with-contracts", action="store_true", help="also scaffold choreography.json and motion_plan.json contracts")
    x.add_argument("--normal-maps", action="store_true", help="enable tangent-space normal map export in spec.json")
    x.add_argument("--normal-y-convention", choices=["opengl", "directx"], default=None, help="normal map green-channel convention (default opengl)")
    x.add_argument("--pipeline-mode", choices=list(briefmod.PIPELINE_MODES), default=None, help="Stage-0 pipeline mode (pure_2d | hybrid_3d_2d)")
    x.add_argument("--ground-policy", choices=list(briefmod.GROUND_POLICIES), default=None, help="ground plane contract (fixed_floor | unconstrained)")
    x.add_argument("--ground-y", type=int, default=None, help="explicit fixed floor row index (0 <= ground_y < canvas height)")
    x.set_defaults(func=cmd_anim_new)
    x = asub.add_parser("build", help="resolve frames, export sheet/gif/json, and lint")
    x.add_argument("spec")
    x.add_argument("-o", "--out", help="output folder (default: <spec dir>/out)")
    x.add_argument("--scale", type=int, help="preview scale (default: auto, about 256px)")
    x.add_argument("--columns", type=int, help="sprite sheet columns (default: one row)")
    x.add_argument("--keys-only", action="store_true",
                   help="sketch pass: build just the key poses (into <out>/keys) to approve the motion first")
    x.add_argument("--no-lint", dest="lint", action="store_false")
    x.add_argument("--strict", action="store_true", help="exit 1 on lint warnings")
    x.add_argument("--require-lock", action="store_true", help="require valid anatomy.lock.json (non-ignorable)")
    x.add_argument("--require-master-acceptance", action="store_true", help="require hash-verified human master_acceptance.json")
    x.add_argument("--profile", choices=list(PROFILE_CHOICES), help="execution tier (iterate | review | deliver; legacy: quick | standard | advanced | export)")
    x.add_argument("--visual-plan", help="optional visual_plan.json contract path")
    x.add_argument("--trace", action="store_true", help="emit multi-hop provenance sidecars (.ptrace.npz, op_table.json, *_mcdiff.png)")
    x.add_argument("--aseprite", action="store_true", help="also emit editable native .aseprite file")
    x.add_argument("--repair-scope", help="verify repair_scope.json against --before snapshot")
    x.add_argument("--before", help="pre-repair snapshot .npz created by `pixelsmith repair snapshot`")
    x.add_argument("--workspace-root", help="trusted workspace root directory for containment checks")
    x.add_argument("--hide-layer", dest="hide_layers", action="append", metavar="LAYER_ID", help="verify & render isolated replay with LAYER_ID hidden (repeatable)")
    x.add_argument("--ignore", action="append", metavar="CODE", help="ignore a finding code (repeatable), e.g. orphan-pixels")
    x.add_argument("--export-scale", type=int, default=1, help="integer nearest-neighbor scale >= 1 for additive export_{K}x/ sidecars (default 1)")
    x.add_argument("--normal-maps", action="store_true", default=None, help="emit per-frame and packed-sheet _normal.png tangent-space normal maps")
    x.add_argument("--normal-y-convention", choices=["opengl", "directx"], default=None, help="normal map green-channel convention (opengl +Y up or directx -Y down)")
    x.add_argument("--split-vfx", action="store_true", help="emit 3 depth-split sheets (_vfx_back, _body, _vfx_front) plus _body_normal.png when --normal-maps is enabled (requires M2 layers.json)")
    x.add_argument("--combat-events", action="store_true", help="emit <name>_combat_events.json with ground_pivot_norm_unity, hit frames, and VFX layer metadata")
    x.set_defaults(func=cmd_anim_build)
    x = asub.add_parser("beat-strip", help="render a combat beat-strip PNG with ground_y floor line, penetration alerts, and anchor dots")
    x.add_argument("spec", help="animation spec.json (or animation directory)")
    x.add_argument("-o", "--output", required=True, help="output PNG path")
    x.add_argument("--scale", type=int, default=3, help="nearest-neighbor pixel scale (default 3)")
    x.add_argument("--max-frames", type=int, default=8, help="maximum representative frames to include (default 8)")
    x.add_argument("--workspace-root", help="trusted workspace root directory for containment checks")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_anim_beat_strip)
    x = asub.add_parser("retime", help="ease and hold frame durations (pixels are not touched)")
    x.add_argument("spec")
    x.add_argument("--fps", type=float, help="constant frame rate")
    x.add_argument("--hold-extremes", type=float, metavar="FACTOR",
                   help="hold frames where motion reverses for FACTOR x the median time (e.g. 1.6)")
    x.add_argument("--curve", choices=list(CURVES), help="ease durations along a curve")
    x.add_argument("--from", dest="seg_from", metavar="FRAME_ID", help="first frame of the eased segment")
    x.add_argument("--to", dest="seg_to", metavar="FRAME_ID", help="last frame of the eased segment")
    x.add_argument("--total-ms", type=float, help="total time of the eased segment (default: keep it)")
    x.add_argument("--dry-run", action="store_true")
    x.set_defaults(func=cmd_anim_retime)
    x = asub.add_parser("draft", help="populate unfilled in-between patches between key poses")
    x.add_argument("spec")
    x.add_argument("--curve", choices=list(CURVES), default="ease-in-out", help="easing curve across each gap")
    x.add_argument("--arc-lift", type=int, default=0, metavar="PX", help="parabolic vertical arc lift in pixels at midpoint")
    x.add_argument("--overwrite", action="store_true", help="overwrite non-empty in-between patches")
    x.add_argument("--workspace-root", help="trusted workspace root directory for containment checks")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_anim_draft)
    x = asub.add_parser("lock-body", help="lock Pass-1 body layers with SHA-256 digests and ensure Pass-2 overlay layers")
    x.add_argument("spec", help="M2 spec.json (or animation directory)")
    x.add_argument("--unlock", action="store_true", help="remove body_lock from spec.json")
    x.add_argument("--workspace-root", help="trusted workspace root directory for containment checks")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_anim_lock_body)
    x = asub.add_parser("lint", help="consistency checks across frames")
    x.add_argument("spec")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.add_argument("--require-lock", action="store_true", help="require valid anatomy.lock.json (non-ignorable)")
    x.add_argument("--require-master-acceptance", action="store_true", help="require hash-verified human master_acceptance.json")
    x.add_argument("--profile", choices=list(PROFILE_CHOICES), help="execution tier (iterate | review | deliver; legacy: quick | standard | advanced | export)")
    x.add_argument("--visual-plan", help="optional visual_plan.json contract path")
    x.add_argument("--trace", action="store_true", help="emit multi-hop provenance sidecars (.ptrace.npz, op_table.json, *_mcdiff.png)")
    x.add_argument("--aseprite", action="store_true", help="also emit editable native .aseprite file")
    x.add_argument("--repair-scope", help="verify repair_scope.json against --before snapshot")
    x.add_argument("--before", help="pre-repair snapshot .npz created by `pixelsmith repair snapshot`")
    x.add_argument("--workspace-root", help="trusted workspace root directory for containment checks")
    x.add_argument("--hide-layer", dest="hide_layers", action="append", metavar="LAYER_ID", help="verify all-frame isolated replay with LAYER_ID hidden (repeatable)")
    x.add_argument("--ignore", action="append", metavar="CODE", help="ignore a finding code (repeatable), e.g. orphan-pixels")
    x.set_defaults(func=cmd_anim_lint)
    x = asub.add_parser("lint-frames", help="check loose PNG frames or a GIF (any tool or agent) for consistency")
    x.add_argument("frames", nargs="+", help="a folder of PNGs, PNG files in order, or a .gif")
    x.add_argument("--style", choices=list(STYLE_HELP), help="also check style rules (sketch | limited | smooth | snappy)")
    x.add_argument("--timings", metavar="JSON", help="JSON file (spec.json or sheet NAME.json) supplying frame durations")
    x.add_argument("--no-loop", dest="loop", action="store_false", help="do not check the loop seam")
    x.add_argument("--anchor", choices=["bottom", "none"], default="bottom")
    x.add_argument("--root-motion", action="store_true", help="movement across the canvas is intended")
    x.add_argument("--duration-ms", type=int, default=100)
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.add_argument("--ignore", action="append", metavar="CODE", help="ignore a finding code (repeatable), e.g. orphan-pixels")
    x.set_defaults(func=cmd_anim_lint_frames)

    s = sub.add_parser("anatomy", help="semantic anatomy checks, preview, and Policy B locks")
    ans = s.add_subparsers(dest="ancmd", required=True)
    x = ans.add_parser("check", help="validate anatomy.json, .parts, and Frame-0 contacts")
    x.add_argument("anatomy")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_anatomy_check)
    x = ans.add_parser("preview", help="render part/joint/overlap overlay preview PNG")
    x.add_argument("anatomy")
    x.add_argument("-o", "--out", required=True)
    x.add_argument("--scale", type=int, default=4)
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_anatomy_preview)
    x = ans.add_parser("lock", help="write Policy B canonical SHA-256 anatomy.lock.json")
    x.add_argument("anatomy")
    x.add_argument("--layers", help="optional layers.json (M2)")
    x.add_argument("-o", "--out", help="output lock file path")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_anatomy_lock)

    s = sub.add_parser("layers", help="M2 render layers, segments, and underpainting checks/previews")
    ls = s.add_subparsers(dest="lcmd", required=True)
    x = ls.add_parser("propose", help="propose starter layers.json from anatomy.json")
    x.add_argument("anatomy")
    x.add_argument("-o", "--out", help="output layers.json path (prints JSON if omitted)")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_layers_propose)
    x = ls.add_parser("check", help="validate layers.json, .segments, underpaint contracts, and Frame-0 contacts")
    x.add_argument("layers")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_layers_check)
    x = ls.add_parser("preview", help="render 5-panel M2 layer & underpainting preview PNGs")
    x.add_argument("layers")
    x.add_argument("-o", "--out", help="output directory (default: <layers dir>/out/layers_preview)")
    x.add_argument("--scale", type=int, default=4)
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_layers_preview)
    x = ls.add_parser("check-manifest", help="validate standalone manifest.json and layered RGBA composite equivalence")
    x.add_argument("manifest")
    x.add_argument("--json", action="store_true")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_layers_check_manifest)

    s = sub.add_parser("plan", help="nine-domain Visual Contract (visual_plan.json), routing, and master gate")
    pls = s.add_subparsers(dest="plcmd", required=True)
    x = pls.add_parser("init", help="generate starter 9-domain visual_plan.json")
    x.add_argument("-o", "--output", default="visual_plan.json", help="output visual_plan.json path")
    x.add_argument("--brief", help="brief.json path")
    x.add_argument("--style", help="style.json (or folder) path")
    x.add_argument("--anatomy", help="relative anatomy.json reference")
    x.add_argument("--layers", help="relative layers.json reference")
    x.add_argument("--profile", choices=list(PROFILE_CHOICES), default="standard")
    x.add_argument("--force", action="store_true")
    x.set_defaults(func=cmd_plan_init)
    x = pls.add_parser("check", help="validate visual_plan.json schema, palette chars, and anatomy parts")
    x.add_argument("plan")
    x.add_argument("--palette", help="override palette to cross-check material palette_chars")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.set_defaults(func=cmd_plan_check)
    x = pls.add_parser("show", help="print compact 9-domain visual_plan.json summary")
    x.add_argument("plan")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_plan_show)
    x = pls.add_parser("route", help="determine workflow, execution profile, escalations, and active domains")
    x.add_argument("--brief", help="brief.json path")
    x.add_argument("--style", help="style.json path")
    x.add_argument("--spec", help="animation spec.json path")
    x.add_argument("--anatomy", help="anatomy.json path")
    x.add_argument("--layers", help="layers.json path")
    x.add_argument("--choreography", help="choreography.json path")
    x.add_argument("--repair-scope", help="repair_scope.json path")
    x.add_argument("--visual-plan", help="visual_plan.json path")
    x.add_argument("--size", type=_parse_size, help="canvas WxH")
    x.add_argument("--has-ref", action="store_true", help="task includes a reference image")
    x.add_argument("--workflow", choices=list(WORKFLOWS), help="explicit workflow override")
    x.add_argument("--profile", choices=list(PROFILE_CHOICES), help="explicit profile/tier override")
    x.add_argument("--prior-qa-failed", action="store_true", help="prior QA run failed -> triggers escalation")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_plan_route)
    x = pls.add_parser("verify-master-gate", help="verify SHA-256 bound master_acceptance.json gate")
    x.add_argument("master")
    x.add_argument("--acceptance", help="path to master_acceptance.json (default: beside master)")
    x.add_argument("--visual-plan", help="path to visual_plan.json")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true", help="exit 1 on INDETERMINATE as well as FAIL")
    x.set_defaults(func=cmd_plan_verify_master_gate)

    s = sub.add_parser("trace", help="query multi-hop pixel provenance on a spec frame")
    s.add_argument("spec")
    s.add_argument("--frame", required=True, help="frame id (e.g. f3)")
    s.add_argument("--at", type=_parse_point, help="pixel coordinate X,Y")
    s.add_argument("--region", type=_parse_region, help="region X,Y,W,H")
    s.add_argument("--layer", help="inspect a specific M2 layer instead of composite")
    s.add_argument("--workspace-root", help="trusted workspace root directory")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_trace)

    s = sub.add_parser("repair", help="two-level repair scope snapshots and invariance checks")
    rs = s.add_subparsers(dest="rcmd", required=True)
    x = rs.add_parser("snapshot", help="capture pre-repair (frame, layer) raster snapshot (.npz)")
    x.add_argument("spec")
    x.add_argument("-o", "--output", required=True, help="output snapshot .npz path")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_repair_snapshot)
    x = rs.add_parser("check", help="verify Level-1 layer scope lock and Level-2 FrameSpec.base DAG")
    x.add_argument("spec")
    x.add_argument("--scope", required=True, help="repair_scope.json path")
    x.add_argument("--before", required=True, help="pre-repair snapshot .npz path")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_repair_check)

    s = sub.add_parser("qa", help="four-tier epistemic QA report (Tier 1..4 + INDETERMINATE + audit)")
    s.add_argument("target", help=".pgrid sprite, animation spec.json, or scene.json")
    s.add_argument("--visual-plan", help="visual_plan.json contract")
    s.add_argument("--choreography", help="optional choreography.json contract (auto-detected from spec if omitted)")
    s.add_argument("--anatomy", help="anatomy.json (for static .pgrid QA)")
    s.add_argument("--layers", help="layers.json (for static .pgrid QA)")
    s.add_argument("--repair-scope", help="repair_scope.json (with --before)")
    s.add_argument("--before", help="pre-repair snapshot .npz")
    s.add_argument("--acceptance", help="human acceptance JSON path")
    s.add_argument("--workspace-root", help="trusted workspace root directory")
    s.add_argument("--ignore", action="append", metavar="CODE")
    s.add_argument("--evidence-dir", metavar="DIR", help="optional directory for annotated visual QA crops and overviews")
    s.add_argument("--evidence-scale", type=int, default=6, help="integer nearest-neighbor zoom scale for evidence crops (default 6)")
    s.add_argument("--evidence-max-clusters", type=int, default=0, help="max exported cluster crops per finding (0 = export all)")
    s.add_argument("--json", action="store_true")
    s.add_argument("--strict", action="store_true", help="also exit 1 on Tier-3 warnings")
    s.set_defaults(func=cmd_qa)

    s = sub.add_parser("choreo", help="Choreography V1 plans, motion QA, silhouettes, and HTML Look-Round Review Pack")
    cs = s.add_subparsers(dest="ccmd", required=True)
    x = cs.add_parser("init", help="scaffold pixelsmith-choreography/1 plan from spec.json + anatomy.json")
    x.add_argument("spec")
    x.add_argument("--action-class", choices=sorted(ACTION_CLASSES), default="slash")
    x.add_argument("--visual-plan", help="relative visual_plan.json reference")
    x.add_argument("-o", "--output", help="output choreography.json path")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--force", action="store_true")
    x.set_defaults(func=cmd_choreo_init)
    x = cs.add_parser("check", help="validate choreography.json and run action-specific motion QA")
    x.add_argument("spec")
    x.add_argument("--choreography", help="path to choreography.json (default: from spec or sibling)")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.set_defaults(func=cmd_choreo_check)
    x = cs.add_parser("silhouettes", help="render 1x + zoomed key-pose silhouette strip PNG")
    x.add_argument("spec")
    x.add_argument("-o", "--output", required=True)
    x.add_argument("--choreography", help="optional choreography.json for beat phase labels")
    x.add_argument("--scale", type=int, default=4)
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_choreo_silhouettes)
    x = cs.add_parser("review-pack", help="generate self-contained HTML Look-Round Review Pack")
    x.add_argument("spec")
    x.add_argument("-o", "--out", help="output review_pack directory")
    x.add_argument("--choreography", help="optional choreography.json")
    x.add_argument("--visual-plan", help="optional visual_plan.json")
    x.add_argument("--keys-only", action="store_true", help="filter to key poses post-resolution (sets scope=keys_only_gate)")
    x.add_argument("--scale", type=int, default=4)
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.set_defaults(func=cmd_choreo_review_pack)
    x = cs.add_parser("verify-acceptance", help="verify hash-bound pixelsmith-acceptance/1 JSON")
    x.add_argument("spec")
    x.add_argument("acceptance")
    x.add_argument("--choreography", help="optional choreography.json")
    x.add_argument("--expected-scope", help="require matching evaluation_scope (e.g. exploratory_gate_q_not_formal_c2 or keys_only_gate)")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_choreo_verify_acceptance)

    s = sub.add_parser("ref", help="Reference Intelligence decomposition, conversion, and task-scoped reference lookup")
    rfs = s.add_subparsers(dest="rfcmd", required=True)
    x = rfs.add_parser("analyze", help="analyze reference PNG -> ref_analysis.json, confidence map & 4-panel preview")
    x.add_argument("image")
    x.add_argument("-o", "--out", required=True, help="output analysis directory")
    x.add_argument("--palette", help="locked palette preset, file, or comma-separated hex")
    x.add_argument("--colors", type=int, default=16)
    x.add_argument("--size", type=_parse_size)
    x.add_argument("--scale", type=int)
    x.add_argument("--brief", help="brief.json path")
    x.add_argument("--style", help="style.json path")
    x.add_argument("--remove-bg", action="store_true")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_ref_analyze)
    x = rfs.add_parser("convert", help="convert reviewed ref_analysis.json -> master.pgrid, draft visual_plan.json & '?' master.parts")
    x.add_argument("analysis", help="ref_analysis.json (or analysis directory)")
    x.add_argument("-o", "--out", required=True, help="output sprite directory")
    x.add_argument("--subject", help="optional subject name override")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_ref_convert)
    x = rfs.add_parser("pick", help="pick <=3 task-scoped visual references from visual-index.md")
    x.add_argument("--task", required=True, help="task description / keywords (e.g. 'sword attack')")
    x.add_argument("--max", type=int, default=3, help="maximum references to return (1-3)")
    x.add_argument("--index", help="optional visual-index.md path override")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_ref_pick)

    s = sub.add_parser("import-aseprite", help="import a native .aseprite file into editable .pgrid frames/layers")
    s.add_argument("file", help="path to .aseprite / .ase file")
    s.add_argument("-o", "--out", required=True, help="output directory")
    s.add_argument("--flatten-groups", action="store_true", help="flatten layer groups into z-ordered image layers")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_import_aseprite)

    s = sub.add_parser("tile", help="tileset specialized game-art checks")
    ts = s.add_subparsers(dest="tcmd", required=True)
    x = ts.add_parser("check", help="validate tile grid divisibility, seamless edge wrap & repetition risks")
    x.add_argument("grid", help="tileset .pgrid path")
    x.add_argument("--tile-size", type=_parse_size, default=(16, 16), help="tile size WxH (default 16x16)")
    x.add_argument("--no-seamless", action="store_true", help="skip seamless wrap edge continuity check")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.set_defaults(func=cmd_tile_check)

    s = sub.add_parser("ui", help="UI sprite & 9-slice specialized game-art checks")
    us = s.add_subparsers(dest="ucmd", required=True)
    x = us.add_parser("check", help="validate 9-slice border stretch invariance, contrast ratio & state alignment")
    x.add_argument("grid", help="base UI .pgrid path")
    x.add_argument("--nine-slice", type=_parse_nine_slice, help="9-slice borders L,R,T,B")
    x.add_argument("--state", dest="states", action="append", metavar="PGRID", help="additional UI state .pgrid (repeatable)")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.set_defaults(func=cmd_ui_check)

    s = sub.add_parser("bg", help="parallax background specialized game-art checks")
    bgs = s.add_subparsers(dest="bgcmd", required=True)
    x = bgs.add_parser("check", help="validate FG/MG/BG depth separation and horizontal seamless wrap")
    x.add_argument("layers", nargs="+", help="background plane .pgrid files ordered far -> near (BG MG FG)")
    x.add_argument("--no-seamless-x", action="store_true", help="skip horizontal wrap seam check")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.set_defaults(func=cmd_bg_check)

    s = sub.add_parser("vfx", help="VFX specialized game-art checks")
    vs = s.add_subparsers(dest="vcmd", required=True)
    x = vs.add_parser("check", help="validate VFX emissive hierarchy, one-shot dissipation & loop flag")
    x.add_argument("target", help="VFX spec.json or .pgrid")
    x.add_argument("--looping", action="store_true", help="allow looping ambient VFX instead of requiring one-shot dissipation")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.set_defaults(func=cmd_vfx_check)

    s = sub.add_parser("motion", help="Motion Operator System: init, check, and one-way patch bake")
    ms = s.add_subparsers(dest="mcmd", required=True)
    x = ms.add_parser("init", help="scaffold pixelsmith-motion-plan/1 from spec.json + preset")
    x.add_argument("spec")
    x.add_argument("--preset", choices=sorted(MOTION_LAYER_PROFILES), help="motion preset profile")
    x.add_argument("-o", "--out", help="output motion_plan.json path (default: sibling motion_plan.json)")
    x.add_argument("--attach", action="store_true", help="attach motion_plan path inside spec.json")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_motion_init)

    x = ms.add_parser("check", help="validate motion_plan.json, resolve motion ops, and report 4-tier QA")
    x.add_argument("spec")
    x.add_argument("--visual-plan", help="optional visual_plan.json path")
    x.add_argument("--choreography", help="optional choreography.json path")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--strict", action="store_true")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_motion_check)

    x = ms.add_parser("bake", help="one-way pixel-exact bake to standalone .patch files (provenance-lossy warning)")
    x.add_argument("spec")
    x.add_argument("-o", "--out-dir", required=True, help="output directory for baked spec.json & .patch files")
    x.add_argument("--workspace-root", help="trusted workspace root directory")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_motion_bake)

    s = sub.add_parser("scene", help="Declarative multi-layer scenes (pixelsmith-scene/1) and 3-form export")
    scs = s.add_subparsers(dest="scmd", required=True)
    x = scs.add_parser("build", help="render scene.json -> verified 3-form output package (composite + layers + .aseprite)")
    x.add_argument("scene", help="path to scene.json (pixelsmith-scene/1)")
    x.add_argument("-o", "--out", required=True, help="output package directory")
    x.add_argument("--apng", action="store_true", help="emit lossless full-alpha .apng preview")
    x.add_argument("--sheet", action="store_true", help="emit sprite sheet PNG")
    x.add_argument("--preview-scale", type=int, default=1, help="integer nearest-neighbor preview scale (default 1)")
    x.add_argument("--verify", action="store_true", default=True, help="verify all 9 OD-F output contract checks (default on)")
    x.add_argument("--no-verify", dest="verify", action="store_false", help="skip post-export verification")
    x.add_argument("--qa", action="store_true", help="also run static (QA-1..QA-6) & temporal (QA-7) scene QA")
    x.add_argument("--strict", action="store_true", help="treat Tier-3 QA warnings as failure when --qa is set")
    x.add_argument("--ignore", action="append", metavar="CODE", help="suppress a Tier-3 diagnostic code when --qa is set")
    x.add_argument("--visual-plan", help="optional visual_plan.json for material, lighting, attachment & detail QA")
    x.add_argument("--evidence-dir", metavar="DIR", help="optional directory for annotated visual QA crops and overviews (requires --qa)")
    x.add_argument("--evidence-scale", type=int, default=6, help="integer nearest-neighbor zoom scale for evidence crops (default 6)")
    x.add_argument("--evidence-max-clusters", type=int, default=0, help="max exported cluster crops per finding (0 = export all)")
    x.add_argument("--aseprite-cli", help="optional path to aseprite executable for live round-trip verification")
    x.add_argument("--export-scale", type=int, default=1, help="integer nearest-neighbor scale >= 1 for additive export_{K}x/ sidecars (default 1)")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_scene_build)

    x = scs.add_parser("check", help="validate scene.json and run static (QA-1..QA-6) & temporal (QA-7) scene QA")
    x.add_argument("scene", help="path to scene.json (pixelsmith-scene/1)")
    x.add_argument("--visual-plan", help="optional visual_plan.json for material, lighting, attachment & detail QA")
    x.add_argument("--strict", action="store_true")
    x.add_argument("--ignore", action="append", metavar="CODE", help="suppress a Tier-3 diagnostic code (recorded in overridden_checks)")
    x.add_argument("--evidence-dir", metavar="DIR", help="optional directory for annotated visual QA crops and overviews")
    x.add_argument("--evidence-scale", type=int, default=6, help="integer nearest-neighbor zoom scale for evidence crops (default 6)")
    x.add_argument("--evidence-max-clusters", type=int, default=0, help="max exported cluster crops per finding (0 = export all)")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_scene_check)

    x = scs.add_parser("review-pack", help="generate self-contained HTML Scene Review Pack (pixelsmith-scene/1)")
    x.add_argument("scene", help="path to scene.json (pixelsmith-scene/1)")
    x.add_argument("-o", "--out", help="output review_pack directory (default: <scene_dir>/out/review_pack)")
    x.add_argument("--visual-plan", help="optional visual_plan.json")
    x.add_argument("--no-qa", dest="qa", action="store_false", default=True, help="skip running Scene QA")
    x.add_argument("--no-layer-frames", action="store_true", help="embed composite frames only (smaller HTML)")
    x.add_argument("--ignore", action="append", metavar="CODE")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_scene_review_pack)

    x = scs.add_parser("verify-acceptance", help="verify hash-bound pixelsmith-scene-acceptance/1 JSON")
    x.add_argument("scene", help="path to scene.json")
    x.add_argument("acceptance", help="path to scene_acceptance.json")
    x.add_argument("--visual-plan", help="optional visual_plan.json")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_scene_verify_acceptance)

    s = sub.add_parser("package", help="Verify OD-F three-form output packages (composite + layers + .aseprite)")
    pks = s.add_subparsers(dest="pkcmd", required=True)
    x = pks.add_parser("verify", help="run all 9 OD-F output contract checks on an exported package directory")
    x.add_argument("out_dir", help="exported package directory containing manifest.json")
    x.add_argument("--aseprite-cli", help="optional path to aseprite executable for live round-trip verification")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_package_verify)

    s = sub.add_parser("spec", help="compile natural-language prompts into pixelsmith-work-order/1 deliverables")
    sps = s.add_subparsers(dest="spcmd", required=True)
    x = sps.add_parser("compile", help="compile prompt to work_order.json with non-blocking questions or defaults")
    x.add_argument("prompt", nargs="?", help="natural-language prompt (EN or VI)")
    x.add_argument("--prompt", dest="prompt_opt", help="optional prompt flag alternative")
    x.add_argument("-o", "--out", "--output", dest="out", default="work_order.json", help="output work_order.json path")
    x.add_argument("--brief", help="optional existing brief.json")
    x.add_argument("--non-interactive", action="store_true", help="apply recommended defaults and materialize subdirs immediately")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_spec_compile)

    x = sps.add_parser("resolve", help="apply clarification answers/defaults and materialize deliverable subdirs")
    x.add_argument("work_order", help="path to work_order.json")
    x.add_argument("--answer", dest="answers", action="append", metavar="KEY=VALUE", help="answer a question (repeatable)")
    x.add_argument("--accept-defaults", action="store_true", help="accept recommended defaults for remaining open questions")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_spec_resolve)

    s = sub.add_parser("gate", help="unified read-only-by-default Definition-of-Done validation gate")
    s.add_argument("target", help="work_order.json, spec.json, scene.json, visual_plan.json, or directory")
    s.add_argument("--profile", choices=["deliver", "review"], default="deliver", help="validation profile (default: deliver)")
    s.add_argument("--build", action="store_true", help="build missing out/ packages before validating")
    s.add_argument("--require-human-acceptance", action="store_true", help="fail unless signed human acceptance passes")
    s.add_argument("--report", metavar="PATH", help="write compact VALIDATION_REPORT.md inside workspace root")
    s.add_argument("--workspace-root", help="trusted workspace root directory")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_gate)

    s = sub.add_parser("rig", help="2.5D rig presets (pixelsmith-rig25d/1) and non-clamping IK validation")
    rgs = s.add_subparsers(dest="rigcmd", required=True)
    x = rgs.add_parser("init", help="write a starter pixelsmith-rig25d/1 JSON preset")
    x.add_argument("out", help="output rig JSON path")
    x.add_argument("--archetype", choices=list(ARCHETYPES), default="humanoid")
    x.add_argument("--size", type=_parse_size, default=(64, 64), help="canvas WxH (default 64x64)")
    x.add_argument("--palette", help="palette preset, file, or comma-separated hex list (default sweetie16)")
    x.add_argument("--force", action="store_true", help="overwrite existing output file")
    x.set_defaults(func=cmd_rig_init)

    x = rgs.add_parser("check", help="validate pixelsmith-rig25d/1 schema and non-clamping IK reachability")
    x.add_argument("rig", help="path to rig25d JSON")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_rig_check)

    x = rgs.add_parser("draft", help="rasterize a 2.5D rig action into an editable M2 project")
    x.add_argument("rig", help="path to rig25d JSON")
    x.add_argument("--action", required=True, help="action name in rig.actions")
    x.add_argument("--out", required=True, help="output M2 animation directory")
    x.add_argument("--frames", type=int, default=None, help="frame count (default 12 >= key count)")
    x.add_argument("--normal-maps", action="store_true", help="emit analytic 3D normal cache and enable normal_maps in spec.json")
    x.add_argument("--normal-y-convention", choices=["opengl", "directx"], default="opengl", help="normal map green-channel convention (default opengl)")
    x.add_argument("--skin-master", help="hand-crafted master .pgrid to animate via base=f0 rotsprite patches")
    x.add_argument("--anatomy", help="anatomy.json for --skin-master (default: sibling anatomy.json)")
    x.add_argument("--layers", help="layers.json for --skin-master (default: sibling layers.json if present)")
    x.add_argument("--part-map", help="JSON file path or inline JSON mapping IK chain -> part or [upper, lower]")
    x.add_argument("--backend", choices=["python_25d", "auto", "blender"], default="python_25d", help="drafting backend (default python_25d)")
    x.add_argument("--blender", default=None, help="optional explicit path to Blender >= 4.2 executable")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_rig_draft)

    s = sub.add_parser("backend", help="inspect optional rendering backends (pure-Python 2.5D and Blender >= 4.2)")
    bks = s.add_subparsers(dest="bkcmd", required=True)
    x = bks.add_parser("detect", help="auto-detect optional Blender >= 4.2 installation and recommended backend")
    x.add_argument("--blender", default=None, help="optional explicit path to Blender executable")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_backend_detect)

    s = sub.add_parser("render3d", help="headless Blender 3-pass pixel-art ingest (.blend/.glb/.gltf/.fbx)")
    r3s = s.add_subparsers(dest="r3cmd", required=True)
    x = r3s.add_parser("ingest", help="ingest a 3D model via headless Blender into a 4-layer M2 Pixelsmith project")
    x.add_argument("model", help="path to .blend, .glb, .gltf, or .fbx asset")
    x.add_argument("-o", "--out", required=True, help="output M2 animation project directory")
    x.add_argument("--action", default=None, help="optional Blender action name to sample")
    x.add_argument("--size", type=_parse_size, default=(64, 64), help="canvas WxH (default 64x64)")
    x.add_argument("--palette", default="sweetie16", help="palette preset, file, or comma-separated hex list (default sweetie16)")
    x.add_argument("--frames", type=int, default=12, help="number of frames to sample (default 12)")
    x.add_argument("--camera-view", choices=["side", "3/4"], default="side", help="orthographic camera angle (default side)")
    x.add_argument("--outline", choices=list(_blender_bridge.BLENDER_OUTLINE_MODES), default="selective", help="interior pixel outline style (default selective)")
    x.add_argument("--joint-shading", choices=list(_blender_bridge.BLENDER_JOINT_SHADING_MODES), default="seamless", help="joint shading mode (default seamless)")
    x.add_argument("--ground-y", type=int, default=None, help="fixed floor row index (0 <= ground_y < height)")
    x.add_argument("--normal-maps", action="store_true", default=True, help="emit pixel-exact tangent-space normal maps (default on)")
    x.add_argument("--no-normal-maps", dest="normal_maps", action="store_false", help="disable normal map cache generation")
    x.add_argument("--normal-y-convention", choices=["opengl", "directx"], default="opengl", help="normal map green-channel convention (default opengl)")
    x.add_argument("--blender", default=None, help="optional explicit path to Blender >= 4.2 executable")
    x.add_argument("--timeout", type=int, default=180, help="Blender subprocess timeout in seconds (default 180)")
    x.add_argument("--workspace-root", default=None, help="trusted workspace root directory for containment checks")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_render3d_ingest)

    s = sub.add_parser("normal-map", help="generate a pixel-snapped tangent-space normal map PNG (Unity 2D URP ready)")
    s.add_argument("input", help="input .pgrid or .png sprite")
    s.add_argument("-o", "--output", required=True, help="output _normal.png path")
    s.add_argument("--anatomy", help="optional anatomy.json for part-isolated dome & VFX flatness")
    s.add_argument("--layers", help="optional layers.json for ephemeral VFX flatness")
    s.add_argument("--y-convention", choices=list(NORMAL_Y_CONVENTIONS), default="opengl", help="tangent Y axis (default: opengl for Unity 2D URP)")
    s.add_argument("--micro-strength", type=float, default=0.35, help="intra-part luminance micro-relief weight (default: 0.35)")
    s.add_argument("--quantize", type=int, default=0, help="optional stepped normal facet quantization levels (0 = smooth)")
    s.add_argument("--workspace-root", help="optional trusted workspace root directory")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_normal_map)

    s = sub.add_parser("showcase", help="build multi-clip hero-Frame-0 showcase GIF and contact sheet")
    s.add_argument("targets", nargs="+", help="spec.json files or animation/character directories")
    s.add_argument("-o", "--out", required=True, help="output directory for <name>.gif and <name>_contact.png")
    s.add_argument("--name", default="showcase", help="output filename stem (default: showcase)")
    s.add_argument("--title", help="optional HUD header title")
    s.add_argument("--scale", type=int, default=3, help="nearest-neighbor upscale factor (default: 3)")
    s.add_argument("--bg", default="#14141E", help="viewport background hex color (default: #14141E)")
    s.add_argument("--normal-side-by-side", action="store_true", help="render diffuse and tangent normal map side by side")
    s.add_argument("--verify", action="store_true", help="verify Frame 0 renders a hero sprite (fails on blank/title cards)")
    s.add_argument("--workspace-root", help="trusted workspace root directory")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_showcase)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except BrokenPipeError:  # e.g. `pixelsmith ... | head`: not an error worth a traceback
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return 0
    except (GridError, PatchError, SpecError, briefmod.BriefError, ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
