"""Pixelsmith 2.5D Rig Schema (`pixelsmith-rig25d/1`), archetype presets, pose tables, and non-clamping IK validation."""
from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .anatomy import (
    SpecError,
    check_closed_keys,
    check_no_approval_keys,
    is_int_strict,
    is_num_strict,
)
from .kinematics import solve_two_bone_2d
from .palette import load_palette, parse_hex, to_hex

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
            _pose(0.66, 2.0, 4.0, {"pseudopod_l": (-16.0, 2.0), "pseudopod_r": (15.0, 2.0)}, root_offset=(0.0, -2.0), squash=(1.2, 0.8), phase="down"),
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


def _check_finite_num(val: Any, ctx: str, *, min_val: Optional[float] = None, max_val: Optional[float] = None) -> float:
    if not is_num_strict(val) or not math.isfinite(float(val)):
        raise Rig25DError(f"invalid-field-type: {ctx} must be a finite number", code="invalid-field-type")
    fval = float(val)
    if min_val is not None and fval < min_val:
        raise Rig25DError(f"invalid-spec-field: {ctx}={fval} < {min_val}", code="invalid-spec-field")
    if max_val is not None and fval > max_val:
        raise Rig25DError(f"invalid-spec-field: {ctx}={fval} > {max_val}", code="invalid-spec-field")
    return fval


def _check_vec2(val: Any, ctx: str) -> List[float]:
    if not isinstance(val, (list, tuple)) or len(val) != 2:
        raise Rig25DError(f"invalid-field-type: {ctx} must be [x, y]", code="invalid-field-type")
    return [_check_finite_num(val[0], f"{ctx}[0]"), _check_finite_num(val[1], f"{ctx}[1]")]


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
                "squash": _check_vec2(kf.get("squash", [1.0, 1.0]), f"{ctx}.squash"),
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
    actions = rig.get("actions", {})
    if action not in actions:
        raise Rig25DError(f"unknown action {action!r}; available: {sorted(actions)}", code="unknown-reference-id")
    keyframes: List[Dict[str, Any]] = actions[action]
    if not keyframes:
        raise Rig25DError(f"action {action!r} has no keyframes", code="invalid-spec-field")

    t_f = float(t)
    if not math.isfinite(t_f):
        raise Rig25DError(f"interpolation t must be finite, got {t!r}", code="invalid-field-type")

    is_loop = (action in CYCLIC_ACTIONS) if loop is None else bool(loop)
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
    if easing == "smoothstep":
        u = _smoothstep(raw_u)
    elif easing == "linear":
        u = raw_u
    else:
        raise Rig25DError(f"unsupported easing {easing!r}; expected 'linear' or 'smoothstep'", code="invalid-spec-field")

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
    if not is_int_strict(num_frames) or int(num_frames) < 1:
        raise Rig25DError(f"num_frames must be integer >= 1, got {num_frames!r}", code="invalid-spec-field")
    n = int(num_frames)
    is_loop = (action in CYCLIC_ACTIONS) if loop is None else bool(loop)
    if n == 1:
        return [interpolate_pose(rig, action, 0.0, loop=is_loop, easing=easing)]
    denom = float(n) if is_loop else float(n - 1)
    return [interpolate_pose(rig, action, float(i) / denom, loop=is_loop, easing=easing) for i in range(n)]
