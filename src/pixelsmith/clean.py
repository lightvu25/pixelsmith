"""Turn a noisy, high-resolution image into a clean indexed pixel grid.

Pipeline: snap every source pixel to the palette -> find the "fake pixel"
size (or take a target size) -> downscale by dominant-color vote per block ->
optionally remove orphan pixels. All steps are deterministic, so agents spend
tokens on art decisions instead of pixel pushing.
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .grid import TRANSPARENT, Grid, GridError
from .palette import RGB, extract_palette, nearest_indices


def quantize_to_indices(
    img: Image.Image, palette: Sequence[RGB], alpha_threshold: int = 128
) -> np.ndarray:
    """Snap each pixel to the nearest palette entry. Transparent pixels become -1."""
    arr = np.asarray(img.convert("RGBA"))
    idx = np.full(arr.shape[:2], TRANSPARENT, dtype=np.int16)
    opaque = arr[..., 3] >= alpha_threshold
    if opaque.any():
        idx[opaque] = nearest_indices(arr[..., :3][opaque], palette)
    return idx


def _counts_in_bounds(idx: np.ndarray, n_colors: int, y0: np.ndarray, y1: np.ndarray,
                      x0: np.ndarray, x1: np.ndarray) -> np.ndarray:
    """Per-block color counts for blocks [y0:y1, x0:x1], via integral images.

    y0/y1 have one entry per block row and x0/x1 one per block column. Returns an
    array of shape (n_colors + 1, rows, cols); the last plane counts transparent pixels.
    """
    h, w = idx.shape
    counts = np.zeros((n_colors + 1, len(y0), len(x0)), dtype=np.int32)
    for k in range(n_colors + 1):
        plane = (idx == (k if k < n_colors else TRANSPARENT)).astype(np.int32)
        integral = np.zeros((h + 1, w + 1), dtype=np.int32)
        integral[1:, 1:] = plane.cumsum(0).cumsum(1)
        a, b = y0[:, None], y1[:, None]
        c, d = x0[None, :], x1[None, :]
        counts[k] = integral[b, d] - integral[a, d] - integral[b, c] + integral[a, c]
    return counts


def _block_counts(idx: np.ndarray, n_colors: int, ys: np.ndarray, xs: np.ndarray) -> np.ndarray:
    """Counts over whole blocks whose edges are ys (rows) and xs (columns)."""
    return _counts_in_bounds(idx, n_colors, ys[:-1], ys[1:], xs[:-1], xs[1:])


def downscale_vote(idx: np.ndarray, n_colors: int, out_w: int, out_h: int, core: float = 0.5) -> np.ndarray:
    """Downscale an index map to (out_h, out_w) by dominant-color vote per block.

    A block becomes transparent when more than half of it is transparent;
    otherwise the most frequent opaque color wins. No new colors can appear.

    Blur and anti-aliasing smear color across block edges, and a 1-pixel detail
    (a pupil, a glint) can end up mostly blended. So the vote uses only the
    central ``core`` fraction of each block (default 50% of its width and height),
    where the original color is still pure. Use core=1.0 to vote over whole blocks.
    """
    h, w = idx.shape
    if out_w < 1 or out_h < 1 or out_w > w or out_h > h:
        raise GridError(f"target size {out_w}x{out_h} must be between 1x1 and the source {w}x{h}")
    if not 0.0 < core <= 1.0:
        raise GridError("core must be in (0, 1]")
    ys = np.linspace(0, h, out_h + 1).round().astype(np.int64)
    xs = np.linspace(0, w, out_w + 1).round().astype(np.int64)
    full = _block_counts(idx, n_colors, ys, xs)
    transparent = full[n_colors] * 2 > full.sum(axis=0)
    counts = full
    if core < 1.0:
        def inset(edges: np.ndarray):
            size = edges[1:] - edges[:-1]
            pad = np.floor(size * (1.0 - core) / 2.0).astype(np.int64)
            lo, hi = edges[:-1] + pad, edges[1:] - pad
            bad = hi <= lo  # block too small to shrink: use all of it
            return np.where(bad, edges[:-1], lo), np.where(bad, edges[1:], hi)

        ylo, yhi = inset(ys)
        xlo, xhi = inset(xs)
        center = _counts_in_bounds(idx, n_colors, ylo, yhi, xlo, xhi)
        has_color = center[:n_colors].sum(axis=0) > 0
        counts = np.where(has_color[None, :, :], center, full)
    best = counts[:n_colors].argmax(axis=0).astype(np.int16)
    return np.where(transparent, TRANSPARENT, best).astype(np.int16)


def detect_scale(idx: np.ndarray, n_colors: int, max_scale: int = 48, threshold: float = 0.9) -> Optional[int]:
    """Find the largest integer block size where blocks are (almost) single-colored.

    Works on a palette-snapped index map. Uses one integral image per present color
    (O(C_present * H * W) total instead of rebuilding per scale) and evaluates both
    global purity and *active-block purity* (blocks that are impure or border a
    different dominant color) so large flat sky/ground bands on high-resolution scenes
    cannot mask detail loss at oversized block scales. Returns None when no grid is
    found; pass an explicit size instead.
    """
    h, w = idx.shape
    scales = [s for s in range(2, max_scale + 1) if min(h // s, w // s) >= 4]
    if not scales:
        return None

    uniq = np.unique(idx)
    max_blk = {s: np.zeros((h // s, w // s), dtype=np.int32) for s in scales}
    dom_col = {s: np.full((h // s, w // s), TRANSPARENT, dtype=np.int16) for s in scales}
    integral = np.zeros((h + 1, w + 1), dtype=np.int32)

    for k in uniq:
        plane = (idx == k).astype(np.int32)
        np.cumsum(plane, axis=0, out=integral[1:, 1:])
        np.cumsum(integral[1:, 1:], axis=1, out=integral[1:, 1:])
        k_val = int(k)
        for s in scales:
            nby, nbx = h // s, w // s
            ys = np.arange(0, nby * s + 1, s)
            xs = np.arange(0, nbx * s + 1, s)
            blk = (
                integral[ys[1:, None], xs[None, 1:]]
                - integral[ys[:-1, None], xs[None, 1:]]
                - integral[ys[1:, None], xs[None, :-1]]
                + integral[ys[:-1, None], xs[None, :-1]]
            )
            better = blk > max_blk[s]
            max_blk[s] = np.where(better, blk, max_blk[s])
            dom_col[s] = np.where(better, k_val, dom_col[s])

    # Require active-block purity AND grid-aligned edge capture so large flat bands
    # (even when band boundaries fall on coarse multiples) cannot mask detail loss.
    v_cnt = (idx[:, 1:] != idx[:, :-1]).sum(axis=0)
    h_cnt = (idx[1:, :] != idx[:-1, :]).sum(axis=1)
    vx = np.arange(1, w)
    hy = np.arange(1, h)
    tot_edges = float(v_cnt.sum() + h_cnt.sum())

    active_threshold = max(0.0, float(threshold) - 0.05)
    best: Optional[int] = None
    for s in scales:
        nby, nbx = h // s, w // s
        mb = max_blk[s]
        dc = dom_col[s]
        purity = float(mb.sum()) / float(nby * nbx * s * s)
        if purity < threshold:
            continue
        active = mb < (s * s)
        if nby > 1:
            diff_v = dc[1:, :] != dc[:-1, :]
            active[1:, :] |= diff_v
            active[:-1, :] |= diff_v
        if nbx > 1:
            diff_h = dc[:, 1:] != dc[:, :-1]
            active[:, 1:] |= diff_h
            active[:, :-1] |= diff_h
        act_n = int(active.sum())
        act_purity = float(mb[active].sum()) / float(act_n * s * s) if act_n > 0 else purity
        if act_purity < active_threshold:
            continue
        if tot_edges > 0.0:
            tol = min(2, s // 6)
            dv = np.minimum(vx % s, s - (vx % s))
            dh = np.minimum(hy % s, s - (hy % s))
            edge_cap = float(v_cnt[dv <= tol].sum() + h_cnt[dh <= tol].sum()) / tot_edges
            if edge_cap < 0.62:
                continue
        best = s
    return best


def remove_orphans(data: np.ndarray) -> Tuple[np.ndarray, int]:
    """Recolor opaque pixels that have no same-color 8-neighbor.

    An orphan takes the most common color among its opaque neighbors. Pixels
    with no opaque neighbors at all are left alone. Returns (data, count).
    """
    h, w = data.shape
    out = data.copy()
    padded = np.full((h + 2, w + 2), TRANSPARENT, dtype=np.int16)
    padded[1:-1, 1:-1] = data
    shifts = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0)]
    neigh = [padded[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w] for dy, dx in shifts]
    has_same = np.zeros((h, w), dtype=bool)
    for n in neigh:
        has_same |= n == data
    orphans = (data >= 0) & ~has_same
    count = 0
    for y, x in zip(*np.nonzero(orphans)):
        vals = [int(n[y, x]) for n in neigh if n[y, x] >= 0]
        if not vals:
            continue
        out[y, x] = max(set(vals), key=vals.count)
        count += 1
    return out, count


def background_mask(img: Image.Image, tol: int = 40, proxy: int = 256) -> Optional[np.ndarray]:
    """Mask of background pixels connected to the image border, or None if none found.

    The background color is taken from the corners (at least two must agree).
    Only regions *connected to the border* are removed, so a white eye inside a
    sprite survives even when the background is white. The flood fill runs on a
    downscaled proxy for speed, then the mask is scaled back up.
    """
    rgba = img.convert("RGBA")
    w, h = rgba.size
    scale = min(1.0, proxy / max(w, h))
    pw, ph = max(2, round(w * scale)), max(2, round(h * scale))
    small = np.asarray(rgba.resize((pw, ph), Image.Resampling.NEAREST)).astype(np.int16)
    rgb, alpha = small[..., :3], small[..., 3]
    corners = [rgb[0, 0], rgb[0, -1], rgb[-1, 0], rgb[-1, -1]]
    best: List[np.ndarray] = []
    for c in corners:
        group = [d for d in corners if np.abs(d - c).max() <= tol]
        if len(group) > len(best):
            best = group
    if len(best) < 2:
        return None
    bg = np.median(np.stack(best), axis=0)
    cand = (alpha < 128) | (np.abs(rgb - bg).max(axis=-1) <= tol)
    reach = np.zeros_like(cand)
    reach[0, :] = cand[0, :]
    reach[-1, :] |= cand[-1, :]
    reach[:, 0] |= cand[:, 0]
    reach[:, -1] |= cand[:, -1]
    while True:
        grown = reach.copy()
        grown[1:, :] |= reach[:-1, :]
        grown[:-1, :] |= reach[1:, :]
        grown[:, 1:] |= reach[:, :-1]
        grown[:, :-1] |= reach[:, 1:]
        grown &= cand
        if (grown == reach).all():
            break
        reach = grown
    if not reach.any():
        return None
    mask_img = Image.fromarray((reach * 255).astype(np.uint8), "L").resize((w, h), Image.Resampling.NEAREST)
    return np.asarray(mask_img) > 127


def clean_image(
    img: Image.Image,
    palette: Optional[Sequence[RGB]] = None,
    colors: int = 16,
    size: Optional[Tuple[int, int]] = None,
    scale: Optional[int] = None,
    despeckle: bool = False,
    alpha_threshold: int = 128,
    remove_bg: bool = False,
    bg_tolerance: int = 40,
    core: float = 0.5,
) -> Tuple[Grid, dict]:
    """Clean an image into a Grid. Returns (grid, report)."""
    img = img.convert("RGBA")
    background = None
    if remove_bg:
        mask = background_mask(img, bg_tolerance)
        if mask is None:
            background = "not found (corners disagree); background kept"
        else:
            arr = np.asarray(img).copy()
            arr[mask, 3] = 0
            img = Image.fromarray(arr, "RGBA")
            background = f"removed ({100.0 * mask.mean():.0f}% of the image)"
    pal: List[RGB] = list(palette) if palette else extract_palette(img, colors, alpha_threshold)
    idx = quantize_to_indices(img, pal, alpha_threshold)
    h, w = idx.shape
    report: dict = {"source_size": [w, h], "palette_colors": len(pal)}
    if background:
        report["background"] = background

    if size is not None:
        out_w, out_h = size
        report["method"] = "target-size"
    elif scale is not None:
        if scale < 1:
            raise GridError("scale must be >= 1")
        out_w, out_h = max(1, round(w / scale)), max(1, round(h / scale))
        report["method"] = f"scale-{scale}"
    else:
        s = detect_scale(idx, len(pal))
        if s is None:
            raise GridError(
                "could not detect a pixel grid in this image. "
                "Pass --size WxH (target sprite size) or --scale N (source pixels per sprite pixel)."
            )
        out_w, out_h = w // s, h // s
        idx = idx[: out_h * s, : out_w * s]
        report["method"] = f"detected-scale-{s}"
        report["detected_scale"] = s

    data = downscale_vote(idx, len(pal), out_w, out_h, core)
    if despeckle:
        data, removed = remove_orphans(data)
        report["orphans_removed"] = removed
    report["output_size"] = [out_w, out_h]
    return Grid(data, pal), report
