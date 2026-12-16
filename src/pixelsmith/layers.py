"""Level 2 Render Layers, Segments, Underpainting & Multi-Layer Validators (M2)."""
from __future__ import annotations

import copy
import json
import math
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .anatomy import (
    DEFAULT_AREA_TOLERANCE,
    DEFAULT_HOLE_FWD_COV,
    DEFAULT_HOLE_MAX_CENTROID_SHIFT,
    DEFAULT_HOLE_MERGE_ABSORB,
    DEFAULT_HOLE_RECIP_COV,
    DEFAULT_HOLE_RESIZE_ABS_PAD,
    DEFAULT_HOLE_RESIZE_MAX,
    DEFAULT_HOLE_RESIZE_MIN,
    DEFAULT_HOLE_THIN_SHIFT_OVERLAP,
    DEFAULT_MIN_SOCKET_RETAIN,
    PART_NONE,
    PART_UNKNOWN,
    PROV_BASE_STATIONARY,
    PROV_DISPLACED,
    PROV_EMPTY,
    PROV_NEWLY_PAINTED,
    Affine2D,
    AnatomyError,
    AnatomySpec,
    PatchError,
    SpecError,
    _check_rect_box,
    _DEFORM_FRAME_ROLES,
    _bp_part_has_transform,
    _d_cell,
    _dilate_mask,
    _distinct_colors,
    _extract_enclosed_holes,
    _is_deform_role_area_drift_exempt,
    _match_frame,
    _match_holes_exact,
    _r_eff_coords,
    check_closed_keys,
    check_no_approval_keys,
    connected_components_mask,
    establish_trusted_workspace_root,
    init_m1_frame0,
    is_int_strict,
    load_anatomy,
    resolve_contained_file,
    verify_entry_contained,
)
from .grid import TRANSPARENT, Grid, load_grid
from .palette import CHARSET, MAX_COLORS

# Sentinel IDs in SegmentGrid
SEG_NONE = -1
SEG_UNKNOWN = -2

SEGMENTS_HEADER = "pixelsmith-segments v1"
MASK_HEADER = "pixelsmith-mask v1"


class LayerError(SpecError):
    """Multi-layer configuration, segment mapping, or underpainting contract error."""


_LAYERS_TOP_REQ = {"schema", "anatomy", "flip_x_policy", "segments_grid", "layers", "segments"}
_LAYERS_TOP_OPT = {"underpaint_contracts"}
_LAYER_OBJ_REQ = {"id", "name", "z", "visible", "opacity"}
_SEG_OBJ_REQ = {"part", "layer", "mirror_segment"}
_SEG_OBJ_OPT = {"flip_reserve", "ephemeral_vfx"}
_CONTRACT_REQ = {"layer", "segment", "underpaint_grid", "allowed_occluders", "expected_coverage_mask"}
_CONTRACT_OPT = {"underpaint_segments", "candidate_regions"}


# ---------------------------------------------------------------------------
# Verbatim .segments and .mask Text Grid Parsers / Writers
# ---------------------------------------------------------------------------


def parse_segments_grid(text: str, segment_names: Optional[Sequence[str]] = None) -> Tuple[np.ndarray, List[str]]:
    """Parse pixelsmith-segments v1 verbatim after '---' (single trailing EOF newline stripped)."""
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm.endswith("\n"):
        norm = norm[:-1]
    lines = norm.split("\n")
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or lines[i].strip() != SEGMENTS_HEADER:
        raise LayerError(f"invalid-segments-header: first line must be {SEGMENTS_HEADER!r}", code="invalid-spec-field")
    i += 1
    size: Optional[Tuple[int, int]] = None
    in_segs = False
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
                raise LayerError(f"bad size line {s!r} in .segments", code="invalid-spec-field") from exc
        elif s == "segments":
            in_segs = True
        elif in_segs:
            toks = s.split()
            if len(toks) != 2:
                raise LayerError(f"bad .segments legend entry {s!r}", code="invalid-spec-field")
            ch, sid = toks
            if ch in (".", "?"):
                continue
            if ch not in CHARSET:
                raise LayerError(f"invalid .segments legend key {ch!r}", code="invalid-spec-field")
            if ch in char_to_name:
                raise LayerError(f"duplicate .segments legend key {ch!r}", code="invalid-spec-field")
            char_to_name[ch] = sid
            if len(char_to_name) > MAX_COLORS:
                raise LayerError("legend-capacity-exceeded: >62 segments in .segments legend", code="legend-capacity-exceeded")
            if sid not in legend_names:
                legend_names.append(sid)

    if sep is None:
        raise LayerError("missing '---' separator in .segments file", code="invalid-spec-field")
    rows = lines[sep + 1 :]
    if not rows:
        raise LayerError("empty body in .segments file", code="invalid-spec-field")
    w = len(rows[0])
    h = len(rows)
    if size is not None and size != (w, h):
        raise LayerError(f"grid-dimension-mismatch: .segments header {size[0]}x{size[1]} vs {w}x{h}", code="grid-dimension-mismatch")

    ordered_names = list(segment_names) if segment_names is not None else legend_names
    name_to_idx = {name: idx for idx, name in enumerate(ordered_names)}
    if segment_names is not None:
        for sid in char_to_name.values():
            if sid not in name_to_idx:
                raise LayerError(
                    f"unknown-segment-in-segments-grid: {sid!r} not in layers.segments",
                    code="unknown-segment-in-segments-grid",
                )

    char_to_idx = {".": SEG_NONE, "?": SEG_UNKNOWN}
    for ch, sid in char_to_name.items():
        char_to_idx[ch] = name_to_idx[sid]

    arr = np.empty((h, w), dtype=np.int16)
    for y, row in enumerate(rows):
        if len(row) != w:
            raise LayerError(f".segments row {y} has length {len(row)}, expected {w}", code="grid-dimension-mismatch")
        for x, ch in enumerate(row):
            if ch not in char_to_idx:
                raise LayerError(
                    f"unknown-segment-in-segments-grid: row {y} col {x} char {ch!r} is not in legend",
                    code="unknown-segment-in-segments-grid",
                )
            arr[y, x] = char_to_idx[ch]
    return arr, ordered_names


def load_segments_grid(path: str, segment_names: Optional[Sequence[str]] = None) -> Tuple[np.ndarray, List[str]]:
    p = Path(path)
    if not p.exists():
        raise LayerError(f"missing-referenced-file: {path}", code="missing-referenced-file")
    return parse_segments_grid(p.read_text(encoding="utf-8"), segment_names=segment_names)


def format_segments_grid(data: np.ndarray, segment_names: Sequence[str]) -> str:
    h, w = data.shape
    used = sorted({int(v) for v in np.unique(data) if v >= 0})
    if len(used) > MAX_COLORS:
        raise LayerError("legend-capacity-exceeded: >62 segments", code="legend-capacity-exceeded")
    idx_to_char: Dict[int, str] = {}
    lines = [SEGMENTS_HEADER, f"size {w}x{h}", "segments", ". none", "? unknown"]
    for slot, sidx in enumerate(used):
        ch = CHARSET[slot]
        idx_to_char[sidx] = ch
        lines.append(f"{ch} {segment_names[sidx]}")
    lines.append("---")
    for row in data.tolist():
        chars: List[str] = []
        for v in row:
            if v == SEG_NONE:
                chars.append(".")
            elif v == SEG_UNKNOWN:
                chars.append("?")
            else:
                chars.append(idx_to_char[int(v)])
        lines.append("".join(chars))
    return "\n".join(lines) + "\n"


def save_segments_grid(path: str, data: np.ndarray, segment_names: Sequence[str]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(format_segments_grid(data, segment_names).encode("utf-8"))


def parse_mask_grid(text: str) -> np.ndarray:
    """Parse pixelsmith-mask v1 strictly ('1' and '.' only after '---'; '#' forbidden in body)."""
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm.endswith("\n"):
        norm = norm[:-1]
    lines = norm.split("\n")
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or lines[i].strip() != MASK_HEADER:
        raise LayerError(f"invalid-mask-header: first line must be {MASK_HEADER!r}", code="invalid-spec-field")
    i += 1
    size: Optional[Tuple[int, int]] = None
    sep: Optional[int] = None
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
                raise LayerError(f"bad size line {s!r} in .mask", code="invalid-spec-field") from exc
        else:
            raise LayerError(f"unexpected header line {s!r} in .mask", code="invalid-spec-field")
    if sep is None:
        raise LayerError("missing '---' separator in .mask file", code="invalid-spec-field")
    rows = lines[sep + 1 :]
    if not rows:
        raise LayerError("empty body in .mask file", code="invalid-spec-field")
    w = len(rows[0])
    h = len(rows)
    if size is not None and size != (w, h):
        raise LayerError(f"grid-dimension-mismatch: .mask header {size[0]}x{size[1]} vs {w}x{h}", code="grid-dimension-mismatch")
    mask = np.zeros((h, w), dtype=bool)
    for y, row in enumerate(rows):
        if len(row) != w:
            raise LayerError(f".mask row {y} has length {len(row)}, expected {w}", code="grid-dimension-mismatch")
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            if ch == "1":
                mask[y, x] = True
            else:
                raise LayerError(
                    f"invalid-mask-character: .mask row {y} col {x} char {ch!r}; only '1' and '.' allowed",
                    code="invalid-mask-character",
                )
    return mask


def load_mask_grid(path: str) -> np.ndarray:
    p = Path(path)
    if not p.exists():
        raise LayerError(f"missing-referenced-file: {path}", code="missing-referenced-file")
    return parse_mask_grid(p.read_text(encoding="utf-8"))


def format_mask_grid(mask: np.ndarray, comment: Optional[str] = None) -> str:
    h, w = mask.shape
    lines = [MASK_HEADER, f"size {w}x{h}"]
    if comment:
        for ln in comment.splitlines():
            lines.append(f"# {ln}")
    lines.append("---")
    for row in mask.tolist():
        lines.append("".join("1" if v else "." for v in row))
    return "\n".join(lines) + "\n"


def save_mask_grid(path: str, mask: np.ndarray, comment: Optional[str] = None) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(format_mask_grid(mask, comment=comment).encode("utf-8"))


# ---------------------------------------------------------------------------
# Dataclasses & Layers Loader (M2 Closed Schema + Frame-0 Contracts)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LayerDef:
    id: str
    index: int
    name: str
    z: int
    visible: bool
    opacity: int


@dataclass(frozen=True)
class SegmentDef:
    id: str
    index: int
    part: str
    part_idx: int
    layer: str
    mirror_segment: Optional[str]
    flip_reserve: bool
    ephemeral_vfx: bool = False


@dataclass(frozen=True)
class UnderpaintContract:
    layer: str
    segment: str
    segment_idx: int
    underpaint_grid_path: Path
    underpaint_segments_path: Optional[Path]
    allowed_occluders: Tuple[str, ...]
    candidate_regions: Optional[Tuple[Tuple[int, int, int, int], ...]]
    expected_coverage_mask_path: Path
    expected_mask: np.ndarray  # (H, W) bool


@dataclass
class LayersSpec:
    path: Path
    workspace_root: Path
    anatomy_spec: AnatomySpec
    flip_x_policy: str
    segments_grid_path: Optional[Path]
    layers: Tuple[LayerDef, ...]  # ascending by z
    layers_desc: Tuple[LayerDef, ...]  # descending by z
    vis_layers_desc: Tuple[LayerDef, ...]  # visible only, descending by z
    layers_by_id: Dict[str, LayerDef]
    segments: Dict[str, SegmentDef]
    segment_names: Tuple[str, ...]
    segment_to_idx: Dict[str, int]
    seg_by_part_layer: Dict[Tuple[str, str], SegmentDef]
    contracts: Tuple[UnderpaintContract, ...]
    f0_layer_colors: Dict[str, np.ndarray]  # layer_id -> (H, W) int16
    f0_layer_parts: Dict[str, np.ndarray]  # layer_id -> (H, W) int16
    f0_layer_segments: Dict[str, np.ndarray]  # layer_id -> (H, W) int16
    m0_all: Dict[str, np.ndarray]  # canon part -> (H, W) bool across L_all
    m0_vis_union: Dict[str, np.ndarray]  # canon part -> (H, W) bool across L_vis
    f0_seam_pairs: Tuple[Tuple[str, str, str], ...]  # (part_name, seg_a, seg_b) both occupied at f0

    @property
    def width(self) -> int:
        return self.anatomy_spec.width

    @property
    def height(self) -> int:
        return self.anatomy_spec.height

    @property
    def layer_ids(self) -> Tuple[str, ...]:
        return tuple(ld.id for ld in self.layers)

    def mirror_seg_name(self, seg_id: str) -> str:
        ms = self.segments[seg_id].mirror_segment
        return ms if ms is not None else seg_id

    def mirror_seg_idx(self, seg_idx: int) -> int:
        if seg_idx < 0:
            return seg_idx
        sid = self.segment_names[seg_idx]
        return self.segment_to_idx[self.mirror_seg_name(sid)]


def load_layers(
    path: str,
    workspace_root: Optional[Path | str] = None,
    valid_frame_ids: Optional[Set[str]] = None,
    bound_root: Optional[Path] = None,
    anatomy_spec: Optional[AnatomySpec] = None,
) -> LayersSpec:
    p = Path(path)
    w_root = establish_trusted_workspace_root(p, workspace_root=workspace_root, err_cls=LayerError)
    res_path, res_dir = verify_entry_contained(p, w_root, err_cls=LayerError)
    b_root = bound_root if bound_root is not None else res_dir
    if not res_path.is_relative_to(b_root):
        raise LayerError(f"path-escapes-trusted-root: {res_path} escapes bound root", code="path-escapes-trusted-root")

    try:
        raw = json.loads(res_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LayerError(f"invalid JSON in {res_path}: {exc}", code="invalid-spec-field") from exc

    check_no_approval_keys(raw, err_cls=LayerError)
    check_closed_keys(raw, _LAYERS_TOP_REQ, _LAYERS_TOP_OPT, "layers.json", err_cls=LayerError)
    if raw["schema"] != "pixelsmith-layers/1":
        raise LayerError("invalid-spec-field: layers schema must be 'pixelsmith-layers/1'", code="invalid-spec-field")

    flip_x_policy = raw["flip_x_policy"]
    if flip_x_policy not in ("forbidden", "in_place_same_layer"):
        raise LayerError(f"invalid-flip-x-policy: {flip_x_policy!r}", code="invalid-flip-x-policy")

    anat_p = resolve_contained_file(res_dir, raw["anatomy"], res_dir, w_root, max_leading_up=0, err_cls=LayerError)
    if anatomy_spec is not None and anatomy_spec.path.resolve(strict=True) == anat_p:
        anat = anatomy_spec
    else:
        try:
            anat = load_anatomy(str(anat_p), workspace_root=w_root, valid_frame_ids=valid_frame_ids, bound_root=b_root)
        except AnatomyError as exc:
            raise LayerError(str(exc), code=exc.code) from exc

    init_m1_frame0(anat)  # validates (master >= 0) == (parts >= 0) and zero UNKNOWN
    w, h = anat.width, anat.height

    # Layers list
    raw_layers = raw["layers"]
    if not isinstance(raw_layers, list) or not raw_layers:
        raise LayerError("invalid-spec-field: layers must be a non-empty list", code="invalid-spec-field")
    parsed_layers: List[LayerDef] = []
    seen_layer_ids: Set[str] = set()
    seen_zs: Set[int] = set()
    for idx_l, lobj in enumerate(raw_layers):
        check_closed_keys(lobj, _LAYER_OBJ_REQ, set(), f"layers[{idx_l}]", err_cls=LayerError)
        lid = lobj["id"]
        lname = lobj["name"]
        lz = lobj["z"]
        lvis = lobj["visible"]
        lopa = lobj["opacity"]
        if not isinstance(lid, str) or not lid or not isinstance(lname, str):
            raise LayerError(f"invalid-field-type: layers[{idx_l}] id/name must be string", code="invalid-field-type")
        if lid in seen_layer_ids:
            raise LayerError(f"duplicate-rule-id: duplicate layer id {lid!r}", code="duplicate-rule-id")
        if not is_int_strict(lz):
            raise LayerError(f"invalid-field-type: layers[{idx_l}].z must be integer", code="invalid-field-type")
        if int(lz) in seen_zs:
            raise LayerError(f"duplicate-layer-z: z={lz} used multiple times", code="duplicate-layer-z")
        if not isinstance(lvis, bool):
            raise LayerError(f"invalid-field-type: layers[{idx_l}].visible must be bool", code="invalid-field-type")
        if not is_int_strict(lopa):
            raise LayerError(f"invalid-field-type: layers[{idx_l}].opacity must be int", code="invalid-field-type")
        if int(lopa) != 255:
            raise LayerError(f"unsupported-layer-opacity: opacity={lopa} (must be 255)", code="unsupported-layer-opacity")
        seen_layer_ids.add(lid)
        seen_zs.add(int(lz))
        parsed_layers.append(LayerDef(id=lid, index=idx_l, name=lname, z=int(lz), visible=bool(lvis), opacity=int(lopa)))

    layers_asc = tuple(sorted(parsed_layers, key=lambda l: l.z))
    layers_asc = tuple(
        LayerDef(id=l.id, index=i, name=l.name, z=l.z, visible=l.visible, opacity=l.opacity)
        for i, l in enumerate(layers_asc)
    )
    layers_desc = tuple(reversed(layers_asc))
    vis_layers_desc = tuple(l for l in layers_desc if l.visible)
    layers_by_id = {l.id: l for l in layers_asc}

    # Segments map
    raw_segs = raw["segments"]
    if not isinstance(raw_segs, dict) or not raw_segs:
        raise LayerError("invalid-spec-field: segments must be a non-empty map", code="invalid-spec-field")
    if len(raw_segs) > MAX_COLORS:
        raise LayerError("legend-capacity-exceeded: >62 segments", code="legend-capacity-exceeded")

    segment_names = tuple(raw_segs.keys())
    segment_to_idx = {sid: idx for idx, sid in enumerate(segment_names)}
    segments: Dict[str, SegmentDef] = {}
    seg_by_part_layer: Dict[Tuple[str, str], SegmentDef] = {}
    segs_by_part: Dict[str, List[SegmentDef]] = {pid: [] for pid in anat.part_names}

    for idx_s, (sid, sobj) in enumerate(raw_segs.items()):
        if isinstance(sobj, dict) and isinstance(sobj.get("layer"), list):
            raise LayerError(f"segment-multi-layer: segment {sid!r} cannot span multiple layers", code="segment-multi-layer")
        check_closed_keys(sobj, _SEG_OBJ_REQ, _SEG_OBJ_OPT, f"segments.{sid}", err_cls=LayerError)
        spart = sobj["part"]
        slayer = sobj["layer"]
        smirror = sobj["mirror_segment"]
        sreserve = sobj.get("flip_reserve", False)
        seph = sobj.get("ephemeral_vfx", False)
        if not isinstance(spart, str) or not isinstance(slayer, str):
            raise LayerError(f"invalid-field-type: segments.{sid} part/layer", code="invalid-field-type")
        if spart not in anat.part_to_idx:
            raise LayerError(f"unknown-reference-id: segments.{sid}.part={spart!r}", code="unknown-reference-id")
        if slayer not in layers_by_id:
            raise LayerError(f"unknown-reference-id: segments.{sid}.layer={slayer!r}", code="unknown-reference-id")
        if smirror is not None and not isinstance(smirror, str):
            raise LayerError(f"invalid-field-type: segments.{sid}.mirror_segment", code="invalid-field-type")
        if not isinstance(sreserve, bool):
            raise LayerError(f"invalid-field-type: segments.{sid}.flip_reserve", code="invalid-field-type")
        if not isinstance(seph, bool):
            raise LayerError(f"invalid-field-type: segments.{sid}.ephemeral_vfx", code="invalid-field-type")
        if (spart, slayer) in seg_by_part_layer:
            raise LayerError(
                f"duplicate-part-segment-on-layer: part {spart!r} already has segment on layer {slayer!r}",
                code="duplicate-part-segment-on-layer",
            )
        sdef = SegmentDef(
            id=sid,
            index=idx_s,
            part=spart,
            part_idx=anat.part_to_idx[spart],
            layer=slayer,
            mirror_segment=smirror,
            flip_reserve=bool(sreserve),
            ephemeral_vfx=bool(seph),
        )
        segments[sid] = sdef
        seg_by_part_layer[(spart, slayer)] = sdef
        segs_by_part[spart].append(sdef)

    for pid in anat.part_names:
        if not segs_by_part[pid]:
            raise LayerError(f"unmapped-part-in-layers: anatomy part {pid!r} has no segment", code="unmapped-part-in-layers")

    has_split_part = any(len(slist) > 1 for slist in segs_by_part.values())
    raw_seg_grid_rel = raw["segments_grid"]
    if raw_seg_grid_rel is None and has_split_part:
        raise LayerError(
            "missing-segments-grid-for-split-part: split part with K(u) > 1 requires non-null segments_grid",
            code="missing-segments-grid-for-split-part",
        )

    # Mirror & reserve static validation
    for sid, sdef in segments.items():
        ms = sdef.mirror_segment
        part_mirror = anat.parts[sdef.part].mirror_of
        if ms is not None:
            if ms not in segments:
                raise LayerError(f"unknown-reference-id: segments.{sid}.mirror_segment={ms!r}", code="unknown-reference-id")
            if part_mirror is None:
                raise LayerError(
                    f"invalid-mirror-segment-for-unmirrored-part: {sid!r} sets mirror_segment={ms!r} on mirror_of=null part {sdef.part!r}",
                    code="invalid-mirror-segment-for-unmirrored-part",
                )
            mdef = segments[ms]
            if mdef.layer != sdef.layer:
                raise LayerError(
                    f"cross-layer-mirror-segment-forbidden: {sid!r} ({sdef.layer}) -> {ms!r} ({mdef.layer})",
                    code="cross-layer-mirror-segment-forbidden",
                )
            if mdef.mirror_segment != sid or mdef.part != part_mirror:
                raise LayerError(
                    f"cross-layer-mirror-segment-forbidden: asymmetric mirror_segment between {sid!r} and {ms!r}",
                    code="cross-layer-mirror-segment-forbidden",
                )
            if mdef.ephemeral_vfx != sdef.ephemeral_vfx:
                raise LayerError(
                    f"asymmetric-mirror-contract: mirror_segment pair {sid!r} and {ms!r} differ on ephemeral_vfx",
                    code="asymmetric-mirror-contract",
                )
        elif flip_x_policy == "in_place_same_layer" and part_mirror is not None:
            raise LayerError(
                f"missing-same-layer-mirror-segment: {sid!r} (part {sdef.part!r} mirrors {part_mirror!r}) lacks mirror_segment",
                code="missing-same-layer-mirror-segment",
            )

        if sdef.flip_reserve:
            if flip_x_policy != "in_place_same_layer" or ms is None:
                raise LayerError(f"invalid-flip-reserve: {sid!r} requires flip_x_policy=in_place_same_layer and mirror_segment", code="invalid-flip-reserve")
            mdef = segments[ms]
            if mdef.layer != sdef.layer or mdef.mirror_segment != sid or mdef.flip_reserve:
                raise LayerError(f"invalid-flip-reserve: {sid!r} counterpart {ms!r} invalid", code="invalid-flip-reserve")

    # Frame-0 visible segment assignment
    seg_grid_path: Optional[Path] = None
    if raw_seg_grid_rel is not None:
        seg_grid_path = resolve_contained_file(res_dir, raw_seg_grid_rel, res_dir, w_root, max_leading_up=0, err_cls=LayerError)
        master_seg_grid, _ = load_segments_grid(str(seg_grid_path), segment_names=segment_names)
        if master_seg_grid.shape != (h, w):
            raise LayerError(
                f"grid-dimension-mismatch: segments_grid is {master_seg_grid.shape[1]}x{master_seg_grid.shape[0]} vs {w}x{h}",
                code="grid-dimension-mismatch",
            )
        if (master_seg_grid == SEG_UNKNOWN).any() or not bool(((master_seg_grid >= 0) == (anat.parts_grid >= 0)).all()):
            raise LayerError("segment-part-mismatch: opaque pixels in master.parts and .segments disagree or contain UNKNOWN", code="segment-part-mismatch")
        seg_to_part_idx = np.array([segments[sid].part_idx for sid in segment_names], dtype=np.int16)
        op_y, op_x = np.nonzero(master_seg_grid >= 0)
        if len(op_y) and not bool((seg_to_part_idx[master_seg_grid[op_y, op_x]] == anat.parts_grid[op_y, op_x]).all()):
            raise LayerError("segment-part-mismatch: pi(master.segments) != master.parts", code="segment-part-mismatch")
        for sidx in np.unique(master_seg_grid).tolist():
            if sidx >= 0 and not layers_by_id[segments[segment_names[sidx]].layer].visible:
                raise LayerError("composite-mismatch-f0: Frame-0 segment sits on invisible layer", code="composite-mismatch-f0")
    else:
        part_idx_to_only_seg = np.array([segs_by_part[pid][0].index for pid in anat.part_names], dtype=np.int16)
        master_seg_grid = np.where(anat.parts_grid >= 0, part_idx_to_only_seg[np.maximum(0, anat.parts_grid)], SEG_NONE).astype(np.int16)
        for sidx in np.unique(master_seg_grid).tolist():
            if sidx >= 0 and not layers_by_id[segments[segment_names[sidx]].layer].visible:
                raise LayerError("composite-mismatch-f0: Frame-0 segment sits on invisible layer", code="composite-mismatch-f0")

    # Frame-0 counts & 4-part flip_reserve validation
    f0_seg_counts = {sid: int((master_seg_grid == sdef.index).sum()) for sid, sdef in segments.items()}
    for sid, sdef in segments.items():
        if sdef.flip_reserve:
            assert sdef.mirror_segment is not None
            if f0_seg_counts[sid] != 0 or f0_seg_counts[sdef.mirror_segment] < 1:
                raise LayerError(
                    f"invalid-flip-reserve: {sid!r} count={f0_seg_counts[sid]} (expected 0) or mirror {sdef.mirror_segment!r} count={f0_seg_counts[sdef.mirror_segment]} (expected >=1)",
                    code="invalid-flip-reserve",
                )
        elif flip_x_policy == "in_place_same_layer" and anat.parts[sdef.part].mirror_of is not None:
            ms = sdef.mirror_segment
            assert ms is not None
            if f0_seg_counts[sid] == 0 and f0_seg_counts[ms] >= 1:
                raise LayerError(
                    f"invalid-flip-reserve: empty mirrored segment {sid!r} with occupied mirror {ms!r} must declare flip_reserve=true",
                    code="invalid-flip-reserve",
                )

    # Populate per-layer Frame-0 visible pixels
    layer_colors: Dict[str, np.ndarray] = {l.id: np.full((h, w), TRANSPARENT, dtype=np.int16) for l in layers_asc}
    layer_parts: Dict[str, np.ndarray] = {l.id: np.full((h, w), PART_NONE, dtype=np.int16) for l in layers_asc}
    layer_segs: Dict[str, np.ndarray] = {l.id: np.full((h, w), SEG_NONE, dtype=np.int16) for l in layers_asc}

    for sid, sdef in segments.items():
        m_s = master_seg_grid == sdef.index
        if m_s.any():
            lid = sdef.layer
            layer_colors[lid][m_s] = anat.master_grid.data[m_s].astype(np.int16)
            layer_parts[lid][m_s] = np.int16(sdef.part_idx)
            layer_segs[lid][m_s] = np.int16(sdef.index)

    # Underpaint contracts
    raw_contracts = raw.get("underpaint_contracts", [])
    if not isinstance(raw_contracts, list):
        raise LayerError("invalid-field-type: underpaint_contracts must be a list", code="invalid-field-type")

    contracts: List[UnderpaintContract] = []
    seen_contract_keys: Set[Tuple[str, str]] = set()
    contracts_by_layer: Dict[str, List[UnderpaintContract]] = {}

    for idx_c, cobj in enumerate(raw_contracts):
        if isinstance(cobj, dict) and "required_coverage" in cobj:
            raise LayerError(
                "rect-coverage-not-ground-truth: underpaint_contracts must use expected_coverage_mask (.mask), never required_coverage",
                code="rect-coverage-not-ground-truth",
            )
        if isinstance(cobj, dict) and cobj.get("expected_coverage_mask") is None:
            raise LayerError(
                f"missing-expected-coverage-mask: underpaint_contracts[{idx_c}] missing expected_coverage_mask",
                code="missing-expected-coverage-mask",
            )
        check_closed_keys(cobj, _CONTRACT_REQ, _CONTRACT_OPT, f"underpaint_contracts[{idx_c}]", err_cls=LayerError)
        c_layer = cobj["layer"]
        c_seg = cobj["segment"]
        if not isinstance(c_layer, str) or not isinstance(c_seg, str):
            raise LayerError(f"invalid-field-type: underpaint_contracts[{idx_c}] layer/segment", code="invalid-field-type")
        if c_layer not in layers_by_id:
            raise LayerError(f"unknown-reference-id: contract layer {c_layer!r}", code="unknown-reference-id")
        if c_seg not in segments:
            raise LayerError(f"unknown-reference-id: contract segment {c_seg!r}", code="unknown-reference-id")
        if (c_layer, c_seg) in seen_contract_keys:
            raise LayerError(f"duplicate-rule-id: duplicate contract for ({c_layer!r}, {c_seg!r})", code="duplicate-rule-id")
        seen_contract_keys.add((c_layer, c_seg))

        if segments[c_seg].layer != c_layer:
            raise LayerError(
                f"underpaint-contract-layer-mismatch: segment {c_seg!r} is on {segments[c_seg].layer!r}, not {c_layer!r}",
                code="underpaint-contract-layer-mismatch",
            )

        occ_list = cobj["allowed_occluders"]
        if not isinstance(occ_list, list) or not occ_list or not all(isinstance(x, str) for x in occ_list):
            raise LayerError("invalid-underpaint-occluder: allowed_occluders must be non-empty list of segment IDs", code="invalid-underpaint-occluder")
        target_z = layers_by_id[c_layer].z
        for occ_sid in occ_list:
            if occ_sid not in segments:
                raise LayerError(f"unknown-reference-id: allowed_occluder {occ_sid!r}", code="unknown-reference-id")
            occ_l = layers_by_id[segments[occ_sid].layer]
            if not occ_l.visible:
                raise LayerError(
                    f"invisible-underpaint-occluder: {occ_sid!r} is on invisible layer {occ_l.id!r}",
                    code="invisible-underpaint-occluder",
                )
            if occ_l.z <= target_z:
                raise LayerError(
                    f"invalid-underpaint-occluder: {occ_sid!r} (z={occ_l.z}) must have z > {c_layer!r} (z={target_z})",
                    code="invalid-underpaint-occluder",
                )

        cand_raw = cobj.get("candidate_regions")
        cand_boxes: Optional[Tuple[Tuple[int, int, int, int], ...]] = None
        if cand_raw is not None:
            if not isinstance(cand_raw, list) or not cand_raw:
                raise LayerError("invalid-field-type: candidate_regions must be null or non-empty list", code="invalid-field-type")
            try:
                cand_boxes = tuple(_check_rect_box(b, w, h, f"underpaint_contracts[{idx_c}].candidate_regions") for b in cand_raw)
            except AnatomyError as exc:
                raise LayerError(str(exc), code=exc.code) from exc

        up_grid_p = resolve_contained_file(res_dir, cobj["underpaint_grid"], res_dir, w_root, max_leading_up=0, err_cls=LayerError)
        up_seg_raw = cobj.get("underpaint_segments")
        up_seg_p = (
            resolve_contained_file(res_dir, up_seg_raw, res_dir, w_root, max_leading_up=0, err_cls=LayerError)
            if up_seg_raw is not None
            else None
        )
        mask_p = resolve_contained_file(res_dir, cobj["expected_coverage_mask"], res_dir, w_root, max_leading_up=0, err_cls=LayerError)
        e_cov = load_mask_grid(str(mask_p))
        if e_cov.shape != (h, w):
            raise LayerError(f"grid-dimension-mismatch: expected_coverage_mask {e_cov.shape[::-1]} != {w}x{h}", code="grid-dimension-mismatch")
        if not e_cov.any():
            raise LayerError(f"empty-expected-coverage-mask: {cobj['expected_coverage_mask']}", code="empty-expected-coverage-mask")

        # Validate E_cov <= allowed_occluders (and candidate_regions if specified)
        m_occ = np.zeros((h, w), dtype=bool)
        for occ_sid in occ_list:
            m_occ |= master_seg_grid == segment_to_idx[occ_sid]
        if cand_boxes is not None:
            m_cand = np.zeros((h, w), dtype=bool)
            for rx, ry, rw, rh in cand_boxes:
                m_cand[ry : ry + rh, rx : rx + rw] = True
            m_allowed = m_occ & m_cand
        else:
            m_allowed = m_occ
        if (e_cov & ~m_allowed).any():
            raise LayerError(
                f"expected-coverage-outside-occluder: contract ({c_layer}, {c_seg}) has expected coverage outside allowed_occluders/candidate_regions",
                code="expected-coverage-outside-occluder",
            )

        uc = UnderpaintContract(
            layer=c_layer,
            segment=c_seg,
            segment_idx=segment_to_idx[c_seg],
            underpaint_grid_path=up_grid_p,
            underpaint_segments_path=up_seg_p,
            allowed_occluders=tuple(occ_list),
            candidate_regions=cand_boxes,
            expected_coverage_mask_path=mask_p,
            expected_mask=e_cov,
        )
        contracts.append(uc)
        contracts_by_layer.setdefault(c_layer, []).append(uc)

    # Layer-level contract checks & underpaint merge
    for lid, clist in contracts_by_layer.items():
        if len(clist) >= 2:
            for uc in clist:
                if uc.underpaint_segments_path is None:
                    raise LayerError(
                        f"missing-underpaint-segments-for-multi-contract: layer {lid!r} has {len(clist)} contracts without underpaint_segments",
                        code="missing-underpaint-segments-for-multi-contract",
                    )
        # Pairwise disjoint E_cov
        union_ecov = np.zeros((h, w), dtype=bool)
        for uc in clist:
            if (union_ecov & uc.expected_mask).any():
                raise LayerError(
                    f"overlapping-expected-coverage-masks: layer {lid!r} has overlapping expected coverage masks",
                    code="overlapping-expected-coverage-masks",
                )
            union_ecov |= uc.expected_mask

        # Group by (up_grid_path, up_seg_path)
        contract_seg_idxs = {uc.segment_idx for uc in clist}
        f0_visible_mask = layer_colors[lid] >= 0
        loaded_up_grids: Dict[Path, Grid] = {}
        loaded_up_segs: Dict[Path, np.ndarray] = {}
        for uc in clist:
            if uc.underpaint_grid_path not in loaded_up_grids:
                ug = load_grid(str(uc.underpaint_grid_path))
                if (ug.width, ug.height) != (w, h):
                    raise LayerError(f"grid-dimension-mismatch: {uc.underpaint_grid_path}", code="grid-dimension-mismatch")
                if ug.palette != anat.master_grid.palette:
                    raise LayerError(f"invalid-spec-field: underpaint grid {uc.underpaint_grid_path} palette differs from master", code="invalid-spec-field")
                loaded_up_grids[uc.underpaint_grid_path] = ug
            ug = loaded_up_grids[uc.underpaint_grid_path]
            ug_op = ug.data >= 0
            if (ug_op & f0_visible_mask).any():
                raise LayerError(
                    f"underpaint-overwrites-visible: underpaint on layer {lid!r} overlaps already visible Frame-0 pixels",
                    code="underpaint-overwrites-visible",
                )
            if uc.underpaint_segments_path is not None:
                if uc.underpaint_segments_path not in loaded_up_segs:
                    us_arr, _ = load_segments_grid(str(uc.underpaint_segments_path), segment_names=segment_names)
                    if us_arr.shape != (h, w):
                        raise LayerError(f"grid-dimension-mismatch: {uc.underpaint_segments_path}", code="grid-dimension-mismatch")
                    if (us_arr == SEG_UNKNOWN).any() or not bool(((us_arr >= 0) == ug_op).all()):
                        raise LayerError(
                            f"segment-part-mismatch: {uc.underpaint_segments_path} disagrees with {uc.underpaint_grid_path}",
                            code="segment-part-mismatch",
                        )
                    for sidx in np.unique(us_arr).tolist():
                        if sidx >= 0:
                            s_obj = segments[segment_names[sidx]]
                            if s_obj.layer != lid:
                                raise LayerError(
                                    f"segment-multi-layer: underpaint segment {s_obj.id!r} belongs to layer {s_obj.layer!r}, not {lid!r}",
                                    code="segment-multi-layer",
                                )
                            if sidx not in contract_seg_idxs:
                                raise LayerError(
                                    f"underpaint-exceeds-expected-coverage: segment {s_obj.id!r} in underpaint has no contract on {lid!r}",
                                    code="underpaint-exceeds-expected-coverage",
                                )
                    loaded_up_segs[uc.underpaint_segments_path] = us_arr
                us_arr = loaded_up_segs[uc.underpaint_segments_path]
                m_up = us_arr == uc.segment_idx
            else:
                m_up = ug_op

            m_occ = np.zeros((h, w), dtype=bool)
            for occ_sid in uc.allowed_occluders:
                m_occ |= master_seg_grid == segment_to_idx[occ_sid]
            if uc.candidate_regions is not None:
                m_cand = np.zeros((h, w), dtype=bool)
                for rx, ry, rw, rh in uc.candidate_regions:
                    m_cand[ry : ry + rh, rx : rx + rw] = True
                m_allowed = m_occ & m_cand
            else:
                m_allowed = m_occ

            if (m_up & ~m_allowed).any():
                raise LayerError(
                    f"underpaint-outside-occluder: underpaint for {uc.segment!r} extends outside allowed_occluders",
                    code="underpaint-outside-occluder",
                )
            if (uc.expected_mask & ~m_up).any():
                raise LayerError(
                    f"underpaint-incomplete: underpaint for {uc.segment!r} misses expected coverage pixels",
                    code="underpaint-incomplete",
                )
            if (m_up & ~uc.expected_mask).any():
                raise LayerError(
                    f"underpaint-exceeds-expected-coverage: underpaint for {uc.segment!r} paints pixels beyond expected_coverage_mask",
                    code="underpaint-exceeds-expected-coverage",
                )

            # Merge underpaint into Frame-0 layer state
            sdef_u = segments[uc.segment]
            layer_colors[lid][m_up] = ug.data[m_up].astype(np.int16)
            layer_parts[lid][m_up] = np.int16(sdef_u.part_idx)
            layer_segs[lid][m_up] = np.int16(sdef_u.index)

    # Frame-0 visible composite == master.pgrid
    comp_f0 = np.full((h, w), TRANSPARENT, dtype=np.int16)
    for ldef in vis_layers_desc:
        c_l = layer_colors[ldef.id]
        write_m = (comp_f0 < 0) & (c_l >= 0)
        comp_f0[write_m] = c_l[write_m]
    if not bool((comp_f0 == anat.master_grid.data).all()):
        raise LayerError("composite-mismatch-f0: visible layer composite differs from master.pgrid", code="composite-mismatch-f0")

    m0_all: Dict[str, np.ndarray] = {}
    m0_vis_union: Dict[str, np.ndarray] = {}
    for pname, pdef in anat.parts.items():
        ma = np.zeros((h, w), dtype=bool)
        mv = np.zeros((h, w), dtype=bool)
        for ldef in layers_asc:
            m_lp = layer_parts[ldef.id] == pdef.index
            ma |= m_lp
            if ldef.visible:
                mv |= m_lp
        m0_all[pname] = ma
        m0_vis_union[pname] = mv

    # Build temporary Frame-0 state for seam-pair discovery & segment-seam-gap check
    tmp_spec = LayersSpec(
        path=res_path,
        workspace_root=w_root,
        anatomy_spec=anat,
        flip_x_policy=flip_x_policy,
        segments_grid_path=seg_grid_path,
        layers=layers_asc,
        layers_desc=layers_desc,
        vis_layers_desc=vis_layers_desc,
        layers_by_id=layers_by_id,
        segments=segments,
        segment_names=segment_names,
        segment_to_idx=segment_to_idx,
        seg_by_part_layer=seg_by_part_layer,
        contracts=tuple(contracts),
        f0_layer_colors=layer_colors,
        f0_layer_parts=layer_parts,
        f0_layer_segments=layer_segs,
        m0_all=m0_all,
        m0_vis_union=m0_vis_union,
        f0_seam_pairs=(),
    )
    seam_pairs = _discover_f0_seam_pairs(tmp_spec)
    tmp_spec.f0_seam_pairs = seam_pairs
    return tmp_spec


def _discover_f0_seam_pairs(lspec: LayersSpec) -> Tuple[Tuple[str, str, str], ...]:
    """Find every pair of distinct Frame-0 occupied visible segments of the same part and require G_0 seam contact."""
    st0 = init_m2_frame0(lspec)
    anat = lspec.anatomy_spec
    pairs: List[Tuple[str, str, str]] = []
    segs_by_part: Dict[str, List[SegmentDef]] = {pid: [] for pid in anat.part_names}
    for sdef in lspec.segments.values():
        if lspec.layers_by_id[sdef.layer].visible:
            segs_by_part[sdef.part].append(sdef)

    for pname, slist in segs_by_part.items():
        if len(slist) < 2:
            continue
        pdef = anat.parts[pname]
        if pdef.ephemeral_vfx:
            continue
        occ_segs = [s for s in slist if not s.ephemeral_vfx and (st0.layer_segments[s.layer] == s.index).any()]
        if len(occ_segs) < 2:
            continue
        for i in range(len(occ_segs)):
            for j in range(i + 1, len(occ_segs)):
                sa, sb = occ_segs[i], occ_segs[j]
                if _has_direct_g_k_seam(st0, lspec, pdef.index, pdef.connectivity, sa, sb):
                    pairs.append((pname, sa.id, sb.id))
                else:
                    raise LayerError(
                        f"segment-seam-gap: Frame-0 occupied split segments {sa.id!r} and {sb.id!r} of {pname!r} are separated",
                        code="segment-seam-gap",
                    )
    return tuple(pairs)


# ---------------------------------------------------------------------------
# Composite Stack, Depth-Unshielded Graph G_k & PairContactUnshielded_k
# ---------------------------------------------------------------------------


@dataclass
class CompositeStack:
    comp_color: np.ndarray  # (H, W) int16 (-1 = transparent)
    comp_part: np.ndarray  # (H, W) int16 (-1 = none)
    top_layer_idx: np.ndarray  # (H, W) int16 (-1 = none) -> L.index in layers_asc
    top_part_idx: np.ndarray  # (H, W) int16
    next_below_layer_idx: np.ndarray  # (H, W) int16
    next_below_part_idx: np.ndarray  # (H, W) int16
    vis_masks_by_layer: Dict[str, np.ndarray]  # layer_id -> (H, W) bool where Top == L


def _eff_z(
    lspec: LayersSpec,
    lid: str,
    z_override: Optional[Mapping[str, int]] = None,
) -> int:
    if z_override is not None and lid in z_override:
        return int(z_override[lid])
    return int(lspec.layers_by_id[lid].z)


def effective_layer_order_asc(
    lspec: LayersSpec,
    z_override: Optional[Mapping[str, int]] = None,
    *,
    visible_only: bool = True,
) -> List[LayerDef]:
    """Return layers sorted ascending by effective Z (tie-breaking deterministically by base index)."""
    pool = [ld for ld in lspec.layers if ld.visible] if visible_only else list(lspec.layers)
    return sorted(pool, key=lambda ld: (_eff_z(lspec, ld.id, z_override), ld.index))


def effective_layer_order_desc(
    lspec: LayersSpec,
    z_override: Optional[Mapping[str, int]] = None,
    *,
    visible_only: bool = True,
) -> List[LayerDef]:
    """Return layers sorted descending by effective Z (exact reverse of effective_layer_order_asc)."""
    return list(reversed(effective_layer_order_asc(lspec, z_override, visible_only=visible_only)))


def compute_composite_stack(
    layer_colors: Dict[str, np.ndarray],
    layer_parts: Dict[str, np.ndarray],
    lspec: LayersSpec,
    *,
    z_override: Optional[Mapping[str, int]] = None,
) -> CompositeStack:
    h, w = lspec.height, lspec.width
    top_l = np.full((h, w), -1, dtype=np.int16)
    top_p = np.full((h, w), -1, dtype=np.int16)
    top_c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    next_l = np.full((h, w), -1, dtype=np.int16)
    next_p = np.full((h, w), -1, dtype=np.int16)

    vis_desc = effective_layer_order_desc(lspec, z_override)
    for ldef in vis_desc:
        c_arr = layer_colors[ldef.id]
        p_arr = layer_parts[ldef.id]
        op = c_arr >= 0
        take_top = op & (top_l < 0)
        take_next = op & (top_l >= 0) & (next_l < 0)
        if take_top.any():
            top_l[take_top] = np.int16(ldef.index)
            top_p[take_top] = p_arr[take_top]
            top_c[take_top] = c_arr[take_top]
        if take_next.any():
            next_l[take_next] = np.int16(ldef.index)
            next_p[take_next] = p_arr[take_next]

    vis_masks = {ldef.id: (top_l == ldef.index) for ldef in vis_desc}
    return CompositeStack(
        comp_color=top_c,
        comp_part=top_p,
        top_layer_idx=top_l,
        top_part_idx=top_p,
        next_below_layer_idx=next_l,
        next_below_part_idx=next_p,
        vis_masks_by_layer=vis_masks,
    )


def _nbr_offsets(conn: int) -> Tuple[Tuple[int, int], ...]:
    return ((0, -1), (-1, 0), (1, 0), (0, 1)) if conn == 4 else (
        (-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)
    )


def blocked_between(
    x: int,
    y: int,
    z1: int,
    z2: int,
    u_idx: int,
    layer_colors: Dict[str, np.ndarray],
    layer_parts: Dict[str, np.ndarray],
    lspec: LayersSpec,
    *,
    z_override: Optional[Mapping[str, int]] = None,
    idx1: Optional[int] = None,
    idx2: Optional[int] = None,
) -> bool:
    """R55-F2: True iff some visible layer L_m strictly between (z1,idx1) and (z2,idx2) has opaque P_m != u_idx at (x,y)."""
    if idx1 is not None and idx2 is not None:
        k1 = (z1, idx1)
        k2 = (z2, idx2)
        klo, khi = (k1, k2) if k1 < k2 else (k2, k1)
        for lm in lspec.vis_layers_desc:
            km = (_eff_z(lspec, lm.id, z_override), lm.index)
            if klo < km < khi:
                if int(layer_colors[lm.id][y, x]) >= 0 and int(layer_parts[lm.id][y, x]) != u_idx:
                    return True
        return False
    zlo, zhi = (z1, z2) if z1 < z2 else (z2, z1)
    for lm in lspec.vis_layers_desc:
        zm = _eff_z(lspec, lm.id, z_override)
        if zlo < zm < zhi:
            if int(layer_colors[lm.id][y, x]) >= 0 and int(layer_parts[lm.id][y, x]) != u_idx:
                return True
    return False


def foreign_between(
    x: int,
    y: int,
    z_lo: int,
    z_hi: int,
    u_idx: int,
    p_idx: int,
    layer_colors: Dict[str, np.ndarray],
    layer_parts: Dict[str, np.ndarray],
    lspec: LayersSpec,
    *,
    z_override: Optional[Mapping[str, int]] = None,
    idx_lo: Optional[int] = None,
    idx_hi: Optional[int] = None,
) -> bool:
    """Amendment 1 Finding C: True iff some visible layer L_m strictly between (z_lo,idx_lo) and (z_hi,idx_hi) has opaque P_m not in {u_idx, p_idx} at (x,y)."""
    if idx_lo is not None and idx_hi is not None:
        klo = (z_lo, idx_lo)
        khi = (z_hi, idx_hi)
        for lm in lspec.vis_layers_desc:
            km = (_eff_z(lspec, lm.id, z_override), lm.index)
            if klo < km < khi:
                if int(layer_colors[lm.id][y, x]) >= 0:
                    pv = int(layer_parts[lm.id][y, x])
                    if pv != u_idx and pv != p_idx:
                        return True
        return False
    for lm in lspec.vis_layers_desc:
        zm = _eff_z(lspec, lm.id, z_override)
        if z_lo < zm < z_hi:
            if int(layer_colors[lm.id][y, x]) >= 0:
                pv = int(layer_parts[lm.id][y, x])
                if pv != u_idx and pv != p_idx:
                    return True
    return False


def pair_contact_unshielded(
    lu: str,
    qu: Tuple[int, int],
    lp: str,
    qp: Tuple[int, int],
    u_idx: int,
    p_idx: int,
    conn_j: int,
    layer_colors: Dict[str, np.ndarray],
    layer_parts: Dict[str, np.ndarray],
    lspec: LayersSpec,
    *,
    z_override: Optional[Mapping[str, int]] = None,
) -> bool:
    """Authoritative Two-Endpoint Predicate PairContactUnshielded_k (Amendment 1 Sec 3.2, R55-18)."""
    lu_def = lspec.layers_by_id[lu]
    lp_def = lspec.layers_by_id[lp]
    if not lu_def.visible or not lp_def.visible:
        return False
    ux, uy = qu
    px, py = qp
    dx, dy = abs(ux - px), abs(uy - py)
    if lu == lp:
        if dx == 0 and dy == 0:
            return False
        return (dx + dy == 1) if conn_j == 4 else (max(dx, dy) == 1)
    # Cross-layer: same-coord or adjacent
    same_pt = (dx == 0 and dy == 0)
    adj_pt = (dx + dy == 1) if conn_j == 4 else (not same_pt and max(dx, dy) <= 1)
    if not (same_pt or adj_pt):
        return False
    zu = _eff_z(lspec, lu, z_override)
    zp = _eff_z(lspec, lp, z_override)
    if (zu, lu_def.index) < (zp, lp_def.index):
        q_lo = qu
        z_lo, z_hi = zu, zp
        idx_lo, idx_hi = lu_def.index, lp_def.index
    else:
        q_lo = qp
        z_lo, z_hi = zp, zu
        idx_lo, idx_hi = lp_def.index, lu_def.index
    return not foreign_between(
        q_lo[0],
        q_lo[1],
        z_lo,
        z_hi,
        u_idx,
        p_idx,
        layer_colors,
        layer_parts,
        lspec,
        z_override=z_override,
        idx_lo=idx_lo,
        idx_hi=idx_hi,
    )


def components_g_k(
    nodes: Iterable[Tuple[str, int, int]],
    u_idx: int,
    conn: int,
    layer_colors: Dict[str, np.ndarray],
    layer_parts: Dict[str, np.ndarray],
    lspec: LayersSpec,
    *,
    bridge_parts_by_layer: Optional[Dict[str, np.ndarray]] = None,
    z_override: Optional[Mapping[str, int]] = None,
) -> List[List[Tuple[str, int, int]]]:
    """Depth-unshielded layer-pixel graph G_k(u, c_u) over layer-tagged nodes (L, x, y) on L_vis."""
    node_set: Set[Tuple[str, int, int]] = {(lid, x, y) for (lid, x, y) in nodes if lspec.layers_by_id[lid].visible}
    if not node_set:
        return []
    by_layer: Dict[str, Set[Tuple[int, int]]] = {}
    for lid, x, y in node_set:
        by_layer.setdefault(lid, set()).add((x, y))
    vis_lids = sorted(by_layer.keys(), key=lambda lid: (_eff_z(lspec, lid, z_override), lspec.layers_by_id[lid].index, lid))
    nbrs = _nbr_offsets(conn)
    visited: Set[Tuple[str, int, int]] = set()
    comps: List[List[Tuple[str, int, int]]] = []

    def _is_blocked(qx: int, qy: int, k1: Tuple[int, int], k2: Tuple[int, int]) -> bool:
        klo, khi = (k1, k2) if k1 < k2 else (k2, k1)
        for lm in lspec.vis_layers_desc:
            km = (_eff_z(lspec, lm.id, z_override), lm.index)
            if klo < km < khi:
                if int(layer_colors[lm.id][qy, qx]) >= 0:
                    pv = int(layer_parts[lm.id][qy, qx])
                    if pv != u_idx:
                        if bridge_parts_by_layer is not None and bool(bridge_parts_by_layer.get(lm.id, None) is not None and bridge_parts_by_layer[lm.id][qy, qx]):
                            continue
                        return True
        return False

    ordered_nodes = sorted(
        node_set,
        key=lambda n: (_eff_z(lspec, n[0], z_override), lspec.layers_by_id[n[0]].index, n[2], n[1]),
    )
    for start in ordered_nodes:
        if start in visited:
            continue
        q = deque([start])
        visited.add(start)
        comp: List[Tuple[str, int, int]] = []
        while q:
            lid, x, y = q.popleft()
            comp.append((lid, x, y))
            k1 = (_eff_z(lspec, lid, z_override), lspec.layers_by_id[lid].index)
            # Same-layer edges
            same_pts = by_layer[lid]
            for dx, dy in nbrs:
                nx, ny = x + dx, y + dy
                if (nx, ny) in same_pts and (lid, nx, ny) not in visited:
                    visited.add((lid, nx, ny))
                    q.append((lid, nx, ny))
            # Cross-layer edges
            for lid2 in vis_lids:
                if lid2 == lid:
                    continue
                k2 = (_eff_z(lspec, lid2, z_override), lspec.layers_by_id[lid2].index)
                pts2 = by_layer[lid2]
                b_p1: Optional[bool] = None
                if (x, y) in pts2 and (lid2, x, y) not in visited:
                    b_p1 = _is_blocked(x, y, k1, k2)
                    if not b_p1:
                        visited.add((lid2, x, y))
                        q.append((lid2, x, y))
                for dx, dy in nbrs:
                    nx, ny = x + dx, y + dy
                    if (nx, ny) in pts2 and (lid2, nx, ny) not in visited:
                        if b_p1 is None:
                            b_p1 = _is_blocked(x, y, k1, k2)
                        if not b_p1 or not _is_blocked(nx, ny, k1, k2):
                            visited.add((lid2, nx, ny))
                            q.append((lid2, nx, ny))
        comps.append(comp)
    return comps


def _has_direct_g_k_seam(
    st: "M2FrameState",
    lspec: LayersSpec,
    u_idx: int,
    conn: int,
    sa: SegmentDef,
    sb: SegmentDef,
) -> bool:
    """Return True iff segment sa on L_a has at least one direct cross-layer edge in G_k(u, c_u) to sb on L_b."""
    if not lspec.layers_by_id[sa.layer].visible or not lspec.layers_by_id[sb.layer].visible:
        return False
    if sa.layer == sb.layer:
        return True
    z_ovr = st.layer_z_override
    za = _eff_z(lspec, sa.layer, z_ovr)
    zb = _eff_z(lspec, sb.layer, z_ovr)
    idx_a = lspec.layers_by_id[sa.layer].index
    idx_b = lspec.layers_by_id[sb.layer].index
    ma = st.layer_segments[sa.layer] == sa.index
    mb = st.layer_segments[sb.layer] == sb.index
    if not ma.any() or not mb.any():
        return True
    ay, ax = np.nonzero(ma)
    b_set = {(int(x), int(y)) for y, x in zip(*np.nonzero(mb))}
    nbrs = _nbr_offsets(conn)
    for py, px in zip(ay.tolist(), ax.tolist()):
        if (px, py) in b_set and not blocked_between(px, py, za, zb, u_idx, st.layer_colors, st.layer_parts, lspec, z_override=z_ovr, idx1=idx_a, idx2=idx_b):
            return True
        b1 = blocked_between(px, py, za, zb, u_idx, st.layer_colors, st.layer_parts, lspec, z_override=z_ovr, idx1=idx_a, idx2=idx_b)
        for dx, dy in nbrs:
            nx, ny = px + dx, py + dy
            if (nx, ny) in b_set:
                if not b1 or not blocked_between(nx, ny, za, zb, u_idx, st.layer_colors, st.layer_parts, lspec, z_override=z_ovr, idx1=idx_a, idx2=idx_b):
                    return True
    return False


def _g_k_neighbors(
    comp_a: Set[Tuple[str, int, int]],
    comp_b: Set[Tuple[str, int, int]],
    u_idx: int,
    conn: int,
    layer_colors: Dict[str, np.ndarray],
    layer_parts: Dict[str, np.ndarray],
    lspec: LayersSpec,
    *,
    z_override: Optional[Mapping[str, int]] = None,
) -> bool:
    """True iff at least one G_k(u, c_u) edge connects comp_a and comp_b."""
    nbrs = _nbr_offsets(conn)
    for lid1, x1, y1 in comp_a:
        if not lspec.layers_by_id[lid1].visible:
            continue
        z1 = _eff_z(lspec, lid1, z_override)
        idx1 = lspec.layers_by_id[lid1].index
        for dx, dy in nbrs:
            if (lid1, x1 + dx, y1 + dy) in comp_b:
                return True
        b1_cache: Dict[str, bool] = {}
        for lid2 in (ld.id for ld in lspec.vis_layers_desc):
            if lid2 == lid1:
                continue
            z2 = _eff_z(lspec, lid2, z_override)
            idx2 = lspec.layers_by_id[lid2].index
            if (lid2, x1, y1) in comp_b:
                if lid2 not in b1_cache:
                    b1_cache[lid2] = blocked_between(x1, y1, z1, z2, u_idx, layer_colors, layer_parts, lspec, z_override=z_override, idx1=idx1, idx2=idx2)
                if not b1_cache[lid2]:
                    return True
            for dx, dy in nbrs:
                nx, ny = x1 + dx, y1 + dy
                if (lid2, nx, ny) in comp_b:
                    if lid2 not in b1_cache:
                        b1_cache[lid2] = blocked_between(x1, y1, z1, z2, u_idx, layer_colors, layer_parts, lspec, z_override=z_override, idx1=idx1, idx2=idx2)
                    if not b1_cache[lid2] or not blocked_between(nx, ny, z1, z2, u_idx, layer_colors, layer_parts, lspec, z_override=z_override, idx1=idx1, idx2=idx2):
                        return True
    return False


# ---------------------------------------------------------------------------
# M2 FrameState, 5-Condition rigid_F[V] & Atomic 12-Op Engine
# ---------------------------------------------------------------------------


@dataclass
class M2FrameState:
    layer_colors: Dict[str, np.ndarray]  # layer_id -> (H, W) int16
    layer_parts: Dict[str, np.ndarray]  # layer_id -> (H, W) int16
    layer_segments: Dict[str, np.ndarray]  # layer_id -> (H, W) int16
    layer_prov: Dict[str, np.ndarray]  # layer_id -> (H, W) uint8
    layer_origin: Dict[str, np.ndarray]  # layer_id -> (H, W, 2) int32
    transforms: Dict[str, Affine2D]
    sigma: Dict[str, str]
    rigid: Dict[str, bool]
    s_canvas: int
    grid: Grid  # composite visible grid
    stack: CompositeStack
    base_id: Optional[str] = None
    patch_warnings: List[Dict[str, Any]] = field(default_factory=list)
    layer_lineage: Optional[Dict[str, Any]] = None
    lineage: Optional[Any] = None
    rotations: Dict[str, Any] = field(default_factory=dict)
    layer_z_override: Optional[Dict[str, int]] = None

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

    def recompute_composite(self, lspec: LayersSpec) -> None:
        self.stack = compute_composite_stack(
            self.layer_colors,
            self.layer_parts,
            lspec,
            z_override=self.layer_z_override,
        )
        self.grid = Grid(self.stack.comp_color.astype(np.int16), list(lspec.anatomy_spec.master_grid.palette))


def sigma_seg_id(sid: str, s_canvas: int, lspec: LayersSpec) -> str:
    return sid if s_canvas == 1 else lspec.mirror_seg_name(sid)


def valid_segment_in_canonical_space(
    lid: str,
    x: int,
    y: int,
    v_idx: int,
    layer_parts: Dict[str, np.ndarray],
    layer_segs: Dict[str, np.ndarray],
    s_canvas: int,
    lspec: LayersSpec,
) -> bool:
    """Amendment 2 Sec 1.2 (A1.A): ValidSegmentInCanonicalSpace_F(L, p, V)."""
    s_idx = int(layer_segs[lid][y, x])
    if s_idx < 0 or s_idx >= len(lspec.segment_names):
        return False
    sdef = lspec.segments[lspec.segment_names[s_idx]]
    if sdef.part_idx != v_idx or sdef.layer != lid:
        return False
    canon_sid = sigma_seg_id(sdef.id, s_canvas, lspec)
    return not lspec.segments[canon_sid].flip_reserve


def evaluate_m2_rigid_for_part(
    v_cur: str,
    *,
    v_src: str,
    rigid_pre: Dict[str, bool],
    direct_non_bijective: bool,
    transforms: Dict[str, Affine2D],
    sigma: Dict[str, str],
    s_canvas: int,
    layer_parts: Dict[str, np.ndarray],
    layer_segs: Dict[str, np.ndarray],
    lspec: LayersSpec,
) -> bool:
    """Amendment 2 Sec 1.3 (A1.B): Exhaustive 5-condition rigid_F[V] evaluation."""
    # Condition 1: Prior rigidity (never self-heals)
    if not rigid_pre[v_src]:
        return False
    # Condition 2: Direct non-bijective mutation
    if direct_non_bijective:
        return False

    v0 = sigma[v_cur]
    v_idx = lspec.anatomy_spec.part_to_idx[v_cur]
    tv = transforms[v_cur]
    m0_all = lspec.m0_all[v0]
    m0_vis = lspec.m0_vis_union[v0]
    h, w = lspec.height, lspec.width

    # Condition 3: Every surviving pixel owned by V on any layer L_all has valid canonical segment & T_V^-1(p) in M0_all(v0)
    for ldef in lspec.layers:
        lid = ldef.id
        ys, xs = np.nonzero(layer_parts[lid] == v_idx)
        for py, px in zip(ys.tolist(), xs.tolist()):
            if not valid_segment_in_canonical_space(lid, px, py, v_idx, layer_parts, layer_segs, s_canvas, lspec):
                return False
            q0x, q0y = tv.inverse_point(px, py)
            if not (0 <= q0x < w and 0 <= q0y < h and bool(m0_all[q0y, q0x])):
                return False

    # Condition 4: All-layer canonical-coordinate bijection across L_all
    q_ys, q_xs = np.nonzero(m0_all)
    for q0y, q0x in zip(q_ys.tolist(), q_xs.tolist()):
        px, py = tv.apply_point(q0x, q0y)
        if not (0 <= px < w and 0 <= py < h):
            return False
        ok_all = False
        for ldef in lspec.layers:
            lid = ldef.id
            if int(layer_parts[lid][py, px]) == v_idx and valid_segment_in_canonical_space(
                lid, px, py, v_idx, layer_parts, layer_segs, s_canvas, lspec
            ):
                ok_all = True
                break
        if not ok_all:
            return False

    # Condition 5: Visible-layer canonical-coordinate bijection across L_vis
    qv_ys, qv_xs = np.nonzero(m0_vis)
    for q0y, q0x in zip(qv_ys.tolist(), qv_xs.tolist()):
        px, py = tv.apply_point(q0x, q0y)
        if not (0 <= px < w and 0 <= py < h):
            return False
        ok_vis = False
        for ldef in lspec.vis_layers_desc:
            lid = ldef.id
            if int(layer_parts[lid][py, px]) == v_idx and valid_segment_in_canonical_space(
                lid, px, py, v_idx, layer_parts, layer_segs, s_canvas, lspec
            ):
                ok_vis = True
                break
        if not ok_vis:
            return False

    return True


def init_m2_frame0(lspec: LayersSpec, *, hide_layers: Sequence[str] = (), op_table: Optional[Any] = None) -> M2FrameState:
    h, w = lspec.height, lspec.width
    anat = lspec.anatomy_spec
    hidden_set = set(hide_layers)
    layer_colors: Dict[str, np.ndarray] = {}
    layer_parts: Dict[str, np.ndarray] = {}
    layer_segs: Dict[str, np.ndarray] = {}
    layer_prov: Dict[str, np.ndarray] = {}
    layer_origin: Dict[str, np.ndarray] = {}
    layer_lin: Optional[Dict[str, Any]] = {} if op_table is not None else None
    if op_table is not None:
        from .provenance import PixelLineageLayer, compute_m2_composite_lineage

    for l_idx, ldef in enumerate(lspec.layers):
        lid = ldef.id
        if lid in hidden_set:
            layer_colors[lid] = np.full((h, w), TRANSPARENT, dtype=np.int16)
            layer_parts[lid] = np.full((h, w), PART_NONE, dtype=np.int16)
            layer_segs[lid] = np.full((h, w), SEG_NONE, dtype=np.int16)
            layer_prov[lid] = np.full((h, w), PROV_EMPTY, dtype=np.uint8)
            layer_origin[lid] = np.full((h, w, 2), -1, dtype=np.int32)
            if layer_lin is not None:
                layer_lin[lid] = PixelLineageLayer.blank(h, w)
        else:
            c_arr = lspec.f0_layer_colors[lid].copy()
            p_arr = lspec.f0_layer_parts[lid].copy()
            s_arr = lspec.f0_layer_segments[lid].copy()
            op = c_arr >= 0
            prov = np.where(op, PROV_BASE_STATIONARY, PROV_EMPTY).astype(np.uint8)
            orig = np.full((h, w, 2), -1, dtype=np.int32)
            ys, xs = np.nonzero(op)
            orig[ys, xs, 0] = xs.astype(np.int32)
            orig[ys, xs, 1] = ys.astype(np.int32)
            layer_colors[lid] = c_arr
            layer_parts[lid] = p_arr
            layer_segs[lid] = s_arr
            layer_prov[lid] = prov
            layer_origin[lid] = orig
            if layer_lin is not None and op_table is not None:
                ll = PixelLineageLayer.init_master(c_arr, part_grid=p_arr, layer_idx=l_idx)
                # Tag underpaint contract regions with their exact underpaint source file
                for c_def in lspec.contracts:
                    if c_def.layer != lid:
                        continue
                    try:
                        rel_up = c_def.underpaint_grid_path.relative_to(lspec.path.parent).as_posix()
                    except ValueError:
                        rel_up = c_def.underpaint_grid_path.name
                    um = op & c_def.expected_mask
                    if um.any():
                        up_oid = op_table.record(
                            frame_id="master",
                            source_file=rel_up,
                            line_no=0,
                            op_kind="init_underpaint",
                            canonical_cmd=f"load {rel_up}",
                            layer=lid,
                            affected_px=int(um.sum()),
                        )
                        ll.op_id_grid[um] = np.uint32(up_oid)
                layer_lin[lid] = ll

    stack = compute_composite_stack(layer_colors, layer_parts, lspec)
    grid = Grid(stack.comp_color.astype(np.int16), list(anat.master_grid.palette))
    comp_lin = compute_m2_composite_lineage(layer_lin, stack, lspec, z_override=None) if layer_lin is not None else None
    return M2FrameState(
        layer_colors=layer_colors,
        layer_parts=layer_parts,
        layer_segments=layer_segs,
        layer_prov=layer_prov,
        layer_origin=layer_origin,
        transforms={name: Affine2D(1, 0, 0) for name in anat.part_names},
        sigma={name: name for name in anat.part_names},
        rigid={name: True for name in anat.part_names},
        s_canvas=1,
        grid=grid,
        stack=stack,
        base_id="master",
        layer_lineage=layer_lin,
        lineage=comp_lin,
    )


def inherit_m2_state(base: M2FrameState, base_id: str, lspec: LayersSpec) -> M2FrameState:
    h, w = lspec.height, lspec.width
    layer_colors: Dict[str, np.ndarray] = {}
    layer_parts: Dict[str, np.ndarray] = {}
    layer_segs: Dict[str, np.ndarray] = {}
    layer_prov: Dict[str, np.ndarray] = {}
    layer_origin: Dict[str, np.ndarray] = {}

    for ldef in lspec.layers:
        lid = ldef.id
        c_b = base.layer_colors[lid].copy()
        p_b = base.layer_parts[lid].copy()
        s_b = base.layer_segments[lid].copy()
        op = c_b >= 0
        prov = np.where(op, PROV_BASE_STATIONARY, PROV_EMPTY).astype(np.uint8)
        orig = np.full((h, w, 2), -1, dtype=np.int32)
        ys, xs = np.nonzero(op)
        orig[ys, xs, 0] = xs.astype(np.int32)
        orig[ys, xs, 1] = ys.astype(np.int32)
        layer_colors[lid] = c_b
        layer_parts[lid] = p_b
        layer_segs[lid] = s_b
        layer_prov[lid] = prov
        layer_origin[lid] = orig

    inh_z = dict(base.layer_z_override) if base.layer_z_override is not None else None
    stack = compute_composite_stack(layer_colors, layer_parts, lspec, z_override=inh_z)
    grid = Grid(stack.comp_color.astype(np.int16), list(lspec.anatomy_spec.master_grid.palette))
    inh_layer_lin = (
        {lid: ll.inherit() for lid, ll in base.layer_lineage.items()}
        if base.layer_lineage is not None
        else None
    )
    inh_comp_lin = base.lineage.inherit() if base.lineage is not None else None
    return M2FrameState(
        layer_colors=layer_colors,
        layer_parts=layer_parts,
        layer_segments=layer_segs,
        layer_prov=layer_prov,
        layer_origin=layer_origin,
        transforms=dict(base.transforms),
        sigma=dict(base.sigma),
        rigid=dict(base.rigid),
        s_canvas=base.s_canvas,
        grid=grid,
        stack=stack,
        base_id=base_id,
        layer_lineage=inh_layer_lin,
        lineage=inh_comp_lin,
        rotations={k: v.copy() for k, v in base.rotations.items()},
        layer_z_override=inh_z,
    )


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
_RE_DEFORM_CLEAR = re.compile(rf"^deform_clear\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}(.*)$")
_RE_REPLACE = re.compile(r"^replace\s+(\S)\s+(\S)(.*)$")
_RE_FLIP = re.compile(r"^flip\s+x(.*)$")
_RE_OWN = re.compile(rf"^own\s+{_ID}(.*)$")
_RE_LAYER = re.compile(r"^layer\s+(\S+)(.*)$")
_RE_MOVE_PART = re.compile(rf"^move_part\s+{_ID}\s+by\s+{_INT}{_SEP}{_INT}(.*)$")
_RE_MOVE_SEG = re.compile(rf"^move_segment\s+{_ID}\s+by\s+{_INT}{_SEP}{_INT}(.*)$")
_RE_ROTATE_PART = re.compile(rf"^rotate_part\s+{_ID}\s+by\s+{_NUM}(.*)$")
_RE_ROTATE_SEG = re.compile(rf"^rotate_segment\s+{_ID}\s+by\s+{_NUM}(.*)$")
_RE_RESTORE = re.compile(rf"^restore\s+{_ID}\s+from\s+{_ID}(.*)$")
_RE_EXPOSE = re.compile(rf"^expose\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}(.*)$")
_RE_ROW = re.compile(r"^[0-9a-zA-Z.~]+$")


@dataclass
class M2PatchResult:
    state: M2FrameState
    changed_pixels: int
    commands: int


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


def _m2_seg_rot_key(seg_id: str, anat: AnatomySpec) -> str:
    return f"segment:{seg_id}" if seg_id in anat.part_to_idx else seg_id


def apply_m2_patch(
    base_state: M2FrameState,
    text: str,
    lspec: LayersSpec,
    cur_frame_id: str,
    *,
    op_table: Optional[Any] = None,
    source_file: str = "patch",
    f0_state: Optional[M2FrameState] = None,
    rotate_collision_policy: Optional[str] = None,
    rotate_bounds_policy: str = "clip",
    rotate_permitted_occluded: Sequence[str] = (),
    rotate_stats_out: Optional[Dict[str, int]] = None,
) -> M2PatchResult:
    """Atomic 12-op M2 patch engine implementing Tables 4.2A/4.2B, R55-F3, Finding A1, and Finding E."""
    st = inherit_m2_state(base_state, base_state.base_id or "master", lspec)
    llin = st.layer_lineage if op_table is not None else None
    layer_idx_by_id = {ld.id: idx for idx, ld in enumerate(lspec.layers)}
    anat = lspec.anatomy_spec
    w, h = st.width, st.height
    n_pal = len(anat.master_grid.palette)
    lines = text.split("\n")

    active_layer: Optional[str] = None
    active_own: Optional[str] = None
    active_reown = False
    active_allow_reserve = False
    commands = 0
    i = 0

    def _mark_rot_dirty(part_name: Optional[str] = None, seg_idx: Optional[int] = None) -> None:
        if part_name and part_name in st.rotations:
            st.rotations[part_name].canonical_base_dirty = True
        if seg_idx is not None and 0 <= seg_idx < len(lspec.segment_names):
            skey = _m2_seg_rot_key(lspec.segment_names[seg_idx], anat)
            if skey in st.rotations:
                st.rotations[skey].canonical_base_dirty = True

    def _resolve_target_seg_for_layer(part_name: str, lid: str, allow_reserve: bool, lineno: int) -> SegmentDef:
        sdef = lspec.seg_by_part_layer.get((part_name, lid))
        if sdef is None:
            raise _perr(lineno, "part-not-on-layer", f"part {part_name!r} has no segment on layer {lid!r}")
        canon_sid = sigma_seg_id(sdef.id, st.s_canvas, lspec)
        if lspec.segments[canon_sid].flip_reserve and not allow_reserve:
            raise _perr(
                lineno,
                "inactive-flip-reserve-segment",
                f"segment {sdef.id!r} on layer {lid!r} is an inactive flip-reserve at s_canvas={st.s_canvas:+d}; pass --allow-reserve",
            )
        return sdef

    def _emit_unowned_warns(coords: List[Tuple[int, int]], lineno: int) -> None:
        if coords:
            st.patch_warnings.append(
                {
                    "level": "warn",
                    "code": "unowned-pixels",
                    "frame": cur_frame_id,
                    "coords": list(coords),
                    "message": f"frame ({cur_frame_id}) line {lineno}: {len(coords)} opaque pixel(s) without `own <part>` (UNKNOWN owner).",
                }
            )
            st.patch_warnings.append(
                {
                    "level": "warn",
                    "code": "unowned-segments",
                    "frame": cur_frame_id,
                    "coords": list(coords),
                    "message": f"frame ({cur_frame_id}) line {lineno}: {len(coords)} opaque pixel(s) without segment owner (UNKNOWN segment).",
                }
            )

    def _stage_pixel_local_writes(
        lid: str,
        writes: List[Tuple[int, int, int]],  # (px, py, col)
        lineno: int,
        op_kind: str = "paint",
        canonical_cmd: str = "",
        local_deform: bool = False,
        part_override: Optional[str] = None,
    ) -> None:
        # Pre-check ownership & reserve guards BEFORE mutating any array (Finding E)
        has_opaque = any(col >= 0 for _, _, col in writes)
        target_seg: Optional[SegmentDef] = None
        if has_opaque and active_own is not None:
            target_seg = _resolve_target_seg_for_layer(active_own, lid, active_allow_reserve, lineno)
        active_own_idx = anat.part_to_idx[active_own] if active_own is not None else None
        p_arr_pre = st.layer_parts[lid]

        if has_opaque and active_own_idx is not None and not active_reown:
            for px, py, col in writes:
                if col >= 0:
                    po = int(p_arr_pre[py, px])
                    if po >= 0 and po != active_own_idx:
                        old_n = anat.part_names[po]
                        raise _perr(lineno, "ownership-reassignment-conflict", f"cell ({px},{py}) on {lid!r} owned by {old_n!r}; pass --reown")

        new_c = st.layer_colors[lid].copy()
        new_p = st.layer_parts[lid].copy()
        new_s = st.layer_segments[lid].copy()
        new_prov = st.layer_prov[lid].copy()
        new_orig = st.layer_origin[lid].copy()
        unowned_coords: List[Tuple[int, int]] = []
        direct_non_bij: Set[str] = set()
        affected_parts: Set[str] = set()
        affected_segs: Set[int] = set()
        trace_writes: Optional[List[Tuple[int, int, int, int, bool]]] = [] if llin is not None else None

        for px, py, col in writes:
            po = int(new_p[py, px])
            so = int(new_s[py, px])
            if col == TRANSPARENT:
                if po >= 0:
                    affected_parts.add(anat.part_names[po])
                if so >= 0:
                    affected_segs.add(so)
                new_c[py, px] = TRANSPARENT
                new_p[py, px] = PART_NONE
                new_s[py, px] = SEG_NONE
                new_prov[py, px] = PROV_EMPTY
                new_orig[py, px] = (-1, -1)
                if trace_writes is not None:
                    trace_writes.append((px, py, TRANSPARENT, PART_NONE, False))
                continue

            new_c[py, px] = col
            if po < 0:
                if active_own is not None:
                    assert active_own_idx is not None and target_seg is not None
                    new_p[py, px] = active_own_idx
                    new_s[py, px] = target_seg.index
                    new_prov[py, px] = PROV_NEWLY_PAINTED
                    new_orig[py, px] = (-1, -1)
                    direct_non_bij.add(active_own)
                    affected_parts.add(active_own)
                    affected_segs.add(target_seg.index)
                    if trace_writes is not None:
                        trace_writes.append((px, py, col, active_own_idx, False))
                else:
                    new_p[py, px] = PART_UNKNOWN
                    new_s[py, px] = SEG_UNKNOWN
                    new_prov[py, px] = PROV_NEWLY_PAINTED
                    new_orig[py, px] = (-1, -1)
                    unowned_coords.append((px, py))
                    if trace_writes is not None:
                        trace_writes.append((px, py, col, PART_UNKNOWN, False))
            else:
                old_name = anat.part_names[po]
                if active_own is None or active_own == old_name:
                    # Same-part in-place recolor preserves (P, S, prov, origin, T, rigid)
                    _mark_rot_dirty(old_name, so)
                    if trace_writes is not None:
                        trace_writes.append((px, py, col, po, True))
                else:
                    assert active_reown and active_own_idx is not None and target_seg is not None
                    new_p[py, px] = active_own_idx
                    new_s[py, px] = target_seg.index
                    new_prov[py, px] = PROV_NEWLY_PAINTED
                    new_orig[py, px] = (-1, -1)
                    direct_non_bij.add(old_name)
                    direct_non_bij.add(active_own)
                    affected_parts.add(old_name)
                    affected_parts.add(active_own)
                    affected_segs.add(so)
                    affected_segs.add(target_seg.index)
                    if trace_writes is not None:
                        trace_writes.append((px, py, col, active_own_idx, False))

        for ap in affected_parts:
            _mark_rot_dirty(ap)
        for s_ix in affected_segs:
            _mark_rot_dirty(seg_idx=s_ix)

        staged_parts = dict(st.layer_parts)
        staged_segs = dict(st.layer_segments)
        staged_parts[lid] = new_p
        staged_segs[lid] = new_s
        new_rigid = dict(st.rigid)
        for v_name in affected_parts:
            new_rigid[v_name] = evaluate_m2_rigid_for_part(
                v_name,
                v_src=v_name,
                rigid_pre=st.rigid,
                direct_non_bijective=(v_name in direct_non_bij),
                transforms=st.transforms,
                sigma=st.sigma,
                s_canvas=st.s_canvas,
                layer_parts=staged_parts,
                layer_segs=staged_segs,
                lspec=lspec,
            )

        st.layer_colors[lid] = new_c
        st.layer_parts[lid] = new_p
        st.layer_segments[lid] = new_s
        st.layer_prov[lid] = new_prov
        st.layer_origin[lid] = new_orig
        st.rigid = new_rigid
        if llin is not None and op_table is not None and trace_writes:
            is_deform_clear = op_kind == "deform_clear"
            is_vfx = (not is_deform_clear) and (
                ("vfx" in lid.lower())
                or ("smear" in lid.lower())
                or bool(target_seg is not None and target_seg.ephemeral_vfx)
                or bool(active_own is not None and anat.parts[active_own].ephemeral_vfx)
            )
            did_reown = (not is_deform_clear) and bool(active_reown and len(direct_non_bij) >= 2)
            if is_deform_clear:
                eff_kind = "deform_clear"
                part_rec = part_override
            elif is_vfx:
                eff_kind = "vfx_smear"
                part_rec = active_own
            else:
                eff_kind = f"{op_kind}:deform" if local_deform else op_kind
                if did_reown:
                    eff_kind = f"{eff_kind}:reown"
                part_rec = active_own
            oid = op_table.record(
                frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                op_kind=eff_kind,
                canonical_cmd=canonical_cmd or op_kind,
                layer=lid, part=part_rec, affected_px=len(trace_writes),
            )
            llin[lid].apply_paint_cells(
                trace_writes,
                oid,
                vfx_smear=is_vfx,
                local_deform=(local_deform and not is_vfx and not is_deform_clear),
                layer_idx=layer_idx_by_id[lid],
            )
        _emit_unowned_warns(unowned_coords, lineno)

    while i < len(lines):
        lineno = i + 1
        raw = lines[i].rstrip("\r")
        cmd = raw.split("#", 1)[0].strip()
        i += 1
        if not cmd:
            continue

        from .vfx_ops import apply_m2_vfx, is_vfx_command, parse_vfx_command

        if is_vfx_command(cmd):
            parsed = parse_vfx_command(cmd, n_pal, lineno)
            apply_m2_vfx(
                st,
                lspec,
                parsed,
                lineno=lineno,
                op_table=op_table,
                cur_frame_id=cur_frame_id,
                source_file=source_file,
                active_layer=active_layer,
                active_own=active_own,
                active_allow_reserve=active_allow_reserve,
                canonical_cmd=cmd,
            )
            commands += 1
            continue

        m = _RE_RESTORE.match(cmd)
        if m:
            raise _perr(lineno, "restore-in-multilayer-forbidden", "'restore' is forbidden in M2 multi-layer mode; use underpainting layers")
        m = _RE_EXPOSE.match(cmd)
        if m:
            raise _perr(lineno, "restore-in-multilayer-forbidden", "'expose' is forbidden in M2 multi-layer mode; use underpainting layers")

        m = _RE_LAYER.match(cmd)
        if m:
            lid_arg = m.group(1)
            flags = m.group(2).strip().split() if m.group(2).strip() else []
            if flags:
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected tokens on 'layer': {flags!r}")
            if lid_arg == "-":
                active_layer = None
            else:
                if lid_arg not in lspec.layers_by_id:
                    raise _perr(lineno, "unknown-layer-in-patch", f"unknown layer {lid_arg!r}")
                active_layer = lid_arg
                if active_own is not None:
                    _resolve_target_seg_for_layer(active_own, active_layer, active_allow_reserve, lineno)
            commands += 1
            continue

        m = _RE_OWN.match(cmd)
        if m:
            pid = m.group(1)
            flags = m.group(2).strip().split() if m.group(2).strip() else []
            if pid == "-":
                if flags:
                    raise _perr(lineno, "invalid-patch-syntax", "'own -' takes no flags")
                active_own = None
                active_reown = False
                active_allow_reserve = False
                commands += 1
                continue
            if pid not in anat.part_to_idx:
                raise _perr(lineno, "unknown-part-in-patch", f"unknown part {pid!r}")
            bad = set(flags) - {"--reown", "--allow-reserve"}
            if bad:
                raise _perr(lineno, "invalid-patch-syntax", f"invalid flags on 'own': {sorted(bad)}")
            want_reserve = "--allow-reserve" in flags
            if active_layer is not None:
                _resolve_target_seg_for_layer(pid, active_layer, want_reserve, lineno)
            active_own = pid
            active_reown = "--reown" in flags
            active_allow_reserve = want_reserve
            commands += 1
            continue

        m = _RE_SET.match(cmd)
        if m:
            if active_layer is None:
                raise _perr(lineno, "unscoped-coord-op-in-multilayer", "'set' requires active 'layer <id>' in M2 mode")
            x, y, ch, rest = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4)
            if rest.strip():
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected trailing tokens on set: {rest!r}")
            _check_box(x, y, 1, 1, w, h, lineno, "set", "rect-out-of-bounds")
            col = _check_color(ch, n_pal, lineno)
            _stage_pixel_local_writes(active_layer, [(x, y, col)], lineno, op_kind="set", canonical_cmd=cmd)
            commands += 1
            continue

        m = _RE_FILL.match(cmd)
        if m:
            if active_layer is None:
                raise _perr(lineno, "unscoped-coord-op-in-multilayer", "'fill' requires active 'layer <id>' in M2 mode")
            x, y, bw, bh, ch, rest = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5), m.group(6)
            if rest and not rest[0].isspace():
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected trailing tokens on fill: {rest!r}")
            flags = rest.strip().split() if rest.strip() else []
            if any(f != "--deform" for f in flags):
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected trailing tokens on fill: {rest!r}")
            _check_box(x, y, bw, bh, w, h, lineno, "fill", "rect-out-of-bounds")
            col = _check_color(ch, n_pal, lineno)
            writes = [(px, py, col) for py in range(y, y + bh) for px in range(x, x + bw)]
            _stage_pixel_local_writes(
                active_layer,
                writes,
                lineno,
                op_kind="fill",
                canonical_cmd=cmd,
                local_deform=("--deform" in flags),
            )
            commands += 1
            continue

        m = _RE_DEFORM_CLEAR.match(cmd)
        if m:
            x, y, bw, bh, rest = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5)
            if rest and not rest[0].isspace():
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected trailing tokens on deform_clear: {rest!r}")
            toks = rest.strip().split() if rest.strip() else []
            exp_layer: Optional[str] = None
            exp_seg: Optional[str] = None
            t_idx = 0
            while t_idx < len(toks):
                tk = toks[t_idx]
                if tk == "layer":
                    if t_idx + 1 >= len(toks):
                        raise _perr(lineno, "invalid-patch-syntax", "deform_clear 'layer' requires an identifier")
                    if exp_layer is not None:
                        raise _perr(lineno, "invalid-patch-syntax", "duplicate 'layer' on deform_clear")
                    exp_layer = toks[t_idx + 1]
                    t_idx += 2
                elif tk == "segment":
                    if t_idx + 1 >= len(toks):
                        raise _perr(lineno, "invalid-patch-syntax", "deform_clear 'segment' requires an identifier")
                    if exp_seg is not None:
                        raise _perr(lineno, "invalid-patch-syntax", "duplicate 'segment' on deform_clear")
                    exp_seg = toks[t_idx + 1]
                    t_idx += 2
                else:
                    raise _perr(lineno, "invalid-patch-syntax", f"unexpected token {tk!r} on deform_clear")
            _check_box(x, y, bw, bh, w, h, lineno, "deform_clear", "rect-out-of-bounds")
            if exp_layer is not None and exp_layer not in lspec.layers_by_id:
                raise _perr(lineno, "unknown-layer-in-patch", f"unknown layer {exp_layer!r}")
            target_seg_idx: Optional[int] = None
            part_for_rec: Optional[str] = None
            if exp_seg is not None:
                if exp_seg not in lspec.segments:
                    raise _perr(lineno, "unknown-reference-id", f"unknown segment {exp_seg!r}")
                sdef_dc = lspec.segments[exp_seg]
                if exp_layer is not None and sdef_dc.layer != exp_layer:
                    raise _perr(
                        lineno,
                        "part-not-on-layer",
                        f"segment {exp_seg!r} is on layer {sdef_dc.layer!r}, not {exp_layer!r}",
                    )
                target_lid = sdef_dc.layer
                target_seg_idx = sdef_dc.index
                part_for_rec = sdef_dc.part
            else:
                target_lid = exp_layer if exp_layer is not None else active_layer
                if target_lid is None:
                    raise _perr(
                        lineno,
                        "unscoped-coord-op-in-multilayer",
                        "'deform_clear' requires active 'layer <id>' or explicit 'layer'/'segment' target",
                    )
            c_dc = st.layer_colors[target_lid]
            s_dc = st.layer_segments[target_lid]
            dc_writes: List[Tuple[int, int, int]] = [
                (px, py, TRANSPARENT)
                for py in range(y, y + bh)
                for px in range(x, x + bw)
                if int(c_dc[py, px]) >= 0 and (target_seg_idx is None or int(s_dc[py, px]) == target_seg_idx)
            ]
            if dc_writes:
                _stage_pixel_local_writes(
                    target_lid,
                    dc_writes,
                    lineno,
                    op_kind="deform_clear",
                    canonical_cmd=cmd,
                    part_override=part_for_rec,
                )
            commands += 1
            continue
        if cmd.startswith("deform_clear"):
            raise _perr(lineno, "invalid-patch-syntax", f"invalid deform_clear syntax {cmd!r}")

        m = _RE_AT.match(cmd)
        if m:
            if active_layer is None:
                raise _perr(lineno, "unscoped-coord-op-in-multilayer", "'at' requires active 'layer <id>' in M2 mode")
            x, y, rest = int(m.group(1)), int(m.group(2)), m.group(3)
            if rest and not rest[0].isspace():
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected trailing tokens on at: {rest!r}")
            flags = rest.strip().split() if rest.strip() else []
            if any(f != "--deform" for f in flags):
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
            rw, rh = len(rows[0]), len(rows)
            for k_r, row in enumerate(rows):
                if len(row) != rw:
                    raise _perr(lineno, "invalid-patch-syntax", f"pasted row {k_r} has length {len(row)}, expected {rw}")
            block = [[_check_color(ch, n_pal, lineno + 1 + k_r, allow_keep=True) for ch in row] for k_r, row in enumerate(rows)]
            _check_box(x, y, rw, rh, w, h, lineno, "pasted block", "rect-out-of-bounds")
            writes = [
                (x + dx_r, y + dy_r, block[dy_r][dx_r])
                for dy_r in range(rh)
                for dx_r in range(rw)
                if block[dy_r][dx_r] >= 0
            ]
            _stage_pixel_local_writes(
                active_layer,
                writes,
                lineno,
                op_kind="at",
                canonical_cmd=cmd,
                local_deform=("--deform" in flags),
            )
            commands += 1
            continue

        m = _RE_REPLACE.match(cmd)
        if m:
            if active_layer is None:
                raise _perr(lineno, "unscoped-coord-op-in-multilayer", "'replace' requires active 'layer <id>' in M2 mode")
            ch_a, ch_b, rest = m.group(1), m.group(2), m.group(3)
            if rest.strip():
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected tokens on replace: {rest!r}")
            ca = _check_color(ch_a, n_pal, lineno)
            cb = _check_color(ch_b, n_pal, lineno)
            if ca == TRANSPARENT:
                raise _perr(lineno, "invalid-patch-syntax", "replace cannot take '.' as source color")
            mask = st.layer_colors[active_layer] == ca
            ys, xs = np.nonzero(mask)
            if cb == TRANSPARENT:
                new_c = st.layer_colors[active_layer].copy()
                new_p = st.layer_parts[active_layer].copy()
                new_s = st.layer_segments[active_layer].copy()
                new_prov = st.layer_prov[active_layer].copy()
                new_orig = st.layer_origin[active_layer].copy()
                affected: Set[str] = set()
                for py, px in zip(ys.tolist(), xs.tolist()):
                    po = int(new_p[py, px])
                    so = int(new_s[py, px])
                    if po >= 0:
                        affected.add(anat.part_names[po])
                        _mark_rot_dirty(anat.part_names[po], so)
                    elif so >= 0:
                        _mark_rot_dirty(seg_idx=so)
                    new_c[py, px] = TRANSPARENT
                    new_p[py, px] = PART_NONE
                    new_s[py, px] = SEG_NONE
                    new_prov[py, px] = PROV_EMPTY
                    new_orig[py, px] = (-1, -1)
                staged_p = dict(st.layer_parts)
                staged_s = dict(st.layer_segments)
                staged_p[active_layer] = new_p
                staged_s[active_layer] = new_s
                for v_name in affected:
                    st.rigid[v_name] = evaluate_m2_rigid_for_part(
                        v_name,
                        v_src=v_name,
                        rigid_pre=st.rigid,
                        direct_non_bijective=False,
                        transforms=st.transforms,
                        sigma=st.sigma,
                        s_canvas=st.s_canvas,
                        layer_parts=staged_p,
                        layer_segs=staged_s,
                        lspec=lspec,
                    )
                st.layer_colors[active_layer] = new_c
                st.layer_parts[active_layer] = new_p
                st.layer_segments[active_layer] = new_s
                st.layer_prov[active_layer] = new_prov
                st.layer_origin[active_layer] = new_orig
            else:
                st.layer_colors[active_layer][mask] = cb
                for py, px in zip(ys.tolist(), xs.tolist()):
                    po = int(st.layer_parts[active_layer][py, px])
                    so = int(st.layer_segments[active_layer][py, px])
                    _mark_rot_dirty(anat.part_names[po] if po >= 0 else None, so if so >= 0 else None)
            if llin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="replace", canonical_cmd=cmd, layer=active_layer, affected_px=int(mask.sum()),
                )
                llin[active_layer].apply_replace_mask(mask, to_transparent=(cb == TRANSPARENT), op_id=oid)
            commands += 1
            continue

        m = _RE_SHIFT.match(cmd)
        if m:
            dx, dy, rest = int(m.group(1)), int(m.group(2)), m.group(3)
            if rest.strip():
                raise _perr(lineno, "invalid-patch-syntax", f"unexpected tokens on shift: {rest!r}")
            if dx == 0 and dy == 0:
                commands += 1
                continue
            # Pre-validate ALL opaque pixels across ALL declared layers (incl. visible=False, R55-20c)
            for ldef in lspec.layers:
                ys, xs = np.nonzero(st.layer_colors[ldef.id] >= 0)
                if len(ys):
                    ok = (ys + dy >= 0) & (ys + dy < h) & (xs + dx >= 0) & (xs + dx < w)
                    if not ok.all():
                        raise _perr(
                            lineno,
                            "move-out-of-bounds",
                            f"shift {dx},{dy} pushes layer {ldef.id!r} opaque pixels off the canvas",
                        )
            new_lc: Dict[str, np.ndarray] = {}
            new_lp: Dict[str, np.ndarray] = {}
            new_ls: Dict[str, np.ndarray] = {}
            new_lprov: Dict[str, np.ndarray] = {}
            new_lorig: Dict[str, np.ndarray] = {}
            for ldef in lspec.layers:
                lid = ldef.id
                c0 = st.layer_colors[lid]
                ys, xs = np.nonzero(c0 >= 0)
                nc = np.full((h, w), TRANSPARENT, dtype=np.int16)
                np_arr = np.full((h, w), PART_NONE, dtype=np.int16)
                ns = np.full((h, w), SEG_NONE, dtype=np.int16)
                nprov = np.full((h, w), PROV_EMPTY, dtype=np.uint8)
                norig = np.full((h, w, 2), -1, dtype=np.int32)
                if len(ys):
                    nys, nxs = ys + dy, xs + dx
                    nc[nys, nxs] = c0[ys, xs]
                    np_arr[nys, nxs] = st.layer_parts[lid][ys, xs]
                    ns[nys, nxs] = st.layer_segments[lid][ys, xs]
                    nprov[nys, nxs] = PROV_DISPLACED
                    norig[nys, nxs] = st.layer_origin[lid][ys, xs]
                new_lc[lid] = nc
                new_lp[lid] = np_arr
                new_ls[lid] = ns
                new_lprov[lid] = nprov
                new_lorig[lid] = norig
            pre_op_by_layer = {ld.id: (st.layer_colors[ld.id] >= 0) for ld in lspec.layers} if llin is not None else None
            st.layer_colors = new_lc
            st.layer_parts = new_lp
            st.layer_segments = new_ls
            st.layer_prov = new_lprov
            st.layer_origin = new_lorig
            st.transforms = {k: tr.translate(dx, dy) for k, tr in st.transforms.items()}
            st.rotations = {k: rec.translate(dx, dy) for k, rec in st.rotations.items()}
            if llin is not None and op_table is not None and pre_op_by_layer is not None:
                tot = sum(int(m_l.sum()) for m_l in pre_op_by_layer.values())
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="shift", canonical_cmd=cmd, dx=dx, dy=dy, affected_px=tot,
                )
                for ld in lspec.layers:
                    llin[ld.id].apply_shift(dx, dy, oid, pre_op_by_layer[ld.id])
            commands += 1
            continue

        m = _RE_FLIP.match(cmd)
        if m:
            if m.group(1).strip():
                raise _perr(lineno, "invalid-patch-syntax", "unexpected tokens on 'flip x'")
            if lspec.flip_x_policy == "forbidden":
                raise _perr(lineno, "flip-x-forbidden-by-layers", "'flip x' is forbidden by layers.json flip_x_policy='forbidden'")
            # Build mirror LUTs
            part_lut = np.array([anat.part_to_idx[anat.mirror_name(p)] for p in anat.part_names], dtype=np.int16)
            seg_lut = np.array([lspec.segment_to_idx[lspec.mirror_seg_name(s)] for s in lspec.segment_names], dtype=np.int16)

            new_lc: Dict[str, np.ndarray] = {}
            new_lp: Dict[str, np.ndarray] = {}
            new_ls: Dict[str, np.ndarray] = {}
            new_lprov: Dict[str, np.ndarray] = {}
            new_lorig: Dict[str, np.ndarray] = {}
            for ldef in lspec.layers:
                lid = ldef.id
                nc = st.layer_colors[lid][:, ::-1].copy()
                mp = st.layer_parts[lid][:, ::-1].copy()
                ms = st.layer_segments[lid][:, ::-1].copy()
                np_arr = np.where(mp >= 0, part_lut[np.maximum(0, mp)], mp).astype(np.int16)
                ns = np.where(ms >= 0, seg_lut[np.maximum(0, ms)], ms).astype(np.int16)
                new_lc[lid] = nc
                new_lp[lid] = np_arr
                new_ls[lid] = ns
                new_lprov[lid] = np.where(nc >= 0, PROV_DISPLACED, PROV_EMPTY).astype(np.uint8)
                new_lorig[lid] = st.layer_origin[lid][:, ::-1, :].copy()

            new_T: Dict[str, Affine2D] = {}
            new_sigma: Dict[str, str] = {}
            new_rigid: Dict[str, bool] = {}
            new_sc = -st.s_canvas
            for pname in anat.part_names:
                src_p = anat.mirror_name(pname)
                new_T[pname] = st.transforms[src_p].flip_x(w)
                new_sigma[pname] = st.sigma[src_p]
            for pname in anat.part_names:
                src_p = anat.mirror_name(pname)
                new_rigid[pname] = evaluate_m2_rigid_for_part(
                    pname,
                    v_src=src_p,
                    rigid_pre=st.rigid,
                    direct_non_bijective=False,
                    transforms=new_T,
                    sigma=new_sigma,
                    s_canvas=new_sc,
                    layer_parts=new_lp,
                    layer_segs=new_ls,
                    lspec=lspec,
                )

            new_rot: Dict[str, Any] = {}
            for pname in anat.part_names:
                src_p = anat.mirror_name(pname)
                if src_p in st.rotations:
                    new_rot[pname] = st.rotations[src_p].flip_x(w, seg_lut=seg_lut)
            for sname in lspec.segment_names:
                src_s = lspec.mirror_seg_name(sname)
                src_key = _m2_seg_rot_key(src_s, anat)
                if src_key in st.rotations:
                    dst_key = _m2_seg_rot_key(sname, anat)
                    new_rot[dst_key] = st.rotations[src_key].flip_x(w, seg_lut=seg_lut)

            st.layer_colors = new_lc
            st.layer_parts = new_lp
            st.layer_segments = new_ls
            st.layer_prov = new_lprov
            st.layer_origin = new_lorig
            st.transforms = new_T
            st.sigma = new_sigma
            st.rigid = new_rigid
            st.s_canvas = new_sc
            st.rotations = new_rot
            if llin is not None and op_table is not None:
                tot = sum(int((new_lc[ld.id] >= 0).sum()) for ld in lspec.layers)
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="flip_x", canonical_cmd=cmd, affected_px=tot,
                )
                for ld in lspec.layers:
                    llin[ld.id].apply_flip_x(oid, new_lc[ld.id] >= 0)
            commands += 1
            continue

        m = _RE_MOVE.match(cmd)
        if m:
            if active_layer is None:
                raise _perr(lineno, "unscoped-coord-op-in-multilayer", "'move' requires active 'layer <id>' in M2 mode")
            x, y, bw, bh, dx, dy = (int(v) for v in m.groups()[:6])
            flags = m.group(7).strip().split() if m.group(7).strip() else []
            if any(f != "--over" for f in flags):
                raise _perr(lineno, "invalid-patch-syntax", f"invalid flags on move: {flags!r}")
            over = "--over" in flags
            _check_box(x, y, bw, bh, w, h, lineno, "move source", "rect-out-of-bounds")
            if dx == 0 and dy == 0:
                commands += 1
                continue
            _check_box(x + dx, y + dy, bw, bh, w, h, lineno, "move destination", "move-out-of-bounds")

            c_l = st.layer_colors[active_layer]
            p_l = st.layer_parts[active_layer]
            s_l = st.layer_segments[active_layer]
            o_l = st.layer_origin[active_layer]
            lifted: List[Tuple[int, int, int, int, int, int, int]] = []
            owners_moved: Set[int] = set()
            for sy in range(y, y + bh):
                for sx in range(x, x + bw):
                    cv = int(c_l[sy, sx])
                    if cv >= 0:
                        pv = int(p_l[sy, sx])
                        sv = int(s_l[sy, sx])
                        ox, oy = int(o_l[sy, sx, 0]), int(o_l[sy, sx, 1])
                        lifted.append((sx, sy, cv, pv, sv, ox, oy))
                        if pv >= 0:
                            owners_moved.add(pv)
            if not lifted:
                commands += 1
                continue
            lifted_src = {(sx, sy) for sx, sy, *_ in lifted}
            for sx, sy, *_ in lifted:
                tx, ty = sx + dx, sy + dy
                if (tx, ty) not in lifted_src and int(c_l[ty, tx]) >= 0 and not over:
                    raise _perr(lineno, "move-collision", f"move destination ({tx},{ty}) on {active_layer!r} occupied; pass --over")

            whole_part: Dict[int, bool] = {}
            for pidx in owners_moved:
                total_all = sum(int((st.layer_parts[ld.id] == pidx).sum()) for ld in lspec.layers)
                moved_cnt = sum(1 for _, _, _, pi, *_ in lifted if pi == pidx)
                whole_part[pidx] = moved_cnt == total_all

            new_c = c_l.copy()
            new_p = p_l.copy()
            new_s = s_l.copy()
            new_prov = st.layer_prov[active_layer].copy()
            new_orig = o_l.copy()
            for sx, sy, *_ in lifted:
                new_c[sy, sx] = TRANSPARENT
                new_p[sy, sx] = PART_NONE
                new_s[sy, sx] = SEG_NONE
                new_prov[sy, sx] = PROV_EMPTY
                new_orig[sy, sx] = (-1, -1)

            displaced_parts: Set[str] = set()
            displaced_segs: Set[int] = set()
            self_collision: Set[str] = set()
            for sx, sy, cv, pv, sv, ox, oy in lifted:
                tx, ty = sx + dx, sy + dy
                p_old = int(new_p[ty, tx])
                s_old = int(new_s[ty, tx])
                if int(new_c[ty, tx]) >= 0 and p_old >= 0:
                    if p_old != pv:
                        displaced_parts.add(anat.part_names[p_old])
                    elif pv >= 0:
                        self_collision.add(anat.part_names[pv])
                if int(new_c[ty, tx]) >= 0 and s_old >= 0 and s_old != sv:
                    displaced_segs.add(s_old)
                new_c[ty, tx] = cv
                new_p[ty, tx] = pv
                new_s[ty, tx] = sv
                new_prov[ty, tx] = PROV_DISPLACED
                new_orig[ty, tx] = (ox, oy)

            new_T = dict(st.transforms)
            direct_non_bij: Set[str] = set(self_collision)
            moved_names: Set[str] = set()
            for pidx in owners_moved:
                pname = anat.part_names[pidx]
                moved_names.add(pname)
                if whole_part[pidx]:
                    new_T[pname] = new_T[pname].translate(dx, dy)
                else:
                    direct_non_bij.add(pname)
                    if anat.parts[pname].is_attachment_unit:
                        st.patch_warnings.append(
                            {
                                "level": "warn",
                                "code": "split-part-move",
                                "frame": cur_frame_id,
                                "coords": [(sx, sy) for sx, sy, _, pi, *_ in lifted if pi == pidx],
                                "message": f"frame ({cur_frame_id}) line {lineno}: partial raw `move` split attachment unit {pname!r}.",
                            }
                        )

            staged_p = dict(st.layer_parts)
            staged_s = dict(st.layer_segments)
            staged_p[active_layer] = new_p
            staged_s[active_layer] = new_s
            new_rigid = dict(st.rigid)
            for v_name in moved_names | displaced_parts:
                new_rigid[v_name] = evaluate_m2_rigid_for_part(
                    v_name,
                    v_src=v_name,
                    rigid_pre=st.rigid,
                    direct_non_bijective=(v_name in direct_non_bij),
                    transforms=new_T,
                    sigma=st.sigma,
                    s_canvas=st.s_canvas,
                    layer_parts=staged_p,
                    layer_segs=staged_s,
                    lspec=lspec,
                )

            st.layer_colors[active_layer] = new_c
            st.layer_parts[active_layer] = new_p
            st.layer_segments[active_layer] = new_s
            st.layer_prov[active_layer] = new_prov
            st.layer_origin[active_layer] = new_orig
            st.transforms = new_T
            st.rigid = new_rigid
            for v_name in moved_names | displaced_parts:
                is_clean_rigid = v_name in moved_names and v_name not in direct_non_bij and new_rigid[v_name]
                if v_name in st.rotations:
                    if is_clean_rigid:
                        st.rotations[v_name] = st.rotations[v_name].translate(dx, dy)
                    else:
                        st.rotations[v_name].canonical_base_dirty = True
                for sdef_m in lspec.segments.values():
                    if sdef_m.part == v_name:
                        skey = _m2_seg_rot_key(sdef_m.id, anat)
                        if skey in st.rotations:
                            if is_clean_rigid:
                                st.rotations[skey] = st.rotations[skey].translate(dx, dy)
                            else:
                                st.rotations[skey].canonical_base_dirty = True
            for ds in displaced_segs:
                _mark_rot_dirty(seg_idx=ds)
            if llin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="move", canonical_cmd=cmd, layer=active_layer, dx=dx, dy=dy, affected_px=len(lifted),
                )
                llin[active_layer].apply_move_cells([(sx, sy) for sx, sy, *_ in lifted], dx, dy, oid)
            commands += 1
            continue

        m = _RE_COPY.match(cmd)
        if m:
            if active_layer is None:
                raise _perr(lineno, "unscoped-coord-op-in-multilayer", "'copy' requires active 'layer <id>' in M2 mode")
            x, y, bw, bh, x2, y2 = (int(v) for v in m.groups()[:6])
            rest_toks = m.group(7).strip().split() if m.group(7).strip() else []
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

            c_l = st.layer_colors[active_layer]
            p_l = st.layer_parts[active_layer]
            src_cells: List[Tuple[int, int, int, int]] = []
            s_owners: Set[int] = set()
            for ry_r in range(bh):
                for rx_r in range(bw):
                    cv = int(c_l[y + ry_r, x + rx_r])
                    if cv >= 0:
                        pv = int(p_l[y + ry_r, x + rx_r])
                        src_cells.append((rx_r, ry_r, cv, pv))
                        s_owners.add(pv)

            def _part_exists_any_layer(p_idx: int) -> bool:
                return any((st.layer_parts[ld.id] == p_idx).any() for ld in lspec.layers)

            tname: Optional[str] = None
            if as_part is not None:
                if as_part not in anat.part_to_idx:
                    raise _perr(lineno, "unknown-part-in-patch", f"unknown part {as_part!r} in copy")
                tname = as_part
            elif active_own is not None:
                tname = active_own
            else:
                if not src_cells:
                    commands += 1
                    continue
                if len(s_owners) > 1 or PART_UNKNOWN in s_owners:
                    raise _perr(lineno, "ambiguous-multipart-copy", "copy source spans multiple/UNKNOWN parts")
                tname = anat.part_names[next(iter(s_owners))]
                if anat.parts[tname].is_attachment_unit:
                    raise _perr(lineno, "duplicate-attachment-copy", f"cannot duplicate attachment unit {tname!r}")

            assert tname is not None
            t_idx = anat.part_to_idx[tname]
            t_seg = _resolve_target_seg_for_layer(tname, active_layer, active_allow_reserve, lineno)
            if anat.parts[tname].is_attachment_unit and _part_exists_any_layer(t_idx):
                raise _perr(lineno, "duplicate-attachment-copy", f"cannot copy into existing attachment unit {tname!r}")
            if not src_cells:
                commands += 1
                continue

            for rx_r, ry_r, _cv, _pi in src_cells:
                dx_t, dy_t = x2 + rx_r, y2 + ry_r
                if int(c_l[dy_t, dx_t]) >= 0 and not over:
                    raise _perr(lineno, "copy-collision", f"copy destination ({dx_t},{dy_t}) occupied; pass --over")

            new_c = c_l.copy()
            new_p = p_l.copy()
            new_s = st.layer_segments[active_layer].copy()
            new_prov = st.layer_prov[active_layer].copy()
            new_orig = st.layer_origin[active_layer].copy()
            displaced_parts: Set[str] = set()
            for rx_r, ry_r, cv, _pi in src_cells:
                dx_t, dy_t = x2 + rx_r, y2 + ry_r
                p_old = int(new_p[dy_t, dx_t])
                if int(new_c[dy_t, dx_t]) >= 0 and p_old >= 0 and p_old != t_idx:
                    displaced_parts.add(anat.part_names[p_old])
                new_c[dy_t, dx_t] = cv
                new_p[dy_t, dx_t] = t_idx
                new_s[dy_t, dx_t] = t_seg.index
                new_prov[dy_t, dx_t] = PROV_NEWLY_PAINTED
                new_orig[dy_t, dx_t] = (-1, -1)

            staged_p = dict(st.layer_parts)
            staged_s = dict(st.layer_segments)
            staged_p[active_layer] = new_p
            staged_s[active_layer] = new_s
            new_rigid = dict(st.rigid)
            new_rigid[tname] = False
            for v_name in displaced_parts:
                new_rigid[v_name] = evaluate_m2_rigid_for_part(
                    v_name,
                    v_src=v_name,
                    rigid_pre=st.rigid,
                    direct_non_bijective=False,
                    transforms=st.transforms,
                    sigma=st.sigma,
                    s_canvas=st.s_canvas,
                    layer_parts=staged_p,
                    layer_segs=staged_s,
                    lspec=lspec,
                )

            st.layer_colors[active_layer] = new_c
            st.layer_parts[active_layer] = new_p
            st.layer_segments[active_layer] = new_s
            st.layer_prov[active_layer] = new_prov
            st.layer_origin[active_layer] = new_orig
            st.rigid = new_rigid
            _mark_rot_dirty(tname, t_seg.index)
            for v_name in displaced_parts:
                _mark_rot_dirty(v_name)
            if llin is not None and op_table is not None:
                pairs = [(x + rx_r, y + ry_r, x2 + rx_r, y2 + ry_r, t_idx) for rx_r, ry_r, _cv, _pi in src_cells]
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="copy", canonical_cmd=cmd, layer=active_layer, part=tname, affected_px=len(pairs),
                )
                llin[active_layer].apply_copy_cells(pairs, oid, layer_idx=layer_idx_by_id[active_layer])
            commands += 1
            continue

        m = _RE_MOVE_PART.match(cmd)
        if m:
            root_part, dx, dy = m.group(1), int(m.group(2)), int(m.group(3))
            flags = m.group(4).strip().split() if m.group(4).strip() else []
            if root_part not in anat.part_to_idx:
                raise _perr(lineno, "unknown-part-in-patch", f"unknown part {root_part!r}")
            valid_mp = {"--with-children", "--self-only", "--over", "--under"}
            if set(flags) - valid_mp:
                raise _perr(lineno, "invalid-patch-syntax", f"unknown flags on move_part: {sorted(set(flags) - valid_mp)}")
            has_wc = "--with-children" in flags
            has_so = "--self-only" in flags
            if has_wc == has_so:
                raise _perr(lineno, "invalid-patch-syntax", "move_part requires exactly one of --with-children or --self-only")
            over = "--over" in flags
            under = "--under" in flags
            if over and under:
                raise _perr(lineno, "invalid-patch-syntax", "--over and --under are mutually exclusive on move_part")
            if dx == 0 and dy == 0:
                commands += 1
                continue

            # Step 1: Compute lifted layer-tagged pixels across ALL declared layers (visible=True AND False, R55-F3)
            lifted_by_part: Dict[str, Set[Tuple[str, int, int]]] = {}

            def _gather_m2(pid: str, direct_target: bool) -> None:
                pidx = anat.part_to_idx[pid]
                all_nodes: Set[Tuple[str, int, int]] = set()
                vis_nodes: Set[Tuple[str, int, int]] = set()
                inv_nodes_by_layer: Dict[str, Set[Tuple[int, int]]] = {}
                for ldef in lspec.layers:
                    ys, xs = np.nonzero(st.layer_parts[ldef.id] == pidx)
                    if not len(ys):
                        continue
                    pts = {(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())}
                    for px, py in pts:
                        all_nodes.add((ldef.id, px, py))
                    if ldef.visible:
                        for px, py in pts:
                            vis_nodes.add((ldef.id, px, py))
                    else:
                        inv_nodes_by_layer[ldef.id] = pts

                if not all_nodes:
                    lifted: Set[Tuple[str, int, int]] = set()
                elif direct_target:
                    lifted = set(all_nodes)
                else:
                    canon_c = st.sigma[pid]
                    j0 = anat.joint_by_child.get(canon_c)
                    if j0 is None or j0.pin_policy.mode == "none" or not _match_frame(j0.pin_policy.frames, cur_frame_id, False):
                        lifted = set(all_nodes)
                    elif j0.pin_policy.mode == "whole_unit":
                        lifted = set()
                    else:  # tip_contact using depth-unshielded G_F on L_vis + per-layer on L_inv
                        ar = j0.pin_policy.anchor_region
                        assert ar is not None
                        ax, ay, aw, ah = (w - (ar[0] + ar[2]), ar[1], ar[2], ar[3]) if st.s_canvas == -1 else ar
                        lifted = set()
                        if vis_nodes:
                            for comp in components_g_k(vis_nodes, pidx, anat.parts[pid].connectivity, st.layer_colors, st.layer_parts, lspec, z_override=st.layer_z_override):
                                if not any(ax <= px < ax + aw and ay <= py < ay + ah for _l, px, py in comp):
                                    lifted.update(comp)
                        for inv_lid, pts in inv_nodes_by_layer.items():
                            inv_m = np.zeros((h, w), dtype=bool)
                            for px, py in pts:
                                inv_m[py, px] = True
                            for comp in connected_components_mask(inv_m, anat.parts[pid].connectivity):
                                if not any(ax <= px < ax + aw and ay <= py < ay + ah for px, py in comp):
                                    lifted.update((inv_lid, px, py) for px, py in comp)
                if lifted:
                    lifted_by_part[pid] = lifted
                if has_wc and (direct_target or lifted):
                    for ch in anat.children_by_part.get(pid, ()):
                        _gather_m2(ch, direct_target=False)

            _gather_m2(root_part, direct_target=True)
            all_lifted: Set[Tuple[str, int, int]] = set()
            for pts in lifted_by_part.values():
                all_lifted |= pts
            if not all_lifted:
                commands += 1
                continue

            # Step 2: Check ALL destination bounds across all layers
            for lid, px, py in all_lifted:
                tx, ty = px + dx, py + dy
                if not (0 <= tx < w and 0 <= ty < h):
                    raise _perr(lineno, "move-out-of-bounds", f"move_part destination ({tx},{ty}) on layer {lid!r} outside canvas")

            # Step 3: Check SAME-LAYER non-lifted collisions before mutating anything
            if not over and not under:
                for lid, px, py in all_lifted:
                    tx, ty = px + dx, py + dy
                    if (lid, tx, ty) not in all_lifted and int(st.layer_colors[lid][ty, tx]) >= 0:
                        raise _perr(
                            lineno,
                            "move-part-collision",
                            f"move_part destination ({tx},{ty}) on layer {lid!r} occupied; pass --over or --under",
                        )

            total_px_pre = {
                pid: sum(int((st.layer_parts[ld.id] == anat.part_to_idx[pid]).sum()) for ld in lspec.layers)
                for pid in lifted_by_part
            }
            snapshot = {
                (lid, px, py): (
                    int(st.layer_colors[lid][py, px]),
                    int(st.layer_parts[lid][py, px]),
                    int(st.layer_segments[lid][py, px]),
                    int(st.layer_origin[lid][py, px, 0]),
                    int(st.layer_origin[lid][py, px, 1]),
                )
                for (lid, px, py) in all_lifted
            }

            new_lc = {lid: arr.copy() for lid, arr in st.layer_colors.items()}
            new_lp = {lid: arr.copy() for lid, arr in st.layer_parts.items()}
            new_ls = {lid: arr.copy() for lid, arr in st.layer_segments.items()}
            new_lprov = {lid: arr.copy() for lid, arr in st.layer_prov.items()}
            new_lorig = {lid: arr.copy() for lid, arr in st.layer_origin.items()}

            for lid, px, py in all_lifted:
                new_lc[lid][py, px] = TRANSPARENT
                new_lp[lid][py, px] = PART_NONE
                new_ls[lid][py, px] = SEG_NONE
                new_lprov[lid][py, px] = PROV_EMPTY
                new_lorig[lid][py, px] = (-1, -1)

            written_count = {pid: 0 for pid in lifted_by_part}
            skipped_count = {pid: 0 for pid in lifted_by_part}
            self_collision = {pid: False for pid in lifted_by_part}
            displaced_parts: Set[str] = set()
            displaced_segs: Set[int] = set()

            written_by_layer: Dict[str, List[Tuple[int, int]]] = {}
            lifted_by_layer: Dict[str, List[Tuple[int, int]]] = {}
            for lid_l, px_l, py_l in all_lifted:
                lifted_by_layer.setdefault(lid_l, []).append((px_l, py_l))

            for pid, pts in lifted_by_part.items():
                pidx = anat.part_to_idx[pid]
                for lid, px, py in pts:
                    tx, ty = px + dx, py + dy
                    cv, _, sv, ox, oy = snapshot[(lid, px, py)]
                    c_dest = int(new_lc[lid][ty, tx])
                    p_dest = int(new_lp[lid][ty, tx])
                    s_dest = int(new_ls[lid][ty, tx])
                    if c_dest >= 0:
                        if under:
                            skipped_count[pid] += 1
                            if p_dest == pidx:
                                self_collision[pid] = True
                            continue
                        # over
                        if p_dest >= 0:
                            if p_dest == pidx:
                                self_collision[pid] = True
                            else:
                                displaced_parts.add(anat.part_names[p_dest])
                        if s_dest >= 0 and s_dest != sv:
                            displaced_segs.add(s_dest)
                    new_lc[lid][ty, tx] = cv
                    new_lp[lid][ty, tx] = pidx
                    new_ls[lid][ty, tx] = sv
                    new_lprov[lid][ty, tx] = PROV_DISPLACED
                    new_lorig[lid][ty, tx] = (ox, oy)
                    written_count[pid] += 1
                    written_by_layer.setdefault(lid, []).append((px, py))

            new_T = dict(st.transforms)
            direct_non_bij: Set[str] = set()
            for pid, pts in lifted_by_part.items():
                full_lift = len(pts) == total_px_pre[pid]
                if full_lift:
                    if written_count[pid] >= 1:
                        new_T[pid] = new_T[pid].translate(dx, dy)
                    if skipped_count[pid] > 0 or self_collision[pid]:
                        direct_non_bij.add(pid)
                else:
                    direct_non_bij.add(pid)

            new_rigid = dict(st.rigid)
            for v_name in set(lifted_by_part.keys()) | displaced_parts:
                new_rigid[v_name] = evaluate_m2_rigid_for_part(
                    v_name,
                    v_src=v_name,
                    rigid_pre=st.rigid,
                    direct_non_bijective=(v_name in direct_non_bij),
                    transforms=new_T,
                    sigma=st.sigma,
                    s_canvas=st.s_canvas,
                    layer_parts=new_lp,
                    layer_segs=new_ls,
                    lspec=lspec,
                )

            st.layer_colors = new_lc
            st.layer_parts = new_lp
            st.layer_segments = new_ls
            st.layer_prov = new_lprov
            st.layer_origin = new_lorig
            st.transforms = new_T
            st.rigid = new_rigid
            for pid, pts in lifted_by_part.items():
                is_clean_rigid = len(pts) == total_px_pre[pid] and skipped_count[pid] == 0 and not self_collision[pid]
                if pid in st.rotations:
                    if is_clean_rigid:
                        st.rotations[pid] = st.rotations[pid].translate(dx, dy)
                    else:
                        st.rotations[pid].canonical_base_dirty = True
                for sdef_m in lspec.segments.values():
                    if sdef_m.part == pid:
                        skey = _m2_seg_rot_key(sdef_m.id, anat)
                        if skey in st.rotations:
                            if is_clean_rigid:
                                st.rotations[skey] = st.rotations[skey].translate(dx, dy)
                            else:
                                st.rotations[skey].canonical_base_dirty = True
            for dp in displaced_parts:
                _mark_rot_dirty(dp)
                for sdef_m in lspec.segments.values():
                    if sdef_m.part == dp:
                        _mark_rot_dirty(seg_idx=sdef_m.index)
            for ds in displaced_segs:
                _mark_rot_dirty(seg_idx=ds)
            if llin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="move_part", canonical_cmd=cmd, part=root_part, dx=dx, dy=dy,
                    affected_px=sum(len(v) for v in written_by_layer.values()),
                )
                for lid_m, src_pts in lifted_by_layer.items():
                    llin[lid_m].apply_move_cells(src_pts, dx, dy, oid, written_src=written_by_layer.get(lid_m, []))
            commands += 1
            continue

        m = _RE_MOVE_SEG.match(cmd)
        if m:
            seg_id, dx, dy = m.group(1), int(m.group(2)), int(m.group(3))
            flags = m.group(4).strip().split() if m.group(4).strip() else []
            if seg_id not in lspec.segments:
                raise _perr(lineno, "unknown-segment-in-patch", f"unknown segment {seg_id!r}")
            valid_ms = {"--over", "--under"}
            if set(flags) - valid_ms:
                raise _perr(lineno, "invalid-patch-syntax", f"unknown flags on move_segment: {sorted(set(flags) - valid_ms)}")
            over = "--over" in flags
            under = "--under" in flags
            if over and under:
                raise _perr(lineno, "invalid-patch-syntax", "--over and --under are mutually exclusive on move_segment")
            if dx == 0 and dy == 0:
                commands += 1
                continue

            sdef = lspec.segments[seg_id]
            lid = sdef.layer
            pname = sdef.part
            pidx = sdef.part_idx
            lifted_ys, lifted_xs = np.nonzero(st.layer_segments[lid] == sdef.index)
            lifted = [(int(px), int(py)) for py, px in zip(lifted_ys.tolist(), lifted_xs.tolist())]
            if not lifted:
                commands += 1
                continue

            # Step 2: Check ALL destinations
            for px, py in lifted:
                tx, ty = px + dx, py + dy
                if not (0 <= tx < w and 0 <= ty < h):
                    raise _perr(lineno, "move-out-of-bounds", f"move_segment destination ({tx},{ty}) outside canvas")

            # Step 3: Same-layer collision check
            lifted_set = set(lifted)
            if not over and not under:
                for px, py in lifted:
                    tx, ty = px + dx, py + dy
                    if (tx, ty) not in lifted_set and int(st.layer_colors[lid][ty, tx]) >= 0:
                        raise _perr(
                            lineno,
                            "move-segment-collision",
                            f"move_segment destination ({tx},{ty}) on {lid!r} occupied; pass --over or --under",
                        )

            total_part_all_layers = sum(int((st.layer_parts[ld.id] == pidx).sum()) for ld in lspec.layers)
            owns_all_part = len(lifted) == total_part_all_layers

            snapshot = {
                (px, py): (
                    int(st.layer_colors[lid][py, px]),
                    int(st.layer_parts[lid][py, px]),
                    int(st.layer_segments[lid][py, px]),
                    int(st.layer_origin[lid][py, px, 0]),
                    int(st.layer_origin[lid][py, px, 1]),
                )
                for px, py in lifted
            }
            new_c = st.layer_colors[lid].copy()
            new_p = st.layer_parts[lid].copy()
            new_s = st.layer_segments[lid].copy()
            new_prov = st.layer_prov[lid].copy()
            new_orig = st.layer_origin[lid].copy()

            for px, py in lifted:
                new_c[py, px] = TRANSPARENT
                new_p[py, px] = PART_NONE
                new_s[py, px] = SEG_NONE
                new_prov[py, px] = PROV_EMPTY
                new_orig[py, px] = (-1, -1)

            written_cnt = 0
            skipped_cnt = 0
            self_coll = False
            displaced_parts: Set[str] = set()
            displaced_segs: Set[int] = set()
            written_seg_src: List[Tuple[int, int]] = []
            for px, py in lifted:
                tx, ty = px + dx, py + dy
                cv, pv, sv, ox, oy = snapshot[(px, py)]
                c_dest = int(new_c[ty, tx])
                p_dest = int(new_p[ty, tx])
                s_dest = int(new_s[ty, tx])
                if c_dest >= 0:
                    if under:
                        skipped_cnt += 1
                        if p_dest == pidx:
                            self_coll = True
                        continue
                    if p_dest >= 0:
                        if p_dest == pidx:
                            self_coll = True
                        else:
                            displaced_parts.add(anat.part_names[p_dest])
                    if s_dest >= 0 and s_dest != sv:
                        displaced_segs.add(s_dest)
                new_c[ty, tx] = cv
                new_p[ty, tx] = pv
                new_s[ty, tx] = sv
                new_prov[ty, tx] = PROV_DISPLACED
                new_orig[ty, tx] = (ox, oy)
                written_cnt += 1
                written_seg_src.append((px, py))

            new_T = dict(st.transforms)
            direct_non_bij: Set[str] = set()
            if owns_all_part:
                if written_cnt >= 1:
                    new_T[pname] = new_T[pname].translate(dx, dy)
                if skipped_cnt > 0 or self_coll:
                    direct_non_bij.add(pname)
            else:
                direct_non_bij.add(pname)

            staged_p = dict(st.layer_parts)
            staged_s = dict(st.layer_segments)
            staged_p[lid] = new_p
            staged_s[lid] = new_s
            new_rigid = dict(st.rigid)
            for v_name in {pname} | displaced_parts:
                new_rigid[v_name] = evaluate_m2_rigid_for_part(
                    v_name,
                    v_src=v_name,
                    rigid_pre=st.rigid,
                    direct_non_bijective=(v_name in direct_non_bij),
                    transforms=new_T,
                    sigma=st.sigma,
                    s_canvas=st.s_canvas,
                    layer_parts=staged_p,
                    layer_segs=staged_s,
                    lspec=lspec,
                )

            st.layer_colors[lid] = new_c
            st.layer_parts[lid] = new_p
            st.layer_segments[lid] = new_s
            st.layer_prov[lid] = new_prov
            st.layer_origin[lid] = new_orig
            st.transforms = new_T
            st.rigid = new_rigid
            _mark_rot_dirty(seg_idx=sdef.index)
            if owns_all_part and pname in st.rotations:
                if skipped_cnt == 0 and not self_coll:
                    st.rotations[pname] = st.rotations[pname].translate(dx, dy)
                else:
                    st.rotations[pname].canonical_base_dirty = True
            for dp in displaced_parts:
                _mark_rot_dirty(dp)
                for sdef_m in lspec.segments.values():
                    if sdef_m.part == dp:
                        _mark_rot_dirty(seg_idx=sdef_m.index)
            for ds in displaced_segs:
                _mark_rot_dirty(seg_idx=ds)
            if llin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=cur_frame_id, source_file=source_file, line_no=lineno,
                    op_kind="move_segment", canonical_cmd=cmd, layer=lid, part=pname, dx=dx, dy=dy,
                    affected_px=len(written_seg_src),
                )
                llin[lid].apply_move_cells(lifted, dx, dy, oid, written_src=written_seg_src)
            commands += 1
            continue

        m_rp = _RE_ROTATE_PART.match(cmd)
        m_rs = _RE_ROTATE_SEG.match(cmd) if m_rp is None else None
        if m_rp is not None or m_rs is not None:
            from .provenance import LINEAGE_EMPTY, LINEAGE_LOCAL_DEFORM, LINEAGE_PATCH_PAINT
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

            is_part_op = m_rp is not None
            target_id = (m_rp if m_rp is not None else m_rs).group(1)  # type: ignore[union-attr]
            deg = float((m_rp if m_rp is not None else m_rs).group(2))  # type: ignore[union-attr]
            suffix = (m_rp if m_rp is not None else m_rs).group(3)  # type: ignore[union-attr]

            if is_part_op:
                if target_id not in anat.part_to_idx:
                    raise _perr(lineno, "unknown-part-in-patch", f"unknown part {target_id!r}")
                around_xy, pivot_joint, wc_opt, over, under, rot_method = parse_rotate_cmd_suffix(
                    suffix, lineno, allow_children_flags=True, include_method=True
                )
                has_wc = bool(wc_opt)
                root_part = target_id
                seg_only_def: Optional[SegmentDef] = None
            else:
                if target_id not in lspec.segments:
                    raise _perr(lineno, "unknown-segment-in-patch", f"unknown segment {target_id!r}")
                around_xy, pivot_joint, _wc_opt, over, under, rot_method = parse_rotate_cmd_suffix(
                    suffix, lineno, allow_children_flags=False, include_method=True
                )
                has_wc = False
                seg_only_def = lspec.segments[target_id]
                root_part = seg_only_def.part

            if pivot_joint is not None and pivot_joint not in anat.joints:
                raise _perr(lineno, "unknown-joint-in-patch", f"unknown joint {pivot_joint!r}")
            if abs(deg) <= 1e-9:
                commands += 1
                continue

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
                    if seg_only_def is not None:
                        rmask = st.layer_segments[seg_only_def.layer] == seg_only_def.index
                    else:
                        rmask = np.zeros((h, w), dtype=bool)
                        pidx_r = anat.part_to_idx[root_part]
                        for ld in lspec.layers:
                            rmask |= st.layer_parts[ld.id] == pidx_r
                    if rmask.any():
                        rys, rxs = np.nonzero(rmask)
                        pivot_xy = (float(rxs.mean()), float(rys.mean()))
                    else:
                        pivot_xy = (w / 2.0 - 0.5, h / 2.0 - 0.5)

            # Build per-target work units: (rot_key, part_name, layer_filter, seg_filter)
            work_units: List[Tuple[str, str, Optional[str], Optional[int]]] = []
            if seg_only_def is not None:
                rot_k = _m2_seg_rot_key(seg_only_def.id, anat)
                work_units.append((rot_k, seg_only_def.part, seg_only_def.layer, seg_only_def.index))
            else:
                def _gather_m2_rot(pid: str, direct_target: bool) -> None:
                    pidx_g = anat.part_to_idx[pid]
                    has_px = any((st.layer_parts[ld.id] == pidx_g).any() for ld in lspec.layers) or (pid in st.rotations)
                    if not direct_target:
                        j_c = anat.joint_by_child.get(st.sigma[pid])
                        if j_c is not None and j_c.pin_policy.mode == "whole_unit" and _match_frame(j_c.pin_policy.frames, cur_frame_id, False):
                            return
                    if has_px:
                        work_units.append((pid, pid, None, None))
                    if has_wc and (direct_target or has_px):
                        for ch in anat.children_by_part.get(pid, ()):
                            _gather_m2_rot(ch, direct_target=False)

                _gather_m2_rot(root_part, direct_target=True)

            if not work_units:
                commands += 1
                continue

            lifted_masks_by_layer: Dict[str, np.ndarray] = {ld.id: np.zeros((h, w), dtype=bool) for ld in lspec.layers}
            for _rk, pid, l_filt, s_filt in work_units:
                pidx = anat.part_to_idx[pid]
                for ld in lspec.layers:
                    if l_filt is not None and ld.id != l_filt:
                        continue
                    if s_filt is not None:
                        lifted_masks_by_layer[ld.id] |= st.layer_segments[ld.id] == s_filt
                    else:
                        lifted_masks_by_layer[ld.id] |= st.layer_parts[ld.id] == pidx

            if not any(m_l.any() for m_l in lifted_masks_by_layer.values()):
                commands += 1
                continue

            non_lifted_by_layer = {
                lid: (st.layer_colors[lid] >= 0) & (~lifted_masks_by_layer[lid])
                for lid in lifted_masks_by_layer
            }
            new_lc = {lid: arr.copy() for lid, arr in st.layer_colors.items()}
            new_lp = {lid: arr.copy() for lid, arr in st.layer_parts.items()}
            new_ls = {lid: arr.copy() for lid, arr in st.layer_segments.items()}
            new_lprov = {lid: arr.copy() for lid, arr in st.layer_prov.items()}
            new_lorig = {lid: arr.copy() for lid, arr in st.layer_origin.items()}
            new_rot = {k: v.copy() for k, v in st.rotations.items()}

            lifted_coords_by_layer: Dict[str, List[Tuple[int, int]]] = {}
            for lid, lm in lifted_masks_by_layer.items():
                if lm.any():
                    lys, lxs = np.nonzero(lm)
                    pts = [(int(px_i), int(py_i)) for py_i, px_i in zip(lys.tolist(), lxs.tolist())]
                    lifted_coords_by_layer[lid] = pts
                    new_lc[lid][lm] = TRANSPARENT
                    new_lp[lid][lm] = PART_NONE
                    new_ls[lid][lm] = SEG_NONE
                    new_lprov[lid][lm] = PROV_EMPTY
                    new_lorig[lid][lm] = (-1, -1)

            lin_map = st.layer_lineage
            rotated_masks_by_part_layer: Dict[Tuple[str, str], np.ndarray] = {}
            lifted_part_set = {pid for _rk, pid, _lf, _sf in work_units}
            affected_parts_eval: Set[str] = set(lifted_part_set)
            displaced_parts_rot: Set[str] = set()
            displaced_segs_rot: Set[int] = set()
            clipped_total = 0
            occluded_total = 0
            written_by_layer: Dict[str, Dict[Tuple[int, int], Tuple[Optional[Tuple[int, int]], int, int]]] = {}
            palette = anat.master_grid.palette

            for rot_k, pid, l_filt, s_filt in work_units:
                pidx = anat.part_to_idx[pid]
                canon_pidx = anat.part_to_idx[st.sigma[pid]]
                target_layers = [l_filt] if l_filt is not None else [ld.id for ld in lspec.layers]

                def _capture_layer_bases() -> Tuple[Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, Optional[np.ndarray]]], np.ndarray, np.ndarray]:
                    lb: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, Optional[np.ndarray]]] = {}
                    u_c = np.full((h, w), TRANSPARENT, dtype=np.int16)
                    u_m = np.zeros((h, w), dtype=bool)
                    for lid in target_layers:
                        cm = (st.layer_segments[lid] == s_filt) if s_filt is not None else (st.layer_parts[lid] == pidx)
                        if not cm.any():
                            continue
                        cc = np.where(cm, st.layer_colors[lid], TRANSPARENT).astype(np.int16)
                        ss = np.where(cm, st.layer_segments[lid], SEG_NONE).astype(np.int16)
                        ro = lin_map[lid].root_origin_xy.copy() if lin_map is not None else None
                        lb[lid] = (cc, cm.copy(), ss, ro)
                        u_c[cm] = cc[cm]
                        u_m |= cm
                    return lb, u_c, u_m

                if rot_k in new_rot:
                    rec = new_rot[rot_k].copy()
                    pivot_changed = (
                        abs(pivot_xy[0] - rec.pivot_xy[0]) > 1e-4
                        or abs(pivot_xy[1] - rec.pivot_xy[1]) > 1e-4
                    )
                    if rec.canonical_base_dirty or pivot_changed or rec.layer_bases is None:
                        lb, u_c, u_m = _capture_layer_bases()
                        rec.layer_bases = lb
                        rec.base_colors = u_c
                        rec.base_mask = u_m
                        rec.base_theta_deg = rec.theta_deg
                        rec.pivot_xy = (float(pivot_xy[0]), float(pivot_xy[1]))
                        rec.canonical_base_dirty = False
                    prev_theta = rec.theta_deg
                    rec.theta_deg = rec.theta_deg + deg
                else:
                    lb, u_c, u_m = _capture_layer_bases()
                    if not lb:
                        continue
                    rec = RotationRecord(
                        theta_deg=deg,
                        pivot_xy=(float(pivot_xy[0]), float(pivot_xy[1])),
                        base_colors=u_c,
                        base_mask=u_m,
                        canonical_base_dirty=False,
                        base_theta_deg=0.0,
                        layer_bases=lb,
                    )
                    prev_theta = 0.0

                render_deg = rec.theta_deg - rec.base_theta_deg
                delta_prev = prev_theta - rec.base_theta_deg
                clipped_cnt, first_oob = count_rotated_clipped_pixels(
                    rec.base_mask, render_deg, rec.pivot_xy, method=rot_method
                )
                if rotate_bounds_policy == "error" and clipped_cnt > 0:
                    from .motion_plan import MotionPlanError

                    raise MotionPlanError(
                        f"motion-out-of-bounds: rotate_{'part' if is_part_op else 'segment'} {target_id!r} clipped {clipped_cnt}px at {first_oob} on frame {cur_frame_id!r}",
                        code="motion-out-of-bounds",
                    )
                clipped_total += clipped_cnt

                for lid, (c_base, m_base, s_base, ro_base) in (rec.layer_bases or {}).items():
                    out_c, out_m, dst_to_src = rotate_indexed_mask_with_map(
                        c_base, m_base, palette, render_deg, rec.pivot_xy, method=rot_method
                    )

                    # Same-layer bounded <=1px joint weld (preserving isolated layer replay parity)
                    par_name = anat.parts[pid].parent
                    if par_name is not None and out_m.any():
                        par_idx = anat.part_to_idx[par_name]
                        par_mask: Optional[np.ndarray] = None
                        weld_piv = rec.pivot_xy
                        if par_name not in lifted_part_set:
                            pm_same = st.layer_parts[lid] == par_idx
                            if pm_same.any():
                                par_mask = pm_same
                        elif (par_name, lid) in rotated_masks_by_part_layer:
                            par_mask = rotated_masks_by_part_layer[(par_name, lid)]
                            j_ch = anat.joint_by_child.get(st.sigma[pid])
                            if j_ch is not None:
                                jp0 = resolve_joint_pivot(anat, j_ch.id, state=st)
                                weld_piv = rotate_point(jp0[0], jp0[1], deg, rec.pivot_xy)
                        if par_mask is not None and par_mask.any():
                            fill_col = pick_seam_fill_color(out_c, out_m, weld_piv)
                            if fill_col >= 0:
                                blocked = non_lifted_by_layer[lid] | (new_lp[lid] >= 0)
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

                    rotated_masks_by_part_layer[(pid, lid)] = out_m.copy()
                    w_layer = written_by_layer.setdefault(lid, {})
                    rys, rxs = np.nonzero(out_m)
                    for ty, tx in zip(rys.tolist(), rxs.tolist()):
                        c_dest = int(new_lc[lid][ty, tx])
                        p_dest = int(new_lp[lid][ty, tx])
                        s_dest = int(new_ls[lid][ty, tx])
                        if c_dest >= 0:
                            if eff_col == "forbid":
                                from .motion_plan import MotionPlanError

                                raise MotionPlanError(
                                    f"motion-layer-collision: rotate_{'part' if is_part_op else 'segment'} {target_id!r} collides at ({tx},{ty}) on layer {lid!r} frame {cur_frame_id!r}",
                                    code="motion-layer-collision",
                                )
                            if eff_col == "under":
                                occluded_total += 1
                                continue
                            if perm_set and p_dest >= 0 and anat.part_names[p_dest] not in perm_set:
                                from .motion_plan import MotionPlanError

                                raise MotionPlanError(
                                    f"motion-layer-collision: rotate_{'part' if is_part_op else 'segment'} {target_id!r} overwrites non-permitted {anat.part_names[p_dest]!r} at ({tx},{ty})",
                                    code="motion-layer-collision",
                                )
                            if p_dest >= 0 and p_dest != pidx:
                                affected_parts_eval.add(anat.part_names[p_dest])
                                displaced_parts_rot.add(anat.part_names[p_dest])
                            if s_dest >= 0 and s_dest != s_filt:
                                displaced_segs_rot.add(s_dest)
                        sx, sy = dst_to_src.get((tx, ty), (tx, ty))
                        sv = int(s_base[sy, sx])
                        if sv < 0:
                            sv = s_filt if s_filt is not None else SEG_NONE
                        new_lc[lid][ty, tx] = int(out_c[ty, tx])
                        new_lp[lid][ty, tx] = pidx
                        new_ls[lid][ty, tx] = sv
                        new_lprov[lid][ty, tx] = PROV_DISPLACED
                        if abs(delta_prev) <= 1e-9:
                            ox = int(st.layer_origin[lid][sy, sx, 0])
                            oy = int(st.layer_origin[lid][sy, sx, 1])
                            new_lorig[lid][ty, tx] = (ox, oy) if ox >= 0 else (sx, sy)
                        else:
                            px_prev_f, py_prev_f = rotate_point(sx, sy, delta_prev, rec.pivot_xy)
                            px_prev = int(math.floor(px_prev_f + 0.5))
                            py_prev = int(math.floor(py_prev_f + 0.5))
                            if (
                                0 <= px_prev < w
                                and 0 <= py_prev < h
                                and int(st.layer_parts[lid][py_prev, px_prev]) == pidx
                                and int(st.layer_origin[lid][py_prev, px_prev, 0]) >= 0
                            ):
                                new_lorig[lid][ty, tx] = st.layer_origin[lid][py_prev, px_prev]
                            else:
                                new_lorig[lid][ty, tx] = (-1, -1)

                        root_xy: Optional[Tuple[int, int]] = None
                        if ro_base is not None:
                            rx0 = int(ro_base[sy, sx, 0])
                            ry0 = int(ro_base[sy, sx, 1])
                            if rx0 >= 0:
                                root_xy = (rx0, ry0)
                        elif lin_map is not None:
                            rx0 = int(lin_map[lid].root_origin_xy[sy, sx, 0])
                            ry0 = int(lin_map[lid].root_origin_xy[sy, sx, 1])
                            if rx0 >= 0:
                                root_xy = (rx0, ry0)
                        w_layer[(tx, ty)] = (root_xy, pidx, canon_pidx)

                new_rot[rot_k] = rec

            if is_part_op:
                for pid in lifted_part_set:
                    for sdef_m in lspec.segments.values():
                        if sdef_m.part == pid:
                            skey = _m2_seg_rot_key(sdef_m.id, anat)
                            if skey in new_rot:
                                new_rot[skey].canonical_base_dirty = True
            elif seg_only_def is not None:
                if seg_only_def.part in new_rot:
                    new_rot[seg_only_def.part].canonical_base_dirty = True

            for dp in displaced_parts_rot:
                if dp in new_rot:
                    new_rot[dp].canonical_base_dirty = True
                for sdef_d in lspec.segments.values():
                    if sdef_d.part == dp:
                        skey = _m2_seg_rot_key(sdef_d.id, anat)
                        if skey in new_rot:
                            new_rot[skey].canonical_base_dirty = True
            for ds in displaced_segs_rot:
                if 0 <= ds < len(lspec.segment_names):
                    skey = _m2_seg_rot_key(lspec.segment_names[ds], anat)
                    if skey in new_rot:
                        new_rot[skey].canonical_base_dirty = True

            if rotate_stats_out is not None:
                rotate_stats_out["clipped_px"] = rotate_stats_out.get("clipped_px", 0) + clipped_total
                rotate_stats_out["occluded_px"] = rotate_stats_out.get("occluded_px", 0) + occluded_total

            new_rigid = dict(st.rigid)
            for v_name in affected_parts_eval:
                new_rigid[v_name] = evaluate_m2_rigid_for_part(
                    v_name,
                    v_src=v_name,
                    rigid_pre=st.rigid,
                    direct_non_bijective=False,
                    transforms=st.transforms,
                    sigma=st.sigma,
                    s_canvas=st.s_canvas,
                    layer_parts=new_lp,
                    layer_segs=new_ls,
                    lspec=lspec,
                )

            st.layer_colors = new_lc
            st.layer_parts = new_lp
            st.layer_segments = new_ls
            st.layer_prov = new_lprov
            st.layer_origin = new_lorig
            st.rigid = new_rigid
            st.rotations = new_rot

            if lin_map is not None or op_table is not None:
                op_k_str = "rotate_part" if is_part_op else "rotate_segment"
                tot_px = sum(len(wl) for wl in written_by_layer.values())
                oid = 0
                if op_table is not None:
                    oid = op_table.record(
                        frame_id=cur_frame_id,
                        source_file=source_file,
                        line_no=lineno,
                        op_kind=op_k_str,
                        canonical_cmd=cmd,
                        layer=(seg_only_def.layer if seg_only_def is not None else None),
                        part=root_part,
                        affected_px=tot_px,
                        params={"theta_deg": deg, "pivot_xy": list(pivot_xy)},
                    )
                if lin_map is not None:
                    if op_table is None:
                        oid = max((int(ll.op_id_grid.max()) for ll in lin_map.values()), default=0) + 1
                    oid_u = np.uint32(oid)
                    for lid in set(lifted_coords_by_layer) | set(written_by_layer):
                        ll = lin_map[lid]
                        for lx_i, ly_i in lifted_coords_by_layer.get(lid, ()):
                            ll.lineage_class[ly_i, lx_i] = LINEAGE_EMPTY
                            ll.op_id_grid[ly_i, lx_i] = oid_u
                            ll.root_origin_xy[ly_i, lx_i] = (-1, -1)
                            ll.root_origin_part[ly_i, lx_i] = -1
                            ll.root_origin_layer[ly_i, lx_i] = -1
                            ll.hop_count[ly_i, lx_i] = 0
                            ll.revealed_by_op_id[ly_i, lx_i] = 0
                        for (tx, ty), (root_xy, pidx_w, canon_pidx) in written_by_layer.get(lid, {}).items():
                            ll.op_id_grid[ty, tx] = oid_u
                            if root_xy is not None:
                                ll.lineage_class[ty, tx] = LINEAGE_LOCAL_DEFORM
                                ll.root_origin_xy[ty, tx] = root_xy
                                ll.root_origin_part[ty, tx] = np.int16(canon_pidx)
                            else:
                                ll.lineage_class[ty, tx] = LINEAGE_PATCH_PAINT
                                ll.root_origin_xy[ty, tx] = (-1, -1)
                                ll.root_origin_part[ty, tx] = np.int16(pidx_w)
                            ll.root_origin_layer[ty, tx] = np.int16(layer_idx_by_id[lid])
                            ll.revealed_by_op_id[ty, tx] = 0
            commands += 1
            continue

        raise _perr(
            lineno,
            "invalid-patch-syntax",
            f"unrecognized command {cmd!r} in M2 patch.",
        )

    st.recompute_composite(lspec)
    if llin is not None and op_table is not None:
        from .provenance import compute_m2_composite_lineage
        st.lineage = compute_m2_composite_lineage(
            llin,
            st.stack,
            lspec,
            f0_stack=(f0_state.stack if f0_state is not None else None),
            base_stack=base_state.stack,
            z_override=st.layer_z_override,
            ref_z_override=(f0_state.layer_z_override if f0_state is not None else base_state.layer_z_override),
        )
    changed = int((st.grid.data != base_state.grid.data).sum())
    return M2PatchResult(st, changed, commands)


# ---------------------------------------------------------------------------
# M2 Validators (Composite Stack, G_k, PairContactUnshielded_k, R_def, Seam)
# ---------------------------------------------------------------------------


def _m2_union_masks(st: M2FrameState, lspec: LayersSpec) -> Dict[str, np.ndarray]:
    h, w = lspec.height, lspec.width
    out: Dict[str, np.ndarray] = {}
    for pname, pdef in lspec.anatomy_spec.parts.items():
        u_mask = np.zeros((h, w), dtype=bool)
        for ldef in lspec.vis_layers_desc:
            u_mask |= st.layer_parts[ldef.id] == pdef.index
        out[pname] = u_mask
    return out


def _m2_aligned_base_snapshot(
    base_st: M2FrameState,
    s_step: int,
    lspec: LayersSpec,
) -> Tuple[Dict[str, np.ndarray], Dict[str, np.ndarray]]:
    """Return aligned visible-layer (colors, parts) dicts Phi_{B->F}(B) matching F's canvas parity."""
    anat = lspec.anatomy_spec
    if s_step == 1:
        return (
            {ld.id: base_st.layer_colors[ld.id] for ld in lspec.vis_layers_desc},
            {ld.id: base_st.layer_parts[ld.id] for ld in lspec.vis_layers_desc},
        )
    part_lut = np.array([anat.part_to_idx[anat.mirror_name(p)] for p in anat.part_names], dtype=np.int16)
    colors: Dict[str, np.ndarray] = {}
    parts: Dict[str, np.ndarray] = {}
    for ld in lspec.vis_layers_desc:
        colors[ld.id] = base_st.layer_colors[ld.id][:, ::-1]
        mp = base_st.layer_parts[ld.id][:, ::-1]
        parts[ld.id] = np.where(mp >= 0, part_lut[np.maximum(0, mp)], mp).astype(np.int16)
    return colors, parts


def _m2_valid_interior_support(
    part_name: str,
    st: M2FrameState,
    lspec: LayersSpec,
    fid: Optional[str],
    is_f0: bool,
) -> np.ndarray:
    """Per-layer ValidInteriorSupport_{L,k}(u) requiring strictly C_{L,k}[q]>=0 & P_{L,k}[q]>=0 on L."""
    anat = lspec.anatomy_spec
    h, w = st.height, st.width
    support = np.zeros((h, w), dtype=bool)
    pdef = anat.parts[part_name]
    forb_u = anat.expand_refs(pdef.forbidden_contacts)
    desc = anat.strict_descendants(part_name)
    valid_desc = {
        anat.part_to_idx[d]
        for d in desc
        if d not in forb_u and part_name not in anat.expand_refs(anat.parts[d].forbidden_contacts)
    }

    vis_u_layers = [ld for ld in lspec.vis_layers_desc if (part_name, ld.id) in lspec.seg_by_part_layer]
    ov_rules = [
        (
            {st.inv_sigma(o0) for o0 in anat.expand_ref(ov.occluder)},
            _r_eff_coords(
                region=ov.region,
                cspace=ov.coordinate_space,
                frames_rule=ov.frames,
                fid=fid,
                is_f0=is_f0,
                st=st,  # type: ignore[arg-type]
                anat=anat,
                anchor_canon=ov.behind if ov.coordinate_space == "behind_master" else (ov.occluder if ov.coordinate_space == "occluder_master" else None),
            ),
        )
        for ov in anat.overlaps
        if st.inv_sigma(ov.behind) == part_name
    ]
    occ_rules = [
        (
            st.inv_sigma(occ.occluded_by),
            _r_eff_coords(
                region=occ.region,
                cspace=occ.coordinate_space,
                frames_rule=occ.frames,
                fid=fid,
                is_f0=is_f0,
                st=st,  # type: ignore[arg-type]
                anat=anat,
                anchor_canon=occ.occluded_by if occ.coordinate_space == "occluder_master" else (occ.part if occ.coordinate_space == "part_master" else None),
            ),
        )
        for occ in anat.occlusions
        if st.inv_sigma(occ.part) == part_name
    ]

    eph_seg_list = [s.index for s in lspec.segments.values() if s.ephemeral_vfx]
    for ld in vis_u_layers:
        c_l = st.layer_colors[ld.id]
        p_l = st.layer_parts[ld.id]
        valid_cell = (c_l >= 0) & (p_l >= 0) & (p_l != pdef.index)
        if eph_seg_list:
            valid_cell &= ~np.isin(st.layer_segments[ld.id], eph_seg_list)
        for d_idx in valid_desc:
            support |= valid_cell & (p_l == d_idx)
        for occ_set, pts in ov_rules:
            for px, py in pts:
                if bool(valid_cell[py, px]) and anat.part_names[int(p_l[py, px])] in occ_set:
                    support[py, px] = True
        for occ_cur, pts in occ_rules:
            occ_idx = anat.part_to_idx[occ_cur]
            for px, py in pts:
                if bool(valid_cell[py, px]) and int(p_l[py, px]) == occ_idx:
                    support[py, px] = True
    return support


def _m2_active_complete_occlusion(
    part_cur: str,
    st: M2FrameState,
    union_masks: Dict[str, np.ndarray],
    lspec: LayersSpec,
    fid: Optional[str],
    is_f0: bool,
) -> bool:
    anat = lspec.anatomy_spec
    for occ in anat.occlusions:
        if not occ.complete_occlusion or st.inv_sigma(occ.part) != part_cur:
            continue
        if not _match_frame(occ.frames, fid, is_f0):
            continue
        if union_masks[st.inv_sigma(occ.occluded_by)].any():
            return True
    return False


def _m2_pair_contact_edges_and_set(
    nodes_u: Iterable[Tuple[str, int, int]],
    nodes_p: Set[Tuple[str, int, int]],
    u_idx: int,
    p_idx: int,
    conn_j: int,
    layer_colors: Dict[str, np.ndarray],
    layer_parts: Dict[str, np.ndarray],
    lspec: LayersSpec,
    *,
    allowed_p_coords: Optional[Set[Tuple[int, int]]] = None,
    z_override: Optional[Mapping[str, int]] = None,
) -> Tuple[int, Set[Tuple[str, int, int]]]:
    """Count PairContactUnshielded_k edges between nodes_u and nodes_p and return contacted p nodes."""
    nbrs = _nbr_offsets(conn_j)
    vis_lids = [ld.id for ld in lspec.vis_layers_desc]
    edges = 0
    hit_p: Set[Tuple[str, int, int]] = set()
    p_by_layer: Dict[str, Set[Tuple[int, int]]] = {}
    for lp, px, py in nodes_p:
        if lspec.layers_by_id[lp].visible and (allowed_p_coords is None or (px, py) in allowed_p_coords):
            p_by_layer.setdefault(lp, set()).add((px, py))

    for lu, ux, uy in nodes_u:
        if not lspec.layers_by_id[lu].visible:
            continue
        for lp in vis_lids:
            pts_p = p_by_layer.get(lp)
            if not pts_p:
                continue
            if lu != lp and (ux, uy) in pts_p:
                if pair_contact_unshielded(lu, (ux, uy), lp, (ux, uy), u_idx, p_idx, conn_j, layer_colors, layer_parts, lspec, z_override=z_override):
                    edges += 1
                    hit_p.add((lp, ux, uy))
            for dx, dy in nbrs:
                px, py = ux + dx, uy + dy
                if (px, py) in pts_p:
                    if pair_contact_unshielded(lu, (ux, uy), lp, (px, py), u_idx, p_idx, conn_j, layer_colors, layer_parts, lspec, z_override=z_override):
                        edges += 1
                        hit_p.add((lp, px, py))
    return edges, hit_p


def _m2_part_has_active_deform(
    st: M2FrameState,
    lspec: LayersSpec,
    part_name: str,
    pdef: Any,
    *,
    mold_blueprint: Optional[Any] = None,
    allow_mold_rigid_rot: bool = False,
) -> bool:
    """Return True if visible M2 pixels of `part_name` carry deform, smear, or polish provenance."""
    if _bp_part_has_transform(mold_blueprint, part_name, allow_rigid_3d_rot=allow_mold_rigid_rot):
        return True
    pidx = pdef.index
    if st.layer_lineage is not None:
        from .provenance import LINEAGE_LOCAL_DEFORM, LINEAGE_VFX_SMEAR

        for ldef in lspec.vis_layers_desc:
            ll = st.layer_lineage.get(ldef.id)
            if ll is None:
                continue
            pm = (st.layer_parts[ldef.id] == pidx) & (st.layer_colors[ldef.id] >= 0)
            if pm.any():
                cls_vals = ll.lineage_class[pm]
                if bool(((cls_vals == LINEAGE_LOCAL_DEFORM) | (cls_vals == LINEAGE_VFX_SMEAR)).any()):
                    return True
        return False

    has_newly_painted = False
    has_displaced = False
    for ldef in lspec.vis_layers_desc:
        pm = (st.layer_parts[ldef.id] == pidx) & (st.layer_colors[ldef.id] >= 0)
        if not pm.any():
            continue
        pvals = st.layer_prov[ldef.id][pm]
        if bool((pvals == PROV_NEWLY_PAINTED).any()):
            has_newly_painted = True
            break
        if bool((pvals == PROV_DISPLACED).any()):
            has_displaced = True
    if has_newly_painted:
        return True
    if has_displaced and not st.rigid.get(part_name, True):
        return True
    return False


def _eval_m2_frame_core(
    st: M2FrameState,
    lspec: LayersSpec,
    union_masks: Dict[str, np.ndarray],
    fid: Optional[str],
    is_f0: bool,
    r_def_nodes_by_part: Dict[str, Set[Tuple[str, int, int]]],
    findings: List[Dict[str, Any]],
    frame_role: Optional[str] = None,
    mold_blueprint: Optional[Any] = None,
) -> None:
    anat = lspec.anatomy_spec
    h, w = st.height, st.width
    prefix = f"frame ({fid})" if fid else "frame 0"

    def _warn(code: str, msg: str, coords: Optional[Sequence[Tuple[int, int]]] = None) -> None:
        item: Dict[str, Any] = {"level": "warn", "code": code, "message": msg}
        if fid is not None:
            item["frame"] = fid
        if coords:
            item["coords"] = list(coords)
        findings.append(item)

    # unowned-segments / unowned-pixels across L_all (if painted directly without own)
    unseg_pts: List[Tuple[int, int]] = []
    for ldef in lspec.layers:
        bad_seg = (st.layer_colors[ldef.id] >= 0) & (st.layer_segments[ldef.id] == SEG_UNKNOWN)
        if bad_seg.any():
            for py, px in zip(*np.nonzero(bad_seg)):
                unseg_pts.append((int(px), int(py)))
    existing_codes = {(f.get("code"), f.get("frame")) for f in findings}
    if unseg_pts and ("unowned-segments", fid) not in existing_codes:
        _warn("unowned-segments", f"{prefix}: {len(unseg_pts)} pixel(s) have UNKNOWN segment owner.", unseg_pts)

    # Valid occlusions
    valid_occ_bridges_joint: Set[Tuple[str, str]] = set()
    valid_occ_bridges_topo: Dict[str, Set[str]] = {}
    for occ in anat.occlusions:
        if not _match_frame(occ.frames, fid, is_f0):
            continue
        occ_cur = st.inv_sigma(occ.occluded_by)
        part_cur = st.inv_sigma(occ.part)
        if not union_masks[occ_cur].any():
            _warn("invalid-occlusion", f"{prefix}: occlusion {occ.id!r} occluder {occ_cur!r} has 0 visible pixels.")
            continue
        if occ.bridges_parent_joint:
            valid_occ_bridges_joint.add((part_cur, occ_cur))
        if occ.bridges_topology:
            valid_occ_bridges_topo.setdefault(part_cur, set()).add(occ_cur)

    # Separations (2D union projection, empty-mask guard)
    active_sep_children = {s.child: s for s in anat.separations if _match_frame(s.frames, fid, is_f0)}
    for pid, sep in active_sep_children.items():
        p = anat.parts[pid].parent
        assert p is not None
        mc = union_masks[pid]
        mp = union_masks[p]
        if not mc.any():
            if not is_f0 and not _m2_active_complete_occlusion(pid, st, union_masks, lspec, fid, False):
                _warn("missing-separated-part", f"{prefix}: separated child {pid!r} missing.")
            continue
        if not mp.any():
            if not is_f0 and not _m2_active_complete_occlusion(p, st, union_masks, lspec, fid, False):
                _warn("missing-separated-part", f"{prefix}: separated parent {p!r} missing.")
            continue
        dc = _d_cell(mc, mp)
        c_pts = [(int(x), int(y)) for y, x in zip(*np.nonzero(mc))]
        if dc < sep.min_gap_px:
            _warn("separation-gap-too-small", f"{prefix}: separation {sep.id!r} d_cell={dc:.2f} < {sep.min_gap_px}.", c_pts)
        elif sep.max_distance_px is not None and dc > sep.max_distance_px:
            _warn("separation-distance-exceeded", f"{prefix}: separation {sep.id!r} d_cell={dc:.2f} > {sep.max_distance_px}.", c_pts)

    # Active overlaps map (occluder_cur, behind_cur) -> R_eff coords
    ov_regions_pair: Dict[Tuple[str, str], Set[Tuple[int, int]]] = {}
    for ov in anat.overlaps:
        if not _match_frame(ov.frames, fid, is_f0):
            continue
        beh_cur = st.inv_sigma(ov.behind)
        anchor = ov.behind if ov.coordinate_space == "behind_master" else (ov.occluder if ov.coordinate_space == "occluder_master" else None)
        pts = _r_eff_coords(region=ov.region, cspace=ov.coordinate_space, frames_rule=ov.frames, fid=fid, is_f0=is_f0, st=st, anat=anat, anchor_canon=anchor)  # type: ignore[arg-type]
        for o0 in anat.expand_ref(ov.occluder):
            ov_regions_pair.setdefault((st.inv_sigma(o0), beh_cur), set()).update(pts)

    # Collect visible nodes V_k(u) per part
    v_nodes_by_part: Dict[str, Set[Tuple[str, int, int]]] = {}
    for pname, pdef in anat.parts.items():
        nset: Set[Tuple[str, int, int]] = set()
        for ld in lspec.vis_layers_desc:
            ys, xs = np.nonzero(st.layer_parts[ld.id] == pdef.index)
            for py, px in zip(ys.tolist(), xs.tolist()):
                nset.add((ld.id, int(px), int(py)))
        v_nodes_by_part[pname] = nset

    # Missing attachment units & Joint contact (PairContactUnshielded_k)
    for pid, pdef in anat.parts.items():
        if pdef.is_attachment_unit and not is_f0:
            if not v_nodes_by_part[pid] and not _m2_active_complete_occlusion(pid, st, union_masks, lspec, fid, False):
                _warn("missing-attachment-unit", f"{prefix}: attachment unit {pid!r} vanished without complete_occlusion.")

    for pid, pdef in anat.parts.items():
        if pdef.parent is None or pid in active_sep_children:
            continue
        j0 = anat.joint_by_child.get(st.sigma[pid])
        if j0 is None:
            continue
        p = pdef.parent
        p_idx = anat.part_to_idx[p]
        vu = v_nodes_by_part[pid]
        vp = v_nodes_by_part[p]
        if not vu or not vp:
            continue
        if _m2_active_complete_occlusion(pid, st, union_masks, lspec, fid, is_f0):
            continue

        total_edges, _ = _m2_pair_contact_edges_and_set(
            vu, vp, pdef.index, p_idx, j0.connectivity, st.layer_colors, st.layer_parts, lspec, z_override=st.layer_z_override
        )
        bridged = False
        for occ_rule in anat.occlusions:
            occ_cur = st.inv_sigma(occ_rule.occluded_by)
            if st.inv_sigma(occ_rule.part) == pid and occ_rule.bridges_parent_joint and (pid, occ_cur) in valid_occ_bridges_joint:
                vo = v_nodes_by_part[occ_cur]
                e1, _ = _m2_pair_contact_edges_and_set(vu, vo, pdef.index, anat.part_to_idx[occ_cur], j0.connectivity, st.layer_colors, st.layer_parts, lspec, z_override=st.layer_z_override)
                e2, _ = _m2_pair_contact_edges_and_set(vo, vp, anat.part_to_idx[occ_cur], p_idx, j0.connectivity, st.layer_colors, st.layer_parts, lspec, z_override=st.layer_z_override)
                if e1 >= 1 and e2 >= 1:
                    bridged = True
                    break

        if total_edges < j0.min_contact_edges and not bridged:
            c_pts = [(x, y) for _l, x, y in sorted(vu, key=lambda t: (t[2], t[1]))]
            _warn("joint-gap", f"{prefix}: {pid!r} -> {p!r} has {total_edges} unshielded contact edges (min {j0.min_contact_edges}).", c_pts)
            continue

        if j0.allowed_contact is not None and not bridged:
            ax, ay, aw, ah = st.transforms[p].apply_rect(*j0.allowed_contact)
            allowed_coords = {
                (px, py)
                for py in range(max(0, ay), min(h, ay + ah))
                for px in range(max(0, ax), min(w, ax + aw))
            }
            zone_edges, _ = _m2_pair_contact_edges_and_set(
                vu,
                vp,
                pdef.index,
                p_idx,
                j0.connectivity,
                st.layer_colors,
                st.layer_parts,
                lspec,
                allowed_p_coords=allowed_coords,
                z_override=st.layer_z_override,
            )
            if zone_edges < j0.min_contact_edges:
                c_pts = [(x, y) for _l, x, y in sorted(vu, key=lambda t: (t[2], t[1]))]
                _warn(
                    "wrong-contact-zone",
                    f"{prefix}: {pid!r} contacts {p!r} outside allowed_contact ({zone_edges} < {j0.min_contact_edges}).",
                    c_pts,
                )

    # C4 Strictly Visible Contact Matrix (R54-1, R55-F4, Amendment 1 Finding C)
    stack = st.stack
    layer_idx_to_id = {ld.index: ld.id for ld in lspec.layers}
    nbrs_by_part = {u: _nbr_offsets(anat.parts[u].connectivity) for u in anat.parts}
    allowed_sets = {
        u: ({u} | ({anat.parts[u].parent} if anat.parts[u].parent else set()) | set(anat.children_by_part.get(u, ())) | anat.expand_refs(anat.parts[u].allowed_contacts))
        for u in anat.parts
    }
    forb_sets = {u: anat.expand_refs(anat.parts[u].forbidden_contacts) for u in anat.parts}

    for u, udef in anat.parts.items():
        if not v_nodes_by_part[u] or _m2_active_complete_occlusion(u, st, union_masks, lspec, fid, is_f0):
            continue
        p = udef.parent
        p_idx = anat.part_to_idx[p] if p is not None else -1
        j0 = anat.joint_by_child.get(st.sigma[u]) if p is not None else None
        conn_j = j0.connectivity if j0 is not None else udef.connectivity
        nbrs_u = nbrs_by_part[u]
        allowed_u = allowed_sets[u]
        forb_u = forb_sets[u]
        r_def_u = r_def_nodes_by_part.get(u, set())

        vis_desc_eff = effective_layer_order_desc(lspec, st.layer_z_override)
        for lu_def in vis_desc_eff:
            lu = lu_def.id
            m_lu_u = st.layer_parts[lu] == udef.index
            if not m_lu_u.any():
                continue
            vis_mask_lu = stack.vis_masks_by_layer[lu]
            for comp in connected_components_mask(m_lu_u, udef.connectivity):
                comp_vis = [(qx, qy) for qx, qy in comp if bool(vis_mask_lu[qy, qx])]
                if not comp_vis:
                    continue
                comp_set = set(comp)
                has_def_rem = any((lu, qx, qy) in r_def_u for qx, qy in comp_set)

                # Evaluate C4 parent contact (using PairContactUnshielded_F across V_F(p))
                has_parent_contact: Optional[bool] = None

                def _check_parent_contact() -> bool:
                    if p is None or u in active_sep_children:
                        return True
                    vp = v_nodes_by_part[p]
                    if not vp:
                        return False
                    comp_nodes = [(lu, qx, qy) for qx, qy in comp_set]
                    cnt, _ = _m2_pair_contact_edges_and_set(
                        comp_nodes, vp, udef.index, p_idx, conn_j, st.layer_colors, st.layer_parts, lspec, z_override=st.layer_z_override
                    )
                    return cnt >= 1

                for lv_def in vis_desc_eff:
                    lv = lv_def.id
                    m_vis_lv = stack.vis_masks_by_layer[lv]
                    p_lv = st.layer_parts[lv]
                    v_present = [anat.part_names[int(vi)] for vi in np.unique(p_lv[m_vis_lv]).tolist() if vi >= 0]
                    for v in v_present:
                        if v in allowed_u:
                            continue
                        vdef = anat.parts[v]
                        if not udef.is_attachment_unit and v not in forb_u:
                            continue
                        m_vis_lv_v = m_vis_lv & (p_lv == vdef.index)
                        ov_uv = ov_regions_pair.get((u, v), set())
                        ov_vu = ov_regions_pair.get((v, u), set())

                        x_vis: List[Tuple[int, int]] = []
                        lu_above_lv = (_eff_z(lspec, lu, st.layer_z_override), lu_def.index) > (
                            _eff_z(lspec, lv, st.layer_z_override),
                            lv_def.index,
                        )
                        for qx, qy in comp_vis:
                            hit = False
                            for dx, dy in nbrs_u:
                                rx, ry = qx + dx, qy + dy
                                if 0 <= rx < w and 0 <= ry < h and bool(m_vis_lv_v[ry, rx]):
                                    if (qx, qy) not in ov_uv and (rx, ry) not in ov_vu:
                                        hit = True
                                        break
                            if not hit and lu != lv and lu_above_lv:
                                nb_l = int(stack.next_below_layer_idx[qy, qx])
                                nb_p = int(stack.next_below_part_idx[qy, qx])
                                if nb_l >= 0 and layer_idx_to_id[nb_l] == lv and nb_p == vdef.index:
                                    if (qx, qy) not in ov_uv:
                                        hit = True
                            if hit:
                                x_vis.append((int(qx), int(qy)))

                        if not x_vis:
                            continue
                        if lu != lv and not has_def_rem:
                            if has_parent_contact is None:
                                has_parent_contact = _check_parent_contact()
                            if has_parent_contact:
                                continue  # Valid cross-layer depth crossing!

                        if udef.is_attachment_unit and not vdef.ephemeral_vfx:
                            eph_s_lv = [s.index for s in lspec.segments.values() if s.ephemeral_vfx and s.layer == lv]
                            if not (eph_s_lv and m_vis_lv_v.any() and bool(np.isin(st.layer_segments[lv][m_vis_lv_v], eph_s_lv).all())):
                                _warn("wrong-parent", f"{prefix}: attachment {u!r} ({lu}) touches non-parent {v!r} ({lv}) at {x_vis[0]}.", x_vis)
                        if v in forb_u:
                            _warn("forbidden-contact", f"{prefix}: {u!r} ({lu}) makes forbidden contact with {v!r} ({lv}) at {x_vis[0]}.", x_vis)

    # Depth-unshielded topology check G_k(u, c_u)
    eph_seg_idxs = {s.index for s in lspec.segments.values() if s.ephemeral_vfx}
    for u, udef in anat.parts.items():
        if udef.ephemeral_vfx or anat.parts[st.sigma[u]].ephemeral_vfx:
            continue
        u_nodes = (
            {
                (lid, px, py)
                for (lid, px, py) in v_nodes_by_part[u]
                if int(st.layer_segments[lid][py, px]) not in eph_seg_idxs
            }
            if eph_seg_idxs
            else set(v_nodes_by_part[u])
        )
        if not u_nodes or _m2_active_complete_occlusion(u, st, union_masks, lspec, fid, is_f0):
            continue
        nodes_u = set(u_nodes)
        bridge_masks: Optional[Dict[str, np.ndarray]] = None
        if u in valid_occ_bridges_topo:
            bridge_masks = {}
            for occ_cur in valid_occ_bridges_topo[u]:
                occ_idx = anat.part_to_idx[occ_cur]
                for ld in lspec.vis_layers_desc:
                    m_o = st.layer_parts[ld.id] == occ_idx
                    if m_o.any():
                        bridge_masks[ld.id] = bridge_masks.get(ld.id, np.zeros((h, w), dtype=bool)) | m_o
                nodes_u |= v_nodes_by_part[occ_cur]
        n_comp = len(
            components_g_k(
                nodes_u,
                udef.index,
                udef.connectivity,
                st.layer_colors,
                st.layer_parts,
                lspec,
                bridge_parts_by_layer=bridge_masks,
                z_override=st.layer_z_override,
            )
        )
        limit = 1 if udef.topology_mode == "single" else udef.max_components
        if (
            not is_f0
            and frame_role == "breakdown_smear"
            and _m2_part_has_active_deform(
                st,
                lspec,
                u,
                udef,
                mold_blueprint=mold_blueprint,
                allow_mold_rigid_rot=False,
            )
        ):
            limit = max(limit, 3)
        if n_comp > limit:
            c_pts = [(x, y) for _l, x, y in sorted(u_nodes, key=lambda t: (t[2], t[1]))]
            _warn("topology-change", f"{prefix}: {u!r} has {n_comp} depth-unshielded components (max {limit}).", c_pts)


def check_layers_f0(
    layers_path: str,
    workspace_root: Optional[Path | str] = None,
) -> dict:
    lspec = load_layers(layers_path, workspace_root=workspace_root)
    st0 = init_m2_frame0(lspec)
    union_0 = _m2_union_masks(st0, lspec)
    findings: List[Dict[str, Any]] = []
    _eval_m2_frame_core(st0, lspec, union_0, None, True, {}, findings)
    warns = [f for f in findings if f["level"] == "warn"]
    return {
        "ok": len(warns) == 0,
        "size": [lspec.width, lspec.height],
        "layers": len(lspec.layers),
        "segments": len(lspec.segments),
        "contracts": len(lspec.contracts),
        "parts": len(lspec.anatomy_spec.parts),
        "findings": findings,
    }


def lint_m2_frames(spec: Any, frames: Sequence[Any]) -> List[Dict[str, Any]]:
    """Run full M2 multi-layer validation across resolved animation frames."""
    lspec: LayersSpec = spec.layers_spec
    assert lspec is not None
    anat = lspec.anatomy_spec
    findings: List[Dict[str, Any]] = []
    min_sock_retain = float(spec.checks.get("min_socket_retain", DEFAULT_MIN_SOCKET_RETAIN))

    m2_states: List[M2FrameState] = [f.m2_state for f in frames]
    states_by_id: Dict[str, M2FrameState] = {"master": init_m2_frame0(lspec)}
    states_by_id.update({f.spec.id: f.m2_state for f in frames})
    w, h = lspec.width, lspec.height

    # Precompute Frame-0 enclosed holes via union + per-layer ValidInteriorSupport_0
    st0 = states_by_id["master"]
    eph_seg_list = [s.index for s in lspec.segments.values() if s.ephemeral_vfx]
    h0_by_canon: Dict[str, List[Set[Tuple[int, int]]]] = {}
    for pname, pdef in anat.parts.items():
        pname_segs = [s for s in lspec.segments.values() if s.part == pname]
        if pdef.ephemeral_vfx or (pname_segs and all(s.ephemeral_vfx for s in pname_segs)):
            h0_by_canon[pname] = []
            continue
        if eph_seg_list:
            m0_u_hole = np.zeros((h, w), dtype=bool)
            p_idx = anat.part_to_idx[pname]
            for ldef in lspec.vis_layers_desc:
                m0_u_hole |= (st0.layer_parts[ldef.id] == p_idx) & (~np.isin(st0.layer_segments[ldef.id], eph_seg_list))
        else:
            m0_u_hole = lspec.m0_vis_union[pname]
        m0_hole = m0_u_hole | _m2_valid_interior_support(pname, st0, lspec, frames[0].spec.id, True)
        h0_by_canon[pname] = _extract_enclosed_holes(m0_hole, pdef.connectivity)

    # Post-flip overlap vs separation runtime conflict check
    for idx_f, (fs_obj, st) in enumerate(zip(frames, m2_states)):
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
                    raise LayerError(
                        f"conflicting-overlap-and-separation: frame {fid!r} overlap {ov.id!r} vs separation {sep.id!r}",
                        code="conflicting-overlap-and-separation",
                    )

    for idx_f, (fs_obj, st) in enumerate(zip(frames, m2_states)):
        fid = fs_obj.spec.id
        is_f0 = idx_f == 0
        frame_role = getattr(fs_obj.spec, "role", None)
        bp_f = getattr(fs_obj, "mold_blueprint", None)
        union_f = _m2_union_masks(st, lspec)
        for pw in st.patch_warnings:
            findings.append(dict(pw))

        def _warn_f(code: str, msg: str, coords: Optional[Sequence[Tuple[int, int]]] = None) -> None:
            it: Dict[str, Any] = {"level": "warn", "code": code, "frame": fid, "message": msg}
            if coords:
                it["coords"] = list(coords)
            findings.append(it)

        r_def_nodes_by_part: Dict[str, Set[Tuple[str, int, int]]] = {}

        if not is_f0:
            base_id = fs_obj.spec.base or "master"
            base_st = states_by_id.get(base_id, st0)
            s_step = st.s_canvas * base_st.s_canvas
            b_colors_al, b_parts_al = _m2_aligned_base_snapshot(base_st, s_step, lspec)

            # segment-seam-gap on Frame-0 simultaneously occupied split pairs mapped through sigma_seg^-1
            for pname_0, sa_0, sb_0 in lspec.f0_seam_pairs:
                p_cur = st.inv_sigma(pname_0)
                sa_cur = lspec.segments[sa_0 if st.s_canvas == 1 else lspec.mirror_seg_name(sa_0)]
                sb_cur = lspec.segments[sb_0 if st.s_canvas == 1 else lspec.mirror_seg_name(sb_0)]
                if not _has_direct_g_k_seam(st, lspec, anat.part_to_idx[p_cur], anat.parts[p_cur].connectivity, sa_cur, sb_cur):
                    pts_a = [(int(x), int(y)) for y, x in zip(*np.nonzero(st.layer_segments[sa_cur.layer] == sa_cur.index))]
                    _warn_f("segment-seam-gap", f"frame ({fid}): split segments {sa_cur.id!r} and {sb_cur.id!r} of {p_cur!r} separated.", pts_a)

            # Valid occlusion credit for area drift (on union masks)
            occ_credit: Dict[str, int] = {}
            for occ in anat.occlusions:
                if not _match_frame(occ.frames, fid, False):
                    continue
                occ_cur = st.inv_sigma(occ.occluded_by)
                part_cur = st.inv_sigma(occ.part)
                om = union_f[occ_cur]
                if not om.any():
                    continue
                anchor = occ.occluded_by if occ.coordinate_space == "occluder_master" else (occ.part if occ.coordinate_space == "part_master" else None)
                pts = _r_eff_coords(region=occ.region, cspace=occ.coordinate_space, frames_rule=occ.frames, fid=fid, is_f0=False, st=st, anat=anat, anchor_canon=anchor)  # type: ignore[arg-type]
                occ_credit[part_cur] = occ_credit.get(part_cur, 0) + sum(1 for px, py in pts if bool(om[py, px]))

            # part-area-drift & new-part-hole (on M^union_F)
            for u, udef in anat.parts.items():
                u0 = st.sigma[u]
                if udef.ephemeral_vfx or anat.parts[u0].ephemeral_vfx:
                    continue
                if eph_seg_list:
                    mu = np.zeros((h, w), dtype=bool)
                    m0_u = np.zeros((h, w), dtype=bool)
                    u0_idx = anat.part_to_idx[u0]
                    for ldef in lspec.vis_layers_desc:
                        mu |= (st.layer_parts[ldef.id] == udef.index) & (~np.isin(st.layer_segments[ldef.id], eph_seg_list))
                        m0_u |= (st0.layer_parts[ldef.id] == u0_idx) & (~np.isin(st0.layer_segments[ldef.id], eph_seg_list))
                else:
                    mu = union_f[u]
                    m0_u = lspec.m0_vis_union[u0]
                a0 = int(m0_u.sum())
                af = int(mu.sum())
                tol = anat.parts[u0].area_tolerance
                if tol is not None and a0 > 0 and not _m2_active_complete_occlusion(u, st, union_f, lspec, fid, False):
                    cred = occ_credit.get(u, 0)
                    eff_af = af + min(cred, max(0, a0 - af)) if af < a0 else af
                    drift = abs(eff_af - a0) / a0
                    if drift > tol and not _is_deform_role_area_drift_exempt(
                        frame_role,
                        a0=a0,
                        af=af,
                        eff_af=eff_af,
                        has_active_deform=_m2_part_has_active_deform(
                            st,
                            lspec,
                            u,
                            udef,
                            mold_blueprint=bp_f,
                            allow_mold_rigid_rot=True,
                        ),
                    ):
                        pts = [(int(x), int(y)) for y, x in zip(*np.nonzero(mu))]
                        _warn_f("part-area-drift", f"frame ({fid}): {u!r} union area {af}px vs {a0}px at f0 ({drift:.0%} > {tol:.0%}).", pts)

                if af > 0:
                    m_hole_f = mu | _m2_valid_interior_support(u, st, lspec, fid, False)
                    hf_all = _extract_enclosed_holes(m_hole_f, udef.connectivity)
                    tu = st.transforms[u]
                    h0_hats = [{tu.apply_point(qx, qy) for qx, qy in h0} for h0 in h0_by_canon[u0]]
                    cav_pts: Set[Tuple[int, int]] = set()
                    for cav in anat.cavities:
                        if st.inv_sigma(cav.part) != u:
                            continue
                        anchor = cav.part if cav.coordinate_space == "part_master" else None
                        cav_pts |= _r_eff_coords(region=cav.region, cspace=cav.coordinate_space, frames_rule=cav.frames, fid=fid, is_f0=False, st=st, anat=anat, anchor_canon=anchor)  # type: ignore[arg-type]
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
                            _warn_f("new-part-hole", f"frame ({fid}): {u!r} has {len(unmatched_j)} new/split hole(s) at {pts_bad[0]}.", pts_bad)
                        else:
                            for i_m, h0h in enumerate(h0_hats):
                                if i_m in matched_i or not h0h:
                                    continue
                                for j_m in matched_j:
                                    if len(h0h & hf_filt[j_m]) / len(h0h) >= DEFAULT_HOLE_MERGE_ABSORB:
                                        pts_bad = sorted(hf_filt[j_m])
                                        _warn_f("new-part-hole", f"frame ({fid}): holes in {u!r} merged unexpectedly at {pts_bad[0]}.", pts_bad)
                                        break

            # B1 socket_moved + B3 Depth-Unshielded Remnants R^def_F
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
                p_idx = anat.part_to_idx[p]
                u_b = u if s_step == 1 else anat.mirror_name(u)
                p_b = p if s_step == 1 else anat.mirror_name(p)

                vu_b: Set[Tuple[str, int, int]] = set()
                vp_b: Set[Tuple[str, int, int]] = set()
                mp_b_union = np.zeros((h, w), dtype=bool)
                for ld in lspec.vis_layers_desc:
                    bp = b_parts_al[ld.id]
                    for py, px in zip(*np.nonzero(bp == udef.index)):
                        vu_b.add((ld.id, int(px), int(py)))
                    m_bp = bp == p_idx
                    if m_bp.any():
                        mp_b_union |= m_bp
                        for py, px in zip(*np.nonzero(m_bp)):
                            vp_b.add((ld.id, int(px), int(py)))

                if j0.anchor_box is not None:
                    ax_b, ay_b, aw_b, ah_b = base_st.transforms[p_b].apply_rect(*j0.anchor_box)
                    if s_step == -1:
                        ax_b = w - (ax_b + aw_b)
                    abox_coords = {
                        (px, py)
                        for py in range(max(0, ay_b), min(h, ay_b + ah_b))
                        for px in range(max(0, ax_b), min(w, ax_b + aw_b))
                    }
                    vp_b_cand = {(lp, px, py) for (lp, px, py) in vp_b if (px, py) in abox_coords}
                    if not vp_b_cand and not base_st.rigid[p_b]:
                        vp_b_cand = vp_b
                        findings.append(
                            {
                                "level": "info",
                                "code": "empty-joint-anchor",
                                "frame": fid,
                                "message": f"frame ({fid}): non-rigid base anchor fallback to aligned parent nodes for {u!r}.",
                            }
                        )
                else:
                    vp_b_cand = vp_b

                _, k_b_nodes = _m2_pair_contact_edges_and_set(
                    vu_b, vp_b_cand, udef.index, p_idx, j0.connectivity, b_colors_al, b_parts_al, lspec,
                    z_override=base_st.layer_z_override,
                )
                socket_moved = False
                k_eff_nodes: Set[Tuple[str, int, int]] = set()
                if k_b_nodes:
                    k_orig_nodes: Set[Tuple[str, int, int]] = set()
                    k_new_nodes: Set[Tuple[str, int, int]] = set()
                    for lid_k, qx, qy in k_b_nodes:
                        if int(st.layer_parts[lid_k][qy, qx]) != p_idx:
                            continue
                        ox = int(st.layer_origin[lid_k][qy, qx, 0])
                        oy = int(st.layer_origin[lid_k][qy, qx, 1])
                        if ox >= 0:
                            phi_x = (w - 1 - ox) if s_step == -1 else ox
                            if phi_x == qx and oy == qy:
                                k_orig_nodes.add((lid_k, qx, qy))
                        if int(st.layer_prov[lid_k][qy, qx]) == PROV_NEWLY_PAINTED:
                            k_new_nodes.add((lid_k, qx, qy))
                    kb_mask = np.zeros((h, w), dtype=bool)
                    for _lk, qx, qy in k_b_nodes:
                        kb_mask[qy, qx] = True
                    band = _dilate_mask(kb_mask, 8)
                    band_unchanged = bool(((union_f[p] & band) == (mp_b_union & band)).all())
                    k_eff_nodes = (k_orig_nodes | k_new_nodes) if band_unchanged else k_orig_nodes
                    edges_ok, _ = _m2_pair_contact_edges_and_set(
                        vu_b, k_eff_nodes, udef.index, p_idx, j0.connectivity, st.layer_colors, st.layer_parts, lspec,
                        z_override=st.layer_z_override,
                    )
                    if edges_ok < j0.min_contact_edges or (len(k_eff_nodes) / len(k_b_nodes)) < min_sock_retain:
                        socket_moved = True

                # Visible nodes V_F(u) and stationary R_F(u)
                vf_nodes: Set[Tuple[str, int, int]] = set()
                rf_nodes: Set[Tuple[str, int, int]] = set()
                u_part_rot = u in st.rotations
                u_rot_seg_idxs = {
                    sdef_u.index
                    for sdef_u in lspec.segments.values()
                    if sdef_u.part == u and _m2_seg_rot_key(sdef_u.id, anat) in st.rotations
                }
                for ld in lspec.vis_layers_desc:
                    ys, xs = np.nonzero(st.layer_parts[ld.id] == udef.index)
                    for py, px in zip(ys.tolist(), xs.tolist()):
                        vf_nodes.add((ld.id, int(px), int(py)))
                        pix_rot = u_part_rot or (int(st.layer_segments[ld.id][py, px]) in u_rot_seg_idxs)
                        if pix_rot and int(st.layer_prov[ld.id][py, px]) != PROV_BASE_STATIONARY:
                            continue
                        ox = int(st.layer_origin[ld.id][py, px, 0])
                        oy = int(st.layer_origin[ld.id][py, px, 1])
                        if ox >= 0:
                            phi_x = (w - 1 - ox) if s_step == -1 else ox
                            if phi_x == px and oy == py:
                                rf_nodes.add((ld.id, int(px), int(py)))
                if not vf_nodes:
                    continue
                df_nodes = vf_nodes - rf_nodes
                ef_nodes = vu_b - vf_nodes

                # pin_policy resolved via J_0 = joint(sigma_u) & G_F
                p_pin_nodes: Set[Tuple[str, int, int]] = set()
                if j0.pin_policy.mode != "none" and _match_frame(j0.pin_policy.frames, fid, False):
                    ar = j0.pin_policy.anchor_region
                    if ar is not None:
                        ax, ay, aw, ah = (w - (ar[0] + ar[2]), ar[1], ar[2], ar[3]) if st.s_canvas == -1 else ar
                        r_anch = {(px, py) for py in range(max(0, ay), min(h, ay + ah)) for px in range(max(0, ax), min(w, ax + aw))}
                    else:
                        r_anch = None
                    if j0.pin_policy.mode == "whole_unit":
                        vp_f = {
                            (ld.id, int(px), int(py))
                            for ld in lspec.vis_layers_desc
                            for py, px in zip(*np.nonzero(st.layer_parts[ld.id] == p_idx))
                        }
                        j_cnt, _ = _m2_pair_contact_edges_and_set(
                            vf_nodes, vp_f, udef.index, p_idx, j0.connectivity, st.layer_colors, st.layer_parts, lspec,
                            z_override=st.layer_z_override,
                        )
                        if j_cnt >= j0.min_contact_edges and (r_anch is None or any((px, py) in r_anch for _l, px, py in rf_nodes)):
                            p_pin_nodes = set(rf_nodes)
                    else:  # tip_contact on depth-unshielded G_F
                        assert r_anch is not None
                        for comp in components_g_k(
                            rf_nodes, udef.index, udef.connectivity, st.layer_colors, st.layer_parts, lspec,
                            z_override=st.layer_z_override,
                        ):
                            if any((px, py) in r_anch for _l, px, py in comp):
                                p_pin_nodes.update(comp)

                r_star = rf_nodes - p_pin_nodes
                if not r_star:
                    continue
                if socket_moved and u not in active_sep_set:
                    r_def_nodes_by_part[u] = set(r_star)
                    pts_r = sorted({(x, y) for _l, x, y in r_star}, key=lambda t: (t[1], t[0]))
                    if len(r_star) == len(vf_nodes):
                        _warn_f("left-behind", f"frame ({fid}): {u!r} left behind when parent {p!r} moved.", pts_r)
                    else:
                        _warn_f("partial-left-behind", f"frame ({fid}): {u!r} left {len(r_star)}px remnant behind.", pts_r)
                elif not socket_moved and df_nodes and ef_nodes and u not in active_sep_set:
                    bad_nodes: Set[Tuple[str, int, int]] = set()
                    for comp in components_g_k(
                        r_star, udef.index, udef.connectivity, st.layer_colors, st.layer_parts, lspec,
                        z_override=st.layer_z_override,
                    ):
                        cset = set(comp)
                        k_cnt, _ = _m2_pair_contact_edges_and_set(
                            cset, k_eff_nodes, udef.index, p_idx, j0.connectivity, st.layer_colors, st.layer_parts, lspec,
                            z_override=st.layer_z_override,
                        )
                        touches_d = _g_k_neighbors(
                            cset, df_nodes, udef.index, udef.connectivity, st.layer_colors, st.layer_parts, lspec,
                            z_override=st.layer_z_override,
                        )
                        if not (k_cnt >= 1 and touches_d):
                            bad_nodes.update(cset)
                    if bad_nodes:
                        r_def_nodes_by_part[u] = bad_nodes
                        pts_bad = sorted({(x, y) for _l, x, y in bad_nodes}, key=lambda t: (t[1], t[0]))
                        _warn_f("partial-left-behind", f"frame ({fid}): {u!r} detached stationary remnant at {pts_bad[0]}.", pts_bad)

        _eval_m2_frame_core(
            st,
            lspec,
            union_f,
            fid,
            is_f0,
            r_def_nodes_by_part,
            findings,
            frame_role=frame_role,
            mold_blueprint=bp_f,
        )

    return findings


# ---------------------------------------------------------------------------
# All-Frame Isolated-Layer Replay Verification (--hide-layer)
# ---------------------------------------------------------------------------


def verify_isolated_layer_replay(
    spec: Any,
    full_frames: Sequence[Any],
    hide_layers: Sequence[str],
) -> Tuple[List[M2FrameState], List[Dict[str, Any]]]:
    """Replay ALL frames k=0..N-1 with hide_layers emptied at Frame 0 and compare remaining layers C_{L,k} == C^iso_{L,k}."""
    lspec: LayersSpec = spec.layers_spec
    assert lspec is not None
    hidden_set = set(hide_layers)
    for lid in hidden_set:
        if lid not in lspec.layers_by_id:
            raise LayerError(f"unknown-reference-id: --hide-layer {lid!r} does not exist in layers.json", code="unknown-reference-id")

    iso_states: List[M2FrameState] = []
    findings: List[Dict[str, Any]] = []
    from .anim import spec_uses_layered_pipeline

    has_motion = spec_uses_layered_pipeline(spec)
    if has_motion:
        from .motion_ops import evaluate_motion_pipeline

        iso_resolved, _mctx = evaluate_motion_pipeline(
            spec,
            getattr(spec, "motion_plan_spec", None),
            hide_layers=hide_layers,
        )
        for fobj, iso_rf in zip(full_frames, iso_resolved):
            st_iso = iso_rf.m2_state
            assert st_iso is not None
            iso_states.append(st_iso)
            full_st: M2FrameState = fobj.m2_state
            for ldef in lspec.layers:
                if ldef.id in hidden_set:
                    continue
                diff = full_st.layer_colors[ldef.id] != st_iso.layer_colors[ldef.id]
                if diff.any():
                    ys, xs = np.nonzero(diff)
                    pts = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
                    findings.append(
                        {
                            "level": "warn",
                            "code": "hidden-layer-body-mismatch",
                            "frame": fobj.spec.id,
                            "layer": ldef.id,
                            "coords": pts,
                            "message": f"frame ({fobj.spec.id}): hiding {sorted(hidden_set)} mutated remaining layer {ldef.id!r} on {len(pts)} px.",
                        }
                    )
        return iso_states, findings

    iso0 = init_m2_frame0(lspec, hide_layers=hide_layers)
    iso_by_id: Dict[str, M2FrameState] = {"master": iso0}

    for idx_f, fobj in enumerate(full_frames):
        fs = fobj.spec
        if idx_f == 0 and fs.grid is None and fs.patch is None:
            st_iso = init_m2_frame0(lspec, hide_layers=hide_layers)
        elif idx_f == 0 and fs.base == "master" and not fs.patch:
            st_iso = init_m2_frame0(lspec, hide_layers=hide_layers)
        else:
            base_st = iso_by_id.get(fs.base or "master", iso0)
            if fs.patch:
                patch_text = (spec.dir / fs.patch).read_text(encoding="utf-8")
                st_iso = apply_m2_patch(base_st, patch_text, lspec, fs.id).state
                st_iso.base_id = fs.base
            else:
                st_iso = inherit_m2_state(base_st, fs.base or "master", lspec)
        if getattr(fs, "layer_z_override", None) is not None:
            st_iso.layer_z_override = dict(fs.layer_z_override) or None
            st_iso.recompute_composite(lspec)
        iso_by_id[fs.id] = st_iso
        iso_states.append(st_iso)

        full_st: M2FrameState = fobj.m2_state
        for ldef in lspec.layers:
            if ldef.id in hidden_set:
                continue
            diff = full_st.layer_colors[ldef.id] != st_iso.layer_colors[ldef.id]
            if diff.any():
                ys, xs = np.nonzero(diff)
                pts = [(int(x), int(y)) for y, x in zip(ys.tolist(), xs.tolist())]
                findings.append(
                    {
                        "level": "warn",
                        "code": "hidden-layer-body-mismatch",
                        "frame": fs.id,
                        "layer": ldef.id,
                        "coords": pts,
                        "message": f"frame ({fs.id}): hiding {sorted(hidden_set)} mutated remaining layer {ldef.id!r} on {len(pts)} px.",
                    }
                )
    return iso_states, findings


# ---------------------------------------------------------------------------
# M2 CLI Helpers: `layers propose` & 5-Panel `layers preview`
# ---------------------------------------------------------------------------


def propose_layers(
    anatomy_path: str,
    out_path: Optional[str] = None,
    workspace_root: Optional[Path | str] = None,
) -> dict:
    """Propose a valid starter pixelsmith-layers/1 configuration from anatomy.json."""
    anat = load_anatomy(anatomy_path, workspace_root=workspace_root)
    has_mirror = any(pdef.mirror_of is not None for pdef in anat.parts.values())
    flip_policy = "in_place_same_layer" if has_mirror else "forbidden"

    layers_list = [
        {"id": "back_limbs", "name": "Back Limbs", "z": 20, "visible": True, "opacity": 255},
        {"id": "body", "name": "Body", "z": 30, "visible": True, "opacity": 255},
        {"id": "front_arms", "name": "Front Limbs", "z": 40, "visible": True, "opacity": 255},
    ]

    def _pick_layer(pid: str) -> str:
        pl = pid.lower()
        if "back" in pl or pl.startswith("left_"):
            return "back_limbs"
        if pl.startswith("right_"):
            return "front_arms"
        return "body"

    segs: Dict[str, Dict[str, Any]] = {}
    part_layer = {pid: _pick_layer(pid) for pid in anat.part_names}
    for pid in anat.part_names:
        m = anat.parts[pid].mirror_of
        if m is not None:
            part_layer[m] = part_layer[pid]

    for pid in anat.part_names:
        lid = part_layer[pid]
        m = anat.parts[pid].mirror_of
        sid = f"seg_{pid}"
        msid = f"seg_{m}" if m is not None else None
        segs[sid] = {"part": pid, "layer": lid, "mirror_segment": msid}

    try:
        rel_anat = anat.path.relative_to(anat.path.parent).as_posix()
    except ValueError:
        rel_anat = anat.path.name

    payload = {
        "schema": "pixelsmith-layers/1",
        "anatomy": rel_anat,
        "flip_x_policy": flip_policy,
        "segments_grid": None,
        "layers": layers_list,
        "segments": segs,
        "underpaint_contracts": [],
    }
    if out_path is not None:
        op = Path(out_path)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def preview_layers(
    layers_path: str,
    out_dir: Optional[str] = None,
    scale: int = 4,
    workspace_root: Optional[Path | str] = None,
) -> dict:
    """Render 5-panel M2 inspection suite (Panel 1 Master .. Panel 5 Composite vs Master)."""
    lspec = load_layers(layers_path, workspace_root=workspace_root)
    sc = max(1, int(scale))
    out = Path(out_dir) if out_dir else (lspec.path.parent / "out" / "layers_preview")
    out.mkdir(parents=True, exist_ok=True)
    h, w = lspec.height, lspec.width
    pal = lspec.anatomy_spec.master_grid.palette

    def _colorize(idx_arr: np.ndarray) -> np.ndarray:
        rgba = np.zeros((h, w, 4), dtype=np.uint8)
        op = idx_arr >= 0
        if op.any():
            pal_arr = np.array([[r, g, b, 255] for (r, g, b) in pal], dtype=np.uint8)
            rgba[op] = pal_arr[idx_arr[op]]
        return rgba

    def _save_rgba(arr: np.ndarray, name: str) -> Path:
        p = out / name
        Image.fromarray(arr, "RGBA").resize((w * sc, h * sc), Image.Resampling.NEAREST).save(p)
        return p

    # Panel 1: Master
    master_rgba = _colorize(lspec.anatomy_spec.master_grid.data)
    p1 = _save_rgba(master_rgba, "panel_1_master.png")

    # Panel 2: Expected Coverage ONLY over ghosted master
    p2_rgba = master_rgba.copy()
    p2_rgba[..., 3] = (p2_rgba[..., 3].astype(np.float32) * 0.35).astype(np.uint8)
    ecov_union = np.zeros((h, w), dtype=bool)
    p2_colors = [(255, 0, 220, 255), (0, 230, 255, 255), (255, 200, 0, 255)]
    for ci, uc in enumerate(lspec.contracts):
        p2_rgba[uc.expected_mask] = p2_colors[ci % len(p2_colors)]
        ecov_union |= uc.expected_mask
    p2 = _save_rgba(p2_rgba, "panel_2_expected_coverage.png")

    # Panel 3: Actual Underpaint + Diff vs Expected
    p3_rgba = master_rgba.copy()
    p3_rgba[..., 3] = (p3_rgba[..., 3].astype(np.float32) * 0.25).astype(np.uint8)
    up_union = np.zeros((h, w), dtype=bool)
    for uc in lspec.contracts:
        ug_p = load_grid(str(uc.underpaint_grid_path))
        if uc.underpaint_segments_path is not None:
            us_arr, _ = load_segments_grid(str(uc.underpaint_segments_path), segment_names=lspec.segment_names)
            m_up = us_arr == uc.segment_idx
        else:
            m_up = ug_p.data >= 0
        up_union |= m_up
        c_up = _colorize(ug_p.data)
        p3_rgba[m_up] = c_up[m_up]
    miss = ecov_union & ~up_union
    extra = up_union & ~ecov_union
    if miss.any():
        p3_rgba[miss] = (255, 40, 40, 255)
    if extra.any():
        p3_rgba[extra] = (255, 165, 0, 255)
    p3 = _save_rgba(p3_rgba, "panel_3_underpaint_and_diff.png")

    # Panel 4: Lower Layers with Occluding Front Layers Hidden (reveals hidden body underpaint cleanly!)
    occluder_layers = {lspec.segments[osid].layer for uc in lspec.contracts for osid in uc.allowed_occluders}
    p4_comp = np.full((h, w), TRANSPARENT, dtype=np.int16)
    for ldef in lspec.vis_layers_desc:
        if ldef.id in occluder_layers:
            continue
        c_l = lspec.f0_layer_colors[ldef.id]
        wr = (p4_comp < 0) & (c_l >= 0)
        p4_comp[wr] = c_l[wr]
    p4_rgba = _colorize(p4_comp)
    p4 = _save_rgba(p4_rgba, "panel_4_layer_occlusion_hidden.png")

    # Panel 5: Composite vs Master
    st0 = init_m2_frame0(lspec)
    comp_rgba = _colorize(st0.stack.comp_color)
    comp_diff = int((st0.stack.comp_color != lspec.anatomy_spec.master_grid.data).sum())
    p5 = _save_rgba(comp_rgba, "panel_5_composite_vs_master.png")

    # Segment ownership helper panel
    seg_cols = _distinct_colors(len(lspec.segment_names))
    seg_rgba = np.zeros((h, w, 4), dtype=np.uint8)
    for ldef in lspec.vis_layers_desc:
        top_m = st0.stack.top_layer_idx == ldef.index
        s_l = st0.layer_segments[ldef.id]
        for py, px in zip(*np.nonzero(top_m & (s_l >= 0))):
            seg_rgba[py, px, :3] = seg_cols[int(s_l[py, px])]
            seg_rgba[py, px, 3] = 255
    p_seg = _save_rgba(seg_rgba, "panel_segments_ownership.png")

    # Stitched 5-panel horizontal overview PNG
    cw, ch = w * sc, h * sc
    pad, label_h = 8, 16
    sheet = Image.new("RGBA", (5 * (cw + pad) + pad, ch + label_h + 2 * pad), (240, 240, 246, 255))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    titles = [
        "1: Master",
        "2: Expected Cov",
        "3: Underpaint+Diff",
        "4: Occluders Hidden",
        f"5: Comp (diff={comp_diff}px)",
    ]
    panels = [p1, p2, p3, p4, p5]
    bg_cell = Image.new("RGBA", (cw, ch), (220, 224, 232, 255))
    for i_p, (title, pp) in enumerate(zip(titles, panels)):
        cx = pad + i_p * (cw + pad)
        draw.text((cx, pad), title, fill=(30, 30, 50, 255), font=font)
        sheet.alpha_composite(bg_cell, (cx, pad + label_h))
        sheet.alpha_composite(Image.open(pp).convert("RGBA"), (cx, pad + label_h))
    overview_p = out / "layers_preview_5panel.png"
    sheet.convert("RGB").save(overview_p)

    meta = {
        "schema": "pixelsmith-layers-preview/1",
        "size": [w, h],
        "scale": sc,
        "composite_diff_px": comp_diff,
        "hidden_occluder_layers_panel4": sorted(occluder_layers),
        "panels": {
            "panel_1_master": str(p1),
            "panel_2_expected_coverage": str(p2),
            "panel_3_underpaint_and_diff": str(p3),
            "panel_4_layer_occlusion_hidden": str(p4),
            "panel_5_composite_vs_master": str(p5),
            "panel_segments_ownership": str(p_seg),
            "overview_5panel": str(overview_p),
        },
    }
    (out / "layers_preview.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta
