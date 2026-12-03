"""Patches: derive a new frame from an existing one with small, validated edits.

Frames are made by *patching* a base frame, never by redrawing, so the palette,
proportions and style carry over. Errors name the offending line so an agent
can fix a patch without guessing.

Commands (one per line, ``#`` starts a comment):

    at X,Y                   paste the pixel rows that follow (until a blank line)
    move X,Y,W,H by DX,DY    move a rectangle; the vacated area becomes transparent
    copy X,Y,W,H to X2,Y2    copy a rectangle to a new top-left corner
    shift DX,DY              move the whole frame (error if pixels would fall off)
    set X,Y C                set one pixel to palette char C ('.' = transparent)
    fill X,Y,W,H C           fill a rectangle
    replace A B              recolor every pixel of palette char A to B
    flip x                   mirror the frame horizontally

In pasted rows: '.' = transparent, '~' = keep what is already there, any palette
character = that color. Pasting and moving only overwrite with opaque pixels
('.' never erases), except `set`/`fill`, which write exactly what you give.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np

from .anatomy import PatchError, SpecError  # noqa: F401
from .grid import TRANSPARENT, Grid
from .palette import CHARSET

_INT = r"(-?\d+)"
_SEP = r"\s*,\s*"
_RE_AT = re.compile(rf"^at\s+{_INT}{_SEP}{_INT}$")
_RE_MOVE = re.compile(rf"^move\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+by\s+{_INT}{_SEP}{_INT}$")
_RE_COPY = re.compile(rf"^copy\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+to\s+{_INT}{_SEP}{_INT}$")
_RE_SHIFT = re.compile(rf"^shift\s+{_INT}{_SEP}{_INT}$")
_RE_SET = re.compile(rf"^set\s+{_INT}{_SEP}{_INT}\s+(\S)$")
_RE_FILL = re.compile(rf"^fill\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+(\S)$")
_RE_REPLACE = re.compile(r"^replace\s+(\S)\s+(\S)$")
_RE_FLIP = re.compile(r"^flip\s+x$")
_RE_ANAT_ONLY = re.compile(r"^(layer|own|move_part|move_segment|restore|expose)\b")
_RE_ROW = re.compile(r"^[0-9a-zA-Z.~]+$")


@dataclass
class PatchResult:
    grid: Grid
    changed_pixels: int
    commands: int


def _color(ch: str, palette_size: int, lineno: int, allow_keep: bool = False) -> int:
    if ch == ".":
        return TRANSPARENT
    if allow_keep and ch == "~":
        return -2
    pos = CHARSET.find(ch)
    if pos < 0 or pos >= palette_size:
        raise PatchError(
            f"line {lineno}: {ch!r} is not a palette color (palette has {palette_size}: {CHARSET[:palette_size]!r})"
        )
    return pos


def _check_rect(
    g: Grid, x: int, y: int, w: int, h: int, lineno: int, what: str, code: str = "rect-out-of-bounds"
) -> None:
    if w < 1 or h < 1:
        raise PatchError(f"line {lineno}: {what} has non-positive size {w}x{h}", code=code)
    if x < 0 or y < 0 or x + w > g.width or y + h > g.height:
        raise PatchError(
            f"line {lineno}: {what} ({x},{y},{w},{h}) is outside the {g.width}x{g.height} canvas",
            code=code,
        )


def _paste(
    g: Grid, block: np.ndarray, x: int, y: int, lineno: int, what: str, code: str = "rect-out-of-bounds"
) -> None:
    """Paste a block where -2 = keep, -1 = transparent (no-op), >=0 = color."""
    h, w = block.shape
    _check_rect(g, x, y, w, h, lineno, what, code=code)
    region = g.data[y : y + h, x : x + w]
    write = block >= 0
    region[write] = block[write]


def apply_patch(base: Grid, text: str) -> PatchResult:
    g = base.copy()
    n = len(g.palette)
    lines = text.split("\n")
    i = 0
    commands = 0
    while i < len(lines):
        lineno = i + 1
        raw = lines[i].rstrip("\r")
        cmd = raw.split("#", 1)[0].strip()
        i += 1
        if not cmd:
            continue

        m = _RE_AT.match(cmd)
        if m:
            x, y = int(m.group(1)), int(m.group(2))
            rows: List[str] = []
            while i < len(lines):
                row = lines[i].rstrip("\r").strip()
                if not row:
                    break
                if row.startswith("#"):
                    i += 1
                    continue
                if not _RE_ROW.match(row):
                    break  # next command (contains spaces, commas, etc.)
                rows.append(row)
                i += 1
            if not rows:
                raise PatchError(f"line {lineno}: 'at' has no pixel rows after it")
            width = len(rows[0])
            for k, row in enumerate(rows):
                if len(row) != width:
                    raise PatchError(
                        f"line {lineno}: pasted row {k} has length {len(row)}, expected {width} "
                        "(all rows in one block must have equal length)"
                    )
            block = np.array(
                [[_color(ch, n, lineno + 1 + k, allow_keep=True) for ch in row] for k, row in enumerate(rows)],
                dtype=np.int16,
            )
            _paste(g, block, x, y, lineno, "pasted block")
            commands += 1
            continue

        m = _RE_MOVE.match(cmd)
        if m:
            x, y, w, h, dx, dy = (int(v) for v in m.groups())
            _check_rect(g, x, y, w, h, lineno, "move source", code="rect-out-of-bounds")
            _check_rect(g, x + dx, y + dy, w, h, lineno, "move destination", code="move-out-of-bounds")
            block = g.data[y : y + h, x : x + w].copy()
            g.data[y : y + h, x : x + w] = TRANSPARENT
            _paste(g, block, x + dx, y + dy, lineno, "move destination", code="move-out-of-bounds")
            commands += 1
            continue

        m = _RE_COPY.match(cmd)
        if m:
            x, y, w, h, x2, y2 = (int(v) for v in m.groups())
            _check_rect(g, x, y, w, h, lineno, "copy source", code="rect-out-of-bounds")
            _check_rect(g, x2, y2, w, h, lineno, "copy destination", code="move-out-of-bounds")
            block = g.data[y : y + h, x : x + w].copy()
            _paste(g, block, x2, y2, lineno, "copy destination", code="move-out-of-bounds")
            commands += 1
            continue

        m = _RE_SHIFT.match(cmd)
        if m:
            dx, dy = int(m.group(1)), int(m.group(2))
            h, w = g.data.shape
            shifted = np.full_like(g.data, TRANSPARENT)
            ys, xs = np.nonzero(g.data >= 0)
            nys, nxs = ys + dy, xs + dx
            ok = (nys >= 0) & (nys < h) & (nxs >= 0) & (nxs < w)
            if not ok.all():
                raise PatchError(
                    f"line {lineno}: shift {dx},{dy} would push {int((~ok).sum())} opaque pixel(s) off the canvas"
                )
            shifted[nys, nxs] = g.data[ys, xs]
            g.data = shifted
            commands += 1
            continue

        m = _RE_SET.match(cmd)
        if m:
            x, y = int(m.group(1)), int(m.group(2))
            _check_rect(g, x, y, 1, 1, lineno, "set")
            g.data[y, x] = _color(m.group(3), n, lineno)
            commands += 1
            continue

        m = _RE_FILL.match(cmd)
        if m:
            x, y, w, h = (int(v) for v in m.groups()[:4])
            _check_rect(g, x, y, w, h, lineno, "fill")
            g.data[y : y + h, x : x + w] = _color(m.group(5), n, lineno)
            commands += 1
            continue

        m = _RE_REPLACE.match(cmd)
        if m:
            a = _color(m.group(1), n, lineno)
            b = _color(m.group(2), n, lineno)
            if a == TRANSPARENT:
                raise PatchError(f"line {lineno}: replace cannot take '.' as the source color")
            g.data[g.data == a] = b
            commands += 1
            continue

        if _RE_FLIP.match(cmd):
            g.data = g.data[:, ::-1].copy()
            commands += 1
            continue

        if _RE_ANAT_ONLY.match(cmd):
            op = cmd.split()[0]
            raise PatchError(
                f"line {lineno}: {op!r} requires an anatomy/layers spec (`spec.json` with 'anatomy' or 'layers'); "
                "use `pixelsmith anim build` or `pixelsmith anim lint` instead of standalone `pixelsmith patch`.",
                code="invalid-patch-syntax",
            )

        raise PatchError(
            f"line {lineno}: unrecognized command {cmd!r}. Valid: at, move, copy, shift, set, fill, replace, flip x. "
            "(If this was meant as pixel rows, put a blank line before the block ends and check characters.)"
        )

    changed = int((g.data != base.data).sum())
    return PatchResult(g, changed, commands)
