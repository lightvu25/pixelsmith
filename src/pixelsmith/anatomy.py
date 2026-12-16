"""Level 1 Semantic Anatomy: schemas, containment, Policy B locks, M1 patch engine, and geometry validators."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw

from .grid import TRANSPARENT, Grid, load_grid
from .palette import CHARSET, MAX_COLORS

# ---------------------------------------------------------------------------
# Frozen Tier-3 heuristic defaults (exact parity with anatomy_params_frozen.json)
# ---------------------------------------------------------------------------

DEFAULT_MIN_SOCKET_RETAIN = 0.50
DEFAULT_HOLE_FWD_COV = 0.50
DEFAULT_HOLE_RECIP_COV = 0.50
DEFAULT_HOLE_THIN_SHIFT_OVERLAP = 0.50
DEFAULT_HOLE_RESIZE_MIN = 0.25
DEFAULT_HOLE_RESIZE_MAX = 2.0
DEFAULT_HOLE_RESIZE_ABS_PAD = 2
DEFAULT_HOLE_MAX_CENTROID_SHIFT = 1.75
DEFAULT_HOLE_MERGE_ABSORB = 0.50
DEFAULT_AREA_TOLERANCE = 0.25

FROZEN_PARAM_DEFAULTS: Dict[str, Any] = {
    "min_socket_retain": DEFAULT_MIN_SOCKET_RETAIN,
    "hole_fwd_cov": DEFAULT_HOLE_FWD_COV,
    "hole_recip_cov": DEFAULT_HOLE_RECIP_COV,
    "hole_thin_shift_overlap": DEFAULT_HOLE_THIN_SHIFT_OVERLAP,
    "hole_resize_min": DEFAULT_HOLE_RESIZE_MIN,
    "hole_resize_max": DEFAULT_HOLE_RESIZE_MAX,
    "hole_resize_abs_pad": DEFAULT_HOLE_RESIZE_ABS_PAD,
    "hole_max_centroid_shift": DEFAULT_HOLE_MAX_CENTROID_SHIFT,
    "hole_merge_absorb": DEFAULT_HOLE_MERGE_ABSORB,
    "default_area_tolerance": DEFAULT_AREA_TOLERANCE,
}

# Sentinel IDs in PartGrid
PART_NONE = -1
PART_UNKNOWN = -2

# Pixel provenance in M1 FrameState
PROV_EMPTY = 0
PROV_BASE_STATIONARY = 1
PROV_DISPLACED = 2
PROV_NEWLY_PAINTED = 3

# Shared frame-role & active-deform helpers (used across M1, M2, animlint, and QA)
_DEFORM_FRAME_ROLES = frozenset({"breakdown_smear", "impact_squash", "overshoot"})


def _bp_part_has_transform(
    bp: Any,
    part_name: str,
    *,
    allow_rigid_3d_rot: bool,
) -> bool:
    """Return True if a MoldFrameBlueprint warps or 3D-rotates `part_name`."""
    if bp is None:
        return False
    pts = getattr(bp, "part_transforms", None) or {}
    xf = pts.get(part_name)
    if xf is None:
        for cand in pts.values():
            if isinstance(cand, Mapping) and cand.get("part") == part_name:
                xf = cand
                break
    if not isinstance(xf, Mapping):
        return False
    kind = str(xf.get("kind", "soft"))
    is_rigid = kind in ("rigid", "rigid_prop")
    if not is_rigid:
        s_pts = xf.get("src_pts") or []
        d_pts = xf.get("dst_pts") or []
        if len(s_pts) != len(d_pts) or (
            len(s_pts) > 0
            and not bool(
                np.allclose(
                    np.asarray(s_pts, dtype=np.float64),
                    np.asarray(d_pts, dtype=np.float64),
                    atol=1e-6,
                )
            )
        ):
            return True
        sq_m = xf.get("squash_matrix")
        if sq_m is not None and not bool(
            np.allclose(np.asarray(sq_m, dtype=np.float64), np.eye(2), atol=1e-6)
        ):
            return True
        if abs(float(xf.get("scale_x", 1.0)) - 1.0) > 1e-6 or abs(float(xf.get("scale_y", 1.0)) - 1.0) > 1e-6:
            return True
    if allow_rigid_3d_rot or not is_rigid:
        for key in ("yaw_deg", "pitch_deg", "roll_deg", "rot_deg"):
            if abs(float(xf.get(key, 0.0))) > 1e-3:
                return True
    return False


def _is_deform_role_area_drift_exempt(
    frame_role: Optional[str],
    *,
    a0: int,
    af: int,
    eff_af: float,
    has_active_deform: bool,
) -> bool:
    """Bounded area-drift exemption on declared deform roles (never exempts erasure af == 0)."""
    if af <= 0 or a0 <= 0 or not has_active_deform or frame_role not in _DEFORM_FRAME_ROLES:
        return False
    if frame_role == "breakdown_smear":
        return (0.50 * a0) <= eff_af <= (3.5 * a0)
    return (abs(eff_af - a0) / a0) <= 0.50


def _m1_part_has_active_deform(
    st: "M1FrameState",
    anat: "AnatomySpec",
    part_name: str,
    pdef: Any,
    *,
    mold_blueprint: Optional[Any] = None,
    allow_mold_rigid_rot: bool = False,
) -> bool:
    """Return True if visible M1 pixels of `part_name` carry deform, smear, or polish provenance."""
    if _bp_part_has_transform(mold_blueprint, part_name, allow_rigid_3d_rot=allow_mold_rigid_rot):
        return True
    pm = (st.part_grid == pdef.index) & (st.grid.data >= 0)
    if not pm.any():
        return False
    if st.lineage is not None:
        from .provenance import LINEAGE_LOCAL_DEFORM, LINEAGE_VFX_SMEAR

        cls_vals = st.lineage.lineage_class[pm]
        return bool(((cls_vals == LINEAGE_LOCAL_DEFORM) | (cls_vals == LINEAGE_VFX_SMEAR)).any())
    pvals = st.prov[pm]
    if bool((pvals == PROV_NEWLY_PAINTED).any()):
        return True
    if bool((pvals == PROV_DISPLACED).any()) and not st.rigid.get(part_name, True):
        return True
    return False

# ---------------------------------------------------------------------------
# Exceptions (shared hierarchy so PatchError / AnatomyError / LockError -> SpecError)
# ---------------------------------------------------------------------------


class SpecError(ValueError):
    """Spec or validation failure with an optional canonical error code."""

    def __init__(self, message: str, code: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code


class PatchError(SpecError):
    """A patch could not be applied. Message includes line number and optional code."""


class AnatomyError(SpecError):
    """Semantic anatomy configuration, containment, or Frame-0 ownership error."""


class LockError(SpecError):
    """Policy B rig lock verification failure (non-ignorable under --require-lock)."""

    def __init__(self, message: str, code: str = "lock-invalidated") -> None:
        super().__init__(message, code=code)


# ---------------------------------------------------------------------------
# Schema / Containment / Canonical Hashing (R54-2 / B6 / B7)
# ---------------------------------------------------------------------------

_ANAT_TOP_REQ = {"schema", "master", "parts_grid", "handedness", "parts", "joints"}
_ANAT_TOP_OPT = {"groups", "overlaps", "separations", "occlusions", "cavities"}
_ANAT_GROUP_KEYS = {"members"}
_ANAT_PART_REQ = {"parent", "topology", "connectivity"}
_ANAT_PART_OPT = {"mirror_of", "is_attachment_unit", "area_tolerance", "forbidden_contacts", "allowed_contacts", "ephemeral_vfx"}
_ANAT_JOINT_REQ = {"child", "connectivity", "min_contact_edges"}
_ANAT_JOINT_OPT = {"anchor_box", "allowed_contact", "pin_policy"}
_ANAT_PIN_REQ = {"mode"}
_ANAT_PIN_OPT = {"frames", "anchor_region", "coordinate_space"}
_ANAT_OVERLAP_REQ = {"id", "occluder", "behind", "region", "coordinate_space"}
_ANAT_OVERLAP_OPT = {"frames"}
_ANAT_SEP_REQ = {"id", "child", "frames", "min_gap_px"}
_ANAT_SEP_OPT = {"max_distance_px"}
_ANAT_OCC_REQ = {"id", "part", "occluded_by", "frames", "region", "coordinate_space"}
_ANAT_OCC_OPT = {"complete_occlusion", "bridges_parent_joint", "bridges_topology"}
_ANAT_CAV_REQ = {"id", "part", "frames", "region", "coordinate_space"}
_LOCK_KEYS = {"schema", "mode", "canonicalization", "files"}
_LOCK_OPT_KEYS = {"mold_rig"}
_LOCK_MOLD_RIG_KEYS = {"path", "sha256"}
_FROZEN_PARAM_KEYS = {"schema", *FROZEN_PARAM_DEFAULTS.keys(), "calibration_log_sha256"}

_SPACE_PIN = {"world_master"}
_SPACE_OVERLAP = {"behind_master", "occluder_master", "world_master"}
_SPACE_OCCLUSION = {"occluder_master", "part_master", "world_master"}
_SPACE_CAVITY = {"part_master", "world_master"}

PARTS_HEADER = "pixelsmith-parts v1"


def is_int_strict(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_num_strict(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def is_symlink_or_junction(p: Path) -> bool:
    if p.is_symlink():
        return True
    if os.name == "nt" and hasattr(os.path, "isjunction"):
        return bool(os.path.isjunction(p))
    return False


def canonical_sha256(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        obj = json.loads(text)
        payload = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    else:
        payload = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def check_no_approval_keys(obj: Any, err_cls: type[SpecError] = AnatomyError) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if kl == "approved" or kl.startswith("approval"):
                raise err_cls(f"ai-approval-field-forbidden: {k!r} is forbidden", code="ai-approval-field-forbidden")
            check_no_approval_keys(v, err_cls=err_cls)
    elif isinstance(obj, list):
        for item in obj:
            check_no_approval_keys(item, err_cls=err_cls)


def check_closed_keys(
    obj: Any,
    required: Set[str],
    optional: Set[str],
    ctx: str,
    err_cls: type[SpecError] = AnatomyError,
) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        raise err_cls(f"invalid-field-type: {ctx} must be an object", code="invalid-field-type")
    extra = set(obj.keys()) - (required | optional)
    if extra:
        raise err_cls(
            f"unknown-schema-field: {ctx} contains unknown field(s) {sorted(extra)}",
            code="unknown-schema-field",
        )
    missing = required - set(obj.keys())
    if missing:
        raise err_cls(
            f"invalid-spec-field: {ctx} missing required field(s) {sorted(missing)}",
            code="invalid-spec-field",
        )
    return obj


def establish_trusted_workspace_root(
    entry_path: Path,
    workspace_root: Optional[Path | str] = None,
    err_cls: type[SpecError] = SpecError,
) -> Path:
    if workspace_root is not None:
        wr = Path(workspace_root)
        if is_symlink_or_junction(wr):
            raise err_cls("path-escapes-trusted-root: workspace_root is a symlink/junction", code="path-escapes-trusted-root")
        if not wr.exists() or not wr.is_dir():
            raise err_cls("untrusted-workspace-root: workspace_root does not exist or is not a directory", code="untrusted-workspace-root")
        resolved = wr.resolve(strict=True)
        if resolved == resolved.parent:
            raise err_cls("untrusted-workspace-root: filesystem root is forbidden", code="untrusted-workspace-root")
        return resolved

    cur = Path(os.path.abspath(entry_path)).parent
    while cur != cur.parent:
        if (cur / ".git").exists() or (cur / "pyproject.toml").exists():
            if is_symlink_or_junction(cur):
                raise err_cls("path-escapes-trusted-root: workspace root is a symlink/junction", code="path-escapes-trusted-root")
            resolved = cur.resolve(strict=True)
            if resolved == resolved.parent:
                raise err_cls("untrusted-workspace-root: filesystem root is forbidden", code="untrusted-workspace-root")
            return resolved
        cur = cur.parent
    raise err_cls(
        "untrusted-workspace-root: pass --workspace-root or place inside a workspace with .git/pyproject.toml",
        code="untrusted-workspace-root",
    )


def validate_rel_posix_syntax(
    rel: Any,
    max_leading_up: int = 0,
    err_cls: type[SpecError] = SpecError,
) -> List[str]:
    if not isinstance(rel, str) or not rel:
        raise err_cls(f"invalid-relative-path: expected non-empty POSIX path, got {rel!r}", code="invalid-relative-path")
    if "\x00" in rel or "\\" in rel or rel.startswith("/") or ":" in rel or "//" in rel:
        raise err_cls(f"invalid-relative-path: invalid syntax {rel!r}", code="invalid-relative-path")
    segs = rel.split("/")
    if "." in segs:
        raise err_cls(f"invalid-relative-path: '.' segment forbidden in {rel!r}", code="invalid-relative-path")
    leading_up = 0
    for s in segs:
        if s == "..":
            leading_up += 1
        else:
            break
    if any(s == ".." for s in segs[leading_up:]):
        raise err_cls(f"invalid-relative-path: embedded '..' in {rel!r}", code="invalid-relative-path")
    if leading_up > max_leading_up:
        raise err_cls(
            f"invalid-relative-path: at most {max_leading_up} leading '..' allowed in {rel!r}",
            code="invalid-relative-path",
        )
    return segs


def _longest_workspace_prefix(dir_abs: Path, workspace_root: Path, err_cls: type[SpecError]) -> Path:
    chain: List[Path] = []
    cur = dir_abs
    while True:
        chain.append(cur)
        if cur == cur.parent:
            break
        cur = cur.parent
    for cand in chain:  # dir_abs down to root -> first match is longest prefix
        if cand.exists() and not is_symlink_or_junction(cand):
            try:
                if cand.resolve(strict=True) == workspace_root:
                    return cand
            except OSError:
                continue
    raise err_cls(
        f"path-escapes-trusted-root: {dir_abs} is outside workspace_root {workspace_root}",
        code="path-escapes-trusted-root",
    )


def _walk_contained_dir(dir_abs: Path, p0: Path, bound_root: Path, workspace_root: Path, err_cls: type[SpecError]) -> Path:
    walk = p0
    for seg in dir_abs.relative_to(p0).parts:
        walk = walk / seg
        if is_symlink_or_junction(walk):
            raise err_cls(f"path-escapes-trusted-root: symlink/junction {walk}", code="path-escapes-trusted-root")
        if not walk.exists():
            raise err_cls(f"missing-referenced-file: missing directory {walk}", code="missing-referenced-file")
        res = walk.resolve(strict=True)
        if not res.is_relative_to(workspace_root):
            raise err_cls(f"path-escapes-trusted-root: {walk} escapes workspace", code="path-escapes-trusted-root")
    resolved_dir = dir_abs.resolve(strict=True)
    if not resolved_dir.is_relative_to(bound_root) or not resolved_dir.is_relative_to(workspace_root):
        raise err_cls(f"path-escapes-trusted-root: {resolved_dir} escapes trusted root", code="path-escapes-trusted-root")
    return resolved_dir


def verify_entry_contained(
    entry_path: Path,
    workspace_root: Path,
    err_cls: type[SpecError] = SpecError,
) -> Tuple[Path, Path]:
    entry_abs = Path(os.path.abspath(entry_path))
    parent_abs = entry_abs.parent
    p0 = _longest_workspace_prefix(parent_abs, workspace_root, err_cls)
    resolved_dir = _walk_contained_dir(parent_abs, p0, workspace_root, workspace_root, err_cls)
    if is_symlink_or_junction(entry_abs):
        raise err_cls(f"path-escapes-trusted-root: symlink/junction entry {entry_abs}", code="path-escapes-trusted-root")
    if not entry_abs.exists():
        raise err_cls(f"missing-referenced-file: {entry_abs}", code="missing-referenced-file")
    if not entry_abs.is_file():
        raise err_cls(f"missing-referenced-file: {entry_abs} is not a file", code="missing-referenced-file")
    resolved_entry = entry_abs.resolve(strict=True)
    if not resolved_entry.is_relative_to(resolved_dir) or not resolved_entry.is_relative_to(workspace_root):
        raise err_cls(f"path-escapes-trusted-root: {resolved_entry} escapes trusted root", code="path-escapes-trusted-root")
    return resolved_entry, resolved_dir


def resolve_contained_file(
    base_dir: Path,
    rel: Any,
    bound_root: Path,
    workspace_root: Path,
    max_leading_up: int = 0,
    err_cls: type[SpecError] = SpecError,
) -> Path:
    segs = validate_rel_posix_syntax(rel, max_leading_up=max_leading_up, err_cls=err_cls)
    cur = base_dir
    for seg in segs[:-1]:
        if seg == "..":
            cur = cur.parent
        else:
            cur = cur / seg
            if is_symlink_or_junction(cur):
                raise err_cls(f"path-escapes-trusted-root: symlink/junction {cur}", code="path-escapes-trusted-root")
            if not cur.exists():
                raise err_cls(f"missing-referenced-file: {cur}", code="missing-referenced-file")
            res = cur.resolve(strict=True)
            if not res.is_relative_to(workspace_root):
                raise err_cls(f"path-escapes-trusted-root: {res} escapes workspace", code="path-escapes-trusted-root")
    target = cur / segs[-1]
    if is_symlink_or_junction(target):
        raise err_cls(f"path-escapes-trusted-root: symlink/junction {target}", code="path-escapes-trusted-root")
    if not target.exists():
        raise err_cls(f"missing-referenced-file: {target}", code="missing-referenced-file")
    if not target.is_file():
        raise err_cls(f"missing-referenced-file: {target} is not a file", code="missing-referenced-file")
    resolved = target.resolve(strict=True)
    if not resolved.is_relative_to(bound_root) or not resolved.is_relative_to(workspace_root):
        raise err_cls(f"path-escapes-trusted-root: {resolved} escapes bound root", code="path-escapes-trusted-root")
    return resolved


# ---------------------------------------------------------------------------
# .parts Text Grid Reader / Writer (verbatim rows after ---)
# ---------------------------------------------------------------------------


def parse_parts_grid(text: str, part_names: Optional[Sequence[str]] = None) -> Tuple[np.ndarray, List[str]]:
    """Parse a pixelsmith-parts v1 grid cleanly without stripping '#' inside body rows.

    Returns ``(int16 array (H, W), index_to_part_name)`` where ``-1 = NONE``,
    ``-2 = UNKNOWN``, and ``0..N-1`` map into the returned part name list.
    """
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm.endswith("\n"):
        norm = norm[:-1]
    lines = norm.split("\n")
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or lines[i].strip() != PARTS_HEADER:
        raise AnatomyError(f"invalid-parts-header: first line must be {PARTS_HEADER!r}", code="invalid-spec-field")
    i += 1
    size: Optional[Tuple[int, int]] = None
    in_parts = False
    sep: Optional[int] = None
    char_to_name: Dict[str, str] = {}
    legend_names: List[str] = []
    for j in range(i, len(lines)):
        s = lines[j].strip()
        if s == "---":
            sep = j
            break
        if not s or s.startswith("#"):
            continue
        if s.startswith("size "):
            try:
                w_s, h_s = s[5:].lower().split("x")
                size = (int(w_s), int(h_s))
            except ValueError as exc:
                raise AnatomyError(f"bad size line {s!r} in .parts", code="invalid-spec-field") from exc
        elif s == "parts":
            in_parts = True
        elif in_parts:
            toks = s.split()
            if len(toks) != 2:
                raise AnatomyError(f"bad .parts legend entry {s!r}", code="invalid-spec-field")
            ch, pid = toks
            if ch == ".":
                continue
            if ch == "?":
                continue
            if ch not in CHARSET:
                raise AnatomyError(f"invalid .parts legend key {ch!r}", code="invalid-spec-field")
            if ch in char_to_name:
                raise AnatomyError(f"duplicate .parts legend key {ch!r}", code="invalid-spec-field")
            char_to_name[ch] = pid
            if len(char_to_name) > MAX_COLORS:
                raise AnatomyError("legend-capacity-exceeded: >62 parts in .parts legend", code="legend-capacity-exceeded")
            if pid not in legend_names:
                legend_names.append(pid)

    if sep is None:
        raise AnatomyError("missing '---' separator in .parts file", code="invalid-spec-field")
    rows = lines[sep + 1 :]
    if not rows:
        raise AnatomyError("empty body in .parts file", code="invalid-spec-field")
    w = len(rows[0])
    h = len(rows)
    if size is not None and size != (w, h):
        raise AnatomyError(f"grid-dimension-mismatch: .parts header {size[0]}x{size[1]} vs {w}x{h}", code="grid-dimension-mismatch")

    ordered_names = list(part_names) if part_names is not None else legend_names
    name_to_idx = {name: idx for idx, name in enumerate(ordered_names)}
    if part_names is not None:
        for pid in char_to_name.values():
            if pid not in name_to_idx:
                raise AnatomyError(
                    f"unknown-part-in-parts-grid: {pid!r} not in anatomy.parts",
                    code="unknown-part-in-parts-grid",
                )

    char_to_idx = {".": PART_NONE, "?": PART_UNKNOWN}
    for ch, pid in char_to_name.items():
        char_to_idx[ch] = name_to_idx[pid]

    arr = np.empty((h, w), dtype=np.int16)
    for y, row in enumerate(rows):
        if len(row) != w:
            raise AnatomyError(f".parts row {y} has length {len(row)}, expected {w}", code="grid-dimension-mismatch")
        for x, ch in enumerate(row):
            if ch not in char_to_idx:
                raise AnatomyError(
                    f"unknown-part-in-parts-grid: row {y} col {x} char {ch!r} is not in legend",
                    code="unknown-part-in-parts-grid",
                )
            arr[y, x] = char_to_idx[ch]
    return arr, ordered_names


def load_parts_grid(path: str, part_names: Optional[Sequence[str]] = None) -> Tuple[np.ndarray, List[str]]:
    p = Path(path)
    if not p.exists():
        raise AnatomyError(f"missing-referenced-file: {path}", code="missing-referenced-file")
    return parse_parts_grid(p.read_text(encoding="utf-8"), part_names=part_names)


def format_parts_grid(data: np.ndarray, part_names: Sequence[str]) -> str:
    h, w = data.shape
    used = sorted({int(v) for v in np.unique(data) if v >= 0})
    if len(used) > MAX_COLORS:
        raise AnatomyError("legend-capacity-exceeded: >62 parts", code="legend-capacity-exceeded")
    idx_to_char: Dict[int, str] = {}
    lines = [PARTS_HEADER, f"size {w}x{h}", "parts", ". none", "? unknown"]
    for slot, pidx in enumerate(used):
        ch = CHARSET[slot]
        idx_to_char[pidx] = ch
        lines.append(f"{ch} {part_names[pidx]}")
    lines.append("---")
    for row in data.tolist():
        chars: List[str] = []
        for v in row:
            if v == PART_NONE:
                chars.append(".")
            elif v == PART_UNKNOWN:
                chars.append("?")
            else:
                chars.append(idx_to_char[int(v)])
        lines.append("".join(chars))
    return "\n".join(lines) + "\n"


def save_parts_grid(path: str, data: np.ndarray, part_names: Sequence[str]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(format_parts_grid(data, part_names).encode("utf-8"))


# ---------------------------------------------------------------------------
# Frozen Tier-3 Params Schema Loader
# ---------------------------------------------------------------------------


def load_frozen_params(path: str) -> Dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise AnatomyError(f"missing-referenced-file: {path}", code="missing-referenced-file")
    raw = json.loads(p.read_text(encoding="utf-8"))
    check_no_approval_keys(raw)
    check_closed_keys(raw, _FROZEN_PARAM_KEYS, set(), "anatomy_params_frozen.json")
    if raw["schema"] != "pixelsmith-anatomy-params/1":
        raise AnatomyError("invalid-spec-field: bad anatomy_params schema", code="invalid-spec-field")
    for k in (
        "min_socket_retain",
        "hole_fwd_cov",
        "hole_recip_cov",
        "hole_thin_shift_overlap",
        "hole_resize_min",
        "hole_resize_max",
        "hole_max_centroid_shift",
        "hole_merge_absorb",
        "default_area_tolerance",
    ):
        if not is_num_strict(raw[k]):
            raise AnatomyError(f"invalid-field-type: {k}", code="invalid-field-type")
    if not is_int_strict(raw["hole_resize_abs_pad"]) or int(raw["hole_resize_abs_pad"]) < 0:
        raise AnatomyError("invalid-field-type: hole_resize_abs_pad", code="invalid-field-type")
    cs = float(raw["hole_max_centroid_shift"])
    if not (0.0 < cs < 2.0):
        raise AnatomyError(
            f"invalid-spec-field: hole_max_centroid_shift={cs} must lie strictly in (0, 2)",
            code="invalid-spec-field",
        )
    sha = raw["calibration_log_sha256"]
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise AnatomyError("invalid-field-type: calibration_log_sha256", code="invalid-field-type")
    return dict(raw)


# ---------------------------------------------------------------------------
# Anatomy Spec Dataclasses & Strict Validator
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PartDef:
    name: str
    index: int
    parent: Optional[str]
    mirror_of: Optional[str]
    is_attachment_unit: bool
    topology_mode: str  # "single" | "multi"
    max_components: int
    connectivity: int  # 4 | 8
    area_tolerance: Optional[float]
    forbidden_contacts: Tuple[str, ...]
    allowed_contacts: Tuple[str, ...]
    ephemeral_vfx: bool = False


@dataclass(frozen=True)
class PinPolicy:
    mode: str  # "none" | "whole_unit" | "tip_contact"
    frames: Any  # "all" | Tuple[str, ...]
    anchor_region: Optional[Tuple[int, int, int, int]]
    coordinate_space: str = "world_master"


@dataclass(frozen=True)
class JointDef:
    id: str
    child: str
    connectivity: int
    min_contact_edges: int
    anchor_box: Optional[Tuple[int, int, int, int]]
    allowed_contact: Optional[Tuple[int, int, int, int]]
    pin_policy: PinPolicy


@dataclass(frozen=True)
class OverlapRule:
    id: str
    occluder: str
    behind: str
    region: Tuple[int, int, int, int]
    coordinate_space: str
    frames: Any  # "all" | Tuple[str, ...]


@dataclass(frozen=True)
class SeparationRule:
    id: str
    child: str
    frames: Any  # "all" | Tuple[str, ...]
    min_gap_px: float
    max_distance_px: Optional[float]


@dataclass(frozen=True)
class OcclusionRule:
    id: str
    part: str
    occluded_by: str
    frames: Tuple[str, ...]
    region: Tuple[int, int, int, int]
    coordinate_space: str
    complete_occlusion: bool
    bridges_parent_joint: bool
    bridges_topology: bool


@dataclass(frozen=True)
class CavityRule:
    id: str
    part: str
    frames: Tuple[str, ...]
    region: Tuple[int, int, int, int]
    coordinate_space: str


@dataclass
class AnatomySpec:
    path: Path
    workspace_root: Path
    master_path: Path
    parts_grid_path: Path
    master_grid: Grid
    parts_grid: np.ndarray  # int16 (H, W)
    part_names: Tuple[str, ...]
    part_to_idx: Dict[str, int]
    handedness: str
    groups: Dict[str, Tuple[str, ...]]
    parts: Dict[str, PartDef]
    children_by_part: Dict[str, Tuple[str, ...]]
    joints: Dict[str, JointDef]
    joint_by_child: Dict[str, JointDef]
    overlaps: Tuple[OverlapRule, ...]
    separations: Tuple[SeparationRule, ...]
    occlusions: Tuple[OcclusionRule, ...]
    cavities: Tuple[CavityRule, ...]

    @property
    def width(self) -> int:
        return self.master_grid.width

    @property
    def height(self) -> int:
        return self.master_grid.height

    def expand_ref(self, ref: str) -> Set[str]:
        if ref.startswith("group:"):
            gid = ref[6:]
            if gid not in self.groups:
                raise AnatomyError(f"unknown-reference-id: {ref!r}", code="unknown-reference-id")
            return set(self.groups[gid])
        if ref not in self.parts:
            raise AnatomyError(f"unknown-reference-id: {ref!r}", code="unknown-reference-id")
        return {ref}

    def expand_refs(self, refs: Iterable[str]) -> Set[str]:
        out: Set[str] = set()
        for r in refs:
            out |= self.expand_ref(r)
        return out

    def mirror_name(self, name: str) -> str:
        m = self.parts[name].mirror_of
        return m if m is not None else name

    def strict_descendants(self, part_name: str) -> Set[str]:
        out: Set[str] = set()
        q = deque(self.children_by_part.get(part_name, ()))
        while q:
            c = q.popleft()
            if c not in out:
                out.add(c)
                q.extend(self.children_by_part.get(c, ()))
        return out


def _check_rect_box(rect: Any, w: int, h: int, ctx: str) -> Tuple[int, int, int, int]:
    if not isinstance(rect, list) or len(rect) != 4 or not all(is_int_strict(v) for v in rect):
        raise AnatomyError(f"invalid-field-type: {ctx} must be [x,y,w,h]", code="invalid-field-type")
    rx, ry, rw, rh = (int(v) for v in rect)
    if rw < 1 or rh < 1 or rx < 0 or ry < 0 or rx + rw > w or ry + rh > h:
        raise AnatomyError(
            f"rect-out-of-bounds: {ctx}={rect} outside {w}x{h} canvas",
            code="rect-out-of-bounds",
        )
    return rx, ry, rw, rh


def _validate_frames_field(
    val: Any,
    *,
    allow_all: bool,
    valid_frame_ids: Optional[Set[str]],
    ctx: str,
) -> Any:
    if val == "all":
        if not allow_all:
            raise AnatomyError(
                f"invalid-occlusion-or-cavity-frames: {ctx}.frames='all' forbidden",
                code="invalid-occlusion-or-cavity-frames",
            )
        return "all"
    if not isinstance(val, list):
        raise AnatomyError(f"invalid-field-type: {ctx}.frames must be 'all' or list", code="invalid-field-type")
    if len(val) == 0:
        err = "invalid-occlusion-or-cavity-frames" if not allow_all else "empty-frame-list"
        raise AnatomyError(f"{err}: {ctx}.frames cannot be empty", code=err)
    out: List[str] = []
    for fid in val:
        if not isinstance(fid, str) or not fid:
            raise AnatomyError(f"invalid-field-type: frame id {fid!r}", code="invalid-field-type")
        if valid_frame_ids is not None and fid not in valid_frame_ids:
            raise SpecError(f"unknown-frame-in-anatomy-rule: {ctx} references unknown frame {fid!r}", code="unknown-frame-in-anatomy-rule")
        out.append(fid)
    return tuple(out)


def load_anatomy(
    path: str,
    workspace_root: Optional[Path | str] = None,
    valid_frame_ids: Optional[Set[str]] = None,
    bound_root: Optional[Path] = None,
) -> AnatomySpec:
    p = Path(path)
    w_root = establish_trusted_workspace_root(p, workspace_root=workspace_root, err_cls=AnatomyError)
    res_path, res_dir = verify_entry_contained(p, w_root, err_cls=AnatomyError)
    b_root = bound_root if bound_root is not None else res_dir
    if not res_path.is_relative_to(b_root):
        raise AnatomyError(f"path-escapes-trusted-root: {res_path} escapes bound root", code="path-escapes-trusted-root")

    try:
        raw = json.loads(res_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AnatomyError(f"invalid JSON in {res_path}: {exc}", code="invalid-spec-field") from exc

    check_no_approval_keys(raw, err_cls=AnatomyError)
    check_closed_keys(raw, _ANAT_TOP_REQ, _ANAT_TOP_OPT, "anatomy.json")
    if raw["schema"] != "pixelsmith-anatomy/1":
        raise AnatomyError("invalid-spec-field: anatomy schema must be 'pixelsmith-anatomy/1'", code="invalid-spec-field")

    handedness = raw["handedness"]
    if handedness not in ("character", "viewer", "none"):
        raise AnatomyError(f"invalid-handedness: {handedness!r}", code="invalid-handedness")

    master_p = resolve_contained_file(res_dir, raw["master"], res_dir, w_root, max_leading_up=0, err_cls=AnatomyError)
    parts_p = resolve_contained_file(res_dir, raw["parts_grid"], res_dir, w_root, max_leading_up=0, err_cls=AnatomyError)
    master_grid = load_grid(str(master_p))
    w, h = master_grid.width, master_grid.height

    raw_parts = raw["parts"]
    if not isinstance(raw_parts, dict) or not raw_parts:
        raise AnatomyError("invalid-spec-field: anatomy.parts must be a non-empty map", code="invalid-spec-field")
    if len(raw_parts) > MAX_COLORS:
        raise AnatomyError("legend-capacity-exceeded: >62 parts", code="legend-capacity-exceeded")

    part_names = tuple(raw_parts.keys())
    part_to_idx = {name: idx for idx, name in enumerate(part_names)}

    raw_groups = raw.get("groups", {})
    if not isinstance(raw_groups, dict):
        raise AnatomyError("invalid-field-type: groups", code="invalid-field-type")
    groups: Dict[str, Tuple[str, ...]] = {}
    part_group_owner: Dict[str, str] = {}
    for gid, gobj in raw_groups.items():
        check_closed_keys(gobj, _ANAT_GROUP_KEYS, set(), f"groups.{gid}")
        members = gobj["members"]
        if not isinstance(members, list) or not members or len(set(members)) != len(members):
            raise AnatomyError(f"invalid-spec-field: groups.{gid}.members must be non-empty unique list", code="invalid-spec-field")
        for m in members:
            if m not in part_to_idx:
                raise AnatomyError(f"unknown-reference-id: groups.{gid} references unknown part {m!r}", code="unknown-reference-id")
            if m in part_group_owner:
                raise AnatomyError(f"part-in-multiple-groups: {m!r}", code="part-in-multiple-groups")
            part_group_owner[m] = gid
        groups[gid] = tuple(members)

    def _expand_local_ref(ref: Any, ctx: str) -> Set[str]:
        if not isinstance(ref, str):
            raise AnatomyError(f"invalid-field-type: {ctx}", code="invalid-field-type")
        if ref.startswith("group:"):
            gid = ref[6:]
            if gid not in groups:
                raise AnatomyError(f"unknown-reference-id: {ctx} unknown group {ref!r}", code="unknown-reference-id")
            return set(groups[gid])
        if ref not in part_to_idx:
            raise AnatomyError(f"unknown-reference-id: {ctx} unknown part {ref!r}", code="unknown-reference-id")
        return {ref}

    parts: Dict[str, PartDef] = {}
    for idx, (pid, pobj) in enumerate(raw_parts.items()):
        if isinstance(pobj, dict) and "group" in pobj:
            raise AnatomyError(f"duplicate-relationship-field: parts.{pid}.group forbidden", code="duplicate-relationship-field")
        check_closed_keys(pobj, _ANAT_PART_REQ, _ANAT_PART_OPT, f"parts.{pid}")
        parent = pobj["parent"]
        if parent is not None:
            if not isinstance(parent, str):
                raise AnatomyError(f"invalid-field-type: parts.{pid}.parent", code="invalid-field-type")
            if parent == pid:
                raise AnatomyError(f"invalid-self-reference: parts.{pid}.parent == self", code="invalid-self-reference")
            if parent not in part_to_idx:
                raise AnatomyError(f"unknown-reference-id: parts.{pid}.parent={parent!r}", code="unknown-reference-id")

        mirror_of = pobj.get("mirror_of")
        if mirror_of is not None:
            if not isinstance(mirror_of, str) or mirror_of not in part_to_idx:
                raise AnatomyError(f"unknown-reference-id: parts.{pid}.mirror_of={mirror_of!r}", code="unknown-reference-id")
            if mirror_of == pid:
                raise AnatomyError(f"asymmetric-mirror-of: parts.{pid}.mirror_of == self", code="asymmetric-mirror-of")

        is_att = pobj.get("is_attachment_unit", False)
        if not isinstance(is_att, bool):
            raise AnatomyError(f"invalid-field-type: parts.{pid}.is_attachment_unit", code="invalid-field-type")

        eph_vfx = pobj.get("ephemeral_vfx", False)
        if not isinstance(eph_vfx, bool):
            raise AnatomyError(f"invalid-field-type: parts.{pid}.ephemeral_vfx", code="invalid-field-type")
        if eph_vfx and parent is not None:
            raise AnatomyError(
                f"invalid-spec-field: parts.{pid}.ephemeral_vfx=true requires parent=null",
                code="invalid-spec-field",
            )

        conn = pobj["connectivity"]
        if not is_int_strict(conn) or conn not in (4, 8):
            raise AnatomyError(f"invalid-field-type: parts.{pid}.connectivity={conn!r}", code="invalid-field-type")

        topo = pobj["topology"]
        if topo == "single":
            t_mode, max_comp = "single", 1
        elif isinstance(topo, dict):
            check_closed_keys(topo, {"mode", "max_components"}, set(), f"parts.{pid}.topology")
            if topo["mode"] != "multi" or not is_int_strict(topo["max_components"]) or topo["max_components"] < 2:
                raise AnatomyError(f"invalid-spec-field: bad topology on {pid!r}", code="invalid-spec-field")
            t_mode, max_comp = "multi", int(topo["max_components"])
        else:
            raise AnatomyError(f"invalid-field-type: parts.{pid}.topology", code="invalid-field-type")

        area_tol_raw = pobj.get("area_tolerance", DEFAULT_AREA_TOLERANCE)
        if area_tol_raw is None:
            area_tol: Optional[float] = None
        elif is_num_strict(area_tol_raw) and float(area_tol_raw) >= 0.0:
            area_tol = float(area_tol_raw)
        else:
            raise AnatomyError(f"invalid-field-type: parts.{pid}.area_tolerance", code="invalid-field-type")

        forb_raw = pobj.get("forbidden_contacts", [])
        allow_raw = pobj.get("allowed_contacts", [])
        if not isinstance(forb_raw, list) or not isinstance(allow_raw, list):
            raise AnatomyError(f"invalid-field-type: contacts on {pid!r}", code="invalid-field-type")
        forb_exp: Set[str] = set()
        for ref in forb_raw:
            exp = _expand_local_ref(ref, f"parts.{pid}.forbidden_contacts")
            if pid in exp or (parent is not None and parent in exp):
                raise AnatomyError(
                    f"invalid-self-reference: parts.{pid}.forbidden_contacts targets self or parent",
                    code="invalid-self-reference",
                )
            forb_exp |= exp
        allow_exp: Set[str] = set()
        for ref in allow_raw:
            exp = _expand_local_ref(ref, f"parts.{pid}.allowed_contacts")
            if pid in exp:
                raise AnatomyError(f"invalid-self-reference: parts.{pid}.allowed_contacts targets self", code="invalid-self-reference")
            allow_exp |= exp
        if forb_exp & allow_exp:
            raise AnatomyError(
                f"conflicting-allowed-and-forbidden-contact: on {pid!r}",
                code="conflicting-allowed-and-forbidden-contact",
            )

        parts[pid] = PartDef(
            name=pid,
            index=idx,
            parent=parent,
            mirror_of=mirror_of,
            is_attachment_unit=is_att,
            topology_mode=t_mode,
            max_components=max_comp,
            connectivity=int(conn),
            area_tolerance=area_tol,
            forbidden_contacts=tuple(forb_raw),
            allowed_contacts=tuple(allow_raw),
            ephemeral_vfx=eph_vfx,
        )

    # Parent DAG acyclicity check
    for pid in parts:
        seen_chain = {pid}
        cur = parts[pid].parent
        while cur is not None:
            if cur in seen_chain:
                raise AnatomyError(f"invalid-self-reference: cycle in parent chain involving {cur!r}", code="invalid-self-reference")
            seen_chain.add(cur)
            cur = parts[cur].parent

    children_tmp: Dict[str, List[str]] = {p_id: [] for p_id in parts}
    for pid, pdef in parts.items():
        if pdef.parent is not None:
            children_tmp[pdef.parent].append(pid)
    children_by_part = {k: tuple(v) for k, v in children_tmp.items()}

    # Load .parts grid early so anchor_box Frame-0 non-emptiness and (W, H) are verified consistently
    parts_grid = load_parts_grid(str(parts_p), part_names=part_names)[0]
    if parts_grid.shape != (h, w):
        raise AnatomyError("grid-dimension-mismatch: master.parts size mismatch", code="grid-dimension-mismatch")

    # Parse joints
    raw_joints = raw["joints"]
    if not isinstance(raw_joints, dict):
        raise AnatomyError("invalid-field-type: joints", code="invalid-field-type")
    joints: Dict[str, JointDef] = {}
    joint_by_child: Dict[str, JointDef] = {}
    for jid, jobj in raw_joints.items():
        if isinstance(jobj, dict) and "parent" in jobj:
            raise AnatomyError(f"duplicate-relationship-field: joints.{jid}.parent forbidden", code="duplicate-relationship-field")
        check_closed_keys(jobj, _ANAT_JOINT_REQ, _ANAT_JOINT_OPT, f"joints.{jid}")
        child = jobj["child"]
        if not isinstance(child, str) or child not in parts:
            raise AnatomyError(f"unknown-reference-id: joints.{jid}.child={child!r}", code="unknown-reference-id")
        if parts[child].parent is None:
            raise AnatomyError(f"root-part-cannot-have-parent-joint: {child!r}", code="root-part-cannot-have-parent-joint")
        if child in joint_by_child:
            raise AnatomyError(f"duplicate-child-joint: {child!r}", code="duplicate-child-joint")
        jconn = jobj["connectivity"]
        if not is_int_strict(jconn) or jconn not in (4, 8):
            raise AnatomyError(f"invalid-field-type: joints.{jid}.connectivity", code="invalid-field-type")
        min_edges = jobj["min_contact_edges"]
        if not is_int_strict(min_edges) or min_edges < 1:
            raise AnatomyError(f"invalid-field-type: joints.{jid}.min_contact_edges", code="invalid-field-type")

        abox = _check_rect_box(jobj["anchor_box"], w, h, f"joints.{jid}.anchor_box") if jobj.get("anchor_box") is not None else None
        acont = _check_rect_box(jobj["allowed_contact"], w, h, f"joints.{jid}.allowed_contact") if jobj.get("allowed_contact") is not None else None

        if abox is not None:
            ax, ay, aw, ah = abox
            p_idx = part_to_idx[parts[child].parent]  # type: ignore[index]
            if not (parts_grid[ay : ay + ah, ax : ax + aw] == p_idx).any():
                raise AnatomyError(
                    f"empty-joint-anchor: joints.{jid}.anchor_box={list(abox)} contains 0 pixels of {parts[child].parent!r}",
                    code="empty-joint-anchor",
                )

        pin_raw = jobj.get("pin_policy")
        if pin_raw is None:
            pin = PinPolicy("none", "all", None, "world_master")
        else:
            check_closed_keys(pin_raw, _ANAT_PIN_REQ, _ANAT_PIN_OPT, f"joints.{jid}.pin_policy")
            mode = pin_raw["mode"]
            if mode not in ("none", "whole_unit", "tip_contact"):
                raise AnatomyError(f"invalid-pin-policy: mode={mode!r}", code="invalid-pin-policy")
            if mode != "none" and not parts[child].is_attachment_unit:
                raise AnatomyError(
                    f"pin-policy-requires-attachment-unit: joints.{jid} child {child!r}",
                    code="pin-policy-requires-attachment-unit",
                )
            pframes = _validate_frames_field(
                pin_raw.get("frames", "all"), allow_all=True, valid_frame_ids=valid_frame_ids, ctx=f"joints.{jid}.pin_policy"
            )
            pspace = pin_raw.get("coordinate_space", "world_master")
            if pspace not in _SPACE_PIN:
                raise AnatomyError(f"invalid-coordinate-space: joints.{jid}.pin_policy.coordinate_space={pspace!r}", code="invalid-coordinate-space")
            areg = _check_rect_box(pin_raw["anchor_region"], w, h, f"joints.{jid}.pin_policy.anchor_region") if pin_raw.get("anchor_region") is not None else None
            if mode == "tip_contact" and areg is None:
                raise AnatomyError(f"invalid-pin-policy: tip_contact requires anchor_region on {jid!r}", code="invalid-pin-policy")
            pin = PinPolicy(mode, pframes, areg, pspace)

        jdef = JointDef(jid, child, int(jconn), int(min_edges), abox, acont, pin)
        joints[jid] = jdef
        joint_by_child[child] = jdef

    # Group A Mirror Symmetry Enforcement
    def _mirror_name(pid: str) -> str:
        m = parts[pid].mirror_of
        return m if m is not None else pid

    for u, udef in parts.items():
        if udef.mirror_of is None:
            continue
        v = udef.mirror_of
        vdef = parts[v]
        if vdef.mirror_of != u:
            raise AnatomyError(f"asymmetric-mirror-of: {u!r} -> {v!r} not symmetric", code="asymmetric-mirror-of")
        exp_v_parent = _mirror_name(udef.parent) if udef.parent is not None else None
        if vdef.parent != exp_v_parent:
            raise AnatomyError(
                f"asymmetric-mirror-hierarchy: {u!r}.parent={udef.parent!r} vs {v!r}.parent={vdef.parent!r}",
                code="asymmetric-mirror-hierarchy",
            )
        u_forb_m = {_mirror_name(x) for x in set().union(*(_expand_local_ref(r, "forb") for r in udef.forbidden_contacts))} if udef.forbidden_contacts else set()
        v_forb = set().union(*(_expand_local_ref(r, "forb") for r in vdef.forbidden_contacts)) if vdef.forbidden_contacts else set()
        u_allow_m = {_mirror_name(x) for x in set().union(*(_expand_local_ref(r, "allow") for r in udef.allowed_contacts))} if udef.allowed_contacts else set()
        v_allow = set().union(*(_expand_local_ref(r, "allow") for r in vdef.allowed_contacts)) if vdef.allowed_contacts else set()
        if (
            udef.is_attachment_unit != vdef.is_attachment_unit
            or udef.ephemeral_vfx != vdef.ephemeral_vfx
            or udef.connectivity != vdef.connectivity
            or udef.topology_mode != vdef.topology_mode
            or udef.max_components != vdef.max_components
            or u_forb_m != v_forb
            or u_allow_m != v_allow
            or (u in joint_by_child) != (v in joint_by_child)
        ):
            raise AnatomyError(
                f"asymmetric-mirror-contract: Group-A metadata mismatch between {u!r} and {v!r}",
                code="asymmetric-mirror-contract",
            )
        if u in joint_by_child and v in joint_by_child:
            ju, jv = joint_by_child[u], joint_by_child[v]
            if ju.connectivity != jv.connectivity or ju.min_contact_edges != jv.min_contact_edges:
                raise AnatomyError(
                    f"asymmetric-mirror-contract: joint contract mismatch between {u!r} and {v!r}",
                    code="asymmetric-mirror-contract",
                )

    # Parse overlaps
    overlaps: List[OverlapRule] = []
    ov_ids: Set[str] = set()
    for idx, ov in enumerate(raw.get("overlaps", [])):
        check_closed_keys(ov, _ANAT_OVERLAP_REQ, _ANAT_OVERLAP_OPT, f"overlaps[{idx}]")
        oid = ov["id"]
        if not isinstance(oid, str) or oid in ov_ids:
            raise AnatomyError(f"duplicate-rule-id: overlap {oid!r}", code="duplicate-rule-id")
        ov_ids.add(oid)
        occ_ref = ov["occluder"]
        beh = ov["behind"]
        if not isinstance(beh, str) or beh not in parts:
            raise AnatomyError(f"unknown-reference-id: overlaps[{idx}].behind={beh!r}", code="unknown-reference-id")
        occ_set = _expand_local_ref(occ_ref, f"overlaps[{idx}].occluder")
        if beh in occ_set:
            raise AnatomyError(f"invalid-self-reference: overlap {oid!r} behind in occluder", code="invalid-self-reference")
        cspace = ov["coordinate_space"]
        if cspace not in _SPACE_OVERLAP:
            raise AnatomyError(f"invalid-coordinate-space: overlap {oid!r} space={cspace!r}", code="invalid-coordinate-space")
        if cspace == "occluder_master" and str(occ_ref).startswith("group:"):
            raise AnatomyError(
                f"invalid-coordinate-space: overlap {oid!r} cannot pair 'occluder_master' with group {occ_ref!r}",
                code="invalid-coordinate-space",
            )
        oframes = _validate_frames_field(ov.get("frames", "all"), allow_all=True, valid_frame_ids=valid_frame_ids, ctx=f"overlaps[{idx}]")
        reg = _check_rect_box(ov["region"], w, h, f"overlaps[{idx}].region")
        overlaps.append(OverlapRule(oid, occ_ref, beh, reg, cspace, oframes))

    # Parse separations
    separations: List[SeparationRule] = []
    sep_ids: Set[str] = set()
    seen_sep_cf: Set[Tuple[str, str]] = set()
    sep_all_children: Set[str] = set()
    for idx, sep in enumerate(raw.get("separations", [])):
        check_closed_keys(sep, _ANAT_SEP_REQ, _ANAT_SEP_OPT, f"separations[{idx}]")
        sid = sep["id"]
        if not isinstance(sid, str) or sid in sep_ids:
            raise AnatomyError(f"duplicate-rule-id: separation {sid!r}", code="duplicate-rule-id")
        sep_ids.add(sid)
        child = sep["child"]
        if not isinstance(child, str) or child not in parts:
            raise AnatomyError(f"unknown-reference-id: separations[{idx}].child={child!r}", code="unknown-reference-id")
        if parts[child].parent is None:
            raise AnatomyError(f"invalid-self-reference: root {child!r} in separation", code="invalid-self-reference")
        mgap = sep["min_gap_px"]
        mdist = sep.get("max_distance_px")
        if not is_num_strict(mgap) or float(mgap) < 0.0:
            raise AnatomyError(f"invalid-separation-bounds: min_gap_px={mgap!r}", code="invalid-separation-bounds")
        if mdist is not None and (not is_num_strict(mdist) or float(mdist) < float(mgap)):
            raise AnatomyError(f"invalid-separation-bounds: max_distance_px={mdist!r} < {mgap!r}", code="invalid-separation-bounds")
        sframes = _validate_frames_field(sep["frames"], allow_all=True, valid_frame_ids=valid_frame_ids, ctx=f"separations[{idx}]")
        if sframes == "all":
            if child in sep_all_children or any(c == child for c, _ in seen_sep_cf):
                raise AnatomyError(f"duplicate-separation-rule: child {child!r}", code="duplicate-separation-rule")
            sep_all_children.add(child)
        else:
            if child in sep_all_children:
                raise AnatomyError(f"duplicate-separation-rule: child {child!r}", code="duplicate-separation-rule")
            for fid in sframes:
                if (child, fid) in seen_sep_cf:
                    raise AnatomyError(f"duplicate-separation-rule: ({child!r}, {fid!r})", code="duplicate-separation-rule")
                seen_sep_cf.add((child, fid))
        separations.append(SeparationRule(sid, child, sframes, float(mgap), float(mdist) if mdist is not None else None))

    # Every non-root part needs a joint OR all-frame separations
    for pid, pdef in parts.items():
        if pdef.parent is None:
            continue
        has_joint = pid in joint_by_child
        covers_all = pid in sep_all_children or (
            valid_frame_ids is not None and valid_frame_ids.issubset({fid for c, fid in seen_sep_cf if c == pid})
        )
        if not has_joint and not covers_all:
            raise AnatomyError(
                f"missing-joint-or-separation: non-root part {pid!r} lacks a joint or full-coverage separation",
                code="missing-joint-or-separation",
            )

    # Load-time overlap vs separation conflict check (canonical IDs, expanded groups)
    for sep in separations:
        if sep.min_gap_px <= 0.0:
            continue
        p = parts[sep.child].parent
        for ov in overlaps:
            if ov.frames == "all":
                continue
            occ_set = _expand_local_ref(ov.occluder, "overlap.occluder")
            pair_match = (sep.child in occ_set and ov.behind == p) or (ov.behind == sep.child and p in occ_set)
            if not pair_match:
                continue
            if sep.frames == "all" or (set(ov.frames) & set(sep.frames)):
                raise AnatomyError(
                    f"conflicting-overlap-and-separation: overlap {ov.id!r} vs separation {sep.id!r}",
                    code="conflicting-overlap-and-separation",
                )

    # Parse occlusions
    occlusions: List[OcclusionRule] = []
    occ_ids: Set[str] = set()
    for idx, occ in enumerate(raw.get("occlusions", [])):
        check_closed_keys(occ, _ANAT_OCC_REQ, _ANAT_OCC_OPT, f"occlusions[{idx}]")
        oid = occ["id"]
        if not isinstance(oid, str) or oid in occ_ids:
            raise AnatomyError(f"duplicate-rule-id: occlusion {oid!r}", code="duplicate-rule-id")
        occ_ids.add(oid)
        part = occ["part"]
        occ_by = occ["occluded_by"]
        if part not in parts or occ_by not in parts:
            raise AnatomyError(f"unknown-reference-id: occlusion {oid!r}", code="unknown-reference-id")
        if part == occ_by:
            raise AnatomyError(f"invalid-self-reference: occlusion {oid!r}", code="invalid-self-reference")
        oframes = _validate_frames_field(occ["frames"], allow_all=False, valid_frame_ids=valid_frame_ids, ctx=f"occlusions[{idx}]")
        cspace = occ["coordinate_space"]
        if cspace not in _SPACE_OCCLUSION:
            raise AnatomyError(f"invalid-coordinate-space: occlusion {oid!r} space={cspace!r}", code="invalid-coordinate-space")
        reg = _check_rect_box(occ["region"], w, h, f"occlusions[{idx}].region")
        comp_occ = occ.get("complete_occlusion", False)
        br_pj = occ.get("bridges_parent_joint", False)
        br_top = occ.get("bridges_topology", False)
        if not all(isinstance(v, bool) for v in (comp_occ, br_pj, br_top)):
            raise AnatomyError(f"invalid-field-type: boolean flags on occlusion {oid!r}", code="invalid-field-type")
        occlusions.append(OcclusionRule(oid, part, occ_by, oframes, reg, cspace, comp_occ, br_pj, br_top))

    # Parse cavities
    cavities: List[CavityRule] = []
    cav_ids: Set[str] = set()
    for idx, cav in enumerate(raw.get("cavities", [])):
        check_closed_keys(cav, _ANAT_CAV_REQ, set(), f"cavities[{idx}]")
        cid = cav["id"]
        if not isinstance(cid, str) or cid in cav_ids:
            raise AnatomyError(f"duplicate-rule-id: cavity {cid!r}", code="duplicate-rule-id")
        cav_ids.add(cid)
        part = cav["part"]
        if part not in parts:
            raise AnatomyError(f"unknown-reference-id: cavity {cid!r} part={part!r}", code="unknown-reference-id")
        cframes = _validate_frames_field(cav["frames"], allow_all=False, valid_frame_ids=valid_frame_ids, ctx=f"cavities[{idx}]")
        cspace = cav["coordinate_space"]
        if cspace not in _SPACE_CAVITY:
            raise AnatomyError(f"invalid-coordinate-space: cavity {cid!r} space={cspace!r}", code="invalid-coordinate-space")
        reg = _check_rect_box(cav["region"], w, h, f"cavities[{idx}].region")
        cavities.append(CavityRule(cid, part, cframes, reg, cspace))

    return AnatomySpec(
        path=res_path,
        workspace_root=w_root,
        master_path=master_p,
        parts_grid_path=parts_p,
        master_grid=master_grid,
        parts_grid=parts_grid,
        part_names=part_names,
        part_to_idx=part_to_idx,
        handedness=handedness,
        groups=groups,
        parts=parts,
        children_by_part=children_by_part,
        joints=joints,
        joint_by_child=joint_by_child,
        overlaps=tuple(overlaps),
        separations=tuple(separations),
        occlusions=tuple(occlusions),
        cavities=tuple(cavities),
    )


# ---------------------------------------------------------------------------
# Policy B Rig Lock (anatomy.lock.json)
# ---------------------------------------------------------------------------


def _lock_file_entries(anat: AnatomySpec) -> Dict[str, Path]:
    lock_dir = anat.path.parent
    entries: Dict[str, Path] = {}
    for p in (anat.master_path, anat.path, anat.parts_grid_path):
        rel = p.relative_to(lock_dir).as_posix()
        validate_rel_posix_syntax(rel, max_leading_up=0, err_cls=LockError)
        entries[rel] = p
    return entries


def write_anatomy_lock(
    anatomy_path: str,
    out_lock_path: Optional[str] = None,
    workspace_root: Optional[Path | str] = None,
    layers_path: Optional[str] = None,
    mold_rig_path: Optional[str] = None,
) -> Path:
    anat = load_anatomy(anatomy_path, workspace_root=workspace_root)
    lock_path = Path(out_lock_path) if out_lock_path else (anat.path.parent / "anatomy.lock.json")
    entries = _lock_file_entries(anat)
    mode = "m1"
    lspec = None
    if layers_path is not None:
        from .layers import LayerError, load_layers

        try:
            lspec = load_layers(
                layers_path,
                workspace_root=workspace_root,
                bound_root=anat.path.parent.resolve(strict=True),
                anatomy_spec=anat,
            )
        except LayerError as exc:
            raise LockError(f"lock-invalidated: {exc}") from exc
        if lspec.anatomy_spec.path.resolve(strict=True) != anat.path.resolve(strict=True):
            raise LockError("lock-invalidated: layers.json does not reference the given anatomy.json")
        mode = "m2"
        anat_dir = anat.path.parent.resolve(strict=True)
        extra_paths: List[Path] = [lspec.path]
        if lspec.segments_grid_path is not None:
            extra_paths.append(lspec.segments_grid_path)
        for uc in lspec.contracts:
            extra_paths.append(uc.expected_coverage_mask_path)
            extra_paths.append(uc.underpaint_grid_path)
            if uc.underpaint_segments_path is not None:
                extra_paths.append(uc.underpaint_segments_path)
        for ep in extra_paths:
            try:
                rel = ep.resolve(strict=True).relative_to(anat_dir).as_posix()
            except ValueError as exc:
                raise LockError(f"lock-invalidated: {ep} escapes {anat_dir}") from exc
            validate_rel_posix_syntax(rel, max_leading_up=0, err_cls=LockError)
            entries[rel] = ep
    mold_rig_entry: Optional[Dict[str, str]] = None
    if mold_rig_path is not None:
        from .mold import MoldError, load_mold_spec

        anat_dir = anat.path.parent.resolve(strict=True)
        mr_p_in = Path(mold_rig_path)
        if not mr_p_in.is_absolute():
            rel_cand = anat_dir / mr_p_in
            mr_cand = rel_cand if (rel_cand.exists() or is_symlink_or_junction(rel_cand)) else mr_p_in
        else:
            mr_cand = mr_p_in
        mr_res, _mr_dir = verify_entry_contained(mr_cand, anat.workspace_root, err_cls=LockError)
        try:
            mr_rel = mr_res.relative_to(anat_dir).as_posix()
        except ValueError as exc:
            raise LockError(f"lock-invalidated: {mr_res} escapes {anat_dir}") from exc
        validate_rel_posix_syntax(mr_rel, max_leading_up=0, err_cls=LockError)
        try:
            load_mold_spec(mr_res, anatomy_spec=anat, layers_spec=lspec)
        except (MoldError, SpecError) as exc:
            raise LockError(f"lock-invalidated: {exc}") from exc
        mold_rig_entry = {
            "path": mr_rel,
            "sha256": canonical_sha256(mr_res),
        }
    files_map = {rel: canonical_sha256(p) for rel, p in sorted(entries.items())}
    payload: Dict[str, Any] = {
        "schema": "pixelsmith-rig-lock/1",
        "mode": mode,
        "canonicalization": {"text": "utf8-lf", "json": "utf8-sorted-keys-compact"},
        "files": files_map,
    }
    if mold_rig_entry is not None:
        payload["mold_rig"] = mold_rig_entry
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return lock_path


def verify_anatomy_lock(
    spec_path: str,
    workspace_root: Optional[Path | str] = None,
) -> None:
    """Verify Policy B anatomy.lock.json; raises LockError('lock-invalidated') on any discrepancy."""
    sp = Path(spec_path)
    w_root = establish_trusted_workspace_root(sp, workspace_root=workspace_root, err_cls=LockError)
    res_sp, res_sp_dir = verify_entry_contained(sp, w_root, err_cls=LockError)
    raw = json.loads(res_sp.read_text(encoding="utf-8"))
    if raw.get("anatomy") is None:
        raise LockError("lock-invalidated: --require-lock requires anatomy in spec.json")
    master_p = resolve_contained_file(res_sp_dir, raw["master"], w_root, w_root, max_leading_up=2, err_cls=LockError)
    sprite_root = master_p.parent.resolve(strict=True)
    anat_p = resolve_contained_file(res_sp_dir, raw["anatomy"], sprite_root, w_root, max_leading_up=2, err_cls=LockError)
    lock_cand = anat_p.parent / "anatomy.lock.json"
    if is_symlink_or_junction(lock_cand):
        raise LockError("lock-invalidated: anatomy.lock.json cannot be symlink/junction")
    if not lock_cand.exists():
        raise LockError(f"lock-invalidated: missing {lock_cand}")
    verify_entry_contained(lock_cand, w_root, err_cls=LockError)
    try:
        lraw = json.loads(lock_cand.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LockError(f"lock-invalidated: bad lock JSON ({exc})") from exc
    check_no_approval_keys(lraw, err_cls=LockError)
    try:
        check_closed_keys(lraw, _LOCK_KEYS, _LOCK_OPT_KEYS, "anatomy.lock.json", err_cls=LockError)
    except LockError as exc:
        raise LockError(f"lock-invalidated: {exc}") from exc
    if lraw["schema"] != "pixelsmith-rig-lock/1":
        raise LockError("lock-invalidated: bad schema")
    if lraw["canonicalization"] != {"text": "utf8-lf", "json": "utf8-sorted-keys-compact"}:
        raise LockError("lock-invalidated: bad canonicalization")
    lock_mode = lraw["mode"]
    if lock_mode not in ("m1", "m2"):
        raise LockError(f"lock-invalidated: unsupported lock mode {lock_mode!r}")
    if raw.get("layers") is not None and lock_mode != "m2":
        raise LockError("lock-invalidated: lock mode mismatch (m1 lock cannot satisfy M2 spec)")
    try:
        anat_raw = json.loads(anat_p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LockError(f"lock-invalidated: unreadable anatomy.json ({exc})") from exc
    if not isinstance(anat_raw, dict) or not isinstance(anat_raw.get("master"), str) or not isinstance(anat_raw.get("parts_grid"), str):
        raise LockError("lock-invalidated: malformed anatomy.json")
    anat_dir = anat_p.parent.resolve(strict=True)
    m_p = resolve_contained_file(anat_dir, anat_raw["master"], anat_dir, w_root, max_leading_up=0, err_cls=LockError)
    pg_p = resolve_contained_file(anat_dir, anat_raw["parts_grid"], anat_dir, w_root, max_leading_up=0, err_cls=LockError)
    expected_entries: Dict[str, Path] = {}
    for p in (m_p, anat_p, pg_p):
        rel = p.relative_to(anat_dir).as_posix()
        validate_rel_posix_syntax(rel, max_leading_up=0, err_cls=LockError)
        expected_entries[rel] = p

    files_map = lraw["files"]
    if not isinstance(files_map, dict):
        raise LockError("lock-invalidated: files must be an object")

    layers_p: Optional[Path] = None
    if lock_mode == "m2":
        if raw.get("layers") is not None:
            layers_p = resolve_contained_file(res_sp_dir, raw["layers"], sprite_root, w_root, max_leading_up=2, err_cls=LockError)
            if not layers_p.is_relative_to(anat_dir):
                raise LockError("lock-invalidated: layers.json escapes anatomy directory")
        else:
            anat_rel = anat_p.relative_to(anat_dir).as_posix()
            json_cands = [k for k in files_map.keys() if isinstance(k, str) and k.endswith(".json") and k != anat_rel]
            if len(json_cands) != 1:
                raise LockError("lock-invalidated: m2 lock missing unique layers JSON entry")
            layers_p = resolve_contained_file(anat_dir, json_cands[0], anat_dir, w_root, max_leading_up=0, err_cls=LockError)
        try:
            lay_raw = json.loads(layers_p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise LockError(f"lock-invalidated: unreadable layers.json ({exc})") from exc
        if not isinstance(lay_raw, dict):
            raise LockError("lock-invalidated: malformed layers.json")
        lay_dir = layers_p.parent.resolve(strict=True)
        extra_files: List[Path] = [layers_p]
        if lay_raw.get("segments_grid") is not None:
            extra_files.append(resolve_contained_file(lay_dir, lay_raw["segments_grid"], anat_dir, w_root, max_leading_up=0, err_cls=LockError))
        uc_list = lay_raw.get("underpaint_contracts")
        if isinstance(uc_list, list):
            for uc in uc_list:
                if not isinstance(uc, dict):
                    continue
                for fk in ("expected_coverage_mask", "underpaint_grid", "underpaint_segments"):
                    fval = uc.get(fk)
                    if fval is not None:
                        extra_files.append(resolve_contained_file(lay_dir, fval, anat_dir, w_root, max_leading_up=0, err_cls=LockError))
        for ep in extra_files:
            rel = ep.relative_to(anat_dir).as_posix()
            validate_rel_posix_syntax(rel, max_leading_up=0, err_cls=LockError)
            expected_entries[rel] = ep

    if set(files_map.keys()) != set(expected_entries.keys()):
        raise LockError(
            f"lock-invalidated: file set mismatch (expected {sorted(expected_entries)}, got {sorted(files_map)})"
        )
    for rel, expected_p in expected_entries.items():
        if canonical_sha256(expected_p) != files_map[rel]:
            raise LockError(f"lock-invalidated: canonical SHA-256 mismatch on {rel}")
    anat = load_anatomy(str(anat_p), workspace_root=w_root, bound_root=sprite_root)
    if layers_p is not None:
        from .layers import LayerError, load_layers

        try:
            load_layers(str(layers_p), workspace_root=w_root, bound_root=sprite_root, anatomy_spec=anat)
        except LayerError as exc:
            raise LockError(f"lock-invalidated: {exc}") from exc
    if "mold_rig" in lraw:
        try:
            mr_obj = check_closed_keys(
                lraw["mold_rig"], _LOCK_MOLD_RIG_KEYS, set(), "anatomy.lock.json.mold_rig", err_cls=LockError
            )
        except LockError as exc:
            raise LockError(f"lock-invalidated: {exc}") from exc
        mr_rel = mr_obj.get("path")
        mr_sha = mr_obj.get("sha256")
        if not isinstance(mr_rel, str) or not isinstance(mr_sha, str):
            raise LockError("lock-invalidated: anatomy.lock.json.mold_rig path and sha256 must be strings")
        try:
            mr_p = resolve_contained_file(
                anat_dir, mr_rel, anat_dir, w_root, max_leading_up=0, err_cls=LockError
            )
        except LockError as exc:
            msg = str(exc)
            raise LockError(msg if msg.startswith("lock-invalidated") else f"lock-invalidated: {msg}") from exc
        try:
            mr_actual_sha = canonical_sha256(mr_p)
        except (OSError, json.JSONDecodeError) as exc:
            raise LockError(f"lock-invalidated: unreadable mold_rig ({exc})") from exc
        if mr_actual_sha != mr_sha:
            raise LockError(f"lock-invalidated: canonical SHA-256 mismatch on mold_rig {mr_rel}")


# ---------------------------------------------------------------------------
# Affine Algebra & M1 FrameState
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Affine2D:
    sx: int  # +1 | -1
    tx: int
    ty: int

    def apply_point(self, x: int, y: int) -> Tuple[int, int]:
        return self.sx * x + self.tx, y + self.ty

    def apply_rect(self, x: int, y: int, w: int, h: int) -> Tuple[int, int, int, int]:
        if self.sx == 1:
            return x + self.tx, y + self.ty, w, h
        return self.tx - (x + w - 1), y + self.ty, w, h

    def inverse_point(self, x: int, y: int) -> Tuple[int, int]:
        return self.sx * (x - self.tx), y - self.ty

    def translate(self, dx: int, dy: int) -> "Affine2D":
        return Affine2D(self.sx, self.tx + dx, self.ty + dy)

    def flip_x(self, width: int) -> "Affine2D":
        return Affine2D(-self.sx, width - 1 - self.tx, self.ty)

    def compose(self, other: "Affine2D") -> "Affine2D":
        # self(other(x, y)) = (self.sx * other.sx * x + self.sx * other.tx + self.tx, y + other.ty + self.ty)
        return Affine2D(self.sx * other.sx, self.sx * other.tx + self.tx, self.ty + other.ty)


@dataclass
class M1FrameState:
    grid: Grid
    part_grid: np.ndarray  # (H, W) int16 (-1=NONE, -2=UNKNOWN, >=0=part index)
    prov: np.ndarray  # (H, W) uint8
    origin_coord: np.ndarray  # (H, W, 2) int32 (-1,-1 sentinel for None)
    history_under: Dict[Tuple[int, int], List[str]]  # LIFO of canonical Frame-0 part names
    vacated_coords: Set[Tuple[int, int]]  # transparent cells cleared by motion/erasure awaiting restore or expose
    vacated_exposed: Set[Tuple[int, int]]
    color_rev: Dict[str, np.ndarray]  # u_0 -> uint32 (H, W) in canonical Frame-0 coords
    transforms: Dict[str, Affine2D]  # runtime part name -> Affine2D from Frame-0 space
    sigma: Dict[str, str]  # runtime part name -> canonical Frame-0 part name u_0
    rigid: Dict[str, bool]
    s_canvas: int  # +1 | -1
    base_id: Optional[str] = None
    is_direct_grid: bool = False
    patch_warnings: List[Dict[str, Any]] = field(default_factory=list)
    lineage: Optional[Any] = None
    rotations: Dict[str, Any] = field(default_factory=dict)

    @property
    def width(self) -> int:
        return self.grid.width

    @property
    def height(self) -> int:
        return self.grid.height

    def inv_sigma(self, u0: str) -> str:
        for cur, canon in self.sigma.items():
            if canon == u0:
                return cur
        raise KeyError(u0)


def init_m1_frame0(anat: AnatomySpec, *, trace_enabled: bool = False) -> M1FrameState:
    h, w = anat.height, anat.width
    c_data = anat.master_grid.data
    p_data = anat.parts_grid
    # Enforce frame0-ownership-mismatch: (master >= 0) == (parts >= 0) and zero UNKNOWN
    if (p_data == PART_UNKNOWN).any():
        raise AnatomyError("frame0-ownership-mismatch: UNKNOWN '?' pixel in Frame 0 .parts", code="frame0-ownership-mismatch")
    c_op = c_data >= 0
    p_op = p_data >= 0
    if not bool((c_op == p_op).all()):
        raise AnatomyError(
            "frame0-ownership-mismatch: opaque pixels in master.pgrid and master.parts disagree",
            code="frame0-ownership-mismatch",
        )
    prov = np.where(c_op, PROV_BASE_STATIONARY, PROV_EMPTY).astype(np.uint8)
    origin = np.full((h, w, 2), -1, dtype=np.int32)
    ys, xs = np.nonzero(c_op)
    origin[ys, xs, 0] = xs.astype(np.int32)
    origin[ys, xs, 1] = ys.astype(np.int32)
    lin = None
    if trace_enabled:
        from .provenance import PixelLineageLayer
        lin = PixelLineageLayer.init_master(c_data, part_grid=p_data)
    return M1FrameState(
        grid=anat.master_grid.copy(),
        part_grid=p_data.copy(),
        prov=prov,
        origin_coord=origin,
        history_under={},
        vacated_coords=set(),
        vacated_exposed=set(),
        color_rev={name: np.zeros((h, w), dtype=np.uint32) for name in anat.part_names},
        transforms={name: Affine2D(1, 0, 0) for name in anat.part_names},
        sigma={name: name for name in anat.part_names},
        rigid={name: True for name in anat.part_names},
        s_canvas=1,
        base_id="master",
        is_direct_grid=False,
        lineage=lin,
    )


def inherit_m1_state(base: M1FrameState, base_id: str) -> M1FrameState:
    """Initialize patched Frame F state inherited from base Frame B per R5.5-final Sec 4.1."""
    h, w = base.height, base.width
    c_op = base.grid.data >= 0
    prov = np.where(c_op, PROV_BASE_STATIONARY, PROV_EMPTY).astype(np.uint8)
    origin = np.full((h, w, 2), -1, dtype=np.int32)
    ys, xs = np.nonzero(c_op)
    origin[ys, xs, 0] = xs.astype(np.int32)
    origin[ys, xs, 1] = ys.astype(np.int32)
    # Copy unresolved vacated entries where C_B[p] == -1
    vac_coords = {p for p in base.vacated_coords if int(base.grid.data[p[1], p[0]]) < 0 and p not in base.vacated_exposed}
    return M1FrameState(
        grid=base.grid.copy(),
        part_grid=base.part_grid.copy(),
        prov=prov,
        origin_coord=origin,
        history_under=copy.deepcopy(base.history_under),
        vacated_coords=vac_coords,
        vacated_exposed=set(base.vacated_exposed),
        color_rev={k: v.copy() for k, v in base.color_rev.items()},
        transforms=dict(base.transforms),
        sigma=dict(base.sigma),
        rigid=dict(base.rigid),
        s_canvas=base.s_canvas,
        base_id=base_id,
        is_direct_grid=False,
        lineage=base.lineage.inherit() if base.lineage is not None else None,
        rotations={k: v.copy() for k, v in base.rotations.items()},
    )


def init_m1_direct_grid(
    grid: Grid,
    parts_grid: Optional[np.ndarray],
    anat: AnatomySpec,
    frame_id: str,
    *,
    op_table: Optional[Any] = None,
    source_file: Optional[str] = None,
) -> M1FrameState:
    """Initialize non-Frame-0 direct full-grid frame (R5.5-final Sec 4.1)."""
    h, w = grid.height, grid.width
    c_op = grid.data >= 0
    warnings: List[Dict[str, Any]] = []
    if parts_grid is None:
        p_data = np.where(c_op, PART_UNKNOWN, PART_NONE).astype(np.int16)
        warnings.append(
            {
                "level": "warn",
                "code": "missing-frame-parts",
                "frame": frame_id,
                "message": f"frame ({frame_id}): full-grid frame omits 'parts'; all opaque pixels marked UNKNOWN.",
            }
        )
    else:
        p_data = parts_grid.copy()
        unk = c_op & (p_data == PART_UNKNOWN)
        if unk.any():
            warnings.append(
                {
                    "level": "warn",
                    "code": "unowned-pixels",
                    "frame": frame_id,
                    "coords": [(int(x), int(y)) for y, x in zip(*np.nonzero(unk))],
                    "message": f"frame ({frame_id}): {int(unk.sum())} UNKNOWN pixel(s) in .parts.",
                }
            )
    prov = np.where(c_op, PROV_NEWLY_PAINTED, PROV_EMPTY).astype(np.uint8)
    origin = np.full((h, w, 2), -1, dtype=np.int32)
    lin = None
    if op_table is not None:
        from .provenance import PixelLineageLayer
        oid = op_table.record(
            frame_id=frame_id,
            source_file=source_file or f"{frame_id}.pgrid",
            line_no=0,
            op_kind="direct_grid",
            canonical_cmd=f"load {source_file or frame_id}",
            affected_px=int(c_op.sum()),
        )
        lin = PixelLineageLayer.init_direct_grid(grid.data, op_id=oid, part_grid=p_data)
    return M1FrameState(
        grid=grid.copy(),
        part_grid=p_data,
        prov=prov,
        origin_coord=origin,
        history_under={},
        vacated_coords=set(),
        vacated_exposed=set(),
        color_rev={name: np.zeros((h, w), dtype=np.uint32) for name in anat.part_names},
        transforms={name: Affine2D(1, 0, 0) for name in anat.part_names},
        sigma={name: name for name in anat.part_names},
        rigid={name: False for name in anat.part_names},
        s_canvas=1,
        base_id=None,
        is_direct_grid=True,
        patch_warnings=warnings,
        lineage=lin,
    )


# ---------------------------------------------------------------------------
# R_eff(rule, F) Shared Formula (Amendment 1 Sec 2.1) & VacatedLedger Helpers
# ---------------------------------------------------------------------------


def _match_frame(frames_rule: Any, fid: Optional[str], is_f0: bool) -> bool:
    if frames_rule == "all":
        return True
    if fid is not None and fid in frames_rule:
        return True
    if is_f0 and ("f0" in frames_rule or "master" in frames_rule):
        return True
    return False


def _clip_rect_coords(rx: int, ry: int, rw: int, rh: int, w: int, h: int) -> Set[Tuple[int, int]]:
    x0, x1 = max(0, rx), min(w, rx + rw)
    y0, y1 = max(0, ry), min(h, ry + rh)
    if x0 >= x1 or y0 >= y1:
        return set()
    return {(x, y) for y in range(y0, y1) for x in range(x0, x1)}


def _r_eff_coords(
    *,
    region: Tuple[int, int, int, int],
    cspace: str,
    frames_rule: Any,
    fid: Optional[str],
    is_f0: bool,
    st: M1FrameState,
    anat: AnatomySpec,
    anchor_canon: Optional[str] = None,
) -> Set[Tuple[int, int]]:
    if not _match_frame(frames_rule, fid, is_f0):
        return set()
    x, y, rw, rh = region
    w, h = st.width, st.height
    if cspace == "world_master":
        if st.s_canvas == 1:
            raw = (x, y, rw, rh)
        else:
            raw = (w - (x + rw), y, rw, rh)
    else:
        assert anchor_canon is not None
        cur_part = st.inv_sigma(anchor_canon)
        raw = st.transforms[cur_part].apply_rect(x, y, rw, rh)
    return _clip_rect_coords(raw[0], raw[1], raw[2], raw[3], w, h)


def active_overlap_behind_map(st: M1FrameState, anat: AnatomySpec, fid: Optional[str], is_f0: bool) -> Dict[Tuple[int, int], Set[str]]:
    """Compute E_ov_0(p) = {ov.behind_0 | ov active on F and p in R_eff(ov, F)} per pixel."""
    out: Dict[Tuple[int, int], Set[str]] = {}
    for ov in anat.overlaps:
        anchor = ov.behind if ov.coordinate_space == "behind_master" else (ov.occluder if ov.coordinate_space == "occluder_master" else None)
        pts = _r_eff_coords(
            region=ov.region,
            cspace=ov.coordinate_space,
            frames_rule=ov.frames,
            fid=fid,
            is_f0=is_f0,
            st=st,
            anat=anat,
            anchor_canon=anchor,
        )
        for p in pts:
            out.setdefault(p, set()).add(ov.behind)
    return out


def classify_vacated_cell(
    p: Tuple[int, int],
    st: M1FrameState,
    anat: AnatomySpec,
    e_ov_0: Dict[Tuple[int, int], Set[str]],
    m0_masks: Dict[str, np.ndarray],
) -> Tuple[str, Set[str]]:
    """Return (state_name, E_0(p)) for pixel p=(x,y) per R5.5-final Sec 4.3."""
    x, y = p
    if int(st.grid.data[y, x]) >= 0:
        return "OCCUPIED", set()
    if p in st.vacated_exposed or p not in st.vacated_coords:
        return "VALID_TRANSPARENT", set()
    stack = st.history_under.get(p, [])
    if stack:
        top_0 = stack[-1]
        u_top = st.inv_sigma(top_0)
        q0x, q0y = st.transforms[u_top].inverse_point(x, y)
        in_m0 = 0 <= q0x < st.width and 0 <= q0y < st.height and bool(m0_masks[top_0][q0y, q0x])
        live_top = bool(st.rigid[u_top] and in_m0)
        return ("NEEDS_RESTORATION" if live_top else "STALE_OR_AMBIGUOUS"), {top_0}
    ov_set = e_ov_0.get(p, set())
    if not ov_set:
        return "VALID_TRANSPARENT", set()
    if len(ov_set) == 1:
        return "NEEDS_RESTORATION", set(ov_set)
    return "STALE_OR_AMBIGUOUS", set(ov_set)


def _has_buried_or_unrestored(
    u_cur: str,
    st: M1FrameState,
    anat: AnatomySpec,
    e_ov_0: Dict[Tuple[int, int], Set[str]],
    m0_masks: Dict[str, np.ndarray],
) -> bool:
    u0 = st.sigma[u_cur]
    for p, stack in st.history_under.items():
        if u0 in stack:
            return True
    for p in st.vacated_coords:
        if p in st.vacated_exposed or int(st.grid.data[p[1], p[0]]) >= 0:
            continue
        state_name, e0 = classify_vacated_cell(p, st, anat, e_ov_0, m0_masks)
        if state_name in ("NEEDS_RESTORATION", "STALE_OR_AMBIGUOUS") and u0 in e0:
            return True
    return False


# ---------------------------------------------------------------------------
# Connected Components Helper (shared by move_part tip_contact & validators)
# ---------------------------------------------------------------------------


def connected_components_mask(mask: np.ndarray, conn: int) -> List[List[Tuple[int, int]]]:
    """Extract sorted 4- or 8-connected components of boolean mask as lists of (x, y)."""
    h, w = mask.shape
    m = mask.tolist()
    seen = [[False] * w for _ in range(h)]
    nbrs = ((0, -1), (-1, 0), (1, 0), (0, 1)) if conn == 4 else (
        (-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)
    )
    comps: List[List[Tuple[int, int]]] = []
    for y0 in range(h):
        for x0 in range(w):
            if not m[y0][x0] or seen[y0][x0]:
                continue
            q = deque([(x0, y0)])
            seen[y0][x0] = True
            comp: List[Tuple[int, int]] = []
            while q:
                cx, cy = q.popleft()
                comp.append((cx, cy))
                for dx, dy in nbrs:
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < w and 0 <= ny < h and m[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = True
                        q.append((nx, ny))
            comps.append(comp)
    comps.sort(key=lambda c: (min(p[1] for p in c), min(p[0] for p in c)))
    return comps


# ---------------------------------------------------------------------------
# M1 Atomic 12-Op Patch Engine (R5.5-final Sec 4.2-4.3 + Amendments 1 & 2)
# ---------------------------------------------------------------------------

_INT = r"(-?\d+)"
_NUM = r"(-?\d+(?:\.\d+)?)"
_SEP = r"\s*,\s*"
_ID = r"([A-Za-z0-9_.\-]+)"
_RE_AT = re.compile(rf"^at\s+{_INT}{_SEP}{_INT}(.*)$")
_RE_MOVE = re.compile(rf"^move\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+by\s+{_INT}{_SEP}{_INT}(.*)$")
_RE_COPY = re.compile(rf"^copy\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+to\s+{_INT}{_SEP}{_INT}(.*)$")
_RE_SHIFT = re.compile(rf"^shift\s+{_INT}{_SEP}{_INT}(.*)$")
_RE_SET = re.compile(rf"^set\s+{_INT}{_SEP}{_INT}\s+(\S)(.*)$")
_RE_FILL = re.compile(rf"^fill\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+(\S)(.*)$")
_RE_REPLACE = re.compile(r"^replace\s+(\S)\s+(\S)(.*)$")
_RE_FLIP = re.compile(r"^flip\s+x(.*)$")
_RE_OWN = re.compile(rf"^own\s+{_ID}(.*)$")
_RE_LAYER = re.compile(r"^layer\s+(\S+)(.*)$")
_RE_MOVE_PART = re.compile(rf"^move_part\s+{_ID}\s+by\s+{_INT}{_SEP}{_INT}(.*)$")
_RE_MOVE_SEG = re.compile(rf"^move_segment\s+{_ID}\s+by\s+{_INT}{_SEP}{_INT}(.*)$")
_RE_ROTATE_PART = re.compile(rf"^rotate_part\s+{_ID}\s+by\s+{_NUM}(.*)$")
_RE_ROTATE_SEG = re.compile(rf"^rotate_segment\b(.*)$")
_RE_RESTORE = re.compile(rf"^restore\s+{_ID}\s+from\s+{_ID}(.*)$")
_RE_RESTORE_IN = re.compile(rf"^\s*in\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s*$")
_RE_EXPOSE = re.compile(rf"^expose\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}(.*)$")
_RE_ROW = re.compile(r"^[0-9a-zA-Z.~]+$")


@dataclass
class M1PatchResult:
    state: M1FrameState
    changed_pixels: int
    commands: int


def _parse_flags(rest: str, lineno: int) -> List[str]:
    toks = rest.strip().split() if rest.strip() else []
    return toks


def _perr(lineno: int, code: str, detail: str) -> PatchError:
    return PatchError(f"line {lineno} [{code}]: {detail}", code=code)


def _check_color(ch: str, n_pal: int, lineno: int, allow_keep: bool = False) -> int:
    if ch == ".":
        return TRANSPARENT
    if allow_keep and ch == "~":
        return -2
    pos = CHARSET.find(ch)
    if pos < 0 or pos >= n_pal:
        raise _perr(lineno, "invalid-patch-syntax", f"{ch!r} is not a palette color (palette has {n_pal}: {CHARSET[:n_pal]!r})")
    return pos


def _check_box(x: int, y: int, bw: int, bh: int, w: int, h: int, lineno: int, what: str, code: str) -> None:
    if bw < 1 or bh < 1:
        raise _perr(lineno, code, f"{what} has non-positive size {bw}x{bh}")
    if x < 0 or y < 0 or x + bw > w or y + bh > h:
        raise _perr(lineno, code, f"{what} ({x},{y},{bw},{bh}) is outside the {w}x{h} canvas")


def apply_m1_patch(
    base_state: M1FrameState,
    text: str,
    anat: AnatomySpec,
    frame_states_by_id: Dict[str, M1FrameState],
    cur_frame_id: str,
    m0_masks: Optional[Dict[str, np.ndarray]] = None,
    *,
    op_table: Optional[Any] = None,
    source_file: str = "patch",
    rotate_collision_policy: Optional[str] = None,
    rotate_bounds_policy: str = "clip",
    rotate_permitted_occluded: Sequence[str] = (),
    rotate_stats_out: Optional[Dict[str, int]] = None,
) -> M1PatchResult:
    st = inherit_m1_state(base_state, base_state.base_id or "master")
    lin = st.lineage if op_table is not None else None
    # Re-preserve exact per-pixel color_rev/transforms/sigma/rigid/history/vacated already copied by inherit_m1_state;
    # note inherit_m1_state resets origin_coord=(x,y) on opaque B and prov=BASE_STATIONARY relative to base frame.
    if m0_masks is None:
        m0_masks = {name: (anat.parts_grid == idx) for name, idx in anat.part_to_idx.items()}

    w, h = st.width, st.height
    n_pal = len(st.grid.palette)
    lines = text.split("\n")
    active_own: Optional[int] = None  # part index or None (`own -`)
    active_reown = False
    commands = 0
    i = 0

    def _paint_cell(
        x: int,
        y: int,
        col: int,
        unowned_acc: List[Tuple[int, int]],
        lineno: int,
        trace_acc: Optional[List[Tuple[int, int, int, int, bool]]] = None,
    ) -> None:
        nonlocal active_own, active_reown
        c_old = int(st.grid.data[y, x])
        p_old = int(st.part_grid[y, x])
        if col == TRANSPARENT:
            st.grid.data[y, x] = TRANSPARENT
            st.part_grid[y, x] = PART_NONE
            st.prov[y, x] = PROV_EMPTY
            st.origin_coord[y, x] = (-1, -1)
            if p_old >= 0:
                old_name_clr = anat.part_names[p_old]
                st.rigid[old_name_clr] = False
                if old_name_clr in st.rotations:
                    st.rotations[old_name_clr].canonical_base_dirty = True
            if c_old >= 0:
                st.vacated_coords.add((x, y))
                st.vacated_exposed.discard((x, y))
            if trace_acc is not None:
                trace_acc.append((x, y, TRANSPARENT, PART_NONE, False))
            return

        # Opaque pixel paint
        st.grid.data[y, x] = col
        st.vacated_exposed.discard((x, y))
        st.vacated_coords.discard((x, y))

        if p_old < 0:  # empty or UNKNOWN (-2)
            if active_own is not None:
                uname = anat.part_names[active_own]
                st.part_grid[y, x] = active_own
                st.prov[y, x] = PROV_NEWLY_PAINTED
                st.origin_coord[y, x] = (-1, -1)
                st.rigid[uname] = False
                if uname in st.rotations:
                    st.rotations[uname].canonical_base_dirty = True
                if c_old == TRANSPARENT:
                    stack = st.history_under.get((x, y))
                    if stack and stack[-1] == st.sigma[uname]:
                        stack.pop()
                        if not stack:
                            st.history_under.pop((x, y), None)
                if trace_acc is not None:
                    trace_acc.append((x, y, col, active_own, False))
            else:
                st.part_grid[y, x] = PART_UNKNOWN
                st.prov[y, x] = PROV_NEWLY_PAINTED
                st.origin_coord[y, x] = (-1, -1)
                unowned_acc.append((x, y))
                if trace_acc is not None:
                    trace_acc.append((x, y, col, PART_UNKNOWN, False))
            return

        # Previously owned by p_old >= 0
        old_name = anat.part_names[p_old]
        if active_own is None or active_own == p_old:
            # In-place same-part recolor: preserves P, prov, origin_coord, history_under, T, rigid!
            if old_name in st.rotations:
                st.rotations[old_name].canonical_base_dirty = True
            if col != c_old and st.rigid[old_name]:
                u0 = st.sigma[old_name]
                q0x, q0y = st.transforms[old_name].inverse_point(x, y)
                if 0 <= q0x < w and 0 <= q0y < h:
                    st.color_rev[u0][q0y, q0x] += 1
            if trace_acc is not None:
                trace_acc.append((x, y, col, p_old, True))
        else:
            if not active_reown:
                target_name = anat.part_names[active_own]
                raise _perr(
                    lineno,
                    "ownership-reassignment-conflict",
                    f"cell ({x},{y}) is owned by {old_name!r}; pass 'own {target_name} --reown' to reassign",
                )
            new_name = anat.part_names[active_own]
            st.part_grid[y, x] = active_own
            st.prov[y, x] = PROV_NEWLY_PAINTED
            st.origin_coord[y, x] = (-1, -1)
            st.rigid[old_name] = False
            st.rigid[new_name] = False
            if old_name in st.rotations:
                st.rotations[old_name].canonical_base_dirty = True
            if new_name in st.rotations:
                st.rotations[new_name].canonical_base_dirty = True
            if trace_acc is not None:
                trace_acc.append((x, y, col, active_own, False))

    def _emit_unowned_warn(coords: List[Tuple[int, int]], lineno: int) -> None:
        if coords:
            st.patch_warnings.append(
                {
                    "level": "warn",
                    "code": "unowned-pixels",
                    "frame": cur_frame_id,
                    "coords": coords,
                    "message": f"frame ({cur_frame_id}) line {lineno}: {len(coords)} opaque pixel(s) painted without `own <part>` (UNKNOWN owner).",
                }
            )

    def _record_paint_trace(
        op_kind: str,
        cmd_str: str,
        t_acc: Optional[List[Tuple[int, int, int, int, bool]]],
        lineno: int,
    ) -> None:
        if lin is not None and op_table is not None and t_acc:
            own_name = anat.part_names[active_own] if active_own is not None else None
            is_vfx = bool(own_name is not None and anat.parts[own_name].ephemeral_vfx)
            oid = op_table.record(
                frame_id=cur_frame_id,
                source_file=source_file,
                line_no=lineno,
                op_kind="vfx_smear" if is_vfx else op_kind,
                canonical_cmd=cmd_str,
                part=own_name,
                affected_px=len(t_acc),
            )
            lin.apply_paint_cells(t_acc, oid, vfx_smear=is_vfx)

    while i < len(lines):
        lineno = i + 1
        raw = lines[i].rstrip("\r")
        cmd = raw.split("#", 1)[0].strip()
        i += 1
        if not cmd:
            continue

        from .vfx_ops import apply_m1_vfx, is_vfx_command, parse_vfx_command

        if is_vfx_command(cmd):
            parsed = parse_vfx_command(cmd, n_pal, lineno)
            apply_m1_vfx(
                st,
                anat,
                parsed,
                lineno=lineno,
                op_table=op_table,
                cur_frame_id=cur_frame_id,
                source_file=source_file,
                active_own=active_own,
                canonical_cmd=cmd,
            )
            commands += 1
            continue

        m = _RE_LAYER.match(cmd)
        if m:
            raise _perr(lineno, "layer-directive-in-flat-mode", "'layer' directive is only valid when layers.json is configured")

        m = _RE_MOVE_SEG.match(cmd)
        if m:
            raise _perr(lineno, "move-segment-in-flat-mode", "'move_segment' is only valid when layers.json is configured")

        m = _RE_ROTATE_SEG.match(cmd)
        if m:
            raise _perr(lineno, "rotate-segment-in-flat-mode", "'rotate_segment' is only valid when layers.json is configured")

        m = _RE_OWN.match(cmd)
        if m:
            pid = m.group(1)
            flags = _parse_flags(m.group(2), lineno)
            if pid == "-":
                if flags:
                    raise _perr(lineno, "invalid-patch-syntax", "'own -' takes no flags")
                active_own = None
                active_reown = False
                commands += 1
                continue
            if pid not in anat.part_to_idx:
                raise _perr(lineno, "unknown-part-in-patch", f"unknown part {pid!r}")
            unknown_flags = set(flags) - {"--reown", "--allow-reserve"}
            if unknown_flags:
                raise _perr(lineno, "invalid-patch-syntax", f"invalid flags on 'own': {sorted(unknown_flags)}")
            active_own = anat.part_to_idx[pid]
            active_reown = "--reown" in flags
            commands += 1
            continue

        m = _RE_SET.match(cmd)
        if m:
            x, y, ch, rest = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4)
            if _parse_flags(rest, lineno):
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected trailing tokens on set: {rest!r}")
            _check_box(x, y, 1, 1, w, h, lineno, "set", "rect-out-of-bounds")
            col = _check_color(ch, n_pal, lineno)
            if col >= 0 and active_own is not None and int(st.part_grid[y, x]) >= 0 and active_own != int(st.part_grid[y, x]) and not active_reown:
                old_n = anat.part_names[int(st.part_grid[y, x])]
                raise _perr(lineno, "ownership-reassignment-conflict", f"cell ({x},{y}) owned by {old_n!r}; missing --reown")
            u_acc: List[Tuple[int, int]] = []
            t_acc: Optional[List[Tuple[int, int, int, int, bool]]] = [] if lin is not None else None
            _paint_cell(x, y, col, u_acc, lineno, t_acc)
            _record_paint_trace("set", cmd, t_acc, lineno)
            _emit_unowned_warn(u_acc, lineno)
            commands += 1
            continue

        m = _RE_FILL.match(cmd)
        if m:
            x, y, bw, bh, ch, rest = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5), m.group(6)
            if _parse_flags(rest, lineno):
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected trailing tokens on fill: {rest!r}")
            _check_box(x, y, bw, bh, w, h, lineno, "fill", "rect-out-of-bounds")
            col = _check_color(ch, n_pal, lineno)
            if col >= 0 and active_own is not None and not active_reown:
                sub = st.part_grid[y : y + bh, x : x + bw]
                conflict = (sub >= 0) & (sub != active_own)
                if conflict.any():
                    cy, cx = np.nonzero(conflict)
                    old_n = anat.part_names[int(sub[cy[0], cx[0]])]
                    raise _perr(lineno, "ownership-reassignment-conflict", f"fill hits {old_n!r} without --reown")
            u_acc = []
            t_acc = [] if lin is not None else None
            for py in range(y, y + bh):
                for px in range(x, x + bw):
                    _paint_cell(px, py, col, u_acc, lineno, t_acc)
            _record_paint_trace("fill", cmd, t_acc, lineno)
            _emit_unowned_warn(u_acc, lineno)
            commands += 1
            continue

        m = _RE_AT.match(cmd)
        if m:
            x, y, rest = int(m.group(1)), int(m.group(2)), m.group(3)
            if _parse_flags(rest, lineno):
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected trailing tokens on at: {rest!r}")
            rows: List[str] = []
            while i < len(lines):
                row = lines[i].rstrip("\r").strip()
                if not row:
                    break
                if row.startswith("#"):
                    i += 1
                    continue
                if not _RE_ROW.match(row):
                    break
                rows.append(row)
                i += 1
            if not rows:
                raise _perr(lineno, "invalid-patch-syntax", "'at' has no pixel rows after it")
            rw = len(rows[0])
            rh = len(rows)
            for k_r, row in enumerate(rows):
                if len(row) != rw:
                    raise _perr(lineno, "invalid-patch-syntax", f"pasted row {k_r} has length {len(row)}, expected {rw} (equal length)")
            block = np.array(
                [[_check_color(ch, n_pal, lineno + 1 + k_r, allow_keep=True) for ch in row] for k_r, row in enumerate(rows)],
                dtype=np.int16,
            )
            _check_box(x, y, rw, rh, w, h, lineno, "pasted block", "rect-out-of-bounds")
            # Pre-check ownership conflicts before mutating any pixel (Finding E)
            if active_own is not None and not active_reown:
                for dy_r in range(rh):
                    for dx_r in range(rw):
                        if int(block[dy_r, dx_r]) >= 0:
                            po = int(st.part_grid[y + dy_r, x + dx_r])
                            if po >= 0 and po != active_own:
                                raise _perr(lineno, "ownership-reassignment-conflict", f"at hits {anat.part_names[po]!r} without --reown")
            u_acc = []
            t_acc = [] if lin is not None else None
            for dy_r in range(rh):
                for dx_r in range(rw):
                    bv = int(block[dy_r, dx_r])
                    if bv >= 0:  # '.' (-1) and '~' (-2) are strict no-ops on 'at'
                        _paint_cell(x + dx_r, y + dy_r, bv, u_acc, lineno, t_acc)
            _record_paint_trace("at", cmd, t_acc, lineno)
            _emit_unowned_warn(u_acc, lineno)
            commands += 1
            continue

        m = _RE_REPLACE.match(cmd)
        if m:
            ch_a, ch_b, rest = m.group(1), m.group(2), m.group(3)
            if _parse_flags(rest, lineno):
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected tokens on replace: {rest!r}")
            ca = _check_color(ch_a, n_pal, lineno)
            cb = _check_color(ch_b, n_pal, lineno)
            if ca == TRANSPARENT:
                raise _perr(lineno, "invalid-patch-syntax", "replace cannot take '.' as the source color")
            mask = st.grid.data == ca
            ys, xs = np.nonzero(mask)
            if cb == TRANSPARENT:
                for py, px in zip(ys.tolist(), xs.tolist()):
                    po = int(st.part_grid[py, px])
                    st.grid.data[py, px] = TRANSPARENT
                    st.part_grid[py, px] = PART_NONE
                    st.prov[py, px] = PROV_EMPTY
                    st.origin_coord[py, px] = (-1, -1)
                    if po >= 0:
                        pname = anat.part_names[po]
                        st.rigid[pname] = False
                        if pname in st.rotations:
                            st.rotations[pname].canonical_base_dirty = True
                    st.vacated_coords.add((px, py))
                    st.vacated_exposed.discard((px, py))
            else:
                st.grid.data[mask] = cb
                for py, px in zip(ys.tolist(), xs.tolist()):
                    po = int(st.part_grid[py, px])
                    if po >= 0:
                        pname = anat.part_names[po]
                        if pname in st.rotations:
                            st.rotations[pname].canonical_base_dirty = True
                        if cb != ca and st.rigid[pname]:
                            q0x, q0y = st.transforms[pname].inverse_point(px, py)
                            if 0 <= q0x < w and 0 <= q0y < h:
                                st.color_rev[st.sigma[pname]][q0y, q0x] += 1
            if lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="replace", canonical_cmd=cmd, affected_px=int(mask.sum()),
                )
                lin.apply_replace_mask(mask, to_transparent=(cb == TRANSPARENT), op_id=oid)
            commands += 1
            continue

        m = _RE_SHIFT.match(cmd)
        if m:
            dx, dy, rest = int(m.group(1)), int(m.group(2)), m.group(3)
            if _parse_flags(rest, lineno):
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected tokens on shift: {rest!r}")
            if dx == 0 and dy == 0:
                commands += 1
                continue
            ys, xs = np.nonzero(st.grid.data >= 0)
            nys, nxs = ys + dy, xs + dx
            ok = (nys >= 0) & (nys < h) & (nxs >= 0) & (nxs < w)
            if not ok.all():
                raise _perr(lineno, "move-out-of-bounds", f"shift {dx},{dy} pushes opaque pixels off the canvas")
            for vx, vy in st.vacated_coords:
                if (vx, vy) not in st.vacated_exposed and not (0 <= vx + dx < w and 0 <= vy + dy < h):
                    raise _perr(lineno, "move-out-of-bounds", f"shift {dx},{dy} pushes vacated cell ({vx},{vy}) off the canvas")
            new_c = np.full_like(st.grid.data, TRANSPARENT)
            new_p = np.full_like(st.part_grid, PART_NONE)
            new_prov = np.full_like(st.prov, PROV_EMPTY)
            new_orig = np.full_like(st.origin_coord, -1)
            new_c[nys, nxs] = st.grid.data[ys, xs]
            new_p[nys, nxs] = st.part_grid[ys, xs]
            new_prov[nys, nxs] = PROV_DISPLACED
            new_orig[nys, nxs] = st.origin_coord[ys, xs]
            new_hist: Dict[Tuple[int, int], List[str]] = {}
            for (hx, hy), stack in st.history_under.items():
                nx, ny = hx + dx, hy + dy
                if 0 <= nx < w and 0 <= ny < h:
                    new_hist[(nx, ny)] = list(stack)
            new_vac = {(vx + dx, vy + dy) for (vx, vy) in st.vacated_coords if 0 <= vx + dx < w and 0 <= vy + dy < h}
            new_exp = {(vx + dx, vy + dy) for (vx, vy) in st.vacated_exposed if 0 <= vx + dx < w and 0 <= vy + dy < h}
            op_pre_shift = st.grid.data >= 0
            st.grid.data = new_c
            st.part_grid = new_p
            st.prov = new_prov
            st.origin_coord = new_orig
            st.history_under = new_hist
            st.vacated_coords = new_vac
            st.vacated_exposed = new_exp
            st.transforms = {k: tr.translate(dx, dy) for k, tr in st.transforms.items()}
            st.rotations = {k: rec.translate(dx, dy) for k, rec in st.rotations.items()}
            if lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="shift", canonical_cmd=cmd, dx=dx, dy=dy, affected_px=int(len(ys)),
                )
                lin.apply_shift(dx, dy, oid, op_pre_shift)
            commands += 1
            continue

        m = _RE_FLIP.match(cmd)
        if m:
            if _parse_flags(m.group(1), lineno):
                raise _perr(lineno, "invalid-patch-syntax", "unexpected tokens on 'flip x'")
            new_c = st.grid.data[:, ::-1].copy()
            mirrored_p = st.part_grid[:, ::-1].copy()
            # Map part IDs via mirror_of
            new_p = mirrored_p.copy()
            for pname, pdef in anat.parts.items():
                if pdef.mirror_of is not None:
                    new_p[mirrored_p == pdef.index] = anat.part_to_idx[pdef.mirror_of]
            new_prov = np.where(new_c >= 0, PROV_DISPLACED, PROV_EMPTY).astype(np.uint8)
            new_orig = st.origin_coord[:, ::-1, :].copy()
            new_hist = {(w - 1 - hx, hy): list(stack) for (hx, hy), stack in st.history_under.items()}
            new_vac = {(w - 1 - vx, vy) for (vx, vy) in st.vacated_coords}
            new_exp = {(w - 1 - vx, vy) for (vx, vy) in st.vacated_exposed}
            new_T: Dict[str, Affine2D] = {}
            new_sigma: Dict[str, str] = {}
            new_rigid: Dict[str, bool] = {}
            new_rot: Dict[str, Any] = {}
            for pname in anat.part_names:
                src_p = anat.mirror_name(pname)
                new_T[pname] = st.transforms[src_p].flip_x(w)
                new_sigma[pname] = st.sigma[src_p]
                new_rigid[pname] = st.rigid[src_p]
                if src_p in st.rotations:
                    new_rot[pname] = st.rotations[src_p].flip_x(w)
            st.grid.data = new_c
            st.part_grid = new_p
            st.prov = new_prov
            st.origin_coord = new_orig
            st.history_under = new_hist
            st.vacated_coords = new_vac
            st.vacated_exposed = new_exp
            st.transforms = new_T
            st.sigma = new_sigma
            st.rigid = new_rigid
            st.rotations = new_rot
            st.s_canvas = -st.s_canvas
            if lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="flip_x", canonical_cmd=cmd, affected_px=int((new_c >= 0).sum()),
                )
                lin.apply_flip_x(oid, new_c >= 0)
            commands += 1
            continue

        m = _RE_MOVE.match(cmd)
        if m:
            x, y, bw, bh, dx, dy = (int(v) for v in m.groups()[:6])
            flags = _parse_flags(m.group(7), lineno)
            if any(f != "--over" for f in flags):
                raise _perr(lineno, "invalid-patch-syntax", f"invalid flags on move: {flags!r}")
            over = "--over" in flags
            _check_box(x, y, bw, bh, w, h, lineno, "move source", "rect-out-of-bounds")
            if dx == 0 and dy == 0:
                commands += 1
                continue
            _check_box(x + dx, y + dy, bw, bh, w, h, lineno, "move destination", "move-out-of-bounds")

            e_ov_pre = active_overlap_behind_map(st, anat, cur_frame_id, False)
            lifted_coords: List[Tuple[int, int, int, int, int, int]] = []  # (sx, sy, c, p, ox, oy)
            owners_moved: Set[int] = set()
            for sy in range(y, y + bh):
                for sx in range(x, x + bw):
                    c = int(st.grid.data[sy, sx])
                    if c >= 0:
                        p_idx = int(st.part_grid[sy, sx])
                        ox, oy = int(st.origin_coord[sy, sx, 0]), int(st.origin_coord[sy, sx, 1])
                        lifted_coords.append((sx, sy, c, p_idx, ox, oy))
                        if p_idx >= 0:
                            owners_moved.add(p_idx)
            lifted_src_set = {(sx, sy) for sx, sy, *_ in lifted_coords}
            # Collision check against non-lifted pixels at destination (dest is in-bounds)
            for sx, sy, c, p_idx, *_ in lifted_coords:
                tx, ty = sx + dx, sy + dy
                if (tx, ty) not in lifted_src_set and int(st.grid.data[ty, tx]) >= 0:
                    if not over:
                        raise _perr(lineno, "move-collision", f"move destination ({tx},{ty}) occupied; pass --over")

            # Check partial vs whole-part for each moved owner BEFORE clearing
            whole_part: Dict[int, bool] = {}
            buried_pre: Dict[int, bool] = {}
            for pidx in owners_moved:
                pname = anat.part_names[pidx]
                total_px = int((st.part_grid == pidx).sum())
                moved_px = sum(1 for _, _, _, pi, *_ in lifted_coords if pi == pidx)
                whole_part[pidx] = (moved_px == total_px)
                buried_pre[pidx] = _has_buried_or_unrestored(pname, st, anat, e_ov_pre, m0_masks)

            # Commit clear R_src then paste R_dst
            new_c = st.grid.data.copy()
            new_p = st.part_grid.copy()
            new_prov = st.prov.copy()
            new_orig = st.origin_coord.copy()
            new_hist = copy.deepcopy(st.history_under)
            new_vac = set(st.vacated_coords)
            new_exp = set(st.vacated_exposed)
            new_T = dict(st.transforms)
            new_rigid = dict(st.rigid)

            for sx, sy, *_ in lifted_coords:
                new_c[sy, sx] = TRANSPARENT
                new_p[sy, sx] = PART_NONE
                new_prov[sy, sx] = PROV_EMPTY
                new_orig[sy, sx] = (-1, -1)
                new_vac.add((sx, sy))
                new_exp.discard((sx, sy))

            displaced_parts_mv: Set[str] = set()
            for sx, sy, c, p_idx, ox, oy in lifted_coords:
                tx, ty = sx + dx, sy + dy
                c_dest_old = int(new_c[ty, tx])
                p_dest_old = int(new_p[ty, tx])
                if c_dest_old >= 0 and p_dest_old >= 0 and p_dest_old != p_idx:
                    vname = anat.part_names[p_dest_old]
                    new_hist.setdefault((tx, ty), []).append(st.sigma[vname])
                    displaced_parts_mv.add(vname)
                elif c_dest_old >= 0 and p_dest_old == p_idx and p_idx >= 0:
                    new_rigid[anat.part_names[p_idx]] = False
                new_c[ty, tx] = c
                new_p[ty, tx] = p_idx
                new_prov[ty, tx] = PROV_DISPLACED
                new_orig[ty, tx] = (ox, oy)
                new_vac.discard((tx, ty))
                new_exp.discard((tx, ty))

            for vname in displaced_parts_mv:
                if vname in st.rotations:
                    st.rotations[vname].canonical_base_dirty = True

            for pidx in owners_moved:
                pname = anat.part_names[pidx]
                if whole_part[pidx]:
                    new_T[pname] = new_T[pname].translate(dx, dy)
                    if buried_pre[pidx]:
                        new_rigid[pname] = False
                    if pname in st.rotations:
                        if new_rigid[pname]:
                            st.rotations[pname] = st.rotations[pname].translate(dx, dy)
                        else:
                            st.rotations[pname].canonical_base_dirty = True
                else:
                    new_rigid[pname] = False
                    if pname in st.rotations:
                        st.rotations[pname].canonical_base_dirty = True
                    if anat.parts[pname].is_attachment_unit:
                        st.patch_warnings.append(
                            {
                                "level": "warn",
                                "code": "split-part-move",
                                "frame": cur_frame_id,
                                "coords": [(sx, sy) for sx, sy, _, pi, *_ in lifted_coords if pi == pidx],
                                "message": f"frame ({cur_frame_id}) line {lineno}: partial raw `move` split attachment unit {pname!r}.",
                            }
                        )

            st.grid.data = new_c
            st.part_grid = new_p
            st.prov = new_prov
            st.origin_coord = new_orig
            st.history_under = new_hist
            st.vacated_coords = new_vac
            st.vacated_exposed = new_exp
            st.transforms = new_T
            st.rigid = new_rigid
            if lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="move", canonical_cmd=cmd, dx=dx, dy=dy, affected_px=len(lifted_coords),
                )
                lin.apply_move_cells([(sx, sy) for sx, sy, *_ in lifted_coords], dx, dy, oid)
            commands += 1
            continue

        m = _RE_COPY.match(cmd)
        if m:
            x, y, bw, bh, x2, y2 = (int(v) for v in m.groups()[:6])
            rest_toks = _parse_flags(m.group(7), lineno)
            as_part: Optional[str] = None
            over = False
            idx_t = 0
            while idx_t < len(rest_toks):
                tok = rest_toks[idx_t]
                if tok == "--over":
                    over = True
                    idx_t += 1
                elif tok == "as" and idx_t + 1 < len(rest_toks):
                    as_part = rest_toks[idx_t + 1]
                    idx_t += 2
                else:
                    raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {tok!r} on copy")

            _check_box(x, y, bw, bh, w, h, lineno, "copy source", "rect-out-of-bounds")
            _check_box(x2, y2, bw, bh, w, h, lineno, "copy destination", "move-out-of-bounds")

            # Gather opaque source pixels
            src_cells: List[Tuple[int, int, int, int]] = []  # (dx_r, dy_r, color, part_idx)
            s_owners: Set[int] = set()
            for ry_r in range(bh):
                for rx_r in range(bw):
                    c = int(st.grid.data[y + ry_r, x + rx_r])
                    if c >= 0:
                        p_idx = int(st.part_grid[y + ry_r, x + rx_r])
                        src_cells.append((rx_r, ry_r, c, p_idx))
                        s_owners.add(p_idx)

            # Resolve target part T per 5-case copy contract (always validate `as <T>` if given)
            target_idx: Optional[int] = None
            if as_part is not None:
                if as_part not in anat.part_to_idx:
                    raise _perr(lineno, "unknown-part-in-patch", f"unknown part {as_part!r} in copy")
                target_idx = anat.part_to_idx[as_part]
                if anat.parts[as_part].is_attachment_unit and (st.part_grid == target_idx).any():
                    raise _perr(lineno, "duplicate-attachment-copy", f"cannot copy into existing attachment unit {as_part!r}")
            elif active_own is not None:
                tname = anat.part_names[active_own]
                target_idx = active_own
                if anat.parts[tname].is_attachment_unit and (st.part_grid == target_idx).any():
                    raise _perr(lineno, "duplicate-attachment-copy", f"cannot copy into existing attachment unit {tname!r}")
            else:
                if not src_cells:
                    commands += 1
                    continue
                if len(s_owners) > 1 or PART_UNKNOWN in s_owners:
                    raise _perr(lineno, "ambiguous-multipart-copy", "copy source spans multiple/UNKNOWN parts; pass 'as <part>' or use 'own'")
                only_p = next(iter(s_owners))
                tname = anat.part_names[only_p]
                if anat.parts[tname].is_attachment_unit:
                    raise _perr(lineno, "duplicate-attachment-copy", f"cannot duplicate attachment unit {tname!r}")
                target_idx = only_p

            if not src_cells:
                commands += 1
                continue

            assert target_idx is not None
            tname = anat.part_names[target_idx]
            # Check destination collision BEFORE mutating
            for rx_r, ry_r, _c, _pi in src_cells:
                dx_t, dy_t = x2 + rx_r, y2 + ry_r
                if int(st.grid.data[dy_t, dx_t]) >= 0 and not over:
                    raise _perr(lineno, "copy-collision", f"copy destination ({dx_t},{dy_t}) occupied; pass --over")

            # Commit paste atomically
            for rx_r, ry_r, c, _pi in src_cells:
                dx_t, dy_t = x2 + rx_r, y2 + ry_r
                c_old = int(st.grid.data[dy_t, dx_t])
                p_old = int(st.part_grid[dy_t, dx_t])
                if c_old >= 0:
                    if p_old >= 0 and p_old != target_idx:
                        vname = anat.part_names[p_old]
                        st.history_under.setdefault((dx_t, dy_t), []).append(st.sigma[vname])
                        if vname in st.rotations:
                            st.rotations[vname].canonical_base_dirty = True
                else:
                    # MIN-04: vacated cell -> OCCUPIED, pop ONE matching top_0 iff top_0 == sigma[tname]
                    stack = st.history_under.get((dx_t, dy_t))
                    if stack and stack[-1] == st.sigma[tname]:
                        stack.pop()
                        if not stack:
                            st.history_under.pop((dx_t, dy_t), None)
                st.grid.data[dy_t, dx_t] = c
                st.part_grid[dy_t, dx_t] = target_idx
                st.prov[dy_t, dx_t] = PROV_NEWLY_PAINTED
                st.origin_coord[dy_t, dx_t] = (-1, -1)
                st.vacated_coords.discard((dx_t, dy_t))
                st.vacated_exposed.discard((dx_t, dy_t))
            st.rigid[tname] = False
            if tname in st.rotations:
                st.rotations[tname].canonical_base_dirty = True
            if lin is not None and op_table is not None:
                pairs = [(x + rx_r, y + ry_r, x2 + rx_r, y2 + ry_r, target_idx) for rx_r, ry_r, _c, _pi in src_cells]
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="copy", canonical_cmd=cmd, part=tname, affected_px=len(pairs),
                )
                lin.apply_copy_cells(pairs, oid)
            commands += 1
            continue

        m = _RE_MOVE_PART.match(cmd)
        if m:
            root_part, dx, dy = m.group(1), int(m.group(2)), int(m.group(3))
            flags = _parse_flags(m.group(4), lineno)
            if root_part not in anat.part_to_idx:
                raise _perr(lineno, "unknown-part-in-patch", f"unknown part {root_part!r}")
            valid_mp_flags = {"--with-children", "--self-only", "--over", "--under"}
            if set(flags) - valid_mp_flags:
                raise _perr(lineno, "invalid-patch-syntax", f"unknown flag(s) on move_part: {sorted(set(flags) - valid_mp_flags)}")
            has_wc = "--with-children" in flags
            has_so = "--self-only" in flags
            if has_wc == has_so:  # MIN-02: require exactly one!
                raise _perr(lineno, "invalid-patch-syntax", "move_part requires exactly one of --with-children or --self-only")
            over = "--over" in flags
            under = "--under" in flags
            if over and under:
                raise _perr(lineno, "invalid-patch-syntax", "--over and --under are mutually exclusive on move_part")
            if dx == 0 and dy == 0:
                commands += 1
                continue

            # Determine lifted pixels per part (simultaneous lift, pin_policy resolution on descendants)
            lifted_by_part: Dict[str, Set[Tuple[int, int]]] = {}

            def _gather(pid: str, direct_target: bool) -> None:
                pidx = anat.part_to_idx[pid]
                mask = st.part_grid == pidx
                if not mask.any():
                    lifted = set()
                elif direct_target:
                    lifted = {(int(x), int(y)) for y, x in zip(*np.nonzero(mask))}
                else:
                    # Child resolved through J_0 = joint(sigma_c)
                    canon_c = st.sigma[pid]
                    j0 = anat.joint_by_child.get(canon_c)
                    if j0 is None or j0.pin_policy.mode == "none" or not _match_frame(j0.pin_policy.frames, cur_frame_id, False):
                        lifted = {(int(x), int(y)) for y, x in zip(*np.nonzero(mask))}
                    elif j0.pin_policy.mode == "whole_unit":
                        lifted = set()  # skip pinned whole_unit child
                    else:  # tip_contact
                        ar = j0.pin_policy.anchor_region
                        assert ar is not None
                        ax, ay, aw, ah = (w - (ar[0] + ar[2]), ar[1], ar[2], ar[3]) if st.s_canvas == -1 else ar
                        lifted = set()
                        for comp in connected_components_mask(mask, anat.parts[pid].connectivity):
                            if not any(ax <= px < ax + aw and ay <= py < ay + ah for px, py in comp):
                                lifted.update(comp)
                if lifted:
                    lifted_by_part[pid] = lifted
                if has_wc:
                    # Descendants recurse even if child skipped or only unanchored components lifted?
                    # If child is pinned whole_unit and skipped, only traverse children if child lifted (standard rigid tree);
                    # if root or partial child moved, descendants follow recursively.
                    if direct_target or lifted:
                        for ch in anat.children_by_part.get(pid, ()):
                            _gather(ch, direct_target=False)

            _gather(root_part, direct_target=True)
            all_lifted: Set[Tuple[int, int]] = set()
            for pts in lifted_by_part.values():
                all_lifted |= pts
            if not all_lifted:
                commands += 1
                continue

            # Step 2: Check ALL destination bounds BEFORE mutating
            for px, py in all_lifted:
                tx, ty = px + dx, py + dy
                if not (0 <= tx < w and 0 <= ty < h):
                    raise _perr(lineno, "move-out-of-bounds", f"move_part destination ({tx},{ty}) is outside canvas")

            # Step 3: Check default collision BEFORE mutating
            if not over and not under:
                for px, py in all_lifted:
                    tx, ty = px + dx, py + dy
                    if (tx, ty) not in all_lifted and int(st.grid.data[ty, tx]) >= 0:
                        raise _perr(lineno, "move-part-collision", f"move_part destination ({tx},{ty}) occupied; pass --over or --under")

            e_ov_pre = active_overlap_behind_map(st, anat, cur_frame_id, False)
            total_px_pre = {pid: int((st.part_grid == anat.part_to_idx[pid]).sum()) for pid in lifted_by_part}
            buried_pre = {pid: _has_buried_or_unrestored(pid, st, anat, e_ov_pre, m0_masks) for pid in lifted_by_part}

            # Step 4-6: Stage & commit
            snapshot_cells = {
                (px, py): (
                    int(st.grid.data[py, px]),
                    int(st.part_grid[py, px]),
                    int(st.origin_coord[py, px, 0]),
                    int(st.origin_coord[py, px, 1]),
                )
                for px, py in all_lifted
            }
            new_c = st.grid.data.copy()
            new_p = st.part_grid.copy()
            new_prov = st.prov.copy()
            new_orig = st.origin_coord.copy()
            new_hist = copy.deepcopy(st.history_under)
            new_vac = set(st.vacated_coords)
            new_exp = set(st.vacated_exposed)
            new_T = dict(st.transforms)
            new_rigid = dict(st.rigid)

            # Clear all lifted sources
            for px, py in all_lifted:
                new_c[py, px] = TRANSPARENT
                new_p[py, px] = PART_NONE
                new_prov[py, px] = PROV_EMPTY
                new_orig[py, px] = (-1, -1)
                new_vac.add((px, py))
                new_exp.discard((px, py))

            written_count = {pid: 0 for pid in lifted_by_part}
            skipped_count = {pid: 0 for pid in lifted_by_part}
            self_collision = {pid: False for pid in lifted_by_part}

            written_src_pts: List[Tuple[int, int]] = []
            displaced_parts_mp: Set[str] = set()
            for pid, pts in lifted_by_part.items():
                pidx = anat.part_to_idx[pid]
                for px, py in pts:
                    tx, ty = px + dx, py + dy
                    c_val, _, ox, oy = snapshot_cells[(px, py)]
                    c_dest_old = int(new_c[ty, tx])
                    p_dest_old = int(new_p[ty, tx])
                    if c_dest_old >= 0:
                        if under:
                            skipped_count[pid] += 1
                            if p_dest_old == pidx:
                                self_collision[pid] = True
                            continue
                        # over == True
                        if p_dest_old >= 0:
                            if p_dest_old != pidx:
                                vname = anat.part_names[p_dest_old]
                                new_hist.setdefault((tx, ty), []).append(st.sigma[vname])
                                displaced_parts_mp.add(vname)
                            else:
                                self_collision[pid] = True
                    new_c[ty, tx] = c_val
                    new_p[ty, tx] = pidx
                    new_prov[ty, tx] = PROV_DISPLACED
                    new_orig[ty, tx] = (ox, oy)
                    new_vac.discard((tx, ty))
                    new_exp.discard((tx, ty))
                    written_count[pid] += 1
                    written_src_pts.append((px, py))

            for vname in displaced_parts_mp:
                if vname in st.rotations:
                    st.rotations[vname].canonical_base_dirty = True

            for pid, pts in lifted_by_part.items():
                full_lift = len(pts) == total_px_pre[pid]
                if full_lift:
                    if written_count[pid] >= 1:
                        new_T[pid] = new_T[pid].translate(dx, dy)
                    if skipped_count[pid] > 0 or self_collision[pid] or buried_pre[pid]:
                        new_rigid[pid] = False
                    if pid in st.rotations:
                        if skipped_count[pid] == 0 and not self_collision[pid]:
                            st.rotations[pid] = st.rotations[pid].translate(dx, dy)
                        else:
                            st.rotations[pid].canonical_base_dirty = True
                else:
                    new_rigid[pid] = False
                    if pid in st.rotations:
                        st.rotations[pid].canonical_base_dirty = True

            st.grid.data = new_c
            st.part_grid = new_p
            st.prov = new_prov
            st.origin_coord = new_orig
            st.history_under = new_hist
            st.vacated_coords = new_vac
            st.vacated_exposed = new_exp
            st.transforms = new_T
            st.rigid = new_rigid
            if lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="move_part", canonical_cmd=cmd, part=root_part, dx=dx, dy=dy,
                    affected_px=len(written_src_pts),
                )
                lin.apply_move_cells(list(all_lifted), dx, dy, oid, written_src=written_src_pts)
            commands += 1
            continue

        m = _RE_ROTATE_PART.match(cmd)
        if m:
            from .provenance import (
                LINEAGE_EMPTY,
                LINEAGE_LOCAL_DEFORM,
                LINEAGE_PATCH_PAINT,
            )
            from .rotate import (
                RotationRecord,
                count_rotated_clipped_pixels,
                parse_rotate_cmd_suffix,
                pick_seam_fill_color,
                resolve_joint_pivot,
                rotate_indexed_mask_with_map,
                rotate_point,
                weld_rotated_joint_seam,
            )

            root_part, deg = m.group(1), float(m.group(2))
            if root_part not in anat.part_to_idx:
                raise _perr(lineno, "unknown-part-in-patch", f"unknown part {root_part!r}")
            around_xy, pivot_joint, wc_opt, over, under, rot_method = parse_rotate_cmd_suffix(
                m.group(3), lineno, allow_children_flags=True, include_method=True
            )
            if pivot_joint is not None and pivot_joint not in anat.joints:
                raise _perr(lineno, "unknown-joint-in-patch", f"unknown joint {pivot_joint!r}")
            if abs(deg) <= 1e-9:
                commands += 1
                continue
            has_wc = bool(wc_opt)
            eff_col = rotate_collision_policy if rotate_collision_policy is not None else ("over" if over else "under")
            perm_set = set(rotate_permitted_occluded)

            if around_xy is not None:
                pivot_xy = around_xy
            elif pivot_joint is not None:
                pivot_xy = resolve_joint_pivot(anat, pivot_joint, state=st)
            else:
                j0 = anat.joint_by_child.get(st.sigma[root_part])
                if j0 is not None:
                    pivot_xy = resolve_joint_pivot(anat, j0.id, state=st)
                else:
                    rmask = st.part_grid == anat.part_to_idx[root_part]
                    if rmask.any():
                        rys, rxs = np.nonzero(rmask)
                        pivot_xy = (float(rxs.mean()), float(rys.mean()))
                    else:
                        pivot_xy = (w / 2.0 - 0.5, h / 2.0 - 0.5)

            lifted_parts: List[str] = []

            def _gather_rot_parts(pid: str, direct_target: bool) -> None:
                pidx_g = anat.part_to_idx[pid]
                has_px = bool((st.part_grid == pidx_g).any()) or (pid in st.rotations)
                if not direct_target:
                    j_c = anat.joint_by_child.get(st.sigma[pid])
                    if j_c is not None and j_c.pin_policy.mode == "whole_unit" and _match_frame(j_c.pin_policy.frames, cur_frame_id, False):
                        return
                if has_px:
                    lifted_parts.append(pid)
                if has_wc and (direct_target or has_px):
                    for ch in anat.children_by_part.get(pid, ()):
                        _gather_rot_parts(ch, direct_target=False)

            _gather_rot_parts(root_part, direct_target=True)
            if not lifted_parts:
                commands += 1
                continue

            all_lifted_mask = np.zeros((h, w), dtype=bool)
            for pid in lifted_parts:
                all_lifted_mask |= st.part_grid == anat.part_to_idx[pid]
            if not all_lifted_mask.any():
                commands += 1
                continue

            non_lifted_occupied = (st.grid.data >= 0) & (~all_lifted_mask)
            lin_cur = st.lineage

            new_c = st.grid.data.copy()
            new_p = st.part_grid.copy()
            new_prov = st.prov.copy()
            new_orig = st.origin_coord.copy()
            new_hist = copy.deepcopy(st.history_under)
            new_vac = set(st.vacated_coords)
            new_exp = set(st.vacated_exposed)
            new_rigid = dict(st.rigid)
            new_rot = {k: v.copy() for k, v in st.rotations.items()}

            ly_all, lx_all = np.nonzero(all_lifted_mask)
            lifted_coords_all = [(int(px_i), int(py_i)) for py_i, px_i in zip(ly_all.tolist(), lx_all.tolist())]
            for px_i, py_i in lifted_coords_all:
                new_c[py_i, px_i] = TRANSPARENT
                new_p[py_i, px_i] = PART_NONE
                new_prov[py_i, px_i] = PROV_EMPTY
                new_orig[py_i, px_i] = (-1, -1)
                new_vac.add((px_i, py_i))
                new_exp.discard((px_i, py_i))

            rotated_masks: Dict[str, np.ndarray] = {}
            all_written_dst_to_src: Dict[Tuple[int, int], Tuple[int, int, int, Optional[Tuple[int, int]], int]] = {}
            lifted_set = set(lifted_parts)
            displaced_parts_rot: Set[str] = set()
            clipped_total = 0
            occluded_total = 0

            for pid in lifted_parts:
                pidx = anat.part_to_idx[pid]
                cur_mask = st.part_grid == pidx
                if pid in new_rot:
                    rec = new_rot[pid].copy()
                    pivot_changed = (
                        abs(pivot_xy[0] - rec.pivot_xy[0]) > 1e-4
                        or abs(pivot_xy[1] - rec.pivot_xy[1]) > 1e-4
                    )
                    if rec.canonical_base_dirty or pivot_changed:
                        rec.base_mask = cur_mask.copy()
                        rec.base_colors = np.where(cur_mask, st.grid.data, TRANSPARENT).astype(np.int16)
                        rec.base_root_origins = lin_cur.root_origin_xy.copy() if lin_cur is not None else None
                        rec.base_theta_deg = rec.theta_deg
                        rec.pivot_xy = (float(pivot_xy[0]), float(pivot_xy[1]))
                        rec.canonical_base_dirty = False
                    prev_theta = rec.theta_deg
                    rec.theta_deg = rec.theta_deg + deg
                else:
                    if not cur_mask.any():
                        continue
                    base_roots = lin_cur.root_origin_xy.copy() if lin_cur is not None else None
                    rec = RotationRecord(
                        theta_deg=deg,
                        pivot_xy=(float(pivot_xy[0]), float(pivot_xy[1])),
                        base_colors=np.where(cur_mask, st.grid.data, TRANSPARENT).astype(np.int16),
                        base_mask=cur_mask.copy(),
                        canonical_base_dirty=False,
                        base_theta_deg=0.0,
                        base_root_origins=base_roots,
                    )
                    prev_theta = 0.0

                render_deg = rec.theta_deg - rec.base_theta_deg
                clipped_cnt, first_oob = count_rotated_clipped_pixels(
                    rec.base_mask, render_deg, rec.pivot_xy, method=rot_method
                )
                if rotate_bounds_policy == "error" and clipped_cnt > 0:
                    from .motion_plan import MotionPlanError

                    raise MotionPlanError(
                        f"motion-out-of-bounds: rotate_part {pid!r} clipped {clipped_cnt}px at {first_oob} on frame {cur_frame_id!r}",
                        code="motion-out-of-bounds",
                    )
                clipped_total += clipped_cnt
                out_c, out_m, dst_to_src = rotate_indexed_mask_with_map(
                    rec.base_colors, rec.base_mask, st.grid.palette, render_deg, rec.pivot_xy, method=rot_method
                )

                # Bounded <=1px joint seam weld against stationary or co-rotated parent
                par_name = anat.parts[pid].parent
                if par_name is not None and out_m.any():
                    par_mask: Optional[np.ndarray] = None
                    weld_piv = rec.pivot_xy
                    if par_name not in lifted_set:
                        par_mask = st.part_grid == anat.part_to_idx[par_name]
                    elif par_name in rotated_masks:
                        par_mask = rotated_masks[par_name]
                        j_ch = anat.joint_by_child.get(st.sigma[pid])
                        if j_ch is not None:
                            jp0 = resolve_joint_pivot(anat, j_ch.id, state=st)
                            weld_piv = rotate_point(jp0[0], jp0[1], deg, rec.pivot_xy)
                    if par_mask is not None and par_mask.any():
                        fill_col = pick_seam_fill_color(out_c, out_m, weld_piv)
                        if fill_col >= 0:
                            blocked = non_lifted_occupied | (new_p >= 0)
                            probe = np.where(blocked, 0, out_c).astype(np.int16)
                            pre_weld_m = out_m.copy()
                            if weld_rotated_joint_seam(probe, out_m, weld_piv, par_mask, fill_col) > 0:
                                wy_arr, wx_arr = np.nonzero(out_m & (~pre_weld_m))
                                for wy_i, wx_i in zip(wy_arr.tolist(), wx_arr.tolist()):
                                    out_c[wy_i, wx_i] = fill_col
                                    if dst_to_src:
                                        near_dst = min(
                                            dst_to_src.keys(),
                                            key=lambda pt: (pt[0] - wx_i) ** 2 + (pt[1] - wy_i) ** 2,
                                        )
                                        dst_to_src[(wx_i, wy_i)] = dst_to_src[near_dst]

                rotated_masks[pid] = out_m.copy()
                delta_prev = prev_theta - rec.base_theta_deg
                canon_pidx = anat.part_to_idx[st.sigma[pid]]

                rys, rxs = np.nonzero(out_m)
                for ty, tx in zip(rys.tolist(), rxs.tolist()):
                    c_dest_old = int(new_c[ty, tx])
                    p_dest_old = int(new_p[ty, tx])
                    if c_dest_old >= 0:
                        if eff_col == "forbid":
                            from .motion_plan import MotionPlanError

                            raise MotionPlanError(
                                f"motion-layer-collision: rotate_part {pid!r} collides at ({tx},{ty}) on frame {cur_frame_id!r}",
                                code="motion-layer-collision",
                            )
                        if eff_col == "under":
                            occluded_total += 1
                            continue
                        if perm_set and p_dest_old >= 0 and anat.part_names[p_dest_old] not in perm_set:
                            from .motion_plan import MotionPlanError

                            raise MotionPlanError(
                                f"motion-layer-collision: rotate_part {pid!r} overwrites non-permitted {anat.part_names[p_dest_old]!r} at ({tx},{ty})",
                                code="motion-layer-collision",
                            )
                        if p_dest_old >= 0 and p_dest_old != pidx:
                            vname = anat.part_names[p_dest_old]
                            new_hist.setdefault((tx, ty), []).append(st.sigma[vname])
                            displaced_parts_rot.add(vname)
                    sx, sy = dst_to_src.get((tx, ty), (tx, ty))
                    new_c[ty, tx] = int(out_c[ty, tx])
                    new_p[ty, tx] = pidx
                    new_prov[ty, tx] = PROV_DISPLACED
                    if abs(delta_prev) <= 1e-9:
                        ox = int(st.origin_coord[sy, sx, 0])
                        oy = int(st.origin_coord[sy, sx, 1])
                        new_orig[ty, tx] = (ox, oy) if ox >= 0 else (sx, sy)
                    else:
                        px_prev_f, py_prev_f = rotate_point(sx, sy, delta_prev, rec.pivot_xy)
                        px_prev = int(math.floor(px_prev_f + 0.5))
                        py_prev = int(math.floor(py_prev_f + 0.5))
                        if (
                            0 <= px_prev < w
                            and 0 <= py_prev < h
                            and int(st.part_grid[py_prev, px_prev]) == pidx
                            and int(st.origin_coord[py_prev, px_prev, 0]) >= 0
                        ):
                            new_orig[ty, tx] = st.origin_coord[py_prev, px_prev]
                        else:
                            new_orig[ty, tx] = (-1, -1)
                    new_vac.discard((tx, ty))
                    new_exp.discard((tx, ty))

                    root_xy: Optional[Tuple[int, int]] = None
                    if rec.base_root_origins is not None:
                        rx0 = int(rec.base_root_origins[sy, sx, 0])
                        ry0 = int(rec.base_root_origins[sy, sx, 1])
                        if rx0 >= 0:
                            root_xy = (rx0, ry0)
                    elif lin_cur is not None:
                        rx0 = int(lin_cur.root_origin_xy[sy, sx, 0])
                        ry0 = int(lin_cur.root_origin_xy[sy, sx, 1])
                        if rx0 >= 0:
                            root_xy = (rx0, ry0)
                    all_written_dst_to_src[(tx, ty)] = (sx, sy, pidx, root_xy, canon_pidx)

                new_rigid[pid] = False
                new_rot[pid] = rec

            for vname in displaced_parts_rot:
                if vname in new_rot:
                    new_rot[vname].canonical_base_dirty = True

            if rotate_stats_out is not None:
                rotate_stats_out["clipped_px"] = rotate_stats_out.get("clipped_px", 0) + clipped_total
                rotate_stats_out["occluded_px"] = rotate_stats_out.get("occluded_px", 0) + occluded_total

            st.grid.data = new_c
            st.part_grid = new_p
            st.prov = new_prov
            st.origin_coord = new_orig
            st.history_under = new_hist
            st.vacated_coords = new_vac
            st.vacated_exposed = new_exp
            st.rigid = new_rigid
            st.rotations = new_rot

            if lin_cur is not None or op_table is not None:
                oid = 0
                if op_table is not None:
                    oid = op_table.record(
                        frame_id=cur_frame_id,
                        source_file=source_file,
                        line_no=lineno,
                        op_kind="rotate_part",
                        canonical_cmd=cmd,
                        part=root_part,
                        affected_px=len(all_written_dst_to_src),
                        params={"theta_deg": new_rot[root_part].theta_deg if root_part in new_rot else deg, "pivot_xy": list(pivot_xy)},
                    )
                elif lin_cur is not None:
                    oid = int(lin_cur.op_id_grid.max()) + 1
                if lin_cur is not None:
                    oid_u = np.uint32(oid)
                    for lx_i, ly_i in lifted_coords_all:
                        lin_cur.lineage_class[ly_i, lx_i] = LINEAGE_EMPTY
                        lin_cur.op_id_grid[ly_i, lx_i] = oid_u
                        lin_cur.root_origin_xy[ly_i, lx_i] = (-1, -1)
                        lin_cur.root_origin_part[ly_i, lx_i] = -1
                        lin_cur.root_origin_layer[ly_i, lx_i] = -1
                        lin_cur.hop_count[ly_i, lx_i] = 0
                        lin_cur.revealed_by_op_id[ly_i, lx_i] = 0
                    for (tx, ty), (_sx, _sy, pidx_w, root_xy, canon_pidx) in all_written_dst_to_src.items():
                        lin_cur.op_id_grid[ty, tx] = oid_u
                        if root_xy is not None:
                            lin_cur.lineage_class[ty, tx] = LINEAGE_LOCAL_DEFORM
                            lin_cur.root_origin_xy[ty, tx] = root_xy
                            lin_cur.root_origin_part[ty, tx] = np.int16(canon_pidx)
                        else:
                            lin_cur.lineage_class[ty, tx] = LINEAGE_PATCH_PAINT
                            lin_cur.root_origin_xy[ty, tx] = (-1, -1)
                            lin_cur.root_origin_part[ty, tx] = np.int16(pidx_w)
                        lin_cur.revealed_by_op_id[ty, tx] = 0
            commands += 1
            continue

        m = _RE_RESTORE.match(cmd)
        if m:
            u_name, src_id, rest = m.group(1), m.group(2), m.group(3)
            if u_name not in anat.part_to_idx:
                raise _perr(lineno, "unknown-part-in-patch", f"unknown part {u_name!r} in restore")
            if src_id not in frame_states_by_id:
                raise _perr(lineno, "unknown-restore-source", f"unknown restore source frame {src_id!r}")
            box: Tuple[int, int, int, int] = (0, 0, w, h)
            if rest.strip():
                min_r = _RE_RESTORE_IN.match(rest)
                if not min_r:
                    raise _perr(lineno, "invalid-patch-syntax", f"invalid restore suffix {rest!r}")
                rx, ry, rw, rh = (int(v) for v in min_r.groups())
                _check_box(rx, ry, rw, rh, w, h, lineno, "restore rect", "rect-out-of-bounds")
                box = (rx, ry, rw, rh)

            src_st = frame_states_by_id[src_id]
            base_st = frame_states_by_id.get(st.base_id or "master", frame_states_by_id["master"])
            u0 = st.sigma[u_name]
            u_s = src_st.inv_sigma(u0)
            u_b = base_st.inv_sigma(u0)
            s_step = st.s_canvas * base_st.s_canvas
            e_ov_0 = active_overlap_behind_map(st, anat, cur_frame_id, False)

            bx, by, bw, bh = box
            target_pixels: List[Tuple[int, int]] = []
            for py in range(by, by + bh):
                for px in range(bx, bx + bw):
                    if (px, py) in st.vacated_coords and (px, py) not in st.vacated_exposed and int(st.grid.data[py, px]) < 0:
                        stack = st.history_under.get((px, py), [])
                        e0 = {stack[-1]} if stack else e_ov_0.get((px, py), set())
                        if u0 in e0:
                            target_pixels.append((px, py))

            if not target_pixels:
                raise _perr(lineno, "restore-empty-target", f"restore {u_name!r} from {src_id!r}: V_U is empty")
            if not st.rigid[u_name] or not src_st.rigid[u_s]:
                raise _perr(lineno, "restore-stale", f"restore {u_name!r} from {src_id!r}: target or source frame is non-rigid")

            staged_writes: List[Tuple[int, int, int, int, int]] = []  # (px, py, c_val, p_bx, p_by)
            src_u_idx = anat.part_to_idx[u_s]
            for px, py in target_pixels:
                stack = st.history_under.get((px, py), [])
                if not stack and len(e_ov_0.get((px, py), set())) > 1:
                    raise _perr(lineno, "restore-stale", f"restore {u_name!r}: ambiguous empty-stack overlap at ({px},{py})")
                q0x, q0y = st.transforms[u_name].inverse_point(px, py)
                if not (0 <= q0x < w and 0 <= q0y < h and bool(m0_masks[u0][q0y, q0x])):
                    raise _perr(lineno, "restore-stale", f"restore {u_name!r}: ({px},{py}) -> q0=({q0x},{q0y}) not in M0({u0})")
                psx, psy = src_st.transforms[u_s].apply_point(q0x, q0y)
                if not (0 <= psx < w and 0 <= psy < h) or int(src_st.grid.data[psy, psx]) < 0 or int(src_st.part_grid[psy, psx]) != src_u_idx:
                    raise _perr(
                        lineno,
                        "restore-source-not-owner",
                        f"restore {u_name!r} from {src_id!r}: p_src=({psx},{psy}) not owned by {u_s!r}",
                    )
                if int(st.color_rev[u0][q0y, q0x]) != int(src_st.color_rev[u0][q0y, q0x]):
                    raise _perr(lineno, "restore-stale", f"restore {u_name!r}: color_rev changed at q0=({q0x},{q0y})")
                pbx, pby = base_st.transforms[u_b].apply_point(q0x, q0y)
                if not (0 <= pbx < w and 0 <= pby < h):
                    raise _perr(lineno, "restore-stale", f"restore {u_name!r}: p_B=({pbx},{pby}) out of bounds")
                staged_writes.append((px, py, int(src_st.grid.data[psy, psx]), pbx, pby))

            # Commit all validated restore pixels atomically
            u_idx = anat.part_to_idx[u_name]
            restore_trace: List[Tuple[int, int, int, int, int]] = []
            for px, py, c_val, pbx, pby in staged_writes:
                st.grid.data[py, px] = c_val
                st.part_grid[py, px] = u_idx
                st.origin_coord[py, px] = (pbx, pby)
                st.prov[py, px] = PROV_BASE_STATIONARY if (pbx == px and pby == py and s_step == 1) else PROV_DISPLACED
                if lin is not None:
                    q0x, q0y = st.transforms[u_name].inverse_point(px, py)
                    restore_trace.append((px, py, int(q0x), int(q0y), anat.part_to_idx[u0]))
                stack = st.history_under.get((px, py))
                if stack:
                    stack.pop()
                    if not stack:
                        st.history_under.pop((px, py), None)
                st.vacated_coords.discard((px, py))
                st.vacated_exposed.discard((px, py))
            if lin is not None and op_table is not None and restore_trace:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="restore", canonical_cmd=cmd, part=u_name, affected_px=len(restore_trace),
                )
                lin.apply_restore_cells(restore_trace, oid)
            commands += 1
            continue

        m = _RE_EXPOSE.match(cmd)
        if m:
            rx, ry, rw, rh, rest = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5)
            if _parse_flags(rest, lineno):
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected tokens on expose: {rest!r}")
            _check_box(rx, ry, rw, rh, w, h, lineno, "expose rect", "rect-out-of-bounds")
            for py in range(ry, ry + rh):
                for px in range(rx, rx + rw):
                    if int(st.grid.data[py, px]) < 0:
                        st.history_under.pop((px, py), None)
                        st.vacated_exposed.add((px, py))
                        st.vacated_coords.discard((px, py))
            commands += 1
            continue

        raise _perr(
            lineno,
            "invalid-patch-syntax",
            f"unrecognized command {cmd!r}. Valid: at, move, copy, shift, set, fill, replace, flip x, own, move_part, rotate_part, restore, expose.",
        )

    changed = int((st.grid.data != base_state.grid.data).sum())
    return M1PatchResult(st, changed, commands)


# ---------------------------------------------------------------------------
# M1 Validators (B1 / B2+C3 / B3 / B5 / Frame-0 & Multi-Frame Contact Matrix)
# ---------------------------------------------------------------------------


def _dilate_mask(mask: np.ndarray, conn: int = 8) -> np.ndarray:
    h, w = mask.shape
    pad = np.pad(mask, 1, constant_values=False)
    out = mask.copy()
    if conn == 4:
        out |= pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:]
    else:
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if (dy, dx) != (0, 0):
                    out |= pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w]
    return out


def _contact_edges_count(mask_a: np.ndarray, mask_b: np.ndarray, conn: int) -> int:
    """Count distinct contact edges (q_a in mask_a, q_b in mask_b) under 4 or 8 connectivity."""
    # Right, down edges + (if 8-conn) down-right, down-left edges counted between A and B pixels.
    total = 0
    # Horizontal: (x,y) <-> (x+1,y)
    total += int((mask_a[:, :-1] & mask_b[:, 1:]).sum()) + int((mask_b[:, :-1] & mask_a[:, 1:]).sum())
    # Vertical: (x,y) <-> (x,y+1)
    total += int((mask_a[:-1, :] & mask_b[1:, :]).sum()) + int((mask_b[:-1, :] & mask_a[1:, :]).sum())
    if conn == 8:
        total += int((mask_a[:-1, :-1] & mask_b[1:, 1:]).sum()) + int((mask_b[:-1, :-1] & mask_a[1:, 1:]).sum())
        total += int((mask_a[:-1, 1:] & mask_b[1:, :-1]).sum()) + int((mask_b[:-1, 1:] & mask_a[1:, :-1]).sum())
    return total


def _align_coords_mask(mask_b: np.ndarray, s_step: int, w: int) -> np.ndarray:
    return mask_b[:, ::-1] if s_step == -1 else mask_b


def _extract_enclosed_holes(fg_mask: np.ndarray, c_fg: int) -> List[Set[Tuple[int, int]]]:
    """Jordan-dual enclosed hole extraction on 1px-padded ~fg_mask."""
    c_bg = 4 if c_fg == 8 else 8
    h, w = fg_mask.shape
    pad = np.pad(~fg_mask, 1, constant_values=True)
    ph, pw = pad.shape
    visited = [[False] * pw for _ in range(ph)]
    nbrs = ((0, -1), (-1, 0), (1, 0), (0, 1)) if c_bg == 4 else (
        (-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)
    )
    # Exterior floodfill from (0,0)
    q = deque([(0, 0)])
    visited[0][0] = True
    pad_list = pad.tolist()
    while q:
        cx, cy = q.popleft()
        for dx, dy in nbrs:
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < pw and 0 <= ny < ph and pad_list[ny][nx] and not visited[ny][nx]:
                visited[ny][nx] = True
                q.append((nx, ny))

    holes: List[Set[Tuple[int, int]]] = []
    for y0 in range(1, h + 1):
        for x0 in range(1, w + 1):
            if not pad_list[y0][x0] or visited[y0][x0]:
                continue
            comp: Set[Tuple[int, int]] = set()
            hq = deque([(x0, y0)])
            visited[y0][x0] = True
            while hq:
                cx, cy = hq.popleft()
                comp.add((cx - 1, cy - 1))
                for dx, dy in nbrs:
                    nx, ny = cx + dx, cy + dy
                    if 1 <= nx <= w and 1 <= ny <= h and pad_list[ny][nx] and not visited[ny][nx]:
                        visited[ny][nx] = True
                        hq.append((nx, ny))
            holes.append(comp)
    holes.sort(key=lambda s: (min(p[1] for p in s), min(p[0] for p in s)))
    return holes


def _hole_dilate8(pts: Set[Tuple[int, int]]) -> Set[Tuple[int, int]]:
    out: Set[Tuple[int, int]] = set()
    for x, y in pts:
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                out.add((x + dx, y + dy))
    return out


def _hole_centroid(pts: Set[Tuple[int, int]]) -> Tuple[float, float]:
    n = float(len(pts))
    return sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n


def _match_holes_exact(
    h0_hats: List[Set[Tuple[int, int]]],
    hf_holes: List[Set[Tuple[int, int]]],
    m_hole_f: np.ndarray,
    *,
    fwd_cov: float,
    recip_cov: float,
    thin_overlap: float,
    resize_min: float,
    resize_max: float,
    resize_pad: int,
    centroid_cap: float,
) -> Tuple[List[Tuple[int, int]], Dict[Tuple[int, int], Tuple[int, int]]]:
    """Deterministic exact max-cardinality + lexicographic (sum O_exact, sum O_dil) bipartite matcher."""
    n0, nf = len(h0_hats), len(hf_holes)
    h, w = m_hole_f.shape
    h0_dils = [_hole_dilate8(a) for a in h0_hats]
    hf_dils = [_hole_dilate8(b) for b in hf_holes]
    c0s = [_hole_centroid(a) for a in h0_hats]
    cfs = [_hole_centroid(b) for b in hf_holes]

    adj: List[List[int]] = [[] for _ in range(n0)]
    weights: Dict[Tuple[int, int], Tuple[int, int]] = {}
    unit_steps = [(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dx, dy) != (0, 0)]

    for i, a in enumerate(h0_hats):
        sa = len(a)
        a_dil = h0_dils[i]
        c0x, c0y = c0s[i]
        for j, b in enumerate(hf_holes):
            sb = len(b)
            # Resize bound
            max_allowed = max(float(sa + resize_pad), resize_max * sa)
            if sb < resize_min * sa or sb > max_allowed:
                continue
            # Universal centroid bound
            cfx, cfy = cfs[j]
            if max(abs(cfx - c0x), abs(cfy - c0y)) > centroid_cap:
                continue
            o_exact = len(a & b)
            o_dil = len(a_dil & b)
            r_dil = len(a & hf_dils[j])
            if (o_dil / sb) < fwd_cov:
                continue
            if o_exact >= 1:
                if (r_dil / sa) < recip_cov:
                    continue
            else:
                # Branch B: A <= M_hole_F, dH_inf == 1, thin step v exists, B <= dilate8(A+v, 1)
                if not all(0 <= px < w and 0 <= py < h and bool(m_hole_f[py, px]) for px, py in a):
                    continue
                if o_dil != sb or r_dil != sa:
                    continue
                ok_v = False
                for vx, vy in unit_steps:
                    shifted = {(px + vx, py + vy) for px, py in a}
                    if shifted & a:
                        continue
                    if (len(shifted & b) / max(sa, sb)) < thin_overlap:
                        continue
                    if b.issubset(_hole_dilate8(shifted)):
                        ok_v = True
                        break
                if not ok_v:
                    continue
            adj[i].append(j)
            weights[(i, j)] = (o_exact, o_dil)

    # Exact recursive search for small hole counts; deterministic greedy fallback above 12
    # prevents exponential blowup on high-resolution or noisy multi-hole sprites.
    if n0 > 12 or nf > 12:
        ranked = sorted(
            ((o_ex, o_dil, -i, -j, i, j) for (i, j), (o_ex, o_dil) in weights.items()),
            reverse=True,
        )
        used_i: Set[int] = set()
        used_j_set: Set[int] = set()
        greedy_edges: List[Tuple[int, int]] = []
        for _, _, _, _, i, j in ranked:
            if i not in used_i and j not in used_j_set:
                used_i.add(i)
                used_j_set.add(j)
                greedy_edges.append((i, j))
        greedy_edges.sort()
        return greedy_edges, weights

    best_key: Optional[Tuple[int, int, int, Tuple[int, ...]]] = None
    best_edges: List[Tuple[int, int]] = []
    used_j = [False] * nf
    cur_edges: List[Tuple[int, int]] = []

    def _dfs(idx_i: int, sum_ex: int, sum_dil: int) -> None:
        nonlocal best_key, best_edges
        rem_possible = sum(1 for k in range(idx_i, n0) if adj[k])
        if best_key is not None and len(cur_edges) + rem_possible < best_key[0]:
            return
        if idx_i == n0:
            neg_lex = tuple(-v for e in cur_edges for v in e)
            cand_key = (len(cur_edges), sum_ex, sum_dil, neg_lex)
            if best_key is None or cand_key > best_key:
                best_key = cand_key
                best_edges = list(cur_edges)
            return
        # Option 1: match idx_i with some available j
        for j in adj[idx_i]:
            if not used_j[j]:
                used_j[j] = True
                cur_edges.append((idx_i, j))
                oe, od = weights[(idx_i, j)]
                _dfs(idx_i + 1, sum_ex + oe, sum_dil + od)
                cur_edges.pop()
                used_j[j] = False
        # Option 2: leave idx_i unmatched
        _dfs(idx_i + 1, sum_ex, sum_dil)

    _dfs(0, 0, 0)
    return best_edges, weights


def _valid_interior_support_mask(
    part_name: str,
    st: M1FrameState,
    anat: AnatomySpec,
    fid: Optional[str],
    is_f0: bool,
) -> np.ndarray:
    """Symmetrical ValidInteriorSupport_k(u) for new-part-hole only (C3)."""
    h, w = st.height, st.width
    support = np.zeros((h, w), dtype=bool)
    pdef = anat.parts[part_name]
    forb_u = anat.expand_refs(pdef.forbidden_contacts)
    desc = anat.strict_descendants(part_name)
    for d in desc:
        if d in forb_u or part_name in anat.expand_refs(anat.parts[d].forbidden_contacts):
            continue
        d_idx = anat.part_to_idx[d]
        support |= (st.grid.data >= 0) & (st.part_grid == d_idx)

    # Active overlaps[] & occlusions[] targeting part_name
    for ov in anat.overlaps:
        occ_cur_set = {st.inv_sigma(o0) for o0 in anat.expand_ref(ov.occluder)}
        if st.inv_sigma(ov.behind) != part_name:
            continue
        anchor = ov.behind if ov.coordinate_space == "behind_master" else (ov.occluder if ov.coordinate_space == "occluder_master" else None)
        pts = _r_eff_coords(region=ov.region, cspace=ov.coordinate_space, frames_rule=ov.frames, fid=fid, is_f0=is_f0, st=st, anat=anat, anchor_canon=anchor)
        for px, py in pts:
            if int(st.grid.data[py, px]) >= 0 and int(st.part_grid[py, px]) >= 0:
                owner = anat.part_names[int(st.part_grid[py, px])]
                if owner in occ_cur_set and owner != part_name:
                    support[py, px] = True

    for occ in anat.occlusions:
        if st.inv_sigma(occ.part) != part_name:
            continue
        occ_cur = st.inv_sigma(occ.occluded_by)
        anchor = occ.occluded_by if occ.coordinate_space == "occluder_master" else (occ.part if occ.coordinate_space == "part_master" else None)
        pts = _r_eff_coords(region=occ.region, cspace=occ.coordinate_space, frames_rule=occ.frames, fid=fid, is_f0=is_f0, st=st, anat=anat, anchor_canon=anchor)
        occ_idx = anat.part_to_idx[occ_cur]
        for px, py in pts:
            if int(st.grid.data[py, px]) >= 0 and int(st.part_grid[py, px]) == occ_idx:
                support[py, px] = True
    return support


def edt2_squared(mask: np.ndarray) -> np.ndarray:
    """Exact 2D squared Euclidean distance transform in O(H*W) memory without SciPy.

    For each cell `(y, x)`, returns the exact integer minimum `(x - x')^2 + (y - y')^2`
    over all `(y', x')` where `mask[y', x']` is True. If `mask` is empty, returns a
    sentinel >= `H^2 + W^2 + 1`.
    """
    m = np.asarray(mask, dtype=bool)
    h, w = m.shape
    inf = int(h * h + w * w + 1)
    if not m.any():
        return np.full((h, w), inf, dtype=np.int64)

    # Pass 1: exact 1D distance along columns (vectorized across all W columns)
    d = np.where(m, 0, inf).astype(np.int64)
    for y in range(1, h):
        d[y] = np.minimum(d[y], d[y - 1] + 1)
    for y in range(h - 2, -1, -1):
        d[y] = np.minimum(d[y], d[y + 1] + 1)
    g = np.where(d >= inf, inf, d * d)

    # Pass 2: exact 1D squared distance along rows
    out = np.empty((h, w), dtype=np.int64)
    if w <= 512:
        xs = np.arange(w, dtype=np.int64)
        dx2 = (xs[:, None] - xs[None, :]) ** 2
        chunk = max(1, min(h, 2_000_000 // max(1, w * w)))
        for y0 in range(0, h, chunk):
            y1 = min(h, y0 + chunk)
            out[y0:y1] = (g[y0:y1, None, :] + dx2[None, :, :]).min(axis=2)
        return out

    # Exact O(H*W) Felzenszwalb-Huttenlocher parabolic lower envelope for W > 512
    v = np.empty(w, dtype=np.int64)
    z = np.empty(w + 1, dtype=np.float64)
    for y in range(h):
        f = g[y]
        k = -1
        for q in range(w):
            fq = int(f[q])
            if fq >= inf:
                continue
            if k < 0:
                k = 0
                v[0] = q
                z[0] = -float("inf")
                z[1] = float("inf")
                continue
            while True:
                vk = int(v[k])
                fvk = int(f[vk])
                s = ((fq + q * q) - (fvk + vk * vk)) / (2.0 * (q - vk))
                if s <= z[k]:
                    k -= 1
                    if k < 0:
                        k = 0
                        v[0] = q
                        z[0] = -float("inf")
                        z[1] = float("inf")
                        break
                else:
                    k += 1
                    v[k] = q
                    z[k] = s
                    z[k + 1] = float("inf")
                    break
        if k < 0:
            out[y, :] = inf
            continue
        idx = 0
        for q in range(w):
            while z[idx + 1] < q:
                idx += 1
            vk = int(v[idx])
            out[y, q] = (q - vk) * (q - vk) + int(f[vk])
    return out


def _d_cell(mask_a: np.ndarray, mask_b: np.ndarray) -> float:
    """Exact Chebyshev-1-eroded cell distance in O(H*W) via 3x3 dilation + exact 2D EDT.

    Mathematically identical to `min_{a in A, b in B} hypot(max(0, |xa-xb|-1), max(0, |ya-yb|-1))`
    without allocating O(|A|*|B|) pairwise distance matrices.
    """
    ma = np.asarray(mask_a, dtype=bool)
    mb = np.asarray(mask_b, dtype=bool)
    h, w = mb.shape
    pad_b = np.zeros((h + 2, w + 2), dtype=bool)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            pad_b[dy : dy + h, dx : dx + w] |= mb
    dist2 = edt2_squared(pad_b)[1 : h + 1, 1 : w + 1]
    return float(np.sqrt(int(dist2[ma].min())))


def _active_complete_occlusion(part_cur: str, st: M1FrameState, anat: AnatomySpec, fid: Optional[str], is_f0: bool) -> bool:
    for occ in anat.occlusions:
        if not occ.complete_occlusion or st.inv_sigma(occ.part) != part_cur:
            continue
        if not _match_frame(occ.frames, fid, is_f0):
            continue
        occ_idx = anat.part_to_idx[st.inv_sigma(occ.occluded_by)]
        if int((st.part_grid == occ_idx).sum()) > 0:
            return True
    return False


def _eval_contacts_and_structure_for_frame(
    st: M1FrameState,
    anat: AnatomySpec,
    fid: Optional[str],
    is_f0: bool,
    findings: List[Dict[str, Any]],
    frame_role: Optional[str] = None,
    mold_blueprint: Optional[Any] = None,
) -> None:
    """Run Frame-0 & multi-frame shared M1 checks: occlusions, separations, joints, contacts, topology."""
    h, w = st.height, st.width
    e_ov_0 = active_overlap_behind_map(st, anat, fid, is_f0)

    def _warn(code: str, msg: str, coords: Optional[Sequence[Tuple[int, int]]] = None) -> None:
        item: Dict[str, Any] = {"level": "warn", "code": code, "message": msg}
        if fid is not None:
            item["frame"] = fid
        if coords:
            item["coords"] = list(coords)
        findings.append(item)

    prefix = f"frame ({fid})" if fid else "frame 0"

    # Valid occlusions map for this frame
    valid_occ_bridges_joint: Set[Tuple[str, str]] = set()
    valid_occ_bridges_topo: Set[str] = set()
    valid_occ_credit: Dict[str, int] = {}
    for occ in anat.occlusions:
        if not _match_frame(occ.frames, fid, is_f0):
            continue
        occ_cur = st.inv_sigma(occ.occluded_by)
        part_cur = st.inv_sigma(occ.part)
        occ_mask = st.part_grid == anat.part_to_idx[occ_cur]
        if not occ_mask.any():
            _warn("invalid-occlusion", f"{prefix}: occlusion {occ.id!r} occluder {occ_cur!r} has 0 pixels.")
            continue
        anchor = occ.occluded_by if occ.coordinate_space == "occluder_master" else (occ.part if occ.coordinate_space == "part_master" else None)
        pts = _r_eff_coords(region=occ.region, cspace=occ.coordinate_space, frames_rule=occ.frames, fid=fid, is_f0=is_f0, st=st, anat=anat, anchor_canon=anchor)
        in_reg_count = sum(1 for px, py in pts if bool(occ_mask[py, px]))
        valid_occ_credit[part_cur] = valid_occ_credit.get(part_cur, 0) + in_reg_count
        if occ.bridges_parent_joint:
            valid_occ_bridges_joint.add((part_cur, occ_cur))
        if occ.bridges_topology:
            valid_occ_bridges_topo.add(part_cur)

    # Separations
    active_sep_children: Dict[str, SeparationRule] = {}
    for sep in anat.separations:
        if _match_frame(sep.frames, fid, is_f0):
            active_sep_children[sep.child] = sep

    if not is_f0:
        for pid, sep in active_sep_children.items():
            p = anat.parts[pid].parent
            assert p is not None
            mc = st.part_grid == anat.part_to_idx[pid]
            mp = st.part_grid == anat.part_to_idx[p]
            if not mc.any():
                if not _active_complete_occlusion(pid, st, anat, fid, is_f0):
                    _warn("missing-separated-part", f"{prefix}: separated child {pid!r} missing.")
                continue
            if not mp.any():
                if not _active_complete_occlusion(p, st, anat, fid, is_f0):
                    _warn("missing-separated-part", f"{prefix}: separated parent {p!r} missing.")
                continue
            dc = _d_cell(mc, mp)
            c_pts = [(int(x), int(y)) for y, x in zip(*np.nonzero(mc))]
            if dc < sep.min_gap_px:
                _warn(
                    "separation-gap-too-small",
                    f"{prefix}: separation {sep.id!r} ({pid}->{p}) d_cell={dc:.2f} < min_gap_px={sep.min_gap_px}.",
                    c_pts,
                )
            elif sep.max_distance_px is not None and dc > sep.max_distance_px:
                _warn(
                    "separation-distance-exceeded",
                    f"{prefix}: separation {sep.id!r} ({pid}->{p}) d_cell={dc:.2f} > max_distance_px={sep.max_distance_px}.",
                    c_pts,
                )

    # Active overlaps set for endpoint-aware edge_exempt(u, q, v, r)
    # Build (u_cur, v_cur) -> Set[(x, y)] where u_cur in occluders_F(ov) and v_cur == behind_F(ov)
    ov_regions_pair: Dict[Tuple[str, str], Set[Tuple[int, int]]] = {}
    for ov in anat.overlaps:
        if not _match_frame(ov.frames, fid, is_f0):
            continue
        beh_cur = st.inv_sigma(ov.behind)
        anchor = ov.behind if ov.coordinate_space == "behind_master" else (ov.occluder if ov.coordinate_space == "occluder_master" else None)
        pts = _r_eff_coords(region=ov.region, cspace=ov.coordinate_space, frames_rule=ov.frames, fid=fid, is_f0=is_f0, st=st, anat=anat, anchor_canon=anchor)
        for o0 in anat.expand_ref(ov.occluder):
            occ_cur = st.inv_sigma(o0)
            ov_regions_pair.setdefault((occ_cur, beh_cur), set()).update(pts)

    # Joint contact (joint-gap / wrong-contact-zone) + Frame-0 separations
    if is_f0:
        for pid, sep in active_sep_children.items():
            p = anat.parts[pid].parent
            assert p is not None
            mc = st.part_grid == anat.part_to_idx[pid]
            mp = st.part_grid == anat.part_to_idx[p]
            if mc.any() and mp.any():
                dc = _d_cell(mc, mp)
                c_pts = [(int(x), int(y)) for y, x in zip(*np.nonzero(mc))]
                if dc < sep.min_gap_px:
                    _warn("separation-gap-too-small", f"{prefix}: d_cell={dc:.2f} < {sep.min_gap_px}", c_pts)
                elif sep.max_distance_px is not None and dc > sep.max_distance_px:
                    _warn("separation-distance-exceeded", f"{prefix}: d_cell={dc:.2f} > {sep.max_distance_px}", c_pts)

    # Attachment missing & Joints
    for pid, pdef in anat.parts.items():
        if pdef.is_attachment_unit and not is_f0:
            if not (st.part_grid == pdef.index).any() and not _active_complete_occlusion(pid, st, anat, fid, is_f0):
                _warn("missing-attachment-unit", f"{prefix}: attachment unit {pid!r} vanished without complete_occlusion.")

    for pid, pdef in anat.parts.items():
        if pdef.parent is None or pid in active_sep_children:
            continue
        j0 = anat.joint_by_child.get(st.sigma[pid])
        if j0 is None:
            continue
        p = pdef.parent
        mc = st.part_grid == pdef.index
        mp = st.part_grid == anat.part_to_idx[p]
        if not mc.any() or not mp.any():
            continue
        if _active_complete_occlusion(pid, st, anat, fid, is_f0):
            continue
        # Joint bridging via valid occlusion
        total_edges = _contact_edges_count(mc, mp, j0.connectivity)
        bridged = False
        for occ_rule in anat.occlusions:
            if st.inv_sigma(occ_rule.part) == pid and occ_rule.bridges_parent_joint and (pid, st.inv_sigma(occ_rule.occluded_by)) in valid_occ_bridges_joint:
                mo = st.part_grid == anat.part_to_idx[st.inv_sigma(occ_rule.occluded_by)]
                if _contact_edges_count(mc, mo, j0.connectivity) >= 1 and _contact_edges_count(mo, mp, j0.connectivity) >= 1:
                    bridged = True
                    break
        if total_edges < j0.min_contact_edges and not bridged:
            c_pts = [(int(x), int(y)) for y, x in zip(*np.nonzero(mc))]
            _warn(
                "joint-gap",
                f"{prefix}: {pid!r} -> {p!r} has {total_edges} contact edges (min {j0.min_contact_edges}).",
                c_pts,
            )
            continue
        if j0.allowed_contact is not None and not bridged:
            ac = st.transforms[p].apply_rect(*j0.allowed_contact)
            ax, ay, aw, ah = ac
            ac_mask = np.zeros_like(mp)
            x0, x1 = max(0, ax), min(w, ax + aw)
            y0, y1 = max(0, ay), min(h, ay + ah)
            if x0 < x1 and y0 < y1:
                ac_mask[y0:y1, x0:x1] = True
            zone_edges = _contact_edges_count(mc, mp & ac_mask, j0.connectivity)
            if zone_edges < j0.min_contact_edges:
                c_pts = [(int(x), int(y)) for y, x in zip(*np.nonzero(mc))]
                _warn(
                    "wrong-contact-zone",
                    f"{prefix}: {pid!r} contacts {p!r} outside allowed_contact ({zone_edges} < {j0.min_contact_edges}).",
                    c_pts,
                )

    # Same-Layer Endpoint-Aware Contact Matrix (forbidden-contact + wrong-parent)
    part_masks = {pname: (st.part_grid == pdef.index) for pname, pdef in anat.parts.items()}
    for u, udef in anat.parts.items():
        mu = part_masks[u]
        if not mu.any():
            continue
        if _active_complete_occlusion(u, st, anat, fid, is_f0):
            continue
        allowed_set = {u} | ({udef.parent} if udef.parent else set()) | set(anat.children_by_part.get(u, ())) | anat.expand_refs(udef.allowed_contacts)
        forb_set = anat.expand_refs(udef.forbidden_contacts)
        u_pts = [(int(py), int(px)) for py, px in zip(*np.nonzero(mu))]  # (y, x)
        nbrs = ((0, -1), (-1, 0), (1, 0), (0, 1)) if udef.connectivity == 4 else (
            (-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)
        )
        for v, vdef in anat.parts.items():
            if v in allowed_set or not part_masks[v].any():
                continue
            ov_uv = ov_regions_pair.get((u, v), set())
            ov_vu = ov_regions_pair.get((v, u), set())
            hit_coords: List[Tuple[int, int]] = []
            v_idx = vdef.index
            for py, px in u_pts:
                for dx, dy in nbrs:
                    nx, ny = px + dx, py + dy
                    if 0 <= nx < w and 0 <= ny < h and int(st.part_grid[ny, nx]) == v_idx:
                        if (px, py) in ov_uv or (nx, ny) in ov_vu:
                            continue
                        hit_coords.append((px, py))
                        break
            if hit_coords:
                if udef.is_attachment_unit and not vdef.ephemeral_vfx:
                    _warn("wrong-parent", f"{prefix}: attachment {u!r} touches non-parent {v!r} at {hit_coords[0]}.", hit_coords)
                if v in forb_set:
                    _warn("forbidden-contact", f"{prefix}: {u!r} makes forbidden contact with {v!r} at {hit_coords[0]}.", hit_coords)

    # Topology check
    for u, udef in anat.parts.items():
        if udef.ephemeral_vfx or anat.parts[st.sigma[u]].ephemeral_vfx:
            continue
        mu = part_masks[u]
        if not mu.any():
            continue
        if _active_complete_occlusion(u, st, anat, fid, is_f0):
            continue
        eff_mask = mu
        if u in valid_occ_bridges_topo:
            for occ_rule in anat.occlusions:
                if st.inv_sigma(occ_rule.part) == u and occ_rule.bridges_topology:
                    occ_cur = st.inv_sigma(occ_rule.occluded_by)
                    if int((part_masks[occ_cur]).sum()) > 0:
                        eff_mask = eff_mask | part_masks[occ_cur]
        n_comp = len(connected_components_mask(eff_mask, udef.connectivity))
        limit = 1 if udef.topology_mode == "single" else udef.max_components
        if (
            not is_f0
            and frame_role == "breakdown_smear"
            and _m1_part_has_active_deform(
                st,
                anat,
                u,
                udef,
                mold_blueprint=mold_blueprint,
                allow_mold_rigid_rot=False,
            )
        ):
            limit = max(limit, 3)
        if n_comp > limit:
            c_pts = [(int(x), int(y)) for y, x in zip(*np.nonzero(mu))]
            _warn(
                "topology-change",
                f"{prefix}: {u!r} has {n_comp} components (max {limit}).",
                c_pts,
            )


_eval_m1_frame_core = _eval_contacts_and_structure_for_frame


def lint_anatomy_frames(
    spec: Any,  # AnimSpec
    frames: Sequence[Any],  # List[ResolvedFrame]
) -> List[Dict[str, Any]]:
    """Run full M1 or M2 validation across resolved animation frames."""
    if getattr(spec, "layers_spec", None) is not None:
        from .layers import lint_m2_frames

        return lint_m2_frames(spec, frames)
    anat: AnatomySpec = spec.anatomy_spec
    assert anat is not None
    findings: List[Dict[str, Any]] = []
    min_sock_retain = float(spec.checks.get("min_socket_retain", DEFAULT_MIN_SOCKET_RETAIN))

    m1_states: List[M1FrameState] = [f.m1_state for f in frames]
    states_by_id: Dict[str, M1FrameState] = {"master": init_m1_frame0(anat)}
    states_by_id.update({f.spec.id: f.m1_state for f in frames})
    m0_masks = {name: (anat.parts_grid == idx) for name, idx in anat.part_to_idx.items()}
    w, h = anat.width, anat.height

    # Precompute Frame-0 enclosed holes per canonical part using ValidInteriorSupport_0
    h0_by_canon: Dict[str, List[Set[Tuple[int, int]]]] = {}
    for pname, pdef in anat.parts.items():
        if pdef.ephemeral_vfx:
            h0_by_canon[pname] = []
            continue
        m0_hole = m0_masks[pname] | _valid_interior_support_mask(pname, states_by_id["master"], anat, frames[0].spec.id, True)
        h0_by_canon[pname] = _extract_enclosed_holes(m0_hole, pdef.connectivity)

    # Check post-flip runtime overlap vs separation conflict across every frame (R5.2 B5 CE-7)
    for idx_f, (fs_obj, st) in enumerate(zip(frames, m1_states)):
        fid = fs_obj.spec.id
        is_f0 = idx_f == 0
        for sep in anat.separations:
            if sep.min_gap_px <= 0.0 or not _match_frame(sep.frames, fid, is_f0):
                continue
            p_cur = anat.parts[sep.child].parent
            for ov in anat.overlaps:
                if ov.frames == "all" or not _match_frame(ov.frames, fid, is_f0):
                    continue
                beh_cur = st.inv_sigma(ov.behind)
                occ_curs = {st.inv_sigma(o0) for o0 in anat.expand_ref(ov.occluder)}
                if (sep.child in occ_curs and beh_cur == p_cur) or (beh_cur == sep.child and p_cur in occ_curs):
                    raise AnatomyError(
                        f"conflicting-overlap-and-separation: frame {fid!r} overlap {ov.id!r} vs separation {sep.id!r}",
                        code="conflicting-overlap-and-separation",
                    )

    for idx_f, (fs_obj, st) in enumerate(zip(frames, m1_states)):
        fid = fs_obj.spec.id
        is_f0 = idx_f == 0
        # 1. Carry forward patch-time warnings (`split-part-move`, `unowned-pixels`, `missing-frame-parts`)
        for pw in st.patch_warnings:
            findings.append(dict(pw))

        # 2. Shared checks (occlusions, separations, joints, contact matrix, topology)
        frame_role = getattr(fs_obj.spec, "role", None)
        bp_f = getattr(fs_obj, "mold_blueprint", None)
        _eval_contacts_and_structure_for_frame(
            st,
            anat,
            fid,
            is_f0,
            findings,
            frame_role=frame_role,
            mold_blueprint=bp_f,
        )

        if is_f0:
            continue

        # Multi-frame checks (F >= 1): part-area-drift, new-part-hole, B1 socket_moved & B3 remnants, VacatedLedger
        def _warn_f(code: str, msg: str, coords: Optional[Sequence[Tuple[int, int]]] = None) -> None:
            it: Dict[str, Any] = {"level": "warn", "code": code, "frame": fid, "message": msg}
            if coords:
                it["coords"] = list(coords)
            findings.append(it)

        base_id = fs_obj.spec.base or "master"
        base_st = states_by_id.get(base_id, states_by_id["master"])
        s_step = st.s_canvas * base_st.s_canvas

        # Valid occlusion credit for area drift
        occ_credit: Dict[str, int] = {}
        for occ in anat.occlusions:
            if not _match_frame(occ.frames, fid, False):
                continue
            occ_cur = st.inv_sigma(occ.occluded_by)
            part_cur = st.inv_sigma(occ.part)
            occ_mask = st.part_grid == anat.part_to_idx[occ_cur]
            if not occ_mask.any():
                continue
            anchor = occ.occluded_by if occ.coordinate_space == "occluder_master" else (occ.part if occ.coordinate_space == "part_master" else None)
            pts = _r_eff_coords(region=occ.region, cspace=occ.coordinate_space, frames_rule=occ.frames, fid=fid, is_f0=False, st=st, anat=anat, anchor_canon=anchor)
            occ_credit[part_cur] = occ_credit.get(part_cur, 0) + sum(1 for px, py in pts if bool(occ_mask[py, px]))

        # part-area-drift & new-part-hole
        for u, udef in anat.parts.items():
            u0 = st.sigma[u]
            if udef.ephemeral_vfx or anat.parts[u0].ephemeral_vfx:
                continue
            mu = st.part_grid == udef.index
            a0 = int(m0_masks[u0].sum())
            af = int(mu.sum())
            tol = anat.parts[u0].area_tolerance
            if tol is not None and a0 > 0:
                if not _active_complete_occlusion(u, st, anat, fid, False):
                    cred = occ_credit.get(u, 0)
                    eff_af = af + min(cred, max(0, a0 - af)) if af < a0 else af
                    drift = abs(eff_af - a0) / a0
                    if drift > tol and not _is_deform_role_area_drift_exempt(
                        frame_role,
                        a0=a0,
                        af=af,
                        eff_af=eff_af,
                        has_active_deform=_m1_part_has_active_deform(
                            st,
                            anat,
                            u,
                            udef,
                            mold_blueprint=bp_f,
                            allow_mold_rigid_rot=True,
                        ),
                    ):
                        pts = [(int(x), int(y)) for y, x in zip(*np.nonzero(mu))]
                        _warn_f(
                            "part-area-drift",
                            f"frame ({fid}): {u!r} area is {af}px vs {a0}px at f0 ({drift:.0%} > tol {tol:.0%}).",
                            pts,
                        )

            # new-part-hole (B2 + C3)
            if af > 0:
                m_hole_f = mu | _valid_interior_support_mask(u, st, anat, fid, False)
                hf_all = _extract_enclosed_holes(m_hole_f, udef.connectivity)
                # Transform Frame-0 holes H_0(sigma_u) via T_u^(F)
                tu = st.transforms[u]
                h0_hats: List[Set[Tuple[int, int]]] = []
                for h0 in h0_by_canon[u0]:
                    h0_hats.append({tu.apply_point(qx, qy) for qx, qy in h0})
                # Cavity exemption (non-deleted before transform; delete only HF completely inside active T_u(cav.region))
                cav_pts: Set[Tuple[int, int]] = set()
                for cav in anat.cavities:
                    if st.inv_sigma(cav.part) != u:
                        continue
                    anchor = cav.part if cav.coordinate_space == "part_master" else None
                    cav_pts |= _r_eff_coords(region=cav.region, cspace=cav.coordinate_space, frames_rule=cav.frames, fid=fid, is_f0=False, st=st, anat=anat, anchor_canon=anchor)
                hf_filt = [hj for hj in hf_all if not hj.issubset(cav_pts)]
                if hf_filt or h0_hats:
                    matched_edges, _ = _match_holes_exact(
                        h0_hats,
                        hf_filt,
                        m_hole_f,
                        fwd_cov=DEFAULT_HOLE_FWD_COV,
                        recip_cov=DEFAULT_HOLE_RECIP_COV,
                        thin_overlap=DEFAULT_HOLE_THIN_SHIFT_OVERLAP,
                        resize_min=DEFAULT_HOLE_RESIZE_MIN,
                        resize_max=DEFAULT_HOLE_RESIZE_MAX,
                        resize_pad=DEFAULT_HOLE_RESIZE_ABS_PAD,
                        centroid_cap=DEFAULT_HOLE_MAX_CENTROID_SHIFT,
                    )
                    matched_i = {i_m for i_m, _ in matched_edges}
                    matched_j = {j_m for _, j_m in matched_edges}
                    unmatched_j = [hj for j_m, hj in enumerate(hf_filt) if j_m not in matched_j]
                    if unmatched_j:
                        pts_bad = sorted(unmatched_j[0])
                        _warn_f(
                            "new-part-hole",
                            f"frame ({fid}): {u!r} has {len(unmatched_j)} new/split enclosed hole(s) at {pts_bad[0]}.",
                            pts_bad,
                        )
                    else:
                        # Merged holes check
                        for i_m, h0h in enumerate(h0_hats):
                            if i_m in matched_i or not h0h:
                                continue
                            for j_m in matched_j:
                                if len(h0h & hf_filt[j_m]) / len(h0h) >= DEFAULT_HOLE_MERGE_ABSORB:
                                    pts_bad = sorted(hf_filt[j_m])
                                    _warn_f(
                                        "new-part-hole",
                                        f"frame ({fid}): holes in {u!r} merged unexpectedly at {pts_bad[0]}.",
                                        pts_bad,
                                    )
                                    break

        # B1 socket_moved + B3 attachment remnants (only for patched frames, not direct full-grid)
        if not st.is_direct_grid:
            active_sep_set = {s.child for s in anat.separations if _match_frame(s.frames, fid, False)}
            for u, udef in anat.parts.items():
                if not udef.is_attachment_unit:
                    continue
                p = udef.parent
                assert p is not None
                u0 = st.sigma[u]
                j0 = anat.joint_by_child.get(u0)
                if j0 is None:
                    continue
                u_b = u if s_step == 1 else anat.mirror_name(u)
                p_b = p if s_step == 1 else anat.mirror_name(p)
                mu_b_aligned = _align_coords_mask(base_st.part_grid == anat.part_to_idx[u_b], s_step, w)
                mp_b_aligned = _align_coords_mask(base_st.part_grid == anat.part_to_idx[p_b], s_step, w)
                mf_u = st.part_grid == udef.index
                mf_p = st.part_grid == anat.part_to_idx[p]

                # Aligned anchor_box T~_p^(B)(J0.anchor_box)
                if j0.anchor_box is not None:
                    ax_b, ay_b, aw_b, ah_b = base_st.transforms[p_b].apply_rect(*j0.anchor_box)
                    if s_step == -1:
                        ax_b = w - (ax_b + aw_b)
                    abox_mask = np.zeros((h, w), dtype=bool)
                    x0, x1 = max(0, ax_b), min(w, ax_b + aw_b)
                    y0, y1 = max(0, ay_b), min(h, ay_b + ah_b)
                    if x0 < x1 and y0 < y1:
                        abox_mask[y0:y1, x0:x1] = True
                    p_sock_cand = mp_b_aligned & abox_mask
                    if not p_sock_cand.any() and not base_st.rigid[p_b]:
                        p_sock_cand = mp_b_aligned
                        findings.append(
                            {
                                "level": "info",
                                "code": "empty-joint-anchor",
                                "frame": fid,
                                "message": f"frame ({fid}): non-rigid base anchor fallback to full aligned parent mask for {u!r}.",
                            }
                        )
                else:
                    p_sock_cand = mp_b_aligned

                # K~_B(J): parent pixels in p_sock_cand adjacent to aligned mu_b_aligned under J0.connectivity
                k_b = p_sock_cand & _dilate_mask(mu_b_aligned, j0.connectivity)
                k_b_cnt = int(k_b.sum())
                socket_moved = False
                k_eff_f = np.zeros((h, w), dtype=bool)

                if k_b_cnt > 0:
                    # Origin delta_rel[q] = q - Phi_{B->F}(origin_coord[q])
                    oy_p, ox_p = np.nonzero(k_b & mf_p & (st.origin_coord[..., 0] >= 0))
                    k_orig = np.zeros((h, w), dtype=bool)
                    if len(ox_p):
                        ocx = st.origin_coord[oy_p, ox_p, 0]
                        ocy = st.origin_coord[oy_p, ox_p, 1]
                        phi_x = (w - 1 - ocx) if s_step == -1 else ocx
                        same = (phi_x == ox_p) & (ocy == oy_p)
                        k_orig[oy_p[same], ox_p[same]] = True
                    band = _dilate_mask(k_b, 8)
                    band_unchanged = bool(((mf_p & band) == (mp_b_aligned & band)).all())
                    if band_unchanged:
                        k_eff_f = k_orig | (k_b & mf_p & (st.prov == PROV_NEWLY_PAINTED))
                    else:
                        k_eff_f = k_orig
                    k_eff_cnt = int(k_eff_f.sum())
                    edges_ok = _contact_edges_count(mu_b_aligned, k_eff_f, j0.connectivity)
                    if edges_ok < j0.min_contact_edges or (k_eff_cnt / k_b_cnt) < min_sock_retain:
                        socket_moved = True

                # Remnants R_F(u)
                if not mf_u.any():
                    continue
                r_f = np.zeros((h, w), dtype=bool)
                u_mask_rem = mf_u & (st.origin_coord[..., 0] >= 0)
                if u in st.rotations:
                    u_mask_rem = u_mask_rem & (st.prov == PROV_BASE_STATIONARY)
                uy, ux = np.nonzero(u_mask_rem)
                if len(ux):
                    u_ocx = st.origin_coord[uy, ux, 0]
                    u_ocy = st.origin_coord[uy, ux, 1]
                    u_phix = (w - 1 - u_ocx) if s_step == -1 else u_ocx
                    u_same = (u_phix == ux) & (u_ocy == uy)
                    r_f[uy[u_same], ux[u_same]] = True
                d_f = mf_u & ~r_f
                e_f = mu_b_aligned & ~mf_u

                # pin_policy resolution
                p_pin = np.zeros((h, w), dtype=bool)
                if j0.pin_policy.mode != "none" and _match_frame(j0.pin_policy.frames, fid, False):
                    ar = j0.pin_policy.anchor_region
                    if ar is not None:
                        ax, ay, aw, ah = (w - (ar[0] + ar[2]), ar[1], ar[2], ar[3]) if st.s_canvas == -1 else ar
                        r_anch = np.zeros((h, w), dtype=bool)
                        x0, x1 = max(0, ax), min(w, ax + aw)
                        y0, y1 = max(0, ay), min(h, ay + ah)
                        if x0 < x1 and y0 < y1:
                            r_anch[y0:y1, x0:x1] = True
                    else:
                        r_anch = None
                    if j0.pin_policy.mode == "whole_unit":
                        joint_ok = _contact_edges_count(mf_u, mf_p, j0.connectivity) >= j0.min_contact_edges
                        if joint_ok and (r_anch is None or bool((r_f & r_anch).any())):
                            p_pin = r_f.copy()
                    else:  # tip_contact
                        assert r_anch is not None
                        for comp in connected_components_mask(r_f, udef.connectivity):
                            if any(bool(r_anch[py, px]) for px, py in comp):
                                for px, py in comp:
                                    p_pin[py, px] = True

                r_star = r_f & ~p_pin
                r_star_cnt = int(r_star.sum())
                if r_star_cnt == 0:
                    continue
                if socket_moved and u not in active_sep_set:
                    pts_r = [(int(x), int(y)) for y, x in zip(*np.nonzero(r_star))]
                    if r_star_cnt == int(mf_u.sum()):
                        _warn_f("left-behind", f"frame ({fid}): {u!r} left behind when parent {p!r} moved.", pts_r)
                    else:
                        _warn_f("partial-left-behind", f"frame ({fid}): {u!r} left {r_star_cnt}px remnant behind.", pts_r)
                elif not socket_moved and bool(d_f.any()) and bool(e_f.any()):
                    # Structural Invariant 2: every component C <= R*_F must contact BOTH K~^eff_F(J) and D_F(u)
                    bad_pts: List[Tuple[int, int]] = []
                    for comp in connected_components_mask(r_star, udef.connectivity):
                        cmask = np.zeros((h, w), dtype=bool)
                        for px, py in comp:
                            cmask[py, px] = True
                        touches_k = _contact_edges_count(cmask, k_eff_f, j0.connectivity) >= 1
                        touches_d = _contact_edges_count(cmask, d_f, udef.connectivity) >= 1
                        if not (touches_k and touches_d):
                            bad_pts.extend(comp)
                    if bad_pts:
                        _warn_f(
                            "partial-left-behind",
                            f"frame ({fid}): {u!r} detached stationary remnant at {bad_pts[0]}.",
                            bad_pts,
                        )

        # VacatedLedger warnings on F >= 1
        e_ov_0 = active_overlap_behind_map(st, anat, fid, False)
        unrestored_pts: List[Tuple[int, int]] = []
        ambig_pts: List[Tuple[int, int]] = []
        for vp in sorted(st.vacated_coords):
            state_name, _e0 = classify_vacated_cell(vp, st, anat, e_ov_0, m0_masks)
            if state_name == "NEEDS_RESTORATION":
                unrestored_pts.append(vp)
            elif state_name == "STALE_OR_AMBIGUOUS":
                ambig_pts.append(vp)
        if unrestored_pts:
            _warn_f(
                "unrestored-vacated",
                f"frame ({fid}): {len(unrestored_pts)} vacated pixel(s) need restore/expose (e.g. {unrestored_pts[0]}).",
                unrestored_pts,
            )
        if ambig_pts:
            _warn_f(
                "restore-ambiguous",
                f"frame ({fid}): {len(ambig_pts)} stale/ambiguous vacated pixel(s) need expose or repaint (e.g. {ambig_pts[0]}).",
                ambig_pts,
            )

    return findings


# ---------------------------------------------------------------------------
# Frame-0 CLI Check, Preview & Failure Crops
# ---------------------------------------------------------------------------


def check_anatomy_f0(
    anatomy_path: str,
    workspace_root: Optional[Path | str] = None,
) -> dict:
    anat = load_anatomy(anatomy_path, workspace_root=workspace_root)
    st0 = init_m1_frame0(anat)
    findings: List[Dict[str, Any]] = []
    _eval_contacts_and_structure_for_frame(st0, anat, None, True, findings)
    warns = [f for f in findings if f["level"] == "warn"]
    return {
        "ok": len(warns) == 0,
        "size": [anat.width, anat.height],
        "parts": len(anat.parts),
        "joints": len(anat.joints),
        "findings": findings,
    }


def _distinct_colors(n: int) -> List[Tuple[int, int, int]]:
    base = [
        (66, 135, 245), (235, 87, 87), (39, 174, 96), (242, 201, 76),
        (155, 81, 224), (45, 156, 219), (242, 153, 74), (111, 207, 151),
        (187, 107, 217), (86, 204, 242), (255, 118, 117), (85, 239, 196),
        (253, 203, 110), (162, 155, 254), (253, 121, 168), (0, 206, 201),
    ]
    return [base[i % len(base)] for i in range(max(n, 1))]


def preview_anatomy(
    anatomy_path: str,
    out_dir: str,
    scale: int = 4,
    workspace_root: Optional[Path | str] = None,
) -> dict:
    anat = load_anatomy(anatomy_path, workspace_root=workspace_root)
    sc = max(1, int(scale))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    h, w = anat.height, anat.width
    colors = _distinct_colors(len(anat.part_names))
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    for idx, rgb in enumerate(colors[: len(anat.part_names)]):
        m = anat.parts_grid == idx
        arr[m, :3] = rgb
        arr[m, 3] = 255
    im = Image.fromarray(arr, "RGBA").resize((w * sc, h * sc), Image.Resampling.NEAREST)
    draw = ImageDraw.Draw(im)
    for j in anat.joints.values():
        if j.anchor_box is not None:
            ax, ay, aw, ah = j.anchor_box
            draw.rectangle([ax * sc, ay * sc, (ax + aw) * sc - 1, (ay + ah) * sc - 1], outline=(255, 255, 0, 255), width=1)
        if j.pin_policy.anchor_region is not None:
            ax, ay, aw, ah = j.pin_policy.anchor_region
            draw.rectangle([ax * sc, ay * sc, (ax + aw) * sc - 1, (ay + ah) * sc - 1], outline=(0, 255, 255, 255), width=1)
    for ov in anat.overlaps:
        ox, oy, ow, oh = ov.region
        draw.rectangle([ox * sc, oy * sc, (ox + ow) * sc - 1, (oy + oh) * sc - 1], outline=(255, 0, 255, 255), width=1)
    png_path = out / "anatomy_preview.png"
    im.save(png_path)
    meta = {
        "schema": "pixelsmith-anatomy-preview/1",
        "size": [w, h],
        "scale": sc,
        "parts": {name: list(colors[idx]) for idx, name in enumerate(anat.part_names)},
        "preview": str(png_path),
    }
    (out / "anatomy_preview.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def render_failure_crops(
    frames: Sequence[Any],
    findings: Sequence[Dict[str, Any]],
    out_dir: Path,
    scale: int = 6,
) -> List[Path]:
    """Emit 4x-8x annotated diagnostic crops for anatomy warnings into <out>/anatomy/<frame_id>_<code>.png."""
    sc = max(4, min(8, int(scale)))
    by_fid = {f.spec.id: f.grid for f in frames}
    written: List[Path] = []
    anat_dir = out_dir / "anatomy"
    seen_files: Set[Tuple[str, str]] = set()
    for f in findings:
        if f.get("level") != "warn" or "frame" not in f:
            continue
        fid = str(f["frame"])
        code = str(f["code"])
        if fid not in by_fid or (fid, code) in seen_files:
            continue
        # Only crop findings carrying anatomy frame coordinates or anatomy codes
        coords = f.get("coords")
        if not coords:
            continue
        seen_files.add((fid, code))
        anat_dir.mkdir(parents=True, exist_ok=True)
        g = by_fid[fid]
        xs = [int(p[0]) for p in coords]
        ys = [int(p[1]) for p in coords]
        x0 = max(0, min(xs) - 2)
        y0 = max(0, min(ys) - 2)
        x1 = min(g.width, max(xs) + 3)
        y1 = min(g.height, max(ys) + 3)
        full_img = g.to_image(1)
        crop = full_img.crop((x0, y0, x1, y1)).resize(((x1 - x0) * sc, (y1 - y0) * sc), Image.Resampling.NEAREST)
        draw = ImageDraw.Draw(crop)
        for px, py in coords[:64]:
            rx, ry = (int(px) - x0) * sc, (int(py) - y0) * sc
            draw.rectangle([rx, ry, rx + sc - 1, ry + sc - 1], outline=(255, 40, 40, 255), width=1)
        out_p = anat_dir / f"{fid}_{code}.png"
        crop.save(out_p)
        written.append(out_p)
    keep_names = {p.name for p in written}
    if anat_dir.exists() and anat_dir.is_dir():
        for existing in sorted(anat_dir.glob("*.png")):
            if existing.name not in keep_names:
                try:
                    existing.unlink()
                except OSError:
                    pass
        try:
            if not any(anat_dir.iterdir()):
                anat_dir.rmdir()
        except OSError:
            pass
    return written
