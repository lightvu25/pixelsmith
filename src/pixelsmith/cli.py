"""Command line interface: `pixelsmith <command>`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from . import __version__
from .anim import SpecError, build, load_spec, resolve_frames
from .animlint import format_anim_report, lint_animation, lint_png_frames
from .clean import clean_image
from .grid import Grid, GridError, load_grid
from .lint import format_report, lint_grid
from .palette import PRESETS, extract_palette, load_palette, to_hex
from .patch import PatchError, apply_patch
from .templates import TEMPLATES, list_templates, scaffold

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


def _drop_ignored(report: dict, ignore: Optional[List[str]]) -> dict:
    """Remove findings whose code the user chose to ignore."""
    if ignore:
        report["findings"] = [f for f in report["findings"] if f["code"] not in set(ignore)]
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
    palette = load_palette(a.palette) if a.palette else _palette_from_style(style)
    size = a.size
    if size is None and a.scale is None and style.get("size") and a.use_style_size:
        size = tuple(style["size"])  # type: ignore[assignment]
    img = Image.open(a.image)
    grid, report = clean_image(
        img,
        palette=palette,
        colors=a.colors,
        size=size,
        scale=a.scale,
        despeckle=a.despeckle,
        remove_bg=a.remove_bg,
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
    spec = scaffold(a.name, a.template, a.master, a.out, a.frames, a.ppu)
    _print(f"wrote {Path(a.out) / 'spec.json'} with {len(spec['frames'])} frames; fill in the f1..f{len(spec['frames']) - 1}.patch stubs")
    return 0


def cmd_anim_templates(a: argparse.Namespace) -> int:
    for name in sorted(TEMPLATES):
        t = TEMPLATES[name]
        _print(f"{name} ({len(t['frames'])} frames): {t['description']}")
    _print("custom (N frames): blank template; pass --frames N")
    return 0


def cmd_anim_build(a: argparse.Namespace) -> int:
    summary = build(a.spec, a.out, a.scale, a.columns)
    _print(f"built {summary['frames']} frames -> {summary['out_dir']}")
    for k in ("gif", "contact", "diff", "sheet", "json"):
        _print(f"  {k}: {summary['files'][k]}")
    if a.lint:
        spec = load_spec(a.spec)
        rep = _drop_ignored(lint_animation(spec, resolve_frames(spec)), a.ignore)
        _print(format_anim_report(rep))
        warns = [f for f in rep["findings"] if f["level"] == "warn"]
        return 1 if (a.strict and warns) else 0
    return 0


def cmd_anim_lint(a: argparse.Namespace) -> int:
    spec = load_spec(a.spec)
    rep = _drop_ignored(lint_animation(spec, resolve_frames(spec)), a.ignore)
    _print(json.dumps(rep, indent=2) if a.json else format_anim_report(rep))
    warns = [f for f in rep["findings"] if f["level"] == "warn"]
    return 1 if (a.strict and warns) else 0


def cmd_anim_lint_frames(a: argparse.Namespace) -> int:
    paths: List[str] = []
    for item in a.frames:
        p = Path(item)
        if p.is_dir():
            paths.extend(str(x) for x in sorted(p.glob("*.png")))
        else:
            paths.append(str(p))
    rep = _drop_ignored(
        lint_png_frames(paths, loop=a.loop, anchor=a.anchor, root_motion=a.root_motion, duration_ms=a.duration_ms),
        a.ignore,
    )
    if a.json:
        _print(json.dumps(rep, indent=2))
    else:
        _print(format_anim_report(rep))
        _print(f"colors: {rep['metrics']['colors_total']} distinct across {rep['metrics']['frames']} frames")
    warns = [f for f in rep["findings"] if f["level"] == "warn"]
    return 1 if (a.strict and warns) else 0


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

    s = sub.add_parser("palette", help="palette helpers")
    ps = s.add_subparsers(dest="pcmd", required=True)
    x = ps.add_parser("list", help="list built-in presets")
    x.set_defaults(func=cmd_palette_list)
    x = ps.add_parser("extract", help="suggest a palette from an image")
    x.add_argument("image")
    x.add_argument("-n", type=int, default=8, help="number of colors")
    x.set_defaults(func=cmd_palette_extract)

    s = sub.add_parser("clean", help="turn a noisy image into a clean indexed sprite")
    s.add_argument("image")
    s.add_argument("-o", "--output", required=True, help=".pgrid or .png")
    s.add_argument("--palette", help="preset, .hex/.gpl file, or comma-separated hex (recommended)")
    s.add_argument("--colors", type=int, default=16, help="if no palette: extract this many")
    s.add_argument("--size", type=_parse_size, help="target sprite size, e.g. 32x32")
    s.add_argument("--scale", type=int, help="source pixels per sprite pixel")
    s.add_argument("--style", help="style.json (or its folder) supplying palette")
    s.add_argument("--use-style-size", action="store_true", help="also take the target size from the style file")
    s.add_argument("--despeckle", action="store_true",
                   help="recolor isolated pixels. Careful: one-pixel details (pupils, glints) are isolated "
                        "pixels too; prefer reviewing `lint` output and fixing real noise with a patch")
    s.add_argument("--core", type=float, default=0.5,
                   help="fraction of each block used for the color vote (default 0.5; 1.0 = whole block)")
    s.add_argument("--remove-bg", action="store_true", help="make the solid background (found from the corners) transparent")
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
    x.add_argument("--template", default="idle", choices=list_templates())
    x.add_argument("--master", required=True, help="the approved master sprite (.pgrid)")
    x.add_argument("--out", required=True, help="output folder for spec.json and patches")
    x.add_argument("--frames", type=int, help="frame count (custom template only)")
    x.add_argument("--ppu", type=int, default=16)
    x.set_defaults(func=cmd_anim_new)
    x = asub.add_parser("build", help="resolve frames, export sheet/gif/json, and lint")
    x.add_argument("spec")
    x.add_argument("-o", "--out", help="output folder (default: <spec dir>/out)")
    x.add_argument("--scale", type=int, help="preview scale (default: auto, about 256px)")
    x.add_argument("--columns", type=int, help="sprite sheet columns (default: one row)")
    x.add_argument("--no-lint", dest="lint", action="store_false")
    x.add_argument("--strict", action="store_true", help="exit 1 on lint warnings")
    x.add_argument("--ignore", action="append", metavar="CODE", help="ignore a finding code (repeatable), e.g. orphan-pixels")
    x.set_defaults(func=cmd_anim_build)
    x = asub.add_parser("lint", help="consistency checks across frames")
    x.add_argument("spec")
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.add_argument("--ignore", action="append", metavar="CODE", help="ignore a finding code (repeatable), e.g. orphan-pixels")
    x.set_defaults(func=cmd_anim_lint)
    x = asub.add_parser("lint-frames", help="check loose PNG frames (any tool or agent) for consistency")
    x.add_argument("frames", nargs="+", help="a folder of PNGs, or PNG files in order")
    x.add_argument("--no-loop", dest="loop", action="store_false", help="do not check the loop seam")
    x.add_argument("--anchor", choices=["bottom", "none"], default="bottom")
    x.add_argument("--root-motion", action="store_true", help="movement across the canvas is intended")
    x.add_argument("--duration-ms", type=int, default=100)
    x.add_argument("--json", action="store_true")
    x.add_argument("--strict", action="store_true")
    x.add_argument("--ignore", action="append", metavar="CODE", help="ignore a finding code (repeatable), e.g. orphan-pixels")
    x.set_defaults(func=cmd_anim_lint_frames)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (GridError, PatchError, SpecError, ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
