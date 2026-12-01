"""Indexed sprite grids and the compact `.pgrid` text format.

A grid is a 2-D array of palette indices (``-1`` = transparent). The text
form uses one character per pixel, which is cheap for an LLM to read and to
patch, and makes it impossible to use an off-palette color.

    pixelsmith-grid v1
    size 4x3
    palette
    . transparent
    0 #1a1c2c
    1 #38b764
    ---
    .00.
    0110
    .00.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .palette import CHARSET, MAX_COLORS, RGB, nearest_indices, parse_hex, to_hex

HEADER = "pixelsmith-grid v1"
TRANSPARENT = -1


class GridError(ValueError):
    """Raised for malformed grids."""


@dataclass
class Grid:
    data: np.ndarray  # (H, W) int16, -1 transparent
    palette: List[RGB]

    # ------------------------------------------------------------------ basics
    @property
    def width(self) -> int:
        return int(self.data.shape[1])

    @property
    def height(self) -> int:
        return int(self.data.shape[0])

    def copy(self) -> "Grid":
        return Grid(self.data.copy(), list(self.palette))

    @classmethod
    def blank(cls, width: int, height: int, palette: Sequence[RGB]) -> "Grid":
        return cls(np.full((height, width), TRANSPARENT, dtype=np.int16), list(palette))

    def opaque_mask(self) -> np.ndarray:
        return self.data >= 0

    def equals(self, other: "Grid") -> bool:
        return self.data.shape == other.data.shape and bool((self.data == other.data).all())

    # ------------------------------------------------------------------- image
    @classmethod
    def from_image(
        cls,
        img: Image.Image,
        palette: Optional[Sequence[RGB]] = None,
        alpha_threshold: int = 128,
    ) -> "Grid":
        """Build a grid from an image that is already at sprite resolution.

        With no palette, the image's exact colors become the palette (sorted
        dark to light) and must number at most 62. With a palette, each pixel
        snaps to the nearest entry (Lab distance).
        """
        arr = np.asarray(img.convert("RGBA"))
        h, w = arr.shape[:2]
        opaque = arr[..., 3] >= alpha_threshold
        rgb = arr[..., :3]
        if palette is None:
            colors = np.unique(rgb[opaque], axis=0) if opaque.any() else np.zeros((0, 3), np.uint8)
            if len(colors) > MAX_COLORS:
                raise GridError(
                    f"image has {len(colors)} distinct colors (max {MAX_COLORS}). "
                    "Run `pixelsmith clean` with --palette or --colors first."
                )
            pal = [tuple(int(v) for v in c) for c in colors]
            pal.sort(key=lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])
            palette = pal  # type: ignore[assignment]
        data = np.full((h, w), TRANSPARENT, dtype=np.int16)
        if opaque.any() and len(palette) > 0:
            data[opaque] = nearest_indices(rgb[opaque], palette)
        return cls(data, list(palette))  # type: ignore[arg-type]

    def to_image(self, scale: int = 1) -> Image.Image:
        h, w = self.data.shape
        out = np.zeros((h, w, 4), dtype=np.uint8)
        if self.palette:
            lut = np.array(self.palette, dtype=np.uint8)
            mask = self.data >= 0
            out[mask, :3] = lut[self.data[mask]]
            out[mask, 3] = 255
        img = Image.fromarray(out, "RGBA")
        if scale > 1:
            img = img.resize((w * scale, h * scale), Image.Resampling.NEAREST)
        return img

    # -------------------------------------------------------------------- text
    def to_text(self) -> str:
        if len(self.palette) > MAX_COLORS:
            raise GridError(f"palette has {len(self.palette)} colors (max {MAX_COLORS})")
        lines = [HEADER, f"size {self.width}x{self.height}", "palette", ". transparent"]
        for i, c in enumerate(self.palette):
            lines.append(f"{CHARSET[i]} {to_hex(c)}")
        lines.append("---")
        lines.extend(self.row_strings())
        return "\n".join(lines) + "\n"

    def row_strings(self) -> List[str]:
        return [
            "".join("." if v < 0 else CHARSET[v] for v in row) for row in self.data.tolist()
        ]

    @classmethod
    def from_text(cls, text: str) -> "Grid":
        lines = [ln.rstrip("\r") for ln in text.split("\n")]
        i = 0
        while i < len(lines) and not lines[i].strip():
            i += 1
        if i >= len(lines) or lines[i].strip() != HEADER:
            raise GridError(f"first line must be {HEADER!r}")
        i += 1
        size: Optional[Tuple[int, int]] = None
        palette: List[RGB] = []
        in_palette = False
        sep = None
        for j in range(i, len(lines)):
            s = lines[j].strip()
            if s == "---":
                sep = j
                break
            if not s or s.startswith("#"):
                continue
            if s.startswith("size "):
                try:
                    w, h = s[5:].lower().split("x")
                    size = (int(w), int(h))
                except ValueError as exc:
                    raise GridError(f"bad size line: {s!r}") from exc
            elif s == "palette":
                in_palette = True
            elif in_palette:
                parts = s.split()
                if len(parts) != 2:
                    raise GridError(f"bad palette line: {s!r}")
                ch, val = parts
                if ch == ".":
                    continue
                if ch != CHARSET[len(palette)]:
                    raise GridError(
                        f"palette entries must be in order; expected {CHARSET[len(palette)]!r}, got {ch!r}"
                    )
                palette.append(parse_hex(val))
        if sep is None:
            raise GridError("missing '---' separator before pixel rows")
        rows = [ln.strip() for ln in lines[sep + 1 :] if ln.strip() and not ln.strip().startswith("#")]
        if not rows:
            raise GridError("grid has no pixel rows")
        width = len(rows[0])
        lookup = {ch: k for k, ch in enumerate(CHARSET[: len(palette)])}
        lookup["."] = TRANSPARENT
        data = np.empty((len(rows), width), dtype=np.int16)
        for y, row in enumerate(rows):
            if len(row) != width:
                raise GridError(f"row {y} has length {len(row)}, expected {width}")
            for x, ch in enumerate(row):
                if ch not in lookup:
                    raise GridError(f"row {y} col {x}: {ch!r} is not in the palette")
                data[y, x] = lookup[ch]
        if size is not None and size != (width, len(rows)):
            raise GridError(f"header says size {size[0]}x{size[1]} but rows are {width}x{len(rows)}")
        return cls(data, palette)

    # --------------------------------------------------------------------- io
    def save(self, path: str, scale: int = 1) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix.lower() in (".pgrid", ".txt"):
            p.write_text(self.to_text(), encoding="utf-8")
        else:
            self.to_image(scale).save(p)

    # ---------------------------------------------------------------- measures
    def bbox(self) -> Optional[Tuple[int, int, int, int]]:
        """Return (x0, y0, x1, y1) inclusive of opaque pixels, or None if empty."""
        ys, xs = np.nonzero(self.data >= 0)
        if len(xs) == 0:
            return None
        return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())

    def region_text(self, x: int, y: int, w: int, h: int) -> str:
        """Render a window of the grid with coordinate rulers (for agents)."""
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.width, x + w), min(self.height, y + h)
        if x0 >= x1 or y0 >= y1:
            raise GridError("region is outside the grid")
        rows = self.row_strings()
        digits = max(2, len(str(y1 - 1)))
        pad = " " * (digits + 1)
        tens = "".join(str((cx // 10) % 10) if cx % 10 == 0 else " " for cx in range(x0, x1))
        ones = "".join(str(cx % 10) for cx in range(x0, x1))
        out = [pad + tens, pad + ones]
        for cy in range(y0, y1):
            out.append(f"{cy:>{digits}} {rows[cy][x0:x1]}")
        return "\n".join(out)


def load_grid(path: str, palette: Optional[Sequence[RGB]] = None) -> Grid:
    """Load a grid from `.pgrid` text or from a sprite-resolution image."""
    p = Path(path)
    if not p.exists():
        raise GridError(f"file not found: {path}")
    if p.suffix.lower() in (".pgrid", ".txt"):
        return Grid.from_text(p.read_text(encoding="utf-8"))
    return Grid.from_image(Image.open(p), palette)
