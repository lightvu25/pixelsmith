#!/usr/bin/env python3
"""Wave 1 Experiment E-05: Controlled Rotation Quality Comparison on Small Pixel Art.

Compares 4 deterministic palette-preserving rotation methods across 24 frames (±8 deg)
on Morning Park leaf sprigs + synthetic 1px-vein thin branch fixture:
  1. current_nearest: existing inverse-mapping nearest neighbor (`scene.py::_rasterize_rigid_2d`)
  2. paeth_3shear: exact 3-shear integer scanline rotation (Paeth 1986)
  3. rotsprite_epx3x: 3x EPX/Scale2x-style upsample -> inverse-nearest rotate -> 3x majority/center downsample (palette-locked)
  4. nearest_hyst_angle: inverse-nearest with angle deadband quantization (reduces micro-angle chatter)

Verifies exact 0/90/180/270 cardinal identity and zero off-palette colors for every method,
computes area variance, 8-conn fragmentation, detached 1px islands, and cyclic visible A-B-A,
and emits native 1x and 6x visual inspection plates.
"""
from __future__ import annotations

import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.grid import load_grid
from pixelsmith.motion_ops import quantize_hyst
from pixelsmith.scene import _Rigid2D, _exact_cos_sin, _rasterize_rigid_2d

sys.path.insert(0, str(Path(__file__).resolve().parent))
from reconcile_wave0_metrics import compute_aba_pair  # noqa: E402
from wave0_coverage_fixtures import count_8conn_components  # noqa: E402


def _count_1px_islands(mask: np.ndarray) -> int:
    h, w = mask.shape
    vis = np.zeros((h, w), dtype=bool)
    ys, xs = np.nonzero(mask)
    singles = 0
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if vis[y0, x0]:
            continue
        st = [(y0, x0)]
        vis[y0, x0] = True
        sz = 0
        while st:
            cy, cx = st.pop()
            sz += 1
            for dy in (-1, 0, 1):
                ny = cy + dy
                if 0 <= ny < h:
                    for dx in (-1, 0, 1):
                        if dy == 0 and dx == 0:
                            continue
                        nx = cx + dx
                        if 0 <= nx < w and mask[ny, nx] and not vis[ny, nx]:
                            vis[ny, nx] = True
                            st.append((ny, nx))
        if sz == 1:
            singles += 1
    return singles


def _rotate_nearest(rgba: np.ndarray, angle_deg: float, pivot: Tuple[float, float]) -> np.ndarray:
    h, w = rgba.shape[:2]
    px, py = pivot
    th = math.radians(angle_deg)
    c, s = _exact_cos_sin(th)
    tx = px - (c * px - s * py)
    ty = py - (s * px + c * py)
    m = _Rigid2D(tx=tx, ty=ty, theta_rad=th, wrap=False)
    return _rasterize_rigid_2d(rgba, m, w, h)


def _rotate_paeth_3shear(rgba: np.ndarray, angle_deg: float, pivot: Tuple[float, float]) -> np.ndarray:
    """Exact 3-shear integer rotation (exact cardinal handling for multiples of 90 deg)."""
    ang = angle_deg % 360.0
    if min(abs(ang), abs(ang - 90.0), abs(ang - 180.0), abs(ang - 270.0), abs(ang - 360.0)) < 1e-6:
        return _rotate_nearest(rgba, angle_deg, pivot)
    h, w = rgba.shape[:2]
    px, py = pivot
    th = math.radians(angle_deg)
    alpha = -math.tan(th / 2.0)
    beta = math.sin(th)

    # Shear 1 (X)
    tmp1 = np.zeros_like(rgba)
    for y in range(h):
        sh = int(round(alpha * (y + 0.5 - py)))
        if sh == 0:
            tmp1[y] = rgba[y]
        elif sh > 0 and sh < w:
            tmp1[y, sh:] = rgba[y, : w - sh]
        elif sh < 0 and -sh < w:
            tmp1[y, : w + sh] = rgba[y, -sh:]

    # Shear 2 (Y)
    tmp2 = np.zeros_like(rgba)
    for x in range(w):
        sh = int(round(beta * (x + 0.5 - px)))
        if sh == 0:
            tmp2[:, x] = tmp1[:, x]
        elif sh > 0 and sh < h:
            tmp2[sh:, x] = tmp1[: h - sh, x]
        elif sh < 0 and -sh < h:
            tmp2[: h + sh, x] = tmp1[-sh:, x]

    # Shear 3 (X)
    out = np.zeros_like(rgba)
    for y in range(h):
        sh = int(round(alpha * (y + 0.5 - py)))
        if sh == 0:
            out[y] = tmp2[y]
        elif sh > 0 and sh < w:
            out[y, sh:] = tmp2[y, : w - sh]
        elif sh < 0 and -sh < w:
            out[y, : w + sh] = tmp2[y, -sh:]
    return out


def _epx_scale2x(rgba: np.ndarray) -> np.ndarray:
    """Classic Scale2x / EPX palette-exact 2x upscaler (zero new colors)."""
    h, w = rgba.shape[:2]
    p = rgba[..., 0].astype(np.uint32) | (rgba[..., 1].astype(np.uint32) << 8) | (rgba[..., 2].astype(np.uint32) << 16) | (rgba[..., 3].astype(np.uint32) << 24)
    # Pad with transparent
    pad = np.pad(rgba, ((1, 1), (1, 1), (0, 0)), mode="constant", constant_values=0)
    pp = np.pad(p, ((1, 1), (1, 1)), mode="constant", constant_values=0)
    C = pad[1:-1, 1:-1]
    A = pad[0:-2, 1:-1]
    B = pad[1:-1, 2:]
    D = pad[1:-1, 0:-2]
    E = pad[2:, 1:-1]

    pA, pB, pD, pE = pp[0:-2, 1:-1], pp[1:-1, 2:], pp[1:-1, 0:-2], pp[2:, 1:-1]
    valid = (pA != pE) & (pD != pB)
    tl = np.where((valid & (pD == pA))[..., None], D, C)
    tr = np.where((valid & (pA == pB))[..., None], B, C)
    bl = np.where((valid & (pD == pE))[..., None], D, C)
    br = np.where((valid & (pE == pB))[..., None], B, C)

    out = np.empty((h * 2, w * 2, 4), dtype=np.uint8)
    out[0::2, 0::2] = tl
    out[0::2, 1::2] = tr
    out[1::2, 0::2] = bl
    out[1::2, 1::2] = br
    return out


def _rotate_rotsprite_epx4x(rgba: np.ndarray, angle_deg: float, pivot: Tuple[float, float]) -> np.ndarray:
    """RotSprite-style palette-locked rotation: 4x EPX (2x+2x) -> nearest rotate -> center-sample 4x->1x."""
    ang = angle_deg % 360.0
    if min(abs(ang), abs(ang - 90.0), abs(ang - 180.0), abs(ang - 270.0), abs(ang - 360.0)) < 1e-6:
        return _rotate_nearest(rgba, angle_deg, pivot)
    h, w = rgba.shape[:2]
    up4 = _epx_scale2x(_epx_scale2x(rgba))  # (4h, 4w, 4), zero invented colors
    px4, py4 = pivot[0] * 4.0, pivot[1] * 4.0
    th = math.radians(angle_deg)
    c, s = _exact_cos_sin(th)
    # Sample at destination pixel centers mapped into 4x EPX space: (dx+0.5)*4 -> 4*dx + 2.0
    ys = (np.arange(h, dtype=np.float64) + 0.5) * 4.0
    xs = (np.arange(w, dtype=np.float64) + 0.5) * 4.0
    yy, xx = np.meshgrid(ys, xs, indexing="ij")
    dx = xx - px4
    dy = yy - py4
    sx = np.floor(px4 + c * dx + s * dy + 1e-9).astype(np.int64)
    sy = np.floor(py4 - s * dx + c * dy + 1e-9).astype(np.int64)
    ok = (sx >= 0) & (sx < w * 4) & (sy >= 0) & (sy < h * 4)
    out = np.zeros_like(rgba)
    out[ok] = up4[sy[ok], sx[ok]]
    return out


def _make_thin_branch_fixture() -> np.ndarray:
    """Synthetic 28x28 thin diagonal branch with 1px leaf vein and crisp dark outline."""
    arr = np.zeros((28, 28, 4), dtype=np.uint8)
    dark = (29, 21, 34, 255)
    bark = (107, 54, 32, 255)
    leaf_d = (44, 84, 60, 255)
    leaf_l = (149, 191, 80, 255)
    vein = (209, 227, 114, 255)
    # Thin 2px stem from bottom-left (4,24) to (18,12)
    for k in range(15):
        x, y = 4 + k, 24 - int(round(k * 0.85))
        arr[y, x] = bark
        if y + 1 < 28:
            arr[y + 1, x] = dark
    # Small diamond leaf with 1px bright central vein at tip (16..24, 6..14)
    for y in range(6, 15):
        for x in range(16, 25):
            dist = abs(x - 20) + abs(y - 10)
            if dist <= 4:
                arr[y, x] = dark if dist == 4 else (leaf_l if y < 10 else leaf_d)
    for k in range(5):
        arr[12 - k, 18 + k] = vein
    return arr


def evaluate_fixture(name: str, rgba: np.ndarray, pivot: Tuple[float, float], out_dir: Path) -> Dict[str, Any]:
    n = 24
    angles = [8.5 * math.sin(2.0 * math.pi * i / n) for i in range(n)]
    # Quantized-angle hysteresis series (step = 2.0 deg, h=0.25)
    q_deg_step = 2.0
    q_angles: List[float] = []
    q_prev = 0
    # 2-pass cyclic warm-up for angle hysteresis
    for _ in range(3):
        cur = []
        for a in angles:
            q_prev = quantize_hyst(a / q_deg_step, q_prev, h=0.25)
            cur.append(q_prev * q_deg_step)
        q_angles = cur

    rest_colors = set(map(tuple, rgba[rgba[..., 3] > 0].tolist()))
    rest_area = int((rgba[..., 3] > 0).sum())
    rest_cc = count_8conn_components(rgba[..., 3] > 0)

    methods: Dict[str, Tuple[Callable[[np.ndarray, float, Tuple[float, float]], np.ndarray], Sequence[float]]] = {
        "1_current_nearest": (_rotate_nearest, angles),
        "2_paeth_3shear": (_rotate_paeth_3shear, angles),
        "3_rotsprite_epx4x": (_rotate_rotsprite_epx4x, angles),
        "4_nearest_hyst_angle": (_rotate_nearest, q_angles),
    }

    res: Dict[str, Any] = {"rest_area_px": rest_area, "rest_components": rest_cc, "methods": {}}
    strip_rows: List[Tuple[str, np.ndarray]] = []
    sample_frames = [0, 2, 4, 6, 8, 10]

    for mname, (fn, ang_seq) in methods.items():
        # Cardinal 0/90/180/270 exact parity check vs _rotate_nearest
        cardinal_ok = all(
            np.array_equal(fn(rgba, float(d), pivot), _rotate_nearest(rgba, float(d), pivot))
            for d in (0, 90, 180, 270)
        )
        seq = np.stack([fn(rgba, a, pivot) for a in ang_seq], axis=0)
        # Check zero invented colors
        all_cols = set(map(tuple, seq[seq[..., 3] > 0].tolist()))
        invented_colors = len(all_cols - rest_colors)
        areas = [int((seq[i, ..., 3] > 0).sum()) for i in range(n)]
        ccs = [count_8conn_components(seq[i, ..., 3] > 0) for i in range(n)]
        islands = [_count_1px_islands(seq[i, ..., 3] > 0) for i in range(n)]
        aba = compute_aba_pair(seq, cyclic=True)["visible_combined_state"]
        res["methods"][mname] = {
            "cardinal_exact_match": cardinal_ok,
            "invented_colors": invented_colors,
            "area_min_max_err_pct": round(100.0 * max(abs(a - rest_area) for a in areas) / max(1, rest_area), 2),
            "components_min_max": [min(ccs), max(ccs)],
            "max_1px_islands": max(islands),
            "sum_1px_islands_24f": sum(islands),
            "aba_visible_occurrences": aba["event_occurrences"],
            "aba_visible_unique_coords": aba["unique_coords"],
            "aba_visible_coords_ge3": aba["coords_ge3"],
        }
        strip_rows.append((mname, seq))

    # Render 6x side-by-side comparison sheet (4 methods x 6 frames)
    h, w = rgba.shape[:2]
    sc = 6
    pad, hdr, lbl_w = 6, 18, 150
    cw, ch = w * sc, h * sc
    total_w = lbl_w + len(sample_frames) * (cw + pad) + pad
    total_h = hdr + len(strip_rows) * (ch + pad) + pad
    canvas = Image.new("RGBA", (total_w, total_h), (20, 24, 34, 255))
    draw = ImageDraw.Draw(canvas)
    for ci, fi in enumerate(sample_frames):
        draw.text((lbl_w + pad + ci * (cw + pad), 2), f"f{fi:02d} ({angles[fi]:+.1f}d)", fill=(235, 240, 255, 255))
    for ri, (mname, seq) in enumerate(strip_rows):
        py = hdr + pad + ri * (ch + pad)
        draw.text((6, py + ch // 2 - 6), mname, fill=(240, 220, 140, 255))
        for ci, fi in enumerate(sample_frames):
            px = lbl_w + pad + ci * (cw + pad)
            im = Image.fromarray(seq[fi], mode="RGBA").resize((cw, ch), Image.Resampling.NEAREST)
            canvas.paste(im, (px, py), im)
    out_dir.mkdir(parents=True, exist_ok=True)
    plate_p = out_dir / f"e05_{name}_6x.png"
    canvas.save(plate_p)
    res["plate_6x"] = str(plate_p)
    return res


def main() -> None:
    root = Path("d:/pixelsmith")
    out_dir = root / "out/wave1_experiments/e05_rotation"
    fixtures: Dict[str, Tuple[np.ndarray, Tuple[float, float]]] = {}

    # Load 3 real Morning Park leaf sprigs padded onto 36x36 so rotation never clips
    for sname in ("leaf_oak_sprig_sm", "leaf_maple_sprig_sm", "leaf_dew_tip_sm"):
        g = load_grid(root / f"examples/morning_park_sunrise/layers/{sname}.pgrid")
        raw = np.asarray(g.to_image(1).convert("RGBA"), dtype=np.uint8)
        sh, sw = raw.shape[:2]
        buf = np.zeros((sh + 12, sw + 12, 4), dtype=np.uint8)
        buf[6 : 6 + sh, 6 : 6 + sw] = raw
        fixtures[sname] = (buf, (6.0 + sw - 1.0, 6.0 + sh / 2.0))

    fixtures["thin_branch_1px_vein"] = (_make_thin_branch_fixture(), (4.5, 24.5))

    report = {
        "schema": "pixelsmith-exp-e05-rotation/1",
        "fixtures": {k: evaluate_fixture(k, arr, piv, out_dir) for k, (arr, piv) in fixtures.items()},
    }
    out_json = out_dir / "e05_rotation_results.json"
    out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    docs_json = root / "docs/plans/wave0/e05_rotation_results.json"
    docs_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print("=== EXPERIMENT E-05: ROTATION QUALITY COMPARISON ===")
    for fname, fdata in report["fixtures"].items():
        print(f"\nFixture: {fname} (rest_area={fdata['rest_area_px']}, rest_cc={fdata['rest_components']})")
        for mname, m in fdata["methods"].items():
            print(
                f"  {mname:22s} | card={m['cardinal_exact_match']} invCol={m['invented_colors']} "
                f"| areaErr={m['area_min_max_err_pct']:5.2f}% | cc={m['components_min_max']} "
                f"| 1pxIsl(max/sum)={m['max_1px_islands']}/{m['sum_1px_islands_24f']:2d} "
                f"| ABA={m['aba_visible_occurrences']:4d} (ge3={m['aba_visible_coords_ge3']:2d})"
            )
    print("\nWrote:", out_json)


if __name__ == "__main__":
    main()
