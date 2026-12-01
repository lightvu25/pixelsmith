"""Animation specs: resolve frames from a master via patches, then export.

A spec is a small JSON file (see ``pixelsmith anim new``). Every frame is built
from a base frame plus a patch, so the character, palette and proportions stay
identical across frames and only the intended pixels change.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import __version__
from .grid import Grid, GridError, load_grid
from .palette import to_hex
from .patch import PatchError, apply_patch

DEFAULT_CHECKS = {
    "max_changed_ratio": 0.45,  # changed pixels / opaque area between neighbouring frames
    "silhouette_tolerance": 0.25,  # allowed area change relative to frame 0
    "baseline_tolerance": 0,  # px the lowest opaque row may move (anchor: bottom)
    "centroid_tolerance": 1.5,  # px the horizontal centre of mass may drift
    "seam_factor": 1.5,  # loop seam vs average step before warning
}


class SpecError(ValueError):
    pass


@dataclass
class FrameSpec:
    id: str
    base: Optional[str] = None
    patch: Optional[str] = None
    grid: Optional[str] = None
    duration_ms: int = 100
    events: List[str] = field(default_factory=list)
    note: str = ""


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

    @property
    def dir(self) -> Path:
        return self.path.parent

    def check(self, key: str) -> float:
        return float(self.checks.get(key, DEFAULT_CHECKS[key]))


@dataclass
class ResolvedFrame:
    spec: FrameSpec
    grid: Grid
    changed_vs_base: int
    empty_patch: bool  # frame has a patch file with no commands (an unfilled stub)


def load_spec(path: str) -> AnimSpec:
    p = Path(path)
    if p.is_dir():
        p = p / "spec.json"
    if not p.exists():
        raise SpecError(f"spec not found: {p}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SpecError(f"{p}: invalid JSON ({exc})") from exc
    for key in ("name", "master", "frames"):
        if key not in raw:
            raise SpecError(f"{p}: missing required field {key!r}")
    if not raw["frames"]:
        raise SpecError(f"{p}: 'frames' is empty")
    default_ms = int(raw.get("duration_ms", 100))
    frames: List[FrameSpec] = []
    seen = set()
    for k, f in enumerate(raw["frames"]):
        fid = str(f.get("id", f"f{k}"))
        if fid in seen:
            raise SpecError(f"{p}: duplicate frame id {fid!r}")
        seen.add(fid)
        if not (f.get("base") or f.get("grid")):
            raise SpecError(f"{p}: frame {fid!r} needs 'base' (master or an earlier frame id) or 'grid'")
        frames.append(
            FrameSpec(
                id=fid,
                base=f.get("base"),
                patch=f.get("patch"),
                grid=f.get("grid"),
                duration_ms=int(f.get("duration_ms", default_ms)),
                events=list(f.get("events", [])),
                note=str(f.get("note", "")),
            )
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
        checks={k: float(v) for k, v in raw.get("checks", {}).items()},
    )
    for k in spec.checks:
        if k not in DEFAULT_CHECKS:
            raise SpecError(f"{p}: unknown check {k!r}; valid: {', '.join(DEFAULT_CHECKS)}")
    return spec


def resolve_frames(spec: AnimSpec) -> List[ResolvedFrame]:
    master_path = (spec.dir / spec.master).resolve()
    try:
        master = load_grid(str(master_path))
    except GridError as exc:
        raise SpecError(f"master {spec.master!r}: {exc}") from exc
    by_id: Dict[str, Grid] = {"master": master}
    out: List[ResolvedFrame] = []
    for fs in spec.frames:
        empty = False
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
        else:
            if fs.base not in by_id:
                raise SpecError(
                    f"frame {fs.id!r}: base {fs.base!r} is not 'master' or an earlier frame id "
                    f"(known: {', '.join(by_id)})"
                )
            base_grid = by_id[fs.base]
            if fs.patch:
                patch_path = spec.dir / fs.patch
                if not patch_path.exists():
                    raise SpecError(f"frame {fs.id!r}: patch file not found: {fs.patch}")
                try:
                    res = apply_patch(base_grid, patch_path.read_text(encoding="utf-8"))
                except PatchError as exc:
                    raise SpecError(f"frame {fs.id!r} ({fs.patch}): {exc}") from exc
                grid, changed = res.grid, res.changed_pixels
                empty = res.commands == 0
            else:
                grid, changed = base_grid.copy(), 0
        by_id[fs.id] = grid
        out.append(ResolvedFrame(fs, grid, changed, empty))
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


def write_gif(frames: List[ResolvedFrame], path: Path, scale: int, loop: bool) -> None:
    ims = [_gif_frame(f.grid, scale) for f in frames]
    kwargs = dict(
        save_all=True,
        append_images=ims[1:],
        duration=[f.spec.duration_ms for f in frames],
        disposal=2,
        transparency=len(frames[0].grid.palette),
    )
    if loop:
        kwargs["loop"] = 0
    ims[0].save(path, format="GIF", **kwargs)


def _font() -> ImageFont.ImageFont:
    return ImageFont.load_default()


def write_contact_sheet(frames: List[ResolvedFrame], path: Path, scale: int) -> None:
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
    sheet.convert("RGB").save(path)


def write_diff_sheet(frames: List[ResolvedFrame], path: Path, scale: int) -> None:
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
    sheet.convert("RGB").save(path)


def write_sheet(frames: List[ResolvedFrame], path: Path, columns: Optional[int]) -> Tuple[int, int, int]:
    g0 = frames[0].grid
    cols = columns or len(frames)
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * g0.width, rows * g0.height), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        sheet.alpha_composite(f.grid.to_image(1), ((i % cols) * g0.width, (i // cols) * g0.height))
    sheet.save(path)
    return sheet.width, sheet.height, cols


def sheet_json(spec: AnimSpec, frames: List[ResolvedFrame], sheet_name: str, size: Tuple[int, int, int]) -> dict:
    g0 = frames[0].grid
    sw, sh, cols = size
    entries = []
    for i, f in enumerate(frames):
        x, y = (i % cols) * g0.width, (i // cols) * g0.height
        entries.append(
            {
                "filename": f"{spec.name} {i}",
                "frame": {"x": x, "y": y, "w": g0.width, "h": g0.height},
                "rotated": False,
                "trimmed": False,
                "spriteSourceSize": {"x": 0, "y": 0, "w": g0.width, "h": g0.height},
                "sourceSize": {"w": g0.width, "h": g0.height},
                "duration": f.spec.duration_ms,
            }
        )
    events = [{"frame": i, "name": e} for i, f in enumerate(frames) for e in f.spec.events]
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
            "pixelsmith": {
                "cellWidth": g0.width,
                "cellHeight": g0.height,
                "columns": cols,
                "ppu": spec.ppu,
                "pivot": spec.pivot,
                "loop": spec.loop,
                "events": events,
                "palette": [to_hex(c) for c in g0.palette],
            },
        },
    }


def build(spec_path: str, out_dir: Optional[str] = None, scale: Optional[int] = None, columns: Optional[int] = None) -> dict:
    """Resolve frames and write all outputs. Returns a summary with paths."""
    spec = load_spec(spec_path)
    frames = resolve_frames(spec)
    out = Path(out_dir) if out_dir else spec.dir / "out"
    (out / "frames").mkdir(parents=True, exist_ok=True)
    g0 = frames[0].grid
    sc = scale or _auto_scale(g0.width, g0.height)

    for i, f in enumerate(frames):
        f.grid.to_image(1).save(out / "frames" / f"{spec.name}_{i:02d}.png")
        (out / "frames" / f"{spec.name}_{i:02d}.pgrid").write_text(f.grid.to_text(), encoding="utf-8")
    sheet_png = out / f"{spec.name}.png"
    size = write_sheet(frames, sheet_png, columns)
    (out / f"{spec.name}.json").write_text(
        json.dumps(sheet_json(spec, frames, sheet_png.name, size), indent=2), encoding="utf-8"
    )
    write_gif(frames, out / f"{spec.name}.gif", sc, spec.loop)
    write_contact_sheet(frames, out / f"{spec.name}_contact.png", sc)
    write_diff_sheet(frames, out / f"{spec.name}_diff.png", sc)
    return {
        "name": spec.name,
        "frames": len(frames),
        "out_dir": str(out),
        "files": {
            "sheet": str(sheet_png),
            "json": str(out / f"{spec.name}.json"),
            "gif": str(out / f"{spec.name}.gif"),
            "contact": str(out / f"{spec.name}_contact.png"),
            "diff": str(out / f"{spec.name}_diff.png"),
            "frames_dir": str(out / "frames"),
        },
    }
