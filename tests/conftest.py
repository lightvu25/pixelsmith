import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter

from pixelsmith.grid import Grid
from pixelsmith.palette import load_palette

ROOT = Path(__file__).resolve().parents[1]
SLIME = ROOT / "examples" / "slime"


@pytest.fixture
def slime_master():
    from pixelsmith.grid import load_grid

    return load_grid(str(SLIME / "master.pgrid"))


@pytest.fixture
def block_master(tmp_path):
    """16x16 canvas with a 6x6 square standing on the bottom rows; 2-color palette."""
    g = Grid.blank(16, 16, [(20, 20, 40), (60, 180, 100)])
    g.data[9:15, 5:11] = 1
    g.data[9:15, 5] = 0
    p = tmp_path / "block.pgrid"
    p.write_text(g.to_text())
    return p


def make_spec(tmp_path, master_path, frames, **extra):
    """Write a spec + patches. frames: list of (id, base, patch_text|None[, duration_ms])."""
    spec = {"name": "t", "master": str(master_path), "frames": []}
    spec.update(extra)
    for item in frames:
        fid, base, patch = item[:3]
        entry = {"id": fid, "base": base, "duration_ms": item[3] if len(item) > 3 else 100}
        if patch is not None:
            (tmp_path / f"{fid}.patch").write_text(patch)
            entry["patch"] = f"{fid}.patch"
        spec["frames"].append(entry)
    p = tmp_path / "spec.json"
    p.write_text(json.dumps(spec))
    return p


def dirty_image(grid: Grid, scale=16, seed=3):
    rng = np.random.default_rng(seed)
    img = grid.to_image(scale).filter(ImageFilter.GaussianBlur(radius=scale * 0.15))
    arr = np.asarray(img).astype(np.float64)
    arr[..., :3] = np.clip(arr[..., :3] + rng.normal(0, 8, arr.shape[:2] + (3,)), 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")
