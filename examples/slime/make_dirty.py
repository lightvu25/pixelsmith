"""Simulate the kind of damage AI image generators do to pixel art.

This is a *synthetic* stand-in (seeded, reproducible), not real model output:
upscale, blur the edges, jitter every pixel's color, and sprinkle stray pixels.
Used for the README demo and the cleaner tests.

    python examples/slime/make_dirty.py master.pgrid dirty.png
"""
from __future__ import annotations

import sys

import numpy as np
from PIL import Image, ImageFilter

from pixelsmith.grid import load_grid


def make_dirty(grid_path: str, out_path: str, scale: int = 16, seed: int = 7) -> None:
    rng = np.random.default_rng(seed)
    g = load_grid(grid_path)
    img = g.to_image(scale)
    # Slightly off-grid: nudge the canvas so blocks don't align perfectly with scale.
    img = img.filter(ImageFilter.GaussianBlur(radius=scale * 0.18))
    arr = np.asarray(img).astype(np.float64)
    noise = rng.normal(0, 9, size=arr.shape[:2] + (3,))
    arr[..., :3] = np.clip(arr[..., :3] + noise, 0, 255)
    # A few stray off-color blotches, like diffusion artifacts.
    h, w = arr.shape[:2]
    for _ in range(40):
        y, x = int(rng.integers(0, h)), int(rng.integers(0, w))
        if arr[y, x, 3] > 128:
            r = int(rng.integers(1, 3))
            arr[max(0, y - r) : y + r, max(0, x - r) : x + r, :3] += rng.normal(0, 40, 3)
    arr[..., :3] = np.clip(arr[..., :3], 0, 255)
    # Alpha is soft after the blur; keep it, like a poorly cut-out background.
    Image.fromarray(arr.astype(np.uint8), "RGBA").save(out_path)


if __name__ == "__main__":
    make_dirty(sys.argv[1], sys.argv[2])
