#!/usr/bin/env python3
"""Wave 2 Full Rebuild: Morning Park v2 (`out/morning_park_v2_src/` -> `out/morning_park_v2/`).

Preserves frozen `examples/morning_park_sunrise/` untouched and holds canvas (640x360),
frames (24), frame_durations_ms (125 ms = 3000 ms), and loop=True strictly identical.

Integrates every Wave 1 + Wave 2 architectural upgrade:
  1. Single shared `morning_breeze` spatial wind field with 4 material spring profiles
     (inner birch/pine, oak canopy clumps, overhang leaves & ivy, foreground grass).
  2. Provisional Variant C full-interior canopy underpainting + explicit `coverage_contract`
     with `backing_layers: ["canopy_underpaint"]` (0 px interior sky tearing).
  3. Loop-closed plane-anchored Bayer-8 morning mist (`period_x_px=64, dx=64`, -99% A-B-A).
  4. Procedural drifting cloud deck (eliminating 2.71 MB cloud patch stutter).
  5. Procedural Wave 2 depth-occluded sunlight shafts (`occlude_by_layers` + `rim_preserve_px=1`,
     eliminating 1.38 MB sun-ray patch dump and 0 px bleed into cat/brick/trunks/canopy).
  6. Dynamic Wave 2 `cast_shadow` projecting moving canopy silhouette onto park grass.
  7. Source-linked Wave 2 `planar_reflection` inside exact puddle basin reflecting clouds & canopy.
  8. Calmed focal hierarchy (restrained lantern halo & dew motes, hero ginger cat anchored).
  9. Declared RGBA atmosphere over palette-locked artwork (E-08 Option C), 9/9 OD-F + Aseprite 0px parity.
"""
from __future__ import annotations

import argparse
import copy
import json
import shutil
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image, ImageDraw

from pixelsmith.grid import Grid
from pixelsmith.output_package import verify_output_package
from pixelsmith.palette import parse_hex
from pixelsmith.qa import evaluate_scene_qa, evaluate_temporal_metrics_sequence
from pixelsmith.scene import (
    build_scene_package,
    composite_scene_frames,
    load_scene_spec,
    render_scene_layers,
)

ROOT = Path("d:/pixelsmith")
ASEPRITE_CLI = Path("D:/Aseprite-v1.3.16.1/build/bin/aseprite.exe")


def _erode_box(mask: np.ndarray, radius: int) -> np.ndarray:
    if radius <= 0:
        return mask.copy()
    h, w = mask.shape
    pad = np.pad(mask, radius, mode="constant", constant_values=False)
    out = np.ones((h, w), dtype=bool)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            out &= pad[radius + dy : radius + dy + h, radius + dx : radius + dx + w]
    return out


def _dilate_box(mask: np.ndarray, radius: int) -> np.ndarray:
    if radius <= 0:
        return mask.copy()
    h, w = mask.shape
    pad = np.pad(mask, radius, mode="constant", constant_values=False)
    out = np.zeros((h, w), dtype=bool)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            out |= pad[radius + dy : radius + dy + h, radius + dx : radius + dx + w]
    return out


def _fill_enclosed_pinholes(mask: np.ndarray, max_hole_px: int = 3) -> np.ndarray:
    """Close only microscopic enclosed interior pinholes (area <= max_hole_px, not touching border).

    Prevents 1px interior erosion from enlarging 1-3 px clump cut-seam pinholes into 9-15 px
    rectangular sky cutouts while strictly preserving the outer silhouette (0 px expansion)
    and all intentional sky/branch openings (area > max_hole_px).
    """
    if max_hole_px <= 0:
        return mask.copy()
    h, w = mask.shape
    out = mask.copy()
    trans = ~mask
    seen = np.zeros((h, w), dtype=bool)
    ys, xs = np.nonzero(trans)
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if seen[sy, sx]:
            continue
        q = deque([(sx, sy)])
        seen[sy, sx] = True
        comp: List[tuple[int, int]] = []
        touches_border = False
        while q:
            cx, cy = q.popleft()
            comp.append((cx, cy))
            if cx == 0 or cy == 0 or cx == w - 1 or cy == h - 1:
                touches_border = True
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = cx + dx, cy + dy
                if 0 <= nx < w and 0 <= ny < h and trans[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    q.append((nx, ny))
        if (not touches_border) and len(comp) <= max_hole_px:
            for cx, cy in comp:
                out[cy, cx] = True
    return out


def _build_canopy_full_underpaint(mp_src: Path, dst_path: Path, *, max_pinhole_px: int = 3) -> None:
    """Create full-interior shadowed foliage underpaint covering united rest canopy silhouette."""
    base_g = Grid.from_text((mp_src / "layers" / "right_trees_canopy.pgrid").read_text(encoding="utf-8"))
    mp_scene = json.loads((mp_src / "scene.json").read_text(encoding="utf-8"))
    canopy_ld = next(l for l in mp_scene["layers"] if l["id"] == "right_trees_canopy")

    # Unite rest-pose canopy base + ALL 14 clump details at exact declared rest offsets
    # so contour_reserve_px=3 interior is 100% backed on every single frame (0 px tears)!
    union_mask = base_g.opaque_mask().copy()
    h, w = union_mask.shape
    for d in canopy_ld.get("details") or []:
        if d.get("source"):
            dg = Grid.from_text((mp_src / d["source"]).read_text(encoding="utf-8"))
            ox, oy = int((d.get("offset") or [0, 0])[0]), int((d.get("offset") or [0, 0])[1])
            dmask = dg.opaque_mask()
            dh, dw = dmask.shape
            sx0, sy0 = max(0, -ox), max(0, -oy)
            dx0, dy0 = max(0, ox), max(0, oy)
            cw, ch = min(dw - sx0, w - dx0), min(dh - sy0, h - dy0)
            if cw > 0 and ch > 0:
                union_mask[dy0 : dy0 + ch, dx0 : dx0 + cw] |= dmask[sy0 : sy0 + ch, sx0 : sx0 + cw]

    # Close only microscopic enclosed seam pinholes (<=3 px) before 1px perimeter erosion so
    # outer 1px serrated leaves stay airy and all larger sky/branch openings (>=4 px) stay open,
    # while internal clump seams never open a 4x4 sky cutout on opposing wind swings.
    clean_union = _fill_enclosed_pinholes(union_mask, max_hole_px=max_pinhole_px)
    core_mask = _erode_box(clean_union, 1)
    deep_mask = _erode_box(clean_union, 4)

    pal = [parse_hex("#122224"), parse_hex("#1d3833"), parse_hex("#2c543c")]
    ug = Grid.blank(base_g.width, base_g.height, pal)
    yy, xx = np.mgrid[0 : base_g.height, 0 : base_g.width]
    checker = ((xx + yy) % 2) == 0
    ug.data[core_mask] = 1
    ug.data[deep_mask & checker] = 0
    ug.data[core_mask & (~deep_mask) & (~checker)] = 2
    ug.save(str(dst_path))


def _split_sun_and_clouds(mp_src: Path, out_layers_dir: Path) -> None:
    """Split sun_and_clouds master.pgrid cleanly into static sun/glow and smoothly drifting cloud deck."""
    g = Grid.from_text((mp_src / "anims" / "sun_and_clouds" / "master.pgrid").read_text(encoding="utf-8"))
    rgba = np.asarray(g.to_image(1).convert("RGBA"), dtype=np.uint8)
    op = rgba[..., 3] > 0
    # In Morning Park, sun glow sits around x=230..410, y=90..165 (very bright yellow/cream),
    # while upper sculpted clouds span x=115..535, y=10..150.
    # Identify the pure sun core + horizon halo vs upper cumulus clouds cleanly by color/position:
    yy, xx = np.mgrid[0 : g.height, 0 : g.width]
    # Bright sun disc center approx (315, 138), radius ~42
    dist_sun = np.hypot((xx - 315.0) * 0.85, (yy - 142.0))
    # Pure white/cream bright sky pixels near sun center belong to static sun; clouds above/around drift gently!
    is_sun = op & (dist_sun <= 48.0) & (yy >= 105)
    is_cloud = op & (~is_sun)

    sun_g = Grid.blank(g.width, g.height, list(g.palette))
    sun_g.data[is_sun] = g.data[is_sun]
    sun_g.save(str(out_layers_dir / "sun_disc_static.pgrid"))

    cloud_g = Grid.blank(g.width, g.height, list(g.palette))
    cloud_g.data[is_cloud] = g.data[is_cloud]
    cloud_g.save(str(out_layers_dir / "clouds_deck.pgrid"))


def _save_alpha_mask_png(mask_bool: np.ndarray, path: Path) -> None:
    """Save boolean mask as true RGBA PNG whose alpha channel is 255 inside mask and 0 outside."""
    h, w = mask_bool.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[mask_bool] = (255, 255, 255, 255)
    Image.fromarray(rgba, mode="RGBA").save(path)


def _build_puddle_and_grass_masks(mp_src: Path, out_layers_dir: Path) -> None:
    """Build exact RGBA-alpha PNG masks for puddle basin (reflection) and right park lawn (canopy shadow)."""
    pg_arr = np.asarray(
        Image.open(ROOT / "out" / "morning_park_baseline" / "layers" / "05_park_ground_and_puddles" / "image.png").convert("RGBA")
    )
    pr_arr = np.asarray(
        Image.open(ROOT / "out" / "morning_park_baseline" / "layers" / "06_wet_puddle_reflections" / "frames" / "000.png").convert("RGBA")
    )
    yy, xx = np.mgrid[0:360, 0:640]
    in_road_corridor = (yy >= 228) & (yy <= 345) & (xx >= 150) & (xx <= 425)
    r, g_c, b, a = pg_arr[..., 0].astype(np.int16), pg_arr[..., 1].astype(np.int16), pg_arr[..., 2].astype(np.int16), pg_arr[..., 3]
    # Exact smooth sky-reflection water pools inside cobbled road corridor
    warm_sky_water = (r >= 175) & (g_c >= 135) & (b >= 115) & (a > 0)
    blue_sky_water = (b >= 115) & (b > g_c + 12) & (r >= 55) & (a > 0)
    puddle_raw = (in_road_corridor & (warm_sky_water | blue_sky_water)) | (pr_arr[..., 3] > 0)
    puddle_mask = _erode_box(_dilate_box(puddle_raw, 1), 1) & (yy >= 226) & (yy <= 346) & (xx >= 145) & (xx <= 430)
    _save_alpha_mask_png(puddle_mask, out_layers_dir / "puddle_basin_mask.png")

    # Right park grass/lawn shadow receiver (strictly on green/shadowed park lawn, NOT sky or puddles!)
    ground_op = pg_arr[..., 3] > 0
    is_lawn_green = (g_c >= r) & (g_c >= b - 8) & ground_op
    shadow_recv = is_lawn_green & (yy >= 224) & (yy <= 350) & (xx >= 355) & (~puddle_mask)
    _save_alpha_mask_png(shadow_recv, out_layers_dir / "canopy_shadow_receiver_mask.png")


def build_morning_park_v2(
    *,
    out_src: Optional[Path] = None,
    out_pkg: Optional[Path] = None,
    plates_dir: Optional[Path] = None,
    report_path: Optional[Path] = None,
    build_review_pack: bool = False,
) -> Dict[str, Any]:
    mp_src = ROOT / "examples" / "morning_park_sunrise"
    v2_src = Path(out_src) if out_src is not None else (ROOT / "out" / "morning_park_v2_src")
    v2_pkg = Path(out_pkg) if out_pkg is not None else (ROOT / "out" / "morning_park_v2")
    if v2_src.exists():
        shutil.rmtree(v2_src)
    if v2_pkg.exists():
        shutil.rmtree(v2_pkg)
    v2_src.mkdir(parents=True, exist_ok=True)

    # Copy layers, sprites, and ONLY the lightweight sprite anims (cat_sitting, individual_leaves, post_rain_drips)
    # Deliberately NOT copying the bloated 2.71 MB sun_and_clouds or 1.38 MB morning_sun_rays patch dumps!
    shutil.copytree(mp_src / "layers", v2_src / "layers")
    if (mp_src / "sprites").exists():
        shutil.copytree(mp_src / "sprites", v2_src / "sprites")
    for anim_name in ("cat_sitting", "individual_leaves", "post_rain_drips"):
        shutil.copytree(mp_src / "anims" / anim_name, v2_src / "anims" / anim_name)

    # Generate clean v2 derived static source assets
    _build_canopy_full_underpaint(mp_src, v2_src / "layers" / "canopy_underpaint_v2.pgrid")
    _split_sun_and_clouds(mp_src, v2_src / "layers")
    _build_puddle_and_grass_masks(mp_src, v2_src / "layers")

    base_spec = json.loads((mp_src / "scene.json").read_text(encoding="utf-8"))
    by_id = {l["id"]: copy.deepcopy(l) for l in base_spec["layers"]}

    # 1. Calmed mid_city_and_park_edge: wind-coupled steam + gentle window glints
    mid_city = by_id["mid_city_and_park_edge"]
    for d in mid_city.get("details") or []:
        if "steam" in d["id"]:
            d["operators"] = [
                {
                    "kind": "wave_sway",
                    "field_id": "morning_breeze",
                    "response_mode": "spring",
                    "omega0": 4.8,
                    "zeta_drag": 0.30,
                    "axis": "x",
                    "anchor_edge": "bottom",
                    "anchor_lock_lines": 2,
                    "amplitude_px": 1.6,
                    "max_disp_px": 2.0,
                    "hysteresis_px": 0.22,
                    "bbox_normalize": True,
                }
            ]

    # 2. Calmed old_building_corner: restrained lantern halo + wind-driven ivy sprigs
    old_bldg = by_id["old_building_corner"]
    for d in old_bldg.get("details") or []:
        did = d["id"]
        if did == "building_sconce_halo":
            d["opacity"] = 105
            d["operators"] = [{"kind": "opacity_pulse", "min_opacity": 195, "max_opacity": 240, "cycles_per_loop": 1, "phase_rad": 0.3}]
        elif did == "building_sconce_flame":
            d["operators"] = [{"kind": "brightness_pulse", "min_gain": 0.94, "max_gain": 1.08, "cycles_per_loop": 1}]
        elif "ivy" in did:
            orig_kind = d["operators"][0]["kind"] if d.get("operators") else "oscillate"
            if orig_kind == "pivot_rotate":
                d["operators"] = [
                    {
                        "kind": "pivot_rotate",
                        "field_id": "morning_breeze",
                        "response_mode": "spring",
                        "omega0": 4.6,
                        "zeta_drag": 0.28,
                        "pivot": d["operators"][0].get("pivot", "top"),
                        "angle_deg": 4.5,
                        "angle_step_deg": 2.25,
                        "angle_hysteresis_deg": 0.5,
                    }
                ]
            elif orig_kind == "wave_sway":
                d["operators"] = [
                    {
                        "kind": "wave_sway",
                        "field_id": "morning_breeze",
                        "response_mode": "spring",
                        "omega0": 5.0,
                        "zeta_drag": 0.30,
                        "axis": "x",
                        "anchor_edge": "top",
                        "anchor_lock_lines": 2,
                        "amplitude_px": 1.5,
                        "max_disp_px": 2.0,
                        "hysteresis_px": 0.22,
                        "bbox_normalize": True,
                    }
                ]
            else:
                d["operators"] = [
                    {
                        "kind": "oscillate",
                        "field_id": "morning_breeze",
                        "response_mode": "spring",
                        "omega0": 5.2,
                        "zeta_drag": 0.32,
                        "amp_x": 1.4,
                        "amp_y": 0.4,
                        "max_disp_px": 2.0,
                        "hysteresis_px": 0.22,
                    }
                ]

    # 3. Right trees canopy (Variant C structure + shared spatial wind + material spring differentiation + coverage_contract)
    canopy = by_id["right_trees_canopy"]
    canopy["coverage_contract"] = {
        "backing_layers": ["canopy_underpaint"],
        "contour_reserve_px": 3,
        "reserve_kernel": "box8",
        "bulk_transform_mode": "none",
    }
    for d in canopy.get("details") or []:
        did = d["id"]
        is_birch = "birch" in did
        # Topology-preserving rigid cluster sway with material spring response & bounded max_disp_px=2.0
        d["operators"] = [
            {
                "kind": "oscillate",
                "field_id": "morning_breeze",
                "response_mode": "spring",
                "omega0": 10.5 if is_birch else 7.2,
                "zeta_drag": 0.58 if is_birch else 0.42,
                "amp_x": 1.2 if is_birch else 1.8,
                "amp_y": 0.3,
                "max_disp_px": 2.0,
                "hysteresis_px": 0.24,
            }
        ]

    # 4. Individual overhang leaves: compliant outer spring + E-05 angle hysteresis quantization
    indiv_leaves = by_id["individual_leaves"]
    for d in indiv_leaves.get("details") or []:
        orig_op = (d.get("operators") or [{}])[0]
        okind = orig_op.get("kind", "pivot_rotate")
        if okind == "pivot_rotate":
            d["operators"] = [
                {
                    "kind": "pivot_rotate",
                    "field_id": "morning_breeze",
                    "response_mode": "spring",
                    "omega0": 4.4,
                    "zeta_drag": 0.28,
                    "pivot": orig_op.get("pivot", "top"),
                    "angle_deg": 6.0,
                    "max_angle_deg": 7.5,
                    "angle_step_deg": 2.5,
                    "angle_hysteresis_deg": 0.6,
                }
            ]
        elif okind == "wave_sway":
            d["operators"] = [
                {
                    "kind": "wave_sway",
                    "field_id": "morning_breeze",
                    "response_mode": "spring",
                    "omega0": 4.8,
                    "zeta_drag": 0.28,
                    "axis": "x",
                    "anchor_edge": orig_op.get("anchor_edge", "top"),
                    "anchor_lock_lines": 2,
                    "amplitude_px": 1.8,
                    "max_disp_px": 2.0,
                    "hysteresis_px": 0.22,
                    "bbox_normalize": True,
                }
            ]
        else:
            d["operators"] = [
                {
                    "kind": "oscillate",
                    "field_id": "morning_breeze",
                    "response_mode": "spring",
                    "omega0": 4.6,
                    "zeta_drag": 0.28,
                    "amp_x": 1.8,
                    "amp_y": 0.5,
                    "max_disp_px": 2.0,
                    "hysteresis_px": 0.22,
                }
            ]

    # 5. Foreground grass: shared spatial wind spring on dynamic tufts, preserving static fg_moss_anchor!
    fg_grass = by_id["foreground_grass_and_leaves"]
    for d in fg_grass.get("details") or []:
        if d.get("motion_role") != "static":
            d["operators"] = [
                {
                    "kind": "wave_sway",
                    "field_id": "morning_breeze",
                    "response_mode": "spring",
                    "omega0": 5.5,
                    "zeta_drag": 0.32,
                    "axis": "x",
                    "anchor_edge": "bottom",
                    "anchor_lock_lines": 3,
                    "amplitude_px": 1.8,
                    "max_disp_px": 2.0,
                    "hysteresis_px": 0.22,
                    "bbox_normalize": True,
                }
            ]

    # 6. Assemble complete Morning Park v2 scene with Wave 1+2 layers
    v2_layers: List[Dict[str, Any]] = [
        {**by_id["sky_gradient"], "z": 0},
        {
            "id": "sun_disc_static",
            "name": "Rising Sun Disc",
            "kind": "pgrid",
            "z": 1,
            "source": "layers/sun_disc_static.pgrid",
            "static": True,
            "semantic_role": "sky",
            "material": "sky_and_sun",
        },
        {
            "id": "drifting_clouds",
            "name": "Smoothly Drifting Sunrise Clouds",
            "kind": "pgrid",
            "z": 2,
            "source": "layers/clouds_deck.pgrid",
            "semantic_role": "sky",
            "material": "sky_and_sun",
            "connectivity_policy": "scatter",
            "allow_holes": True,
            "operators": [{"kind": "oscillate", "field_id": "morning_breeze", "amp_x": 4.0, "amp_y": 0.0, "hysteresis_px": 0.25}],
        },
        {**by_id["distant_city_skyline"], "z": 3},
        {
            "id": "morning_city_mist",
            "name": "Loop-Closed Plane-Anchored Morning Mist",
            "kind": "fog",
            "z": 4,
            "color": [252, 217, 134, 118],
            "band_y": 174,
            "band_height": 40,
            "density": 0.64,
            "wisp_scale": 1,
            "period_x_px": 64,
            "seed": 41,
            "opacity": 82,
            "blend_mode": "screen",
            "semantic_role": "atmosphere",
            "dither": {
                "matrix": 8,
                "levels": 2,
                "strength": 0.9,
                "palette": ["#988fb2", "#baa5b0", "#dbb59c", "#f5be8e", "#ffebb8"],
                "dither_alpha": True,
                "anchor_space": "plane",
                "plane_offset": [0, 0],
            },
            "mask": {"kind": "rect", "x": 110, "y": 172, "w": 495, "h": 42, "feather": 6},
            "operators": [{"kind": "wrap_drift", "dx_per_loop": 64, "dy_per_loop": 0}],
        },
        {**mid_city, "z": 5},
        {**by_id["park_ground_and_puddles"], "z": 6},
        # Wave 2: Dynamic canopy-coupled cast shadow projected onto park lawn!
        {
            "id": "canopy_ground_shadow",
            "name": "Dynamic Wind-Coupled Canopy Ground Shadow",
            "kind": "cast_shadow",
            "z": 7,
            "source_layers": ["right_trees_canopy"],
            "color": [18, 34, 36, 88],
            "opacity": 255,
            "blend_mode": "normal",
            "shadow_offset": [-18.0, 122.0],
            "shadow_scale_y": 0.36,
            "shadow_skew_x": -0.22,
            "receiver_mask": {"kind": "png", "path": "layers/canopy_shadow_receiver_mask.png", "channel": "alpha"},
            "semantic_role": "lighting",
            "allow_holes": True,
        },
        # Wave 2: Source-linked planar reflection inside exact puddle basin!
        {
            "id": "wet_puddle_reflections",
            "name": "Source-Linked Puddle Planar Reflections",
            "kind": "planar_reflection",
            "z": 8,
            "source_layers": ["sky_gradient", "sun_disc_static", "drifting_clouds", "right_trees_canopy"],
            "mirror_y": 236.0,
            "ripple_field_id": "puddle_ripple",
            "ripple_amp_px": 1.4,
            "tint_color": "#203347",
            "tint_strength": 0.16,
            "opacity": 145,
            "blend_mode": "normal",
            "mask": {"kind": "png", "path": "layers/puddle_basin_mask.png", "channel": "alpha"},
            "semantic_role": "water",
            "material": "wet_park_ground",
            "connectivity_policy": "scatter",
            "allow_holes": True,
            "allow_hard_overlay_edges": True,
        },
        {**old_bldg, "z": 9},
        {**by_id["cat_sitting"], "z": 10},
        {**by_id["right_trees_trunks"], "z": 11},
        {
            "id": "canopy_underpaint",
            "name": "Shadowed Canopy Interior Underpainting",
            "kind": "pgrid",
            "z": 12,
            "source": "layers/canopy_underpaint_v2.pgrid",
            "static": True,
            "semantic_role": "foliage",
            "material": "park_foliage",
            "allow_holes": True,
        },
        {**canopy, "z": 13},
        {**indiv_leaves, "z": 14},
        # Wave 2: Procedural depth-occluded sunlight shafts originating from rising sun gap!
        {
            "id": "morning_sun_rays",
            "name": "Depth-Occluded Volumetric Morning Sun Rays",
            "kind": "sunlight",
            "z": 15,
            "color": [255, 242, 198, 108],
            "opacity": 145,
            "blend_mode": "screen",
            "shafts": [
                {"x_top": 308, "width_top": 42, "y_top": 95, "x_bottom": 182, "width_bottom": 96, "y_bottom": 345, "top_alpha": 195, "bottom_alpha": 24, "edge_softness": 0.42},
                {"x_top": 362, "width_top": 36, "y_top": 102, "x_bottom": 274, "width_bottom": 84, "y_bottom": 340, "top_alpha": 175, "bottom_alpha": 20, "edge_softness": 0.42},
                {"x_top": 418, "width_top": 30, "y_top": 115, "x_bottom": 355, "width_bottom": 72, "y_bottom": 335, "top_alpha": 145, "bottom_alpha": 16, "edge_softness": 0.45},
            ],
            "occlude_by_layers": ["old_building_corner", "cat_sitting", "right_trees_trunks", "right_trees_canopy"],
            "rim_preserve_px": 1,
            "operators": [{"kind": "opacity_pulse", "min_opacity": 215, "max_opacity": 255, "cycles_per_loop": 1, "phase_rad": 0.4}],
            "semantic_role": "vfx",
            "material": "sky_and_sun",
            "connectivity_policy": "scatter",
            "allow_holes": True,
            "allow_hard_overlay_edges": True,
        },
        {**by_id["post_rain_drips"], "z": 16},
        {**fg_grass, "z": 17},
        {
            **by_id["sunlit_dew_motes"],
            "z": 18,
            "count": 22,
            "opacity": 155,
            "operators": [{"kind": "oscillate", "field_id": "morning_breeze", "amp_x": 3.5, "amp_y": 2.0, "hysteresis_px": 0.25}],
        },
    ]

    v2_spec = {
        "schema": "pixelsmith-scene/1",
        "name": "morning_park_sunrise_v2",
        "canvas": {"width": 640, "height": 360},
        "color_mode": "rgba",
        "palette": base_spec["palette"],
        "frames": 24,
        "duration_ms": 125,
        "loop": True,
        "direction": "forward",
        "pivot_norm": [0.5, 0.0],
        "pivot_origin": "bottom_left",
        "fields": [
            {
                "id": "morning_breeze",
                "kind": "wind",
                "direction_deg": 10.0,
                "wavelength_px": 260.0,
                "cycles_per_loop": 1,
                "strength": 0.0,
                "gust_amp": 1.0,
                "phase_rad": 0.0,
            },
            {
                "id": "puddle_ripple",
                "kind": "water_current",
                "direction_deg": 90.0,
                "wavelength_px": 14.0,
                "cycles_per_loop": 1,
                "strength": 0.0,
                "gust_amp": 1.0,
                "phase_rad": 0.0,
            },
        ],
        "layers": v2_layers,
    }

    scene_path = v2_src / "scene.json"
    scene_path.write_text(json.dumps(v2_spec, indent=2), encoding="utf-8")

    print("[1/4] Building Morning Park v2 three-form package (+ APNG + Aseprite CLI)...")
    build_scene_package(
        scene_path,
        v2_pkg,
        emit_apng=True,
        emit_sheet=False,
        verify=True,
        aseprite_cli=ASEPRITE_CLI if ASEPRITE_CLI.exists() else None,
    )
    ver = verify_output_package(v2_pkg, aseprite_exe=ASEPRITE_CLI if ASEPRITE_CLI.exists() else None)
    print(f"      Package verify: passed={ver['passed']} ({len(ver['checks'])} checks)")

    print("[2/4] Running full Scene QA & Wave 1+2 forensic metrics...")
    sp, bdir = load_scene_spec(scene_path)
    rend = render_scene_layers(sp, base_dir=bdir)
    comp, lf = composite_scene_frames(sp, rend)
    qa = evaluate_scene_qa(
        sp,
        comp,
        layer_frames=lf,
        layer_meta=rend["layer_meta"],
        detail_telemetry=rend,
        base_dir=bdir,
    )

    # Measure key before-vs-after metrics directly!
    # 1. Sunlight bleed inside interior of cat / building / trunks / canopy (eroded by 1px for rim_preserve_px=1)
    sun_bleed = {}
    for occ_id in ("cat_sitting", "old_building_corner", "right_trees_trunks", "right_trees_canopy"):
        worst = 0
        for fi in range(24):
            occ_int = _erode_box(lf[occ_id][fi][..., 3] > 0, 1)
            sun_m = lf["morning_sun_rays"][fi][..., 3] > 0
            worst = max(worst, int((occ_int & sun_m).sum()))
        sun_bleed[occ_id] = worst

    # 2. Moving canopy ground shadow px count
    sh_frames = lf["canopy_ground_shadow"]
    sh_moving_px = int(
        np.any(np.stack([sh_frames[i][..., 3] != sh_frames[0][..., 3] for i in range(1, 24)], axis=0), axis=0).sum()
    )
    sh_area_f0 = int((sh_frames[0][..., 3] > 0).sum())

    # 3. Reflection moving px count
    rf_frames = lf["wet_puddle_reflections"]
    rf_area_f0 = int((rf_frames[0][..., 3] > 0).sum())
    rf_moving_px = int(
        np.any(np.stack([np.any(rf_frames[i] != rf_frames[0], axis=-1) for i in range(1, 24)], axis=0), axis=0).sum()
    )

    # 4. Patch byte size reduction vs baseline (4.41 MB)
    v2_patch_bytes = sum(p.stat().st_size for p in (v2_src / "anims").rglob("*.patch"))
    base_patch_bytes = sum(p.stat().st_size for p in (mp_src / "anims").rglob("*.patch"))

    # 5. Mist A-B-A & seam
    mist_t = evaluate_temporal_metrics_sequence(lf["morning_city_mist"], include_seam=True)
    mist_steps = mist_t["screen_space_churn"]["per_step_visible_combined_px"]
    comp_t = evaluate_temporal_metrics_sequence(comp, include_seam=True)

    # 6. Compare against baseline composite A-B-A
    base_comp = [
        np.asarray(Image.open(ROOT / "out" / "morning_park_baseline" / "composite_frames" / f"{fi:03d}.png").convert("RGBA"), dtype=np.uint8)
        for fi in range(24)
    ]
    base_comp_t = evaluate_temporal_metrics_sequence(base_comp, include_seam=True)

    print("[3/4] Rendering native 1x and 2x before-vs-after visual review plates...")
    plates_dir = Path(plates_dir) if plates_dir is not None else (ROOT / "out" / "morning_park_v2_plates")
    plates_dir.mkdir(parents=True, exist_ok=True)

    # Plate 1: Native 1x full frame comparison (Baseline f00 / v2 f00 / Baseline f12 / v2 f12)
    p1 = Image.new("RGB", (640 * 2 + 12, 360 * 2 + 52), (18, 20, 26))
    d1 = ImageDraw.Draw(p1)
    d1.text((8, 6), "Frozen Baseline — Native 1x (f00 top, f12 bottom)", fill=(255, 160, 150))
    d1.text((652, 6), "Morning Park v2 (Wave 1+2) — Native 1x (f00 top, f12 bottom)", fill=(170, 255, 190))
    p1.paste(Image.fromarray(base_comp[0], "RGBA").convert("RGB"), (0, 26))
    p1.paste(Image.fromarray(comp[0], "RGBA").convert("RGB"), (652, 26))
    p1.paste(Image.fromarray(base_comp[12], "RGBA").convert("RGB"), (0, 360 + 40))
    p1.paste(Image.fromarray(comp[12], "RGBA").convert("RGB"), (652, 360 + 40))
    p1_path = plates_dir / "baseline_vs_v2_native_1x.png"
    p1.save(p1_path)

    # Plate 2: 2x Focal Crops (Row 0: Cat + Occluded Sun Rays + Puddle; Row 1: Canopy + Dynamic Ground Shadow)
    crops_spec = [
        ("Cat, Occluded Sun Rays & Puddle Reflection (f06)", (95, 175, 310, 165), 6),
        ("Oak Canopy (0px Tear) & Dynamic Ground Shadow (f06)", (315, 25, 310, 295), 6),
    ]
    p2 = Image.new("RGB", (310 * 4 + 24, (165 + 295) * 2 + 70), (18, 20, 26))
    d2 = ImageDraw.Draw(p2)
    y_cur = 8
    for title, (cx, cy, cw, ch), fi in crops_spec:
        d2.text((8, y_cur), f"BASELINE — {title}", fill=(255, 160, 150))
        d2.text((cw * 2 + 16, y_cur), f"MORNING PARK V2 — {title}", fill=(170, 255, 190))
        y_cur += 20
        cb = Image.fromarray(base_comp[fi][cy : cy + ch, cx : cx + cw], "RGBA").convert("RGB").resize((cw * 2, ch * 2), Image.Resampling.NEAREST)
        cv = Image.fromarray(comp[fi][cy : cy + ch, cx : cx + cw], "RGBA").convert("RGB").resize((cw * 2, ch * 2), Image.Resampling.NEAREST)
        p2.paste(cb, (0, y_cur))
        p2.paste(cv, (cw * 2 + 16, y_cur))
        y_cur += ch * 2 + 14
    p2_path = plates_dir / "baseline_vs_v2_focal_2x.png"
    p2.save(p2_path)

    print("[4/4] Writing forensic report...")
    rep = {
        "package_verify_passed": bool(ver["passed"]),
        "package_verify_checks": len(ver["checks"]),
        "qa_tiers": {
            "tier1": qa["tier1_invariants"],
            "tier2": qa["tier2_contracts"],
            "tier3_count": qa["tier3_heuristics"]["count"],
            "indeterminate_count": len(qa["indeterminate_checks"]),
        },
        "motion_coverage_integrity": qa["metrics"].get("motion_coverage_integrity"),
        "baseline_vs_v2": {
            "composite_visible_aba_events": {
                "baseline": base_comp_t["screen_space_aba"]["visible_combined"]["event_occurrences"],
                "v2": comp_t["screen_space_aba"]["visible_combined"]["event_occurrences"],
            },
            "composite_visible_aba_unique_coords": {
                "baseline": base_comp_t["screen_space_aba"]["visible_combined"]["unique_coords"],
                "v2": comp_t["screen_space_aba"]["visible_combined"]["unique_coords"],
            },
            "mist_visible_aba_events": {
                "baseline_recorded": 39759,
                "v2": mist_t["screen_space_aba"]["visible_combined"]["event_occurrences"],
            },
            "mist_seam_ratio": round(mist_steps[-1] / max(1.0, float(np.mean(mist_steps[:-1]))), 3),
            "sun_rays_interior_bleed_px_v2": sun_bleed,
            "canopy_ground_shadow_v2": {"area_f0_px": sh_area_f0, "moving_px_across_loop": sh_moving_px},
            "puddle_planar_reflection_v2": {"area_f0_px": rf_area_f0, "moving_px_across_loop": rf_moving_px},
            "patch_dump_bytes": {
                "baseline": base_patch_bytes,
                "v2": v2_patch_bytes,
                "reduction_pct": round(100.0 * (1.0 - v2_patch_bytes / max(1, base_patch_bytes)), 1),
            },
        },
        "plates": {"native_1x": str(p1_path), "focal_2x": str(p2_path)},
    }
    rep_path = Path(report_path) if report_path is not None else (ROOT / "docs" / "plans" / "wave0" / "morning_park_v2_forensics.json")
    rep_path.parent.mkdir(parents=True, exist_ok=True)
    rep_path.write_text(json.dumps(rep, indent=2), encoding="utf-8")

    if build_review_pack:
        from pixelsmith.review_pack import generate_scene_review_pack
        rp_dir = v2_pkg / "review_pack"
        generate_scene_review_pack(
            sp,
            comp,
            rp_dir,
            scene_path=scene_path,
            base_dir=bdir,
            layer_frames=lf,
            layer_meta=rend["layer_meta"],
            qa_report=qa,
        )
        rep["review_pack"] = str(rp_dir / "index.html")
        rep_path.write_text(json.dumps(rep, indent=2), encoding="utf-8")

    print(json.dumps(rep, indent=2))
    return rep


def _main() -> None:
    ap = argparse.ArgumentParser(description="Build Morning Park v2 package & forensics.")
    ap.add_argument("--out-src", type=Path, default=None)
    ap.add_argument("--out-pkg", type=Path, default=None)
    ap.add_argument("--plates-dir", type=Path, default=None)
    ap.add_argument("--report-path", type=Path, default=None)
    ap.add_argument("--review-pack", action="store_true")
    args = ap.parse_args()
    build_morning_park_v2(
        out_src=args.out_src,
        out_pkg=args.out_pkg,
        plates_dir=args.plates_dir,
        report_path=args.report_path,
        build_review_pack=bool(args.review_pack),
    )


if __name__ == "__main__":
    _main()
