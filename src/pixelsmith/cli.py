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
from . import brief as briefmod
from .anatomy import (
    AnatomyError,
    LockError,
    check_anatomy_f0,
    preview_anatomy,
    verify_anatomy_lock,
    write_anatomy_lock,
)
from .anim import SpecError, build, keys_only, load_spec, resolve_frames
from .animlint import format_anim_report, lint_animation, lint_png_frames, read_json_durations
from .clean import clean_image
from .export_layers import verify_standalone_manifest
from .grid import Grid, GridError, load_grid
from .layers import (
    LayerError,
    check_layers_f0,
    preview_layers,
    propose_layers,
    verify_isolated_layer_replay,
)
from .lint import format_report, lint_grid
from .palette import PRESETS, extract_palette, load_palette, to_hex
from .patch import PatchError, apply_patch
from .retime import CURVES, retime
from .templates import STYLE_HELP, TEMPLATES, list_templates, scaffold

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


def cmd_clean(a: argparse.Namespace) -> int:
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
    rep = _drop_ignored(lint_grid(g), a.ignore)
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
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
    b = briefmod.effective(briefmod.apply_style(briefmod.load_brief(a.brief), st)) if a.brief else None
    anim = b["animation"] if b else {}
    template = a.template or anim.get("type") or "idle"
    style = a.style or anim.get("style") or "smooth"
    playback = a.playback or (anim.get("playback") if b else None)
    frames = a.frames if a.frames is not None else anim.get("frames")
    inbetweens = a.inbetweens if a.inbetweens is not None else (anim.get("inbetweens") if style == "smooth" else None)
    ppu = a.ppu or (b["general"].get("ppu") if b else None) or (int(st["ppu"]) if st and st.get("ppu") else None) or 16
    fps = anim.get("fps") if b else None
    anchor = "none" if (b and b["guidance"].get("camera_view") == "top-down") else None
    if template != "custom":
        frames = None  # fixed by the template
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
    )
    keys = sum(1 for f in spec["frames"] if f["kind"] == "key")
    between = len(spec["frames"]) - keys
    fps_note = f" (constant {fps} fps: disabled uniform-timing and no-ease checks)" if fps else ""
    _print(
        f"wrote {Path(a.out) / 'spec.json'}: {template}, {style} style, {keys} key frames"
        + (f" + {between} in-betweens" if between else "")
        + f"{fps_note}. Fill the {len(spec['frames']) - 1} patch stubs (keys first, then in-betweens)."
    )
    return 0


def cmd_anim_templates(a: argparse.Namespace) -> int:
    for name in sorted(TEMPLATES):
        t = TEMPLATES[name]
        _print(f"{name} ({len(t['frames'])} frames): {t['description']}")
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


def cmd_anim_build(a: argparse.Namespace) -> int:
    hide_layers = list(a.hide_layers) if getattr(a, "hide_layers", None) else None
    summary = build(
        a.spec,
        a.out,
        a.scale,
        a.columns,
        only_keys=a.keys_only,
        workspace_root=a.workspace_root,
        require_lock=a.require_lock,
        hide_layers=hide_layers,
    )
    kind = "key frames (sketch pass)" if a.keys_only else "frames"
    _print(f"built {summary['frames']} {kind} -> {summary['out_dir']}")
    for k in ("gif", "contact", "diff", "sheet", "json", "manifest", "layers_dir"):
        if summary["files"].get(k):
            extra = (
                f" (pingpong preview, {summary['gif_frames']} frames)"
                if k == "gif" and summary.get("gif_frames") and summary["gif_frames"] != summary["frames"]
                else ""
            )
            _print(f"  {k}: {summary['files'][k]}{extra}")
    if summary.get("hidden_out_dir"):
        _print(f"  hidden: {summary['hidden_out_dir']}")
    if a.lint:
        spec = load_spec(a.spec, workspace_root=a.workspace_root)
        resolved = resolve_frames(spec)
        lint_frames = keys_only(resolved) if a.keys_only else resolved
        lint_spec = dataclasses.replace(spec, style="sketch") if a.keys_only else spec
        rep = lint_animation(lint_spec, lint_frames)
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
    if a.require_lock:
        verify_anatomy_lock(a.spec, workspace_root=a.workspace_root)
    spec = load_spec(a.spec, workspace_root=a.workspace_root)
    resolved = resolve_frames(spec)
    rep = lint_animation(spec, resolved)
    if getattr(a, "hide_layers", None):
        if spec.layers_spec is None:
            raise SpecError("--hide-layer requires layers.json in spec.json", code="invalid-spec-field")
        _iso, replay_findings = verify_isolated_layer_replay(spec, resolved, a.hide_layers)
        rep["findings"].extend(replay_findings)
    rep = _drop_ignored(rep, a.ignore)
    _print(json.dumps(rep, indent=2) if a.json else format_anim_report(rep))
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
    _print(briefmod.render_ask(brief, required_only=a.required_only))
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
    x.add_argument("--inbetweens", type=int, help="in-betweens per gap, smooth style only (default 1)")
    x.add_argument("--brief", help="brief.json to take type, style, playback, fps, camera and ppu from")
    x.add_argument("--style-file", help="style.json (or folder) supplying fallback ppu")
    x.add_argument("--master", required=True, help="the approved master sprite (.pgrid)")
    x.add_argument("--out", required=True, help="output folder for spec.json and patches")
    x.add_argument("--frames", type=int, help="frame count (custom template only)")
    x.add_argument("--ppu", type=int, help="Unity pixels per unit (default: from --brief, else 16)")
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
    x.add_argument("--workspace-root", help="trusted workspace root directory for containment checks")
    x.add_argument("--hide-layer", dest="hide_layers", action="append", metavar="LAYER_ID", help="verify & render isolated replay with LAYER_ID hidden (repeatable)")
    x.add_argument("--ignore", action="append", metavar="CODE", help="ignore a finding code (repeatable), e.g. orphan-pixels")
    x.set_defaults(func=cmd_anim_build)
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
    x = asub.add_parser("lint", help="consistency checks across frames")
    x.add_argument("spec")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.add_argument("--require-lock", action="store_true", help="require valid anatomy.lock.json (non-ignorable)")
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
