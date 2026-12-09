import numpy as np
import pytest
from PIL import Image

from conftest import SLIME, dirty_image
from pixelsmith.clean import clean_image, detect_scale, downscale_vote, quantize_to_indices, remove_orphans
from pixelsmith.grid import GridError
from pixelsmith.palette import load_palette


def test_recovers_sprite_from_noisy_upscale(slime_master):
    noisy = dirty_image(slime_master)
    assert len(np.unique(np.asarray(noisy).reshape(-1, 4), axis=0)) > 5000
    g, rep = clean_image(noisy, palette=slime_master.palette)
    assert rep["detected_scale"] == 16
    assert (g.data == slime_master.data).mean() >= 0.98


def test_target_size_path_matches(slime_master):
    g, rep = clean_image(dirty_image(slime_master), palette=slime_master.palette, size=(16, 16))
    assert rep["method"] == "target-size"
    assert (g.data == slime_master.data).mean() >= 0.98


def test_scale_option(slime_master):
    g, _ = clean_image(dirty_image(slime_master), palette=slime_master.palette, scale=16)
    assert (g.width, g.height) == (16, 16)


def test_undetectable_grid_gives_actionable_error():
    rng = np.random.default_rng(0)
    img = Image.fromarray(rng.integers(0, 255, (64, 64, 4), dtype=np.uint8), "RGBA")
    img.putalpha(255)
    with pytest.raises(GridError, match="--size"):
        clean_image(img, palette=load_palette("pico8"))


def test_output_only_uses_palette_colors(slime_master):
    g, _ = clean_image(dirty_image(slime_master), palette=slime_master.palette, size=(16, 16))
    assert g.data.max() < len(slime_master.palette)


def test_transparent_majority_stays_transparent():
    idx = np.full((8, 8), -1, dtype=np.int16)
    idx[0:2, 0:2] = 0  # one solid 2x2 corner -> one opaque output pixel at 4x4
    out = downscale_vote(idx, 1, 4, 4)
    assert out[0, 0] == 0 and (out >= 0).sum() == 1


def test_remove_orphans_recolors_isolated_pixel():
    data = np.zeros((5, 5), dtype=np.int16)
    data[2, 2] = 1
    fixed, n = remove_orphans(data)
    assert n == 1 and fixed[2, 2] == 0


def test_detect_scale_on_clean_upscale(slime_master):
    big = slime_master.to_image(8)
    idx = quantize_to_indices(big, slime_master.palette)
    assert detect_scale(idx, len(slime_master.palette)) == 8


def _on_white(img, scale=16):
    """Composite a sprite (Grid or RGBA image) onto an opaque white background, like most AI images."""
    sprite = img.to_image(scale) if hasattr(img, "to_image") else img
    bg = Image.new("RGBA", sprite.size, (255, 255, 255, 255))
    bg.alpha_composite(sprite)
    return bg


def test_remove_bg_keeps_enclosed_white_eyes(slime_master):
    # The eye color (#f4f4f4) is within tolerance of a white background, but the
    # eyes are enclosed by the body, so only the outside should be removed.
    noisy = dirty_image(slime_master)
    img = _on_white(slime_master)
    g, rep = clean_image(img, palette=slime_master.palette, remove_bg=True)
    assert "removed" in rep["background"]
    assert (g.data == slime_master.data).mean() >= 0.98
    eye_idx = 4  # white in the slime palette
    assert (g.data == eye_idx).sum() == (slime_master.data == eye_idx).sum()


def test_remove_bg_reports_when_corners_disagree():
    arr = np.zeros((32, 32, 4), dtype=np.uint8)
    arr[..., 3] = 255
    arr[:16, :16, :3] = (255, 0, 0)
    arr[:16, 16:, :3] = (0, 255, 0)
    arr[16:, :16, :3] = (0, 0, 255)
    arr[16:, 16:, :3] = (255, 255, 0)
    g, rep = clean_image(Image.fromarray(arr, "RGBA"), palette=load_palette("pico8"), size=(8, 8), remove_bg=True)
    assert "not found" in rep["background"]
    assert (g.data >= 0).all()


def test_single_pixel_details_survive_blur(slime_master, tmp_path):
    """Regression: heavy blur smears a 1px pupil across its whole block.

    Uses the harsher damage from examples/slime/make_dirty.py (blur + noise + blotches).
    Voting over whole blocks loses the pupils; the default core vote keeps them.
    """
    import sys

    sys.path.insert(0, str(SLIME))
    from make_dirty import make_dirty

    out = tmp_path / "dirty.png"
    make_dirty(str(SLIME / "master.pgrid"), str(out))
    noisy = Image.open(out)
    pupil = int(slime_master.data[10, 6])
    assert slime_master.data[10, 10] == pupil

    whole_block, _ = clean_image(noisy, palette=slime_master.palette, size=(16, 16), core=1.0)
    assert whole_block.data[10, 6] != pupil, "test no longer exercises the bug; harden the noise"

    g, _ = clean_image(noisy, palette=slime_master.palette, size=(16, 16))
    assert (g.data == slime_master.data).all()


def test_full_pipeline_with_background_and_auto_palette(slime_master):
    """Opaque white background + auto-extracted palette + no despeckle reproduces the sprite."""
    img = _on_white(dirty_image(slime_master))
    g, rep = clean_image(img, colors=5, remove_bg=True)
    assert rep["detected_scale"] == 16 and "removed" in rep["background"]
    ref = np.asarray(slime_master.to_image(1)).astype(int)
    out = np.asarray(g.to_image(1)).astype(int)
    close = (np.abs(out[..., :3] - ref[..., :3]).max(-1) <= 16) & (out[..., 3] == ref[..., 3])
    assert close.all()


def test_core_option_is_validated(slime_master):
    with pytest.raises(GridError, match="core"):
        clean_image(dirty_image(slime_master), palette=slime_master.palette, size=(16, 16), core=0)


def test_detect_scale_large_banded_scene_is_fast_and_accurate():
    """R2b regression: 960x720 banded scene (240x180 * 4) must detect scale=4 quickly, not 48."""
    import time

    base = np.zeros((180, 240), dtype=np.int16)
    base[:90, :] = 0
    base[90:130, :] = 1
    base[130:, :] = 2
    rng = np.random.default_rng(7)
    base[70:110, 100:140] = rng.integers(3, 10, size=(40, 40), dtype=np.int16)
    base[20:36, 30:70] = 11
    base[22:34, 34:66] = 12
    base[100:140, 20:36] = 13
    base[104:136, 22:34:2] = 14
    big = np.repeat(np.repeat(base, 4, axis=0), 4, axis=1)
    assert big.shape == (720, 960)

    t0 = time.perf_counter()
    scale = detect_scale(big, 16, max_scale=48)
    elapsed = time.perf_counter() - t0
    assert scale == 4
    assert elapsed < 3.0, f"detect_scale took {elapsed:.2f}s on 960x720"

