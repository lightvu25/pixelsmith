"""Pixelsmith 2.5D Rig Schema (`pixelsmith-rig25d/1`), archetype presets, pose tables, and non-clamping IK validation."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .anatomy import (
    PART_NONE,
    SpecError,
    _extract_enclosed_holes,
    apply_m1_patch,
    check_closed_keys,
    check_no_approval_keys,
    establish_trusted_workspace_root,
    init_m1_frame0,
    is_int_strict,
    is_num_strict,
    is_symlink_or_junction,
    load_anatomy,
    save_parts_grid,
    verify_entry_contained,
    write_anatomy_lock,
)
from .anchors import (
    ATTACHMENT_SHAPES,
    build_anchors_doc,
    extract_anchors_from_frames,
    save_anchors,
)
from .choreo import ACTION_CLASSES, V1_PHASES, validate_choreography
from .grid import TRANSPARENT, Grid, load_grid
from .ground import clamp_grid_to_ground_y, is_detail_overlay_layer
from .kinematics import solve_two_bone_2d
from .layers import SEG_NONE, apply_m2_patch, init_m2_frame0, load_layers, save_mask_grid, save_segments_grid
from .motion_plan import load_motion_plan
from .normal_map import NORMAL_Y_CONVENTIONS, encode_normal_rgba, normalize_y_convention
from .palette import CHARSET, load_palette, parse_hex, srgb_to_lab, to_hex
from .rotate import resolve_joint_pivot, rotate_point
from .visual_plan import new_visual_plan, validate_visual_plan

RIG25D_SCHEMA = "pixelsmith-rig25d/1"
NORMAL_CACHE_SCHEMA = "pixelsmith-normal-cache/1"

ARCHETYPES: Tuple[str, ...] = ("humanoid", "heavy_boss", "quadruped", "slime_blob")
CYCLIC_ACTIONS = frozenset({"idle", "walk", "run"})
SURFACE_DETAIL_PRESETS: Tuple[str, ...] = (
    "auto",
    "armored",
    "organic_muscle",
    "cloth_draped",
    "chitin_plates",
    "slime_translucent",
    "none",
)
JOINT_SHADING_MODES: Tuple[str, ...] = ("seamless", "articulated")
_ARCHETYPE_AUTO_SURFACE: Dict[str, str] = {
    "humanoid": "armored",
    "heavy_boss": "chitin_plates",
    "quadruped": "organic_muscle",
    "slime_blob": "slime_translucent",
}


class Rig25DError(SpecError):
    """Schema, preset, or validation error for pixelsmith-rig25d/1 rigs."""


_RIG_TOP_REQ = {"schema", "archetype", "canvas_size", "palette", "proportions", "ik_chains", "actions"}
_RIG_TOP_OPT = {"notes", "surface_detail", "ground_y", "style_3d", "attachments"}
_SURFACE_DETAIL_OPT = {"preset", "ao_strength", "rim_highlight", "uv_lock", "part_overrides", "joint_shading"}
_SURFACE_PART_OVERRIDE_OPT = {"preset", "bands", "joint_accent", "grit"}
_STYLE_3D_OPT = {"outline", "cel_bands", "surface_detail", "cel_only", "camera_elevation_deg", "light_dir", "joint_shading"}
_STYLE_3D_OUTLINES = ("selective", "single_color", "lineless")
_ATTACHMENT_REQ = {"id", "mount", "shape", "length_px", "width_px"}
_ATTACHMENT_OPT = {"angle_offset_deg", "offset_px", "color_indices", "anchors"}
_MOUNT_CHAIN_ALIASES: Dict[str, Tuple[Tuple[str, ...], str]] = {
    "arm_r": (("hand_r", "fore_r", "pseudopod_r"), "chain_tip"),
    "arm_l": (("hand_l", "fore_l", "pseudopod_l"), "chain_tip"),
    "leg_r": (("foot_r", "hind_r"), "chain_tip"),
    "leg_l": (("foot_l", "hind_l"), "chain_tip"),
    "shoulder_r": (("hand_r", "fore_r", "pseudopod_r"), "chain_origin"),
    "shoulder_l": (("hand_l", "fore_l", "pseudopod_l"), "chain_origin"),
}


def _resolve_attachment_mount(mount: str, chains: Dict[str, Any]) -> Tuple[str, str]:
    """Resolve an attachment `mount` name to `(target_part, anchor_kind)`."""
    if mount in ("torso", "head"):
        return (mount, "body")
    if mount in chains:
        return (mount, "chain_tip")
    alias = _MOUNT_CHAIN_ALIASES.get(mount)
    if alias is not None:
        cands, kind = alias
        for cname in cands:
            if cname in chains:
                return (cname, kind)
    raise Rig25DError(
        f"unknown-reference-id: attachment mount {mount!r} does not match torso/head or any IK chain ({sorted(chains)})",
        code="unknown-reference-id",
    )

_PROP_REQ = {
    "root_height_px",
    "torso_height_px",
    "torso_width_px",
    "head_radius_px",
    "shoulder_half_width_px",
    "hip_half_width_px",
    "limb_upper_px",
    "limb_lower_px",
    "depth_thickness_px",
    "squash_bias",
}

_CHAIN_REQ = {"origin", "l1", "l2"}
_CHAIN_OPT = {"bend_sign"}

_POSE_REQ = {"t", "torso_yaw_deg", "torso_lean_deg", "ik_targets"}
_POSE_OPT = {"root_offset", "squash", "depth_offset", "head_yaw_deg", "phase"}


def _pose(
    t: float,
    yaw: float,
    lean: float,
    targets: Dict[str, Tuple[float, float]],
    *,
    root_offset: Tuple[float, float] = (0.0, 0.0),
    squash: Tuple[float, float] = (1.0, 1.0),
    depth_offset: float = 0.0,
    head_yaw_deg: float = 0.0,
    phase: Optional[str] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "t": float(t),
        "torso_yaw_deg": float(yaw),
        "torso_lean_deg": float(lean),
        "ik_targets": {k: [float(v[0]), float(v[1])] for k, v in targets.items()},
        "root_offset": [float(root_offset[0]), float(root_offset[1])],
        "squash": [float(squash[0]), float(squash[1])],
        "depth_offset": float(depth_offset),
        "head_yaw_deg": float(head_yaw_deg),
    }
    if phase is not None:
        out["phase"] = str(phase)
    return out


def _humanoid_preset() -> Dict[str, Any]:
    proportions = {
        "root_height_px": 20.0,
        "torso_height_px": 16.0,
        "torso_width_px": 12.0,
        "head_radius_px": 6.0,
        "shoulder_half_width_px": 7.0,
        "hip_half_width_px": 4.0,
        "limb_upper_px": 9.5,
        "limb_lower_px": 9.0,
        "depth_thickness_px": 6.0,
        "squash_bias": 1.0,
    }
    ik_chains = {
        "hand_l": {"origin": [-7.0, 34.0], "l1": 9.0, "l2": 8.0, "bend_sign": -1},
        "hand_r": {"origin": [7.0, 34.0], "l1": 9.0, "l2": 8.0, "bend_sign": 1},
        "foot_l": {"origin": [-4.0, 20.0], "l1": 10.0, "l2": 10.0, "bend_sign": 1},
        "foot_r": {"origin": [4.0, 20.0], "l1": 10.0, "l2": 10.0, "bend_sign": -1},
    }
    actions = {
        "idle": [
            _pose(0.0, 8.0, 1.0, {"hand_l": (-11.0, 23.0), "hand_r": (11.0, 23.0), "foot_l": (-5.0, 3.0), "foot_r": (5.0, 3.0)}, phase="inhale"),
            _pose(0.35, 10.0, 2.5, {"hand_l": (-11.5, 22.0), "hand_r": (11.5, 22.0), "foot_l": (-5.0, 3.0), "foot_r": (5.0, 3.0)}, root_offset=(0.0, -1.0), squash=(1.03, 0.97), phase="peak"),
            _pose(0.70, 7.0, 0.5, {"hand_l": (-10.5, 23.5), "hand_r": (10.5, 23.5), "foot_l": (-5.0, 3.0), "foot_r": (5.0, 3.0)}, root_offset=(0.0, 0.5), squash=(0.99, 1.01), phase="exhale"),
            _pose(1.0, 8.0, 1.0, {"hand_l": (-11.0, 23.0), "hand_r": (11.0, 23.0), "foot_l": (-5.0, 3.0), "foot_r": (5.0, 3.0)}, phase="settle"),
        ],
        "walk": [
            _pose(0.0, 6.0, 4.0, {"hand_l": (-2.0, 24.0), "hand_r": (2.0, 24.0), "foot_l": (-9.0, 3.0), "foot_r": (8.0, 4.0)}, phase="contact"),
            _pose(0.2, 3.0, 5.0, {"hand_l": (-6.0, 23.0), "hand_r": (6.0, 23.0), "foot_l": (-5.0, 3.0), "foot_r": (4.0, 7.0)}, root_offset=(0.0, -1.0), squash=(1.04, 0.96), phase="down"),
            _pose(0.4, 0.0, 4.0, {"hand_l": (-10.0, 23.0), "hand_r": (10.0, 23.0), "foot_l": (-1.0, 3.0), "foot_r": (1.0, 8.0)}, root_offset=(0.0, 1.0), phase="passing"),
            _pose(0.6, -6.0, 4.0, {"hand_l": (-2.0, 24.0), "hand_r": (2.0, 24.0), "foot_l": (6.0, 5.0), "foot_r": (-6.0, 4.0)}, phase="contact"),
            _pose(0.8, -3.0, 5.0, {"hand_l": (-6.0, 23.0), "hand_r": (6.0, 23.0), "foot_l": (4.0, 7.0), "foot_r": (-5.0, 3.0)}, root_offset=(0.0, -1.0), squash=(1.04, 0.96), phase="down"),
            _pose(1.0, 6.0, 4.0, {"hand_l": (-2.0, 24.0), "hand_r": (2.0, 24.0), "foot_l": (-9.0, 3.0), "foot_r": (8.0, 4.0)}, phase="contact"),
        ],
        "run": [
            _pose(0.0, 10.0, 12.0, {"hand_l": (2.0, 26.0), "hand_r": (-1.0, 25.0), "foot_l": (-12.0, 5.0), "foot_r": (11.0, 6.0)}, root_offset=(0.0, -1.5), squash=(1.06, 0.94), phase="contact"),
            _pose(0.25, 4.0, 14.0, {"hand_l": (-8.0, 25.0), "hand_r": (9.0, 25.0), "foot_l": (-4.0, 4.0), "foot_r": (5.0, 10.0)}, root_offset=(0.0, 1.5), squash=(0.95, 1.05), phase="passing"),
            _pose(0.5, -10.0, 12.0, {"hand_l": (-12.0, 25.0), "hand_r": (2.0, 26.0), "foot_l": (7.0, 6.0), "foot_r": (-7.0, 6.0)}, root_offset=(0.0, -1.5), squash=(1.06, 0.94), phase="contact"),
            _pose(0.75, -4.0, 14.0, {"hand_l": (-7.0, 26.0), "hand_r": (8.0, 25.0), "foot_l": (5.0, 10.0), "foot_r": (-4.0, 4.0)}, root_offset=(0.0, 1.5), squash=(0.95, 1.05), phase="passing"),
            _pose(1.0, 10.0, 12.0, {"hand_l": (2.0, 26.0), "hand_r": (-1.0, 25.0), "foot_l": (-12.0, 5.0), "foot_r": (11.0, 6.0)}, root_offset=(0.0, -1.5), squash=(1.06, 0.94), phase="contact"),
        ],
        "attack": [
            _pose(0.0, 8.0, 2.0, {"hand_l": (-11.0, 23.0), "hand_r": (11.0, 23.0), "foot_l": (-5.0, 3.0), "foot_r": (5.0, 3.0)}, phase="neutral"),
            _pose(0.25, -26.0, -10.0, {"hand_l": (-13.0, 29.0), "hand_r": (1.0, 44.0), "foot_l": (-7.0, 3.0), "foot_r": (6.0, 4.0)}, root_offset=(-1.5, -1.0), squash=(1.06, 0.94), depth_offset=-1.5, phase="anticipation"),
            _pose(0.55, 32.0, 18.0, {"hand_l": (-10.0, 26.0), "hand_r": (19.5, 24.5), "foot_l": (-10.0, 3.0), "foot_r": (9.0, 3.0)}, root_offset=(3.0, -1.0), squash=(0.94, 1.06), depth_offset=2.5, phase="strike"),
            _pose(0.76, 22.0, 12.0, {"hand_l": (-11.0, 24.0), "hand_r": (17.0, 22.0), "foot_l": (-8.0, 3.0), "foot_r": (8.0, 3.0)}, root_offset=(2.0, -1.0), phase="follow_through"),
            _pose(1.0, 8.0, 2.0, {"hand_l": (-11.0, 23.0), "hand_r": (11.0, 23.0), "foot_l": (-5.0, 3.0), "foot_r": (5.0, 3.0)}, phase="recovery"),
        ],
        "jump": [
            _pose(0.0, 6.0, 10.0, {"hand_l": (-12.0, 24.0), "hand_r": (12.0, 24.0), "foot_l": (-6.0, 5.0), "foot_r": (6.0, 5.0)}, root_offset=(0.0, -2.5), squash=(1.12, 0.88), phase="takeoff"),
            _pose(0.3, 4.0, 2.0, {"hand_l": (-14.0, 40.0), "hand_r": (14.0, 40.0), "foot_l": (-5.0, 8.0), "foot_r": (5.0, 10.0)}, root_offset=(0.0, 5.0), squash=(0.9, 1.12), phase="apex"),
            _pose(0.55, 4.0, -2.0, {"hand_l": (-15.0, 41.0), "hand_r": (15.0, 41.0), "foot_l": (-6.0, 9.0), "foot_r": (6.0, 9.0)}, root_offset=(0.0, 6.0), squash=(0.96, 1.04), phase="apex"),
            _pose(0.8, 6.0, 8.0, {"hand_l": (-13.0, 32.0), "hand_r": (13.0, 32.0), "foot_l": (-6.0, 4.0), "foot_r": (6.0, 4.0)}, root_offset=(0.0, 1.0), squash=(0.94, 1.06), phase="fall"),
            _pose(1.0, 6.0, 6.0, {"hand_l": (-11.0, 22.0), "hand_r": (11.0, 22.0), "foot_l": (-7.0, 3.0), "foot_r": (7.0, 3.0)}, root_offset=(0.0, -2.0), squash=(1.14, 0.86), phase="land"),
        ],
        "death": [
            _pose(0.0, 8.0, 2.0, {"hand_l": (-11.0, 23.0), "hand_r": (11.0, 23.0), "foot_l": (-5.0, 3.0), "foot_r": (5.0, 3.0)}, phase="neutral"),
            _pose(0.25, -14.0, -12.0, {"hand_l": (-13.0, 30.0), "hand_r": (13.0, 31.0), "foot_l": (-6.0, 4.0), "foot_r": (6.0, 4.0)}, root_offset=(-1.0, 0.0), phase="anticipation"),
            _pose(0.6, -28.0, -45.0, {"hand_l": (-14.0, 24.0), "hand_r": (13.0, 22.0), "foot_l": (-8.0, 5.0), "foot_r": (7.0, 5.0)}, root_offset=(-2.0, -4.0), squash=(1.08, 0.92), phase="fall"),
            _pose(1.0, -35.0, -78.0, {"hand_l": (-14.0, 20.0), "hand_r": (13.0, 20.0), "foot_l": (-9.0, 4.0), "foot_r": (8.0, 4.0)}, root_offset=(-3.0, -10.0), squash=(1.18, 0.82), phase="settle"),
        ],
    }
    return {"proportions": proportions, "ik_chains": ik_chains, "actions": actions}


def _heavy_boss_preset() -> Dict[str, Any]:
    proportions = {
        "root_height_px": 18.0,
        "torso_height_px": 20.0,
        "torso_width_px": 20.0,
        "head_radius_px": 7.0,
        "shoulder_half_width_px": 12.0,
        "hip_half_width_px": 7.0,
        "limb_upper_px": 11.0,
        "limb_lower_px": 10.0,
        "depth_thickness_px": 10.0,
        "squash_bias": 0.85,
    }
    ik_chains = {
        "hand_l": {"origin": [-12.0, 36.0], "l1": 11.0, "l2": 10.0, "bend_sign": -1},
        "hand_r": {"origin": [12.0, 36.0], "l1": 11.0, "l2": 10.0, "bend_sign": 1},
        "foot_l": {"origin": [-7.0, 18.0], "l1": 9.0, "l2": 9.0, "bend_sign": 1},
        "foot_r": {"origin": [7.0, 18.0], "l1": 9.0, "l2": 9.0, "bend_sign": -1},
    }
    actions = {
        "idle": [
            _pose(0.0, 6.0, 3.0, {"hand_l": (-16.0, 21.0), "hand_r": (16.0, 21.0), "foot_l": (-8.0, 3.0), "foot_r": (8.0, 3.0)}, phase="inhale"),
            _pose(0.35, 8.0, 5.0, {"hand_l": (-17.0, 20.0), "hand_r": (17.0, 20.0), "foot_l": (-8.0, 3.0), "foot_r": (8.0, 3.0)}, root_offset=(0.0, -1.0), squash=(1.04, 0.96), phase="peak"),
            _pose(0.7, 5.0, 2.0, {"hand_l": (-16.0, 22.0), "hand_r": (16.0, 22.0), "foot_l": (-8.0, 3.0), "foot_r": (8.0, 3.0)}, phase="exhale"),
            _pose(1.0, 6.0, 3.0, {"hand_l": (-16.0, 21.0), "hand_r": (16.0, 21.0), "foot_l": (-8.0, 3.0), "foot_r": (8.0, 3.0)}, phase="settle"),
        ],
        "walk": [
            _pose(0.0, 8.0, 6.0, {"hand_l": (-10.0, 21.0), "hand_r": (15.0, 21.0), "foot_l": (-11.0, 3.0), "foot_r": (10.0, 4.0)}, phase="contact"),
            _pose(0.25, 0.0, 7.0, {"hand_l": (-15.0, 20.0), "hand_r": (15.0, 20.0), "foot_l": (-7.0, 3.0), "foot_r": (7.0, 6.0)}, root_offset=(0.0, -1.5), squash=(1.05, 0.95), phase="down"),
            _pose(0.5, -8.0, 6.0, {"hand_l": (-15.0, 21.0), "hand_r": (10.0, 21.0), "foot_l": (2.0, 5.0), "foot_r": (-3.0, 4.0)}, phase="contact"),
            _pose(0.75, 0.0, 7.0, {"hand_l": (-15.0, 20.0), "hand_r": (15.0, 20.0), "foot_l": (2.0, 7.0), "foot_r": (-2.0, 4.0)}, root_offset=(0.0, -1.5), squash=(1.05, 0.95), phase="down"),
            _pose(1.0, 8.0, 6.0, {"hand_l": (-10.0, 21.0), "hand_r": (15.0, 21.0), "foot_l": (-11.0, 3.0), "foot_r": (10.0, 4.0)}, phase="contact"),
        ],
        "run": [
            _pose(0.0, 12.0, 14.0, {"hand_l": (-7.0, 24.0), "hand_r": (17.0, 22.0), "foot_l": (-13.0, 4.0), "foot_r": (12.0, 5.0)}, root_offset=(0.0, -1.5), squash=(1.06, 0.94), phase="contact"),
            _pose(0.25, 2.0, 16.0, {"hand_l": (-14.0, 22.0), "hand_r": (14.0, 24.0), "foot_l": (-7.0, 3.0), "foot_r": (7.0, 8.0)}, root_offset=(0.0, 1.0), phase="passing"),
            _pose(0.5, -12.0, 14.0, {"hand_l": (-17.0, 22.0), "hand_r": (7.0, 24.0), "foot_l": (3.0, 6.0), "foot_r": (-3.0, 5.0)}, root_offset=(0.0, -1.5), squash=(1.06, 0.94), phase="contact"),
            _pose(0.75, -2.0, 16.0, {"hand_l": (-14.0, 24.0), "hand_r": (14.0, 22.0), "foot_l": (4.0, 8.0), "foot_r": (-2.0, 4.0)}, root_offset=(0.0, 1.0), phase="passing"),
            _pose(1.0, 12.0, 14.0, {"hand_l": (-7.0, 24.0), "hand_r": (17.0, 22.0), "foot_l": (-13.0, 4.0), "foot_r": (12.0, 5.0)}, root_offset=(0.0, -1.5), squash=(1.06, 0.94), phase="contact"),
        ],
        "attack": [
            _pose(0.0, 6.0, 3.0, {"hand_l": (-16.0, 21.0), "hand_r": (16.0, 21.0), "foot_l": (-8.0, 3.0), "foot_r": (8.0, 3.0)}, phase="neutral"),
            _pose(0.28, -28.0, -10.0, {"hand_l": (-18.0, 32.0), "hand_r": (5.0, 50.0), "foot_l": (-10.0, 3.0), "foot_r": (9.0, 4.0)}, root_offset=(-1.5, -1.5), squash=(1.08, 0.92), depth_offset=-2.0, phase="anticipation"),
            _pose(0.56, 32.0, 18.0, {"hand_l": (-14.0, 25.0), "hand_r": (25.0, 21.5), "foot_l": (-12.0, 3.0), "foot_r": (11.0, 3.0)}, root_offset=(3.0, -2.0), squash=(1.1, 0.9), depth_offset=3.0, phase="strike"),
            _pose(0.78, 18.0, 10.0, {"hand_l": (-15.0, 22.0), "hand_r": (21.5, 19.5), "foot_l": (-10.0, 3.0), "foot_r": (10.0, 3.0)}, root_offset=(1.5, -1.0), phase="follow_through"),
            _pose(1.0, 6.0, 3.0, {"hand_l": (-16.0, 21.0), "hand_r": (16.0, 21.0), "foot_l": (-8.0, 3.0), "foot_r": (8.0, 3.0)}, phase="recovery"),
        ],
        "jump": [
            _pose(0.0, 4.0, 12.0, {"hand_l": (-17.0, 22.0), "hand_r": (17.0, 22.0), "foot_l": (-9.0, 4.0), "foot_r": (9.0, 4.0)}, root_offset=(0.0, -3.0), squash=(1.14, 0.86), phase="takeoff"),
            _pose(0.35, 2.0, 2.0, {"hand_l": (-19.0, 45.0), "hand_r": (19.0, 45.0), "foot_l": (-8.0, 7.0), "foot_r": (8.0, 8.0)}, root_offset=(0.0, 4.0), squash=(0.92, 1.08), phase="apex"),
            _pose(0.7, 4.0, 8.0, {"hand_l": (-18.0, 34.0), "hand_r": (18.0, 34.0), "foot_l": (-8.0, 4.0), "foot_r": (8.0, 4.0)}, root_offset=(0.0, 1.0), phase="fall"),
            _pose(1.0, 6.0, 8.0, {"hand_l": (-16.0, 20.0), "hand_r": (16.0, 20.0), "foot_l": (-10.0, 3.0), "foot_r": (10.0, 3.0)}, root_offset=(0.0, -3.0), squash=(1.15, 0.85), phase="land"),
        ],
        "death": [
            _pose(0.0, 6.0, 3.0, {"hand_l": (-16.0, 21.0), "hand_r": (16.0, 21.0), "foot_l": (-8.0, 3.0), "foot_r": (8.0, 3.0)}, phase="neutral"),
            _pose(0.3, -15.0, -10.0, {"hand_l": (-18.0, 28.0), "hand_r": (18.0, 28.0), "foot_l": (-9.0, 4.0), "foot_r": (9.0, 4.0)}, root_offset=(-1.0, -1.0), phase="anticipation"),
            _pose(0.65, -28.0, -40.0, {"hand_l": (-18.0, 22.0), "hand_r": (18.0, 21.0), "foot_l": (-10.0, 4.0), "foot_r": (10.0, 4.0)}, root_offset=(-2.0, -5.0), squash=(1.1, 0.9), phase="fall"),
            _pose(1.0, -35.0, -72.0, {"hand_l": (-17.0, 19.0), "hand_r": (17.0, 19.0), "foot_l": (-10.0, 4.0), "foot_r": (10.0, 4.0)}, root_offset=(-3.0, -10.0), squash=(1.2, 0.8), phase="settle"),
        ],
    }
    return {"proportions": proportions, "ik_chains": ik_chains, "actions": actions}


def _quadruped_preset() -> Dict[str, Any]:
    proportions = {
        "root_height_px": 22.0,
        "torso_height_px": 10.0,
        "torso_width_px": 26.0,
        "head_radius_px": 5.5,
        "shoulder_half_width_px": 11.5,
        "hip_half_width_px": 10.0,
        "limb_upper_px": 11.0,
        "limb_lower_px": 11.0,
        "depth_thickness_px": 8.0,
        "squash_bias": 0.9,
    }
    ik_chains = {
        "fore_l": {"origin": [10.0, 22.0], "l1": 11.0, "l2": 11.0, "bend_sign": 1},
        "fore_r": {"origin": [13.0, 22.0], "l1": 11.0, "l2": 11.0, "bend_sign": 1},
        "hind_l": {"origin": [-11.0, 22.0], "l1": 11.0, "l2": 11.0, "bend_sign": -1},
        "hind_r": {"origin": [-8.0, 22.0], "l1": 11.0, "l2": 11.0, "bend_sign": -1},
    }
    actions = {
        "idle": [
            _pose(0.0, 4.0, 0.0, {"fore_l": (11.0, 4.0), "fore_r": (14.0, 4.0), "hind_l": (-12.0, 4.0), "hind_r": (-9.0, 4.0)}, phase="inhale"),
            _pose(0.35, 6.0, 1.5, {"fore_l": (11.0, 4.0), "fore_r": (14.0, 4.0), "hind_l": (-12.0, 4.0), "hind_r": (-9.0, 4.0)}, root_offset=(0.0, -0.8), squash=(1.03, 0.97), phase="peak"),
            _pose(0.7, 3.0, -0.5, {"fore_l": (11.0, 4.0), "fore_r": (14.0, 4.0), "hind_l": (-12.0, 4.0), "hind_r": (-9.0, 4.0)}, root_offset=(0.0, 0.4), phase="exhale"),
            _pose(1.0, 4.0, 0.0, {"fore_l": (11.0, 4.0), "fore_r": (14.0, 4.0), "hind_l": (-12.0, 4.0), "hind_r": (-9.0, 4.0)}, phase="settle"),
        ],
        "walk": [
            _pose(0.0, 4.0, 2.0, {"fore_l": (6.0, 4.0), "fore_r": (18.0, 5.0), "hind_l": (-6.0, 5.0), "hind_r": (-14.0, 4.0)}, phase="contact"),
            _pose(0.25, 0.0, 3.0, {"fore_l": (10.0, 4.0), "fore_r": (13.0, 8.0), "hind_l": (-11.0, 4.0), "hind_r": (-9.0, 7.0)}, root_offset=(0.0, -1.0), phase="passing"),
            _pose(0.5, -4.0, 2.0, {"fore_l": (16.0, 5.0), "fore_r": (8.0, 4.0), "hind_l": (-16.0, 4.0), "hind_r": (-4.0, 5.0)}, phase="contact"),
            _pose(0.75, 0.0, 3.0, {"fore_l": (11.0, 8.0), "fore_r": (13.0, 4.0), "hind_l": (-11.0, 7.0), "hind_r": (-9.0, 4.0)}, root_offset=(0.0, -1.0), phase="passing"),
            _pose(1.0, 4.0, 2.0, {"fore_l": (6.0, 4.0), "fore_r": (18.0, 5.0), "hind_l": (-6.0, 5.0), "hind_r": (-14.0, 4.0)}, phase="contact"),
        ],
        "run": [
            _pose(0.0, 6.0, 8.0, {"fore_l": (19.0, 6.0), "fore_r": (21.0, 7.0), "hind_l": (-19.0, 6.0), "hind_r": (-17.0, 7.0)}, root_offset=(0.0, 1.5), squash=(1.06, 0.94), phase="apex"),
            _pose(0.25, 2.0, 4.0, {"fore_l": (7.0, 4.5), "fore_r": (9.0, 5.0), "hind_l": (-6.0, 4.5), "hind_r": (-4.0, 5.0)}, root_offset=(0.0, -1.5), squash=(0.95, 1.05), phase="down"),
            _pose(0.50, -5.0, 10.0, {"fore_l": (16.0, 7.5), "fore_r": (18.5, 6.5), "hind_l": (-21.0, 8.0), "hind_r": (-18.5, 7.0)}, root_offset=(0.0, 2.0), squash=(1.08, 0.92), phase="passing"),
            _pose(0.75, 1.0, 5.0, {"fore_l": (9.5, 5.0), "fore_r": (12.0, 5.5), "hind_l": (-9.5, 5.0), "hind_r": (-7.5, 5.5)}, root_offset=(0.0, -1.0), squash=(0.96, 1.04), phase="contact"),
            _pose(1.0, 6.0, 8.0, {"fore_l": (19.0, 6.0), "fore_r": (21.0, 7.0), "hind_l": (-19.0, 6.0), "hind_r": (-17.0, 7.0)}, root_offset=(0.0, 1.5), squash=(1.06, 0.94), phase="apex"),
        ],
        "attack": [
            _pose(0.0, 4.0, 0.0, {"fore_l": (11.0, 4.0), "fore_r": (14.0, 4.0), "hind_l": (-12.0, 4.0), "hind_r": (-9.0, 4.0)}, phase="neutral"),
            _pose(0.30, -14.0, -14.0, {"fore_l": (8.0, 14.0), "fore_r": (11.0, 19.0), "hind_l": (-14.0, 4.0), "hind_r": (-11.0, 4.0)}, root_offset=(-2.5, 1.0), squash=(1.06, 0.94), depth_offset=-1.0, phase="anticipation"),
            _pose(0.55, 22.0, 18.0, {"fore_l": (22.0, 6.5), "fore_r": (24.5, 5.0), "hind_l": (-18.0, 5.0), "hind_r": (-15.0, 5.0)}, root_offset=(4.5, -1.0), squash=(0.94, 1.06), depth_offset=2.0, phase="strike"),
            _pose(0.78, 12.0, 8.0, {"fore_l": (16.0, 4.0), "fore_r": (19.0, 3.5), "hind_l": (-13.0, 4.0), "hind_r": (-10.0, 4.0)}, root_offset=(2.0, -0.5), phase="follow_through"),
            _pose(1.0, 4.0, 0.0, {"fore_l": (11.0, 4.0), "fore_r": (14.0, 4.0), "hind_l": (-12.0, 4.0), "hind_r": (-9.0, 4.0)}, phase="recovery"),
        ],
        "jump": [
            _pose(0.0, 2.0, -8.0, {"fore_l": (8.0, 4.0), "fore_r": (11.0, 4.0), "hind_l": (-13.0, 4.0), "hind_r": (-10.0, 4.0)}, root_offset=(0.0, -2.5), squash=(1.12, 0.88), phase="takeoff"),
            _pose(0.35, 2.0, 12.0, {"fore_l": (18.0, 9.0), "fore_r": (21.0, 9.0), "hind_l": (-19.0, 8.0), "hind_r": (-16.0, 8.0)}, root_offset=(0.0, 5.0), squash=(0.92, 1.08), phase="apex"),
            _pose(0.7, 2.0, -6.0, {"fore_l": (13.0, 5.0), "fore_r": (16.0, 5.0), "hind_l": (-13.0, 5.0), "hind_r": (-10.0, 5.0)}, root_offset=(0.0, 1.0), phase="fall"),
            _pose(1.0, 4.0, 2.0, {"fore_l": (11.0, 4.0), "fore_r": (14.0, 4.0), "hind_l": (-12.0, 4.0), "hind_r": (-9.0, 4.0)}, root_offset=(0.0, -2.0), squash=(1.14, 0.86), phase="land"),
        ],
        "death": [
            _pose(0.0, 4.0, 0.0, {"fore_l": (11.0, 4.0), "fore_r": (14.0, 4.0), "hind_l": (-12.0, 4.0), "hind_r": (-9.0, 4.0)}, phase="neutral"),
            _pose(0.35, -16.0, -14.0, {"fore_l": (9.0, 6.0), "fore_r": (12.0, 6.0), "hind_l": (-12.0, 5.0), "hind_r": (-9.0, 5.0)}, root_offset=(0.0, -3.0), phase="anticipation"),
            _pose(0.7, -30.0, -26.0, {"fore_l": (10.0, 7.0), "fore_r": (13.0, 7.0), "hind_l": (-12.0, 6.0), "hind_r": (-9.0, 6.0)}, root_offset=(0.0, -7.0), squash=(1.12, 0.88), phase="fall"),
            _pose(1.0, -40.0, -35.0, {"fore_l": (10.0, 8.0), "fore_r": (13.0, 8.0), "hind_l": (-12.0, 8.0), "hind_r": (-9.0, 8.0)}, root_offset=(0.0, -10.0), squash=(1.2, 0.8), phase="settle"),
        ],
    }
    return {"proportions": proportions, "ik_chains": ik_chains, "actions": actions}


def _slime_blob_preset() -> Dict[str, Any]:
    proportions = {
        "root_height_px": 10.0,
        "torso_height_px": 14.0,
        "torso_width_px": 22.0,
        "head_radius_px": 8.0,
        "shoulder_half_width_px": 9.0,
        "hip_half_width_px": 11.0,
        "limb_upper_px": 8.0,
        "limb_lower_px": 7.0,
        "depth_thickness_px": 10.0,
        "squash_bias": 1.35,
    }
    ik_chains = {
        "pseudopod_l": {"origin": [-8.0, 8.0], "l1": 8.0, "l2": 7.0, "bend_sign": -1},
        "pseudopod_r": {"origin": [8.0, 8.0], "l1": 8.0, "l2": 7.0, "bend_sign": 1},
    }
    actions = {
        "idle": [
            _pose(0.0, 0.0, 0.0, {"pseudopod_l": (-14.0, 2.0), "pseudopod_r": (14.0, 2.0)}, squash=(1.0, 1.0), phase="inhale"),
            _pose(0.35, 3.0, 2.0, {"pseudopod_l": (-16.0, 1.0), "pseudopod_r": (16.0, 1.0)}, root_offset=(0.0, -1.5), squash=(1.16, 0.84), phase="peak"),
            _pose(0.7, -3.0, -1.0, {"pseudopod_l": (-13.0, 3.0), "pseudopod_r": (13.0, 3.0)}, root_offset=(0.0, 1.0), squash=(0.92, 1.08), phase="exhale"),
            _pose(1.0, 0.0, 0.0, {"pseudopod_l": (-14.0, 2.0), "pseudopod_r": (14.0, 2.0)}, squash=(1.0, 1.0), phase="settle"),
        ],
        "walk": [
            _pose(0.0, 4.0, 5.0, {"pseudopod_l": (-15.0, 2.0), "pseudopod_r": (16.0, 3.0)}, root_offset=(0.0, -1.5), squash=(1.18, 0.82), phase="contact"),
            _pose(0.33, 6.0, 8.0, {"pseudopod_l": (-12.0, 4.0), "pseudopod_r": (15.0, 5.0)}, root_offset=(0.0, 3.0), squash=(0.86, 1.14), phase="passing"),
            _pose(0.66, -4.0, 4.0, {"pseudopod_l": (-16.0, 2.0), "pseudopod_r": (15.0, 2.0)}, root_offset=(0.0, -2.0), squash=(1.2, 0.8), phase="down"),
            _pose(1.0, 4.0, 5.0, {"pseudopod_l": (-15.0, 2.0), "pseudopod_r": (16.0, 3.0)}, root_offset=(0.0, -1.5), squash=(1.18, 0.82), phase="contact"),
        ],
        "run": [
            _pose(0.0, 8.0, 10.0, {"pseudopod_l": (-16.0, 2.0), "pseudopod_r": (17.0, 2.0)}, root_offset=(0.0, -2.0), squash=(1.24, 0.76), phase="contact"),
            _pose(0.33, 10.0, 14.0, {"pseudopod_l": (-12.0, 6.0), "pseudopod_r": (14.0, 7.0)}, root_offset=(0.0, 5.0), squash=(0.82, 1.18), phase="apex"),
            _pose(0.66, 4.0, 6.0, {"pseudopod_l": (-17.0, 2.0), "pseudopod_r": (16.0, 2.0)}, root_offset=(0.0, -2.5), squash=(1.22, 0.78), phase="down"),
            _pose(1.0, 8.0, 10.0, {"pseudopod_l": (-16.0, 2.0), "pseudopod_r": (17.0, 2.0)}, root_offset=(0.0, -2.0), squash=(1.24, 0.76), phase="contact"),
        ],
        "attack": [
            _pose(0.0, 0.0, 0.0, {"pseudopod_l": (-14.0, 2.0), "pseudopod_r": (14.0, 2.0)}, phase="neutral"),
            _pose(0.28, -16.0, -14.0, {"pseudopod_l": (-15.0, 3.0), "pseudopod_r": (9.5, 17.5)}, root_offset=(-2.0, 2.0), squash=(0.86, 1.16), depth_offset=-1.5, phase="anticipation"),
            _pose(0.55, 20.0, 22.0, {"pseudopod_l": (-12.0, 4.0), "pseudopod_r": (19.0, 3.5)}, root_offset=(3.5, -1.5), squash=(1.18, 0.84), depth_offset=2.5, phase="strike"),
            _pose(0.78, 8.0, 8.0, {"pseudopod_l": (-15.0, 2.0), "pseudopod_r": (17.0, 2.5)}, root_offset=(1.5, -0.5), squash=(1.10, 0.90), phase="follow_through"),
            _pose(1.0, 0.0, 0.0, {"pseudopod_l": (-14.0, 2.0), "pseudopod_r": (14.0, 2.0)}, squash=(1.0, 1.0), phase="recovery"),
        ],
        "jump": [
            _pose(0.0, 0.0, 4.0, {"pseudopod_l": (-16.0, 1.0), "pseudopod_r": (16.0, 1.0)}, root_offset=(0.0, -2.5), squash=(1.28, 0.72), phase="takeoff"),
            _pose(0.35, 0.0, 0.0, {"pseudopod_l": (-12.0, 6.0), "pseudopod_r": (12.0, 6.0)}, root_offset=(0.0, 6.0), squash=(0.78, 1.24), phase="apex"),
            _pose(0.7, 0.0, -2.0, {"pseudopod_l": (-13.0, 5.0), "pseudopod_r": (13.0, 5.0)}, root_offset=(0.0, 2.0), squash=(0.86, 1.14), phase="fall"),
            _pose(1.0, 0.0, 2.0, {"pseudopod_l": (-17.0, 1.0), "pseudopod_r": (17.0, 1.0)}, root_offset=(0.0, -3.0), squash=(1.3, 0.7), phase="land"),
        ],
        "death": [
            _pose(0.0, 0.0, 0.0, {"pseudopod_l": (-14.0, 2.0), "pseudopod_r": (14.0, 2.0)}, squash=(1.0, 1.0), phase="neutral"),
            _pose(0.35, -8.0, -6.0, {"pseudopod_l": (-16.0, 2.0), "pseudopod_r": (16.0, 2.0)}, root_offset=(0.0, -2.0), squash=(1.18, 0.82), phase="anticipation"),
            _pose(0.7, -12.0, -10.0, {"pseudopod_l": (-18.0, 1.0), "pseudopod_r": (18.0, 1.0)}, root_offset=(0.0, -4.0), squash=(1.35, 0.65), phase="fall"),
            _pose(1.0, -12.0, -12.0, {"pseudopod_l": (-19.0, 1.0), "pseudopod_r": (19.0, 1.0)}, root_offset=(0.0, -5.0), squash=(1.45, 0.55), phase="settle"),
        ],
    }
    return {"proportions": proportions, "ik_chains": ik_chains, "actions": actions}


_PRESET_BUILDERS = {
    "humanoid": _humanoid_preset,
    "heavy_boss": _heavy_boss_preset,
    "quadruped": _quadruped_preset,
    "slime_blob": _slime_blob_preset,
}


def _scale_preset(preset: Dict[str, Any], scale: float) -> Dict[str, Any]:
    out = copy.deepcopy(preset)
    if abs(scale - 1.0) <= 1e-12:
        return out
    for k, v in out["proportions"].items():
        if k != "squash_bias":
            out["proportions"][k] = round(float(v) * scale, 4)
    for chain in out["ik_chains"].values():
        chain["origin"] = [round(chain["origin"][0] * scale, 4), round(chain["origin"][1] * scale, 4)]
        chain["l1"] = round(chain["l1"] * scale, 4)
        chain["l2"] = round(chain["l2"] * scale, 4)
    for frames in out["actions"].values():
        for kf in frames:
            kf["root_offset"] = [round(kf["root_offset"][0] * scale, 4), round(kf["root_offset"][1] * scale, 4)]
            kf["depth_offset"] = round(kf["depth_offset"] * scale, 4)
            for cname, xy in kf["ik_targets"].items():
                kf["ik_targets"][cname] = [round(xy[0] * scale, 4), round(xy[1] * scale, 4)]
    return out


def _normalize_palette(palette: Optional[Sequence[Tuple[int, int, int]]]) -> List[str]:
    if palette is None:
        return [to_hex(c) for c in load_palette("sweetie16")]
    if isinstance(palette, (str, bytes)) or not isinstance(palette, Sequence) or len(palette) == 0:
        raise Rig25DError("palette must be a non-empty sequence of (r, g, b) tuples", code="invalid-spec-field")
    hexes: List[str] = []
    for idx, c in enumerate(palette):
        if not isinstance(c, (tuple, list)) or len(c) != 3 or not all(is_int_strict(v) and 0 <= int(v) <= 255 for v in c):
            raise Rig25DError(f"palette[{idx}] must be an (r, g, b) integer triple in 0..255", code="invalid-field-type")
        hexes.append(to_hex(c))
    return hexes


def init_rig25d(
    *,
    archetype: str = "humanoid",
    canvas_size: Tuple[int, int] = (64, 64),
    palette: Optional[Sequence[Tuple[int, int, int]]] = None,
) -> Dict[str, Any]:
    """Initialize a closed-schema `pixelsmith-rig25d/1` rig preset."""
    if archetype not in _PRESET_BUILDERS:
        raise Rig25DError(
            f"unknown archetype {archetype!r}; expected one of {ARCHETYPES}",
            code="invalid-spec-field",
        )
    if (
        not isinstance(canvas_size, (tuple, list))
        or len(canvas_size) != 2
        or not all(is_int_strict(v) and int(v) >= 8 for v in canvas_size)
    ):
        raise Rig25DError(
            f"canvas_size must be a (width, height) pair of integers >= 8, got {canvas_size!r}",
            code="invalid-spec-field",
        )
    w, h = int(canvas_size[0]), int(canvas_size[1])
    pal_hex = _normalize_palette(palette)
    scale = min(w, h) / 64.0
    scaled = _scale_preset(_PRESET_BUILDERS[archetype](), scale)
    return {
        "schema": RIG25D_SCHEMA,
        "archetype": archetype,
        "canvas_size": [w, h],
        "palette": pal_hex,
        "proportions": scaled["proportions"],
        "ik_chains": scaled["ik_chains"],
        "actions": scaled["actions"],
    }


def _check_finite_num(
    val: Any,
    ctx: str,
    *,
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    exclusive_min: Optional[float] = None,
) -> float:
    if not is_num_strict(val) or not math.isfinite(float(val)):
        raise Rig25DError(f"invalid-field-type: {ctx} must be a finite number", code="invalid-field-type")
    fval = float(val)
    if exclusive_min is not None and fval <= exclusive_min:
        raise Rig25DError(f"invalid-spec-field: {ctx}={fval} <= {exclusive_min}", code="invalid-spec-field")
    if min_val is not None and fval < min_val:
        raise Rig25DError(f"invalid-spec-field: {ctx}={fval} < {min_val}", code="invalid-spec-field")
    if max_val is not None and fval > max_val:
        raise Rig25DError(f"invalid-spec-field: {ctx}={fval} > {max_val}", code="invalid-spec-field")
    return fval


def _check_vec2(val: Any, ctx: str, *, exclusive_min: Optional[float] = None) -> List[float]:
    if not isinstance(val, (list, tuple)) or len(val) != 2:
        raise Rig25DError(f"invalid-field-type: {ctx} must be [x, y]", code="invalid-field-type")
    return [
        _check_finite_num(val[0], f"{ctx}[0]", exclusive_min=exclusive_min),
        _check_finite_num(val[1], f"{ctx}[1]", exclusive_min=exclusive_min),
    ]


def _validate_palette_field(raw_pal: Any) -> List[str]:
    if not isinstance(raw_pal, list) or not raw_pal:
        raise Rig25DError("invalid-spec-field: palette must be a non-empty list", code="invalid-spec-field")
    norm: List[str] = []
    for idx, item in enumerate(raw_pal):
        if isinstance(item, str):
            try:
                norm.append(to_hex(parse_hex(item)))
            except ValueError as exc:
                raise Rig25DError(f"invalid-spec-field: palette[{idx}] {exc}", code="invalid-spec-field") from exc
        elif isinstance(item, (list, tuple)) and len(item) == 3 and all(is_int_strict(v) and 0 <= int(v) <= 255 for v in item):
            norm.append(to_hex(item))
        else:
            raise Rig25DError(
                f"invalid-field-type: palette[{idx}] must be hex string or [r,g,b]",
                code="invalid-field-type",
            )
    return norm


def solve_pose_ik(rig: Dict[str, Any], pose: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Solve all 2-bone IK targets in `pose` via `kinematics.solve_two_bone_2d` without clamping."""
    chains = rig["ik_chains"]
    targets = pose["ik_targets"]
    results: Dict[str, Dict[str, Any]] = {}
    for cname, target_xy in targets.items():
        if cname not in chains:
            raise Rig25DError(f"unknown-reference-id: ik_targets references unknown chain {cname!r}", code="unknown-reference-id")
        ch = chains[cname]
        origin = (float(ch["origin"][0]), float(ch["origin"][1]))
        target = (float(target_xy[0]), float(target_xy[1]))
        results[cname] = solve_two_bone_2d(
            origin,
            target,
            float(ch["l1"]),
            float(ch["l2"]),
            bend_sign=int(ch.get("bend_sign", 1)),
            target_space="root",
        )
    return results


def validate_rig25d(raw: Any) -> Dict[str, Any]:
    """Fail-closed validation of `pixelsmith-rig25d/1` + exact non-clamping `solve_two_bone_2d` diagnostics."""
    check_no_approval_keys(raw, err_cls=Rig25DError)
    check_closed_keys(raw, _RIG_TOP_REQ, _RIG_TOP_OPT, "rig25d", err_cls=Rig25DError)

    if raw["schema"] != RIG25D_SCHEMA:
        raise Rig25DError(
            f"invalid-spec-field: schema must be {RIG25D_SCHEMA!r}, got {raw['schema']!r}",
            code="invalid-spec-field",
        )
    arch = raw["archetype"]
    if not isinstance(arch, str) or arch not in ARCHETYPES:
        raise Rig25DError(
            f"invalid-spec-field: unknown archetype {arch!r}; expected one of {ARCHETYPES}",
            code="invalid-spec-field",
        )

    csize = raw["canvas_size"]
    if not isinstance(csize, (list, tuple)) or len(csize) != 2 or not all(is_int_strict(v) and int(v) >= 8 for v in csize):
        raise Rig25DError("invalid-spec-field: canvas_size must be [width, height] with ints >= 8", code="invalid-spec-field")
    canvas_size = [int(csize[0]), int(csize[1])]
    palette_norm = _validate_palette_field(raw["palette"])

    props_raw = check_closed_keys(raw["proportions"], _PROP_REQ, set(), "rig25d.proportions", err_cls=Rig25DError)
    props_norm = {
        k: _check_finite_num(props_raw[k], f"proportions.{k}", min_val=0.0 if k != "squash_bias" else 0.05)
        for k in sorted(_PROP_REQ)
    }

    chains_raw = raw["ik_chains"]
    if not isinstance(chains_raw, dict) or not chains_raw:
        raise Rig25DError("invalid-spec-field: ik_chains must be a non-empty map", code="invalid-spec-field")
    chains_norm: Dict[str, Dict[str, Any]] = {}
    for cname, cobj in chains_raw.items():
        if not isinstance(cname, str) or not cname:
            raise Rig25DError("invalid-field-type: ik_chains keys must be non-empty strings", code="invalid-field-type")
        check_closed_keys(cobj, _CHAIN_REQ, _CHAIN_OPT, f"ik_chains.{cname}", err_cls=Rig25DError)
        origin = _check_vec2(cobj["origin"], f"ik_chains.{cname}.origin")
        l1 = _check_finite_num(cobj["l1"], f"ik_chains.{cname}.l1", min_val=1e-6)
        l2 = _check_finite_num(cobj["l2"], f"ik_chains.{cname}.l2", min_val=1e-6)
        bend = cobj.get("bend_sign", 1)
        if not is_int_strict(bend) or int(bend) not in (-1, 1):
            raise Rig25DError(f"invalid-spec-field: ik_chains.{cname}.bend_sign must be 1 or -1", code="invalid-spec-field")
        chains_norm[cname] = {"origin": origin, "l1": l1, "l2": l2, "bend_sign": int(bend)}

    actions_raw = raw["actions"]
    if not isinstance(actions_raw, dict) or not actions_raw:
        raise Rig25DError("invalid-spec-field: actions must be a non-empty map", code="invalid-spec-field")

    actions_norm: Dict[str, List[Dict[str, Any]]] = {}
    for aname, keyframes in actions_raw.items():
        if not isinstance(aname, str) or not aname:
            raise Rig25DError("invalid-field-type: action name must be a non-empty string", code="invalid-field-type")
        if not isinstance(keyframes, list) or not keyframes:
            raise Rig25DError(f"invalid-spec-field: actions.{aname} must be a non-empty keyframe list", code="invalid-spec-field")
        prev_t = -1.0
        pose_list: List[Dict[str, Any]] = []
        for idx, kf in enumerate(keyframes):
            ctx = f"actions.{aname}[{idx}]"
            check_closed_keys(kf, _POSE_REQ, _POSE_OPT, ctx, err_cls=Rig25DError)
            t_val = _check_finite_num(kf["t"], f"{ctx}.t", min_val=0.0, max_val=1.0)
            if t_val < prev_t:
                raise Rig25DError(
                    f"invalid-spec-field: {ctx}.t={t_val} must be monotonic >= {prev_t}",
                    code="invalid-spec-field",
                )
            prev_t = t_val
            yaw = _check_finite_num(kf["torso_yaw_deg"], f"{ctx}.torso_yaw_deg", min_val=-180.0, max_val=180.0)
            lean = _check_finite_num(kf["torso_lean_deg"], f"{ctx}.torso_lean_deg", min_val=-180.0, max_val=180.0)
            raw_targets = kf["ik_targets"]
            if not isinstance(raw_targets, dict):
                raise Rig25DError(f"invalid-field-type: {ctx}.ik_targets must be an object", code="invalid-field-type")
            targets_norm: Dict[str, List[float]] = {}
            for cname, txy in raw_targets.items():
                if cname not in chains_norm:
                    raise Rig25DError(
                        f"unknown-reference-id: {ctx}.ik_targets references unknown chain {cname!r}",
                        code="unknown-reference-id",
                    )
                targets_norm[cname] = _check_vec2(txy, f"{ctx}.ik_targets.{cname}")

            pose_norm: Dict[str, Any] = {
                "t": t_val,
                "torso_yaw_deg": yaw,
                "torso_lean_deg": lean,
                "ik_targets": targets_norm,
                "root_offset": _check_vec2(kf.get("root_offset", [0.0, 0.0]), f"{ctx}.root_offset"),
                "squash": _check_vec2(kf.get("squash", [1.0, 1.0]), f"{ctx}.squash", exclusive_min=0.0),
                "depth_offset": _check_finite_num(kf.get("depth_offset", 0.0), f"{ctx}.depth_offset"),
                "head_yaw_deg": _check_finite_num(kf.get("head_yaw_deg", 0.0), f"{ctx}.head_yaw_deg", min_val=-180.0, max_val=180.0),
            }
            if "phase" in kf:
                if not isinstance(kf["phase"], str) or not kf["phase"]:
                    raise Rig25DError(f"invalid-field-type: {ctx}.phase must be a non-empty string", code="invalid-field-type")
                pose_norm["phase"] = kf["phase"]
            pose_list.append(pose_norm)
        actions_norm[aname] = pose_list

    rig_norm: Dict[str, Any] = {
        "schema": RIG25D_SCHEMA,
        "archetype": arch,
        "canvas_size": canvas_size,
        "palette": palette_norm,
        "proportions": props_norm,
        "ik_chains": chains_norm,
        "actions": actions_norm,
    }
    if "notes" in raw:
        if not isinstance(raw["notes"], str):
            raise Rig25DError("invalid-field-type: rig25d.notes must be a string", code="invalid-field-type")
        rig_norm["notes"] = raw["notes"]
    if "ground_y" in raw and raw["ground_y"] is not None:
        gy_raw = raw["ground_y"]
        if not is_int_strict(gy_raw):
            raise Rig25DError(
                f"invalid-field-type: rig25d.ground_y must be an integer, got {gy_raw!r}",
                code="invalid-field-type",
            )
        gy_int = int(gy_raw)
        if gy_int < 0 or gy_int >= canvas_size[1]:
            raise Rig25DError(
                f"invalid-spec-field: rig25d.ground_y={gy_int} out of bounds for canvas height {canvas_size[1]}",
                code="invalid-spec-field",
            )
        rig_norm["ground_y"] = gy_int
    if "surface_detail" in raw:
        sd_raw = raw["surface_detail"]
        if not isinstance(sd_raw, dict):
            raise Rig25DError("invalid-field-type: rig25d.surface_detail must be an object", code="invalid-field-type")
        check_closed_keys(sd_raw, set(), _SURFACE_DETAIL_OPT, "rig25d.surface_detail", err_cls=Rig25DError)
        sd_norm: Dict[str, Any] = {}
        if "preset" in sd_raw:
            pv = sd_raw["preset"]
            if not isinstance(pv, str) or pv not in SURFACE_DETAIL_PRESETS:
                raise Rig25DError(
                    f"invalid-spec-field: surface_detail.preset must be one of {SURFACE_DETAIL_PRESETS}, got {pv!r}",
                    code="invalid-spec-field",
                )
            sd_norm["preset"] = pv
        if "ao_strength" in sd_raw:
            sd_norm["ao_strength"] = _check_finite_num(
                sd_raw["ao_strength"], "surface_detail.ao_strength", min_val=0.0, max_val=0.6
            )
        if "rim_highlight" in sd_raw:
            if not isinstance(sd_raw["rim_highlight"], bool):
                raise Rig25DError(
                    "invalid-field-type: surface_detail.rim_highlight must be boolean",
                    code="invalid-field-type",
                )
            sd_norm["rim_highlight"] = sd_raw["rim_highlight"]
        if "uv_lock" in sd_raw:
            if not isinstance(sd_raw["uv_lock"], bool):
                raise Rig25DError(
                    "invalid-field-type: surface_detail.uv_lock must be boolean",
                    code="invalid-field-type",
                )
            sd_norm["uv_lock"] = sd_raw["uv_lock"]
        if "joint_shading" in sd_raw:
            js_sd = sd_raw["joint_shading"]
            if not isinstance(js_sd, str) or js_sd not in JOINT_SHADING_MODES:
                raise Rig25DError(
                    f"invalid-spec-field: surface_detail.joint_shading must be one of {JOINT_SHADING_MODES}, got {js_sd!r}",
                    code="invalid-spec-field",
                )
            sd_norm["joint_shading"] = js_sd
        if "part_overrides" in sd_raw:
            po_raw = sd_raw["part_overrides"]
            if not isinstance(po_raw, dict):
                raise Rig25DError(
                    "invalid-field-type: surface_detail.part_overrides must be an object",
                    code="invalid-field-type",
                )
            po_norm: Dict[str, Dict[str, Any]] = {}
            for pname, pcfg in po_raw.items():
                if not isinstance(pname, str) or not pname:
                    raise Rig25DError("invalid-field-type: part_overrides key must be non-empty string", code="invalid-field-type")
                if not isinstance(pcfg, dict):
                    raise Rig25DError(f"invalid-field-type: part_overrides.{pname} must be an object", code="invalid-field-type")
                check_closed_keys(pcfg, set(), _SURFACE_PART_OVERRIDE_OPT, f"surface_detail.part_overrides.{pname}", err_cls=Rig25DError)
                entry_p: Dict[str, Any] = {}
                if "preset" in pcfg:
                    pp = pcfg["preset"]
                    if not isinstance(pp, str) or pp not in SURFACE_DETAIL_PRESETS:
                        raise Rig25DError(f"invalid-spec-field: part_overrides.{pname}.preset invalid: {pp!r}", code="invalid-spec-field")
                    entry_p["preset"] = pp
                if "bands" in pcfg:
                    if not is_int_strict(pcfg["bands"]) or int(pcfg["bands"]) < 1 or int(pcfg["bands"]) > 12:
                        raise Rig25DError(f"invalid-spec-field: part_overrides.{pname}.bands must be int 1..12", code="invalid-spec-field")
                    entry_p["bands"] = int(pcfg["bands"])
                if "joint_accent" in pcfg:
                    if not isinstance(pcfg["joint_accent"], bool):
                        raise Rig25DError(f"invalid-field-type: part_overrides.{pname}.joint_accent must be bool", code="invalid-field-type")
                    entry_p["joint_accent"] = pcfg["joint_accent"]
                if "grit" in pcfg:
                    entry_p["grit"] = _check_finite_num(pcfg["grit"], f"part_overrides.{pname}.grit", min_val=0.0, max_val=1.0)
                po_norm[pname] = entry_p
            sd_norm["part_overrides"] = po_norm
        rig_norm["surface_detail"] = sd_norm

    if "style_3d" in raw:
        s3_raw = raw["style_3d"]
        if not isinstance(s3_raw, dict):
            raise Rig25DError("invalid-field-type: rig25d.style_3d must be an object", code="invalid-field-type")
        check_closed_keys(s3_raw, set(), _STYLE_3D_OPT, "rig25d.style_3d", err_cls=Rig25DError)
        s3_norm: Dict[str, Any] = {}
        if "outline" in s3_raw:
            ov = s3_raw["outline"]
            if not isinstance(ov, str):
                raise Rig25DError("invalid-field-type: style_3d.outline must be a string", code="invalid-field-type")
            if ov not in _STYLE_3D_OUTLINES:
                raise Rig25DError(
                    f"invalid-spec-field: style_3d.outline must be one of {_STYLE_3D_OUTLINES}, got {ov!r}",
                    code="invalid-spec-field",
                )
            s3_norm["outline"] = ov
        if "cel_bands" in s3_raw:
            cb = s3_raw["cel_bands"]
            if not is_int_strict(cb):
                raise Rig25DError("invalid-field-type: style_3d.cel_bands must be an integer", code="invalid-field-type")
            if int(cb) < 1 or int(cb) > 12:
                raise Rig25DError(
                    f"invalid-spec-field: style_3d.cel_bands must be 1..12, got {cb!r}",
                    code="invalid-spec-field",
                )
            s3_norm["cel_bands"] = int(cb)
        if "surface_detail" in s3_raw:
            if not isinstance(s3_raw["surface_detail"], bool):
                raise Rig25DError("invalid-field-type: style_3d.surface_detail must be boolean", code="invalid-field-type")
            s3_norm["surface_detail"] = s3_raw["surface_detail"]
        if "cel_only" in s3_raw:
            if not isinstance(s3_raw["cel_only"], bool):
                raise Rig25DError("invalid-field-type: style_3d.cel_only must be boolean", code="invalid-field-type")
            s3_norm["cel_only"] = s3_raw["cel_only"]
        if "camera_elevation_deg" in s3_raw:
            s3_norm["camera_elevation_deg"] = _check_finite_num(
                s3_raw["camera_elevation_deg"], "style_3d.camera_elevation_deg", min_val=-89.0, max_val=89.0
            )
        if "light_dir" in s3_raw:
            ld_raw = s3_raw["light_dir"]
            if not isinstance(ld_raw, (list, tuple)) or len(ld_raw) != 3:
                raise Rig25DError("invalid-field-type: style_3d.light_dir must be [x, y, z]", code="invalid-field-type")
            ld_vec = [_check_finite_num(ld_raw[i], f"style_3d.light_dir[{i}]") for i in range(3)]
            if ld_vec[0] * ld_vec[0] + ld_vec[1] * ld_vec[1] + ld_vec[2] * ld_vec[2] <= 1e-12:
                raise Rig25DError("invalid-spec-field: style_3d.light_dir cannot be zero vector", code="invalid-spec-field")
            s3_norm["light_dir"] = ld_vec
        if "joint_shading" in s3_raw:
            js_s3 = s3_raw["joint_shading"]
            if not isinstance(js_s3, str) or js_s3 not in JOINT_SHADING_MODES:
                raise Rig25DError(
                    f"invalid-spec-field: style_3d.joint_shading must be one of {JOINT_SHADING_MODES}, got {js_s3!r}",
                    code="invalid-spec-field",
                )
            s3_norm["joint_shading"] = js_s3
        rig_norm["style_3d"] = s3_norm

    _resolve_joint_shading(rig_norm)

    if "attachments" in raw:
        atts_raw = raw["attachments"]
        if not isinstance(atts_raw, list):
            raise Rig25DError("invalid-field-type: rig25d.attachments must be a list", code="invalid-field-type")
        atts_norm: List[Dict[str, Any]] = []
        seen_att_ids = set()
        n_pal = len(palette_norm)
        for idx, att in enumerate(atts_raw):
            actx = f"rig25d.attachments[{idx}]"
            check_closed_keys(att, _ATTACHMENT_REQ, _ATTACHMENT_OPT, actx, err_cls=Rig25DError)
            aid = att["id"]
            if not isinstance(aid, str) or not aid.strip():
                raise Rig25DError(f"invalid-field-type: {actx}.id must be a non-empty string", code="invalid-field-type")
            if aid in seen_att_ids:
                raise Rig25DError(f"invalid-spec-field: duplicate attachment id {aid!r}", code="invalid-spec-field")
            seen_att_ids.add(aid)

            mount = att["mount"]
            if not isinstance(mount, str) or not mount.strip():
                raise Rig25DError(f"invalid-field-type: {actx}.mount must be a non-empty string", code="invalid-field-type")
            _resolve_attachment_mount(mount, chains_norm)

            shape = att["shape"]
            if not isinstance(shape, str):
                raise Rig25DError(f"invalid-field-type: {actx}.shape must be a string", code="invalid-field-type")
            if shape not in ATTACHMENT_SHAPES:
                raise Rig25DError(
                    f"invalid-spec-field: {actx}.shape must be one of {ATTACHMENT_SHAPES}, got {shape!r}",
                    code="invalid-spec-field",
                )

            att_entry: Dict[str, Any] = {
                "id": aid,
                "mount": mount,
                "shape": shape,
                "length_px": _check_finite_num(att["length_px"], f"{actx}.length_px", exclusive_min=0.0),
                "width_px": _check_finite_num(att["width_px"], f"{actx}.width_px", exclusive_min=0.0),
                "angle_offset_deg": _check_finite_num(
                    att.get("angle_offset_deg", 0.0), f"{actx}.angle_offset_deg", min_val=-360.0, max_val=360.0
                ),
            }
            if "offset_px" in att:
                att_entry["offset_px"] = _check_vec2(att["offset_px"], f"{actx}.offset_px")
            if "color_indices" in att:
                ci_raw = att["color_indices"]
                if not isinstance(ci_raw, list) or not ci_raw:
                    raise Rig25DError(
                        f"invalid-spec-field: {actx}.color_indices must be a non-empty list of palette indices",
                        code="invalid-spec-field",
                    )
                ci_norm: List[int] = []
                for ci_k, ci_v in enumerate(ci_raw):
                    if not is_int_strict(ci_v):
                        raise Rig25DError(
                            f"invalid-field-type: {actx}.color_indices[{ci_k}] must be an integer",
                            code="invalid-field-type",
                        )
                    ci_int = int(ci_v)
                    if ci_int < 0 or ci_int >= n_pal:
                        raise Rig25DError(
                            f"invalid-spec-field: {actx}.color_indices[{ci_k}]={ci_int} out of palette range 0..{n_pal - 1}",
                            code="invalid-spec-field",
                        )
                    ci_norm.append(ci_int)
                att_entry["color_indices"] = ci_norm
            if "anchors" in att:
                anc_raw = att["anchors"]
                if (
                    not isinstance(anc_raw, list)
                    or not all(isinstance(a, str) and bool(a.strip()) for a in anc_raw)
                    or len(set(anc_raw)) != len(anc_raw)
                ):
                    raise Rig25DError(
                        f"invalid-spec-field: {actx}.anchors must be a list of unique non-empty strings",
                        code="invalid-spec-field",
                    )
                att_entry["anchors"] = list(anc_raw)
            atts_norm.append(att_entry)
        rig_norm["attachments"] = atts_norm

    ik_diagnostics: List[Dict[str, Any]] = []
    unreachable_count = 0
    for aname, pose_list in actions_norm.items():
        for idx, pose in enumerate(pose_list):
            solved_map = solve_pose_ik(rig_norm, pose)
            for cname, res in solved_map.items():
                if res["constraints_status"] != "SATISFIED":
                    unreachable_count += 1
                ik_diagnostics.append({
                    "action": aname,
                    "frame_index": idx,
                    "t": pose["t"],
                    "chain": cname,
                    "origin_root": res["origin_root"],
                    "requested_target": res["requested_target"],
                    "solved_target": res["solved_target"],
                    "elbow_xy": res["elbow_xy"],
                    "raw_residual_px": res["raw_residual_px"],
                    "normalized_residual": res["normalized_residual"],
                    "reachability_state": res["reachability_state"],
                    "constraints_status": res["constraints_status"],
                    "selected_bend_sign": res["selected_bend_sign"],
                    "fallback": res["fallback"],
                })

    return {
        "schema": RIG25D_SCHEMA,
        "archetype": arch,
        "canvas_size": canvas_size,
        "rig": rig_norm,
        "ik_ok": unreachable_count == 0,
        "unreachable_count": unreachable_count,
        "ik_diagnostics": ik_diagnostics,
    }


def _lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


def _smoothstep(u: float) -> float:
    u_c = max(0.0, min(1.0, u))
    return u_c * u_c * (3.0 - 2.0 * u_c)


def interpolate_pose(
    rig: Dict[str, Any],
    action: str,
    t: float,
    *,
    loop: Optional[bool] = None,
    easing: str = "linear",
) -> Dict[str, Any]:
    """Interpolate a pose at normalized time `t` from `rig['actions'][action]`."""
    if easing not in ("linear", "smoothstep"):
        raise Rig25DError(f"unsupported easing {easing!r}; expected 'linear' or 'smoothstep'", code="invalid-spec-field")
    if loop is not None and not isinstance(loop, bool):
        raise Rig25DError(f"loop must be bool or None, got {loop!r}", code="invalid-field-type")
    if not is_num_strict(t) or not math.isfinite(float(t)):
        raise Rig25DError(f"interpolation t must be finite number, got {t!r}", code="invalid-field-type")

    actions = rig.get("actions", {})
    if action not in actions:
        raise Rig25DError(f"unknown action {action!r}; available: {sorted(actions)}", code="unknown-reference-id")
    keyframes: List[Dict[str, Any]] = actions[action]
    if not keyframes:
        raise Rig25DError(f"action {action!r} has no keyframes", code="invalid-spec-field")

    t_f = float(t)
    is_loop = (action in CYCLIC_ACTIONS) if loop is None else loop
    if is_loop and (t_f < 0.0 or t_f > 1.0):
        t_f = t_f % 1.0
    else:
        t_f = max(0.0, min(1.0, t_f))

    if len(keyframes) == 1 or t_f <= float(keyframes[0]["t"]):
        return copy.deepcopy(keyframes[0])
    if t_f >= float(keyframes[-1]["t"]):
        return copy.deepcopy(keyframes[-1])

    k0 = keyframes[0]
    k1 = keyframes[-1]
    for i in range(len(keyframes) - 1):
        if float(keyframes[i]["t"]) <= t_f <= float(keyframes[i + 1]["t"]):
            k0 = keyframes[i]
            k1 = keyframes[i + 1]
            break

    dt = float(k1["t"]) - float(k0["t"])
    raw_u = 0.0 if dt <= 1e-12 else (t_f - float(k0["t"])) / dt
    u = _smoothstep(raw_u) if easing == "smoothstep" else raw_u

    ro0 = k0.get("root_offset", [0.0, 0.0])
    ro1 = k1.get("root_offset", [0.0, 0.0])
    sq0 = k0.get("squash", [1.0, 1.0])
    sq1 = k1.get("squash", [1.0, 1.0])

    t0_map = k0["ik_targets"]
    t1_map = k1["ik_targets"]
    chains_union = sorted(set(t0_map.keys()) | set(t1_map.keys()))
    ik_targets: Dict[str, List[float]] = {}
    for cname in chains_union:
        p0 = t0_map.get(cname, t1_map.get(cname))
        p1 = t1_map.get(cname, t0_map.get(cname))
        assert p0 is not None and p1 is not None
        ik_targets[cname] = [_lerp(float(p0[0]), float(p1[0]), u), _lerp(float(p0[1]), float(p1[1]), u)]

    out: Dict[str, Any] = {
        "t": t_f,
        "torso_yaw_deg": _lerp(float(k0["torso_yaw_deg"]), float(k1["torso_yaw_deg"]), u),
        "torso_lean_deg": _lerp(float(k0["torso_lean_deg"]), float(k1["torso_lean_deg"]), u),
        "ik_targets": ik_targets,
        "root_offset": [_lerp(float(ro0[0]), float(ro1[0]), u), _lerp(float(ro0[1]), float(ro1[1]), u)],
        "squash": [_lerp(float(sq0[0]), float(sq1[0]), u), _lerp(float(sq0[1]), float(sq1[1]), u)],
        "depth_offset": _lerp(float(k0.get("depth_offset", 0.0)), float(k1.get("depth_offset", 0.0)), u),
        "head_yaw_deg": _lerp(float(k0.get("head_yaw_deg", 0.0)), float(k1.get("head_yaw_deg", 0.0)), u),
    }
    phase_src = k0 if u < 0.5 else k1
    if "phase" in phase_src:
        out["phase"] = phase_src["phase"]
    return out


def sample_action_poses(
    rig: Dict[str, Any],
    action: str,
    num_frames: int,
    *,
    loop: Optional[bool] = None,
    easing: str = "linear",
) -> List[Dict[str, Any]]:
    """Sample `num_frames` evenly spaced interpolated poses across `action`."""
    if easing not in ("linear", "smoothstep"):
        raise Rig25DError(f"unsupported easing {easing!r}; expected 'linear' or 'smoothstep'", code="invalid-spec-field")
    if loop is not None and not isinstance(loop, bool):
        raise Rig25DError(f"loop must be bool or None, got {loop!r}", code="invalid-field-type")
    if not is_int_strict(num_frames) or int(num_frames) < 1:
        raise Rig25DError(f"num_frames must be integer >= 1, got {num_frames!r}", code="invalid-spec-field")
    n = int(num_frames)
    is_loop = (action in CYCLIC_ACTIONS) if loop is None else loop
    if n == 1:
        return [interpolate_pose(rig, action, 0.0, loop=is_loop, easing=easing)]
    denom = float(n) if is_loop else float(n - 1)
    return [interpolate_pose(rig, action, float(i) / denom, loop=is_loop, easing=easing) for i in range(n)]


# ---------------------------------------------------------------------------
# Part B: 2.5D Z-Buffered Capsule/Ellipsoid Rasterizer & Editable M2 Emitter
# ---------------------------------------------------------------------------

_DEFAULT_LIGHT_3D = (-0.6, 0.7, 0.4)  # top-left-front in (X right, Y up, Z toward camera)


def _norm3(v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    mag = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if mag <= 1e-12:
        return (0.0, 0.0, 1.0)
    return (v[0] / mag, v[1] / mag, v[2] / mag)


def _dedup_keep_order(seq: Sequence[int]) -> List[int]:
    out: List[int] = []
    for x in seq:
        if x not in out:
            out.append(x)
    return out


def _resolve_joint_shading(rig: Mapping[str, Any]) -> str:
    """Resolve effective joint shading mode (`seamless` default, or `articulated`)."""
    s3 = rig.get("style_3d")
    sd = rig.get("surface_detail")
    s3_js = s3.get("joint_shading") if isinstance(s3, Mapping) else None
    sd_js = sd.get("joint_shading") if isinstance(sd, Mapping) else None
    if s3_js is not None and sd_js is not None and s3_js != sd_js:
        raise Rig25DError(
            f"invalid-spec-field: conflicting joint_shading between style_3d ({s3_js!r}) and surface_detail ({sd_js!r})",
            code="invalid-spec-field",
        )
    val = s3_js if s3_js is not None else sd_js
    if val is None:
        return "seamless"
    if not isinstance(val, str) or val not in JOINT_SHADING_MODES:
        raise Rig25DError(
            f"invalid-spec-field: joint_shading must be one of {JOINT_SHADING_MODES}, got {val!r}",
            code="invalid-spec-field",
        )
    return val


def _build_material_ramps(
    palette_hex: Sequence[str],
    *,
    cel_bands: Optional[int] = None,
) -> Dict[str, List[int]]:
    """Select deterministic palette-locked ramps sorted by CIE Lab L*."""
    pal_rgb = [parse_hex(hx) for hx in palette_hex]
    n = len(pal_rgb)
    lab = srgb_to_lab(np.array(pal_rgb, dtype=np.uint8))
    order = sorted(range(n), key=lambda idx: (float(lab[idx, 0]), idx))
    if n == 1:
        single = [order[0]]
        ramps = {"torso": single, "head": single, "limb_fg": single, "limb_bg": single, "vfx": single}
    elif n == 2:
        dark, bright = order[0], order[1]
        ramps = {
            "torso": [dark, bright],
            "head": [dark, bright],
            "limb_fg": [bright],
            "limb_bg": [dark],
            "vfx": [bright, dark],
        }
    elif n == 3:
        ramps = {
            "torso": [order[0], order[1], order[2]],
            "head": [order[0], order[1], order[2]],
            "limb_fg": [order[1], order[2]],
            "limb_bg": [order[0]],
            "vfx": [order[2], order[1]],
        }
    else:
        def _q(frac: float) -> int:
            return order[min(n - 1, max(0, int(round(frac * (n - 1)))))]

        if n >= 6:
            limb_bg = _dedup_keep_order([order[0], _q(0.14), _q(0.30)])
            limb_fg = _dedup_keep_order([order[0], _q(0.46), _q(0.72), order[n - 1]])
        else:
            limb_bg = _dedup_keep_order([order[0], _q(0.18)])
            limb_fg = _dedup_keep_order([_q(0.48), _q(0.74), order[n - 1]])
        torso = _dedup_keep_order([order[0], _q(0.28), _q(0.56), _q(0.84)])
        head = _dedup_keep_order([order[0], _q(0.38), _q(0.68), _q(0.92)])
        vfx = _dedup_keep_order([_q(0.78), order[n - 1]])
        ramps = {
            "torso": torso,
            "head": head,
            "limb_fg": limb_fg,
            "limb_bg": limb_bg,
            "vfx": vfx,
        }

    if cel_bands is not None:
        max_stops = max(1, int(cel_bands))
        for k in ("torso", "head", "limb_fg", "limb_bg"):
            r = ramps[k]
            if len(r) > max_stops:
                if max_stops == 1:
                    ramps[k] = [r[len(r) // 2]]
                else:
                    ramps[k] = _dedup_keep_order(
                        [r[int(round(j * (len(r) - 1) / (max_stops - 1)))] for j in range(max_stops)]
                    )
    return ramps


def _rot_yaw_lean(
    lx: float, ly: float, lz: float, yaw_rad: float, lean_rad: float
) -> Tuple[float, float, float]:
    """Rotate local point by yaw around +Y (`+yaw` brings `+X` toward `+Z`), then lean in XY (`+lean` tilts `+Y` toward `+X`)."""
    cy, sy = math.cos(yaw_rad), math.sin(yaw_rad)
    x1 = lx * cy - lz * sy
    z1 = lx * sy + lz * cy
    cl, sl = math.cos(lean_rad), math.sin(lean_rad)
    x2 = x1 * cl + ly * sl
    y2 = -x1 * sl + ly * cl
    return (x2, y2, z1)


def _quantize_ramp(ramp: Sequence[int], shade: float) -> int:
    s = max(0.0, min(0.999999, float(shade)))
    idx = min(len(ramp) - 1, int(s * len(ramp)))
    return int(ramp[idx])


def _resolve_surface_detail_cfg(rig: Dict[str, Any], part_name: Optional[str] = None) -> Dict[str, Any]:
    """Resolve effective surface detail settings for a rig/part."""
    w_c, h_c = int(rig["canvas_size"][0]), int(rig["canvas_size"][1])
    arch = str(rig["archetype"])
    raw = rig.get("surface_detail") or {}
    s3 = rig.get("style_3d") or {}
    is_cel_only = bool(s3.get("cel_only", False)) or (s3.get("surface_detail") is False)
    joint_shading = _resolve_joint_shading(rig)
    is_seamless = joint_shading == "seamless"
    preset = "none" if is_cel_only else str(raw.get("preset", "auto"))
    if preset == "auto":
        preset = _ARCHETYPE_AUTO_SURFACE.get(arch, "armored") if max(w_c, h_c) >= 48 else "none"
    ao_default = 0.0 if is_cel_only else (0.30 if max(w_c, h_c) >= 64 else (0.16 if max(w_c, h_c) >= 48 else 0.0))
    cfg: Dict[str, Any] = {
        "preset": preset,
        "ao_strength": float(raw.get("ao_strength", ao_default)),
        "rim_highlight": bool(raw.get("rim_highlight", preset != "none")),
        "uv_lock": bool(raw.get("uv_lock", True)),
        "bands": 4,
        "joint_accent": not is_seamless,
        "grit": 0.25,
        "joint_shading": joint_shading,
        "cel_bands": s3.get("cel_bands"),
    }
    if part_name and isinstance(raw.get("part_overrides"), dict):
        po = raw["part_overrides"].get(part_name)
        if isinstance(po, dict):
            for k, v in po.items():
                if k == "preset" and v == "auto":
                    cfg["preset"] = "none" if is_cel_only else _ARCHETYPE_AUTO_SURFACE.get(arch, "armored")
                else:
                    cfg[k] = v
    return cfg


def _eval_uv_detail_vec(
    u: np.ndarray,
    v: np.ndarray,
    *,
    preset: str,
    shape_kind: str,
    bands: int = 4,
    joint_accent: bool = True,
    grit: float = 0.25,
    seamless: bool = False,
    cel_bands: Optional[int] = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute UV-locked `(shade_delta, bump_u, bump_v)` producing 2x2-coherent anatomical clusters."""
    zeros = np.zeros_like(u, dtype=np.float32)
    if preset == "none":
        return zeros, zeros, zeros

    # Snap UV slightly so adjacent pixels form coherent 2x2+ pixel clusters rather than 1px static
    if shape_kind == "capsule":
        # u in [0, 1] along bone (or u_chain in seamless mode), v in [-1, 1] around bone circumference
        s_q = np.floor(u * 10.0) / 10.0
        v_q = np.floor((v + 1.0) * 6.0) / 6.0 - 1.0
        delta = np.zeros_like(u, dtype=np.float32)
        bu = np.zeros_like(u, dtype=np.float32)
        bv = np.zeros_like(u, dtype=np.float32)

        if seamless:
            if preset == "armored":
                flute = np.sin(v_q * math.pi * 3.0)
                long_wave = np.sin(s_q * math.pi * 3.0)
                delta = 0.24 * flute + 0.18 * long_wave
                bu = 0.06 * np.cos(u * math.pi * 2.0)
                bv = 0.10 * np.cos(v_q * math.pi * 3.0)
            elif preset == "chitin_plates":
                ridge = np.cos(v_q * math.pi * 3.0)
                plate_wave = np.sin(s_q * math.pi * 4.0 + 0.35 * np.abs(v_q))
                delta = 0.22 * ridge + 0.20 * plate_wave
                bu = 0.06 * np.cos(u * math.pi * 2.5)
                bv = 0.10 * np.sin(v_q * math.pi * 2.5)
            elif preset == "organic_muscle":
                tendon = np.sin(v_q * math.pi * 3.5 + s_q * 1.4)
                belly = np.sin(s_q * math.pi * 2.0)
                delta = 0.22 * tendon + 0.10 * belly
                bu = 0.05 * np.cos(u * math.pi * 2.0)
                bv = 0.10 * np.cos(v_q * math.pi * 3.5)
            elif preset == "cloth_draped":
                fold = np.sin((u * 3.0 + v_q * 2.0) * math.pi)
                delta = 0.20 * fold
                bu = 0.06 * np.cos((u * 3.0 + v_q * 2.0) * math.pi)
                bv = 0.08 * fold
            else:  # slime_translucent
                bubble = (np.sin(s_q * math.pi * 5.0) * np.cos(v_q * math.pi * 3.0)) > 0.42
                delta = np.where(bubble, 0.26, -0.06 * np.sin(u * math.pi * 3.0))
                bu = np.where(bubble, 0.08, 0.0)
                bv = np.where(bubble, 0.08, 0.0)
        elif preset == "armored":
            # Joint cuffs & greave plate seams + longitudinal armor bevel flute
            cuff = ((u >= 0.08) & (u <= 0.22)) | ((u >= 0.44) & (u <= 0.58)) | ((u >= 0.78) & (u <= 0.92))
            seam = (np.abs(u - 0.23) < 0.045) | (np.abs(u - 0.59) < 0.045) | (np.abs(u - 0.77) < 0.045)
            flute = np.sin(v_q * math.pi * 3.0)
            delta = np.where(cuff & joint_accent, 0.24, 0.0) + 0.16 * flute
            delta = np.where(seam, -0.30, delta)
            bu = np.where(seam, -0.32, np.where(cuff, 0.18, 0.0))
            bv = 0.24 * np.cos(v_q * math.pi * 3.0)
        elif preset == "chitin_plates":
            # Overlapping chevron chitin segments along limb
            seg_wave = np.sin((u * (bands + 1.5) + 0.25 * np.abs(v_q)) * 2.0 * math.pi)
            ridge = np.cos(v_q * math.pi * 2.5)
            delta = 0.24 * np.sign(seg_wave) * (np.abs(seg_wave) > 0.25) + 0.14 * ridge
            bu = 0.30 * np.cos((u * (bands + 1.5)) * 2.0 * math.pi)
            bv = 0.20 * np.sin(v_q * math.pi * 2.5)
        elif preset == "organic_muscle":
            # Tendon striations + sculpted joint pads + muscle bulge clusters
            tendon = np.sin(v_q * math.pi * 3.5 + s_q * 2.2)
            joint_pad = ((u >= 0.08) & (u <= 0.24)) | ((u >= 0.45) & (u <= 0.60)) | ((u >= 0.80) & (u <= 0.94))
            crease = (np.abs(u - 0.44) < 0.05) | (np.abs(u - 0.79) < 0.05)
            delta = 0.22 * tendon + np.where(joint_pad & joint_accent, 0.18, -0.06)
            delta = np.where(crease, -0.28, delta)
            bu = np.where(crease, -0.26, 0.12 * np.cos(s_q * math.pi * 4.0))
            bv = 0.24 * np.cos(v_q * math.pi * 3.5)
        elif preset == "cloth_draped":
            fold = np.sin((u * 3.5 + v_q * 2.0) * math.pi)
            hem = (u >= 0.78) & (u <= 0.92)
            delta = 0.22 * fold + np.where(hem, 0.20, 0.0)
            bu = 0.22 * np.cos((u * 3.5 + v_q * 2.0) * math.pi)
            bv = 0.16 * fold
        else:  # slime_translucent
            bubble = (np.sin(s_q * math.pi * 5.0) * np.cos(v_q * math.pi * 3.0)) > 0.42
            delta = np.where(bubble, 0.26, -0.06 * np.sin(u * math.pi * 3.0))
            bu = np.where(bubble, 0.15, 0.0)
            bv = np.where(bubble, 0.15, 0.0)

        # Deterministic coarse UV cluster break so no huge monotone strip survives
        if grit > 0.0 and preset != "slime_translucent":
            cell = np.sin(np.floor(u * 6.0) * 12.9898 + np.floor((v + 1.0) * 4.0) * 78.233)
            delta = delta + float(grit) * 0.36 * np.sign(cell) * (np.abs(cell) > 0.45)
        return delta.astype(np.float32), bu.astype(np.float32), bv.astype(np.float32)

    # Ellipsoid: u_lon in [-1, 1], v_lat in [-1, 1]
    u_q = np.floor((u + 1.0) * 5.0) / 5.0 - 1.0
    v_q = np.floor((v + 1.0) * 5.0) / 5.0 - 1.0
    delta = np.zeros_like(u, dtype=np.float32)
    bu = np.zeros_like(u, dtype=np.float32)
    bv = np.zeros_like(u, dtype=np.float32)

    if preset == "armored":
        # Breastplate/collar/belt plate breaks + sternum ridge + shoulder trim
        belt = (v >= -0.35) & (v <= -0.15)
        collar = (v >= 0.42) & (v <= 0.62)
        seam = (np.abs(v + 0.14) < 0.055) | (np.abs(v - 0.41) < 0.055) | (np.abs(u) < 0.07)
        plate_facet = np.sin(u_q * math.pi * 3.0) * np.cos(v_q * math.pi * 2.5)
        delta = 0.22 * plate_facet + np.where(belt | collar, 0.24, 0.0)
        delta = np.where(seam, -0.30, delta)
        bu = np.where(np.abs(u) < 0.07, -0.28, 0.22 * np.cos(u_q * math.pi * 3.0))
        bv = np.where(seam, -0.28, 0.18 * np.sin(v_q * math.pi * 2.5))
    elif preset == "chitin_plates":
        chev = np.sin((v * (bands + 1.0) + 0.35 * np.abs(u_q)) * math.pi * 1.8)
        spine = np.abs(u) < 0.14
        delta = 0.26 * np.sign(chev) * (np.abs(chev) > 0.22) + np.where(spine, 0.20, 0.0)
        bu = 0.22 * np.sin(u_q * math.pi * 3.0)
        bv = 0.28 * np.cos((v * (bands + 1.0)) * math.pi * 1.8)
    elif preset == "organic_muscle":
        ribs = np.sin(v_q * math.pi * 3.5) * np.cos(u_q * math.pi * 2.5)
        dorsal = (v > 0.30) & (np.abs(u) < 0.45)
        fur_band = (np.abs(v - 0.15) < 0.09) | (np.abs(v + 0.30) < 0.09)
        if cel_bands is not None and int(cel_bands) <= 3:
            u_t = np.floor((u + 1.0) * 8.0)
            v_t = np.floor((v + 1.0) * 7.0)
            tuft = np.sin(u_t * 1.9 + v_t * 2.3) * np.cos(v_t * 1.7 - u_t * 1.1)
            delta = (
                0.24 * ribs
                + np.where(dorsal, 0.18, 0.0)
                + np.where(fur_band, -0.22, 0.0)
                + 0.32 * np.sign(tuft) * (np.abs(tuft) > 0.32)
            )
        else:
            delta = 0.24 * ribs + np.where(dorsal, 0.18, 0.0) + np.where(fur_band, -0.22, 0.0)
        bu = 0.20 * np.sin(u_q * math.pi * 2.5)
        bv = 0.24 * np.cos(v_q * math.pi * 3.5)
    elif preset == "cloth_draped":
        folds = np.sin((u_q * 3.0 + v_q * 2.2) * math.pi)
        sash = np.abs(u - v * 0.65) < 0.16
        delta = 0.22 * folds + np.where(sash, 0.24, 0.0)
        bu = 0.20 * np.cos((u_q * 3.0 + v_q * 2.2) * math.pi)
        bv = 0.18 * folds
    else:  # slime_translucent
        speck = (np.sin(u_q * math.pi * 4.0) * np.sin(v_q * math.pi * 4.0)) > 0.45
        delta = np.where(speck, 0.25, 0.0)
        bu = np.where(speck, 0.15, 0.0)
        bv = np.where(speck, 0.15, 0.0)

    if grit > 0.0 and preset != "slime_translucent":
        cell = np.sin(np.floor((u + 1.0) * 5.0) * 17.13 + np.floor((v + 1.0) * 5.0) * 43.71)
        delta = delta + float(grit) * 0.34 * np.sign(cell) * (np.abs(cell) > 0.45)

    return delta.astype(np.float32), bu.astype(np.float32), bv.astype(np.float32)


def _quantize_ramp_vec(ramp: Sequence[int], shade: np.ndarray) -> np.ndarray:
    ramp_arr = np.asarray(ramp, dtype=np.int16)
    n_r = len(ramp_arr)
    if n_r <= 1:
        return np.full(shade.shape, int(ramp_arr[0]), dtype=np.int16)
    s = np.clip(shade, 0.0, 0.999999)
    idx = np.minimum(n_r - 1, (s * float(n_r)).astype(np.int32))
    return ramp_arr[idx]


def _rasterize_ellipsoid(
    zbuf: np.ndarray,
    cbuf: np.ndarray,
    pbuf: np.ndarray,
    sbuf: np.ndarray,
    *,
    center_world: Tuple[float, float, float],
    axes_world: Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]],
    radii: Tuple[float, float, float],
    w_canvas: int,
    h_canvas: int,
    part_idx: int,
    seg_idx: int,
    ramp: Sequence[int],
    light_dir: Tuple[float, float, float],
    shade_bias: float = 0.0,
    shbuf: Optional[np.ndarray] = None,
    nbuf: Optional[np.ndarray] = None,
    detail_cfg: Optional[Dict[str, Any]] = None,
    seamless: bool = False,
) -> None:
    """Vectorized analytic 3D oriented ellipsoid rasterizer with UV-locked detail, rim, and normals."""
    cx_c = (w_canvas - 1) * 0.5
    by_c = h_canvas - 1.0
    cx, cy, cz = center_world
    u_ax, v_ax, w_ax = axes_world
    rx, ry, rz = max(0.75, radii[0]), max(0.75, radii[1]), max(0.75, radii[2])
    r_max = max(rx, ry, rz) + 1.5

    px_min = max(0, int(math.floor(cx_c + cx - r_max)))
    px_max = min(w_canvas - 1, int(math.ceil(cx_c + cx + r_max)))
    py_min = max(0, int(math.floor(by_c - cy - r_max)))
    py_max = min(h_canvas - 1, int(math.ceil(by_c - cy + r_max)))
    if px_min > px_max or py_min > py_max:
        return

    inv_rx, inv_ry, inv_rz = 1.0 / rx, 1.0 / ry, 1.0 / rz
    du = u_ax[2] * inv_rx
    dv = v_ax[2] * inv_ry
    dw = w_ax[2] * inv_rz
    a_coef = du * du + dv * dv + dw * dw
    if a_coef <= 1e-12:
        return

    py_g, px_g = np.mgrid[py_min : py_max + 1, px_min : px_max + 1]
    dx = (px_g.astype(np.float64) - cx_c) - cx
    dy = (by_c - py_g.astype(np.float64)) - cy

    q0 = (dx * u_ax[0] + dy * u_ax[1]) * inv_rx
    q1 = (dx * v_ax[0] + dy * v_ax[1]) * inv_ry
    q2 = (dx * w_ax[0] + dy * w_ax[1]) * inv_rz
    b_coef = q0 * du + q1 * dv + q2 * dw
    c_coef = q0 * q0 + q1 * q1 + q2 * q2 - 1.0
    disc = b_coef * b_coef - a_coef * c_coef
    hit = disc >= 0.0
    if not hit.any():
        return

    z_rel = (-b_coef + np.sqrt(np.maximum(0.0, disc))) / a_coef
    z_hit = cz + z_rel
    z_sub = zbuf[py_min : py_max + 1, px_min : px_max + 1]
    take = hit & (z_hit > z_sub)
    if not take.any():
        return

    qh0 = q0 + z_rel * du
    qh1 = q1 + z_rel * dv
    qh2 = q2 + z_rel * dw
    nl0, nl1, nl2 = qh0 * inv_rx, qh1 * inv_ry, qh2 * inv_rz
    nx = nl0 * u_ax[0] + nl1 * v_ax[0] + nl2 * w_ax[0]
    ny = nl0 * u_ax[1] + nl1 * v_ax[1] + nl2 * w_ax[1]
    nz = nl0 * u_ax[2] + nl1 * v_ax[2] + nl2 * w_ax[2]
    nmag = np.sqrt(nx * nx + ny * ny + nz * nz)
    safe_n = np.where(nmag > 1e-12, nmag, 1.0)
    nx = nx / safe_n
    ny = ny / safe_n
    nz = nz / safe_n

    dcfg = detail_cfg or {"preset": "none", "rim_highlight": False, "uv_lock": False}
    preset = str(dcfg.get("preset", "none"))
    if preset != "none":
        if bool(dcfg.get("uv_lock", True)):
            u_uv = np.arctan2(qh0, qh2) / math.pi
            v_uv = np.arcsin(np.clip(qh1, -1.0, 1.0)) / (0.5 * math.pi)
        else:
            u_uv = dx / max(1.0, rx)
            v_uv = dy / max(1.0, ry)
        s_delta, bu, bv = _eval_uv_detail_vec(
            u_uv.astype(np.float32),
            v_uv.astype(np.float32),
            preset=preset,
            shape_kind="ellipsoid",
            bands=int(dcfg.get("bands", 4)),
            joint_accent=bool(dcfg.get("joint_accent", not seamless)),
            grit=float(dcfg.get("grit", 0.25)),
            seamless=seamless,
            cel_bands=dcfg.get("cel_bands"),
        )
        nx = nx + bu * u_ax[0] + bv * v_ax[0]
        ny = ny + bu * u_ax[1] + bv * v_ax[1]
        nz = np.maximum(0.05, nz + 0.35 * (bu * u_ax[2] + bv * v_ax[2]))
        nmag2 = np.sqrt(nx * nx + ny * ny + nz * nz)
        safe_n2 = np.where(nmag2 > 1e-12, nmag2, 1.0)
        nx, ny, nz = nx / safe_n2, ny / safe_n2, nz / safe_n2
    else:
        s_delta = np.zeros_like(nx, dtype=np.float32)

    lx_dir, ly_dir, lz_dir = light_dir
    ndotl = np.maximum(0.0, nx * lx_dir + ny * ly_dir + nz * lz_dir)
    rim_out = 1.0 if seamless else np.where(np.abs(nz) < 0.24, 0.0, 1.0)
    rim_boost = (
        np.where((ndotl >= 0.68) & (nz >= 0.24) & (nz <= 0.62), 0.18, 0.0)
        if bool(dcfg.get("rim_highlight", False))
        else 0.0
    )
    shade = (0.18 + 0.82 * ndotl + shade_bias + s_delta + rim_boost) * rim_out
    q_col = _quantize_ramp_vec(ramp, shade)

    z_sub[take] = z_hit[take]
    cbuf[py_min : py_max + 1, px_min : px_max + 1][take] = q_col[take]
    pbuf[py_min : py_max + 1, px_min : px_max + 1][take] = part_idx
    sbuf[py_min : py_max + 1, px_min : px_max + 1][take] = seg_idx
    if shbuf is not None:
        shbuf[py_min : py_max + 1, px_min : px_max + 1][take] = shade[take].astype(np.float32)
    if nbuf is not None:
        n_sub = nbuf[py_min : py_max + 1, px_min : px_max + 1]
        n_sub[take, 0] = nx[take].astype(np.float32)
        n_sub[take, 1] = ny[take].astype(np.float32)
        n_sub[take, 2] = np.maximum(0.0, nz[take]).astype(np.float32)


def _rasterize_capsule(
    zbuf: np.ndarray,
    cbuf: np.ndarray,
    pbuf: np.ndarray,
    sbuf: np.ndarray,
    *,
    p_a: Tuple[float, float, float],
    p_b: Tuple[float, float, float],
    r_a: float,
    r_b: float,
    w_canvas: int,
    h_canvas: int,
    part_idx: int,
    seg_idx: int,
    ramp: Sequence[int],
    light_dir: Tuple[float, float, float],
    shade_bias: float = 0.0,
    shbuf: Optional[np.ndarray] = None,
    nbuf: Optional[np.ndarray] = None,
    detail_cfg: Optional[Dict[str, Any]] = None,
    seamless: bool = False,
) -> None:
    """Vectorized analytic 3D tapered capsule rasterizer with bone-locked UV detail, rim, and normals."""
    cx_c = (w_canvas - 1) * 0.5
    by_c = h_canvas - 1.0
    ax, ay, az = p_a
    bx, by, bz = p_b
    abx, aby = bx - ax, by - ay
    ab_len2 = abx * abx + aby * aby
    pad = max(r_a, r_b) + 1.5

    px_min = max(0, int(math.floor(cx_c + min(ax, bx) - pad)))
    px_max = min(w_canvas - 1, int(math.ceil(cx_c + max(ax, bx) + pad)))
    py_min = max(0, int(math.floor(by_c - max(ay, by) - pad)))
    py_max = min(h_canvas - 1, int(math.ceil(by_c - min(ay, by) + pad)))
    if px_min > px_max or py_min > py_max:
        return

    py_g, px_g = np.mgrid[py_min : py_max + 1, px_min : px_max + 1]
    wx = px_g.astype(np.float64) - cx_c
    wy = by_c - py_g.astype(np.float64)

    if ab_len2 <= 1e-12:
        s = np.zeros_like(wx)
        tx, ty = 1.0, 0.0
    else:
        s = np.clip(((wx - ax) * abx + (wy - ay) * aby) / ab_len2, 0.0, 1.0)
        ab_len = math.sqrt(ab_len2)
        tx, ty = abx / ab_len, aby / ab_len
    px_n, py_n = -ty, tx

    pc_x = ax + s * abx
    pc_y = ay + s * aby
    pc_z = az + s * (bz - az)
    rs = r_a + s * (r_b - r_a)
    dx = wx - pc_x
    dy = wy - pc_y
    d2 = dx * dx + dy * dy
    hit = d2 <= (rs * rs)
    if not hit.any():
        return

    dz = np.sqrt(np.maximum(0.0, rs * rs - d2))
    z_hit = pc_z + dz
    z_sub = zbuf[py_min : py_max + 1, px_min : px_max + 1]
    take = hit & (z_hit > z_sub)
    if not take.any():
        return

    inv_r = 1.0 / np.maximum(1e-9, rs)
    nx = dx * inv_r
    ny = dy * inv_r
    nz = dz * inv_r

    dcfg = detail_cfg or {"preset": "none", "rim_highlight": False, "uv_lock": False}
    preset = str(dcfg.get("preset", "none"))
    if preset != "none":
        if bool(dcfg.get("uv_lock", True)):
            d_perp = dx * px_n + dy * py_n
            u_uv = s
            v_uv = np.arctan2(d_perp, dz) / math.pi
        else:
            u_uv = (wx - ax) / max(1.0, math.sqrt(ab_len2) + r_a)
            v_uv = (wy - ay) / max(1.0, r_a + r_b)
        s_delta, bu, bv = _eval_uv_detail_vec(
            u_uv.astype(np.float32),
            v_uv.astype(np.float32),
            preset=preset,
            shape_kind="capsule",
            bands=int(dcfg.get("bands", 4)),
            joint_accent=bool(dcfg.get("joint_accent", True)),
            grit=float(dcfg.get("grit", 0.25)),
        )
        nx = nx + bu * tx + bv * px_n
        ny = ny + bu * ty + bv * py_n
        nz = np.maximum(0.05, nz)
        nmag = np.sqrt(nx * nx + ny * ny + nz * nz)
        safe_n = np.where(nmag > 1e-12, nmag, 1.0)
        nx, ny, nz = nx / safe_n, ny / safe_n, nz / safe_n
    else:
        s_delta = np.zeros_like(nx, dtype=np.float32)

    lx_dir, ly_dir, lz_dir = light_dir
    ndotl = np.maximum(0.0, nx * lx_dir + ny * ly_dir + nz * lz_dir)
    rim_out = np.where(nz < 0.22, 0.0, 1.0)
    rim_boost = (
        np.where((ndotl >= 0.68) & (nz >= 0.22) & (nz <= 0.62), 0.18, 0.0)
        if bool(dcfg.get("rim_highlight", False))
        else 0.0
    )
    shade = (0.20 + 0.80 * ndotl + shade_bias + s_delta + rim_boost) * rim_out
    q_col = _quantize_ramp_vec(ramp, shade)

    z_sub[take] = z_hit[take]
    cbuf[py_min : py_max + 1, px_min : px_max + 1][take] = q_col[take]
    pbuf[py_min : py_max + 1, px_min : px_max + 1][take] = part_idx
    sbuf[py_min : py_max + 1, px_min : px_max + 1][take] = seg_idx
    if shbuf is not None:
        shbuf[py_min : py_max + 1, px_min : px_max + 1][take] = shade[take].astype(np.float32)
    if nbuf is not None:
        n_sub = nbuf[py_min : py_max + 1, px_min : px_max + 1]
        n_sub[take, 0] = nx[take].astype(np.float32)
        n_sub[take, 1] = ny[take].astype(np.float32)
        n_sub[take, 2] = np.maximum(0.0, nz[take]).astype(np.float32)


def _rasterize_limb_chain_seamless(
    zbuf: np.ndarray,
    cbuf: np.ndarray,
    pbuf: np.ndarray,
    sbuf: np.ndarray,
    *,
    p_a: Tuple[float, float, float],
    p_b: Tuple[float, float, float],
    p_c: Tuple[float, float, float],
    r_a: float,
    r_b: float,
    r_c: float,
    w_canvas: int,
    h_canvas: int,
    part_idx: int,
    seg_idx: int,
    ramp: Sequence[int],
    light_dir: Tuple[float, float, float],
    shade_bias: float = 0.0,
    shbuf: Optional[np.ndarray] = None,
    nbuf: Optional[np.ndarray] = None,
    detail_cfg: Optional[Dict[str, Any]] = None,
) -> None:
    """Vectorized C1 2D-SDF smooth-min 2-bone limb rasterizer (no internal dark caps or elbow cliffs)."""
    cx_c = (w_canvas - 1) * 0.5
    by_c = h_canvas - 1.0
    ax, ay, az = p_a
    bx, by, bz = p_b
    cx, cy, cz = p_c
    k = max(1.0, 0.45 * r_b)
    pad = max(r_a, r_b, r_c) + k + 1.5

    px_min = max(0, int(math.floor(cx_c + min(ax, bx, cx) - pad)))
    px_max = min(w_canvas - 1, int(math.ceil(cx_c + max(ax, bx, cx) + pad)))
    py_min = max(0, int(math.floor(by_c - max(ay, by, cy) - pad)))
    py_max = min(h_canvas - 1, int(math.ceil(by_c - min(ay, by, cy) + pad)))
    if px_min > px_max or py_min > py_max:
        return

    py_g, px_g = np.mgrid[py_min : py_max + 1, px_min : px_max + 1]
    wx = px_g.astype(np.float64) - cx_c
    wy = by_c - py_g.astype(np.float64)

    def _seg_sdf(
        sx0: float, sy0: float, sz0: float,
        sx1: float, sy1: float, sz1: float,
        sr0: float, sr1: float,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        abx, aby = sx1 - sx0, sy1 - sy0
        ab_len2 = abx * abx + aby * aby
        if ab_len2 <= 1e-12:
            s = np.zeros_like(wx)
            px_n, py_n = 0.0, 1.0
        else:
            s = np.clip(((wx - sx0) * abx + (wy - sy0) * aby) / ab_len2, 0.0, 1.0)
            ab_len = math.sqrt(ab_len2)
            px_n, py_n = -aby / ab_len, abx / ab_len
        pc_x = sx0 + s * abx
        pc_y = sy0 + s * aby
        pc_z = sz0 + s * (sz1 - sz0)
        rs = sr0 + s * (sr1 - sr0)
        dx = wx - pc_x
        dy = wy - pc_y
        dist = np.sqrt(dx * dx + dy * dy)
        sdf = dist - rs
        safe_d = np.where(dist > 1e-9, dist, 1.0)
        gx = np.where(dist > 1e-9, dx / safe_d, 0.0)
        gy = np.where(dist > 1e-9, dy / safe_d, 0.0)
        d_perp = dx * px_n + dy * py_n
        return s, rs, pc_z, sdf, gx, gy, d_perp

    s1, r1, pc_z1, sdf1, gx1, gy1, d_perp1 = _seg_sdf(ax, ay, az, bx, by, bz, r_a, r_b)
    s2, r2, pc_z2, sdf2, gx2, gy2, d_perp2 = _seg_sdf(bx, by, bz, cx, cy, cz, r_b, r_c)

    h = np.clip(0.5 + 0.5 * (sdf2 - sdf1) / k, 0.0, 1.0)
    sdf_u = sdf2 * (1.0 - h) + sdf1 * h - k * h * (1.0 - h)
    hit = sdf_u <= 0.0
    if not hit.any():
        return

    r_u = np.maximum(1e-6, h * r1 + (1.0 - h) * r2)
    pc_z_u = h * pc_z1 + (1.0 - h) * pc_z2
    gx = h * gx1 + (1.0 - h) * gx2
    gy = h * gy1 + (1.0 - h) * gy2
    gmag = np.sqrt(gx * gx + gy * gy)
    # Keep exact unit gradient where segments align, without amplifying opposing-gradient cancellation at tight creases
    g_scale = np.where(gmag > 1.0, 1.0 / np.maximum(gmag, 1e-9), 1.0)
    gx = gx * g_scale
    gy = gy * g_scale
    u_chain = h * (0.5 * s1) + (1.0 - h) * (0.5 + 0.5 * s2)

    d_eff = np.maximum(0.0, r_u + sdf_u)
    dz = np.sqrt(np.maximum(0.0, r_u * r_u - d_eff * d_eff))
    z_hit = pc_z_u + dz
    z_sub = zbuf[py_min : py_max + 1, px_min : px_max + 1]
    take = hit & (z_hit > z_sub)
    if not take.any():
        return

    nx = (d_eff / r_u) * gx
    ny = (d_eff / r_u) * gy
    nz = np.maximum(0.25, dz / r_u)
    nmag = np.sqrt(nx * nx + ny * ny + nz * nz)
    safe_n = np.where(nmag > 1e-12, nmag, 1.0)
    nx, ny, nz = nx / safe_n, ny / safe_n, nz / safe_n

    # Relax interior pinched elbow/knee saddle normals where opposing bone gradients partially cancel (gmag < 0.9)
    hpad = np.pad(hit, 1, constant_values=False)
    hit4 = hit & hpad[:-2, 1:-1] & hpad[2:, 1:-1] & hpad[1:-1, :-2] & hpad[1:-1, 2:]
    crease_m = hit4 & (h > 0.05) & (h < 0.95) & (gmag < 0.9)
    if crease_m.any():
        sh_box, sw_box = hit.shape
        hm = hit.astype(np.float64)
        p_nx = np.pad(nx * hm, 1, mode="constant", constant_values=0.0)
        p_ny = np.pad(ny * hm, 1, mode="constant", constant_values=0.0)
        p_nz = np.pad(nz * hm, 1, mode="constant", constant_values=0.0)
        p_wt = np.pad(hm, 1, mode="constant", constant_values=0.0)
        acc_x = np.zeros_like(nx)
        acc_y = np.zeros_like(ny)
        acc_z = np.zeros_like(nz)
        acc_w = np.zeros_like(nx)
        for dy_n in (-1, 0, 1):
            for dx_n in (-1, 0, 1):
                wt_k = 2.0 if (dy_n == 0 and dx_n == 0) else 1.0
                sl_y = slice(1 + dy_n, 1 + dy_n + sh_box)
                sl_x = slice(1 + dx_n, 1 + dx_n + sw_box)
                acc_x += wt_k * p_nx[sl_y, sl_x]
                acc_y += wt_k * p_ny[sl_y, sl_x]
                acc_z += wt_k * p_nz[sl_y, sl_x]
                acc_w += wt_k * p_wt[sl_y, sl_x]
        sw_safe = np.where(acc_w > 1e-9, acc_w, 1.0)
        sx_n = acc_x / sw_safe
        sy_n = acc_y / sw_safe
        sz_n = np.maximum(0.25, acc_z / sw_safe)
        smag = np.sqrt(sx_n * sx_n + sy_n * sy_n + sz_n * sz_n)
        ssafe = np.where(smag > 1e-12, smag, 1.0)
        nx = np.where(crease_m, sx_n / ssafe, nx)
        ny = np.where(crease_m, sy_n / ssafe, ny)
        nz = np.where(crease_m, sz_n / ssafe, nz)

    dcfg = detail_cfg or {"preset": "none", "rim_highlight": False, "uv_lock": False}
    preset = str(dcfg.get("preset", "none"))
    if preset != "none":
        if bool(dcfg.get("uv_lock", True)):
            u_uv = u_chain
            v_uv = np.arctan2(h * d_perp1 + (1.0 - h) * d_perp2, dz) / math.pi
        else:
            span = max(1.0, math.hypot(bx - ax, by - ay) + math.hypot(cx - bx, cy - by) + r_a)
            u_uv = (wx - ax) / span
            v_uv = (wy - ay) / max(1.0, r_a + r_b + r_c)
        s_delta, _bu, _bv = _eval_uv_detail_vec(
            u_uv.astype(np.float32),
            v_uv.astype(np.float32),
            preset=preset,
            shape_kind="capsule",
            bands=int(dcfg.get("bands", 4)),
            joint_accent=bool(dcfg.get("joint_accent", False)),
            grit=float(dcfg.get("grit", 0.25)),
            seamless=True,
            cel_bands=dcfg.get("cel_bands"),
        )
    else:
        s_delta = np.zeros_like(nx, dtype=np.float32)

    lx_dir, ly_dir, lz_dir = light_dir
    ndotl = np.maximum(0.0, nx * lx_dir + ny * ly_dir + nz * lz_dir)
    rim_boost = (
        np.where((ndotl >= 0.68) & (nz >= 0.24) & (nz <= 0.62), 0.18, 0.0)
        if bool(dcfg.get("rim_highlight", False))
        else 0.0
    )
    shade = 0.20 + 0.80 * ndotl + shade_bias + s_delta + rim_boost
    if shade_bias > 0.0 and len(ramp) >= 4:
        shade = np.maximum(0.26, shade)
    q_col = _quantize_ramp_vec(ramp, shade)

    z_sub[take] = z_hit[take]
    cbuf[py_min : py_max + 1, px_min : px_max + 1][take] = q_col[take]
    pbuf[py_min : py_max + 1, px_min : px_max + 1][take] = part_idx
    sbuf[py_min : py_max + 1, px_min : px_max + 1][take] = seg_idx
    if shbuf is not None:
        shbuf[py_min : py_max + 1, px_min : px_max + 1][take] = shade[take].astype(np.float32)
    if nbuf is not None:
        n_sub = nbuf[py_min : py_max + 1, px_min : px_max + 1]
        n_sub[take, 0] = nx[take].astype(np.float32)
        n_sub[take, 1] = ny[take].astype(np.float32)
        n_sub[take, 2] = np.maximum(0.0, nz[take]).astype(np.float32)


def _apply_depth_ao_pass(
    lids: Tuple[str, ...],
    zbufs: Dict[str, np.ndarray],
    cbufs: Dict[str, np.ndarray],
    pbufs: Dict[str, np.ndarray],
    shbufs: Dict[str, np.ndarray],
    *,
    part_ramps: Dict[int, List[int]],
    ao_strength: float,
    scale: float,
    light_dir: Tuple[float, float, float],
    seamless: bool = False,
) -> None:
    """Vectorized depth-buffer inter-part AO & overhang cast shadow darkening."""
    if ao_strength <= 1e-6:
        return
    h, w = cbufs[lids[0]].shape
    # Composite top-visible z, part, and layer index across limbs_front -> torso_core -> limbs_back
    z_comp = np.full((h, w), -1e9, dtype=np.float64)
    p_comp = np.full((h, w), PART_NONE, dtype=np.int16)
    l_comp = np.full((h, w), -1, dtype=np.int16)
    for l_idx in range(len(lids) - 1, -1, -1):
        lid = lids[l_idx]
        op = cbufs[lid] >= 0
        take = op & (p_comp == PART_NONE)
        z_comp[take] = zbufs[lid][take]
        p_comp[take] = pbufs[lid][take]
        l_comp[take] = l_idx

    r1 = max(1, int(round(1.5 * scale)))
    r2 = max(2, int(round(3.0 * scale)))
    # Biased slightly toward light origin (-lx_screen = +lx_world? light_dir=(-0.6, 0.7) -> top-left means pixels above-left cast shadows)
    l_dx = -1 if light_dir[0] < 0 else 1
    l_dy = -1 if light_dir[1] > 0 else 1  # +Y world is up -> -y in screen coords
    offsets = (
        (l_dy * r1, l_dx * r1, 1.0),
        (l_dy * r2, l_dx * r2, 0.85),
        (l_dy * r1, 0, 0.75),
        (0, l_dx * r1, 0.75),
        (-r1, 0, 0.45),
        (r1, 0, 0.35),
        (0, -r1, 0.35),
        (0, r1, 0.35),
    )
    z_thresh = 0.35 * scale
    zp = np.pad(z_comp, r2, mode="constant", constant_values=-1e9)
    pp = np.pad(p_comp, r2, mode="constant", constant_values=PART_NONE)
    lp = np.pad(l_comp, r2, mode="constant", constant_values=-1)
    fg_idx = lids.index("limbs_front") if "limbs_front" in lids else -1
    tc_idx = lids.index("torso_core") if "torso_core" in lids else -1

    for lid in lids:
        op_l = cbufs[lid] >= 0
        if not op_l.any():
            continue
        z_cur = zbufs[lid]
        p_cur = pbufs[lid]
        occ = np.zeros((h, w), dtype=np.float32)
        for dy, dx, wt in offsets:
            zn = zp[r2 + dy : r2 + dy + h, r2 + dx : r2 + dx + w]
            pn = pp[r2 + dy : r2 + dy + h, r2 + dx : r2 + dx + w]
            ln = lp[r2 + dy : r2 + dy + h, r2 + dx : r2 + dx + w]
            if seamless and lid == "limbs_front" and tc_idx >= 0:
                valid_occ = (pn != PART_NONE) & (pn != p_cur) & (ln != tc_idx)
            elif seamless and lid == "torso_core" and fg_idx >= 0:
                valid_occ = (pn != PART_NONE) & (pn != p_cur) & (ln != fg_idx)
            else:
                valid_occ = (pn != PART_NONE) & (pn != p_cur)
            occluded = op_l & valid_occ & ((zn - z_cur) > z_thresh)
            if occluded.any():
                occ[occluded] += float(wt)
        occ = np.clip(occ / 2.2, 0.0, 1.0)
        affected = op_l & (occ > 0.05)
        if not affected.any():
            continue
        new_sh = np.maximum(0.0, shbufs[lid] - float(ao_strength) * occ)
        shbufs[lid][affected] = new_sh[affected]
        for pid in [int(v) for v in np.unique(p_cur[affected]).tolist()]:
            ramp = part_ramps.get(pid)
            if ramp is None:
                continue
            pm = affected & (p_cur == pid)
            cbufs[lid][pm] = _quantize_ramp_vec(ramp, new_sh[pm])


def _blend_torso_fg_limb_seam(
    cbufs: Dict[str, np.ndarray],
    pbufs: Dict[str, np.ndarray],
    shbufs: Dict[str, np.ndarray],
    nbufs: Dict[str, np.ndarray],
    *,
    chain_joints: Dict[str, Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]],
    limb_layers: Dict[str, str],
    part_to_idx: Dict[str, int],
    part_ramps: Dict[int, List[int]],
    w_c: int,
    h_c: int,
    r_up: float,
) -> None:
    """Softly blend normals and shade across foreground limb sockets overlapping torso (run before attachments)."""
    torso_idx = part_to_idx.get("torso", PART_NONE)
    if torso_idx < 0:
        return
    c_fg = cbufs["limbs_front"]
    p_fg = pbufs["limbs_front"]
    sh_fg = shbufs["limbs_front"]
    n_fg = nbufs["limbs_front"]
    c_tc = cbufs["torso_core"]
    p_tc = pbufs["torso_core"]
    sh_tc = shbufs["torso_core"]
    n_tc = nbufs["torso_core"]
    cx_c = (w_c - 1) * 0.5
    by_c = h_c - 1.0
    socket_r = max(2.5, 1.8 * r_up)
    pad_r = socket_r + 1.5

    for cname, (orig_w, _elb_w, _tip_w) in chain_joints.items():
        if limb_layers.get(cname) != "limbs_front":
            continue
        pidx = part_to_idx.get(cname, PART_NONE)
        if pidx < 0:
            continue
        sx0 = cx_c + orig_w[0]
        sy0 = by_c - orig_w[1]
        x0 = max(0, int(math.floor(sx0 - pad_r)))
        x1 = min(w_c - 1, int(math.ceil(sx0 + pad_r)))
        y0 = max(0, int(math.floor(sy0 - pad_r)))
        y1 = min(h_c - 1, int(math.ceil(sy0 + pad_r)))
        if x0 > x1 or y0 > y1:
            continue
        ys_box = slice(y0, y1 + 1)
        xs_box = slice(x0, x1 + 1)
        c_fg_s = c_fg[ys_box, xs_box]
        p_fg_s = p_fg[ys_box, xs_box]
        sh_fg_s = sh_fg[ys_box, xs_box]
        n_fg_s = n_fg[ys_box, xs_box]
        c_tc_s = c_tc[ys_box, xs_box]
        p_tc_s = p_tc[ys_box, xs_box]
        sh_tc_s = sh_tc[ys_box, xs_box]
        n_tc_s = n_tc[ys_box, xs_box]

        py_g, px_g = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
        dist = np.sqrt((px_g - sx0) ** 2 + (py_g - sy0) ** 2)
        in_sock = dist <= socket_r
        torso_op = (c_tc_s >= 0) & (p_tc_s == torso_idx)
        fg_sock = (c_fg_s >= 0) & (p_fg_s == pidx) & in_sock
        fg_ov = fg_sock & torso_op
        if not fg_ov.any():
            continue
        w_blend = np.clip(1.0 - dist / socket_r, 0.0, 1.0).astype(np.float32) * 0.55
        w3 = w_blend[..., None]
        nb = (1.0 - w3) * n_fg_s + w3 * n_tc_s
        nb[..., 2] = np.maximum(0.25, nb[..., 2])
        mag = np.sqrt(np.sum(nb * nb, axis=-1, keepdims=True))
        safe = np.where(mag > 1e-6, mag, 1.0)
        n_fg_s[fg_ov] = (nb / safe)[fg_ov]

        ramp = part_ramps.get(pidx)
        if ramp is not None:
            ws = (w_blend * 0.45).astype(np.float32)
            new_sh = (1.0 - ws) * sh_fg_s + ws * sh_tc_s
            if len(ramp) >= 4:
                new_sh = np.maximum(0.26, new_sh)
            sh_fg_s[fg_ov] = new_sh[fg_ov]
            c_fg_s[fg_ov] = _quantize_ramp_vec(ramp, new_sh[fg_ov])

        # Gently pull the 1px visible torso ring bordering the foreground socket toward the limb normal
        bh, bw = fg_sock.shape
        pad_fg = np.pad(fg_sock, 1, constant_values=False)
        adj_tc = torso_op & in_sock & (c_fg_s < 0) & (
            pad_fg[:-2, 1:-1] | pad_fg[2:, 1:-1] | pad_fg[1:-1, :-2] | pad_fg[1:-1, 2:]
        )
        if adj_tc.any():
            pad_n = np.pad(n_fg_s, ((1, 1), (1, 1), (0, 0)), mode="constant", constant_values=0.0)
            n_acc = np.zeros_like(n_tc_s)
            cnt = np.zeros((bh, bw, 1), dtype=np.float32)
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                m_d = pad_fg[1 + dy : 1 + dy + bh, 1 + dx : 1 + dx + bw]
                n_acc += pad_n[1 + dy : 1 + dy + bh, 1 + dx : 1 + dx + bw] * m_d[..., None]
                cnt += m_d[..., None].astype(np.float32)
            safe_c = np.where(cnt > 0.0, cnt, 1.0)
            n_avg = n_acc / safe_c
            n_t_new = 0.65 * n_tc_s + 0.35 * n_avg
            n_t_new[..., 2] = np.maximum(0.25, n_t_new[..., 2])
            tmag = np.sqrt(np.sum(n_t_new * n_t_new, axis=-1, keepdims=True))
            tsafe = np.where(tmag > 1e-6, tmag, 1.0)
            n_tc_s[adj_tc] = (n_t_new / tsafe)[adj_tc]


def _fill_tiny_part_holes(cbuf: np.ndarray, pbuf: np.ndarray, sbuf: np.ndarray) -> None:
    """Fill tiny <=4px enclosed cavities inside a single part (e.g. folded elbow crease) cleanly."""
    h, w = cbuf.shape
    for pid in sorted({int(v) for v in np.unique(pbuf) if v >= 0}):
        m = (pbuf == pid) & (cbuf >= 0)
        for hole in _extract_enclosed_holes(m, 8):
            if len(hole) > 4:
                continue
            for hx, hy in sorted(hole):
                if int(cbuf[hy, hx]) >= 0:
                    continue
                counts: Dict[Tuple[int, int], int] = {}
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dy == 0 and dx == 0:
                            continue
                        nx, ny = hx + dx, hy + dy
                        if 0 <= nx < w and 0 <= ny < h and int(pbuf[ny, nx]) == pid and int(cbuf[ny, nx]) >= 0:
                            key = (int(cbuf[ny, nx]), int(sbuf[ny, nx]))
                            counts[key] = counts.get(key, 0) + 1
                if counts:
                    best_c, best_s = max(counts.items(), key=lambda kv: (kv[1], -kv[0][0]))[0]
                    cbuf[hy, hx] = best_c
                    pbuf[hy, hx] = pid
                    sbuf[hy, hx] = best_s


def _cleanup_1px_orphans(cbuf: np.ndarray, pbuf: np.ndarray) -> None:
    """Replace isolated 1px color specks inside the same part with majority 8-neighbor color."""
    h, w = cbuf.shape
    op = cbuf >= 0
    if not op.any():
        return
    pad = np.pad(cbuf, 1, constant_values=-999)
    same = np.zeros_like(op)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            same |= pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w] == cbuf
    orphans = op & (~same)
    if not orphans.any():
        return
    ys, xs = np.nonzero(orphans)
    for py, px in zip(ys.tolist(), xs.tolist()):
        pid = int(pbuf[py, px])
        counts: Dict[int, int] = {}
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                nx, ny = px + dx, py + dy
                if 0 <= nx < w and 0 <= ny < h and int(pbuf[ny, nx]) == pid and int(cbuf[ny, nx]) >= 0:
                    col = int(cbuf[ny, nx])
                    counts[col] = counts.get(col, 0) + 1
        if counts:
            cbuf[py, px] = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]


def _resolve_procedural_ground_y(rig: Dict[str, Any]) -> int:
    """Derive one consistent `ground_y` across all actions for a procedural rig."""
    w_c, h_c = int(rig["canvas_size"][0]), int(rig["canvas_size"][1])
    if rig.get("ground_y") is not None:
        return int(rig["ground_y"])
    scale = min(w_c, h_c) / 64.0
    return int(h_c - max(2, int(round(3.0 * scale))))


def _rasterize_attachments(
    rig: Dict[str, Any],
    *,
    zbufs: Dict[str, np.ndarray],
    cbufs: Dict[str, np.ndarray],
    pbufs: Dict[str, np.ndarray],
    sbufs: Dict[str, np.ndarray],
    shbufs: Dict[str, np.ndarray],
    nbufs: Dict[str, np.ndarray],
    part_to_idx: Dict[str, int],
    seg_to_idx: Dict[str, int],
    ramps: Dict[str, List[int]],
    limb_layers: Dict[str, str],
    limb_sids: Dict[str, str],
    chain_joints: Dict[str, Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]],
    torso_world_c: Tuple[float, float, float],
    head_world_c: Tuple[float, float, float],
    torso_axes: Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]],
    head_axes: Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]],
    h_local_c: Tuple[float, float, float],
    torso_h: float,
    head_r: float,
    depth_t: float,
    to_world_fn: Any,
    light_dir: Tuple[float, float, float],
    w_c: int,
    h_c: int,
    scale: float,
    yaw_rad: float,
    lean_rad: float,
    r_tip: float,
    pal_lum: Optional[np.ndarray],
) -> Dict[str, Dict[str, Any]]:
    """Rasterize optional `rig["attachments"]` onto their mounted parent layer/part/segment and return screen anchors."""
    atts = rig.get("attachments")
    if not atts:
        return {}

    chains = rig["ik_chains"]
    cx_c = (w_c - 1) * 0.5
    by_c = h_c - 1.0
    att_anchors: Dict[str, Dict[str, Any]] = {}

    def _to_scr(wx: float, wy: float) -> Tuple[float, float]:
        return (
            round(max(0.0, min(float(w_c - 1), cx_c + wx)), 2),
            round(max(0.0, min(float(h_c - 1), by_c - wy)), 2),
        )

    for att in atts:
        mount = str(att["mount"])
        shape = str(att["shape"])
        target_part, anchor_kind = _resolve_attachment_mount(mount, chains)

        if target_part == "torso":
            lid = "torso_core"
            pidx = part_to_idx["torso"]
            sidx = seg_to_idx["seg_torso"]
            default_ramp = ramps["torso"]
            if shape == "cape":
                base_w = to_world_fn(0.0, 0.85 * torso_h, -0.42 * depth_t)
                nat_dx = -0.32 * math.cos(lean_rad) - 0.55 * math.sin(lean_rad)
                nat_dy = -0.95
            else:
                base_w = torso_world_c
                nat_dx, nat_dy = torso_axes[1][0], torso_axes[1][1]
        elif target_part == "head":
            lid = "torso_core"
            pidx = part_to_idx["head"]
            sidx = seg_to_idx["seg_head"]
            default_ramp = ramps["head"]
            if shape == "horn":
                base_w = to_world_fn(h_local_c[0], h_local_c[1] + 0.65 * head_r, h_local_c[2] + 0.1 * head_r)
            else:
                base_w = head_world_c
            nat_dx, nat_dy = head_axes[1][0], head_axes[1][1]
        else:
            lid = limb_layers[target_part]
            pidx = part_to_idx[target_part]
            sidx = seg_to_idx[limb_sids[target_part]]
            default_ramp = ramps["limb_fg"] if lid == "limbs_front" else ramps["limb_bg"]
            orig_w, elb_w, tip_w_joint = chain_joints[target_part]
            if anchor_kind == "chain_origin" or shape == "pauldron":
                base_w = orig_w
                side_s = 1.0 if orig_w[0] >= torso_world_c[0] else -1.0
                nat_dx, nat_dy = side_s, 0.35
            else:
                base_w = tip_w_joint
                nat_dx, nat_dy = tip_w_joint[0] - elb_w[0], tip_w_joint[1] - elb_w[1]

        nlen = math.hypot(nat_dx, nat_dy)
        if nlen <= 1e-6:
            dir_x, dir_y = (1.0, 0.0)
        else:
            dir_x, dir_y = (nat_dx / nlen, nat_dy / nlen)

        ang_rad = math.radians(float(att.get("angle_offset_deg", 0.0)))
        ca, sa = math.cos(ang_rad), math.sin(ang_rad)
        fx = dir_x * ca - dir_y * sa
        fy = dir_x * sa + dir_y * ca
        px_v, py_v = -fy, fx

        off_xy = att.get("offset_px", [0.0, 0.0])
        bx = float(base_w[0]) + float(off_xy[0])
        by = float(base_w[1]) + float(off_xy[1])
        bz = float(base_w[2]) + (-0.6 if shape == "cape" else 0.45)

        length_px = float(att["length_px"])
        width_px = float(att["width_px"])
        r_half = max(0.85, 0.5 * width_px)
        tip_w = (bx + fx * length_px, by + fy * length_px, bz + 0.12 * length_px * math.sin(yaw_rad))

        if att.get("color_indices"):
            cidxs = _dedup_keep_order([int(c) for c in att["color_indices"]])
            if pal_lum is not None and len(cidxs) > 1:
                cidxs = sorted(cidxs, key=lambda idx: (float(pal_lum[idx]), idx))
            att_ramp = cidxs
        else:
            att_ramp = list(default_ramp)

        s3_att = rig.get("style_3d") or {}
        is_cel_only_att = bool(s3_att.get("cel_only", False)) or (s3_att.get("surface_detail") is False)
        is_seamless_att = _resolve_joint_shading(rig) == "seamless"
        if max(w_c, h_c) >= 48 and not is_cel_only_att:
            att_dcfg: Dict[str, Any] = {
                "preset": "cloth_draped" if shape == "cape" else "armored",
                "rim_highlight": True,
                "uv_lock": True,
                "bands": 4,
                "joint_accent": not is_seamless_att,
                "grit": 0.18,
            }
        else:
            att_dcfg = {"preset": "none", "rim_highlight": False, "uv_lock": False}

        overlap = max(0.8, 0.55 * r_tip)
        if shape == "blade":
            p_start = (bx - fx * overlap, by - fy * overlap, bz)
            _rasterize_capsule(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=p_start, p_b=tip_w,
                r_a=max(1.1, r_half), r_b=max(0.75, 0.45 * r_half),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=0.10,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )
            # Compact crossguard near hilt
            gx = bx + fx * min(2.0 * scale, 0.15 * length_px)
            gy_w = by + fy * min(2.0 * scale, 0.15 * length_px)
            g_span = max(1.2, min(0.85 * width_px, 3.0 * scale))
            _rasterize_capsule(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=(gx - px_v * g_span, gy_w - py_v * g_span, bz + 0.15),
                p_b=(gx + px_v * g_span, gy_w + py_v * g_span, bz + 0.15),
                r_a=max(0.8, 0.35 * width_px), r_b=max(0.8, 0.35 * width_px),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=0.04,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )
        elif shape == "staff":
            p_butt = (bx - fx * 0.25 * length_px, by - fy * 0.25 * length_px, bz)
            _rasterize_capsule(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=p_butt, p_b=tip_w,
                r_a=max(0.9, r_half), r_b=max(0.9, r_half),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=0.06,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )
            fin_r = max(1.2, r_half * 1.35)
            _rasterize_ellipsoid(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                center_world=tip_w,
                axes_world=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                radii=(fin_r, fin_r, fin_r),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=0.14,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )
        elif shape == "shield":
            sc_w = (bx + fx * 0.25 * length_px, by + fy * 0.25 * length_px, bz + 0.6)
            sh_axes = ((fx, fy, 0.0), (px_v, py_v, 0.0), (0.0, 0.0, 1.0))
            _rasterize_ellipsoid(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                center_world=sc_w,
                axes_world=sh_axes,
                radii=(max(1.5, 0.5 * length_px), max(1.5, 0.5 * width_px), max(1.2, 0.35 * min(length_px, width_px))),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=0.08,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )
        elif shape == "cape":
            mid_w = (
                bx + fx * 0.5 * length_px - 0.12 * length_px * math.sin(lean_rad),
                by + fy * 0.5 * length_px,
                bz - 0.4,
            )
            _rasterize_capsule(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=(bx, by, bz), p_b=mid_w,
                r_a=max(1.4, 0.38 * width_px), r_b=max(1.6, 0.48 * width_px),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=-0.06,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )
            _rasterize_capsule(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=mid_w, p_b=tip_w,
                r_a=max(1.6, 0.48 * width_px), r_b=max(1.8, 0.55 * width_px),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=-0.08,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )
        elif shape == "horn":
            p_root = (bx - fx * 0.8, by - fy * 0.8, bz)
            mid_h = (bx + fx * 0.55 * length_px + px_v * 0.14 * length_px, by + fy * 0.55 * length_px + py_v * 0.14 * length_px, bz + 0.1)
            _rasterize_capsule(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=p_root, p_b=mid_h,
                r_a=max(1.0, r_half), r_b=max(0.85, 0.7 * r_half),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=0.06,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )
            _rasterize_capsule(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=mid_h, p_b=tip_w,
                r_a=max(0.85, 0.7 * r_half), r_b=max(0.65, 0.35 * r_half),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=0.10,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )
        else:  # pauldron
            pc_w = (bx + fx * 0.15 * length_px, by + fy * 0.15 * length_px, bz + 0.5)
            p_axes = ((fx, fy, 0.0), (px_v, py_v, 0.0), (0.0, 0.0, 1.0))
            _rasterize_ellipsoid(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                center_world=pc_w,
                axes_world=p_axes,
                radii=(max(1.4, 0.5 * length_px), max(1.4, 0.5 * width_px), max(1.2, 0.45 * min(length_px, width_px))),
                w_canvas=w_c, h_canvas=h_c,
                part_idx=pidx, seg_idx=sidx,
                ramp=att_ramp, light_dir=light_dir, shade_bias=0.10,
                shbuf=shbufs[lid], nbuf=nbufs[lid], detail_cfg=att_dcfg,
            )

        base_scr = _to_scr(bx, by)
        tip_scr = _to_scr(tip_w[0], tip_w[1])
        mid_scr = (round(0.5 * (base_scr[0] + tip_scr[0]), 2), round(0.5 * (base_scr[1] + tip_scr[1]), 2))

        if shape in ("blade", "staff"):
            att_anchors.setdefault("weapon_base", {"x": base_scr[0], "y": base_scr[1], "z_layer": lid, "visible": True})
            att_anchors.setdefault("weapon_tip", {"x": tip_scr[0], "y": tip_scr[1], "z_layer": lid, "visible": True})

        req_ancs = att.get("anchors") or ()
        n_anc = len(req_ancs)
        for a_i, aname in enumerate(req_ancs):
            low_a = aname.lower()
            if low_a.endswith(("_base", "_root", "_hilt")):
                pt_xy = base_scr
            elif low_a.endswith(("_tip", "_end")):
                pt_xy = tip_scr
            elif n_anc == 1:
                pt_xy = mid_scr
            elif a_i == 0:
                pt_xy = base_scr
            elif a_i == n_anc - 1:
                pt_xy = tip_scr
            else:
                u = float(a_i) / float(n_anc - 1)
                pt_xy = (
                    round(base_scr[0] + u * (tip_scr[0] - base_scr[0]), 2),
                    round(base_scr[1] + u * (tip_scr[1] - base_scr[1]), 2),
                )
            att_anchors[aname] = {"x": pt_xy[0], "y": pt_xy[1], "z_layer": lid, "visible": True}

    return att_anchors


def _render_pose_m2(
    rig: Dict[str, Any],
    pose: Dict[str, Any],
    *,
    part_to_idx: Dict[str, int],
    seg_to_idx: Dict[str, int],
    ramps: Dict[str, List[int]],
    has_head: bool,
    ground_y: Optional[int] = None,
    pal_lum: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Rasterize one 3D pose onto M2 layers (`limbs_back`, `torso_core`, `limbs_front`)."""
    w_c, h_c = int(rig["canvas_size"][0]), int(rig["canvas_size"][1])
    scale = min(w_c, h_c) / 64.0
    arch = str(rig["archetype"])
    props = rig["proportions"]
    chains = rig["ik_chains"]
    s3_cfg = rig.get("style_3d") or {}
    raw_ldir = s3_cfg.get("light_dir")
    light_dir = _norm3((float(raw_ldir[0]), float(raw_ldir[1]), float(raw_ldir[2]))) if raw_ldir is not None else _norm3(_DEFAULT_LIGHT_3D)

    ro_x, ro_y = float(pose["root_offset"][0]), float(pose["root_offset"][1])
    sx_sq, sy_sq = float(pose["squash"][0]), float(pose["squash"][1])
    sz_sq = 1.0 / max(0.35, min(2.5, sx_sq * sy_sq))
    yaw_rad = math.radians(float(pose["torso_yaw_deg"]))
    lean_rad = math.radians(float(pose["torso_lean_deg"]))
    head_yaw_rad = math.radians(float(pose.get("head_yaw_deg", 0.0)))
    d_off = float(pose.get("depth_offset", 0.0))

    root_h = float(props["root_height_px"])
    torso_w = float(props["torso_width_px"])
    torso_h = float(props["torso_height_px"])
    head_r = float(props["head_radius_px"])
    depth_t = float(props["depth_thickness_px"])

    def _to_world(lx: float, ly: float, lz: float) -> Tuple[float, float, float]:
        rx, ry, rz = _rot_yaw_lean(lx * sx_sq, ly * sy_sq, lz * sz_sq, yaw_rad, lean_rad)
        return (rx + ro_x, ry + root_h + ro_y, rz + d_off)

    torso_axes = (
        _rot_yaw_lean(1.0, 0.0, 0.0, yaw_rad, lean_rad),
        _rot_yaw_lean(0.0, 1.0, 0.0, yaw_rad, lean_rad),
        _rot_yaw_lean(0.0, 0.0, 1.0, yaw_rad, lean_rad),
    )
    head_axes = (
        _rot_yaw_lean(1.0, 0.0, 0.0, yaw_rad + head_yaw_rad, lean_rad),
        _rot_yaw_lean(0.0, 1.0, 0.0, yaw_rad + head_yaw_rad, lean_rad),
        _rot_yaw_lean(0.0, 0.0, 1.0, yaw_rad + head_yaw_rad, lean_rad),
    )

    if arch == "quadruped":
        t_local_c = (0.0, 0.45 * torso_h, 0.0)
        t_radii = (max(2.0, 0.52 * torso_w * sx_sq + 1.0), max(2.0, 0.55 * torso_h * sy_sq + 1.0), max(2.0, 0.5 * depth_t * sz_sq))
        h_local_c = (0.48 * torso_w + 0.1 * head_r, 0.65 * torso_h, 0.0)
        h_radii = (max(1.8, head_r * sx_sq), max(1.8, head_r * sy_sq), max(1.8, head_r * sz_sq))
    elif arch == "slime_blob":
        t_local_c = (0.0, -0.15 * torso_h, 0.0)
        t_radii = (max(2.5, 0.5 * torso_w * sx_sq), max(2.5, 0.5 * torso_h * sy_sq), max(2.0, 0.5 * depth_t * sz_sq))
        h_local_c = (0.0, 0.32 * torso_h, 0.22 * depth_t)
        h_radii = (max(1.8, 0.52 * head_r * sx_sq), max(1.8, 0.52 * head_r * sy_sq), max(1.8, 0.52 * head_r * sz_sq))
    else:
        t_local_c = (0.0, 0.5 * torso_h, 0.0)
        t_radii = (max(2.2, 0.52 * torso_w * sx_sq + 1.2), max(2.2, 0.54 * torso_h * sy_sq + 1.6), max(2.0, 0.5 * depth_t * sz_sq))
        h_local_c = (0.0, torso_h + 0.55 * head_r, 0.0)
        h_radii = (max(1.8, head_r * sx_sq), max(1.8, head_r * sy_sq), max(1.8, head_r * sz_sq))

    lids = ("limbs_back", "torso_core", "limbs_front")
    zbufs = {lid: np.full((h_c, w_c), -1e9, dtype=np.float64) for lid in lids}
    cbufs = {lid: np.full((h_c, w_c), TRANSPARENT, dtype=np.int16) for lid in lids}
    pbufs = {lid: np.full((h_c, w_c), PART_NONE, dtype=np.int16) for lid in lids}
    sbufs = {lid: np.full((h_c, w_c), SEG_NONE, dtype=np.int16) for lid in lids}
    shbufs = {lid: np.zeros((h_c, w_c), dtype=np.float32) for lid in lids}
    nbufs = {lid: np.zeros((h_c, w_c, 3), dtype=np.float32) for lid in lids}
    for lid in lids:
        nbufs[lid][..., 2] = 1.0

    part_ramps: Dict[int, List[int]] = {part_to_idx["torso"]: list(ramps["torso"])}
    base_dcfg = _resolve_surface_detail_cfg(rig)
    is_seamless = base_dcfg["joint_shading"] == "seamless"

    # Torso + optional head onto torso_core
    torso_world_c = _to_world(*t_local_c)
    head_world_c = _to_world(*h_local_c)
    _rasterize_ellipsoid(
        zbufs["torso_core"], cbufs["torso_core"], pbufs["torso_core"], sbufs["torso_core"],
        center_world=torso_world_c,
        axes_world=torso_axes,
        radii=t_radii,
        w_canvas=w_c, h_canvas=h_c,
        part_idx=part_to_idx["torso"],
        seg_idx=seg_to_idx["seg_torso"],
        ramp=ramps["torso"],
        light_dir=light_dir,
        shbuf=shbufs["torso_core"],
        nbuf=nbufs["torso_core"],
        detail_cfg=_resolve_surface_detail_cfg(rig, "torso"),
        seamless=is_seamless,
    )
    if has_head:
        part_ramps[part_to_idx["head"]] = list(ramps["head"])
        _rasterize_ellipsoid(
            zbufs["torso_core"], cbufs["torso_core"], pbufs["torso_core"], sbufs["torso_core"],
            center_world=head_world_c,
            axes_world=head_axes,
            radii=h_radii,
            w_canvas=w_c, h_canvas=h_c,
            part_idx=part_to_idx["head"],
            seg_idx=seg_to_idx["seg_head"],
            ramp=ramps["head"],
            light_dir=light_dir,
            shbuf=shbufs["torso_core"],
            nbuf=nbufs["torso_core"],
            detail_cfg=_resolve_surface_detail_cfg(rig, "head"),
            seamless=is_seamless,
        )

    # Limb radii per archetype
    if arch == "heavy_boss":
        r_up, r_mid, r_tip = max(2.2, 3.1 * scale), max(2.0, 2.7 * scale), max(1.7, 2.3 * scale)
    elif arch == "quadruped":
        r_up, r_mid, r_tip = max(1.7, 2.1 * scale), max(1.5, 1.8 * scale), max(1.3, 1.5 * scale)
    elif arch == "slime_blob":
        r_up, r_mid, r_tip = max(1.9, 2.5 * scale), max(1.7, 2.1 * scale), max(1.5, 1.8 * scale)
    else:
        r_up, r_mid, r_tip = max(1.7, 2.2 * scale), max(1.5, 1.9 * scale), max(1.4, 1.6 * scale)

    limb_layers: Dict[str, str] = {}
    limb_sids: Dict[str, str] = {}
    limb_tips_canvas: Dict[str, Tuple[int, int]] = {}
    chain_joints: Dict[str, Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]] = {}
    cx_c = (w_c - 1) * 0.5
    by_c = h_c - 1.0

    for cname, ch in chains.items():
        ox_raw, oy_raw = float(ch["origin"][0]), float(ch["origin"][1])
        # Keep socket slightly inside torso core so joint contact is preserved across extreme yaw/lean
        lx_sock = ox_raw * 0.80
        ly_sock = (oy_raw - root_h) * 0.85
        lz_sock = 0.0
        if arch == "quadruped":
            lz_sock = -0.35 if cname.endswith("_l") else (0.35 if cname.endswith("_r") else 0.0)
        ox_w, oy_w, oz_w = _to_world(lx_sock, ly_sock, lz_sock)

        tx_raw, ty_raw = float(pose["ik_targets"][cname][0]), float(pose["ik_targets"][cname][1])
        tx_w = tx_raw + ro_x
        min_ty_w = 1.5 * scale
        if ground_y is not None:
            # Keep IK foot/limb tips above the fixed floor so knees absorb down-poses without whole-body snap
            min_ty_w = max(min_ty_w, (by_c - float(ground_y)) + r_tip)
        ty_w = max(min_ty_w, ty_raw + ro_y)
        tz_w = (tx_raw * math.sin(yaw_rad) + lz_sock * math.cos(yaw_rad)) + d_off
        if abs(d_off) > 1e-6 and ((ox_raw >= 0 and d_off > 0) or (ox_raw < 0 and d_off < 0)):
            tz_w += d_off * 0.5

        ik_res = solve_two_bone_2d(
            (ox_w, oy_w),
            (tx_w, ty_w),
            float(ch["l1"]),
            float(ch["l2"]),
            bend_sign=int(ch.get("bend_sign", 1)),
            target_space="root",
        )
        ex_w, ey_w = float(ik_res["elbow_xy"][0]), float(ik_res["elbow_xy"][1])
        sx_t, sy_t = float(ik_res["solved_target"][0]), float(ik_res["solved_target"][1])
        ez_w = 0.5 * (oz_w + tz_w)

        z_mean = (oz_w + ez_w + tz_w) / 3.0
        is_fg = z_mean >= 0.0
        lid = "limbs_front" if is_fg else "limbs_back"
        sid = f"seg_{cname}_{'fg' if is_fg else 'bg'}"
        limb_layers[cname] = lid
        limb_sids[cname] = sid
        chain_joints[cname] = ((ox_w, oy_w, oz_w), (ex_w, ey_w, ez_w), (sx_t, sy_t, tz_w))
        limb_tips_canvas[cname] = (
            max(1, min(w_c - 2, int(round(cx_c + sx_t)))),
            max(1, min(h_c - 2, int(round(by_c - sy_t)))),
        )

        limb_ramp = ramps["limb_fg"] if is_fg else ramps["limb_bg"]
        bias = 0.05 if is_fg else -0.15
        part_ramps[part_to_idx[cname]] = list(limb_ramp)
        limb_dcfg = _resolve_surface_detail_cfg(rig, cname)
        if is_seamless:
            _rasterize_limb_chain_seamless(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=(ox_w, oy_w, oz_w),
                p_b=(ex_w, ey_w, ez_w),
                p_c=(sx_t, sy_t, tz_w),
                r_a=r_up, r_b=r_mid, r_c=r_tip,
                w_canvas=w_c, h_canvas=h_c,
                part_idx=part_to_idx[cname],
                seg_idx=seg_to_idx[sid],
                ramp=limb_ramp,
                light_dir=light_dir,
                shade_bias=bias,
                shbuf=shbufs[lid],
                nbuf=nbufs[lid],
                detail_cfg=limb_dcfg,
            )
        else:
            _rasterize_capsule(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=(ox_w, oy_w, oz_w),
                p_b=(ex_w, ey_w, ez_w),
                r_a=r_up, r_b=r_mid,
                w_canvas=w_c, h_canvas=h_c,
                part_idx=part_to_idx[cname],
                seg_idx=seg_to_idx[sid],
                ramp=limb_ramp,
                light_dir=light_dir,
                shade_bias=bias,
                shbuf=shbufs[lid],
                nbuf=nbufs[lid],
                detail_cfg=limb_dcfg,
            )
            _rasterize_capsule(
                zbufs[lid], cbufs[lid], pbufs[lid], sbufs[lid],
                p_a=(ex_w, ey_w, ez_w),
                p_b=(sx_t, sy_t, tz_w),
                r_a=r_mid, r_b=r_tip,
                w_canvas=w_c, h_canvas=h_c,
                part_idx=part_to_idx[cname],
                seg_idx=seg_to_idx[sid],
                ramp=limb_ramp,
                light_dir=light_dir,
                shade_bias=bias,
                shbuf=shbufs[lid],
                nbuf=nbufs[lid],
                detail_cfg=limb_dcfg,
            )

    _apply_depth_ao_pass(
        lids,
        zbufs,
        cbufs,
        pbufs,
        shbufs,
        part_ramps=part_ramps,
        ao_strength=float(base_dcfg["ao_strength"]),
        scale=scale,
        light_dir=light_dir,
        seamless=is_seamless,
    )

    if is_seamless:
        _blend_torso_fg_limb_seam(
            cbufs,
            pbufs,
            shbufs,
            nbufs,
            chain_joints=chain_joints,
            limb_layers=limb_layers,
            part_to_idx=part_to_idx,
            part_ramps=part_ramps,
            w_c=w_c,
            h_c=h_c,
            r_up=r_up,
        )

    att_anchors = _rasterize_attachments(
        rig,
        zbufs=zbufs,
        cbufs=cbufs,
        pbufs=pbufs,
        sbufs=sbufs,
        shbufs=shbufs,
        nbufs=nbufs,
        part_to_idx=part_to_idx,
        seg_to_idx=seg_to_idx,
        ramps=ramps,
        limb_layers=limb_layers,
        limb_sids=limb_sids,
        chain_joints=chain_joints,
        torso_world_c=torso_world_c,
        head_world_c=head_world_c,
        torso_axes=torso_axes,
        head_axes=head_axes,
        h_local_c=h_local_c,
        torso_h=torso_h,
        head_r=head_r,
        depth_t=depth_t,
        to_world_fn=_to_world,
        light_dir=light_dir,
        w_c=w_c,
        h_c=h_c,
        scale=scale,
        yaw_rad=yaw_rad,
        lean_rad=lean_rad,
        r_tip=r_tip,
        pal_lum=pal_lum,
    )

    for lid in lids:
        _fill_tiny_part_holes(cbufs[lid], pbufs[lid], sbufs[lid])
        _cleanup_1px_orphans(cbufs[lid], pbufs[lid])
        _cleanup_1px_orphans(cbufs[lid], pbufs[lid])

    # Composite-level 1px orphan cleanup: remove isolated 1px specks exposed at layer overlap seams
    comp_c_chk = np.full((h_c, w_c), TRANSPARENT, dtype=np.int16)
    comp_lid_idx = np.full((h_c, w_c), -1, dtype=np.int16)
    desc_lids = ("limbs_front", "torso_core", "limbs_back")
    for l_ord, lid in enumerate(desc_lids):
        tk = (comp_c_chk < 0) & (cbufs[lid] >= 0)
        comp_c_chk[tk] = cbufs[lid][tk]
        comp_lid_idx[tk] = l_ord
    op_c_chk = comp_c_chk >= 0
    if op_c_chk.any():
        pad_cc = np.pad(comp_c_chk, 1, constant_values=-999)
        same_cc = np.zeros_like(op_c_chk)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                same_cc |= pad_cc[1 + dy : 1 + dy + h_c, 1 + dx : 1 + dx + w_c] == comp_c_chk
        orph_cc = op_c_chk & (~same_cc)
        if orph_cc.any():
            oys, oxs = np.nonzero(orph_cc)
            for py, px in zip(oys.tolist(), oxs.tolist()):
                l_ord = int(comp_lid_idx[py, px])
                if l_ord < 0:
                    continue
                lid_own = desc_lids[l_ord]
                pid_own = int(pbufs[lid_own][py, px])
                counts: Dict[int, int] = {}
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dy == 0 and dx == 0:
                            continue
                        nx, ny = px + dx, py + dy
                        if 0 <= nx < w_c and 0 <= ny < h_c and int(pbufs[lid_own][ny, nx]) == pid_own and int(comp_lid_idx[ny, nx]) == l_ord:
                            nv = int(cbufs[lid_own][ny, nx])
                            if nv >= 0:
                                counts[nv] = counts.get(nv, 0) + 1
                if counts:
                    cbufs[lid_own][py, px] = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]

    comp_normal = np.zeros((h_c, w_c, 3), dtype=np.float32)
    comp_normal[..., 2] = 1.0
    comp_filled = np.zeros((h_c, w_c), dtype=bool)
    for lid in ("limbs_front", "torso_core", "limbs_back"):
        take_n = (~comp_filled) & (cbufs[lid] >= 0)
        if take_n.any():
            comp_normal[take_n] = nbufs[lid][take_n]
            comp_filled |= take_n

    def _w2s_pt(wx: float, wy: float, z_layer: str) -> Dict[str, Any]:
        return {
            "x": round(max(0.0, min(float(w_c - 1), cx_c + wx)), 2),
            "y": round(max(0.0, min(float(h_c - 1), by_c - wy)), 2),
            "z_layer": z_layer,
            "visible": True,
        }

    anchors_pts: Dict[str, Dict[str, Any]] = {
        "torso_center": _w2s_pt(torso_world_c[0], torso_world_c[1], "torso_core"),
        "head": _w2s_pt(head_world_c[0], head_world_c[1], "torso_core"),
    }
    for cname, (_ow, _ew, tw) in chain_joints.items():
        anchors_pts[cname] = _w2s_pt(tw[0], tw[1], limb_layers[cname])

    if "foot_l" not in anchors_pts:
        for cand in ("hind_l", "fore_l", "pseudopod_l"):
            if cand in anchors_pts:
                anchors_pts["foot_l"] = dict(anchors_pts[cand])
                break
        if "foot_l" not in anchors_pts and chain_joints:
            first_c = next(iter(chain_joints))
            anchors_pts["foot_l"] = dict(anchors_pts[first_c])
    if "foot_r" not in anchors_pts:
        for cand in ("fore_r", "hind_r", "pseudopod_r"):
            if cand in anchors_pts:
                anchors_pts["foot_r"] = dict(anchors_pts[cand])
                break
        if "foot_r" not in anchors_pts and chain_joints:
            last_c = list(chain_joints.keys())[-1]
            anchors_pts["foot_r"] = dict(anchors_pts[last_c])

    for aname, apt in att_anchors.items():
        anchors_pts[aname] = dict(apt)

    if "weapon_tip" not in anchors_pts and arch in ("humanoid", "heavy_boss"):
        drv = _primary_driver_limb(rig)
        if drv in anchors_pts:
            anchors_pts["weapon_tip"] = dict(anchors_pts[drv])

    if ground_y is not None:
        dy_clamp = clamp_grid_to_ground_y(
            cbufs,
            pbufs,
            sbufs,
            int(ground_y),
            non_vfx_layers=lids,
            layer_normals=nbufs,
            composite_normal=comp_normal,
        )
        if dy_clamp != 0:
            limb_tips_canvas = {
                cname: (tx, max(1, min(h_c - 2, ty + dy_clamp)))
                for cname, (tx, ty) in limb_tips_canvas.items()
            }
            for apt in anchors_pts.values():
                apt["y"] = round(max(0.0, min(float(h_c - 1), float(apt["y"]) + dy_clamp)), 2)

    comp_op = (cbufs["limbs_back"] >= 0) | (cbufs["torso_core"] >= 0) | (cbufs["limbs_front"] >= 0)
    if comp_op.any():
        ys_bb, xs_bb = np.nonzero(comp_op)
        x0_bb, x1_bb = int(xs_bb.min()), int(xs_bb.max())
        y0_bb, y1_bb = int(ys_bb.min()), int(ys_bb.max())
        frame_bbox = [x0_bb, y0_bb, x1_bb - x0_bb + 1, y1_bb - y0_bb + 1]
    else:
        frame_bbox = [0, 0, 0, 0]

    return {
        "layer_colors": cbufs,
        "layer_parts": pbufs,
        "layer_segs": sbufs,
        "layer_normals": nbufs,
        "composite_normal": comp_normal,
        "limb_layers": limb_layers,
        "limb_tips": limb_tips_canvas,
        "anchors_points": anchors_pts,
        "bbox": frame_bbox,
    }


def _resolve_action_class(action: str) -> str:
    low = action.lower().strip()
    if low in ACTION_CLASSES:
        return low
    if "attack" in low or "slash" in low or "strike" in low:
        return "slash"
    if "walk" in low:
        return "walk"
    if "run" in low:
        return "run"
    if "idle" in low:
        return "idle"
    if "jump" in low:
        return "jump"
    if "death" in low:
        return "death"
    return "custom"


def _frame_durations_with_ease(num_frames: int, action: str, poses: Sequence[Dict[str, Any]]) -> List[int]:
    """Vary frame timing so extremes & hit-stop hold longer (~2x smear ratio on attacks)."""
    low_a = action.lower()
    if low_a in ("attack", "slash", "claw_swipe", "strike"):
        strike_k = _pick_strike_frame_idx(poses)
        hit_hold_k = strike_k + 1 if strike_k + 1 < num_frames - 1 else strike_k
        out_a: List[int] = []
        for k in range(num_frames):
            ph = str(poses[k].get("phase", ""))
            if k == strike_k and strike_k != hit_hold_k:
                out_a.append(55)  # Explosive smear snap
            elif k == hit_hold_k:
                out_a.append(140)  # ~2.5x hit-stop impact hold
            elif ph == "anticipation":
                out_a.append(130)  # Readable telegraph hold
            elif k == 0 or k == num_frames - 1:
                out_a.append(110)
            else:
                out_a.append(75)
        if len(set(out_a)) == 1 and num_frames >= 2:
            out_a[0] = 140
        return out_a

    base_ms = 80 if low_a in ("run", "jump") else 100
    hold_ms = 140 if low_a in ("run", "jump") else 160
    out: List[int] = []
    for k in range(num_frames):
        ph = str(poses[k].get("phase", ""))
        if k == 0 or k == num_frames - 1 or ph in ("anticipation", "strike", "apex", "peak", "land", "settle"):
            out.append(hold_ms)
        else:
            out.append(base_ms)
    if len(set(out)) == 1 and num_frames >= 2:
        out[0] = hold_ms + 40
    return out


def _primary_driver_limb(rig: Dict[str, Any]) -> str:
    chains = list(rig["ik_chains"].keys())
    for cand in ("hand_r", "fore_r", "pseudopod_r", "hand_l", "fore_l", "pseudopod_l"):
        if cand in chains:
            return cand
    return chains[0]


def _pick_strike_frame_idx(poses: Sequence[Dict[str, Any]]) -> int:
    for idx in range(1, len(poses) - 1):
        if poses[idx].get("phase") == "strike":
            return idx
    best_i = max(1, len(poses) // 2)
    best_d = -1e9
    for idx in range(1, len(poses) - 1):
        d = float(poses[idx].get("depth_offset", 0.0)) + abs(float(poses[idx].get("torso_yaw_deg", 0.0))) * 0.1
        if d > best_d:
            best_d = d
            best_i = idx
    return min(max(1, best_i), max(1, len(poses) - 2))


def _standalone_workspace_fallback(entry_file: Path) -> Path:
    try:
        return establish_trusted_workspace_root(entry_file, err_cls=Rig25DError)
    except Rig25DError as exc:
        if exc.code != "untrusted-workspace-root":
            raise
        return Path(os.path.abspath(entry_file)).parent.resolve(strict=True)


def _assert_safe_path_components(p: Path) -> None:
    cur = Path(os.path.abspath(p))
    while True:
        if is_symlink_or_junction(cur):
            raise Rig25DError(f"path-escapes-trusted-root: symlink/junction {cur}", code="path-escapes-trusted-root")
        if cur == cur.parent:
            break
        cur = cur.parent


def _wrap_deg(angle_deg: float) -> float:
    return ((float(angle_deg) + 180.0) % 360.0) - 180.0


def _solve_pose_ik_screen(
    rig: Dict[str, Any],
    pose: Dict[str, Any],
) -> Dict[str, Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]]:
    """Return `(shoulder_scr, elbow_scr, tip_scr)` per IK chain in screen coords (`+x` right, `+y` down)."""
    w_c, h_c = int(rig["canvas_size"][0]), int(rig["canvas_size"][1])
    scale = min(w_c, h_c) / 64.0
    arch = str(rig["archetype"])
    props = rig["proportions"]
    chains = rig["ik_chains"]

    ro_x, ro_y = float(pose["root_offset"][0]), float(pose["root_offset"][1])
    sx_sq, sy_sq = float(pose["squash"][0]), float(pose["squash"][1])
    sz_sq = 1.0 / max(0.35, min(2.5, sx_sq * sy_sq))
    yaw_rad = math.radians(float(pose["torso_yaw_deg"]))
    lean_rad = math.radians(float(pose["torso_lean_deg"]))
    d_off = float(pose.get("depth_offset", 0.0))
    root_h = float(props["root_height_px"])

    def _to_world(lx: float, ly: float, lz: float) -> Tuple[float, float, float]:
        rx, ry, rz = _rot_yaw_lean(lx * sx_sq, ly * sy_sq, lz * sz_sq, yaw_rad, lean_rad)
        return (rx + ro_x, ry + root_h + ro_y, rz + d_off)

    out: Dict[str, Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]] = {}
    for cname, ch in chains.items():
        ox_raw, oy_raw = float(ch["origin"][0]), float(ch["origin"][1])
        lx_sock = ox_raw * 0.80
        ly_sock = (oy_raw - root_h) * 0.85
        lz_sock = (-0.35 if cname.endswith("_l") else (0.35 if cname.endswith("_r") else 0.0)) if arch == "quadruped" else 0.0
        ox_w, oy_w, _oz_w = _to_world(lx_sock, ly_sock, lz_sock)
        tx_raw, ty_raw = float(pose["ik_targets"][cname][0]), float(pose["ik_targets"][cname][1])
        tx_w = tx_raw + ro_x
        ty_w = max(1.5 * scale, ty_raw + ro_y)
        ik_res = solve_two_bone_2d(
            (ox_w, oy_w),
            (tx_w, ty_w),
            float(ch["l1"]),
            float(ch["l2"]),
            bend_sign=int(ch.get("bend_sign", 1)),
            target_space="root",
        )
        ex_w, ey_w = float(ik_res["elbow_xy"][0]), float(ik_res["elbow_xy"][1])
        sx_t, sy_t = float(ik_res["solved_target"][0]), float(ik_res["solved_target"][1])
        out[cname] = ((ox_w, -oy_w), (ex_w, -ey_w), (sx_t, -sy_t))
    return out


def _draft_skin_master_animation(
    rig: Dict[str, Any],
    *,
    rp: Path,
    action: str,
    out_p: Path,
    num_frames: int,
    norm_conv: str,
    normal_maps: bool,
    skin_master: str | Path,
    skin_anatomy: Optional[str | Path],
    skin_layers: Optional[str | Path],
    part_map: Optional[Dict[str, Any] | str | Path],
) -> Dict[str, Any]:
    """Drive a hand-crafted 2D master (M1 or M2) from a rig25d IK motion curve with `base: 'f0'` + rotsprite."""
    w_root = _standalone_workspace_fallback(rp)

    sm_p = Path(skin_master)
    _assert_safe_path_components(sm_p)
    verify_entry_contained(sm_p, w_root, err_cls=Rig25DError)
    if not sm_p.exists():
        raise FileNotFoundError(f"skin_master file not found: {sm_p}")
    if not sm_p.is_file():
        raise Rig25DError(f"skin_master is not a file: {sm_p}", code="invalid-relative-path")

    sa_p = Path(skin_anatomy) if skin_anatomy is not None else (sm_p.parent / "anatomy.json")
    _assert_safe_path_components(sa_p)
    verify_entry_contained(sa_p, w_root, err_cls=Rig25DError)
    if not sa_p.exists() or not sa_p.is_file():
        raise Rig25DError(f"skin_anatomy file not found: {sa_p}", code="missing-reference-file")

    sl_p: Optional[Path]
    if skin_layers is not None:
        sl_p = Path(skin_layers)
        _assert_safe_path_components(sl_p)
        verify_entry_contained(sl_p, w_root, err_cls=Rig25DError)
        if not sl_p.exists() or not sl_p.is_file():
            raise Rig25DError(f"skin_layers file not found: {sl_p}", code="missing-reference-file")
    else:
        cand_layers = sm_p.parent / "layers.json"
        if cand_layers.exists():
            _assert_safe_path_components(cand_layers)
            verify_entry_contained(cand_layers, w_root, err_cls=Rig25DError)
            sl_p = cand_layers
        else:
            sl_p = None

    raw_pm: Optional[Dict[str, Any]] = None
    if part_map is not None:
        if isinstance(part_map, dict):
            raw_pm = dict(part_map)
        elif isinstance(part_map, (str, Path)):
            pm_s = str(part_map).strip()
            if isinstance(part_map, str) and pm_s.startswith("{"):
                try:
                    loaded_pm = json.loads(pm_s)
                except json.JSONDecodeError as exc:
                    raise Rig25DError(f"invalid inline part_map JSON: {exc}", code="invalid-spec-field") from exc
                if not isinstance(loaded_pm, dict):
                    raise Rig25DError("part_map must be a JSON object", code="invalid-spec-field")
                raw_pm = loaded_pm
            else:
                pm_p = Path(part_map)
                _assert_safe_path_components(pm_p)
                verify_entry_contained(pm_p, w_root, err_cls=Rig25DError)
                if not pm_p.exists() or not pm_p.is_file():
                    raise Rig25DError(f"part_map file not found: {pm_p}", code="missing-reference-file")
                try:
                    loaded_pm = json.loads(pm_p.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    raise Rig25DError(f"{pm_p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
                if not isinstance(loaded_pm, dict):
                    raise Rig25DError(f"{pm_p}: part_map must be a JSON object", code="invalid-spec-field")
                raw_pm = loaded_pm
        else:
            raise Rig25DError("part_map must be a dict or path to JSON object", code="invalid-spec-field")

    anat = load_anatomy(str(sa_p), workspace_root=w_root)
    lspec = load_layers(str(sl_p), workspace_root=w_root) if sl_p is not None else None

    # Validate & resolve part_map against rig IK chains and master anatomy parts
    chains = rig["ik_chains"]
    resolved_pm: Dict[str, Any] = {}
    if raw_pm is None:
        for cname in chains:
            if cname in anat.parts:
                resolved_pm[cname] = cname
            elif f"{cname}_upper" in anat.parts and f"{cname}_lower" in anat.parts:
                resolved_pm[cname] = [f"{cname}_upper", f"{cname}_lower"]
    else:
        for cname, val in raw_pm.items():
            if cname not in chains:
                raise Rig25DError(
                    f"part_map key {cname!r} is not an IK chain in rig ({sorted(chains)})",
                    code="unknown-reference-id",
                )
            if isinstance(val, str):
                if val not in anat.parts:
                    raise Rig25DError(
                        f"part_map[{cname!r}] references unknown anatomy part {val!r}",
                        code="unknown-reference-id",
                    )
                resolved_pm[cname] = val
            elif isinstance(val, (list, tuple)) and len(val) == 2 and all(isinstance(x, str) for x in val):
                u_p, l_p = val[0], val[1]
                if u_p not in anat.parts or l_p not in anat.parts:
                    raise Rig25DError(
                        f"part_map[{cname!r}] references unknown anatomy part in {list(val)!r}",
                        code="unknown-reference-id",
                    )
                resolved_pm[cname] = [u_p, l_p]
            else:
                raise Rig25DError(
                    f"part_map[{cname!r}] must be a part name string or [upper, lower] pair, got {val!r}",
                    code="invalid-spec-field",
                )

    out_p.mkdir(parents=True, exist_ok=True)

    # Copy master.pgrid, master.parts, anatomy.json, and optional layers.json / segments / underpaint verbatim
    src_master_g = load_grid(str(sm_p))
    w_c, h_c = src_master_g.width, src_master_g.height
    if (w_c, h_c) != (anat.width, anat.height):
        raise Rig25DError(
            f"skin_master size {(w_c, h_c)} does not match anatomy size {(anat.width, anat.height)}",
            code="canvas-mismatch",
        )
    pal_rgb = list(src_master_g.palette)
    pal_hex = [to_hex(rgb) for rgb in pal_rgb]

    shutil.copyfile(sm_p, out_p / "master.pgrid")
    src_anat_raw = json.loads(sa_p.read_text(encoding="utf-8"))
    src_parts_p = (sa_p.parent / src_anat_raw["parts_grid"]).resolve()
    verify_entry_contained(src_parts_p, w_root, err_cls=Rig25DError)
    shutil.copyfile(src_parts_p, out_p / "master.parts")

    out_anat_raw = copy.deepcopy(src_anat_raw)
    out_anat_raw["master"] = "master.pgrid"
    out_anat_raw["parts_grid"] = "master.parts"
    anat_p = out_p / "anatomy.json"
    anat_p.write_text(json.dumps(out_anat_raw, indent=2) + "\n", encoding="utf-8")

    layers_p: Optional[Path] = None
    if sl_p is not None and lspec is not None:
        src_layers_raw = json.loads(sl_p.read_text(encoding="utf-8"))
        src_segs_p = (sl_p.parent / src_layers_raw["segments_grid"]).resolve()
        verify_entry_contained(src_segs_p, w_root, err_cls=Rig25DError)
        shutil.copyfile(src_segs_p, out_p / "master.segments")

        out_layers_raw = copy.deepcopy(src_layers_raw)
        out_layers_raw["anatomy"] = "anatomy.json"
        out_layers_raw["segments_grid"] = "master.segments"
        if out_layers_raw.get("underpaint_contracts"):
            up_out = out_p / "underpaint"
            up_out.mkdir(parents=True, exist_ok=True)
            for uc in out_layers_raw["underpaint_contracts"]:
                for fk in ("underpaint_grid", "underpaint_segments", "expected_coverage_mask"):
                    rel_val = uc.get(fk)
                    if isinstance(rel_val, str) and rel_val:
                        src_f = (sl_p.parent / rel_val).resolve()
                        verify_entry_contained(src_f, w_root, err_cls=Rig25DError)
                        dst_rel = f"underpaint/{src_f.name}"
                        shutil.copyfile(src_f, out_p / dst_rel)
                        uc[fk] = dst_rel
        layers_p = out_p / "layers.json"
        layers_p.write_text(json.dumps(out_layers_raw, indent=2) + "\n", encoding="utf-8")

    # Reload copied anatomy/layers so pivot/bbox checks run on exact output files
    out_anat = load_anatomy(str(anat_p), workspace_root=w_root)
    out_lspec = load_layers(str(layers_p), workspace_root=w_root) if layers_p is not None else None

    # Compute Frame-0 part masks & joint pivots (initialize M2/M1 f0 state once for mask + floor clamp checks)
    f0_m2 = init_m2_frame0(out_lspec) if out_lspec is not None else None
    f0_m1 = init_m1_frame0(out_anat) if out_lspec is None else None

    def _part_mask_f0(pid: str) -> np.ndarray:
        pidx = out_anat.part_to_idx[pid]
        if out_lspec is not None and f0_m2 is not None:
            m = np.zeros((h_c, w_c), dtype=bool)
            for ld in out_lspec.layers:
                m |= f0_m2.layer_parts[ld.id] == pidx
            return m
        return out_anat.parts_grid == pidx

    part_masks_f0: Dict[str, np.ndarray] = {pid: _part_mask_f0(pid) for pid in out_anat.parts}
    all_occ_f0 = np.zeros((h_c, w_c), dtype=bool)
    for m_p in part_masks_f0.values():
        all_occ_f0 |= m_p

    if rig.get("ground_y") is not None:
        ground_y = int(rig["ground_y"])
        if ground_y < 0 or ground_y >= h_c:
            raise Rig25DError(
                f"invalid-spec-field: rig.ground_y={ground_y} out of bounds for skin_master height {h_c}",
                code="invalid-spec-field",
            )
    else:
        non_vfx_f0 = np.zeros((h_c, w_c), dtype=bool)
        for pid, pd in out_anat.parts.items():
            if not pd.ephemeral_vfx:
                non_vfx_f0 |= part_masks_f0[pid]
        ys_f0 = np.nonzero(non_vfx_f0.any(axis=1))[0]
        ground_y = int(ys_f0.max()) if len(ys_f0) else (h_c - 1)

    eph_part_idxs = [pd.index for pd in out_anat.parts.values() if pd.ephemeral_vfx]
    eph_seg_idxs = (
        [
            sd.index
            for sd in out_lspec.segments.values()
            if sd.ephemeral_vfx or out_anat.parts[sd.part].ephemeral_vfx
        ]
        if out_lspec is not None
        else []
    )

    def _eval_skin_patch(patch_text: str, fid_cur: str) -> Tuple[Optional[Any], Optional[int]]:
        if out_lspec is not None and f0_m2 is not None:
            res = apply_m2_patch(f0_m2, patch_text, out_lspec, fid_cur, f0_state=f0_m2)
            non_vfx_m = np.zeros((h_c, w_c), dtype=bool)
            for ld in out_lspec.vis_layers_desc:
                c_l = res.state.layer_colors[ld.id]
                v = c_l >= 0
                if not v.any():
                    continue
                if not is_detail_overlay_layer(ld.id):
                    if eph_seg_idxs:
                        v &= ~np.isin(res.state.layer_segments[ld.id], eph_seg_idxs)
                    if eph_part_idxs:
                        v &= ~np.isin(res.state.layer_parts[ld.id], eph_part_idxs)
                non_vfx_m |= v
        elif f0_m1 is not None:
            res = apply_m1_patch(f0_m1, patch_text, out_anat, {"f0": f0_m1, "master": f0_m1}, fid_cur)
            non_vfx_m = res.state.grid.data >= 0
            if eph_part_idxs:
                non_vfx_m &= ~np.isin(res.state.part_grid, eph_part_idxs)
        else:
            return None, None
        ys_post = np.nonzero(non_vfx_m.any(axis=1))[0]
        return res.state, (int(ys_post.max()) if len(ys_post) else None)

    def _subtree_mask_f0(pid: str) -> np.ndarray:
        m = part_masks_f0[pid].copy()
        for ch in out_anat.children_by_part.get(pid, ()):
            m |= _subtree_mask_f0(ch)
        return m

    def _clamp_delta(mask: np.ndarray, dx: int, dy: int) -> Tuple[int, int]:
        if not mask.any():
            return 0, 0
        ys, xs = np.nonzero(mask)
        min_x, max_x = int(xs.min()), int(xs.max())
        min_y, max_y = int(ys.min()), int(ys.max())
        cdx = max(-min_x, min((w_c - 1) - max_x, int(dx)))
        cdy = max(-min_y, min((h_c - 1) - max_y, int(dy)))
        return cdx, cdy

    piv0: Dict[str, Tuple[float, float]] = {}
    for pid in out_anat.parts:
        j_c = out_anat.joint_by_child.get(pid)
        if j_c is not None:
            piv0[pid] = resolve_joint_pivot(out_anat, j_c.id)
        elif part_masks_f0[pid].any():
            ys, xs = np.nonzero(part_masks_f0[pid])
            piv0[pid] = (float(xs.mean()), float(ys.mean()))
        else:
            piv0[pid] = (w_c * 0.5, h_c * 0.5)

    root_part = "torso" if "torso" in out_anat.parts else next(
        (pid for pid, pdef in out_anat.parts.items() if pdef.parent is None),
        next(iter(out_anat.parts)),
    )
    root_sub_mask = _subtree_mask_f0(root_part)

    arch = str(rig["archetype"])
    is_loop = action in CYCLIC_ACTIONS
    keyframes = rig["actions"][action]
    poses = sample_action_poses(rig, action, num_frames, loop=is_loop, easing="smoothstep")
    ik_by_frame = [_solve_pose_ik_screen(rig, pose) for pose in poses]
    durations = _frame_durations_with_ease(num_frames, action, poses)
    key_ts = {round(float(kf["t"]), 6) for kf in keyframes}

    sx_scale = float(w_c) / float(rig["canvas_size"][0])
    sy_scale = float(h_c) / float(rig["canvas_size"][1])
    ro0_x, ro0_y = float(poses[0]["root_offset"][0]), float(poses[0]["root_offset"][1])

    is_attack = action.lower() in ("attack", "slash", "claw_swipe", "strike")
    strike_k = _pick_strike_frame_idx(poses) if is_attack else -1

    frame_entries: List[Dict[str, Any]] = [
        {
            "id": "f0",
            "base": "master",
            "duration_ms": durations[0],
            "kind": "key",
            "events": [],
        }
    ]
    patch_paths: List[Path] = []

    def _build_skin_frame_lines(k_idx: int, fid_cur: str, cur_root_dx: int, cur_root_dy: int) -> List[str]:
        out_lines: List[str] = [f"# skin-master {arch}.{action} frame {fid_cur} (base=f0, t={poses[k_idx]['t']:.3f})"]
        if cur_root_dx != 0 or cur_root_dy != 0:
            root_flag = "--with-children" if out_anat.children_by_part.get(root_part) else "--self-only"
            out_lines.append(f"move_part {root_part} by {cur_root_dx},{cur_root_dy} {root_flag} --over")

        for cname, target_spec in resolved_pm.items():
            s0, e0, t0 = ik_by_frame[0][cname]
            sk, ek, tk = ik_by_frame[k_idx][cname]
            if isinstance(target_spec, str):
                pid = target_spec
                ang0 = math.degrees(math.atan2(t0[1] - s0[1], t0[0] - s0[0]))
                angk = math.degrees(math.atan2(tk[1] - sk[1], tk[0] - sk[0]))
                delta = _wrap_deg(angk - ang0)
                if abs(delta) >= 0.25:
                    px, py = piv0[pid][0] + cur_root_dx, piv0[pid][1] + cur_root_dy
                    pflag = "--with-children" if out_anat.children_by_part.get(pid) else "--self-only"
                    out_lines.append(
                        f"rotate_part {pid} by {delta:.2f} around {px:.2f},{py:.2f} method rotsprite {pflag} --over"
                    )
            else:
                u_part, l_part = target_spec[0], target_spec[1]
                ang_u0 = math.degrees(math.atan2(e0[1] - s0[1], e0[0] - s0[0]))
                ang_uk = math.degrees(math.atan2(ek[1] - sk[1], ek[0] - sk[0]))
                delta_u = _wrap_deg(ang_uk - ang_u0)

                ang_l0 = math.degrees(math.atan2(t0[1] - e0[1], t0[0] - e0[0]))
                ang_lk = math.degrees(math.atan2(tk[1] - ek[1], tk[0] - ek[0]))
                delta_l_world = _wrap_deg(ang_lk - ang_l0)

                sh_x, sh_y = piv0[u_part][0] + cur_root_dx, piv0[u_part][1] + cur_root_dy
                el_x0, el_y0 = piv0[l_part][0] + cur_root_dx, piv0[l_part][1] + cur_root_dy
                other_children = [c for c in out_anat.children_by_part.get(u_part, ()) if c != l_part]
                low_flag = "--with-children" if out_anat.children_by_part.get(l_part) else "--self-only"

                if not other_children:
                    if abs(delta_u) >= 0.25:
                        out_lines.append(
                            f"rotate_part {u_part} by {delta_u:.2f} around {sh_x:.2f},{sh_y:.2f} method rotsprite --self-only --over"
                        )
                    el_rx, el_ry = rotate_point(el_x0, el_y0, delta_u, (sh_x, sh_y))
                    raw_edx = int(round(el_rx - el_x0))
                    raw_edy = int(round(el_ry - el_y0))
                    # Shift lower mask by root delta first to compute valid clamp
                    low_sub_m = _subtree_mask_f0(l_part)
                    if low_sub_m.any():
                        lys, lxs = np.nonzero(low_sub_m)
                        cur_min_x = int(lxs.min()) + cur_root_dx
                        cur_max_x = int(lxs.max()) + cur_root_dx
                        cur_min_y = int(lys.min()) + cur_root_dy
                        cur_max_y = int(lys.max()) + cur_root_dy
                        edx = max(-cur_min_x, min((w_c - 1) - cur_max_x, raw_edx))
                        edy = max(-cur_min_y, min((h_c - 1) - cur_max_y, raw_edy))
                    else:
                        edx, edy = 0, 0
                    if edx != 0 or edy != 0:
                        out_lines.append(f"move_part {l_part} by {edx},{edy} {low_flag} --over")
                    if abs(delta_l_world) >= 0.25:
                        out_lines.append(
                            f"rotate_part {l_part} by {delta_l_world:.2f} around {el_x0 + edx:.2f},{el_y0 + edy:.2f} method rotsprite {low_flag} --over"
                        )
                else:
                    if abs(delta_u) >= 0.25:
                        out_lines.append(
                            f"rotate_part {u_part} by {delta_u:.2f} around {sh_x:.2f},{sh_y:.2f} method rotsprite --with-children --over"
                        )
                    el_rx, el_ry = rotate_point(el_x0, el_y0, delta_u, (sh_x, sh_y))
                    delta_elbow = _wrap_deg(delta_l_world - delta_u)
                    if abs(delta_elbow) >= 0.25:
                        out_lines.append(
                            f"rotate_part {l_part} by {delta_elbow:.2f} around {el_rx:.2f},{el_ry:.2f} method rotsprite {low_flag} --over"
                        )
        return out_lines

    f0_state = f0_m2 if out_lspec is not None else f0_m1
    skin_frames: List[Any] = [
        SimpleNamespace(
            spec=SimpleNamespace(id="f0"),
            grid=f0_state.grid if f0_state is not None else src_master_g,
            m1_state=f0_m1 if out_lspec is None else None,
            m2_state=f0_m2 if out_lspec is not None else None,
            lineage=None,
        )
    ]

    for k in range(1, num_frames):
        fid = f"f{k}"
        raw_dx = int(round((float(poses[k]["root_offset"][0]) - ro0_x) * sx_scale))
        raw_dy = int(round(-(float(poses[k]["root_offset"][1]) - ro0_y) * sy_scale))
        root_dx, root_dy = _clamp_delta(root_sub_mask, raw_dx, raw_dy)

        lines = _build_skin_frame_lines(k, fid, root_dx, root_dy)
        final_state: Optional[Any] = None
        needs_eval = True
        for _clamp_iter in range(3):
            patch_txt = "\n".join(lines).rstrip() + "\n"
            final_state, post_max_y = _eval_skin_patch(patch_txt, fid)
            needs_eval = False
            if post_max_y is None or post_max_y <= ground_y:
                break
            excess = post_max_y - ground_y
            _, next_root_dy = _clamp_delta(root_sub_mask, root_dx, root_dy - excess)
            if next_root_dy == root_dy:
                break
            root_dy = next_root_dy
            lines = _build_skin_frame_lines(k, fid, root_dx, root_dy)
            needs_eval = True

        final_patch_txt = "\n".join(lines).rstrip() + "\n"
        if needs_eval or final_state is None:
            final_state, _ = _eval_skin_patch(final_patch_txt, fid)

        patch_name = f"{fid}.patch"
        patch_p = out_p / patch_name
        patch_p.write_text(final_patch_txt, encoding="utf-8")
        patch_paths.append(patch_p)

        skin_frames.append(
            SimpleNamespace(
                spec=SimpleNamespace(id=fid),
                grid=final_state.grid if final_state is not None else src_master_g,
                m1_state=final_state if out_lspec is None else None,
                m2_state=final_state if out_lspec is not None else None,
                lineage=None,
            )
        )

        is_key = k == num_frames - 1 or any(abs(float(poses[k]["t"]) - kt) <= 0.04 for kt in key_ts)
        f_evs = ["hit"] if (is_attack and k == strike_k) else []
        frame_entries.append({
            "id": fid,
            "base": "f0",
            "patch": patch_name,
            "duration_ms": durations[k],
            "kind": "key" if is_key else "inbetween",
            "events": f_evs,
        })

    skin_spec_proxy = SimpleNamespace(anatomy_spec=out_anat, layers_spec=out_lspec)
    anchors_doc = extract_anchors_from_frames(
        skin_spec_proxy,
        skin_frames,
        ground_y=ground_y,
        source_backend="python_25d",
    )
    anchors_p = save_anchors(out_p / "anchors.json", anchors_doc)

    spec_name = f"{arch}_{action}"
    need_root_motion = action in ("attack", "run", "jump", "death")
    anchor_mode = "none" if action in ("jump", "death") else "bottom"
    spec_obj: Dict[str, Any] = {
        "name": spec_name,
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "choreography": "choreography.json",
        "motion_plan": "motion_plan.json",
        "anchors": "anchors.json",
        "loop": is_loop,
        "direction": "forward",
        "anchor": anchor_mode,
        "ground_policy": "fixed_floor",
        "ground_y": ground_y,
        "root_motion": need_root_motion,
        "ppu": 16,
        "pivot": "bottom",
        "style": "smooth",
        "frames": frame_entries,
    }
    if layers_p is not None:
        spec_obj["layers"] = "layers.json"
    if action in ("walk", "run", "attack"):
        spec_obj["checks"] = {"centroid_tolerance": 4.0}
    if normal_maps:
        spec_obj["normal_maps"] = True
        spec_obj["normal_y_convention"] = norm_conv
    spec_p = out_p / "spec.json"
    spec_p.write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")

    # visual_plan.json covering every part in master anatomy
    all_used_chars = [
        CHARSET[int(v)]
        for v in sorted(set(np.unique(src_master_g.data[src_master_g.data >= 0]).tolist()))
    ] or [CHARSET[0]]
    non_vfx_parts = [pid for pid, pd in out_anat.parts.items() if not pd.ephemeral_vfx]
    vfx_parts = [pid for pid, pd in out_anat.parts.items() if pd.ephemeral_vfx]
    materials_vp: Dict[str, Any] = {
        "body": {
            "surface_class": "slime" if arch == "slime_blob" else "leather",
            "palette_chars": all_used_chars,
            "assigned_parts": non_vfx_parts,
        }
    }
    if vfx_parts:
        materials_vp["vfx"] = {
            "surface_class": "vfx",
            "palette_chars": all_used_chars[: min(2, len(all_used_chars))],
            "assigned_parts": vfx_parts,
        }
    s3_skin = rig.get("style_3d") or {}
    is_cel_only_skin = bool(s3_skin.get("cel_only", False)) or (s3_skin.get("surface_detail") is False)
    vp_obj = new_visual_plan(
        subject=f"{arch} {action} (skin-master)",
        canvas=[w_c, h_c],
        palette_source=",".join(pal_hex),
        light_dir="top-left",
        outline_mode="selective",
        plane_mode="layered" if out_lspec is not None else "flat",
        anatomy_mode="rigged",
        form_mode="flat_cel" if is_cel_only_skin else "volumetric_2d",
        motion_mode="animated",
        materials=materials_vp,
        anatomy_ref="anatomy.json",
        layers_ref="layers.json" if out_lspec is not None else None,
    )
    if out_lspec is not None:
        vp_obj["planes"]["depth_order"] = [ld.id for ld in out_lspec.layers]
    vp_obj["motion"]["choreography_ref"] = "choreography.json"
    vp_p = out_p / "visual_plan.json"
    validate_visual_plan(vp_obj, plan_dir=out_p, palette=pal_rgb, anatomy_parts=list(out_anat.parts), workspace_root=w_root)
    vp_p.write_text(json.dumps(vp_obj, indent=2) + "\n", encoding="utf-8")

    # choreography.json
    action_cls = _resolve_action_class(action)
    mapped_parts: List[str] = []
    for val in resolved_pm.values():
        if isinstance(val, str):
            mapped_parts.append(val)
        else:
            mapped_parts.extend(val)
    drv_part = mapped_parts[0] if mapped_parts else root_part
    part_roles: Dict[str, str] = {}
    for pid in non_vfx_parts:
        if pid == drv_part:
            part_roles[pid] = "primary_driver"
        elif pid == root_part:
            part_roles[pid] = "supporting"
        elif pid in mapped_parts:
            part_roles[pid] = "counterbalance"
        else:
            part_roles[pid] = "secondary_lag"
    traj_kind = "arc" if action_cls in ("slash", "claw_swipe", "attack_hero", "attack_enemy", "jump", "death") else (
        "oscillatory" if action_cls in ("idle", "walk", "run") else "minimal"
    )
    mc_obj: Dict[str, Any] = {
        "trajectory_kind": traj_kind,
        "expected_key_iou_max": 0.99 if action_cls == "idle" else 0.96,
        "body_participation_min": 0.0 if action_cls in ("idle", "stoic_cast") else 0.40,
        "grip_contacts": [],
    }
    default_phase = "contact" if is_loop else "neutral"
    beats = []
    for k, fe in enumerate(frame_entries):
        ph = str(poses[k].get("phase", default_phase))
        if ph not in V1_PHASES:
            ph = default_phase
        beats.append({"frame_id": fe["id"], "phase": ph, "intent": f"{action_cls} {ph}"})
    choreo_obj: Dict[str, Any] = {
        "schema": "pixelsmith-choreography/1",
        "spec": "spec.json",
        "anatomy": "anatomy.json",
        "visual_plan": "visual_plan.json",
        "action_class": action_cls,
        "motion_mode": "hybrid_discrete",
        "motion_contract": mc_obj,
        "part_roles": part_roles,
        "beats": beats,
    }
    if layers_p is not None:
        choreo_obj["layers"] = "layers.json"
    validate_choreography(choreo_obj)
    choreo_p = out_p / "choreography.json"
    choreo_p.write_text(json.dumps(choreo_obj, indent=2) + "\n", encoding="utf-8")

    # motion_plan.json
    part_compliance: Dict[str, Any] = {}
    for pid, pd in out_anat.parts.items():
        if pd.ephemeral_vfx:
            vfx_lid = "vfx"
            if out_lspec is not None:
                for sd in out_lspec.segments.values():
                    if sd.part == pid:
                        vfx_lid = sd.layer
                        break
            part_compliance[pid] = {"class": "vfx_emissive", "layer": vfx_lid}
        else:
            part_compliance[pid] = {"class": "elastic_body" if arch == "slime_blob" else "rigid_skeleton"}
    mp_obj = {
        "schema": "pixelsmith-motion-plan/1",
        "execution_profile": "character_cyclic" if is_loop else "character_action",
        "part_compliance": part_compliance,
        "operators": [],
    }
    mp_p = out_p / "motion_plan.json"
    mp_p.write_text(json.dumps(mp_obj, indent=2) + "\n", encoding="utf-8")
    load_motion_plan(mp_p, visual_plan=vp_obj)

    lock_p = write_anatomy_lock(
        str(anat_p),
        workspace_root=w_root,
        layers_path=str(layers_p) if layers_p is not None else None,
    )

    out_rep: Dict[str, Any] = {
        "schema": RIG25D_SCHEMA,
        "backend": "python_25d",
        "skin_mode": True,
        "part_map": resolved_pm,
        "archetype": arch,
        "action": action,
        "frames": num_frames,
        "ground_y": ground_y,
        "out_dir": str(out_p),
        "spec": str(spec_p),
        "anatomy": str(anat_p),
        "anatomy_lock": str(lock_p),
        "visual_plan": str(vp_p),
        "choreography": str(choreo_p),
        "motion_plan": str(mp_p),
        "anchors": str(anchors_p),
        "patches": [str(p) for p in patch_paths],
        "depth_swaps": [],
        "vfx_frames": [],
    }
    if layers_p is not None:
        out_rep["layers"] = str(layers_p)
    return out_rep


def draft_rig25d_animation(
    rig_path: str | Path,
    *,
    action: str,
    out_dir: str | Path,
    frames: Optional[int] = None,
    normal_maps: bool = False,
    normal_y_convention: str = "opengl",
    skin_master: Optional[str | Path] = None,
    skin_anatomy: Optional[str | Path] = None,
    skin_layers: Optional[str | Path] = None,
    part_map: Optional[Dict[str, Any] | str | Path] = None,
    backend: str = "python_25d",
    blender_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Rasterize a `pixelsmith-rig25d/1` action into an editable M2 project, or drive a 2D `--skin-master`."""
    if not isinstance(backend, str) or backend not in ("python_25d", "auto", "blender"):
        raise Rig25DError(
            f"invalid-spec-field: backend must be 'python_25d', 'auto', or 'blender', got {backend!r}",
            code="invalid-spec-field",
        )
    norm_conv = normalize_y_convention(normal_y_convention)
    rp = Path(rig_path)
    _assert_safe_path_components(rp)
    if not rp.exists():
        raise FileNotFoundError(f"rig file not found: {rp}")
    if not rp.is_file():
        raise Rig25DError(f"rig path is not a file: {rp}", code="invalid-relative-path")
    try:
        raw_rig = json.loads(rp.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Rig25DError(f"{rp}: invalid JSON ({exc})", code="invalid-spec-field") from exc

    val_rep = validate_rig25d(raw_rig)
    rig = val_rep["rig"]
    if not isinstance(action, str) or action not in rig["actions"]:
        raise Rig25DError(
            f"unknown action {action!r}; available: {sorted(rig['actions'])}",
            code="unknown-reference-id",
        )
    keyframes = rig["actions"][action]
    if frames is None:
        num_frames = max(12, len(keyframes))
    else:
        if not is_int_strict(frames) or int(frames) < max(2, len(keyframes)):
            raise Rig25DError(
                f"frames must be integer >= max(2, {len(keyframes)})={max(2, len(keyframes))}, got {frames!r}",
                code="invalid-spec-field",
            )
        num_frames = int(frames)

    out_p = Path(out_dir)
    _assert_safe_path_components(out_p)
    if out_p.exists() and not out_p.is_dir():
        raise Rig25DError(f"output path {out_p} exists and is not a directory", code="invalid-relative-path")

    if skin_master is not None:
        if backend == "blender":
            raise Rig25DError(
                "--skin-master uses the pure-Python RotSprite backend; pass --backend python_25d or --backend auto",
                code="invalid-spec-field",
            )
        return _draft_skin_master_animation(
            rig,
            rp=rp,
            action=action,
            out_p=out_p,
            num_frames=num_frames,
            norm_conv=norm_conv,
            normal_maps=normal_maps,
            skin_master=skin_master,
            skin_anatomy=skin_anatomy,
            skin_layers=skin_layers,
            part_map=part_map,
        )

    if backend in ("auto", "blender"):
        from . import blender_bridge as _bb

        use_blender = backend == "blender" or bool(_bb.detect_blender(blender_path)["supported"])
        if use_blender:
            s3_outline = str((rig.get("style_3d") or {}).get("outline", "selective"))
            return _bb.draft_blender_rig(
                rp,
                action=action,
                out_dir=out_p,
                frames=num_frames,
                normal_maps=normal_maps,
                normal_y_convention=norm_conv,
                outline=s3_outline,
                joint_shading=_resolve_joint_shading(rig),
                blender_path=blender_path,
            )

    out_p.mkdir(parents=True, exist_ok=True)

    arch = str(rig["archetype"])
    w_c, h_c = int(rig["canvas_size"][0]), int(rig["canvas_size"][1])
    pal_hex = list(rig["palette"])
    pal_rgb = [parse_hex(hx) for hx in pal_hex]
    s3_eff = rig.get("style_3d") or {}
    ramps = _build_material_ramps(pal_hex, cel_bands=s3_eff.get("cel_bands"))

    limb_names = list(rig["ik_chains"].keys())
    has_head = True
    part_names = ["torso", "head", *limb_names, "vfx"]
    part_to_idx = {name: i for i, name in enumerate(part_names)}

    seg_names = ["seg_torso", "seg_head"]
    for ln in limb_names:
        seg_names.extend([f"seg_{ln}_fg", f"seg_{ln}_bg"])
    seg_names.append("seg_vfx")
    seg_to_idx = {name: i for i, name in enumerate(seg_names)}

    is_loop = action in CYCLIC_ACTIONS
    ground_y = _resolve_procedural_ground_y(rig)
    poses = sample_action_poses(rig, action, num_frames, loop=is_loop, easing="smoothstep")
    pal_lum = srgb_to_lab(np.array(pal_rgb, dtype=np.uint8))[:, 0] if rig.get("attachments") else None
    rendered = [
        _render_pose_m2(
            rig,
            pose,
            part_to_idx=part_to_idx,
            seg_to_idx=seg_to_idx,
            ramps=ramps,
            has_head=has_head,
            ground_y=ground_y,
            pal_lum=pal_lum,
        )
        for pose in poses
    ]

    # Build Frame-0 composite master.pgrid / master.parts / master.segments (descending z: limbs_front -> torso_core -> limbs_back)
    f0_r = rendered[0]
    master_c = np.full((h_c, w_c), TRANSPARENT, dtype=np.int16)
    master_p = np.full((h_c, w_c), PART_NONE, dtype=np.int16)
    master_s = np.full((h_c, w_c), SEG_NONE, dtype=np.int16)
    for lid in ("limbs_front", "torso_core", "limbs_back"):
        lc = f0_r["layer_colors"][lid]
        take = (master_c < 0) & (lc >= 0)
        master_c[take] = lc[take]
        master_p[take] = f0_r["layer_parts"][lid][take]
        master_s[take] = f0_r["layer_segs"][lid][take]

    master_pgrid_p = out_p / "master.pgrid"
    master_parts_p = out_p / "master.parts"
    master_segs_p = out_p / "master.segments"
    Grid(master_c, pal_rgb).save(str(master_pgrid_p))
    save_parts_grid(str(master_parts_p), master_p, part_names)
    save_segments_grid(str(master_segs_p), master_s, seg_names)

    # Mirror pairs for paired left/right limbs
    mirror_pairs: Dict[str, str] = {}
    for ln in limb_names:
        if ln.endswith("_l") and (ln[:-2] + "_r") in part_to_idx:
            rn = ln[:-2] + "_r"
            mirror_pairs[ln] = rn
            mirror_pairs[rn] = ln

    # anatomy.json
    non_vfx_other = {p: [o for o in [*limb_names, "head"] if o != p] for p in [*limb_names, "head"]}
    anat_parts: Dict[str, Any] = {
        "torso": {
            "parent": None,
            "mirror_of": None,
            "is_attachment_unit": False,
            "topology": "single",
            "connectivity": 8,
            "area_tolerance": 0.75,
        },
        "head": {
            "parent": "torso",
            "mirror_of": None,
            "is_attachment_unit": False,
            "topology": "single",
            "connectivity": 8,
            "area_tolerance": 0.75,
            "allowed_contacts": non_vfx_other["head"],
        },
    }
    anat_joints: Dict[str, Any] = {
        "j_head": {"child": "head", "connectivity": 8, "min_contact_edges": 1},
    }
    for ln in limb_names:
        anat_parts[ln] = {
            "parent": "torso",
            "mirror_of": mirror_pairs.get(ln),
            "is_attachment_unit": True,
            "topology": {"mode": "multi", "max_components": 2} if arch == "quadruped" else "single",
            "connectivity": 8,
            "area_tolerance": 0.75,
            "allowed_contacts": non_vfx_other[ln],
        }
        anat_joints[f"j_{ln}"] = {"child": ln, "connectivity": 8, "min_contact_edges": 1}
    anat_parts["vfx"] = {
        "parent": None,
        "mirror_of": None,
        "is_attachment_unit": False,
        "topology": {"mode": "multi", "max_components": 32},
        "connectivity": 8,
        "ephemeral_vfx": True,
    }

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "groups": {"limbs": {"members": limb_names}},
        "parts": anat_parts,
        "joints": anat_joints,
        "overlaps": [],
        "separations": [],
        "occlusions": [],
        "cavities": [],
    }
    anat_p = out_p / "anatomy.json"
    anat_p.write_text(json.dumps(anat_obj, indent=2) + "\n", encoding="utf-8")

    # Determine f0 segment counts to compute flip_reserve flags cleanly
    f0_seg_counts = {
        sid: int((master_s == sidx).sum())
        for sid, sidx in seg_to_idx.items()
    }
    segments_def: Dict[str, Any] = {
        "seg_torso": {"part": "torso", "layer": "torso_core", "mirror_segment": None},
        "seg_head": {"part": "head", "layer": "torso_core", "mirror_segment": None},
    }
    for ln in limb_names:
        mln = mirror_pairs.get(ln)
        for suf, lid in (("fg", "limbs_front"), ("bg", "limbs_back")):
            sid = f"seg_{ln}_{suf}"
            msid = f"seg_{mln}_{suf}" if mln is not None else None
            is_reserve = bool(msid is not None and f0_seg_counts[sid] == 0 and f0_seg_counts[msid] >= 1)
            seg_entry: Dict[str, Any] = {"part": ln, "layer": lid, "mirror_segment": msid}
            if is_reserve:
                seg_entry["flip_reserve"] = True
            segments_def[sid] = seg_entry
    segments_def["seg_vfx"] = {
        "part": "vfx",
        "layer": "vfx",
        "mirror_segment": None,
        "ephemeral_vfx": True,
    }

    # Emit underpaint_contracts for any f0 pixels occluded beneath higher M2 layers
    underpaint_contracts: List[Dict[str, Any]] = []
    segs_by_layer_f0: Dict[str, List[str]] = {"limbs_back": [], "torso_core": [], "limbs_front": []}
    for sid_k, sdef_k in segments_def.items():
        if sid_k != "seg_vfx" and sdef_k["layer"] in segs_by_layer_f0:
            segs_by_layer_f0[sdef_k["layer"]].append(sid_k)

    for occ_lid in ("torso_core", "limbs_back"):
        lid_seg_idxs = [seg_to_idx[sid_k] for sid_k in segs_by_layer_f0[occ_lid]]
        m_vis_lid = np.isin(master_s, lid_seg_idxs)
        m_occ_lid = (f0_r["layer_colors"][occ_lid] >= 0) & (~m_vis_lid)
        if not m_occ_lid.any():
            continue
        up_dir = out_p / "underpaint"
        up_dir.mkdir(parents=True, exist_ok=True)
        up_c = np.where(m_occ_lid, f0_r["layer_colors"][occ_lid], TRANSPARENT).astype(np.int16)
        up_s = np.where(m_occ_lid, f0_r["layer_segs"][occ_lid], SEG_NONE).astype(np.int16)
        Grid(up_c, pal_rgb).save(str(up_dir / f"{occ_lid}.pgrid"))
        save_segments_grid(str(up_dir / f"{occ_lid}.segments"), up_s, seg_names)
        for sid_k in segs_by_layer_f0[occ_lid]:
            sidx_k = seg_to_idx[sid_k]
            m_occ_seg = m_occ_lid & (up_s == sidx_k)
            if not m_occ_seg.any():
                continue
            allowed_occs = sorted({seg_names[int(sv)] for sv in np.unique(master_s[m_occ_seg]) if sv >= 0})
            if not allowed_occs:
                continue
            mask_rel = f"underpaint/{sid_k}.mask"
            save_mask_grid(str(out_p / mask_rel), m_occ_seg)
            underpaint_contracts.append({
                "layer": occ_lid,
                "segment": sid_k,
                "underpaint_grid": f"underpaint/{occ_lid}.pgrid",
                "underpaint_segments": f"underpaint/{occ_lid}.segments",
                "allowed_occluders": allowed_occs,
                "expected_coverage_mask": mask_rel,
            })

    layers_obj = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "in_place_same_layer",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "limbs_back", "name": "Limbs Back", "z": 10, "visible": True, "opacity": 255},
            {"id": "torso_core", "name": "Torso Core", "z": 20, "visible": True, "opacity": 255},
            {"id": "limbs_front", "name": "Limbs Front", "z": 30, "visible": True, "opacity": 255},
            {"id": "vfx", "name": "VFX", "z": 40, "visible": True, "opacity": 255},
        ],
        "segments": segments_def,
        "underpaint_contracts": underpaint_contracts,
    }
    layers_p = out_p / "layers.json"
    layers_p.write_text(json.dumps(layers_obj, indent=2) + "\n", encoding="utf-8")

    # Segment lookup helper for patch emission
    seg_info_list = [
        (sid, sidx, segments_def[sid]["part"], segments_def[sid]["layer"], bool(segments_def[sid].get("flip_reserve", False)))
        for sid, sidx in seg_to_idx.items()
        if sid != "seg_vfx"
    ]

    # Track 3-frame crunchy attack smear decay lifecycle
    is_attack = action.lower() in ("attack", "slash", "claw_swipe", "strike")
    strike_k = _pick_strike_frame_idx(poses) if is_attack else -1
    follow_k = strike_k + 1 if (is_attack and strike_k + 1 < num_frames - 1) else -1
    follow2_k = follow_k + 1 if (follow_k > 0 and follow_k + 1 < num_frames - 1) else -1
    clear_k = (
        (follow2_k + 1)
        if (follow2_k > 0 and follow2_k + 1 < num_frames)
        else ((follow_k + 1) if (follow_k > 0 and follow_k + 1 < num_frames) else (strike_k + 1 if is_attack and strike_k + 1 < num_frames else -1))
    )
    drv_limb = _primary_driver_limb(rig)
    vfx_frames: List[str] = []

    # Emit f1.patch .. f{N-1}.patch with deform_clear + at ... --deform (+ vfx on attack)
    patch_paths: List[Path] = []
    depth_swaps: List[Dict[str, str]] = []
    durations = _frame_durations_with_ease(num_frames, action, poses)
    frame_entries: List[Dict[str, Any]] = [
        {
            "id": "f0",
            "base": "master",
            "duration_ms": durations[0],
            "kind": "key",
            "events": [],
        }
    ]
    key_ts = {round(float(kf["t"]), 6) for kf in keyframes}

    for k in range(1, num_frames):
        fid = f"f{k}"
        prev_r = rendered[k - 1]
        cur_r = rendered[k]
        for ln in limb_names:
            if prev_r["limb_layers"][ln] != cur_r["limb_layers"][ln]:
                depth_swaps.append({
                    "frame_id": fid,
                    "part": ln,
                    "from_layer": prev_r["limb_layers"][ln],
                    "to_layer": cur_r["limb_layers"][ln],
                })

        lines: List[str] = [f"# {arch}.{action} frame {fid} (t={poses[k]['t']:.3f})"]
        changed_segs: List[Tuple[str, int, str, str, bool, np.ndarray, np.ndarray]] = []
        for sid, sidx, pname, lid, is_res in seg_info_list:
            m_prev = (prev_r["layer_segs"][lid] == sidx) & (prev_r["layer_colors"][lid] >= 0)
            m_cur = (cur_r["layer_segs"][lid] == sidx) & (cur_r["layer_colors"][lid] >= 0)
            c_prev = np.where(m_prev, prev_r["layer_colors"][lid], TRANSPARENT)
            c_cur = np.where(m_cur, cur_r["layer_colors"][lid], TRANSPARENT)
            if not np.array_equal(c_prev, c_cur):
                changed_segs.append((sid, sidx, pname, lid, is_res, m_prev, m_cur))

        # Step 1: deform_clear all changed/vacated segments first so layer/part swaps stay conflict-free
        for sid, _sidx, _pname, _lid, _is_res, m_prev, _m_cur in changed_segs:
            if m_prev.any():
                ys, xs = np.nonzero(m_prev)
                x0, y0 = int(xs.min()), int(ys.min())
                bw = int(xs.max()) - x0 + 1
                bh = int(ys.max()) - y0 + 1
                lines.append(f"deform_clear {x0},{y0},{bw},{bh} segment {sid}")

        # Step 2: paint updated segment masks using `at X,Y --deform`
        for sid, _sidx, pname, lid, is_res, _m_prev, m_cur in changed_segs:
            if not m_cur.any():
                continue
            ys, xs = np.nonzero(m_cur)
            x0, y0 = int(xs.min()), int(ys.min())
            x1, y1 = int(xs.max()), int(ys.max())
            lines.append("own -")
            lines.append(f"layer {lid}")
            lines.append(f"own {pname} --allow-reserve" if is_res else f"own {pname}")
            lines.append(f"at {x0},{y0} --deform")
            c_arr = cur_r["layer_colors"][lid]
            for py in range(y0, y1 + 1):
                row_chars = [
                    CHARSET[int(c_arr[py, px])] if bool(m_cur[py, px]) else "."
                    for px in range(x0, x1 + 1)
                ]
                lines.append("".join(row_chars))
            lines.append("")

        # Step 3: 3-frame crunchy attack smear decay (vfx_smear_fan + pushoff dust -> decaying serrated arc + splash -> slash_hit -> clear)
        v_ramp = list(ramps["vfx"])
        v_hot = CHARSET[v_ramp[-1]]
        v_mid = CHARSET[v_ramp[len(v_ramp) // 2]]
        v_tail = CHARSET[v_ramp[0]]
        vfx_hot_to_tail = f"{v_hot},{v_mid},{v_tail}"
        vfx_tail_cols = f"{v_mid},{v_tail}"
        scale_vfx = min(w_c, h_c) / 64.0
        if is_attack and k == strike_k:
            tip_now = cur_r["limb_tips"][drv_limb]
            cx_fan = max(4, min(w_c - 5, int(round(tip_now[0] - 8.0 * scale_vfx))))
            cy_fan = max(4, min(h_c - 5, int(round(tip_now[1] - 4.0 * scale_vfx))))
            r_in_f = max(4, int(round(6.0 * scale_vfx)))
            r_out_f = max(r_in_f + 8, int(round(20.0 * scale_vfx)))
            lines.append(
                f"vfx_smear_fan {cx_fan},{cy_fan} r_in {r_in_f} r_out {r_out_f} "
                f"from -115 to 28 colors {vfx_hot_to_tail} style serrated serration 5 layer vfx"
            )
            dust_x = max(4, min(w_c - 5, int(round(w_c * 0.42))))
            dust_y = max(4, min(h_c - 3, int(round(h_c - 4.0 * scale_vfx))))
            dust_r = max(3, int(round(5.0 * scale_vfx)))
            lines.append(
                f"vfx_dust {dust_x},{dust_y} r {dust_r} dir left style pushoff colors {vfx_tail_cols} seed 1 layer vfx"
            )
            vfx_frames.append(fid)
        elif is_attack and k == follow_k:
            p_imp = cur_r["limb_tips"][drv_limb]
            cx_dec = max(4, min(w_c - 5, int(round(p_imp[0] - 8.0 * scale_vfx))))
            cy_dec = max(4, min(h_c - 5, int(round(p_imp[1] - 3.0 * scale_vfx))))
            r_dec = max(8, int(round(17.0 * scale_vfx)))
            ir_dec = max(4, int(round(11.0 * scale_vfx)))
            imp_r = max(4, int(round(7.0 * scale_vfx)))
            lines.append("vfx_clear layer vfx")
            lines.append(
                f"vfx_smear_arc {cx_dec},{cy_dec} r {r_dec} inner_radius {ir_dec} "
                f"from -55 to 36 thickness {max(2, int(round(4.0 * scale_vfx)))} colors {vfx_hot_to_tail} style serrated layer vfx"
            )
            lines.append(
                f"vfx_impact {p_imp[0]},{p_imp[1]} r {imp_r} rays 7 style splash angle 25 colors {vfx_hot_to_tail} seed 2 layer vfx"
            )
            vfx_frames.append(fid)
        elif is_attack and k == follow2_k:
            p_imp2 = cur_r["limb_tips"][drv_limb]
            small_r = max(3, int(round(5.0 * scale_vfx)))
            lines.append("vfx_clear layer vfx")
            lines.append(
                f"vfx_impact {p_imp2[0]},{p_imp2[1]} r {small_r} rays 4 style slash_hit angle -35 colors {vfx_tail_cols} seed 3 layer vfx"
            )
            vfx_frames.append(fid)
        elif is_attack and k == clear_k:
            lines.append("vfx_clear layer vfx")

        patch_name = f"{fid}.patch"
        patch_p = out_p / patch_name
        patch_p.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        patch_paths.append(patch_p)

        is_key = k == num_frames - 1 or any(abs(float(poses[k]["t"]) - kt) <= 0.04 for kt in key_ts)
        f_evs = ["hit"] if (is_attack and k == strike_k) else []
        frame_entries.append({
            "id": fid,
            "base": f"f{k - 1}",
            "patch": patch_name,
            "duration_ms": durations[k],
            "kind": "key" if is_key else "inbetween",
            "events": f_evs,
        })

    # Write anchors.json (`pixelsmith-anchors/1`) before spec.json
    anchors_doc = build_anchors_doc(
        source_backend="python_25d",
        canvas_size=(w_c, h_c),
        ground_y=ground_y,
        frame_points={f"f{k}": rendered[k]["anchors_points"] for k in range(num_frames)},
        frame_bboxes={f"f{k}": rendered[k]["bbox"] for k in range(num_frames)},
    )
    anchors_p = save_anchors(out_p / "anchors.json", anchors_doc)

    # Write spec.json
    spec_name = f"{arch}_{action}"
    need_root_motion = action in ("attack", "run", "jump", "death")
    anchor_mode = "none" if action in ("jump", "death") else "bottom"
    checks_cfg: Dict[str, Any] = {}
    if action in ("walk", "run", "attack"):
        checks_cfg["centroid_tolerance"] = 4.0

    spec_obj: Dict[str, Any] = {
        "name": spec_name,
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "choreography": "choreography.json",
        "motion_plan": "motion_plan.json",
        "anchors": "anchors.json",
        "loop": is_loop,
        "direction": "forward",
        "anchor": anchor_mode,
        "ground_policy": "fixed_floor",
        "ground_y": ground_y,
        "root_motion": need_root_motion,
        "ppu": 16,
        "pivot": "bottom",
        "style": "smooth",
        "frames": frame_entries,
    }
    if checks_cfg:
        spec_obj["checks"] = checks_cfg
    if normal_maps:
        spec_obj["normal_maps"] = True
        spec_obj["normal_y_convention"] = norm_conv
    spec_p = out_p / "spec.json"
    spec_p.write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")

    # Write visual_plan.json (include any extra attachment color_indices on their mounted material bucket)
    limb_idx_set = set(ramps["limb_fg"]) | set(ramps["limb_bg"])
    torso_idx_set = set(ramps["torso"])
    head_idx_set = set(ramps["head"])
    for att in rig.get("attachments") or ():
        att_cidxs = att.get("color_indices")
        if not att_cidxs:
            continue
        target_part, _ = _resolve_attachment_mount(str(att["mount"]), rig["ik_chains"])
        if target_part == "torso":
            torso_idx_set.update(int(c) for c in att_cidxs)
        elif target_part == "head":
            head_idx_set.update(int(c) for c in att_cidxs)
        else:
            limb_idx_set.update(int(c) for c in att_cidxs)
    limb_chars = [CHARSET[i] for i in sorted(limb_idx_set)]
    torso_chars = [CHARSET[i] for i in sorted(torso_idx_set)]
    head_chars = [CHARSET[i] for i in sorted(head_idx_set)]
    vfx_chars = [CHARSET[i] for i in sorted(set(ramps["vfx"]))]
    if arch == "slime_blob":
        materials_vp = {
            "torso": {"surface_class": "slime", "palette_chars": torso_chars, "assigned_parts": ["torso"]},
            "head": {"surface_class": "slime", "palette_chars": head_chars, "assigned_parts": ["head"]},
            "limb": {"surface_class": "slime", "palette_chars": limb_chars, "assigned_parts": limb_names},
            "vfx": {"surface_class": "vfx", "palette_chars": vfx_chars, "assigned_parts": ["vfx"]},
        }
    else:
        materials_vp = {
            "torso": {"surface_class": "cloth", "palette_chars": torso_chars, "assigned_parts": ["torso"]},
            "head": {"surface_class": "skin", "palette_chars": head_chars, "assigned_parts": ["head"]},
            "limb": {"surface_class": "leather", "palette_chars": limb_chars, "assigned_parts": limb_names},
            "vfx": {"surface_class": "vfx", "palette_chars": vfx_chars, "assigned_parts": ["vfx"]},
        }
    is_cel_only = bool(s3_eff.get("cel_only", False)) or (s3_eff.get("surface_detail") is False)
    vp_obj = new_visual_plan(
        subject=f"{arch} {action}",
        canvas=[w_c, h_c],
        palette_source=",".join(pal_hex),
        light_dir="top-left",
        outline_mode="selective",
        plane_mode="layered",
        anatomy_mode="rigged",
        form_mode="flat_cel" if is_cel_only else "volumetric_2d",
        motion_mode="animated",
        materials=materials_vp,
        anatomy_ref="anatomy.json",
        layers_ref="layers.json",
    )
    vp_obj["planes"]["depth_order"] = ["limbs_back", "torso_core", "limbs_front", "vfx"]
    vp_obj["motion"]["choreography_ref"] = "choreography.json"
    vp_p = out_p / "visual_plan.json"
    w_root = _standalone_workspace_fallback(spec_p)
    validate_visual_plan(vp_obj, plan_dir=out_p, palette=pal_rgb, anatomy_parts=part_names, workspace_root=w_root)
    vp_p.write_text(json.dumps(vp_obj, indent=2) + "\n", encoding="utf-8")

    # Write choreography.json
    action_cls = _resolve_action_class(action)
    part_roles: Dict[str, str] = {"torso": "supporting", "head": "secondary_lag"}
    for ln in limb_names:
        part_roles[ln] = "primary_driver" if ln == drv_limb else "counterbalance"
    traj_kind = "arc" if action_cls in ("slash", "claw_swipe", "attack_hero", "attack_enemy", "jump", "death") else (
        "oscillatory" if action_cls in ("idle", "walk", "run") else "minimal"
    )
    body_min = 0.0 if action_cls in ("idle", "stoic_cast") else 0.40
    mc_obj: Dict[str, Any] = {
        "trajectory_kind": traj_kind,
        "expected_key_iou_max": 0.99 if action_cls == "idle" else 0.96,
        "body_participation_min": body_min,
        "grip_contacts": [],
    }
    if is_attack:
        mc_obj["vfx_layers"] = ["vfx"]

    default_phase = "contact" if is_loop else "neutral"
    beats = []
    for k, fe in enumerate(frame_entries):
        ph = str(poses[k].get("phase", default_phase))
        if ph not in V1_PHASES:
            ph = default_phase
        beats.append({"frame_id": fe["id"], "phase": ph, "intent": f"{action_cls} {ph}"})

    choreo_obj = {
        "schema": "pixelsmith-choreography/1",
        "spec": "spec.json",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "visual_plan": "visual_plan.json",
        "action_class": action_cls,
        "motion_mode": "hybrid_discrete",
        "motion_contract": mc_obj,
        "part_roles": part_roles,
        "beats": beats,
    }
    validate_choreography(choreo_obj)
    choreo_p = out_p / "choreography.json"
    choreo_p.write_text(json.dumps(choreo_obj, indent=2) + "\n", encoding="utf-8")

    # Write motion_plan.json
    part_compliance: Dict[str, Any] = {
        "torso": {"class": "elastic_body" if arch == "slime_blob" else "rigid_skeleton"},
        "head": {"class": "elastic_body" if arch == "slime_blob" else "rigid_skeleton"},
        "vfx": {"class": "vfx_emissive", "layer": "vfx"},
    }
    for ln in limb_names:
        part_compliance[ln] = {"class": "elastic_body" if arch == "slime_blob" else "rigid_skeleton"}
    mp_obj = {
        "schema": "pixelsmith-motion-plan/1",
        "execution_profile": "character_cyclic" if is_loop else "character_action",
        "part_compliance": part_compliance,
        "operators": [],
    }
    mp_p = out_p / "motion_plan.json"
    mp_p.write_text(json.dumps(mp_obj, indent=2) + "\n", encoding="utf-8")
    load_motion_plan(mp_p, visual_plan=vp_obj)

    # Write Policy B anatomy.lock.json
    lock_p = write_anatomy_lock(
        str(anat_p),
        workspace_root=w_root,
        layers_path=str(layers_p),
    )

    normal_cache_p: Optional[Path] = None
    if normal_maps:
        from .anim import compute_m2_body_composite, load_spec, resolve_frames

        spec_loaded = load_spec(str(spec_p), workspace_root=str(w_root))
        resolved_frames = resolve_frames(spec_loaded)
        norm_dir = out_p / "normals"
        norm_dir.mkdir(parents=True, exist_ok=True)
        cache_frames: Dict[str, Dict[str, str]] = {}
        for k, rf in enumerate(resolved_frames):
            fid = rf.spec.id
            op = rf.grid.data >= 0
            n_xyz_body = rendered[k]["composite_normal"]
            n_xyz = n_xyz_body.copy()
            # Ephemeral VFX pixels always face viewer (0, 0, 1)
            if rf.m2_state is not None and "vfx" in rf.m2_state.layer_colors:
                vm = rf.m2_state.layer_colors["vfx"] >= 0
                if vm.any():
                    n_xyz[vm, 0] = 0.0
                    n_xyz[vm, 1] = 0.0
                    n_xyz[vm, 2] = 1.0
            norm_rgba = encode_normal_rgba(n_xyz, op, y_convention=norm_conv)
            rel_norm = f"normals/{fid}_normal.png"
            Image.fromarray(norm_rgba, mode="RGBA").save(out_p / rel_norm, format="PNG")
            frame_sha = hashlib.sha256(np.ascontiguousarray(rf.grid.data, dtype=np.int16).tobytes()).hexdigest()

            body_grid_data, _ = compute_m2_body_composite(spec_loaded, rf)
            body_sha256 = hashlib.sha256(
                np.ascontiguousarray(body_grid_data, dtype=np.int16).tobytes()
            ).hexdigest()
            body_norm_rgba = encode_normal_rgba(n_xyz_body, body_grid_data >= 0, y_convention=norm_conv)
            rel_body_norm = f"normals/{fid}_body_normal.png"
            Image.fromarray(body_norm_rgba, mode="RGBA").save(out_p / rel_body_norm, format="PNG")

            cache_frames[fid] = {
                "sha256": frame_sha,
                "normal_png": rel_norm,
                "body_sha256": body_sha256,
                "body_normal_png": rel_body_norm,
            }
        normal_cache_p = norm_dir / "normal_cache.json"
        normal_cache_p.write_text(
            json.dumps(
                {
                    "schema": NORMAL_CACHE_SCHEMA,
                    "y_convention": norm_conv,
                    "frames": cache_frames,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    out_rep: Dict[str, Any] = {
        "schema": RIG25D_SCHEMA,
        "backend": "python_25d",
        "archetype": arch,
        "action": action,
        "frames": num_frames,
        "ground_y": ground_y,
        "out_dir": str(out_p),
        "spec": str(spec_p),
        "anatomy": str(anat_p),
        "layers": str(layers_p),
        "anatomy_lock": str(lock_p),
        "visual_plan": str(vp_p),
        "choreography": str(choreo_p),
        "motion_plan": str(mp_p),
        "anchors": str(anchors_p),
        "patches": [str(p) for p in patch_paths],
        "depth_swaps": depth_swaps,
        "vfx_frames": vfx_frames,
    }
    if normal_cache_p is not None:
        out_rep["normal_cache"] = str(normal_cache_p)
    return out_rep
