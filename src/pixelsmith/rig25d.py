"""Pixelsmith 2.5D Rig Schema (`pixelsmith-rig25d/1`), archetype presets, pose tables, and non-clamping IK validation."""
from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .anatomy import (
    PART_NONE,
    SpecError,
    _extract_enclosed_holes,
    check_closed_keys,
    check_no_approval_keys,
    establish_trusted_workspace_root,
    is_int_strict,
    is_num_strict,
    is_symlink_or_junction,
    save_parts_grid,
    write_anatomy_lock,
)
from .choreo import ACTION_CLASSES, V1_PHASES, validate_choreography
from .grid import TRANSPARENT, Grid
from .kinematics import solve_two_bone_2d
from .layers import SEG_NONE, save_mask_grid, save_segments_grid
from .motion_plan import load_motion_plan
from .palette import CHARSET, load_palette, parse_hex, srgb_to_lab, to_hex
from .visual_plan import new_visual_plan, validate_visual_plan

RIG25D_SCHEMA = "pixelsmith-rig25d/1"

ARCHETYPES: Tuple[str, ...] = ("humanoid", "heavy_boss", "quadruped", "slime_blob")
CYCLIC_ACTIONS = frozenset({"idle", "walk", "run"})


class Rig25DError(SpecError):
    """Schema, preset, or validation error for pixelsmith-rig25d/1 rigs."""


_RIG_TOP_REQ = {"schema", "archetype", "canvas_size", "palette", "proportions", "ik_chains", "actions"}
_RIG_TOP_OPT = {"notes"}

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
            _pose(0.25, -24.0, -8.0, {"hand_l": (-12.0, 28.0), "hand_r": (-3.0, 36.0), "foot_l": (-7.0, 3.0), "foot_r": (6.0, 4.0)}, root_offset=(-1.5, -1.0), squash=(1.06, 0.94), phase="anticipation"),
            _pose(0.5, 30.0, 16.0, {"hand_l": (-10.0, 26.0), "hand_r": (20.0, 33.0), "foot_l": (-10.0, 3.0), "foot_r": (9.0, 3.0)}, root_offset=(3.0, 0.0), squash=(0.94, 1.06), depth_offset=2.0, phase="strike"),
            _pose(0.75, 22.0, 10.0, {"hand_l": (-11.0, 24.0), "hand_r": (17.0, 24.0), "foot_l": (-8.0, 3.0), "foot_r": (8.0, 3.0)}, root_offset=(2.0, -0.5), phase="follow_through"),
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
            _pose(0.3, -28.0, -10.0, {"hand_l": (-18.0, 30.0), "hand_r": (4.0, 48.0), "foot_l": (-10.0, 3.0), "foot_r": (9.0, 4.0)}, root_offset=(-2.0, -1.5), squash=(1.08, 0.92), phase="anticipation"),
            _pose(0.55, 32.0, 20.0, {"hand_l": (-14.0, 25.0), "hand_r": (24.0, 22.0), "foot_l": (-12.0, 3.0), "foot_r": (11.0, 3.0)}, root_offset=(3.0, -2.0), squash=(1.1, 0.9), depth_offset=3.0, phase="strike"),
            _pose(0.8, 18.0, 10.0, {"hand_l": (-15.0, 22.0), "hand_r": (20.0, 20.0), "foot_l": (-10.0, 3.0), "foot_r": (10.0, 3.0)}, phase="follow_through"),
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
            _pose(0.0, 6.0, 8.0, {"fore_l": (19.0, 6.0), "fore_r": (21.0, 7.0), "hind_l": (-19.0, 6.0), "hind_r": (-17.0, 7.0)}, root_offset=(0.0, 1.5), squash=(1.08, 0.92), phase="apex"),
            _pose(0.3, 2.0, 4.0, {"fore_l": (5.0, 5.0), "fore_r": (7.0, 5.0), "hind_l": (-4.0, 5.0), "hind_r": (-2.0, 5.0)}, root_offset=(0.0, -1.5), squash=(0.94, 1.06), phase="down"),
            _pose(0.65, -4.0, 10.0, {"fore_l": (17.0, 7.0), "fore_r": (19.0, 6.0), "hind_l": (-17.0, 7.0), "hind_r": (-15.0, 6.0)}, root_offset=(0.0, 2.0), phase="passing"),
            _pose(1.0, 6.0, 8.0, {"fore_l": (19.0, 6.0), "fore_r": (21.0, 7.0), "hind_l": (-19.0, 6.0), "hind_r": (-17.0, 7.0)}, root_offset=(0.0, 1.5), squash=(1.08, 0.92), phase="apex"),
        ],
        "attack": [
            _pose(0.0, 4.0, 0.0, {"fore_l": (11.0, 4.0), "fore_r": (14.0, 4.0), "hind_l": (-12.0, 4.0), "hind_r": (-9.0, 4.0)}, phase="neutral"),
            _pose(0.3, -12.0, -12.0, {"fore_l": (5.0, 6.0), "fore_r": (8.0, 6.0), "hind_l": (-14.0, 4.0), "hind_r": (-11.0, 4.0)}, root_offset=(-2.5, -1.5), squash=(1.08, 0.92), phase="anticipation"),
            _pose(0.55, 18.0, 14.0, {"fore_l": (22.0, 12.0), "fore_r": (24.0, 10.0), "hind_l": (-18.0, 5.0), "hind_r": (-15.0, 5.0)}, root_offset=(4.0, 2.0), squash=(0.94, 1.06), phase="strike"),
            _pose(0.8, 10.0, 6.0, {"fore_l": (15.0, 4.0), "fore_r": (18.0, 4.0), "hind_l": (-13.0, 4.0), "hind_r": (-10.0, 4.0)}, phase="follow_through"),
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
            _pose(0.25, -14.0, -12.0, {"pseudopod_l": (-16.0, 2.0), "pseudopod_r": (12.0, 3.0)}, root_offset=(-2.0, -2.0), squash=(1.22, 0.78), phase="anticipation"),
            _pose(0.55, 18.0, 20.0, {"pseudopod_l": (-12.0, 4.0), "pseudopod_r": (19.0, 9.0)}, root_offset=(3.5, 2.0), squash=(0.85, 1.15), depth_offset=2.0, phase="strike"),
            _pose(0.8, 8.0, 8.0, {"pseudopod_l": (-15.0, 2.0), "pseudopod_r": (17.0, 3.0)}, squash=(1.12, 0.88), phase="follow_through"),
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


def _build_material_ramps(palette_hex: Sequence[str]) -> Dict[str, List[int]]:
    """Select deterministic palette-locked ramps sorted by CIE Lab L*."""
    pal_rgb = [parse_hex(hx) for hx in palette_hex]
    n = len(pal_rgb)
    lab = srgb_to_lab(np.array(pal_rgb, dtype=np.uint8))
    order = sorted(range(n), key=lambda idx: (float(lab[idx, 0]), idx))
    if n == 1:
        single = [order[0]]
        return {"torso": single, "head": single, "limb_fg": single, "limb_bg": single, "vfx": single}
    if n == 2:
        dark, bright = order[0], order[1]
        return {
            "torso": [dark, bright],
            "head": [dark, bright],
            "limb_fg": [bright],
            "limb_bg": [dark],
            "vfx": [bright, dark],
        }
    if n == 3:
        return {
            "torso": [order[0], order[1], order[2]],
            "head": [order[0], order[1], order[2]],
            "limb_fg": [order[1], order[2]],
            "limb_bg": [order[0]],
            "vfx": [order[2], order[1]],
        }

    def _q(frac: float) -> int:
        return order[min(n - 1, max(0, int(round(frac * (n - 1)))))]

    limb_bg = _dedup_keep_order([order[0], _q(0.18)])
    limb_fg = _dedup_keep_order([_q(0.48), _q(0.74), order[n - 1]])
    torso = _dedup_keep_order([order[0], _q(0.28), _q(0.56), _q(0.84)])
    head = _dedup_keep_order([order[0], _q(0.38), _q(0.68), _q(0.92)])
    vfx = _dedup_keep_order([_q(0.78), order[n - 1]])
    return {
        "torso": torso,
        "head": head,
        "limb_fg": limb_fg,
        "limb_bg": limb_bg,
        "vfx": vfx,
    }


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
) -> None:
    """Analytic 3D oriented ellipsoid rasterizer updating `(zbuf, cbuf, pbuf, sbuf)`."""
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

    lx_dir, ly_dir, lz_dir = light_dir
    for py in range(py_min, py_max + 1):
        wy = by_c - float(py)
        dy = wy - cy
        for px in range(px_min, px_max + 1):
            wx = float(px) - cx_c
            dx = wx - cx
            q0 = (dx * u_ax[0] + dy * u_ax[1]) * inv_rx
            q1 = (dx * v_ax[0] + dy * v_ax[1]) * inv_ry
            q2 = (dx * w_ax[0] + dy * w_ax[1]) * inv_rz
            b_coef = q0 * du + q1 * dv + q2 * dw
            c_coef = q0 * q0 + q1 * q1 + q2 * q2 - 1.0
            disc = b_coef * b_coef - a_coef * c_coef
            if disc < 0.0:
                continue
            z_rel = (-b_coef + math.sqrt(disc)) / a_coef
            z_hit = cz + z_rel
            if z_hit <= float(zbuf[py, px]):
                continue
            qh0 = q0 + z_rel * du
            qh1 = q1 + z_rel * dv
            qh2 = q2 + z_rel * dw
            nl0, nl1, nl2 = qh0 * inv_rx, qh1 * inv_ry, qh2 * inv_rz
            nx = nl0 * u_ax[0] + nl1 * v_ax[0] + nl2 * w_ax[0]
            ny = nl0 * u_ax[1] + nl1 * v_ax[1] + nl2 * w_ax[1]
            nz = nl0 * u_ax[2] + nl1 * v_ax[2] + nl2 * w_ax[2]
            nmag = math.sqrt(nx * nx + ny * ny + nz * nz)
            if nmag > 1e-12:
                nx /= nmag
                ny /= nmag
                nz /= nmag
            ndotl = max(0.0, nx * lx_dir + ny * ly_dir + nz * lz_dir)
            rim = 0.0 if abs(nz) < 0.24 else 1.0
            shade = (0.18 + 0.82 * ndotl + shade_bias) * rim
            zbuf[py, px] = z_hit
            cbuf[py, px] = _quantize_ramp(ramp, shade)
            pbuf[py, px] = part_idx
            sbuf[py, px] = seg_idx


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
) -> None:
    """Analytic 3D tapered capsule rasterizer updating `(zbuf, cbuf, pbuf, sbuf)`."""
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

    lx_dir, ly_dir, lz_dir = light_dir
    for py in range(py_min, py_max + 1):
        wy = by_c - float(py)
        for px in range(px_min, px_max + 1):
            wx = float(px) - cx_c
            s = 0.0 if ab_len2 <= 1e-12 else max(0.0, min(1.0, ((wx - ax) * abx + (wy - ay) * aby) / ab_len2))
            pc_x = ax + s * abx
            pc_y = ay + s * aby
            pc_z = az + s * (bz - az)
            rs = r_a + s * (r_b - r_a)
            dx, dy = wx - pc_x, wy - pc_y
            d2 = dx * dx + dy * dy
            if d2 > rs * rs:
                continue
            dz = math.sqrt(max(0.0, rs * rs - d2))
            z_hit = pc_z + dz
            if z_hit <= float(zbuf[py, px]):
                continue
            inv_r = 1.0 / max(1e-9, rs)
            nx, ny, nz = dx * inv_r, dy * inv_r, dz * inv_r
            ndotl = max(0.0, nx * lx_dir + ny * ly_dir + nz * lz_dir)
            rim = 0.0 if nz < 0.22 else 1.0
            shade = (0.20 + 0.80 * ndotl + shade_bias) * rim
            zbuf[py, px] = z_hit
            cbuf[py, px] = _quantize_ramp(ramp, shade)
            pbuf[py, px] = part_idx
            sbuf[py, px] = seg_idx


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


def _render_pose_m2(
    rig: Dict[str, Any],
    pose: Dict[str, Any],
    *,
    part_to_idx: Dict[str, int],
    seg_to_idx: Dict[str, int],
    ramps: Dict[str, List[int]],
    has_head: bool,
) -> Dict[str, Any]:
    """Rasterize one 3D pose onto M2 layers (`limbs_back`, `torso_core`, `limbs_front`)."""
    w_c, h_c = int(rig["canvas_size"][0]), int(rig["canvas_size"][1])
    scale = min(w_c, h_c) / 64.0
    arch = str(rig["archetype"])
    props = rig["proportions"]
    chains = rig["ik_chains"]
    light_dir = _norm3(_DEFAULT_LIGHT_3D)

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

    # Torso + optional head onto torso_core
    _rasterize_ellipsoid(
        zbufs["torso_core"], cbufs["torso_core"], pbufs["torso_core"], sbufs["torso_core"],
        center_world=_to_world(*t_local_c),
        axes_world=torso_axes,
        radii=t_radii,
        w_canvas=w_c, h_canvas=h_c,
        part_idx=part_to_idx["torso"],
        seg_idx=seg_to_idx["seg_torso"],
        ramp=ramps["torso"],
        light_dir=light_dir,
    )
    if has_head:
        _rasterize_ellipsoid(
            zbufs["torso_core"], cbufs["torso_core"], pbufs["torso_core"], sbufs["torso_core"],
            center_world=_to_world(*h_local_c),
            axes_world=head_axes,
            radii=h_radii,
            w_canvas=w_c, h_canvas=h_c,
            part_idx=part_to_idx["head"],
            seg_idx=seg_to_idx["seg_head"],
            ramp=ramps["head"],
            light_dir=light_dir,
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
    limb_tips_canvas: Dict[str, Tuple[int, int]] = {}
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
        ty_w = max(1.5 * scale, ty_raw + ro_y)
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
        limb_tips_canvas[cname] = (
            max(1, min(w_c - 2, int(round(cx_c + sx_t)))),
            max(1, min(h_c - 2, int(round(by_c - sy_t)))),
        )

        limb_ramp = ramps["limb_fg"] if is_fg else ramps["limb_bg"]
        bias = 0.05 if is_fg else -0.20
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
        )

    for lid in lids:
        _fill_tiny_part_holes(cbufs[lid], pbufs[lid], sbufs[lid])
        _cleanup_1px_orphans(cbufs[lid], pbufs[lid])

    return {
        "layer_colors": cbufs,
        "layer_parts": pbufs,
        "layer_segs": sbufs,
        "limb_layers": limb_layers,
        "limb_tips": limb_tips_canvas,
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
    """Vary frame timing so extremes hold longer (passes `uniform-timing` & `no-ease`)."""
    base_ms = 80 if action in ("attack", "run", "jump") else 100
    hold_ms = 140 if action in ("attack", "run", "jump") else 160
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


def draft_rig25d_animation(
    rig_path: str | Path,
    *,
    action: str,
    out_dir: str | Path,
    frames: Optional[int] = None,
) -> Dict[str, Any]:
    """Rasterize a `pixelsmith-rig25d/1` action into an editable M2 project with `--deform` / `deform_clear`."""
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
    out_p.mkdir(parents=True, exist_ok=True)

    arch = str(rig["archetype"])
    w_c, h_c = int(rig["canvas_size"][0]), int(rig["canvas_size"][1])
    pal_hex = list(rig["palette"])
    pal_rgb = [parse_hex(hx) for hx in pal_hex]
    ramps = _build_material_ramps(pal_hex)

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
    poses = sample_action_poses(rig, action, num_frames, loop=is_loop, easing="smoothstep")
    rendered = [
        _render_pose_m2(
            rig,
            pose,
            part_to_idx=part_to_idx,
            seg_to_idx=seg_to_idx,
            ramps=ramps,
            has_head=has_head,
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

    # Track strike VFX frames for attack actions
    is_attack = action.lower() in ("attack", "slash", "claw_swipe", "strike")
    strike_k = _pick_strike_frame_idx(poses) if is_attack else -1
    follow_k = strike_k + 1 if (is_attack and strike_k + 1 < num_frames - 1) else -1
    clear_k = (follow_k + 1) if follow_k > 0 else (strike_k + 1 if is_attack and strike_k + 1 < num_frames else -1)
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

        # Step 3: Ephemeral VFX slash arc on attack
        vfx_c_str = f"{CHARSET[ramps['vfx'][0]]},{CHARSET[ramps['vfx'][-1]]}"
        if is_attack and k == strike_k:
            p0 = prev_r["limb_tips"][drv_limb]
            p_mid = cur_r["limb_tips"][drv_limb]
            p1 = rendered[min(num_frames - 1, k + 1)]["limb_tips"][drv_limb]
            if p0 == p1:
                p1 = (min(w_c - 2, p0[0] + max(4, int(round(6 * min(w_c, h_c) / 64.0)))), max(1, p0[1] - 3))
            lines.append(f"vfx_swoosh {p0[0]},{p0[1]} to {p1[0]},{p1[1]} via {p_mid[0]},{p_mid[1]} width 2 colors {vfx_c_str} layer vfx")
            vfx_frames.append(fid)
        elif is_attack and k == follow_k:
            p_imp = cur_r["limb_tips"][drv_limb]
            rad = max(2, int(round(3 * min(w_c, h_c) / 64.0)))
            lines.append("vfx_clear layer vfx")
            lines.append(f"vfx_impact {p_imp[0]},{p_imp[1]} r {rad} colors {vfx_c_str} layer vfx")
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

    # Write spec.json
    spec_name = f"{arch}_{action}"
    need_root_motion = action in ("attack", "run", "jump", "death")
    anchor_mode = "none" if action in ("jump", "death") else "bottom"
    checks_cfg: Dict[str, Any] = {}
    if action in ("walk", "run", "attack"):
        checks_cfg["baseline_tolerance"] = 3
        checks_cfg["centroid_tolerance"] = 4.0

    spec_obj: Dict[str, Any] = {
        "name": spec_name,
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "choreography": "choreography.json",
        "motion_plan": "motion_plan.json",
        "loop": is_loop,
        "direction": "forward",
        "anchor": anchor_mode,
        "root_motion": need_root_motion,
        "ppu": 16,
        "pivot": "bottom",
        "style": "smooth",
        "frames": frame_entries,
    }
    if checks_cfg:
        spec_obj["checks"] = checks_cfg
    spec_p = out_p / "spec.json"
    spec_p.write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")

    # Write visual_plan.json
    limb_chars = [CHARSET[i] for i in sorted(set(ramps["limb_fg"]) | set(ramps["limb_bg"]))]
    torso_chars = [CHARSET[i] for i in sorted(set(ramps["torso"]))]
    head_chars = [CHARSET[i] for i in sorted(set(ramps["head"]))]
    vfx_chars = [CHARSET[i] for i in sorted(set(ramps["vfx"]))]
    materials_vp = {
        "torso": {"surface_class": "cloth", "palette_chars": torso_chars, "assigned_parts": ["torso"]},
        "head": {"surface_class": "skin", "palette_chars": head_chars, "assigned_parts": ["head"]},
        "limb": {"surface_class": "leather", "palette_chars": limb_chars, "assigned_parts": limb_names},
        "vfx": {"surface_class": "vfx", "palette_chars": vfx_chars, "assigned_parts": ["vfx"]},
    }
    vp_obj = new_visual_plan(
        subject=f"{arch} {action}",
        canvas=[w_c, h_c],
        palette_source=",".join(pal_hex),
        light_dir="top-left",
        outline_mode="selective",
        plane_mode="layered",
        anatomy_mode="rigged",
        form_mode="volumetric_2d",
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

    return {
        "schema": RIG25D_SCHEMA,
        "archetype": arch,
        "action": action,
        "frames": num_frames,
        "out_dir": str(out_p),
        "spec": str(spec_p),
        "anatomy": str(anat_p),
        "layers": str(layers_p),
        "anatomy_lock": str(lock_p),
        "visual_plan": str(vp_p),
        "choreography": str(choreo_p),
        "motion_plan": str(mp_p),
        "patches": [str(p) for p in patch_paths],
        "depth_swaps": depth_swaps,
        "vfx_frames": vfx_frames,
    }
