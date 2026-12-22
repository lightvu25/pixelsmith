"""Pure-Python Blender 4.2+/5.x auto-detector, normal/outline parity quantizer, and 4-layer M2 packager.

All public functions in this module run cleanly in pure Python (`Pillow` + `numpy`) without
requiring Blender to be installed. Optional Blender execution (Task 4B) builds on top of
`detect_blender`, `build_blender_argv`, and `quantize_blender_passes_to_m2_project`.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from . import anatomy as _anatomy_mod
from .anatomy import (
    PART_NONE,
    SpecError,
    _extract_enclosed_holes,
    _longest_workspace_prefix,
    check_closed_keys,
    check_no_approval_keys,
    connected_components_mask,
    establish_trusted_workspace_root,
    format_parts_grid,
    is_int_strict,
    is_num_strict,
    is_symlink_or_junction,
    load_anatomy,
    verify_entry_contained,
    write_anatomy_lock,
)
from .anchors import ANCHORS_SCHEMA, build_anchors_doc, validate_anchors
from .choreo import ACTION_CLASSES, V1_PHASES, validate_choreography
from .grid import TRANSPARENT, Grid
from .ground import clamp_grid_to_ground_y
from .layers import SEG_NONE, format_segments_grid, load_layers
from .motion_plan import load_motion_plan
from .normal_map import (
    FLAT_NORMAL_RGBA,
    TRANSPARENT_NORMAL_RGBA,
    normalize_y_convention,
    verify_normal_map_parity,
)
from .palette import (
    CHARSET,
    MAX_COLORS,
    PRESETS,
    RGB,
    indexed_to_rgba,
    load_palette,
    nearest_indices,
    parse_hex,
    srgb_to_lab,
    to_hex,
)
from .visual_plan import new_visual_plan, validate_visual_plan

MIN_BLENDER_VERSION: Tuple[int, int] = (4, 2)
NORMAL_CACHE_SCHEMA = "pixelsmith-normal-cache/1"

BLENDER_OUTLINE_MODES: Tuple[str, ...] = ("selective", "single_color", "lineless")
BLENDER_FORM_MODES: Tuple[str, ...] = ("volumetric_2d", "flat_cel")
BLENDER_JOINT_SHADING_MODES: Tuple[str, ...] = ("seamless", "articulated")
BLENDER_CAMERA_VIEWS: Tuple[str, ...] = ("side", "3/4")
SUPPORTED_3D_EXTENSIONS: Tuple[str, ...] = (".blend", ".glb", ".gltf", ".fbx")
CYCLIC_ACTIONS = frozenset({"idle", "walk", "run"})
OVERLAY_PART_NAMES: Tuple[str, ...] = ("vfx_back", "detail_overlay", "vfx_front")
_DISTINCT_PARTID_RGBS: Tuple[Tuple[int, int, int], ...] = (
    (255, 0, 0),
    (0, 255, 0),
    (0, 0, 255),
    (255, 255, 0),
    (0, 255, 255),
    (255, 0, 255),
    (255, 128, 0),
    (128, 0, 255),
    (0, 255, 128),
    (255, 0, 128),
    (128, 255, 0),
    (0, 128, 255),
)

# 4 clean un-holed layers per locked Decision D4 & Condition C2b
BLENDER_LAYER_SPECS: Tuple[Dict[str, Any], ...] = (
    {"id": "vfx_back", "name": "VFX Back", "z": 10, "visible": True, "opacity": 255},
    {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
    {"id": "detail_overlay", "name": "Detail Overlay", "z": 30, "visible": True, "opacity": 255},
    {"id": "vfx_front", "name": "VFX Front", "z": 40, "visible": True, "opacity": 255},
)

_BLENDER_VERSION_RE = re.compile(r"\bBlender\s+(\d+)\.(\d+)(?:\.(\d+))?")
_PART_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PATH_VER_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")


class BlenderBridgeError(SpecError):
    """Validation, detection, normal/outline parity, or M2 packaging error for the Blender bridge."""


# ---------------------------------------------------------------------------
# Blender Version Parsing, Auto-Detection & Secure Argv Builder
# ---------------------------------------------------------------------------


def parse_blender_version(stdout: str) -> Optional[Tuple[int, int, int]]:
    """Parse ``Blender X.Y.Z`` (or ``Blender X.Y``) from ``blender --version`` stdout."""
    if not isinstance(stdout, str) or not stdout.strip():
        return None
    m = _BLENDER_VERSION_RE.search(stdout)
    if not m:
        return None
    major = int(m.group(1))
    minor = int(m.group(2))
    patch = int(m.group(3)) if m.group(3) is not None else 0
    return (major, minor, patch)


def _path_version_sort_key(path: Path) -> Tuple[int, int, int, str]:
    m = _PATH_VER_RE.search(str(path))
    if m:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), str(path))
    return (0, 0, 0, str(path))


def _iter_windows_registry_blender_paths() -> List[Path]:
    """Query Windows Uninstall registry keys for Blender installations (gracefully empty off Windows)."""
    if sys.platform != "win32":
        return []
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return []

    found: List[Path] = []
    seen: set[str] = set()
    subkeys = (
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
        r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
    )
    for root_hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for subkey in subkeys:
            try:
                with winreg.OpenKey(root_hive, subkey) as reg_key:
                    idx = 0
                    while True:
                        try:
                            child_name = winreg.EnumKey(reg_key, idx)
                        except OSError:
                            break
                        idx += 1
                        try:
                            with winreg.OpenKey(reg_key, child_name) as app_key:
                                display_name, _ = winreg.QueryValueEx(app_key, "DisplayName")
                                if not isinstance(display_name, str) or not display_name.strip().startswith("Blender"):
                                    continue
                                install_loc, _ = winreg.QueryValueEx(app_key, "InstallLocation")
                                if not isinstance(install_loc, str) or not install_loc.strip():
                                    continue
                                loc_clean = install_loc.strip().strip('"')
                                exe = Path(loc_clean) / "blender.exe"
                                key_norm = os.path.normcase(os.path.abspath(str(exe)))
                                if key_norm not in seen and exe.is_file():
                                    seen.add(key_norm)
                                    found.append(exe)
                        except OSError:
                            continue
            except OSError:
                continue

    found.sort(key=_path_version_sort_key, reverse=True)
    return found


def _iter_standard_blender_paths() -> List[Path]:
    """Return existing OS-standard Blender binary paths (newest first on Windows)."""
    found: List[Path] = []
    seen: set[str] = set()

    def _add_if_file(cand: Path) -> None:
        key_norm = os.path.normcase(os.path.abspath(str(cand)))
        if key_norm not in seen and cand.is_file():
            seen.add(key_norm)
            found.append(cand)

    if sys.platform == "win32":
        pf_roots: List[Path] = []
        for env_k, fallback in (
            ("ProgramFiles", r"C:\Program Files"),
            ("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ):
            val = os.environ.get(env_k) or fallback
            if val:
                pf_roots.append(Path(val) / "Blender Foundation")
        for bf_root in pf_roots:
            if not bf_root.is_dir():
                continue
            try:
                children = sorted(bf_root.glob("Blender *"), key=_path_version_sort_key, reverse=True)
            except OSError:
                continue
            for child in children:
                _add_if_file(child / "blender.exe")
    elif sys.platform == "darwin":
        _add_if_file(Path("/Applications/Blender.app/Contents/MacOS/Blender"))
    else:
        for cand_str in ("/usr/bin/blender", "/snap/bin/blender", "/usr/local/bin/blender"):
            _add_if_file(Path(cand_str))

    return found


def _probe_blender_executable(exe_path: str, source: str) -> Optional[Dict[str, Any]]:
    """Run ``[exe_path, '--version']`` safely (`shell=False`, timeout=15) and parse version metadata."""
    try:
        res = subprocess.run(
            [exe_path, "--version"],
            shell=False,
            timeout=15,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    vt = parse_blender_version(res.stdout or "")
    if vt is None:
        vt = parse_blender_version(res.stderr or "")
    if vt is None:
        return None
    supported = (vt[0], vt[1]) >= MIN_BLENDER_VERSION
    return {
        "available": True,
        "path": exe_path,
        "version": f"{vt[0]}.{vt[1]}.{vt[2]}",
        "version_tuple": [vt[0], vt[1], vt[2]],
        "supported": supported,
        "recommended_backend": "blender" if supported else "python_25d",
        "source": source,
    }


def detect_blender(explicit_path: Optional[str | Path] = None) -> Dict[str, Any]:
    """Auto-detect an optional Blender ``>= 4.2`` installation without requiring Blender to exist.

    Search order:
      1. ``explicit_path`` (if provided; probed exclusively when non-empty)
      2. ``BLENDER_CLI`` environment variable
      3. ``shutil.which("blender")``
      4. Windows Uninstall Registry (gracefully skipped off Windows)
      5. OS standard installation paths
    """
    if explicit_path is not None and str(explicit_path).strip():
        exp_str = str(explicit_path).strip()
        probed = _probe_blender_executable(exp_str, "explicit")
        if probed is not None:
            return probed
        return {
            "available": False,
            "path": None,
            "version": None,
            "version_tuple": None,
            "supported": False,
            "recommended_backend": "python_25d",
            "source": "explicit",
        }

    candidates: List[Tuple[str, str]] = []
    seen: set[str] = set()

    def _queue(raw_p: Optional[str | Path], src: str) -> None:
        if raw_p is None:
            return
        s = str(raw_p).strip()
        if not s:
            return
        key = os.path.normcase(s)
        if key not in seen:
            seen.add(key)
            candidates.append((s, src))

    _queue(os.environ.get("BLENDER_CLI"), "env:BLENDER_CLI")
    _queue(shutil.which("blender"), "path")
    for p in _iter_windows_registry_blender_paths():
        _queue(p, "windows_registry")
    for p in _iter_standard_blender_paths():
        _queue(p, "standard_path")

    first_unsupported: Optional[Dict[str, Any]] = None
    for cand_path, src in candidates:
        probed = _probe_blender_executable(cand_path, src)
        if probed is None:
            continue
        if probed["supported"]:
            return probed
        if first_unsupported is None:
            first_unsupported = probed

    if first_unsupported is not None:
        return first_unsupported

    return {
        "available": False,
        "path": None,
        "version": None,
        "version_tuple": None,
        "supported": False,
        "recommended_backend": "python_25d",
        "source": "none",
    }


def build_blender_argv(
    blender_exe: str | Path,
    script_path: str | Path,
    extra_args: Sequence[str],
) -> List[str]:
    """Construct a safe headless Blender argv list (`shell=False`) enforcing factory startup and no autoexec."""
    exe_s = str(blender_exe).strip() if blender_exe is not None else ""
    scr_s = str(script_path).strip() if script_path is not None else ""
    if not exe_s or "\x00" in exe_s:
        raise BlenderBridgeError(
            f"invalid-spec-field: blender_exe must be a non-empty path without NUL bytes, got {blender_exe!r}",
            code="invalid-spec-field",
        )
    if not scr_s or "\x00" in scr_s:
        raise BlenderBridgeError(
            f"invalid-spec-field: script_path must be a non-empty path without NUL bytes, got {script_path!r}",
            code="invalid-spec-field",
        )
    cleaned_extra: List[str] = []
    for idx, arg in enumerate(extra_args):
        if not isinstance(arg, str) or "\x00" in arg:
            raise BlenderBridgeError(
                f"invalid-spec-field: extra_args[{idx}] must be a string without NUL bytes",
                code="invalid-spec-field",
            )
        cleaned_extra.append(arg)
    return [
        exe_s,
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "1",
        "--python",
        scr_s,
        "--",
        *cleaned_extra,
    ]


# ---------------------------------------------------------------------------
# Blender Normal Normalization & Interior-Only Selective Pixel Outline
# ---------------------------------------------------------------------------


def normalize_blender_normal_rgba(
    raw_normal_rgba: np.ndarray,
    diffuse_alpha_mask: np.ndarray,
    *,
    y_convention: str = "opengl",
) -> np.ndarray:
    """Normalize a raw Blender ``view_transform='Raw'`` normal RGBA image to exact Pixelsmith parity.

    Fixes live-verified Blender 5.3.1 behavior where transparent background renders as ``(0, 0, 0, 0)``
    by initializing all transparent pixels to ``TRANSPARENT_NORMAL_RGBA = (128, 128, 255, 0)``,
    snapping opaque alpha to ``255``, clamping opaque ``B >= 128`` (``+Z`` hemisphere), and
    applying ``G = 255 - G`` on opaque pixels when ``y_convention == "directx"``.
    """
    try:
        conv = normalize_y_convention(y_convention)
    except ValueError as exc:
        raise BlenderBridgeError(str(exc), code="invalid-spec-field") from exc

    raw = np.asarray(raw_normal_rgba, dtype=np.uint8)
    mask = np.asarray(diffuse_alpha_mask, dtype=bool)
    if raw.ndim != 3 or raw.shape[2] != 4:
        raise BlenderBridgeError(
            f"invalid-spec-field: raw_normal_rgba must have shape (H, W, 4), got {raw.shape}",
            code="invalid-spec-field",
        )
    if mask.ndim != 2 or mask.shape != raw.shape[:2]:
        raise BlenderBridgeError(
            f"grid-dimension-mismatch: diffuse_alpha_mask shape {mask.shape} != normal shape {raw.shape[:2]}",
            code="grid-dimension-mismatch",
        )

    h, w = mask.shape
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., 0] = TRANSPARENT_NORMAL_RGBA[0]
    out[..., 1] = TRANSPARENT_NORMAL_RGBA[1]
    out[..., 2] = TRANSPARENT_NORMAL_RGBA[2]
    out[..., 3] = TRANSPARENT_NORMAL_RGBA[3]

    if not mask.any():
        return out

    empty_raw = mask & (raw[..., 0] == 0) & (raw[..., 1] == 0) & (raw[..., 2] == 0) & (raw[..., 3] == 0)
    valid_raw = mask & (~empty_raw)
    if valid_raw.any():
        r = raw[..., 0]
        g = (np.uint8(255) - raw[..., 1]) if conv == "directx" else raw[..., 1]
        b = np.maximum(raw[..., 2], np.uint8(128))
        out[valid_raw, 0] = r[valid_raw]
        out[valid_raw, 1] = g[valid_raw]
        out[valid_raw, 2] = b[valid_raw]
        out[valid_raw, 3] = 255
    if empty_raw.any():
        out[empty_raw, 0] = FLAT_NORMAL_RGBA[0]
        out[empty_raw, 1] = FLAT_NORMAL_RGBA[1]
        out[empty_raw, 2] = FLAT_NORMAL_RGBA[2]
        out[empty_raw, 3] = FLAT_NORMAL_RGBA[3]
    return out


def _apply_seamless_joint_continuity_pass(
    c_grid_pre_outline: np.ndarray,
    p_grid: np.ndarray,
    norm_rgba: np.ndarray,
    palette_rgb: Sequence[RGB],
    *,
    y_convention: str = "opengl",
    joint_shading: str = "seamless",
) -> None:
    """Smooth compatible tangent normals in place across same-material joints (normal-only mutation).

    Runs strictly pre-outline and pre-hole-fill (`C3`). Enforces Lab chroma/lightness and 55-degree
    normal-angle gating on every 3x3 neighbor pair with zero unconditional same-Part-ID bypass (`B1`).
    """
    if not isinstance(joint_shading, str) or joint_shading not in BLENDER_JOINT_SHADING_MODES:
        raise BlenderBridgeError(
            f"invalid-spec-field: joint_shading must be one of {BLENDER_JOINT_SHADING_MODES}, got {joint_shading!r}",
            code="invalid-spec-field",
        )
    try:
        conv = normalize_y_convention(y_convention)
    except ValueError as exc:
        raise BlenderBridgeError(str(exc), code="invalid-spec-field") from exc
    if joint_shading == "articulated":
        return

    op = (c_grid_pre_outline >= 0) & (norm_rgba[..., 3] >= 128)
    if not op.any():
        return
    if not palette_rgb:
        raise BlenderBridgeError("invalid-spec-field: palette_rgb must be non-empty", code="invalid-spec-field")

    h, w = op.shape
    nx = (norm_rgba[..., 0].astype(np.float32) / 255.0) * 2.0 - 1.0
    ny = (norm_rgba[..., 1].astype(np.float32) / 255.0) * 2.0 - 1.0
    if conv == "directx":
        ny = -ny
    nz = (norm_rgba[..., 2].astype(np.float32) / 255.0) * 2.0 - 1.0

    mag = np.sqrt(nx * nx + ny * ny + nz * nz)
    valid_n = mag > 1e-6
    inv_mag = np.where(valid_n, 1.0 / np.where(valid_n, mag, 1.0), 0.0).astype(np.float32)
    nx = np.where(op & valid_n, nx * inv_mag, 0.0).astype(np.float32)
    ny = np.where(op & valid_n, ny * inv_mag, 0.0).astype(np.float32)
    nz = np.where(op & valid_n, nz * inv_mag, 1.0).astype(np.float32)

    pal_arr = np.asarray(palette_rgb, dtype=np.uint8).reshape(-1, 3)
    pal_lab = srgb_to_lab(pal_arr).astype(np.float32)
    safe_idx = np.clip(c_grid_pre_outline, 0, len(pal_lab) - 1)
    pix_lab = pal_lab[safe_idx]
    l_map = pix_lab[..., 0]
    a_map = pix_lab[..., 1]
    b_map = pix_lab[..., 2]

    sx = np.where(op, 2.0 * nx, 0.0).astype(np.float32)
    sy = np.where(op, 2.0 * ny, 0.0).astype(np.float32)
    sz = np.where(op, 2.0 * nz, 0.0).astype(np.float32)
    has_diff = np.zeros((h, w), dtype=bool)
    cos_max = math.cos(math.radians(55.0))

    offsets = (
        (-1, 0, 1.0),
        (1, 0, 1.0),
        (0, -1, 1.0),
        (0, 1, 1.0),
        (-1, -1, 0.5),
        (-1, 1, 0.5),
        (1, -1, 0.5),
        (1, 1, 0.5),
    )
    for dy, dx, wt in offsets:
        y0c = max(0, -dy)
        y1c = h - max(0, dy)
        x0c = max(0, -dx)
        x1c = w - max(0, dx)
        if y1c <= y0c or x1c <= x0c:
            continue
        sl_c = (slice(y0c, y1c), slice(x0c, x1c))
        sl_n = (slice(y0c + dy, y1c + dy), slice(x0c + dx, x1c + dx))

        nx_n, ny_n, nz_n = nx[sl_n], ny[sl_n], nz[sl_n]
        dot_n = nx[sl_c] * nx_n + ny[sl_c] * ny_n + nz[sl_c] * nz_n
        da = a_map[sl_n] - a_map[sl_c]
        db = b_map[sl_n] - b_map[sl_c]
        dl = l_map[sl_n] - l_map[sl_c]
        same_part = (p_grid[sl_c] >= 0) & (p_grid[sl_c] == p_grid[sl_n])
        l_cap = np.where(same_part, 24.0, 18.0)

        compat = (
            op[sl_c]
            & op[sl_n]
            & (dot_n >= cos_max)
            & (np.hypot(da, db) <= 16.0)
            & (np.abs(dl) <= l_cap)
        )
        if not compat.any():
            continue

        raw_c = norm_rgba[sl_c]
        raw_n = norm_rgba[sl_n]
        diff_rgb = (
            (raw_n[..., 0] != raw_c[..., 0])
            | (raw_n[..., 1] != raw_c[..., 1])
            | (raw_n[..., 2] != raw_c[..., 2])
        )
        has_diff[sl_c] |= compat & diff_rgb

        w_mask = np.where(compat, wt, 0.0).astype(np.float32)
        sx[sl_c] += w_mask * nx_n
        sy[sl_c] += w_mask * ny_n
        sz[sl_c] += w_mask * nz_n

    smag = np.sqrt(sx * sx + sy * sy + sz * sz)
    s_valid = op & (smag > 1e-6)
    s_inv = np.where(s_valid, 1.0 / np.where(s_valid, smag, 1.0), 0.0).astype(np.float32)
    rx = np.where(s_valid, sx * s_inv, nx)
    ry = np.where(s_valid, sy * s_inv, ny)
    rz = np.maximum(0.0, np.where(s_valid, sz * s_inv, nz)).astype(np.float32)

    rmag = np.sqrt(rx * rx + ry * ry + rz * rz)
    r_valid = op & (rmag > 1e-6)
    r_inv = np.where(r_valid, 1.0 / np.where(r_valid, rmag, 1.0), 0.0).astype(np.float32)
    rx = np.where(r_valid, rx * r_inv, 0.0)
    ry = np.where(r_valid, ry * r_inv, 0.0)
    rz = np.where(r_valid, rz * r_inv, 1.0)

    gy_vec = -ry if conv == "directx" else ry
    enc_r = np.rint(np.clip(rx * 0.5 + 0.5, 0.0, 1.0) * 255.0).astype(np.uint8)
    enc_g = np.rint(np.clip(gy_vec * 0.5 + 0.5, 0.0, 1.0) * 255.0).astype(np.uint8)
    enc_b = np.maximum(np.uint8(128), np.rint(np.clip(rz * 0.5 + 0.5, 0.0, 1.0) * 255.0).astype(np.uint8))

    write_mask = op & (has_diff | (norm_rgba[..., 3] != 255) | (norm_rgba[..., 2] < 128))
    if write_mask.any():
        norm_rgba[write_mask, 0] = enc_r[write_mask]
        norm_rgba[write_mask, 1] = enc_g[write_mask]
        norm_rgba[write_mask, 2] = enc_b[write_mask]
        norm_rgba[write_mask, 3] = 255


def _build_selective_outline_lut(palette_rgb: Sequence[RGB]) -> Tuple[np.ndarray, int]:
    """Compute a deterministic palette-index LUT mapping each color to a darker hue-family outline tone."""
    pal_arr = np.asarray(palette_rgb, dtype=np.uint8).reshape(-1, 3)
    pal_lab = srgb_to_lab(pal_arr)
    n_pal = len(pal_lab)
    darkest_idx = int(np.argmin(pal_lab[:, 0]))
    lut = np.arange(n_pal, dtype=np.int16)

    for c in range(n_pal):
        lc, ac, bc = float(pal_lab[c, 0]), float(pal_lab[c, 1]), float(pal_lab[c, 2])
        cands = [d for d in range(n_pal) if float(pal_lab[d, 0]) < lc - 4.0]
        if not cands:
            cands = [d for d in range(n_pal) if float(pal_lab[d, 0]) < lc - 1e-3]
        if not cands:
            lut[c] = np.int16(darkest_idx)
            continue

        l_target = max(float(pal_lab[darkest_idx, 0]), lc * 0.45)
        a_target = ac * 0.65
        b_target = bc * 0.65 - 6.0  # slight cool shift for pixel-art shadow ramp harmony
        chroma_c = math.hypot(ac, bc)

        best_d = cands[0]
        best_score = float("inf")
        for d in cands:
            ld, ad, bd = float(pal_lab[d, 0]), float(pal_lab[d, 1]), float(pal_lab[d, 2])
            chroma_d = math.hypot(ad, bd)
            hue_pen = 0.0
            if chroma_c >= 12.0 and chroma_d >= 12.0:
                cos_sim = (ac * ad + bc * bd) / (chroma_c * chroma_d)
                hue_pen = 20.0 * (1.0 - max(-1.0, min(1.0, cos_sim)))
            score = (
                1.2 * ((ld - l_target) ** 2)
                + 0.8 * ((ad - a_target) ** 2)
                + 0.8 * ((bd - b_target) ** 2)
                + (hue_pen ** 2)
            )
            if score < best_score:
                best_score = score
                best_d = d
        lut[c] = np.int16(best_d)

    return lut, darkest_idx


def apply_selective_pixel_outline(
    grid_data: np.ndarray,
    palette_rgb: Sequence[Tuple[int, int, int]],
    *,
    mode: str = "selective",
) -> np.ndarray:
    """Apply interior-only 1px boundary darkening (`opaque & adjacent_to_transparent`).

    NEVER adds exterior pixels, guaranteeing ``0px`` normal-alpha drift and ``0px`` downward
    expansion below ``ground_y``.
    """
    if not isinstance(mode, str) or mode not in BLENDER_OUTLINE_MODES:
        raise BlenderBridgeError(
            f"invalid-spec-field: outline mode must be one of {BLENDER_OUTLINE_MODES}, got {mode!r}",
            code="invalid-spec-field",
        )
    arr = np.asarray(grid_data, dtype=np.int16)
    if arr.ndim != 2:
        raise BlenderBridgeError(
            f"invalid-spec-field: grid_data must be 2D (H, W), got shape {arr.shape}",
            code="invalid-spec-field",
        )
    if not palette_rgb:
        raise BlenderBridgeError("invalid-spec-field: palette_rgb must be non-empty", code="invalid-spec-field")

    out = arr.copy()
    if mode == "lineless":
        return out

    op = out >= 0
    if not op.any():
        return out

    pad = np.pad(op, 1, mode="constant", constant_values=False)
    adj_transparent = (
        (~pad[:-2, 1:-1])
        | (~pad[2:, 1:-1])
        | (~pad[1:-1, :-2])
        | (~pad[1:-1, 2:])
    )
    boundary = op & adj_transparent
    if not boundary.any():
        return out

    lut, darkest_idx = _build_selective_outline_lut(palette_rgb)
    if mode == "single_color":
        out[boundary] = np.int16(darkest_idx)
        return out

    # mode == "selective"
    n_pal = len(lut)
    b_vals = np.clip(out[boundary], 0, n_pal - 1)
    out[boundary] = lut[b_vals]
    return out


# ---------------------------------------------------------------------------
# Internal Helpers for 4-Layer M2 Project Packaging
# ---------------------------------------------------------------------------


def _check_not_symlink(p: Path) -> None:
    if is_symlink_or_junction(p) or _anatomy_mod.is_symlink_or_junction(p):
        raise BlenderBridgeError(
            f"path-escapes-trusted-root: symlink/junction {p}",
            code="path-escapes-trusted-root",
        )


def _validate_out_dir_contained(out_p: Path, workspace_root: Optional[Path]) -> Optional[Path]:
    """Validate `out_p` without walking above `workspace_root` (macOS `/var` -> `/private/var` safe)."""
    raw = os.fspath(out_p)
    if not raw or "\x00" in raw:
        raise BlenderBridgeError(f"invalid-relative-path: invalid path {out_p!r}", code="invalid-relative-path")
    out_abs = Path(os.path.abspath(out_p))
    _check_not_symlink(out_abs)
    if out_abs.exists() and not out_abs.is_dir():
        raise BlenderBridgeError(
            f"invalid-relative-path: out_dir {out_p} exists and is not a directory",
            code="invalid-relative-path",
        )

    if workspace_root is not None:
        wr_raw = os.fspath(workspace_root)
        if not wr_raw or "\x00" in wr_raw:
            raise BlenderBridgeError(
                f"invalid-relative-path: invalid workspace_root {workspace_root!r}",
                code="invalid-relative-path",
            )
        _check_not_symlink(Path(workspace_root))
        w_root = establish_trusted_workspace_root(out_abs, workspace_root=workspace_root, err_cls=BlenderBridgeError)
        p0 = _longest_workspace_prefix(out_abs, w_root, BlenderBridgeError)
        walk = p0
        for seg in out_abs.relative_to(p0).parts:
            walk = walk / seg
            _check_not_symlink(walk)
            if walk.exists():
                if not walk.is_dir():
                    raise BlenderBridgeError(
                        f"invalid-relative-path: non-directory component {walk}",
                        code="invalid-relative-path",
                    )
                if not walk.resolve(strict=True).is_relative_to(w_root):
                    raise BlenderBridgeError(
                        f"path-escapes-trusted-root: {walk} escapes workspace_root {w_root}",
                        code="path-escapes-trusted-root",
                    )
        if not out_abs.resolve(strict=False).is_relative_to(w_root):
            raise BlenderBridgeError(
                f"path-escapes-trusted-root: out_dir {out_p} escapes workspace_root {w_root}",
                code="path-escapes-trusted-root",
            )
        return w_root

    # workspace_root is None: never walk OS root prefixes above enclosing repo or deepest existing ancestor
    try:
        inferred_root = establish_trusted_workspace_root(out_abs, err_cls=BlenderBridgeError)
    except BlenderBridgeError as exc:
        if exc.code != "untrusted-workspace-root":
            raise
        inferred_root = None

    if inferred_root is not None:
        p0 = _longest_workspace_prefix(out_abs, inferred_root, BlenderBridgeError)
        walk = p0
        for seg in out_abs.relative_to(p0).parts:
            walk = walk / seg
            _check_not_symlink(walk)
            if walk.exists() and not walk.is_dir():
                raise BlenderBridgeError(
                    f"invalid-relative-path: non-directory component {walk}",
                    code="invalid-relative-path",
                )
    else:
        anc = out_abs
        while not anc.exists() and anc != anc.parent:
            anc = anc.parent
        _check_not_symlink(anc)
        walk = anc
        for seg in out_abs.relative_to(anc).parts:
            walk = walk / seg
            _check_not_symlink(walk)
    return None


def _guard_output_dir(dir_p: Path, w_root: Optional[Path]) -> None:
    """Verify `dir_p` is not a symlink/junction and remains inside `w_root` when set."""
    _check_not_symlink(dir_p)
    if dir_p.exists():
        if not dir_p.is_dir():
            raise BlenderBridgeError(
                f"invalid-relative-path: {dir_p} exists and is not a directory",
                code="invalid-relative-path",
            )
        if w_root is not None and not dir_p.resolve(strict=True).is_relative_to(w_root):
            raise BlenderBridgeError(
                f"path-escapes-trusted-root: {dir_p} escapes workspace_root {w_root}",
                code="path-escapes-trusted-root",
            )


def _guard_output_file(file_p: Path, w_root: Optional[Path]) -> None:
    """Verify `file_p` and its parent are not symlinks/junctions and remain contained in `w_root`."""
    _guard_output_dir(file_p.parent, w_root)
    _check_not_symlink(file_p)
    if file_p.exists():
        if file_p.is_dir():
            raise BlenderBridgeError(
                f"invalid-relative-path: output target {file_p} is a directory",
                code="invalid-relative-path",
            )
        if w_root is not None and not file_p.resolve(strict=True).is_relative_to(w_root):
            raise BlenderBridgeError(
                f"path-escapes-trusted-root: {file_p} escapes workspace_root {w_root}",
                code="path-escapes-trusted-root",
            )


def _write_guarded_bytes(file_p: Path, payload: bytes, w_root: Optional[Path]) -> Path:
    """Atomically write bytes to `file_p` after verifying parent and target are not symlinks/junctions."""
    _guard_output_file(file_p, w_root)
    file_p.parent.mkdir(parents=True, exist_ok=True)
    _guard_output_dir(file_p.parent, w_root)
    res_parent = file_p.parent.resolve(strict=True)
    if w_root is not None and not res_parent.is_relative_to(w_root):
        raise BlenderBridgeError(
            f"path-escapes-trusted-root: output parent {file_p.parent} escapes workspace_root {w_root}",
            code="path-escapes-trusted-root",
        )
    dst = res_parent / file_p.name
    _check_not_symlink(file_p)
    _check_not_symlink(dst)
    fd, tmp_name = tempfile.mkstemp(dir=str(res_parent), prefix=f".{file_p.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        _check_not_symlink(file_p)
        _check_not_symlink(dst)
        os.replace(tmp_path, dst)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return file_p


def _write_guarded_text(file_p: Path, text: str, w_root: Optional[Path]) -> Path:
    return _write_guarded_bytes(file_p, text.encode("utf-8"), w_root)


def _write_guarded_png(file_p: Path, rgba: np.ndarray, w_root: Optional[Path]) -> Path:
    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
    return _write_guarded_bytes(file_p, buf.getvalue(), w_root)


def _load_contained_palette(palette_spec: Any, w_root: Optional[Path]) -> List[RGB]:
    """Validate and load `palette_spec` with strict workspace containment and symlink rejection."""
    if not isinstance(palette_spec, str) or not palette_spec.strip():
        raise BlenderBridgeError(
            f"invalid-field-type: palette_spec must be a non-empty string, got {palette_spec!r}",
            code="invalid-field-type",
        )
    if "\x00" in palette_spec:
        raise BlenderBridgeError(
            f"invalid-relative-path: NUL byte in palette_spec {palette_spec!r}",
            code="invalid-relative-path",
        )
    spec_s = palette_spec.strip()

    # 1. Built-in preset name
    if spec_s.lower() in PRESETS:
        return load_palette(spec_s)

    # 2. Inline hex color list (parsed without any filesystem probing)
    if "/" not in spec_s and "\\" not in spec_s and ("," in spec_s or spec_s.startswith("#")):
        try:
            raw_colors = [parse_hex(tok) for tok in spec_s.split(",") if tok.strip()]
        except ValueError as exc:
            raise BlenderBridgeError(f"invalid-spec-field: {exc}", code="invalid-spec-field") from exc
        seen: set[RGB] = set()
        unique: List[RGB] = []
        for c in raw_colors:
            if c not in seen:
                seen.add(c)
                unique.append(c)
        if not unique:
            raise BlenderBridgeError(
                f"invalid-spec-field: palette_spec {spec_s!r} contains no colors",
                code="invalid-spec-field",
            )
        if len(unique) > MAX_COLORS:
            raise BlenderBridgeError(
                f"invalid-spec-field: palette has {len(unique)} colors; the maximum is {MAX_COLORS}",
                code="invalid-spec-field",
            )
        return unique

    # 3. File path candidate — strictly validated for containment & zero symlinks before reading
    cand_p = Path(spec_s)
    cand_abs = Path(os.path.abspath(cand_p))
    if w_root is not None:
        p0 = _longest_workspace_prefix(cand_abs.parent, w_root, BlenderBridgeError)
        walk = p0
        for seg in cand_abs.parent.relative_to(p0).parts:
            walk = walk / seg
            _check_not_symlink(walk)
        _check_not_symlink(cand_p)
        _check_not_symlink(cand_abs)
        res_entry, _res_dir = verify_entry_contained(cand_p, w_root, err_cls=BlenderBridgeError)
        try:
            return load_palette(str(res_entry))
        except (ValueError, OSError) as exc:
            raise BlenderBridgeError(f"invalid-spec-field: {exc}", code="invalid-spec-field") from exc

    _check_not_symlink(cand_p)
    _check_not_symlink(cand_abs)
    if not cand_abs.exists():
        raise BlenderBridgeError(
            f"invalid-spec-field: unknown palette {spec_s!r}",
            code="invalid-spec-field",
        )
    if not cand_abs.is_file():
        raise BlenderBridgeError(
            f"invalid-spec-field: palette_spec {spec_s!r} is not a regular file",
            code="invalid-spec-field",
        )
    try:
        return load_palette(str(cand_abs))
    except (ValueError, OSError) as exc:
        raise BlenderBridgeError(f"invalid-spec-field: {exc}", code="invalid-spec-field") from exc


def _standalone_workspace_fallback(entry_file: Path) -> Path:
    try:
        return establish_trusted_workspace_root(entry_file, err_cls=BlenderBridgeError)
    except BlenderBridgeError as exc:
        if exc.code != "untrusted-workspace-root":
            raise
        return Path(os.path.abspath(entry_file)).parent.resolve(strict=True)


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


def _slugify(val: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_]+", "_", val.strip().lower()).strip("_")
    return slug or "clip"


def _map_partid_frame(
    partid_frame: np.ndarray,
    opaque: np.ndarray,
    legend_rgb: np.ndarray,
) -> np.ndarray:
    """Map an RGBA/RGB Part-ID render pass onto integer part indices ``0..P-1`` on ``opaque`` pixels."""
    h, w = opaque.shape
    p_grid = np.full((h, w), PART_NONE, dtype=np.int16)
    if not opaque.any():
        return p_grid
    if len(legend_rgb) == 1:
        p_grid[opaque] = 0
        return p_grid

    rgb = partid_frame[..., :3]
    has_alpha = partid_frame.shape[2] == 4
    labeled_mask = opaque & (partid_frame[..., 3] >= 128) if has_alpha else opaque
    if not labeled_mask.any():
        labeled_mask = opaque

    pix = rgb[labeled_mask].astype(np.int64)
    packed = (pix[:, 0] << 16) | (pix[:, 1] << 8) | pix[:, 2]
    uniq, inverse = np.unique(packed, return_inverse=True)
    uniq_rgb = np.stack([(uniq >> 16) & 255, (uniq >> 8) & 255, uniq & 255], axis=-1).astype(np.int32)
    d2 = ((uniq_rgb[:, None, :] - legend_rgb[None, :, :]) ** 2).sum(axis=-1)
    best = d2.argmin(axis=1).astype(np.int16)
    p_grid[labeled_mask] = best[inverse]

    # Fill any opaque pixels whose partid alpha was transparent from nearest labeled neighbor
    missing = opaque & (p_grid < 0)
    if missing.any():
        q: deque[Tuple[int, int]] = deque()
        ly, lx = np.nonzero(labeled_mask)
        for py, px in zip(ly.tolist(), lx.tolist()):
            q.append((py, px))
        while q and missing.any():
            cy, cx = q.popleft()
            pid_val = int(p_grid[cy, cx])
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and bool(missing[ny, nx]):
                    p_grid[ny, nx] = np.int16(pid_val)
                    missing[ny, nx] = False
                    q.append((ny, nx))
        if missing.any():
            p_grid[missing] = 0

    return p_grid


def _fill_enclosed_part_holes(
    c_grid: np.ndarray,
    p_grid: np.ndarray,
    norm_rgba: np.ndarray,
    n_body_parts: int,
) -> None:
    """Fill enclosed Part-ID holes (small transparent pinholes & enclosed foreign-part specks) in place.

    Eliminates `new-part-hole` while keeping diffuse/normal alpha parity exact.
    """
    h, w = c_grid.shape
    for _pass in range(4):
        changed = False
        areas = [(int((p_grid == pidx).sum()), pidx) for pidx in range(n_body_parts)]
        areas.sort(reverse=True)
        for area_p, pidx in areas:
            if area_p < 8:
                continue
            holes = _extract_enclosed_holes(p_grid == pidx, 8)
            if not holes:
                continue
            for hole in holes:
                hole_pts = sorted(hole)
                trans_pts = [(hx, hy) for hx, hy in hole_pts if int(c_grid[hy, hx]) < 0]
                opaque_pts = [(hx, hy) for hx, hy in hole_pts if int(c_grid[hy, hx]) >= 0]
                if len(trans_pts) > 16:
                    continue
                for hx, hy in trans_pts:
                    counts: Dict[int, int] = {}
                    neigh_norm: Optional[np.ndarray] = None
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if dy == 0 and dx == 0:
                                continue
                            nx, ny = hx + dx, hy + dy
                            if 0 <= nx < w and 0 <= ny < h and int(p_grid[ny, nx]) == pidx and int(c_grid[ny, nx]) >= 0:
                                col = int(c_grid[ny, nx])
                                counts[col] = counts.get(col, 0) + 1
                                if neigh_norm is None:
                                    neigh_norm = norm_rgba[ny, nx].copy()
                    if counts:
                        best_c = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
                        c_grid[hy, hx] = np.int16(best_c)
                        p_grid[hy, hx] = np.int16(pidx)
                        norm_rgba[hy, hx] = neigh_norm if neigh_norm is not None else FLAT_NORMAL_RGBA
                        changed = True
                if opaque_pts:
                    for hx, hy in opaque_pts:
                        if int(p_grid[hy, hx]) != pidx:
                            p_grid[hy, hx] = np.int16(pidx)
                            changed = True
        if not changed:
            break


def _cleanup_interior_1px_orphans(c_grid: np.ndarray, p_grid: np.ndarray) -> None:
    """Replace isolated 1px color specks (zero same-color 8-neighbors) with majority 8-neighbor color.

    Strictly preserves silhouette (`c_grid >= 0`) and continuous outline edges (`0px` normal drift).
    """
    h, w = c_grid.shape
    op = c_grid >= 0
    if not op.any() or h < 3 or w < 3:
        return
    for _pass in range(2):
        pad = np.pad(c_grid, 1, constant_values=-999)
        same = np.zeros_like(op)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                same |= pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w] == c_grid
        orphans = op & (~same)
        if not orphans.any():
            break
        ys, xs = np.nonzero(orphans)
        for py, px in zip(ys.tolist(), xs.tolist()):
            pid = int(p_grid[py, px])
            counts: Dict[int, int] = {}
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dy == 0 and dx == 0:
                        continue
                    nx, ny = px + dx, py + dy
                    if 0 <= nx < w and 0 <= ny < h and int(p_grid[ny, nx]) == pid and int(c_grid[ny, nx]) >= 0:
                        col = int(c_grid[ny, nx])
                        counts[col] = counts.get(col, 0) + 1
            if not counts:
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dy == 0 and dx == 0:
                            continue
                        nx, ny = px + dx, py + dy
                        if 0 <= nx < w and 0 <= ny < h and int(c_grid[ny, nx]) >= 0:
                            col = int(c_grid[ny, nx])
                            counts[col] = counts.get(col, 0) + 1
            if counts:
                c_grid[py, px] = np.int16(max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0])


def _mask_to_horizontal_runs(mask: np.ndarray) -> List[Tuple[int, int, int]]:
    """Decompose a 2D boolean mask into exact horizontal `(x, y, width)` runs."""
    runs: List[Tuple[int, int, int]] = []
    h, w = mask.shape
    ys_nonempty = np.nonzero(mask.any(axis=1))[0]
    for y_val in ys_nonempty.tolist():
        row = mask[y_val]
        x = 0
        while x < w:
            if row[x]:
                x0 = x
                while x < w and row[x]:
                    x += 1
                runs.append((x0, y_val, x - x0))
            else:
                x += 1
    return runs


def _build_cohesive_part_ramps(
    pal_rgb: Sequence[RGB],
    archetype: str,
    limb_names: Sequence[str],
) -> Tuple[Dict[str, List[List[int]]], List[List[int]], List[List[int]]]:
    """Select strictly hue-cohesive CIE Lab material ramps per part (zero multi-hue camo mixing)."""
    n_pal = len(pal_rgb)
    pal_arr = np.asarray(pal_rgb, dtype=np.uint8).reshape(-1, 3)
    lab = srgb_to_lab(pal_arr)
    L_vals = lab[:, 0]
    a_vals = lab[:, 1]
    b_vals = lab[:, 2]
    C_vals = np.hypot(a_vals, b_vals)
    H_vals = (np.degrees(np.arctan2(b_vals, a_vals)) + 360.0) % 360.0

    order_all = sorted(range(n_pal), key=lambda idx: (float(L_vals[idx]), idx))
    dark_idx = order_all[0]

    def _finalize_family(idxs: Sequence[int], *, target_len: int = 4, prefer_bright: bool = True) -> List[int]:
        uniq = sorted(set(idxs), key=lambda i: (float(L_vals[i]), i))
        if dark_idx not in uniq:
            uniq = [dark_idx, *uniq]
        if len(uniq) < min(target_len, n_pal):
            ref_a = float(np.mean([a_vals[i] for i in uniq]))
            ref_b = float(np.mean([b_vals[i] for i in uniq]))
            cands = [i for i in order_all if i not in uniq]
            cands.sort(key=lambda i: (math.hypot(float(a_vals[i]) - ref_a, float(b_vals[i]) - ref_b), abs(float(L_vals[i]) - 50.0)))
            for ci in cands:
                uniq.append(ci)
                if len(uniq) >= min(target_len, n_pal):
                    break
            uniq.sort(key=lambda i: (float(L_vals[i]), i))
        if not prefer_bright and len(uniq) > target_len:
            uniq = uniq[:target_len]
        elif len(uniq) > target_len:
            picks = [
                min(len(uniq) - 1, int(round(k * (len(uniq) - 1) / float(target_len - 1))))
                for k in range(target_len)
            ]
            uniq = sorted({uniq[p] for p in picks}, key=lambda i: (float(L_vals[i]), i))
        return uniq

    neutral_idxs = [i for i in order_all if float(C_vals[i]) <= 20.0]
    blue_idxs = [i for i in order_all if float(C_vals[i]) > 14.0 and 230.0 <= float(H_vals[i]) <= 315.0]
    warm_idxs = [i for i in order_all if float(C_vals[i]) > 14.0 and (float(H_vals[i]) <= 95.0 or float(H_vals[i]) >= 315.0)]
    green_idxs = [i for i in order_all if float(C_vals[i]) > 14.0 and 95.0 < float(H_vals[i]) < 230.0]

    steel_idxs = _finalize_family(neutral_idxs if len(neutral_idxs) >= 3 else order_all, target_len=5, prefer_bright=True)
    dark_slate_seed = [i for i in neutral_idxs if float(L_vals[i]) <= 62.0]
    dark_blue_seed = [i for i in blue_idxs if float(L_vals[i]) <= 45.0]
    back_slate_idxs = _finalize_family([*dark_slate_seed, *dark_blue_seed[:1]], target_len=4, prefer_bright=False)
    cobalt_idxs = _finalize_family(blue_idxs if len(blue_idxs) >= 3 else steel_idxs, target_len=5, prefer_bright=True)
    warm_family_idxs = _finalize_family(warm_idxs if len(warm_idxs) >= 3 else steel_idxs, target_len=5, prefer_bright=True)
    green_family_idxs = _finalize_family(green_idxs if len(green_idxs) >= 3 else steel_idxs, target_len=5, prefer_bright=True)

    def _to_rgbs(idxs: Sequence[int]) -> List[List[int]]:
        return [[int(pal_rgb[i][0]), int(pal_rgb[i][1]), int(pal_rgb[i][2])] for i in idxs]

    steel_rgb = _to_rgbs(steel_idxs)
    back_slate_rgb = _to_rgbs(back_slate_idxs)
    cobalt_rgb = _to_rgbs(cobalt_idxs)
    warm_rgb = _to_rgbs(warm_family_idxs)
    green_rgb = _to_rgbs(green_family_idxs)

    part_ramps: Dict[str, List[List[int]]] = {}
    if archetype == "slime_blob":
        part_ramps["torso"] = green_rgb
        part_ramps["head"] = green_rgb
        for ln in limb_names:
            part_ramps[ln] = green_rgb
    elif archetype == "quadruped":
        part_ramps["torso"] = warm_rgb
        part_ramps["head"] = warm_rgb
        for ln in limb_names:
            part_ramps[ln] = back_slate_rgb if ln.endswith("_l") else warm_rgb
    elif archetype == "heavy_boss":
        part_ramps["torso"] = warm_rgb
        part_ramps["head"] = steel_rgb
        for ln in limb_names:
            part_ramps[ln] = back_slate_rgb if ln.endswith("_l") else steel_rgb
    else:
        part_ramps["torso"] = steel_rgb
        part_ramps["head"] = steel_rgb
        for ln in limb_names:
            if ln.endswith("_l"):
                part_ramps[ln] = back_slate_rgb
            elif ln.startswith("foot"):
                part_ramps[ln] = steel_rgb
            else:
                part_ramps[ln] = steel_rgb

    return part_ramps, steel_rgb, warm_rgb


def _mask_bbox(mask: np.ndarray) -> List[int]:
    if not mask.any():
        return [0, 0, 0, 0]
    ys, xs = np.nonzero(mask)
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    return [x0, y0, x1 - x0 + 1, y1 - y0 + 1]


def _fallback_frame_anchors(mask: np.ndarray, bbox: Sequence[int]) -> Dict[str, Dict[str, Any]]:
    if not mask.any():
        return {
            name: {"x": 0.0, "y": 0.0, "visible": False}
            for name in ("torso_center", "head", "weapon_tip", "foot_l", "foot_r")
        }
    ys, xs = np.nonzero(mask)
    cx = round(float(xs.mean()), 2)
    cy = round(float(ys.mean()), 2)
    x0, y0, bw, bh = (int(v) for v in bbox)
    x1 = x0 + max(0, bw - 1)
    y1 = y0 + max(0, bh - 1)
    return {
        "torso_center": {"x": cx, "y": cy, "visible": True},
        "head": {"x": cx, "y": round(y0 + 0.20 * max(1, y1 - y0), 2), "visible": True},
        "weapon_tip": {"x": float(x1), "y": round(y0 + 0.45 * max(1, y1 - y0), 2), "visible": True},
        "foot_l": {"x": round(x0 + 0.25 * max(1, x1 - x0), 2), "y": float(y1), "visible": True},
        "foot_r": {"x": round(x0 + 0.75 * max(1, x1 - x0), 2), "y": float(y1), "visible": True},
    }


def _extract_raw_frame_points(raw_anchors: Dict[str, Any], frame_ids: Sequence[str]) -> Dict[str, Optional[Dict[str, Any]]]:
    """Validate and extract per-frame anchor point dicts from `raw_anchors` without mutating inputs."""
    check_no_approval_keys(raw_anchors, err_cls=BlenderBridgeError)
    if not isinstance(raw_anchors, dict):
        raise BlenderBridgeError("invalid-field-type: raw_anchors must be a dict", code="invalid-field-type")

    if "schema" in raw_anchors:
        check_closed_keys(
            raw_anchors,
            {"schema", "frames"},
            {"source_backend", "canvas_size", "ground_y"},
            "raw_anchors",
            err_cls=BlenderBridgeError,
        )
        if raw_anchors["schema"] != ANCHORS_SCHEMA:
            raise BlenderBridgeError(
                f"invalid-spec-field: raw_anchors.schema must be {ANCHORS_SCHEMA!r}, got {raw_anchors['schema']!r}",
                code="invalid-spec-field",
            )

    if "frames" in raw_anchors:
        if "schema" not in raw_anchors:
            check_closed_keys(
                raw_anchors,
                {"frames"},
                {"source_backend", "canvas_size", "ground_y"},
                "raw_anchors",
                err_cls=BlenderBridgeError,
            )
        frames_src = raw_anchors["frames"]
        if not isinstance(frames_src, dict):
            raise BlenderBridgeError("invalid-field-type: raw_anchors.frames must be a dict", code="invalid-field-type")
        unknown_fids = sorted(set(frames_src.keys()) - set(frame_ids))
        if unknown_fids:
            raise BlenderBridgeError(
                f"invalid-spec-field: raw_anchors.frames contains unknown frame id(s) {unknown_fids}",
                code="invalid-spec-field",
            )
    else:
        unknown_top = sorted(set(raw_anchors.keys()) - set(frame_ids))
        if unknown_top:
            raise BlenderBridgeError(
                f"unknown-schema-field: raw_anchors contains unknown key(s) {unknown_top}",
                code="unknown-schema-field",
            )
        frames_src = raw_anchors

    extracted: Dict[str, Optional[Dict[str, Any]]] = {}
    for fid in frame_ids:
        entry = frames_src.get(fid)
        if entry is None:
            extracted[fid] = None
            continue
        if not isinstance(entry, dict):
            raise BlenderBridgeError(
                f"invalid-field-type: raw_anchors[{fid!r}] must be an object",
                code="invalid-field-type",
            )
        if "points" in entry:
            check_closed_keys(entry, {"points"}, {"bbox"}, f"raw_anchors.{fid}", err_cls=BlenderBridgeError)
            pts_raw = entry["points"]
        else:
            pts_raw = entry
        if not isinstance(pts_raw, dict):
            raise BlenderBridgeError(
                f"invalid-field-type: raw_anchors.{fid}.points must be an object",
                code="invalid-field-type",
            )
        pts_copy: Dict[str, Any] = {}
        for pname, pobj in pts_raw.items():
            if isinstance(pobj, Mapping):
                pdict = dict(pobj)
                check_closed_keys(
                    pdict,
                    {"x", "y"},
                    {"vx", "vy", "z_layer", "visible"},
                    f"raw_anchors.{fid}.points.{pname}",
                    err_cls=BlenderBridgeError,
                )
                for ck in ("x", "y"):
                    if not is_num_strict(pdict[ck]) or not math.isfinite(float(pdict[ck])):
                        raise BlenderBridgeError(
                            f"invalid-field-type: raw_anchors.{fid}.points.{pname}.{ck} must be a finite number",
                            code="invalid-field-type",
                        )
                pdict.pop("vx", None)
                pdict.pop("vy", None)
                pts_copy[str(pname)] = pdict
            elif isinstance(pobj, (tuple, list)) and len(pobj) == 2:
                if not all(is_num_strict(v) and math.isfinite(float(v)) for v in pobj):
                    raise BlenderBridgeError(
                        f"invalid-field-type: raw_anchors.{fid}.points.{pname} coords must be finite numbers",
                        code="invalid-field-type",
                    )
                pts_copy[str(pname)] = {"x": float(pobj[0]), "y": float(pobj[1])}
            else:
                raise BlenderBridgeError(
                    f"invalid-field-type: raw_anchors.{fid}.points.{pname} must be object or (x, y)",
                    code="invalid-field-type",
                )
        extracted[fid] = pts_copy
    return extracted


def _assign_beat_phases(action_cls: str, frame_ids: Sequence[str]) -> List[Dict[str, Any]]:
    if action_cls in ("idle", "stoic_cast"):
        phase_cycle = ["neutral", "inhale", "peak", "exhale", "settle"]
    elif action_cls == "power_up":
        phase_cycle = ["neutral", "anticipation", "inhale", "peak", "exhale", "settle"]
    elif action_cls in ("walk", "run"):
        phase_cycle = ["contact", "down", "passing", "up"]
    elif action_cls == "jump":
        phase_cycle = ["takeoff", "up", "apex", "fall", "land", "recovery"]
    else:
        phase_cycle = ["neutral", "anticipation", "strike", "follow_through", "recovery"]

    n = len(frame_ids)
    beats: List[Dict[str, Any]] = []
    for k, fid in enumerate(frame_ids):
        if k == 0:
            ph = phase_cycle[0]
        elif n <= len(phase_cycle):
            ph = phase_cycle[min(k, len(phase_cycle) - 1)]
        else:
            frac = k / float(max(1, n - 1))
            idx_p = min(len(phase_cycle) - 1, int(round(frac * (len(phase_cycle) - 1))))
            ph = phase_cycle[idx_p]
        if ph not in V1_PHASES:
            ph = "neutral"
        beats.append({"frame_id": fid, "phase": ph, "intent": f"{action_cls} {ph}"})
    return beats


# ---------------------------------------------------------------------------
# 4-Layer M2 Project Quantizer & Packager
# ---------------------------------------------------------------------------


def quantize_blender_passes_to_m2_project(
    *,
    diffuse_frames: Sequence[np.ndarray],
    normal_frames: Sequence[np.ndarray],
    partid_frames: Sequence[np.ndarray],
    part_id_legend: Mapping[str, Tuple[int, int, int]],
    raw_anchors: Dict[str, Any],
    palette_spec: str,
    outline_mode: str = "selective",
    form_mode: str = "volumetric_2d",
    joint_shading: str = "seamless",
    ground_y: int,
    action: str,
    out_dir: Path,
    durations_ms: Sequence[int],
    normal_maps: bool = True,
    normal_y_convention: str = "opengl",
    workspace_root: Optional[Path] = None,
    spec_name: Optional[str] = None,
    loop: Optional[bool] = None,
) -> Dict[str, Any]:
    """Quantize 3-pass Blender renders into a complete, gate-ready 4-layer M2 Pixelsmith project.

    Pure Python (zero Blender dependency):
      1. Vectorized CIE Lab palette quantization (`alpha >= 128` opaque, `< 128` transparent).
      2. Interior-only selective pixel outline (`0px` normal-alpha drift & `0px` floor sink).
      3. Part-ID RGB-to-semantic-part mapping (supports 1-part single-mesh and multi-part rigs).
      4. Raw normal RGBA normalization (`(0,0,0,0) -> (128,128,255,0)`, `+Z` clamp, optional DirectX Y-flip).
      5. Asymmetric fixed-floor clamping (`clamp_grid_to_ground_y`) synced across diffuse, part-ID,
         segment, normal RGBA, AND `raw_anchors` per-frame `y` coordinates.
      6. Emits 4 clean un-holed layers (`vfx_back`, `body`, `detail_overlay`, `vfx_front`),
         exact M2 frame patches, `anchors.json`, `spec.json`, `visual_plan.json`, `choreography.json`,
         `motion_plan.json`, `anatomy.lock.json`, and dual-keyed `normals/normal_cache.json`.
    """
    # 1. Validate closed scalar options
    if not isinstance(outline_mode, str) or outline_mode not in BLENDER_OUTLINE_MODES:
        raise BlenderBridgeError(
            f"invalid-spec-field: outline_mode must be one of {BLENDER_OUTLINE_MODES}, got {outline_mode!r}",
            code="invalid-spec-field",
        )
    if not isinstance(form_mode, str) or form_mode not in BLENDER_FORM_MODES:
        raise BlenderBridgeError(
            f"invalid-spec-field: form_mode must be one of {BLENDER_FORM_MODES}, got {form_mode!r}",
            code="invalid-spec-field",
        )
    if not isinstance(joint_shading, str) or joint_shading not in BLENDER_JOINT_SHADING_MODES:
        raise BlenderBridgeError(
            f"invalid-spec-field: joint_shading must be one of {BLENDER_JOINT_SHADING_MODES}, got {joint_shading!r}",
            code="invalid-spec-field",
        )
    try:
        norm_conv = normalize_y_convention(normal_y_convention)
    except ValueError as exc:
        raise BlenderBridgeError(str(exc), code="invalid-spec-field") from exc
    if not isinstance(action, str) or not action.strip():
        raise BlenderBridgeError("invalid-field-type: action must be a non-empty string", code="invalid-field-type")

    # 2. Validate sequences & frame geometry
    n_frames = len(diffuse_frames)
    if n_frames < 1:
        raise BlenderBridgeError("invalid-spec-field: diffuse_frames must be non-empty", code="invalid-spec-field")
    if len(normal_frames) != n_frames or len(partid_frames) != n_frames or len(durations_ms) != n_frames:
        raise BlenderBridgeError(
            f"invalid-spec-field: frame counts mismatch (diffuse={n_frames}, normal={len(normal_frames)}, "
            f"partid={len(partid_frames)}, durations={len(durations_ms)})",
            code="invalid-spec-field",
        )

    durations: List[int] = []
    for k, d_val in enumerate(durations_ms):
        if not is_int_strict(d_val) or int(d_val) < 1:
            raise BlenderBridgeError(
                f"invalid-field-type: durations_ms[{k}] must be an integer >= 1, got {d_val!r}",
                code="invalid-field-type",
            )
        durations.append(int(d_val))

    diff_arrs: List[np.ndarray] = []
    norm_raw_arrs: List[np.ndarray] = []
    pid_arrs: List[np.ndarray] = []
    h, w = 0, 0
    for k in range(n_frames):
        da = np.asarray(diffuse_frames[k], dtype=np.uint8)
        na = np.asarray(normal_frames[k], dtype=np.uint8)
        pa = np.asarray(partid_frames[k], dtype=np.uint8)
        if da.ndim != 3 or da.shape[2] != 4:
            raise BlenderBridgeError(
                f"invalid-spec-field: diffuse_frames[{k}] must have shape (H, W, 4), got {da.shape}",
                code="invalid-spec-field",
            )
        if na.ndim != 3 or na.shape[2] != 4:
            raise BlenderBridgeError(
                f"invalid-spec-field: normal_frames[{k}] must have shape (H, W, 4), got {na.shape}",
                code="invalid-spec-field",
            )
        if pa.ndim != 3 or pa.shape[2] not in (3, 4):
            raise BlenderBridgeError(
                f"invalid-spec-field: partid_frames[{k}] must have shape (H, W, 3|4), got {pa.shape}",
                code="invalid-spec-field",
            )
        if k == 0:
            h, w = int(da.shape[0]), int(da.shape[1])
            if h < 1 or w < 1:
                raise BlenderBridgeError(
                    f"invalid-spec-field: frame size must be >= 1x1, got {(w, h)}",
                    code="invalid-spec-field",
                )
        if da.shape[:2] != (h, w) or na.shape[:2] != (h, w) or pa.shape[:2] != (h, w):
            raise BlenderBridgeError(
                f"grid-dimension-mismatch: frame {k} shapes diffuse={da.shape[:2]} normal={na.shape[:2]} "
                f"partid={pa.shape[:2]} do not match {(h, w)}",
                code="grid-dimension-mismatch",
            )
        diff_arrs.append(da)
        norm_raw_arrs.append(na)
        pid_arrs.append(pa)

    if not is_int_strict(ground_y):
        raise BlenderBridgeError(
            f"invalid-field-type: ground_y must be an integer, got {ground_y!r}",
            code="invalid-field-type",
        )
    gy = int(ground_y)
    if gy < 0 or gy >= h:
        raise BlenderBridgeError(
            f"invalid-spec-field: ground_y={gy} out of bounds for canvas height {h}",
            code="invalid-spec-field",
        )

    # 3. Validate part_id_legend
    if not isinstance(part_id_legend, Mapping) or not part_id_legend:
        raise BlenderBridgeError(
            "invalid-spec-field: part_id_legend must be a non-empty mapping",
            code="invalid-spec-field",
        )
    body_part_names: List[str] = []
    legend_rgb_list: List[Tuple[int, int, int]] = []
    seen_rgb: set[Tuple[int, int, int]] = set()
    for pname, rgb_val in part_id_legend.items():
        if not isinstance(pname, str) or not _PART_IDENT_RE.fullmatch(pname):
            raise BlenderBridgeError(
                f"invalid-spec-field: invalid part name {pname!r} in part_id_legend",
                code="invalid-spec-field",
            )
        if pname in OVERLAY_PART_NAMES:
            raise BlenderBridgeError(
                f"invalid-spec-field: part_id_legend part {pname!r} collides with reserved overlay part",
                code="invalid-spec-field",
            )
        if (
            not isinstance(rgb_val, (tuple, list))
            or len(rgb_val) != 3
            or not all(is_int_strict(c) and 0 <= int(c) <= 255 for c in rgb_val)
        ):
            raise BlenderBridgeError(
                f"invalid-field-type: part_id_legend[{pname!r}] must be (r, g, b) ints in 0..255",
                code="invalid-field-type",
            )
        triple = (int(rgb_val[0]), int(rgb_val[1]), int(rgb_val[2]))
        if triple in seen_rgb:
            raise BlenderBridgeError(
                f"invalid-spec-field: duplicate Part-ID RGB {triple} in part_id_legend",
                code="invalid-spec-field",
            )
        seen_rgb.add(triple)
        body_part_names.append(pname)
        legend_rgb_list.append(triple)
    legend_rgb = np.array(legend_rgb_list, dtype=np.int32)

    part_names: List[str] = [*body_part_names, *OVERLAY_PART_NAMES]
    seg_names: List[str] = [f"seg_{p}" for p in part_names]
    if len(part_names) > len(CHARSET) or len(seg_names) > len(CHARSET):
        raise BlenderBridgeError(
            f"legend-capacity-exceeded: {len(part_names)} parts exceeds maximum {len(CHARSET)}",
            code="legend-capacity-exceeded",
        )

    # 4. Validate path containment, palette, anchors, and pre-existing output targets BEFORE any write occurs
    out_p = Path(out_dir)
    explicit_w_root = _validate_out_dir_contained(out_p, Path(workspace_root) if workspace_root is not None else None)

    palette_rgb = _load_contained_palette(palette_spec, explicit_w_root)
    pal_hex = [to_hex(rgb) for rgb in palette_rgb]

    frame_ids = [f"f{k}" for k in range(n_frames)]
    extracted_anchors = _extract_raw_frame_points(raw_anchors, frame_ids)

    # Pre-flight symlink/junction guard across every planned output dir & file BEFORE writing anything
    _guard_output_dir(out_p, explicit_w_root)
    planned_top_files = [
        out_p / "master.pgrid",
        out_p / "master.parts",
        out_p / "master.segments",
        out_p / "anatomy.json",
        out_p / "layers.json",
        out_p / "anchors.json",
        out_p / "spec.json",
        out_p / "visual_plan.json",
        out_p / "choreography.json",
        out_p / "motion_plan.json",
        out_p / "anatomy.lock.json",
        *(out_p / f"{fid}.patch" for fid in frame_ids[1:]),
    ]
    for pf in planned_top_files:
        _guard_output_file(pf, explicit_w_root)
    if normal_maps:
        norm_dir_pre = out_p / "normals"
        _guard_output_dir(norm_dir_pre, explicit_w_root)
        _guard_output_file(norm_dir_pre / "normal_cache.json", explicit_w_root)
        for fid in frame_ids:
            _guard_output_file(norm_dir_pre / f"{fid}_normal.png", explicit_w_root)
            _guard_output_file(norm_dir_pre / f"{fid}_body_normal.png", explicit_w_root)

    # 5. Per-frame quantization, interior outline, Part-ID mapping, normal normalization & ground clamp
    body_colors_list: List[np.ndarray] = []
    body_parts_list: List[np.ndarray] = []
    body_segs_list: List[np.ndarray] = []
    norm_rgba_list: List[np.ndarray] = []
    clamp_dys: List[int] = []
    frame_points_out: Dict[str, Dict[str, Any]] = {}
    frame_bboxes_out: Dict[str, List[int]] = {}

    for k in range(n_frames):
        fid = frame_ids[k]
        da = diff_arrs[k]
        opaque = da[..., 3] >= 128

        c_grid = np.full((h, w), TRANSPARENT, dtype=np.int16)
        if opaque.any():
            c_grid[opaque] = nearest_indices(da[..., :3][opaque], palette_rgb)

        p_grid = _map_partid_frame(pid_arrs[k], opaque, legend_rgb)
        norm_rgba = normalize_blender_normal_rgba(norm_raw_arrs[k], opaque, y_convention=norm_conv)
        # C3: Run normal-only continuity pass strictly pre-outline and pre-hole-fill
        # so selective and lineless outlines produce bit-identical normals.
        _apply_seamless_joint_continuity_pass(
            c_grid,
            p_grid,
            norm_rgba,
            palette_rgb,
            y_convention=norm_conv,
            joint_shading=joint_shading,
        )

        # Interior-only outline: preserves `opaque` mask with 0px silhouette / floor drift
        c_grid = apply_selective_pixel_outline(c_grid, palette_rgb, mode=outline_mode)
        post_op = c_grid >= 0
        if not np.array_equal(post_op, opaque):
            raise BlenderBridgeError(
                f"internal-error: outline altered silhouette mask on frame {fid}",
                code="normal-map-parity-mismatch",
            )

        # Fill small enclosed Part-ID holes & clean isolated 1px interior specks (0px silhouette/normal drift!)
        _fill_enclosed_part_holes(c_grid, p_grid, norm_rgba, len(body_part_names))
        _cleanup_interior_1px_orphans(c_grid, p_grid)
        s_grid = p_grid.copy()  # 1-to-1 part -> seg_<part> index on layer "body"

        # Hard asymmetric floor clamp: shift body diffuse, parts, segs, normal RGBA & anchors by exact dy <= 0
        l_colors = {"body": c_grid}
        l_parts = {"body": p_grid}
        l_segs = {"body": s_grid}
        dy = clamp_grid_to_ground_y(l_colors, l_parts, l_segs, gy, non_vfx_layers=("body",))
        if dy < 0:
            shift_up = -dy
            norm_rgba[:-shift_up, :, :] = norm_rgba[shift_up:, :, :].copy()
            norm_rgba[-shift_up:, :, 0] = TRANSPARENT_NORMAL_RGBA[0]
            norm_rgba[-shift_up:, :, 1] = TRANSPARENT_NORMAL_RGBA[1]
            norm_rgba[-shift_up:, :, 2] = TRANSPARENT_NORMAL_RGBA[2]
            norm_rgba[-shift_up:, :, 3] = TRANSPARENT_NORMAL_RGBA[3]

        post_mask = c_grid >= 0
        post_ys = np.nonzero(post_mask.any(axis=1))[0]
        if len(post_ys) and int(post_ys.max()) > gy:
            raise BlenderBridgeError(
                f"ground-plane-penetration: frame {fid} silhouette cannot fit above ground_y={gy} "
                f"(post-clamp max_y={int(post_ys.max())})",
                code="ground-plane-penetration",
            )

        # Fail-closed normal parity check on every frame
        d_rgba = indexed_to_rgba(c_grid, palette_rgb)
        parity = verify_normal_map_parity(d_rgba, norm_rgba, label=f"{fid}_normal")
        if parity:
            raise BlenderBridgeError(parity[0]["message"], code="normal-map-parity-mismatch")

        # Sync anchor points with exact dy and recompute post-clamp bbox
        bb = _mask_bbox(post_mask)
        frame_bboxes_out[fid] = bb
        raw_pts = extracted_anchors[fid]
        if raw_pts is not None and raw_pts:
            synced_pts: Dict[str, Any] = {}
            for pname, pdict in raw_pts.items():
                sp = dict(pdict)
                sp["y"] = round(float(sp["y"]) + float(dy), 6)
                synced_pts[pname] = sp
            frame_points_out[fid] = synced_pts
        else:
            frame_points_out[fid] = _fallback_frame_anchors(post_mask, bb)

        body_colors_list.append(c_grid)
        body_parts_list.append(p_grid)
        body_segs_list.append(s_grid)
        norm_rgba_list.append(norm_rgba)
        clamp_dys.append(int(dy))

    # 6. Create output directory and write Frame-0 master grids (guarded atomic writes)
    _guard_output_dir(out_p, explicit_w_root)
    out_p.mkdir(parents=True, exist_ok=True)
    _guard_output_dir(out_p, explicit_w_root)
    master_pgrid_p = out_p / "master.pgrid"
    master_parts_p = out_p / "master.parts"
    master_segs_p = out_p / "master.segments"
    _write_guarded_text(master_pgrid_p, Grid(body_colors_list[0], palette_rgb).to_text(), explicit_w_root)
    _write_guarded_text(master_parts_p, format_parts_grid(body_parts_list[0], part_names), explicit_w_root)
    _write_guarded_text(master_segs_p, format_segments_grid(body_segs_list[0], seg_names), explicit_w_root)

    # 7. Write anatomy.json (adaptive topology/area_tolerance for 3D projection + distinct overlay parts)
    anat_parts: Dict[str, Any] = {}
    for pidx, pname in enumerate(body_part_names):
        max_cc = 1
        a0 = int((body_parts_list[0] == pidx).sum())
        max_drift = 0.0
        for k in range(n_frames):
            pm = body_parts_list[k] == pidx
            cnt = int(pm.sum())
            if cnt > 0:
                ccs = connected_components_mask(pm, 8)
                if len(ccs) > max_cc:
                    max_cc = len(ccs)
            if a0 > 0:
                drift = abs(cnt - a0) / float(a0)
                if drift > max_drift:
                    max_drift = drift
        topo: Any = "single" if max_cc <= 1 else {"mode": "multi", "max_components": max(2, max_cc + 2)}
        area_tol: Optional[float] = 0.75 if max_drift <= 0.75 else round(max_drift + 0.15, 2)
        other_body = [o for o in body_part_names if o != pname]
        part_entry: Dict[str, Any] = {
            "parent": None,
            "mirror_of": None,
            "is_attachment_unit": False,
            "topology": topo,
            "connectivity": 8,
            "area_tolerance": area_tol,
        }
        if other_body:
            part_entry["allowed_contacts"] = other_body
        anat_parts[pname] = part_entry

    for ov_name in OVERLAY_PART_NAMES:
        anat_parts[ov_name] = {
            "parent": None,
            "mirror_of": None,
            "is_attachment_unit": False,
            "topology": {"mode": "multi", "max_components": 32},
            "connectivity": 8,
            "ephemeral_vfx": True,
        }

    anat_obj: Dict[str, Any] = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "groups": {},
        "parts": anat_parts,
        "joints": {},
        "overlaps": [],
        "separations": [],
        "occlusions": [],
        "cavities": [],
    }
    anat_p = out_p / "anatomy.json"
    _write_guarded_text(anat_p, json.dumps(anat_obj, indent=2) + "\n", explicit_w_root)

    # 8. Write layers.json (4 clean un-holed layers: vfx_back z=10, body z=20, detail_overlay z=30, vfx_front z=40)
    segments_def: Dict[str, Any] = {}
    for pname in body_part_names:
        segments_def[f"seg_{pname}"] = {
            "part": pname,
            "layer": "body",
            "mirror_segment": None,
        }
    for ov_name in OVERLAY_PART_NAMES:
        segments_def[f"seg_{ov_name}"] = {
            "part": ov_name,
            "layer": ov_name,
            "mirror_segment": None,
            "ephemeral_vfx": True,
        }

    layers_obj: Dict[str, Any] = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "in_place_same_layer",
        "segments_grid": "master.segments",
        "layers": [dict(ld) for ld in BLENDER_LAYER_SPECS],
        "segments": segments_def,
        "underpaint_contracts": [],
    }
    layers_p = out_p / "layers.json"
    _write_guarded_text(layers_p, json.dumps(layers_obj, indent=2) + "\n", explicit_w_root)

    # 9. Emit exact delta M2 frame patches `f1.patch .. f{N-1}.patch` against `base: "f0"` on `layer body`.
    # Unchanged pixels `(color_k == color_0) & (part_k == part_0)` are NEVER erased or repainted,
    # preserving Frame-0 rigid lineage and preventing `deform-shimmer-budget` / `redraw-suspected`.
    patch_paths: List[Path] = []
    frame_entries: List[Dict[str, Any]] = [
        {
            "id": "f0",
            "base": "master",
            "duration_ms": durations[0],
            "kind": "key",
            "events": [],
        }
    ]
    base_c = body_colors_list[0]
    base_p = body_parts_list[0]
    for k in range(1, n_frames):
        fid = frame_ids[k]
        cur_c = body_colors_list[k]
        cur_p = body_parts_list[k]

        clear_mask = (base_c >= 0) & ((cur_c < 0) | (cur_p != base_p))
        paint_any = (cur_c >= 0) & ((cur_c != base_c) | (cur_p != base_p))

        f_entry: Dict[str, Any] = {
            "id": fid,
            "base": "f0",
            "duration_ms": durations[k],
            "kind": "key",
            "events": [],
        }
        if clear_mask.any() or paint_any.any():
            lines: List[str] = [f"# blender {action} delta frame {fid} (base=f0)"]
            if clear_mask.any():
                for rx, ry, rw in _mask_to_horizontal_runs(clear_mask):
                    lines.append(f"deform_clear {rx},{ry},{rw},1 layer body")
            for pidx, pname in enumerate(body_part_names):
                m_part = paint_any & (cur_p == pidx)
                if not m_part.any():
                    continue
                ys, xs = np.nonzero(m_part)
                x0, y0 = int(xs.min()), int(ys.min())
                x1, y1 = int(xs.max()), int(ys.max())
                lines.append("own -")
                lines.append("layer body")
                lines.append(f"own {pname}")
                lines.append(f"at {x0},{y0} --deform")
                for py in range(y0, y1 + 1):
                    row_chars = [
                        CHARSET[int(cur_c[py, px])] if bool(m_part[py, px]) else "."
                        for px in range(x0, x1 + 1)
                    ]
                    lines.append("".join(row_chars))
                lines.append("")
            lines.append("own -")
            patch_name = f"{fid}.patch"
            patch_p = out_p / patch_name
            _write_guarded_text(patch_p, "\n".join(lines).rstrip() + "\n", explicit_w_root)
            patch_paths.append(patch_p)
            f_entry["patch"] = patch_name
        frame_entries.append(f_entry)

    # 10. Write anchors.json (`pixelsmith-anchors/1`)
    anchors_doc = validate_anchors(
        build_anchors_doc(
            source_backend="blender",
            canvas_size=(w, h),
            ground_y=gy,
            frame_points=frame_points_out,
            frame_bboxes=frame_bboxes_out,
        )
    )
    anchors_p = out_p / "anchors.json"
    _write_guarded_text(anchors_p, json.dumps(anchors_doc, indent=2) + "\n", explicit_w_root)

    # 11. Write spec.json
    action_low = action.strip().lower()
    is_loop = bool(loop) if loop is not None else (action_low in CYCLIC_ACTIONS)
    need_root_motion = action_low in ("attack", "slash", "claw_swipe", "strike", "run", "jump", "death")
    anchor_mode = "none" if action_low in ("jump", "death") else "bottom"
    eff_spec_name = spec_name.strip() if (isinstance(spec_name, str) and spec_name.strip()) else f"blender_{_slugify(action)}"
    eff_style = "smooth" if (n_frames >= 6 and len(set(durations)) > 1) else "limited"
    checks_cfg: Dict[str, Any] = {}
    if action_low in ("walk", "run", "attack", "slash", "claw_swipe", "strike"):
        checks_cfg["centroid_tolerance"] = 4.0
    if n_frames == 1:
        checks_cfg["min_frames"] = 1

    spec_obj: Dict[str, Any] = {
        "name": eff_spec_name,
        "pipeline_mode": "hybrid_3d_2d",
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
        "ground_y": gy,
        "root_motion": need_root_motion,
        "ppu": 16,
        "pivot": "bottom",
        "style": eff_style,
        "frames": frame_entries,
    }
    if checks_cfg:
        spec_obj["checks"] = checks_cfg
    if normal_maps:
        spec_obj["normal_maps"] = True
        spec_obj["normal_y_convention"] = norm_conv
    spec_p = out_p / "spec.json"
    _write_guarded_text(spec_p, json.dumps(spec_obj, indent=2) + "\n", explicit_w_root)

    w_root = explicit_w_root if explicit_w_root is not None else _standalone_workspace_fallback(spec_p)

    # 12. Write visual_plan.json covering every semantic body part + overlay parts
    used_body_idxs = sorted({
        int(v)
        for frame_c in body_colors_list
        for v in np.unique(frame_c[frame_c >= 0]).tolist()
    })
    body_chars = [CHARSET[i] for i in used_body_idxs] if used_body_idxs else [CHARSET[0]]
    all_pal_chars = [CHARSET[i] for i in range(len(palette_rgb))]
    materials_vp: Dict[str, Any] = {
        "body": {
            "surface_class": "leather",
            "palette_chars": body_chars,
            "assigned_parts": list(body_part_names),
        },
        "detail_overlay": {
            "surface_class": "matte",
            "palette_chars": all_pal_chars,
            "assigned_parts": ["detail_overlay"],
        },
        "vfx": {
            "surface_class": "vfx",
            "palette_chars": all_pal_chars,
            "assigned_parts": ["vfx_back", "vfx_front"],
        },
    }
    vp_obj = new_visual_plan(
        subject=f"{eff_spec_name} ({action})",
        canvas=[w, h],
        palette_source=",".join(pal_hex),
        light_dir="top-left",
        outline_mode=outline_mode,
        plane_mode="layered",
        anatomy_mode="rigged",
        form_mode=form_mode,
        motion_mode="animated",
        materials=materials_vp,
        anatomy_ref="anatomy.json",
        layers_ref="layers.json",
    )
    vp_obj["planes"]["depth_order"] = [ld["id"] for ld in BLENDER_LAYER_SPECS]
    vp_obj["motion"]["choreography_ref"] = "choreography.json"
    validate_visual_plan(vp_obj, plan_dir=out_p, palette=palette_rgb, anatomy_parts=part_names, workspace_root=w_root)
    vp_p = out_p / "visual_plan.json"
    _write_guarded_text(vp_p, json.dumps(vp_obj, indent=2) + "\n", w_root)

    # 13. Write choreography.json
    anat_loaded = load_anatomy(str(anat_p), workspace_root=w_root)
    load_layers(str(layers_p), workspace_root=w_root, anatomy_spec=anat_loaded)

    action_cls = _resolve_action_class(action)
    part_roles: Dict[str, str] = {}
    if len(body_part_names) == 1:
        part_roles[body_part_names[0]] = "primary_driver"
    else:
        primary_cand = next(
            (p for p in body_part_names if any(k in p.lower() for k in ("weapon", "sword", "blade", "arm_r", "hand_r"))),
            body_part_names[1],
        )
        support_cand = next(
            (p for p in body_part_names if p != primary_cand and any(k in p.lower() for k in ("torso", "body", "chest"))),
            body_part_names[0] if body_part_names[0] != primary_cand else body_part_names[1],
        )
        for pname in body_part_names:
            if pname == primary_cand:
                part_roles[pname] = "primary_driver"
            elif pname == support_cand:
                part_roles[pname] = "supporting"
            else:
                part_roles[pname] = "secondary_lag"

    traj_kind = (
        "arc"
        if action_cls in ("slash", "claw_swipe", "attack_hero", "attack_enemy", "jump", "death")
        else ("oscillatory" if action_cls in ("idle", "walk", "run") else "minimal")
    )
    choreo_obj: Dict[str, Any] = {
        "schema": "pixelsmith-choreography/1",
        "spec": "spec.json",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "visual_plan": "visual_plan.json",
        "action_class": action_cls,
        "motion_mode": "hybrid_discrete",
        "motion_contract": {
            "trajectory_kind": traj_kind,
            "expected_key_iou_max": 0.99 if action_cls == "idle" else 0.96,
            "body_participation_min": 0.0 if action_cls in ("idle", "stoic_cast") else 0.40,
            "grip_contacts": [],
        },
        "part_roles": part_roles,
        "beats": _assign_beat_phases(action_cls, frame_ids),
    }
    validate_choreography(choreo_obj, anatomy_spec=anat_loaded, valid_frame_ids=set(frame_ids))
    choreo_p = out_p / "choreography.json"
    _write_guarded_text(choreo_p, json.dumps(choreo_obj, indent=2) + "\n", w_root)

    # 14. Write motion_plan.json
    part_compliance: Dict[str, Any] = {
        pname: {"class": "rigid_skeleton"} for pname in body_part_names
    }
    for ov_name in OVERLAY_PART_NAMES:
        part_compliance[ov_name] = {"class": "vfx_emissive", "layer": ov_name}
    mp_obj: Dict[str, Any] = {
        "schema": "pixelsmith-motion-plan/1",
        "execution_profile": "character_cyclic" if is_loop else "character_action",
        "part_compliance": part_compliance,
        "operators": [],
    }
    mp_p = out_p / "motion_plan.json"
    _write_guarded_text(mp_p, json.dumps(mp_obj, indent=2) + "\n", w_root)
    load_motion_plan(mp_p, visual_plan=vp_obj)

    # 15. Write Policy B anatomy.lock.json
    _guard_output_file(out_p / "anatomy.lock.json", w_root)
    lock_p = write_anatomy_lock(str(anat_p), workspace_root=w_root, layers_path=str(layers_p))

    # 16. Resolve frames to verify exact M2 replay & write dual-keyed normal_cache.json
    from .anim import load_spec, resolve_frames

    spec_loaded = load_spec(str(spec_p), workspace_root=str(w_root))
    resolved_frames = resolve_frames(spec_loaded)
    for k, rf in enumerate(resolved_frames):
        if not np.array_equal(rf.grid.data, body_colors_list[k]):
            raise BlenderBridgeError(
                f"frame {rf.spec.id}: resolved M2 frame diverges from quantized body frame",
                code="invalid-spec-field",
            )
        if rf.m2_state is None or not np.array_equal(rf.m2_state.layer_parts["body"], body_parts_list[k]):
            raise BlenderBridgeError(
                f"frame {rf.spec.id}: resolved M2 body parts diverge from Part-ID map",
                code="invalid-spec-field",
            )

    normal_cache_p: Optional[Path] = None
    if normal_maps:
        norm_dir = out_p / "normals"
        _guard_output_dir(norm_dir, w_root)
        norm_dir.mkdir(parents=True, exist_ok=True)
        _guard_output_dir(norm_dir, w_root)
        cache_frames: Dict[str, Dict[str, str]] = {}
        for k, rf in enumerate(resolved_frames):
            fid = rf.spec.id
            n_rgba = norm_rgba_list[k]
            d_rgba = np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
            par = verify_normal_map_parity(d_rgba, n_rgba, label=f"{fid}_normal")
            if par:
                raise BlenderBridgeError(par[0]["message"], code="normal-map-parity-mismatch")

            rel_norm = f"normals/{fid}_normal.png"
            rel_body_norm = f"normals/{fid}_body_normal.png"
            _write_guarded_png(out_p / rel_norm, n_rgba, w_root)
            _write_guarded_png(out_p / rel_body_norm, n_rgba, w_root)

            frame_sha = hashlib.sha256(np.ascontiguousarray(rf.grid.data, dtype=np.int16).tobytes()).hexdigest()
            assert rf.m2_state is not None
            body_sha = hashlib.sha256(
                np.ascontiguousarray(rf.m2_state.layer_colors["body"], dtype=np.int16).tobytes()
            ).hexdigest()
            cache_frames[fid] = {
                "sha256": frame_sha,
                "normal_png": rel_norm,
                "body_sha256": body_sha,
                "body_normal_png": rel_body_norm,
            }
        normal_cache_p = norm_dir / "normal_cache.json"
        _write_guarded_text(
            normal_cache_p,
            json.dumps(
                {
                    "schema": NORMAL_CACHE_SCHEMA,
                    "y_convention": norm_conv,
                    "frames": cache_frames,
                },
                indent=2,
            )
            + "\n",
            w_root,
        )

    out_rep: Dict[str, Any] = {
        "schema": "pixelsmith-blender-project/1",
        "source_backend": "blender",
        "action": action,
        "frames": n_frames,
        "size": [w, h],
        "ground_y": gy,
        "ground_clamp_dy": clamp_dys,
        "layers": str(layers_p),
        "layer_ids": [ld["id"] for ld in BLENDER_LAYER_SPECS],
        "parts": part_names,
        "out_dir": str(out_p),
        "spec": str(spec_p),
        "master": str(master_pgrid_p),
        "anatomy": str(anat_p),
        "anatomy_lock": str(lock_p),
        "visual_plan": str(vp_p),
        "choreography": str(choreo_p),
        "motion_plan": str(mp_p),
        "anchors": str(anchors_p),
        "patches": [str(p) for p in patch_paths],
    }
    if normal_cache_p is not None:
        out_rep["normal_cache"] = str(normal_cache_p)
    return out_rep


# ---------------------------------------------------------------------------
# Headless Blender 4.2+ / 5.x Execution (`draft_blender_rig` & `ingest_blender_asset`)
# ---------------------------------------------------------------------------


def _worker_script_path() -> Path:
    script = Path(__file__).resolve().parent / "blender_scripts" / "render_pixel_rig.py"
    if not script.is_file():
        raise BlenderBridgeError(
            f"missing-referenced-file: packaged Blender worker script not found at {script}",
            code="missing-referenced-file",
        )
    return script


def _validate_contained_input_file(
    file_path: str | Path,
    workspace_root: Optional[Path],
    *,
    label: str,
) -> Tuple[Path, Optional[Path]]:
    """Verify an input file (`rig_path` / `model_path`) is contained, non-symlink, and exists."""
    raw = os.fspath(file_path)
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise BlenderBridgeError(
            f"invalid-relative-path: invalid {label} {file_path!r}",
            code="invalid-relative-path",
        )
    fp = Path(raw)

    if workspace_root is not None:
        wr_raw = os.fspath(workspace_root)
        if not wr_raw or "\x00" in wr_raw:
            raise BlenderBridgeError(
                f"invalid-relative-path: invalid workspace_root {workspace_root!r}",
                code="invalid-relative-path",
            )
        _check_not_symlink(Path(workspace_root))
        w_root = establish_trusted_workspace_root(
            Path(os.path.abspath(fp)), workspace_root=workspace_root, err_cls=BlenderBridgeError
        )
        res_file, _ = verify_entry_contained(fp, w_root, err_cls=BlenderBridgeError)
        return res_file, w_root

    # Standalone (workspace_root is None): still reject '..' escapes above prefix/cwd or enclosing repo
    parts = fp.parts
    if ".." in parts:
        dot_idx = parts.index("..")
        if fp.is_absolute():
            prefix = Path(*parts[:dot_idx]) if dot_idx > 0 else Path(fp.anchor)
        else:
            prefix = (Path.cwd().joinpath(*parts[:dot_idx])) if dot_idx > 0 else Path.cwd()
        try:
            inferred_pre_root = establish_trusted_workspace_root(
                prefix / "__probe__", err_cls=BlenderBridgeError
            )
        except BlenderBridgeError as exc:
            if exc.code != "untrusted-workspace-root":
                raise
            inferred_pre_root = None

        if inferred_pre_root is not None:
            res_file, _ = verify_entry_contained(fp, inferred_pre_root, err_cls=BlenderBridgeError)
            return res_file, None

        bound = prefix.resolve(strict=False)
        resolved_cand = Path(os.path.abspath(fp)).resolve(strict=False)
        if not resolved_cand.is_relative_to(bound):
            raise BlenderBridgeError(
                f"path-escapes-trusted-root: {label} {file_path!r} escapes trusted directory {bound}",
                code="path-escapes-trusted-root",
            )

    file_abs = Path(os.path.abspath(fp))
    try:
        inferred_root = establish_trusted_workspace_root(file_abs, err_cls=BlenderBridgeError)
    except BlenderBridgeError as exc:
        if exc.code != "untrusted-workspace-root":
            raise
        inferred_root = None

    if inferred_root is not None:
        res_file, _ = verify_entry_contained(file_abs, inferred_root, err_cls=BlenderBridgeError)
        return res_file, None

    _check_not_symlink(fp)
    _check_not_symlink(file_abs)
    if not file_abs.exists():
        raise BlenderBridgeError(
            f"missing-referenced-file: {label} not found: {file_path}",
            code="missing-referenced-file",
        )
    if not file_abs.is_file():
        raise BlenderBridgeError(
            f"missing-referenced-file: {label} is not a file: {file_path}",
            code="missing-referenced-file",
        )
    return file_abs.resolve(strict=True), None


def _validate_out_dir_for_blender(out_p: Path, explicit_w_root: Optional[Path]) -> None:
    if explicit_w_root is None and ".." in out_p.parts:
        dot_idx = out_p.parts.index("..")
        if out_p.is_absolute():
            prefix = Path(*out_p.parts[:dot_idx]) if dot_idx > 0 else Path(out_p.anchor)
        else:
            prefix = Path.cwd().joinpath(*out_p.parts[:dot_idx]) if dot_idx > 0 else Path.cwd()
        bound = prefix.resolve(strict=False)
        resolved_cand = Path(os.path.abspath(out_p)).resolve(strict=False)
        if not resolved_cand.is_relative_to(bound):
            raise BlenderBridgeError(
                f"path-escapes-trusted-root: out_dir {out_p!r} escapes trusted directory {bound}",
                code="path-escapes-trusted-root",
            )
    _validate_out_dir_contained(out_p, explicit_w_root)


def _require_supported_blender(blender_path: Optional[str | Path]) -> Dict[str, Any]:
    info = detect_blender(blender_path)
    if info["supported"]:
        return info
    if info["available"]:
        raise BlenderBridgeError(
            f"Blender {info['version']} at {info['path']} is below minimum supported version "
            f"{MIN_BLENDER_VERSION[0]}.{MIN_BLENDER_VERSION[1]}. Install Blender >= 4.2 or pass "
            f"--backend python_25d to use the built-in pure-Python renderer.",
            code="blender-unavailable",
        )
    raise BlenderBridgeError(
        f"Blender >= {MIN_BLENDER_VERSION[0]}.{MIN_BLENDER_VERSION[1]} was not found "
        f"(checked explicit path, BLENDER_CLI, PATH, registry, standard paths). "
        f"Install Blender >= 4.2, pass --blender PATH, or use --backend python_25d.",
        code="blender-unavailable",
    )


def _run_blender_worker_and_read_passes(
    blender_exe: str,
    job_payload: Dict[str, Any],
    *,
    num_frames: int,
    timeout_sec: int,
) -> Tuple[List[np.ndarray], List[np.ndarray], List[np.ndarray], Dict[str, Any], Dict[str, Any]]:
    script_p = _worker_script_path()
    with tempfile.TemporaryDirectory(prefix="pixelsmith-blender-") as tmp_str:
        tmp_dir = Path(tmp_str)
        render_dir = tmp_dir / "render"
        render_dir.mkdir(parents=True, exist_ok=True)

        full_job = dict(job_payload)
        full_job["render_dir"] = str(render_dir)
        job_p = tmp_dir / "job.json"
        job_p.write_text(json.dumps(full_job, indent=2) + "\n", encoding="utf-8")

        argv = build_blender_argv(blender_exe, script_p, ["--job", str(job_p)])
        try:
            res = subprocess.run(
                argv,
                shell=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
            )
        except subprocess.TimeoutExpired as exc:
            raise BlenderBridgeError(
                f"Blender render timed out after {timeout_sec}s (pass --timeout to increase).",
                code="blender-timeout",
            ) from exc
        except OSError as exc:
            raise BlenderBridgeError(
                f"Failed to launch Blender executable {blender_exe!r}: {exc}",
                code="blender-render-failed",
            ) from exc

        if res.returncode != 0:
            tail = ((res.stderr or "") + "\n" + (res.stdout or "")).strip()[-800:]
            raise BlenderBridgeError(
                f"Blender worker exited with code {res.returncode}: {tail}",
                code="blender-render-failed",
            )

        diff_frames: List[np.ndarray] = []
        norm_frames: List[np.ndarray] = []
        pid_frames: List[np.ndarray] = []
        for k in range(num_frames):
            dp = render_dir / "diffuse" / f"f{k}.png"
            np_p = render_dir / "normal" / f"f{k}.png"
            pp = render_dir / "partid" / f"f{k}.png"
            for label_p, fp_req in (("diffuse", dp), ("normal", np_p), ("partid", pp)):
                if not fp_req.is_file():
                    raise BlenderBridgeError(
                        f"Blender worker did not emit expected {label_p} frame {fp_req.name}",
                        code="blender-render-failed",
                    )
            with Image.open(dp) as im_d:
                diff_frames.append(np.asarray(im_d.convert("RGBA"), dtype=np.uint8))
            with Image.open(np_p) as im_n:
                norm_frames.append(np.asarray(im_n.convert("RGBA"), dtype=np.uint8))
            with Image.open(pp) as im_p:
                pid_frames.append(np.asarray(im_p.convert("RGBA"), dtype=np.uint8))

        raw_anc_p = render_dir / "raw_anchors.json"
        raw_anchors = json.loads(raw_anc_p.read_text(encoding="utf-8")) if raw_anc_p.is_file() else {}
        meta_p = render_dir / "render_meta.json"
        render_meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.is_file() else {}
        return diff_frames, norm_frames, pid_frames, raw_anchors, render_meta


def _build_draft_rig_job_payload(
    rig: Dict[str, Any],
    *,
    action: str,
    poses: Sequence[Dict[str, Any]],
    ground_y: int,
    camera_view: str,
    joint_shading: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Tuple[int, int, int]]]:
    """Pre-solve `pixelsmith-rig25d/1` 3D kinematics into a self-contained job JSON for Blender."""
    from .kinematics import solve_two_bone_2d
    from .rig25d import (
        _dedup_keep_order,
        _primary_driver_limb,
        _resolve_attachment_mount,
        _resolve_joint_shading,
        _resolve_surface_detail_cfg,
        _rot_yaw_lean,
    )

    w_c, h_c = int(rig["canvas_size"][0]), int(rig["canvas_size"][1])
    scale = min(w_c, h_c) / 64.0
    arch = str(rig["archetype"])
    props = rig["proportions"]
    chains = rig["ik_chains"]
    pal_hex = list(rig["palette"])
    pal_rgb = [parse_hex(hx) for hx in pal_hex]
    pal_lum = srgb_to_lab(np.array(pal_rgb, dtype=np.uint8))[:, 0]

    limb_names = list(chains.keys())
    body_part_names = ["torso", "head", *limb_names]
    part_id_legend: Dict[str, Tuple[int, int, int]] = {
        pname: _DISTINCT_PARTID_RGBS[idx % len(_DISTINCT_PARTID_RGBS)]
        for idx, pname in enumerate(body_part_names)
    }

    # Select strictly hue-cohesive CIE Lab ramps per part (zero multi-hue camo noise)
    part_ramps, steel_ramp_rgb, warm_ramp_rgb = _build_cohesive_part_ramps(pal_rgb, arch, limb_names)

    # Limb radii per archetype (matching rig25d.py proportions)
    if arch == "heavy_boss":
        r_up, r_mid, r_tip = max(2.2, 3.1 * scale), max(2.0, 2.7 * scale), max(1.7, 2.3 * scale)
    elif arch == "quadruped":
        r_up, r_mid, r_tip = max(1.7, 2.1 * scale), max(1.5, 1.8 * scale), max(1.3, 1.5 * scale)
    elif arch == "slime_blob":
        r_up, r_mid, r_tip = max(1.9, 2.5 * scale), max(1.7, 2.1 * scale), max(1.5, 1.8 * scale)
    else:
        r_up, r_mid, r_tip = max(1.7, 2.2 * scale), max(1.5, 1.9 * scale), max(1.4, 1.6 * scale)

    root_h = float(props["root_height_px"])
    torso_w = float(props["torso_width_px"])
    torso_h = float(props["torso_height_px"])
    head_r = float(props["head_radius_px"])
    depth_t = float(props["depth_thickness_px"])
    by_c = h_c - 1.0

    # Prepare static attachment specs
    raw_atts = list(rig.get("attachments") or [])
    atts_meta: List[Dict[str, Any]] = []
    for att in raw_atts:
        target_part, anchor_kind = _resolve_attachment_mount(str(att["mount"]), chains)
        att_entry: Dict[str, Any] = {
            "id": str(att["id"]),
            "mount": str(att["mount"]),
            "target_part": target_part,
            "anchor_kind": anchor_kind,
            "shape": str(att["shape"]),
            "length_px": float(att["length_px"]),
            "width_px": float(att["width_px"]),
            "angle_offset_deg": float(att.get("angle_offset_deg", 0.0)),
            "offset_px": list(att.get("offset_px", [0.0, 0.0])),
            "anchors": list(att.get("anchors") or []),
        }
        if att.get("color_indices"):
            cidxs = _dedup_keep_order([int(c) for c in att["color_indices"]])
            cidxs.sort(key=lambda idx: (float(pal_lum[idx]), idx))
            att_entry["ramp_rgb"] = [list(pal_rgb[i]) for i in cidxs]
        elif att_entry["shape"] == "cape":
            att_entry["ramp_rgb"] = warm_ramp_rgb
        elif att_entry["shape"] in ("blade", "shield", "pauldron"):
            att_entry["ramp_rgb"] = steel_ramp_rgb
        atts_meta.append(att_entry)

    frames_payload: List[Dict[str, Any]] = []
    for pose in poses:
        ro_x, ro_y = float(pose["root_offset"][0]), float(pose["root_offset"][1])
        sx_sq, sy_sq = float(pose["squash"][0]), float(pose["squash"][1])
        sz_sq = 1.0 / max(0.35, min(2.5, sx_sq * sy_sq))
        yaw_rad = math.radians(float(pose["torso_yaw_deg"]))
        lean_rad = math.radians(float(pose["torso_lean_deg"]))
        head_yaw_rad = math.radians(float(pose.get("head_yaw_deg", 0.0)))
        d_off = float(pose.get("depth_offset", 0.0))

        def _to_world(lx: float, ly: float, lz: float) -> Tuple[float, float, float]:
            rx, ry, rz = _rot_yaw_lean(lx * sx_sq, ly * sy_sq, lz * sz_sq, yaw_rad, lean_rad)
            return (rx + ro_x, ry + root_h + ro_y, rz + d_off)

        torso_axes = [
            list(_rot_yaw_lean(1.0, 0.0, 0.0, yaw_rad, lean_rad)),
            list(_rot_yaw_lean(0.0, 1.0, 0.0, yaw_rad, lean_rad)),
            list(_rot_yaw_lean(0.0, 0.0, 1.0, yaw_rad, lean_rad)),
        ]
        head_axes = [
            list(_rot_yaw_lean(1.0, 0.0, 0.0, yaw_rad + head_yaw_rad, lean_rad)),
            list(_rot_yaw_lean(0.0, 1.0, 0.0, yaw_rad + head_yaw_rad, lean_rad)),
            list(_rot_yaw_lean(0.0, 0.0, 1.0, yaw_rad + head_yaw_rad, lean_rad)),
        ]

        if arch == "quadruped":
            t_local_c = (0.0, 0.45 * torso_h, 0.0)
            t_radii = [max(2.0, 0.52 * torso_w * sx_sq + 1.0), max(2.0, 0.55 * torso_h * sy_sq + 1.0), max(2.0, 0.5 * depth_t * sz_sq)]
            h_local_c = (0.48 * torso_w + 0.1 * head_r, 0.65 * torso_h, 0.0)
            h_radii = [max(1.8, head_r * sx_sq), max(1.8, head_r * sy_sq), max(1.8, head_r * sz_sq)]
        elif arch == "slime_blob":
            t_local_c = (0.0, -0.15 * torso_h, 0.0)
            t_radii = [max(2.5, 0.5 * torso_w * sx_sq), max(2.5, 0.5 * torso_h * sy_sq), max(2.0, 0.5 * depth_t * sz_sq)]
            h_local_c = (0.0, 0.32 * torso_h, 0.22 * depth_t)
            h_radii = [max(1.8, 0.52 * head_r * sx_sq), max(1.8, 0.52 * head_r * sy_sq), max(1.8, 0.52 * head_r * sz_sq)]
        else:
            t_local_c = (0.0, 0.5 * torso_h, 0.0)
            t_radii = [max(2.2, 0.52 * torso_w * sx_sq + 1.2), max(2.2, 0.54 * torso_h * sy_sq + 1.6), max(2.0, 0.5 * depth_t * sz_sq)]
            h_local_c = (0.0, torso_h + 0.55 * head_r, 0.0)
            h_radii = [max(1.8, head_r * sx_sq), max(1.8, head_r * sy_sq), max(1.8, head_r * sz_sq)]

        torso_wc = _to_world(*t_local_c)
        head_wc = _to_world(*h_local_c)

        limbs_f: Dict[str, Any] = {}
        chain_joints: Dict[str, Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]] = {}
        for cname, ch in chains.items():
            ox_raw, oy_raw = float(ch["origin"][0]), float(ch["origin"][1])
            lx_sock = ox_raw * 0.80
            ly_sock = (oy_raw - root_h) * 0.85
            lz_sock = -0.35 if (arch == "quadruped" and cname.endswith("_l")) else (0.35 if (arch == "quadruped" and cname.endswith("_r")) else 0.0)
            ox_w, oy_w, oz_w = _to_world(lx_sock, ly_sock, lz_sock)

            tx_raw, ty_raw = float(pose["ik_targets"][cname][0]), float(pose["ik_targets"][cname][1])
            tx_w = tx_raw + ro_x
            min_ty_w = max(1.5 * scale, (by_c - float(ground_y)) + r_tip)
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

            chain_joints[cname] = ((ox_w, oy_w, oz_w), (ex_w, ey_w, ez_w), (sx_t, sy_t, tz_w))
            limbs_f[cname] = {
                "origin": [ox_w, oy_w, oz_w],
                "elbow": [ex_w, ey_w, ez_w],
                "target": [sx_t, sy_t, tz_w],
                "r_up": r_up,
                "r_mid": r_mid,
                "r_tip": r_tip,
            }

        atts_f: List[Dict[str, Any]] = []
        for att in atts_meta:
            tpart = att["target_part"]
            akind = att["anchor_kind"]
            shape = att["shape"]
            if tpart == "torso":
                if shape == "cape":
                    base_w = _to_world(0.0, 0.85 * torso_h, -0.42 * depth_t)
                    nat_dx = -0.32 * math.cos(lean_rad) - 0.55 * math.sin(lean_rad)
                    nat_dy = -0.95
                else:
                    base_w = torso_wc
                    nat_dx, nat_dy = torso_axes[1][0], torso_axes[1][1]
            elif tpart == "head":
                if shape == "horn":
                    base_w = _to_world(h_local_c[0], h_local_c[1] + 0.65 * head_r, h_local_c[2] + 0.1 * head_r)
                else:
                    base_w = head_wc
                nat_dx, nat_dy = head_axes[1][0], head_axes[1][1]
            else:
                orig_w, elb_w, tip_w_j = chain_joints[tpart]
                if akind == "chain_origin" or shape == "pauldron":
                    base_w = orig_w
                    side_s = 1.0 if orig_w[0] >= torso_wc[0] else -1.0
                    nat_dx, nat_dy = side_s, 0.35
                else:
                    base_w = tip_w_j
                    nat_dx, nat_dy = tip_w_j[0] - elb_w[0], tip_w_j[1] - elb_w[1]

            nlen = math.hypot(nat_dx, nat_dy)
            dir_x, dir_y = (1.0, 0.0) if nlen <= 1e-6 else (nat_dx / nlen, nat_dy / nlen)
            ang_rad = math.radians(float(att["angle_offset_deg"]))
            ca, sa = math.cos(ang_rad), math.sin(ang_rad)
            fx = dir_x * ca - dir_y * sa
            fy = dir_x * sa + dir_y * ca
            off_xy = att["offset_px"]
            bx = float(base_w[0]) + float(off_xy[0])
            by = float(base_w[1]) + float(off_xy[1])
            bz = float(base_w[2]) + (-0.6 if shape == "cape" else 0.45)
            l_px = float(att["length_px"])
            tip_w = (bx + fx * l_px, by + fy * l_px, bz + 0.12 * l_px * math.sin(yaw_rad))
            mid_w = (0.5 * (bx + tip_w[0]), 0.5 * (by + tip_w[1]), 0.5 * (bz + tip_w[2]))

            att_ancs: Dict[str, List[float]] = {}
            if shape in ("blade", "staff"):
                att_ancs["weapon_base"] = [bx, by, bz]
                att_ancs["weapon_tip"] = [tip_w[0], tip_w[1], tip_w[2]]
            req_ancs = att["anchors"]
            n_anc = len(req_ancs)
            for a_i, aname in enumerate(req_ancs):
                low_a = aname.lower()
                if low_a.endswith(("_base", "_root", "_hilt")):
                    pt3 = [bx, by, bz]
                elif low_a.endswith(("_tip", "_end")):
                    pt3 = [tip_w[0], tip_w[1], tip_w[2]]
                elif n_anc == 1:
                    pt3 = [mid_w[0], mid_w[1], mid_w[2]]
                elif a_i == 0:
                    pt3 = [bx, by, bz]
                elif a_i == n_anc - 1:
                    pt3 = [tip_w[0], tip_w[1], tip_w[2]]
                else:
                    u = float(a_i) / float(n_anc - 1)
                    pt3 = [bx + u * (tip_w[0] - bx), by + u * (tip_w[1] - by), bz + u * (tip_w[2] - bz)]
                att_ancs[aname] = pt3

            atts_f.append({
                "id": att["id"],
                "base": [bx, by, bz],
                "tip": [tip_w[0], tip_w[1], tip_w[2]],
                "anchors": att_ancs,
            })

        frames_payload.append({
            "torso_center": list(torso_wc),
            "torso_axes": torso_axes,
            "torso_radii": t_radii,
            "head_center": list(head_wc),
            "head_axes": head_axes,
            "head_radii": h_radii,
            "limbs": limbs_f,
            "attachments": atts_f,
        })

    sd_cfg = _resolve_surface_detail_cfg(rig)
    eff_joint_shading = joint_shading if joint_shading is not None else _resolve_joint_shading(rig)
    job = {
        "mode": "draft_rig",
        "action": action,
        "archetype": arch,
        "canvas_size": [w_c, h_c],
        "ground_y": ground_y,
        "camera_view": camera_view,
        "joint_shading": eff_joint_shading,
        "style_3d": dict(rig.get("style_3d") or {}),
        "detail_preset": str(sd_cfg.get("preset", "armored")),
        "part_ramps": part_ramps,
        "part_id_legend": {k: list(v) for k, v in part_id_legend.items()},
        "driver_limb": _primary_driver_limb(rig),
        "attachments": atts_meta,
        "frames": frames_payload,
    }
    return job, part_id_legend


def draft_blender_rig(
    rig_path: str | Path,
    *,
    action: str,
    out_dir: str | Path,
    frames: Optional[int] = None,
    normal_maps: bool = True,
    normal_y_convention: str = "opengl",
    outline: str = "selective",
    joint_shading: Optional[str] = None,
    camera_view: str = "side",
    blender_path: Optional[str | Path] = None,
    timeout_sec: int = 180,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Render a `pixelsmith-rig25d/1` rig action via headless Blender (`>= 4.2`) into a 4-layer M2 project."""
    from .rig25d import (
        Rig25DError,
        _frame_durations_with_ease,
        _resolve_joint_shading,
        _resolve_procedural_ground_y,
        sample_action_poses,
        validate_rig25d,
    )

    if camera_view not in BLENDER_CAMERA_VIEWS:
        raise BlenderBridgeError(
            f"invalid-spec-field: camera_view must be one of {BLENDER_CAMERA_VIEWS}, got {camera_view!r}",
            code="invalid-spec-field",
        )
    if outline not in BLENDER_OUTLINE_MODES:
        raise BlenderBridgeError(
            f"invalid-spec-field: outline must be one of {BLENDER_OUTLINE_MODES}, got {outline!r}",
            code="invalid-spec-field",
        )
    if joint_shading is not None and (not isinstance(joint_shading, str) or joint_shading not in BLENDER_JOINT_SHADING_MODES):
        raise BlenderBridgeError(
            f"invalid-spec-field: joint_shading must be one of {BLENDER_JOINT_SHADING_MODES}, got {joint_shading!r}",
            code="invalid-spec-field",
        )
    if not is_int_strict(timeout_sec) or int(timeout_sec) < 1:
        raise BlenderBridgeError(
            f"invalid-field-type: timeout_sec must be integer >= 1, got {timeout_sec!r}",
            code="invalid-field-type",
        )
    try:
        norm_conv = normalize_y_convention(normal_y_convention)
    except ValueError as exc:
        raise BlenderBridgeError(str(exc), code="invalid-spec-field") from exc

    wr_p = Path(workspace_root) if workspace_root is not None else None
    res_rig, explicit_w_root = _validate_contained_input_file(rig_path, wr_p, label="rig_path")
    out_p = Path(out_dir)
    _validate_out_dir_for_blender(out_p, explicit_w_root)

    try:
        raw_rig = json.loads(res_rig.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BlenderBridgeError(f"{res_rig}: invalid JSON ({exc})", code="invalid-spec-field") from exc

    val_rep = validate_rig25d(raw_rig)
    rig = val_rep["rig"]
    _eff_joint_shading = joint_shading if joint_shading is not None else _resolve_joint_shading(rig)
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

    bl_info = _require_supported_blender(blender_path)

    is_loop = action.strip().lower() in CYCLIC_ACTIONS
    ground_y = _resolve_procedural_ground_y(rig)
    poses = sample_action_poses(rig, action, num_frames, loop=is_loop, easing="smoothstep")
    durations = _frame_durations_with_ease(num_frames, action, poses)

    job, part_id_legend = _build_draft_rig_job_payload(
        rig,
        action=action,
        poses=poses,
        ground_y=ground_y,
        camera_view=camera_view,
        joint_shading=_eff_joint_shading,
    )
    diff_frames, norm_frames, pid_frames, raw_anchors, _meta = _run_blender_worker_and_read_passes(
        str(bl_info["path"]),
        job,
        num_frames=num_frames,
        timeout_sec=int(timeout_sec),
    )

    s3 = rig.get("style_3d") or {}
    is_cel_only = bool(s3.get("cel_only", False)) or (s3.get("surface_detail") is False)
    form_mode = "flat_cel" if is_cel_only else "volumetric_2d"
    pal_spec_str = ",".join(str(hx) for hx in rig["palette"])

    rep = quantize_blender_passes_to_m2_project(
        diffuse_frames=diff_frames,
        normal_frames=norm_frames,
        partid_frames=pid_frames,
        part_id_legend=part_id_legend,
        raw_anchors=raw_anchors,
        palette_spec=pal_spec_str,
        outline_mode=outline,
        form_mode=form_mode,
        joint_shading=_eff_joint_shading,
        ground_y=ground_y,
        action=action,
        out_dir=out_p,
        durations_ms=durations,
        normal_maps=bool(normal_maps),
        normal_y_convention=norm_conv,
        workspace_root=explicit_w_root,
        spec_name=f"{rig['archetype']}_{_slugify(action)}",
        loop=is_loop,
    )
    rep["backend"] = "blender"
    rep["blender_version"] = bl_info["version"]
    rep["blender_path"] = bl_info["path"]
    rep["archetype"] = rig["archetype"]
    rep["depth_swaps"] = []
    rep["vfx_frames"] = []
    return rep


def ingest_blender_asset(
    model_path: str | Path,
    *,
    action: Optional[str] = None,
    out_dir: str | Path,
    size: Tuple[int, int] = (64, 64),
    palette: str = "sweetie16",
    frames: int = 12,
    camera_view: str = "side",
    outline: str = "selective",
    joint_shading: str = "seamless",
    ground_y: Optional[int] = None,
    normal_maps: bool = True,
    normal_y_convention: str = "opengl",
    blender_path: Optional[str | Path] = None,
    timeout_sec: int = 180,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Ingest a `.blend`/`.glb`/`.gltf`/`.fbx` asset via headless Blender into a 4-layer M2 project."""
    if camera_view not in BLENDER_CAMERA_VIEWS:
        raise BlenderBridgeError(
            f"invalid-spec-field: camera_view must be one of {BLENDER_CAMERA_VIEWS}, got {camera_view!r}",
            code="invalid-spec-field",
        )
    if outline not in BLENDER_OUTLINE_MODES:
        raise BlenderBridgeError(
            f"invalid-spec-field: outline must be one of {BLENDER_OUTLINE_MODES}, got {outline!r}",
            code="invalid-spec-field",
        )
    if not isinstance(joint_shading, str) or joint_shading not in BLENDER_JOINT_SHADING_MODES:
        raise BlenderBridgeError(
            f"invalid-spec-field: joint_shading must be one of {BLENDER_JOINT_SHADING_MODES}, got {joint_shading!r}",
            code="invalid-spec-field",
        )
    if (
        not isinstance(size, (tuple, list))
        or len(size) != 2
        or not all(is_int_strict(v) and int(v) >= 8 for v in size)
    ):
        raise BlenderBridgeError(
            f"invalid-spec-field: size must be (width, height) integers >= 8, got {size!r}",
            code="invalid-spec-field",
        )
    w_c, h_c = int(size[0]), int(size[1])

    if not is_int_strict(frames) or int(frames) < 1:
        raise BlenderBridgeError(
            f"invalid-field-type: frames must be an integer >= 1, got {frames!r}",
            code="invalid-field-type",
        )
    n_frames = int(frames)

    if not is_int_strict(timeout_sec) or int(timeout_sec) < 1:
        raise BlenderBridgeError(
            f"invalid-field-type: timeout_sec must be integer >= 1, got {timeout_sec!r}",
            code="invalid-field-type",
        )
    try:
        norm_conv = normalize_y_convention(normal_y_convention)
    except ValueError as exc:
        raise BlenderBridgeError(str(exc), code="invalid-spec-field") from exc

    if ground_y is None:
        scale = min(w_c, h_c) / 64.0
        eff_ground_y = int(h_c - max(2, int(round(3.0 * scale))))
    else:
        if not is_int_strict(ground_y):
            raise BlenderBridgeError(
                f"invalid-field-type: ground_y must be an integer, got {ground_y!r}",
                code="invalid-field-type",
            )
        eff_ground_y = int(ground_y)
        if eff_ground_y < 0 or eff_ground_y >= h_c:
            raise BlenderBridgeError(
                f"invalid-spec-field: ground_y={eff_ground_y} out of bounds for canvas height {h_c}",
                code="invalid-spec-field",
            )

    wr_p = Path(workspace_root) if workspace_root is not None else None
    res_model, explicit_w_root = _validate_contained_input_file(model_path, wr_p, label="model_path")
    out_p = Path(out_dir)
    _validate_out_dir_for_blender(out_p, explicit_w_root)

    ext = res_model.suffix.lower()
    if ext not in SUPPORTED_3D_EXTENSIONS:
        raise BlenderBridgeError(
            f"invalid-spec-field: unsupported 3D asset format {ext!r}; expected one of {SUPPORTED_3D_EXTENSIONS}",
            code="invalid-spec-field",
        )

    # Validate palette containment before launching Blender
    pal_rgb = _load_contained_palette(palette, explicit_w_root)
    bl_info = _require_supported_blender(blender_path)

    job: Dict[str, Any] = {
        "mode": "ingest",
        "model_path": str(res_model),
        "action": action,
        "canvas_size": [w_c, h_c],
        "ground_y": eff_ground_y,
        "frames": n_frames,
        "camera_view": camera_view,
        "joint_shading": joint_shading,
        "palette_rgb": [[int(c[0]), int(c[1]), int(c[2])] for c in pal_rgb],
    }
    diff_frames, norm_frames, pid_frames, raw_anchors, meta = _run_blender_worker_and_read_passes(
        str(bl_info["path"]),
        job,
        num_frames=n_frames,
        timeout_sec=int(timeout_sec),
    )

    raw_legend = meta.get("part_id_legend") if isinstance(meta, dict) else None
    if isinstance(raw_legend, dict) and raw_legend:
        part_id_legend: Dict[str, Tuple[int, int, int]] = {
            str(k): (int(v[0]), int(v[1]), int(v[2]))
            for k, v in raw_legend.items()
        }
    else:
        part_id_legend = {"body": (255, 0, 0)}

    resolved_action = (
        action.strip()
        if isinstance(action, str) and action.strip()
        else str(meta.get("action") or "idle")
    )
    durations = [100] * n_frames
    spec_stem = _slugify(res_model.stem)
    act_slug = _slugify(resolved_action)

    rep = quantize_blender_passes_to_m2_project(
        diffuse_frames=diff_frames,
        normal_frames=norm_frames,
        partid_frames=pid_frames,
        part_id_legend=part_id_legend,
        raw_anchors=raw_anchors,
        palette_spec=palette,
        outline_mode=outline,
        form_mode="volumetric_2d",
        joint_shading=joint_shading,
        ground_y=eff_ground_y,
        action=resolved_action,
        out_dir=out_p,
        durations_ms=durations,
        normal_maps=bool(normal_maps),
        normal_y_convention=norm_conv,
        workspace_root=explicit_w_root,
        spec_name=f"{spec_stem}_{act_slug}",
    )
    rep["backend"] = "blender"
    rep["blender_version"] = bl_info["version"]
    rep["blender_path"] = bl_info["path"]
    rep["model_path"] = str(res_model)
    return rep
