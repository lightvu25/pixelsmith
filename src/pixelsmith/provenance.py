"""Wave 3 (System A) — Multi-Hop Pixel Provenance, Operation Tape & Motion-Compensated Diff.

Strictly additive alongside existing single-hop `M1FrameState.prov`/`origin_coord` and
`M2FrameState.layer_prov`/`layer_origin`. When `trace_enabled=False`, default builds remain
100% byte-identical and existing single-hop B1/B3 invariants are never altered.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .grid import TRANSPARENT, Grid
from .palette import CHARSET, to_hex

TRACE_OPS_SCHEMA = "pixelsmith-trace-ops/1"

# Lineage class codes (uint8)
LINEAGE_EMPTY = 0
LINEAGE_MASTER_RIGID = 1
LINEAGE_MASTER_DISPLACED = 2
LINEAGE_UNDERPAINT_REVEAL = 3
LINEAGE_PATCH_PAINT = 4
LINEAGE_PATCH_RECOLOR = 5
LINEAGE_PATCH_COPY = 6
LINEAGE_RESTORE_FILL = 7
LINEAGE_VFX_SMEAR = 8
LINEAGE_UNKNOWN = 9
LINEAGE_LOCAL_DEFORM = 10

LINEAGE_NAMES: Dict[int, str] = {
    LINEAGE_EMPTY: "EMPTY",
    LINEAGE_MASTER_RIGID: "MASTER_RIGID",
    LINEAGE_MASTER_DISPLACED: "MASTER_DISPLACED",
    LINEAGE_UNDERPAINT_REVEAL: "UNDERPAINT_REVEAL",
    LINEAGE_PATCH_PAINT: "PATCH_PAINT",
    LINEAGE_PATCH_RECOLOR: "PATCH_RECOLOR",
    LINEAGE_PATCH_COPY: "PATCH_COPY",
    LINEAGE_RESTORE_FILL: "RESTORE_FILL",
    LINEAGE_VFX_SMEAR: "VFX_SMEAR",
    LINEAGE_UNKNOWN: "UNKNOWN",
    LINEAGE_LOCAL_DEFORM: "LOCAL_DEFORM",
}


def compute_stable_op_id(frame_id: str, source_file: str, op_ordinal: int, canonical_cmd: str) -> str:
    payload = f"{frame_id}|{source_file}|{op_ordinal}|{canonical_cmd}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:12]


@dataclass
class OperationRecord:
    op_id: int
    stable_op_id: str
    frame_id: str
    source_file: str
    line_no: int
    op_kind: str
    canonical_cmd: str
    layer: Optional[str] = None
    part: Optional[str] = None
    dx: int = 0
    dy: int = 0
    affected_px: int = 0
    motion_op_id: Optional[str] = None
    params: Optional[Dict[str, Any]] = None
    parent_op_ids: Optional[List[int]] = None

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "op_id": self.op_id,
            "stable_op_id": self.stable_op_id,
            "frame_id": self.frame_id,
            "source_file": self.source_file,
            "line_no": self.line_no,
            "op_kind": self.op_kind,
            "canonical_cmd": self.canonical_cmd,
            "layer": self.layer,
            "part": self.part,
            "dx": self.dx,
            "dy": self.dy,
            "affected_px": self.affected_px,
        }
        if self.motion_op_id is not None:
            d["motion_op_id"] = self.motion_op_id
        if self.params is not None:
            d["params"] = dict(self.params)
        if self.parent_op_ids is not None:
            d["parent_op_ids"] = list(self.parent_op_ids)
        return d


class BuildOpTable:
    """Append-only operation table (`pixelsmith-trace-ops/1`) for one animation/sprite build."""

    def __init__(
        self,
        spec_name: str,
        *,
        base_dag: Optional[Dict[str, Optional[str]]] = None,
        input_hashes: Optional[Dict[str, str]] = None,
        temporal_dag: Optional[Dict[str, List[str]]] = None,
    ) -> None:
        self.spec_name = spec_name
        self.base_dag: Dict[str, Optional[str]] = dict(base_dag or {})
        self.input_hashes: Dict[str, str] = dict(input_hashes or {})
        self.temporal_dag: Dict[str, List[str]] = {k: list(v) for k, v in (temporal_dag or {}).items()}
        self.ops: List[OperationRecord] = []
        self.repair_history: List[Dict[str, Any]] = []
        self._by_id: Dict[int, OperationRecord] = {}
        # Reserve op_id 0 as the root master load
        self.record(
            frame_id="master",
            source_file="master.pgrid",
            line_no=0,
            op_kind="init_master",
            canonical_cmd="load master.pgrid",
        )

    def record(
        self,
        *,
        frame_id: str,
        source_file: str,
        line_no: int,
        op_kind: str,
        canonical_cmd: str,
        layer: Optional[str] = None,
        part: Optional[str] = None,
        dx: int = 0,
        dy: int = 0,
        affected_px: int = 0,
        motion_op_id: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None,
        parent_op_ids: Optional[Sequence[int]] = None,
    ) -> int:
        op_id = len(self.ops)
        stable = compute_stable_op_id(frame_id, source_file, op_id, canonical_cmd)
        rec = OperationRecord(
            op_id=op_id,
            stable_op_id=stable,
            frame_id=frame_id,
            source_file=source_file,
            line_no=int(line_no),
            op_kind=op_kind,
            canonical_cmd=canonical_cmd,
            layer=layer,
            part=part,
            dx=int(dx),
            dy=int(dy),
            affected_px=int(affected_px),
            motion_op_id=motion_op_id,
            params=dict(params) if params is not None else None,
            parent_op_ids=[int(x) for x in parent_op_ids] if parent_op_ids is not None else None,
        )
        self.ops.append(rec)
        self._by_id[op_id] = rec
        return op_id

    def get(self, op_id: int) -> Optional[OperationRecord]:
        return self._by_id.get(int(op_id))

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "schema": TRACE_OPS_SCHEMA,
            "spec_name": self.spec_name,
            "base_dag": dict(self.base_dag),
            "input_hashes": dict(self.input_hashes),
            "ops": [op.to_dict() for op in self.ops],
            "repair_history": list(self.repair_history),
        }
        if self.temporal_dag:
            d["temporal_dag"] = {k: list(v) for k, v in self.temporal_dag.items()}
        return d


@dataclass
class PixelLineageLayer:
    """Per-pixel multi-hop provenance rasters for a single layer or flat/composite frame."""

    op_id_grid: np.ndarray        # (H, W) uint32 — last op writing or clearing cell
    lineage_class: np.ndarray     # (H, W) uint8  — LINEAGE_* code
    root_origin_xy: np.ndarray    # (H, W, 2) int16 — (-1, -1) if painted/empty
    root_origin_part: np.ndarray  # (H, W) int16  — Frame-0 canonical part idx or -1
    root_origin_layer: np.ndarray # (H, W) int16  — Frame-0 layer idx or -1
    hop_count: np.ndarray         # (H, W) uint16 — hops from root frame
    revealed_by_op_id: np.ndarray # (H, W) uint32 — upper-layer op that uncovered underpaint (0 if none)

    @property
    def height(self) -> int:
        return int(self.op_id_grid.shape[0])

    @property
    def width(self) -> int:
        return int(self.op_id_grid.shape[1])

    def copy(self) -> "PixelLineageLayer":
        return PixelLineageLayer(
            op_id_grid=self.op_id_grid.copy(),
            lineage_class=self.lineage_class.copy(),
            root_origin_xy=self.root_origin_xy.copy(),
            root_origin_part=self.root_origin_part.copy(),
            root_origin_layer=self.root_origin_layer.copy(),
            hop_count=self.hop_count.copy(),
            revealed_by_op_id=self.revealed_by_op_id.copy(),
        )

    @classmethod
    def blank(cls, h: int, w: int) -> "PixelLineageLayer":
        return cls(
            op_id_grid=np.zeros((h, w), dtype=np.uint32),
            lineage_class=np.full((h, w), LINEAGE_EMPTY, dtype=np.uint8),
            root_origin_xy=np.full((h, w, 2), -1, dtype=np.int16),
            root_origin_part=np.full((h, w), -1, dtype=np.int16),
            root_origin_layer=np.full((h, w), -1, dtype=np.int16),
            hop_count=np.zeros((h, w), dtype=np.uint16),
            revealed_by_op_id=np.zeros((h, w), dtype=np.uint32),
        )

    @classmethod
    def init_master(
        cls,
        color_arr: np.ndarray,
        *,
        part_grid: Optional[np.ndarray] = None,
        layer_idx: int = -1,
        master_op_id: int = 0,
        underpaint_mask: Optional[np.ndarray] = None,
        underpaint_op_id: Optional[int] = None,
    ) -> "PixelLineageLayer":
        h, w = color_arr.shape
        lin = cls.blank(h, w)
        op = color_arr >= 0
        ys, xs = np.nonzero(op)
        lin.lineage_class[ys, xs] = LINEAGE_MASTER_RIGID
        lin.op_id_grid[ys, xs] = np.uint32(master_op_id)
        lin.root_origin_xy[ys, xs, 0] = xs.astype(np.int16)
        lin.root_origin_xy[ys, xs, 1] = ys.astype(np.int16)
        if part_grid is not None:
            lin.root_origin_part[ys, xs] = part_grid[ys, xs].astype(np.int16)
        if layer_idx >= 0:
            lin.root_origin_layer[ys, xs] = np.int16(layer_idx)
        if underpaint_mask is not None and underpaint_op_id is not None:
            um = op & underpaint_mask
            lin.op_id_grid[um] = np.uint32(underpaint_op_id)
        return lin

    @classmethod
    def init_direct_grid(
        cls,
        color_arr: np.ndarray,
        *,
        op_id: int,
        part_grid: Optional[np.ndarray] = None,
        layer_idx: int = -1,
    ) -> "PixelLineageLayer":
        h, w = color_arr.shape
        lin = cls.blank(h, w)
        op = color_arr >= 0
        lin.lineage_class[op] = LINEAGE_PATCH_PAINT
        lin.op_id_grid[op] = np.uint32(op_id)
        if part_grid is not None:
            lin.root_origin_part[op] = part_grid[op].astype(np.int16)
        if layer_idx >= 0:
            lin.root_origin_layer[op] = np.int16(layer_idx)
        return lin

    def inherit(self) -> "PixelLineageLayer":
        """Inherit lineage across one FrameSpec.base hop (preserves root origin & op_id)."""
        nxt = self.copy()
        occ = nxt.lineage_class != LINEAGE_EMPTY
        nxt.hop_count[occ] = nxt.hop_count[occ] + np.uint16(1)
        return nxt

    # ------------------------------------------------- shared op transitions
    def apply_paint_cells(
        self,
        writes: Sequence[Tuple[int, int, int, int, bool]],
        op_id: int,
        *,
        vfx_smear: bool = False,
        local_deform: bool = False,
        layer_idx: int = -1,
    ) -> None:
        """Record per-cell paint/recolor/erase writes.

        Each tuple is `(x, y, new_col, new_part_idx, was_same_part_opaque)`.
        """
        oid = np.uint32(op_id)
        for px, py, col, pidx, same_part_op in writes:
            if col == TRANSPARENT:
                self.lineage_class[py, px] = LINEAGE_EMPTY
                self.op_id_grid[py, px] = oid
                self.root_origin_xy[py, px] = (-1, -1)
                self.root_origin_part[py, px] = -1
                self.root_origin_layer[py, px] = -1
                self.hop_count[py, px] = 0
                self.revealed_by_op_id[py, px] = 0
            elif same_part_op:
                # In-place recolor preserves root_origin_xy / part / layer!
                self.lineage_class[py, px] = (
                    LINEAGE_VFX_SMEAR
                    if vfx_smear
                    else (LINEAGE_LOCAL_DEFORM if local_deform else LINEAGE_PATCH_RECOLOR)
                )
                self.op_id_grid[py, px] = oid
                self.revealed_by_op_id[py, px] = 0
            else:
                self.lineage_class[py, px] = (
                    LINEAGE_VFX_SMEAR
                    if vfx_smear
                    else (LINEAGE_LOCAL_DEFORM if local_deform else LINEAGE_PATCH_PAINT)
                )
                self.op_id_grid[py, px] = oid
                self.root_origin_xy[py, px] = (-1, -1)
                self.root_origin_part[py, px] = np.int16(pidx)
                self.root_origin_layer[py, px] = np.int16(layer_idx)
                self.hop_count[py, px] = 0
                self.revealed_by_op_id[py, px] = 0

    def apply_replace_mask(self, mask: np.ndarray, *, to_transparent: bool, op_id: int) -> None:
        if not mask.any():
            return
        oid = np.uint32(op_id)
        if to_transparent:
            self.lineage_class[mask] = LINEAGE_EMPTY
            self.op_id_grid[mask] = oid
            self.root_origin_xy[mask] = (-1, -1)
            self.root_origin_part[mask] = -1
            self.root_origin_layer[mask] = -1
            self.hop_count[mask] = 0
            self.revealed_by_op_id[mask] = 0
        else:
            self.lineage_class[mask] = LINEAGE_PATCH_RECOLOR
            self.op_id_grid[mask] = oid

    def apply_shift(self, dx: int, dy: int, op_id: int, opaque_pre: np.ndarray) -> None:
        if dx == 0 and dy == 0:
            return
        h, w = self.height, self.width
        nxt = PixelLineageLayer.blank(h, w)
        oid = np.uint32(op_id)
        ys, xs = np.nonzero(opaque_pre)
        # Vacated sources remember the clearing op_id
        nxt.op_id_grid[ys, xs] = oid
        if len(ys):
            nys, nxs = ys + dy, xs + dx
            nxt.op_id_grid[nys, nxs] = oid
            # Preserve PAINT/RECOLOR/COPY/VFX identity or mark displaced master pixels
            src_cls = self.lineage_class[ys, xs]
            nxt.lineage_class[nys, nxs] = np.where(
                (src_cls == LINEAGE_MASTER_RIGID) | (src_cls == LINEAGE_MASTER_DISPLACED),
                LINEAGE_MASTER_DISPLACED,
                src_cls,
            ).astype(np.uint8)
            nxt.root_origin_xy[nys, nxs] = self.root_origin_xy[ys, xs]
            nxt.root_origin_part[nys, nxs] = self.root_origin_part[ys, xs]
            nxt.root_origin_layer[nys, nxs] = self.root_origin_layer[ys, xs]
            nxt.hop_count[nys, nxs] = self.hop_count[ys, xs]
        self._overwrite_from(nxt)

    def apply_flip_x(self, op_id: int, opaque_post: np.ndarray) -> None:
        oid = np.uint32(op_id)
        self.op_id_grid = self.op_id_grid[:, ::-1].copy()
        self.lineage_class = self.lineage_class[:, ::-1].copy()
        self.root_origin_xy = self.root_origin_xy[:, ::-1, :].copy()
        self.root_origin_part = self.root_origin_part[:, ::-1].copy()
        self.root_origin_layer = self.root_origin_layer[:, ::-1].copy()
        self.hop_count = self.hop_count[:, ::-1].copy()
        self.revealed_by_op_id = np.zeros_like(self.revealed_by_op_id)
        self.op_id_grid[opaque_post] = oid
        is_master = (self.lineage_class == LINEAGE_MASTER_RIGID) | (self.lineage_class == LINEAGE_MASTER_DISPLACED)
        self.lineage_class[opaque_post & is_master] = LINEAGE_MASTER_DISPLACED
        self.lineage_class[~opaque_post] = LINEAGE_EMPTY

    def apply_move_cells(
        self,
        lifted_src: Sequence[Tuple[int, int]],
        dx: int,
        dy: int,
        op_id: int,
        *,
        written_src: Optional[Iterable[Tuple[int, int]]] = None,
    ) -> None:
        if not lifted_src or (dx == 0 and dy == 0):
            return
        oid = np.uint32(op_id)
        snap = {}
        for sx, sy in lifted_src:
            snap[(sx, sy)] = (
                int(self.lineage_class[sy, sx]),
                int(self.root_origin_xy[sy, sx, 0]),
                int(self.root_origin_xy[sy, sx, 1]),
                int(self.root_origin_part[sy, sx]),
                int(self.root_origin_layer[sy, sx]),
                int(self.hop_count[sy, sx]),
            )
        # Clear lifted sources (record clearing op_id on vacated cells!)
        for sx, sy in lifted_src:
            self.lineage_class[sy, sx] = LINEAGE_EMPTY
            self.op_id_grid[sy, sx] = oid
            self.root_origin_xy[sy, sx] = (-1, -1)
            self.root_origin_part[sy, sx] = -1
            self.root_origin_layer[sy, sx] = -1
            self.hop_count[sy, sx] = 0
            self.revealed_by_op_id[sy, sx] = 0

        targets = lifted_src if written_src is None else list(written_src)
        for sx, sy in targets:
            tx, ty = sx + dx, sy + dy
            scls, ox, oy, opart, olay, ohop = snap[(sx, sy)]
            self.op_id_grid[ty, tx] = oid
            self.lineage_class[ty, tx] = (
                LINEAGE_MASTER_DISPLACED
                if scls in (LINEAGE_MASTER_RIGID, LINEAGE_MASTER_DISPLACED)
                else np.uint8(scls)
            )
            self.root_origin_xy[ty, tx] = (ox, oy)
            self.root_origin_part[ty, tx] = np.int16(opart)
            self.root_origin_layer[ty, tx] = np.int16(olay)
            self.hop_count[ty, tx] = np.uint16(ohop)
            self.revealed_by_op_id[ty, tx] = 0

    def apply_copy_cells(
        self,
        pairs: Sequence[Tuple[int, int, int, int, int]],  # (sx, sy, dx_t, dy_t, target_part_idx)
        op_id: int,
        *,
        layer_idx: int = -1,
    ) -> None:
        oid = np.uint32(op_id)
        snap = {
            (sx, sy): (
                int(self.root_origin_xy[sy, sx, 0]),
                int(self.root_origin_xy[sy, sx, 1]),
                int(self.root_origin_part[sy, sx]),
            )
            for sx, sy, _, _, _ in pairs
        }
        for sx, sy, tx, ty, pidx in pairs:
            ox, oy, _ = snap[(sx, sy)]
            self.op_id_grid[ty, tx] = oid
            self.lineage_class[ty, tx] = LINEAGE_PATCH_COPY
            self.root_origin_xy[ty, tx] = (ox, oy) if ox >= 0 else (sx, sy)
            self.root_origin_part[ty, tx] = np.int16(pidx)
            self.root_origin_layer[ty, tx] = np.int16(layer_idx)
            self.hop_count[ty, tx] = 0
            self.revealed_by_op_id[ty, tx] = 0

    def apply_warp_cells(
        self,
        lifted_src: Sequence[Tuple[int, int]],
        dst_to_src: Dict[Tuple[int, int], Tuple[int, int]],
        op_id: int,
    ) -> None:
        """Record a non-rigid local warp (1-to-1 shear/wave, many-to-1 squash, or 1-to-many stretch).

        Preserves Frame-0 `root_origin_xy`/`part`/`layer`/`hop_count` while tagging master-origin
        pixels as `LINEAGE_LOCAL_DEFORM` (10) and tagging vacated source cells with `op_id`.
        """
        if not lifted_src and not dst_to_src:
            return
        oid = np.uint32(op_id)
        needed_src = set(lifted_src) | set(dst_to_src.values())
        snap = {}
        for sx, sy in needed_src:
            snap[(sx, sy)] = (
                int(self.lineage_class[sy, sx]),
                int(self.root_origin_xy[sy, sx, 0]),
                int(self.root_origin_xy[sy, sx, 1]),
                int(self.root_origin_part[sy, sx]),
                int(self.root_origin_layer[sy, sx]),
                int(self.hop_count[sy, sx]),
            )
        for sx, sy in lifted_src:
            self.lineage_class[sy, sx] = LINEAGE_EMPTY
            self.op_id_grid[sy, sx] = oid
            self.root_origin_xy[sy, sx] = (-1, -1)
            self.root_origin_part[sy, sx] = -1
            self.root_origin_layer[sy, sx] = -1
            self.hop_count[sy, sx] = 0
            self.revealed_by_op_id[sy, sx] = 0
        for (tx, ty), src_xy in dst_to_src.items():
            scls, ox, oy, opart, olay, ohop = snap[src_xy]
            self.op_id_grid[ty, tx] = oid
            self.lineage_class[ty, tx] = (
                LINEAGE_LOCAL_DEFORM
                if scls in (LINEAGE_MASTER_RIGID, LINEAGE_MASTER_DISPLACED, LINEAGE_LOCAL_DEFORM)
                else np.uint8(scls)
            )
            self.root_origin_xy[ty, tx] = (ox, oy)
            self.root_origin_part[ty, tx] = np.int16(opart)
            self.root_origin_layer[ty, tx] = np.int16(olay)
            self.hop_count[ty, tx] = np.uint16(ohop)
            self.revealed_by_op_id[ty, tx] = 0

    def apply_restore_cells(
        self,
        cells: Sequence[Tuple[int, int, int, int, int]],  # (px, py, root_x, root_y, root_part_idx)
        op_id: int,
    ) -> None:
        oid = np.uint32(op_id)
        for px, py, rx, ry, rpart in cells:
            self.op_id_grid[py, px] = oid
            self.lineage_class[py, px] = LINEAGE_RESTORE_FILL
            self.root_origin_xy[py, px] = (rx, ry)
            self.root_origin_part[py, px] = np.int16(rpart)
            self.revealed_by_op_id[py, px] = 0

    def _overwrite_from(self, other: "PixelLineageLayer") -> None:
        self.op_id_grid = other.op_id_grid
        self.lineage_class = other.lineage_class
        self.root_origin_xy = other.root_origin_xy
        self.root_origin_part = other.root_origin_part
        self.root_origin_layer = other.root_origin_layer
        self.hop_count = other.hop_count
        self.revealed_by_op_id = other.revealed_by_op_id

    def unknown_opaque_count(self, opaque_mask: np.ndarray) -> int:
        bad = opaque_mask & ((self.lineage_class == LINEAGE_UNKNOWN) | (self.lineage_class == LINEAGE_EMPTY))
        return int(bad.sum())


def compute_m2_composite_lineage(
    layer_lineage: Dict[str, PixelLineageLayer],
    stack,
    lspec,
    *,
    f0_stack=None,
    base_stack=None,
    z_override: Optional[Mapping[str, int]] = None,
    ref_z_override: Optional[Mapping[str, int]] = None,
) -> PixelLineageLayer:
    """Flatten per-layer lineage through CompositeStack, tagging genuine UNDERPAINT_REVEAL cells."""
    h, w = lspec.height, lspec.width
    comp = PixelLineageLayer.blank(h, w)
    top_idx = stack.top_layer_idx  # (H, W) int16, index into lspec.layers (-1 if transparent)

    for l_idx, ldef in enumerate(lspec.layers):
        lid = ldef.id
        llin = layer_lineage[lid]
        m = top_idx == l_idx
        if not m.any():
            continue
        comp.op_id_grid[m] = llin.op_id_grid[m]
        comp.lineage_class[m] = llin.lineage_class[m]
        comp.root_origin_xy[m] = llin.root_origin_xy[m]
        comp.root_origin_part[m] = llin.root_origin_part[m]
        comp.root_origin_layer[m] = llin.root_origin_layer[m]
        comp.hop_count[m] = llin.hop_count[m]

    # Propagate most-recent clearing/erasing op_id onto transparent composite cells
    trans = top_idx < 0
    if trans.any():
        for ldef in lspec.layers_desc:
            llin = layer_lineage[ldef.id]
            fill_e = trans & (llin.op_id_grid > comp.op_id_grid)
            if fill_e.any():
                comp.op_id_grid[fill_e] = llin.op_id_grid[fill_e]

    # Classify UNDERPAINT_REVEAL: cell where top visible layer is genuinely BEHIND the layer in f0/base
    # (both in reference frame and in current frame under effective Z), and came from master/underpaint.
    ref_stack = f0_stack if f0_stack is not None else base_stack
    if ref_stack is not None:
        # Higher effective (z, index) occludes lower effective (z, index)
        cur_z_by_idx = np.array(
            [
                int(z_override[ld.id]) if (z_override is not None and ld.id in z_override) else int(ld.z)
                for ld in lspec.layers
            ],
            dtype=np.int32,
        )
        ref_z_by_idx = np.array(
            [
                int(ref_z_override[ld.id]) if (ref_z_override is not None and ld.id in ref_z_override) else int(ld.z)
                for ld in lspec.layers
            ],
            dtype=np.int32,
        )
        cur_has = top_idx >= 0
        ref_has = ref_stack.top_layer_idx >= 0
        both = cur_has & ref_has & (top_idx != ref_stack.top_layer_idx)
        ys, xs = np.nonzero(both)
        for py, px in zip(ys.tolist(), xs.tolist()):
            cur_li = int(top_idx[py, px])
            ref_li = int(ref_stack.top_layer_idx[py, px])
            if (int(ref_z_by_idx[cur_li]), cur_li) < (int(ref_z_by_idx[ref_li]), ref_li) and (
                int(cur_z_by_idx[cur_li]),
                cur_li,
            ) < (int(cur_z_by_idx[ref_li]), ref_li):
                ref_lid = lspec.layers[ref_li].id
                # Only tag UNDERPAINT_REVEAL if the revealed lower-layer pixel was static/master/underpaint
                if int(comp.lineage_class[py, px]) in (LINEAGE_MASTER_RIGID, LINEAGE_MASTER_DISPLACED):
                    comp.lineage_class[py, px] = LINEAGE_UNDERPAINT_REVEAL
                    # Look up which op on the upper occluding layer cleared (px, py)
                    rev_op = int(layer_lineage[ref_lid].op_id_grid[py, px])
                    if rev_op == 0:
                        # Scan any higher layer that was cleared at (px, py)
                        for hi_ld in lspec.layers:
                            if (int(cur_z_by_idx[hi_ld.index]), hi_ld.index) > (int(cur_z_by_idx[cur_li]), cur_li):
                                cand = int(layer_lineage[hi_ld.id].op_id_grid[py, px])
                                if cand > 0:
                                    rev_op = cand
                                    break
                    comp.revealed_by_op_id[py, px] = np.uint32(rev_op)
    return comp


# ---------------------------------------------------------------------------
# Serialization (.ptrace.npz + op_table.json) & Motion-Compensated Diff
# ---------------------------------------------------------------------------


def _encode_origin_delta(origin_xy: np.ndarray) -> np.ndarray:
    """Lossless delta encoding of (H, W, 2) root_origin_xy -> int16 (dx, dy) for high zlib compression.

    Sentinel (-1, -1) encodes as (-32768, -32768); valid (rx, ry) encodes as (rx - x, ry - y),
    which is (0, 0) on stationary pixels and constant (-dx, -dy) on rigidly moved parts!
    """
    h, w, _ = origin_xy.shape
    xs = np.arange(w, dtype=np.int16)[None, :]
    ys = np.arange(h, dtype=np.int16)[:, None]
    out = np.full((h, w, 2), -32768, dtype=np.int16)
    valid = origin_xy[..., 0] >= 0
    out[..., 0] = np.where(valid, origin_xy[..., 0] - xs, -32768).astype(np.int16)
    out[..., 1] = np.where(valid, origin_xy[..., 1] - ys, -32768).astype(np.int16)
    return out


def _decode_origin_delta(delta_xy: np.ndarray) -> np.ndarray:
    h, w, _ = delta_xy.shape
    xs = np.arange(w, dtype=np.int16)[None, :]
    ys = np.arange(h, dtype=np.int16)[:, None]
    valid = delta_xy[..., 0] != -32768
    out = np.full((h, w, 2), -1, dtype=np.int16)
    out[..., 0] = np.where(valid, delta_xy[..., 0] + xs, -1).astype(np.int16)
    out[..., 1] = np.where(valid, delta_xy[..., 1] + ys, -1).astype(np.int16)
    return out


def save_trace_bundle(
    out_dir: str | Path,
    spec,
    frames: Sequence[Any],
    op_table: BuildOpTable,
    *,
    motion_ctx: Optional[Any] = None,
    session: Optional[Any] = None,
) -> Dict[str, Any]:
    """Write `trace/op_table.json` and compact delta-encoded `trace/<name>_kk.ptrace.npz` per frame."""
    import io

    tdir = Path(out_dir) / "trace"
    ops_path = tdir / "op_table.json"
    ops_bytes = (json.dumps(op_table.to_dict(), indent=2) + "\n").encode("utf-8")
    if session is not None:
        session.write_atomic_bytes(("trace",), "op_table.json", ops_bytes)
    else:
        tdir.mkdir(parents=True, exist_ok=True)
        ops_path.write_bytes(ops_bytes)

    motion_state_path: Optional[str] = None
    if motion_ctx is not None:
        mp = tdir / "motion_state.json"
        mp_bytes = (json.dumps(motion_ctx.to_dict(), indent=2) + "\n").encode("utf-8")
        if session is not None:
            session.write_atomic_bytes(("trace",), "motion_state.json", mp_bytes)
        else:
            mp.write_bytes(mp_bytes)
        motion_state_path = str(mp)

    npz_paths: List[str] = []
    for idx, rf in enumerate(frames):
        lin = _frame_composite_lineage(rf)
        if lin is None:
            continue
        payload: Dict[str, np.ndarray] = {
            "op_id_grid": lin.op_id_grid,
            "lineage_class": lin.lineage_class,
            "root_origin_delta": _encode_origin_delta(lin.root_origin_xy),
            "root_origin_part": lin.root_origin_part,
            "root_origin_layer": lin.root_origin_layer,
            "hop_count": lin.hop_count,
            "revealed_by_op_id": lin.revealed_by_op_id,
        }
        if rf.m2_state is not None and getattr(rf.m2_state, "layer_lineage", None) and spec.layers_spec is not None:
            for l_idx, ldef in enumerate(spec.layers_spec.layers):
                ll = rf.m2_state.layer_lineage.get(ldef.id)
                if ll is not None:
                    payload[f"l{l_idx}_op_id"] = ll.op_id_grid
                    payload[f"l{l_idx}_class"] = ll.lineage_class
                    payload[f"l{l_idx}_origin_delta"] = _encode_origin_delta(ll.root_origin_xy)
        fname = f"{spec.name}_{idx:02d}.ptrace.npz"
        fp = tdir / fname
        if session is not None:
            buf = io.BytesIO()
            np.savez_compressed(buf, **payload)
            session.write_atomic_bytes(("trace",), fname, buf.getvalue())
        else:
            np.savez_compressed(str(fp), **payload)
        npz_paths.append(str(fp))

    return {"op_table": str(ops_path), "frames": npz_paths, "motion_state": motion_state_path}


def load_trace_frame(path: str | Path) -> PixelLineageLayer:
    with np.load(str(path)) as data:
        origin_xy = (
            _decode_origin_delta(data["root_origin_delta"].astype(np.int16))
            if "root_origin_delta" in data
            else data["root_origin_xy"].astype(np.int16)
        )
        return PixelLineageLayer(
            op_id_grid=data["op_id_grid"].astype(np.uint32),
            lineage_class=data["lineage_class"].astype(np.uint8),
            root_origin_xy=origin_xy,
            root_origin_part=data["root_origin_part"].astype(np.int16),
            root_origin_layer=data["root_origin_layer"].astype(np.int16),
            hop_count=data["hop_count"].astype(np.uint16),
            revealed_by_op_id=data["revealed_by_op_id"].astype(np.uint32),
        )


def _frame_composite_lineage(rf) -> Optional[PixelLineageLayer]:
    if getattr(rf, "lineage", None) is not None:
        return rf.lineage
    if rf.m2_state is not None and getattr(rf.m2_state, "lineage", None) is not None:
        return rf.m2_state.lineage
    if rf.m1_state is not None and getattr(rf.m1_state, "lineage", None) is not None:
        return rf.m1_state.lineage
    return None


def write_mc_diff_sheet(frames: Sequence[Any], path: str | Path, scale: int) -> None:
    """Provenance-backed Motion-Compensated Diff sheet (`*_mcdiff.png`).

    Color key:
      - dim neutral gray: rigid/displaced master pixels matching root color (motion accounted for)
      - soft blue (90,170,255): procedural LOCAL_DEFORM (shear/squash/wave)
      - magenta (255,0,255): genuine PATCH_PAINT / PATCH_COPY
      - yellow  (255,220,0): in-place PATCH_RECOLOR
      - teal    (0,210,190): UNDERPAINT_REVEAL / RESTORE_FILL
      - orange  (255,140,0): declared VFX_SMEAR
      - cyan    (0,200,255): erased opaque cell vs previous frame
      - red     (255,30,30): UNKNOWN lineage anomaly
    """
    if len(frames) < 2:
        return
    g0 = frames[0].grid
    cell_w, cell_h = g0.width * scale, g0.height * scale
    pad, label = 6, 12
    n = len(frames) - 1
    cols = min(n, 8)
    rows = (n + cols - 1) // cols
    W = cols * (cell_w + pad) + pad
    H = rows * (cell_h + label + pad) + pad
    sheet = Image.new("RGBA", (W, H), (236, 236, 242, 255))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()

    for k in range(1, len(frames)):
        prev_g = frames[k - 1].grid
        cur_rf = frames[k]
        cur_g = cur_rf.grid
        lin = _frame_composite_lineage(cur_rf)
        i = k - 1
        cx, cy = pad + (i % cols) * (cell_w + pad), pad + (i // cols) * (cell_h + label + pad)

        base = np.asarray(cur_g.to_image(1)).astype(np.float64)
        bg = np.array([236, 236, 242, 255], dtype=np.float64)
        faded = base.copy()
        op = cur_g.data >= 0
        faded[op] = faded[op] * 0.35 + bg * 0.65
        faded[~op] = bg

        non_rigid_cnt = 0
        if lin is not None:
            cls = lin.lineage_class
            m_deform = op & (cls == LINEAGE_LOCAL_DEFORM)
            m_paint = op & ((cls == LINEAGE_PATCH_PAINT) | (cls == LINEAGE_PATCH_COPY))
            m_recol = op & (cls == LINEAGE_PATCH_RECOLOR)
            m_rev = op & ((cls == LINEAGE_UNDERPAINT_REVEAL) | (cls == LINEAGE_RESTORE_FILL))
            m_vfx = op & (cls == LINEAGE_VFX_SMEAR)
            m_unk = op & ((cls == LINEAGE_UNKNOWN) | (cls == LINEAGE_EMPTY))
            m_erase = (~op) & (prev_g.data >= 0) & (lin.op_id_grid > 0)
            faded[m_deform] = (90, 170, 255, 255)
            faded[m_paint] = (255, 0, 255, 255)
            faded[m_recol] = (255, 220, 0, 255)
            faded[m_rev] = (0, 210, 190, 255)
            faded[m_vfx] = (255, 140, 0, 255)
            faded[m_erase] = (0, 200, 255, 255)
            faded[m_unk] = (255, 30, 30, 255)
            non_rigid_cnt = int((m_deform | m_paint | m_recol | m_rev | m_vfx | m_unk).sum())
        else:
            changed = prev_g.data != cur_g.data
            faded[changed & op] = (255, 0, 255, 255)
            faded[changed & (~op)] = (0, 200, 255, 255)
            non_rigid_cnt = int(changed.sum())

        draw.text((cx, cy), f"{cur_rf.spec.id} mc:{non_rigid_cnt}px", fill=(40, 40, 60, 255), font=font)
        im = Image.fromarray(faded.astype(np.uint8), "RGBA").resize((cell_w, cell_h), Image.Resampling.NEAREST)
        sheet.alpha_composite(im, (cx, cy + label))

    sheet.convert("RGB").save(path, format="PNG")


# ---------------------------------------------------------------------------
# Trace Query (`pixelsmith trace`)
# ---------------------------------------------------------------------------


def query_trace(
    spec,
    frames: Sequence[Any],
    op_table: BuildOpTable,
    frame_id: str,
    *,
    at: Optional[Tuple[int, int]] = None,
    region: Optional[Tuple[int, int, int, int]] = None,
    layer: Optional[str] = None,
) -> Dict[str, Any]:
    """Query pixel-exact or region provenance on a resolved traced animation."""
    rf_map = {rf.spec.id: rf for rf in frames}
    if frame_id not in rf_map:
        raise ValueError(f"unknown frame {frame_id!r}; known: {', '.join(rf_map)}")
    rf = rf_map[frame_id]
    grid: Grid = rf.grid

    if layer is not None:
        if rf.m2_state is None or spec.layers_spec is None or layer not in rf.m2_state.layer_lineage:
            raise ValueError(f"layer {layer!r} not available on frame {frame_id!r}")
        lin = rf.m2_state.layer_lineage[layer]
        c_arr = rf.m2_state.layer_colors[layer]
        p_arr = rf.m2_state.layer_parts[layer]
    else:
        lin = _frame_composite_lineage(rf)
        if lin is None:
            raise ValueError(f"frame {frame_id!r} has no provenance trace attached")
        c_arr = grid.data
        if rf.m2_state is not None:
            p_arr = rf.m2_state.stack.comp_part
        elif rf.m1_state is not None:
            p_arr = rf.m1_state.part_grid
        else:
            p_arr = None

    part_names = spec.anatomy_spec.part_names if spec.anatomy_spec is not None else []
    layer_names = [ld.id for ld in spec.layers_spec.layers] if spec.layers_spec is not None else []

    def _cell_info(x: int, y: int) -> Dict[str, Any]:
        if not (0 <= x < grid.width and 0 <= y < grid.height):
            raise ValueError(f"coordinate ({x},{y}) outside {grid.width}x{grid.height}")
        col = int(c_arr[y, x])
        ch = "." if col < 0 else CHARSET[col]
        hx = "transparent" if col < 0 else to_hex(grid.palette[col])
        cls_code = int(lin.lineage_class[y, x])
        cls_name = LINEAGE_NAMES.get(cls_code, "UNKNOWN")
        oid = int(lin.op_id_grid[y, x])
        rec = op_table.get(oid)
        rev_oid = int(lin.revealed_by_op_id[y, x])
        rev_rec = op_table.get(rev_oid) if rev_oid > 0 else None
        vis_layer: Optional[str] = layer
        if vis_layer is None and rf.m2_state is not None:
            ti = int(rf.m2_state.stack.top_layer_idx[y, x])
            vis_layer = layer_names[ti] if 0 <= ti < len(layer_names) else None
        owner_part: Optional[str] = None
        if p_arr is not None:
            pi = int(p_arr[y, x])
            if 0 <= pi < len(part_names):
                owner_part = part_names[pi]
            elif pi == -2:
                owner_part = "UNKNOWN"
        rx, ry = int(lin.root_origin_xy[y, x, 0]), int(lin.root_origin_xy[y, x, 1])
        root_p_idx = int(lin.root_origin_part[y, x])
        root_part = part_names[root_p_idx] if 0 <= root_p_idx < len(part_names) else None

        # Gather 4-connected neighbor underpaint reveals for immediate forensic context
        nbr_reveals: List[Dict[str, Any]] = []
        if layer is None:
            for dx_n, dy_n in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx_n, y + dy_n
                if 0 <= nx < grid.width and 0 <= ny < grid.height:
                    if int(lin.lineage_class[ny, nx]) == LINEAGE_UNDERPAINT_REVEAL:
                        n_oid = int(lin.op_id_grid[ny, nx])
                        n_rev = int(lin.revealed_by_op_id[ny, nx])
                        n_rec = op_table.get(n_oid)
                        n_rev_rec = op_table.get(n_rev) if n_rev > 0 else None
                        nbr_reveals.append({
                            "coord": [nx, ny],
                            "src_op": f"{n_rec.source_file}:{n_rec.line_no}" if n_rec else f"op:{n_oid}",
                            "revealed_by": f"{n_rev_rec.source_file}:{n_rev_rec.line_no}" if n_rev_rec else None,
                            "revealed_cmd": n_rev_rec.canonical_cmd if n_rev_rec else None,
                        })

        return {
            "frame": frame_id,
            "coord": [x, y],
            "color_char": ch,
            "color_hex": hx,
            "visible_layer": vis_layer,
            "owner_part": owner_part,
            "lineage_class": cls_name,
            "root_origin": [rx, ry] if rx >= 0 else None,
            "root_part": root_part,
            "hop_count": int(lin.hop_count[y, x]),
            "op_id": oid,
            "op": rec.to_dict() if rec else None,
            "revealed_by": rev_rec.to_dict() if rev_rec else None,
            "neighbor_underpaint_reveals": nbr_reveals,
        }

    if at is not None:
        return {"mode": "point", "cell": _cell_info(at[0], at[1])}

    if region is not None:
        rx, ry, rw, rh = region
        x0, y0 = max(0, rx), max(0, ry)
        x1, y1 = min(grid.width, rx + rw), min(grid.height, ry + rh)
        class_counts: Dict[str, int] = {}
        op_counts: Dict[str, int] = {}
        sample_cells: List[Dict[str, Any]] = []
        for py in range(y0, y1):
            for px in range(x0, x1):
                cls_name = LINEAGE_NAMES.get(int(lin.lineage_class[py, px]), "UNKNOWN")
                if cls_name == "EMPTY":
                    continue
                class_counts[cls_name] = class_counts.get(cls_name, 0) + 1
                oid = int(lin.op_id_grid[py, px])
                rec = op_table.get(oid)
                key = f"{rec.source_file}:{rec.line_no} ({rec.op_kind})" if rec else f"op:{oid}"
                op_counts[key] = op_counts.get(key, 0) + 1
                if len(sample_cells) < 16:
                    sample_cells.append(_cell_info(px, py))
        return {
            "mode": "region",
            "frame": frame_id,
            "region": [x0, y0, x1 - x0, y1 - y0],
            "layer": layer,
            "class_counts": class_counts,
            "op_counts": op_counts,
            "samples": sample_cells,
        }

    # Whole-frame summary
    op = c_arr >= 0
    class_counts = {}
    for code, name in LINEAGE_NAMES.items():
        if code == LINEAGE_EMPTY:
            continue
        cnt = int((op & (lin.lineage_class == code)).sum())
        if cnt:
            class_counts[name] = cnt
    return {
        "mode": "frame",
        "frame": frame_id,
        "layer": layer,
        "opaque_pixels": int(op.sum()),
        "unknown_opaque_pixels": lin.unknown_opaque_count(op),
        "class_counts": class_counts,
    }


def format_trace_query(res: Dict[str, Any]) -> str:
    mode = res["mode"]
    if mode == "point":
        c = res["cell"]
        op = c["op"]
        op_s = f"{op['source_file']}:{op['line_no']}" if op else f"op:{c['op_id']}"
        root_s = f"({c['root_origin'][0]},{c['root_origin'][1]})" if c["root_origin"] else "none"
        parts = [
            f"{c['frame']} ({c['coord'][0]},{c['coord'][1]})",
            f"c={c['color_char']}({c['color_hex']})",
        ]
        if c["visible_layer"]:
            parts.append(f"vis={c['visible_layer']}")
        if c["owner_part"]:
            parts.append(f"owner={c['owner_part']}")
        parts.extend([
            f"class={c['lineage_class']}",
            f"root={root_s}",
            f"op={op_s}",
        ])
        if op and op.get("motion_op_id"):
            parts.append(f"motion_op={op['motion_op_id']}")
        if op and op.get("params") is not None:
            parts.append(f"params={json.dumps(op['params'], sort_keys=True, separators=(',', ':'))}")
        if c["revealed_by"]:
            rb = c["revealed_by"]
            parts.append(f"revealed_by={rb['source_file']}:{rb['line_no']}({rb['canonical_cmd']})")
        if c["neighbor_underpaint_reveals"]:
            nr = c["neighbor_underpaint_reveals"][0]
            via = f" via {nr['revealed_by']}" if nr["revealed_by"] else ""
            parts.append(f"[neighbor ({nr['coord'][0]},{nr['coord'][1]}) UNDERPAINT_REVEAL src={nr['src_op']}{via}]")
        return " ".join(parts)
    if mode == "region":
        r = res["region"]
        cls_s = ", ".join(f"{k}={v}" for k, v in sorted(res["class_counts"].items())) or "empty"
        ops_s = "; ".join(f"{k}:{v}px" for k, v in sorted(res["op_counts"].items())) or "none"
        return f"{res['frame']} region {r[0]},{r[1]},{r[2]},{r[3]}: classes=[{cls_s}] ops=[{ops_s}]"
    cls_s = ", ".join(f"{k}={v}" for k, v in sorted(res["class_counts"].items())) or "empty"
    return (
        f"{res['frame']}: opaque={res['opaque_pixels']}px unknown={res['unknown_opaque_pixels']}px "
        f"classes=[{cls_s}]"
    )
