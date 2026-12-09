"""Palette helpers: presets, loading, extraction and perceptual matching."""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Sequence, Tuple

import numpy as np
from PIL import Image

RGB = Tuple[int, int, int]

# Characters used to address palette entries inside legacy text grids (`.pgrid`).
# '.' is always transparent, '~' is reserved for "keep" inside patches.
CHARSET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
MAX_COLORS = len(CHARSET)  # Legacy .pgrid limit (62)
MAX_INDEXED_COLORS = 255   # 8-bit indexed limit with index 0 reserved for transparency (256 total slots)

PRESETS = {
    "pico8": [
        "#000000", "#1d2b53", "#7e2553", "#008751", "#ab5236", "#5f574f",
        "#c2c3c7", "#fff1e8", "#ff004d", "#ffa300", "#ffec27", "#00e436",
        "#29adff", "#83769c", "#ff77a8", "#ffccaa",
    ],
    "sweetie16": [
        "#1a1c2c", "#5d275d", "#b13e53", "#ef7d57", "#ffcd75", "#a7f070",
        "#38b764", "#257179", "#29366f", "#3b5dc9", "#41a6f6", "#73eff7",
        "#f4f4f4", "#94b0c2", "#566c86", "#333c57",
    ],
    "gameboy": ["#0f380f", "#306230", "#8bac0f", "#9bbc0f"],
    "1bit": ["#000000", "#ffffff"],
}


def parse_hex(value: str) -> RGB:
    """Parse '#rrggbb', 'rrggbb' or '#rgb' into an (r, g, b) tuple."""
    s = value.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise ValueError(f"invalid hex color: {value!r}")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def to_hex(rgb: Sequence[int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(int(rgb[0]), int(rgb[1]), int(rgb[2]))


def _read_palette_file(path: Path) -> List[RGB]:
    colors: List[RGB] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#!", ";", "//")) or line.upper().startswith(("GIMP", "NAME", "COLUMNS")):
            continue
        # GIMP .gpl rows look like "255 0 0 Name"; .hex rows are plain hex.
        m = re.match(r"^(\d{1,3})\s+(\d{1,3})\s+(\d{1,3})\b", line)
        if m:
            colors.append(tuple(int(g) for g in m.groups()))  # type: ignore[arg-type]
            continue
        token = line.split()[0]
        try:
            colors.append(parse_hex(token))
        except ValueError:
            continue
    return colors


def load_palette(spec: str, *, max_colors: int | None = MAX_COLORS) -> List[RGB]:
    """Load a palette from a preset name, a file (.hex/.txt/.gpl) or 'a,b,c' hex list.

    `max_colors` defaults to `MAX_COLORS` (62) for legacy `.pgrid` compatibility; pass
    `max_colors=MAX_INDEXED_COLORS` (255) for indexed PNG/Aseprite or `None` for uncapped lists.
    """
    if spec.lower() in PRESETS:
        colors = [parse_hex(h) for h in PRESETS[spec.lower()]]
    elif Path(spec).exists():
        colors = _read_palette_file(Path(spec))
    elif "," in spec or spec.strip().startswith("#"):
        colors = [parse_hex(p) for p in spec.split(",") if p.strip()]
    else:
        raise ValueError(
            f"unknown palette {spec!r}: use a preset ({', '.join(PRESETS)}), "
            "a .hex/.gpl file, or a comma-separated list of hex colors"
        )
    seen = set()
    unique: List[RGB] = []
    for c in colors:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    if not unique:
        raise ValueError(f"palette {spec!r} contains no colors")
    if max_colors is not None and len(unique) > max_colors:
        raise ValueError(f"palette has {len(unique)} colors; the maximum is {max_colors}")
    return unique


def encode_indexed_png_bytes(
    indices: np.ndarray,
    palette: Sequence[RGB],
    *,
    transparent_index: int = 0,
) -> bytes:
    """Encode an `(H, W)` int16 index grid (`-1` transparent, `0..N-1` palette) as a true palettized `P`-mode PNG.

    Index 0 is reserved for transparency; opaque entry `k` maps to `k + 1` (up to 255 opaque colors).
    """
    import io

    if len(palette) > MAX_INDEXED_COLORS:
        raise ValueError(f"indexed PNG supports at most {MAX_INDEXED_COLORS} opaque colors (got {len(palette)})")
    arr = np.asarray(indices, dtype=np.int16)
    if arr.ndim != 2:
        raise ValueError(f"expected 2D index grid, got shape {arr.shape}")
    mapped = np.where(arr < 0, transparent_index, arr + 1).astype(np.uint8)
    img = Image.fromarray(mapped, mode="P")
    flat_pal: List[int] = [0, 0, 0]
    for r, g, b in palette:
        flat_pal.extend((int(r), int(g), int(b)))
    if len(flat_pal) < 256 * 3:
        flat_pal.extend([0] * (256 * 3 - len(flat_pal)))
    img.putpalette(flat_pal)
    buf = io.BytesIO()
    img.save(buf, format="PNG", transparency=transparent_index)
    return buf.getvalue()


def encode_rgba_png_bytes(rgba: np.ndarray) -> bytes:
    """Encode an `(H, W, 4)` uint8 RGBA array as a lossless 32-bit RGBA PNG (zero silent quantization)."""
    import io

    arr = np.asarray(rgba, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 4:
        raise ValueError(f"expected (H, W, 4) RGBA array, got shape {arr.shape}")
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGBA").save(buf, format="PNG")
    return buf.getvalue()


def indexed_to_rgba(indices: np.ndarray, palette: Sequence[RGB]) -> np.ndarray:
    """Convert `(H, W)` int16 index grid (`-1` transparent) + palette into `(H, W, 4)` uint8 RGBA."""
    arr = np.asarray(indices, dtype=np.int16)
    h, w = arr.shape
    out = np.zeros((h, w, 4), dtype=np.uint8)
    if not palette:
        return out
    lut = np.zeros((len(palette), 4), dtype=np.uint8)
    for i, (r, g, b) in enumerate(palette):
        lut[i] = (int(r), int(g), int(b), 255)
    mask = (arr >= 0) & (arr < len(palette))
    out[mask] = lut[arr[mask]]
    return out


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """Convert an (..., 3) array of sRGB 0-255 values to CIE Lab (D65)."""
    c = rgb.astype(np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array(
        [
            [0.4124564, 0.3575761, 0.1804375],
            [0.2126729, 0.7151522, 0.0721750],
            [0.0193339, 0.1191920, 0.9503041],
        ]
    )
    xyz = c @ m.T
    xyz = xyz / np.array([0.95047, 1.0, 1.08883])
    eps, kappa = 216.0 / 24389.0, 24389.0 / 27.0
    f = np.where(xyz > eps, np.cbrt(xyz), (kappa * xyz + 16.0) / 116.0)
    lab_l = 116.0 * f[..., 1] - 16.0
    lab_a = 500.0 * (f[..., 0] - f[..., 1])
    lab_b = 200.0 * (f[..., 1] - f[..., 2])
    return np.stack([lab_l, lab_a, lab_b], axis=-1)


def nearest_indices(pixels: np.ndarray, palette: Sequence[RGB]) -> np.ndarray:
    """Map an (N, 3) array of RGB values to the index of the nearest palette color (Lab)."""
    pal = np.asarray(palette, dtype=np.uint8).reshape(-1, 3)
    pal_lab = srgb_to_lab(pal)
    out = np.empty(len(pixels), dtype=np.int16)
    # Work on unique colors only: sprites have few of them.
    packed = (
        pixels[:, 0].astype(np.int64) << 16
        | pixels[:, 1].astype(np.int64) << 8
        | pixels[:, 2].astype(np.int64)
    )
    uniq, inverse = np.unique(packed, return_inverse=True)
    rgb = np.stack([(uniq >> 16) & 255, (uniq >> 8) & 255, uniq & 255], axis=-1)
    lab = srgb_to_lab(rgb)
    d = ((lab[:, None, :] - pal_lab[None, :, :]) ** 2).sum(-1)
    best = d.argmin(axis=1).astype(np.int16)
    out[:] = best[inverse]
    return out


def delta_e(a: RGB, b: RGB) -> float:
    la = srgb_to_lab(np.array(a, dtype=np.uint8))
    lb = srgb_to_lab(np.array(b, dtype=np.uint8))
    return float(np.sqrt(((la - lb) ** 2).sum()))


def _flat_mask(rgb: np.ndarray, opaque: np.ndarray, radius: int = 2, tol: int = 48) -> np.ndarray:
    """True where the (2r+1)^2 neighborhood's per-channel range stays within tol."""
    h, w = opaque.shape
    pad = radius
    padded = np.pad(rgb.astype(np.int16), ((pad, pad), (pad, pad), (0, 0)), mode="edge")
    lo = np.full((h, w, 3), 255, dtype=np.int16)
    hi = np.zeros((h, w, 3), dtype=np.int16)
    for dy in range(2 * pad + 1):
        for dx in range(2 * pad + 1):
            win = padded[dy : dy + h, dx : dx + w]
            lo = np.minimum(lo, win)
            hi = np.maximum(hi, win)
    return opaque & ((hi - lo).max(axis=-1) <= tol)


def extract_palette(img: Image.Image, n: int, alpha_threshold: int = 128) -> List[RGB]:
    """Suggest an n-color palette for an image (opaque pixels only), dark to light.

    Pixel art needs *distinct* colors, so this avoids median-cut (which splits big
    flat areas into near-duplicates). Instead it bins pixels coarsely, ranks bins
    by area, and greedily keeps a color only if it is perceptually far from the
    ones already chosen, relaxing the distance until n colors are found.
    Blur and noise produce rare in-between colors; ranking by area keeps them out.
    """
    arr = np.asarray(img.convert("RGBA"))
    mask = arr[..., 3] >= alpha_threshold
    if not mask.any():
        raise ValueError("image has no opaque pixels")
    opaque = arr[..., :3][mask]
    uniq = np.unique(opaque, axis=0)
    if len(uniq) <= n:
        # Already clean (few exact colors): keep every one, even tiny details.
        colors = [tuple(int(v) for v in row) for row in uniq]
    else:
        # Prefer flat pixels: blur and anti-aliasing live on edges, so sampling only
        # pixels whose 5x5 neighborhood barely varies keeps transition colors out.
        flat = _flat_mask(arr[..., :3], mask)
        if flat.sum() >= max(64, 0.15 * mask.sum()):
            opaque = arr[..., :3][flat]
        bins = (opaque // 16).astype(np.int64)
        keys = bins[:, 0] * 256 + bins[:, 1] * 16 + bins[:, 2]
        bin_ids, inverse, bin_counts = np.unique(keys, return_inverse=True, return_counts=True)
        sums = np.zeros((len(bin_ids), 3), dtype=np.float64)
        np.add.at(sums, inverse, opaque.astype(np.float64))
        means = sums / bin_counts[:, None]
        order = np.argsort(-bin_counts)
        means, bin_counts = means[order], bin_counts[order]
        lab = srgb_to_lab(means)
        chosen: List[int] = []
        for min_de in (30.0, 22.0, 16.0, 10.0, 5.0, 0.0):
            chosen = []
            for i in range(len(means)):
                if all(np.linalg.norm(lab[i] - lab[j]) >= min_de for j in chosen):
                    chosen.append(i)
                if len(chosen) == n:
                    break
            if len(chosen) == n:
                break
        colors = [tuple(int(round(v)) for v in means[i]) for i in chosen]
    colors.sort(key=lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])
    return colors  # type: ignore[return-value]
