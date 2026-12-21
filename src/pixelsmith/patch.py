"""Patches: derive a new frame from an existing one with small, validated edits.

Frames are made by *patching* a base frame, never by redrawing, so the palette,
proportions and style carry over. Errors name the offending line so an agent
can fix a patch without guessing.

Commands (one per line, ``#`` starts a comment):

    at X,Y                   paste the pixel rows that follow (until a blank line)
    move X,Y,W,H by DX,DY    move a rectangle; the vacated area becomes transparent
    copy X,Y,W,H to X2,Y2    copy a rectangle to a new top-left corner
    shift DX,DY              move the whole frame (error if pixels would fall off)
    set X,Y C                set one pixel to palette char C ('.' = transparent)
    fill X,Y,W,H C           fill a rectangle
    replace A B              recolor every pixel of palette char A to B
    flip x                   mirror the frame horizontally

In pasted rows: '.' = transparent, '~' = keep what is already there, any palette
character = that color. Pasting and moving only overwrite with opaque pixels
('.' never erases), except `set`/`fill`, which write exactly what you give.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .anatomy import PatchError, SpecError  # noqa: F401
from .grid import TRANSPARENT, Grid
from .palette import CHARSET
from .provenance import BuildOpTable, PixelLineageLayer
from .vfx_ops import apply_flat_vfx, is_vfx_command, parse_vfx_command

_INT = r"(-?\d+)"
_NUM = r"(-?\d+(?:\.\d+)?)"
_SEP = r"\s*,\s*"
_RE_AT = re.compile(rf"^at\s+{_INT}{_SEP}{_INT}(?:\s+(.*))?$")
_RE_MOVE = re.compile(rf"^move\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+by\s+{_INT}{_SEP}{_INT}$")
_RE_COPY = re.compile(rf"^copy\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+to\s+{_INT}{_SEP}{_INT}$")
_RE_SHIFT = re.compile(rf"^shift\s+{_INT}{_SEP}{_INT}$")
_RE_SET = re.compile(rf"^set\s+{_INT}{_SEP}{_INT}\s+(\S)$")
_RE_FILL = re.compile(rf"^fill\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+(\S)(?:\s+(.*))?$")
_RE_DEFORM_CLEAR = re.compile(rf"^deform_clear\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}(?:\s+(.*))?$")
_RE_REPLACE = re.compile(r"^replace\s+(\S)\s+(\S)$")
_RE_FLIP = re.compile(r"^flip\s+x$")
_RE_ROTATE = re.compile(
    rf"^rotate\s+{_INT}{_SEP}{_INT}{_SEP}{_INT}{_SEP}{_INT}\s+by\s+{_NUM}\s+around\s+{_NUM}{_SEP}{_NUM}$"
)
_RE_ANAT_ONLY = re.compile(r"^(layer|own|move_part|move_segment|rotate_part|rotate_segment|restore|expose)\b")
_RE_ROW = re.compile(r"^[0-9a-zA-Z.~]+$")


@dataclass
class PatchResult:
    grid: Grid
    changed_pixels: int
    commands: int
    lineage: Optional[PixelLineageLayer] = None


def _color(ch: str, palette_size: int, lineno: int, allow_keep: bool = False) -> int:
    if ch == ".":
        return TRANSPARENT
    if allow_keep and ch == "~":
        return -2
    pos = CHARSET.find(ch)
    if pos < 0 or pos >= palette_size:
        raise PatchError(
            f"line {lineno}: {ch!r} is not a palette color (palette has {palette_size}: {CHARSET[:palette_size]!r})"
        )
    return pos


def _check_rect(
    g: Grid, x: int, y: int, w: int, h: int, lineno: int, what: str, code: str = "rect-out-of-bounds"
) -> None:
    if w < 1 or h < 1:
        raise PatchError(f"line {lineno}: {what} has non-positive size {w}x{h}", code=code)
    if x < 0 or y < 0 or x + w > g.width or y + h > g.height:
        raise PatchError(
            f"line {lineno}: {what} ({x},{y},{w},{h}) is outside the {g.width}x{g.height} canvas",
            code=code,
        )


def _paste(
    g: Grid, block: np.ndarray, x: int, y: int, lineno: int, what: str, code: str = "rect-out-of-bounds"
) -> None:
    """Paste a block where -2 = keep, -1 = transparent (no-op), >=0 = color."""
    h, w = block.shape
    _check_rect(g, x, y, w, h, lineno, what, code=code)
    region = g.data[y : y + h, x : x + w]
    write = block >= 0
    region[write] = block[write]


def apply_patch(
    base: Grid,
    text: str,
    *,
    base_lineage: Optional[PixelLineageLayer] = None,
    op_table: Optional[BuildOpTable] = None,
    frame_id: str = "f0",
    source_file: str = "patch",
    rotate_collision_policy: str = "over",
    rotate_bounds_policy: str = "clip",
    rotate_stats_out: Optional[dict[str, int]] = None,
    anchors_data: Optional[Dict[str, Any]] = None,
    ground_y: Optional[int] = None,
    clamp_ground_y: Optional[int] = None,
    prev_frame_ids: Sequence[str] = (),
) -> PatchResult:
    g = base.copy()
    lin: Optional[PixelLineageLayer] = None
    if op_table is not None:
        lin = base_lineage.inherit() if base_lineage is not None else PixelLineageLayer.init_master(base.data)
    n = len(g.palette)
    lines = text.split("\n")
    i = 0
    commands = 0
    while i < len(lines):
        lineno = i + 1
        raw = lines[i].rstrip("\r")
        cmd = raw.split("#", 1)[0].strip()
        i += 1
        if not cmd:
            continue

        m = _RE_AT.match(cmd)
        if m:
            x, y = int(m.group(1)), int(m.group(2))
            rest = (m.group(3) or "").strip()
            flags = rest.split() if rest else []
            if any(f != "--deform" for f in flags):
                raise PatchError(f"line {lineno}: invalid flags on 'at': {flags!r}", code="invalid-patch-syntax")
            is_deform = "--deform" in flags
            rows: List[str] = []
            while i < len(lines):
                row = lines[i].rstrip("\r").strip()
                if not row:
                    break
                if row.startswith("#"):
                    i += 1
                    continue
                if not _RE_ROW.match(row):
                    break  # next command (contains spaces, commas, etc.)
                rows.append(row)
                i += 1
            if not rows:
                raise PatchError(f"line {lineno}: 'at' has no pixel rows after it")
            width = len(rows[0])
            for k, row in enumerate(rows):
                if len(row) != width:
                    raise PatchError(
                        f"line {lineno}: pasted row {k} has length {len(row)}, expected {width} "
                        "(all rows in one block must have equal length)"
                    )
            block = np.array(
                [[_color(ch, n, lineno + 1 + k, allow_keep=True) for ch in row] for k, row in enumerate(rows)],
                dtype=np.int16,
            )
            pre_op = g.data[y : y + len(rows), x : x + width].copy() >= 0 if lin is not None and 0 <= x and 0 <= y and x + width <= g.width and y + len(rows) <= g.height else None
            _paste(g, block, x, y, lineno, "pasted block")
            if lin is not None and op_table is not None:
                writes = []
                for dy_r in range(len(rows)):
                    for dx_r in range(width):
                        bv = int(block[dy_r, dx_r])
                        if bv >= 0:
                            was_op = bool(pre_op[dy_r, dx_r]) if pre_op is not None else False
                            writes.append((x + dx_r, y + dy_r, bv, -1, was_op))
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="at:deform" if is_deform else "at", canonical_cmd=cmd, affected_px=len(writes),
                )
                lin.apply_paint_cells(writes, oid, local_deform=is_deform)
            commands += 1
            continue

        m = _RE_MOVE.match(cmd)
        if m:
            x, y, w, h, dx, dy = (int(v) for v in m.groups())
            _check_rect(g, x, y, w, h, lineno, "move source", code="rect-out-of-bounds")
            _check_rect(g, x + dx, y + dy, w, h, lineno, "move destination", code="move-out-of-bounds")
            block = g.data[y : y + h, x : x + w].copy()
            g.data[y : y + h, x : x + w] = TRANSPARENT
            _paste(g, block, x + dx, y + dy, lineno, "move destination", code="move-out-of-bounds")
            if lin is not None and op_table is not None:
                ys, xs = np.nonzero(block >= 0)
                lifted = [(int(x + sx), int(y + sy)) for sy, sx in zip(ys.tolist(), xs.tolist())]
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="move", canonical_cmd=cmd, dx=dx, dy=dy, affected_px=len(lifted),
                )
                lin.apply_move_cells(lifted, dx, dy, oid)
            commands += 1
            continue

        m = _RE_COPY.match(cmd)
        if m:
            x, y, w, h, x2, y2 = (int(v) for v in m.groups())
            _check_rect(g, x, y, w, h, lineno, "copy source", code="rect-out-of-bounds")
            _check_rect(g, x2, y2, w, h, lineno, "copy destination", code="move-out-of-bounds")
            block = g.data[y : y + h, x : x + w].copy()
            _paste(g, block, x2, y2, lineno, "copy destination", code="move-out-of-bounds")
            if lin is not None and op_table is not None:
                ys, xs = np.nonzero(block >= 0)
                pairs = [(int(x + sx), int(y + sy), int(x2 + sx), int(y2 + sy), -1) for sy, sx in zip(ys.tolist(), xs.tolist())]
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="copy", canonical_cmd=cmd, affected_px=len(pairs),
                )
                lin.apply_copy_cells(pairs, oid)
            commands += 1
            continue

        m = _RE_SHIFT.match(cmd)
        if m:
            dx, dy = int(m.group(1)), int(m.group(2))
            h, w = g.data.shape
            shifted = np.full_like(g.data, TRANSPARENT)
            op_pre = g.data >= 0
            ys, xs = np.nonzero(op_pre)
            nys, nxs = ys + dy, xs + dx
            ok = (nys >= 0) & (nys < h) & (nxs >= 0) & (nxs < w)
            if not ok.all():
                raise PatchError(
                    f"line {lineno}: shift {dx},{dy} would push {int((~ok).sum())} opaque pixel(s) off the canvas"
                )
            shifted[nys, nxs] = g.data[ys, xs]
            g.data = shifted
            if lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="shift", canonical_cmd=cmd, dx=dx, dy=dy, affected_px=int(len(ys)),
                )
                lin.apply_shift(dx, dy, oid, op_pre)
            commands += 1
            continue

        m = _RE_SET.match(cmd)
        if m:
            x, y = int(m.group(1)), int(m.group(2))
            _check_rect(g, x, y, 1, 1, lineno, "set")
            was_op = int(g.data[y, x]) >= 0
            col = _color(m.group(3), n, lineno)
            g.data[y, x] = col
            if lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="set", canonical_cmd=cmd, affected_px=1,
                )
                lin.apply_paint_cells([(x, y, col, -1, was_op and col >= 0)], oid)
            commands += 1
            continue

        m = _RE_FILL.match(cmd)
        if m:
            x, y, w, h = (int(v) for v in m.groups()[:4])
            rest = (m.group(6) or "").strip()
            flags = rest.split() if rest else []
            if any(f != "--deform" for f in flags):
                raise PatchError(f"line {lineno}: invalid flags on 'fill': {flags!r}", code="invalid-patch-syntax")
            is_deform = "--deform" in flags
            _check_rect(g, x, y, w, h, lineno, "fill")
            pre_sub = g.data[y : y + h, x : x + w].copy() >= 0 if lin is not None else None
            col = _color(m.group(5), n, lineno)
            g.data[y : y + h, x : x + w] = col
            if lin is not None and op_table is not None:
                writes = [
                    (x + dx_r, y + dy_r, col, -1, bool(pre_sub[dy_r, dx_r]) and col >= 0)
                    for dy_r in range(h) for dx_r in range(w)
                ]
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="fill:deform" if is_deform else "fill", canonical_cmd=cmd, affected_px=len(writes),
                )
                lin.apply_paint_cells(writes, oid, local_deform=is_deform)
            commands += 1
            continue

        m = _RE_DEFORM_CLEAR.match(cmd)
        if m:
            x, y, w, h = (int(v) for v in m.groups()[:4])
            rest = (m.group(5) or "").strip()
            if rest:
                raise PatchError(
                    f"line {lineno}: 'deform_clear' layer/segment targets require layers.json (got {rest!r})",
                    code="invalid-patch-syntax",
                )
            _check_rect(g, x, y, w, h, lineno, "deform_clear")
            pre_sub = g.data[y : y + h, x : x + w].copy() >= 0
            g.data[y : y + h, x : x + w] = TRANSPARENT
            if lin is not None and op_table is not None:
                writes = [
                    (x + dx_r, y + dy_r, TRANSPARENT, -1, False)
                    for dy_r in range(h) for dx_r in range(w) if bool(pre_sub[dy_r, dx_r])
                ]
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="deform_clear", canonical_cmd=cmd, affected_px=len(writes),
                )
                if writes:
                    lin.apply_paint_cells(writes, oid)
            commands += 1
            continue
        if cmd.startswith("deform_clear"):
            raise PatchError(f"line {lineno}: invalid deform_clear syntax {cmd!r}", code="invalid-patch-syntax")

        m = _RE_REPLACE.match(cmd)
        if m:
            a = _color(m.group(1), n, lineno)
            b = _color(m.group(2), n, lineno)
            if a == TRANSPARENT:
                raise PatchError(f"line {lineno}: replace cannot take '.' as the source color")
            rmask = g.data == a
            g.data[rmask] = b
            if lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="replace", canonical_cmd=cmd, affected_px=int(rmask.sum()),
                )
                lin.apply_replace_mask(rmask, to_transparent=(b == TRANSPARENT), op_id=oid)
            commands += 1
            continue

        if _RE_FLIP.match(cmd):
            g.data = g.data[:, ::-1].copy()
            if lin is not None and op_table is not None:
                oid = op_table.record(
                    frame_id=frame_id, source_file=source_file, line_no=lineno,
                    op_kind="flip_x", canonical_cmd=cmd, affected_px=int((g.data >= 0).sum()),
                )
                lin.apply_flip_x(oid, g.data >= 0)
            commands += 1
            continue

        m = _RE_ROTATE.match(cmd)
        if m:
            x, y, w, h = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
            deg, px, py = float(m.group(5)), float(m.group(6)), float(m.group(7))
            _check_rect(g, x, y, w, h, lineno, "rotate region", code="rect-out-of-bounds")
            src_mask = np.zeros(g.data.shape, dtype=bool)
            src_mask[y : y + h, x : x + w] = g.data[y : y + h, x : x + w] >= 0
            if src_mask.any():
                from .rotate import count_rotated_clipped_pixels, rotate_indexed_mask_with_map

                clipped_cnt, first_oob = count_rotated_clipped_pixels(src_mask, deg, (px, py))
                if rotate_bounds_policy == "error" and clipped_cnt > 0:
                    from .motion_plan import MotionPlanError

                    raise MotionPlanError(
                        f"motion-out-of-bounds: rotate clipped {clipped_cnt}px at {first_oob} on frame {frame_id!r}",
                        code="motion-out-of-bounds",
                    )
                out_c, out_m, dst_to_src = rotate_indexed_mask_with_map(
                    g.data, src_mask, g.palette, deg, (px, py)
                )
                non_lifted_occ = (g.data >= 0) & (~src_mask)
                g.data[y : y + h, x : x + w] = TRANSPARENT
                occluded_cnt = 0
                written_dst: dict[Tuple[int, int], Tuple[int, int]] = {}
                rys, rxs = np.nonzero(out_m)
                for ty, tx in zip(rys.tolist(), rxs.tolist()):
                    if bool(non_lifted_occ[ty, tx]):
                        if rotate_collision_policy == "forbid":
                            from .motion_plan import MotionPlanError

                            raise MotionPlanError(
                                f"motion-layer-collision: rotate collides at ({tx},{ty}) on frame {frame_id!r}",
                                code="motion-layer-collision",
                            )
                        if rotate_collision_policy == "under":
                            occluded_cnt += 1
                            continue
                    g.data[ty, tx] = out_c[ty, tx]
                    if (tx, ty) in dst_to_src:
                        written_dst[(tx, ty)] = dst_to_src[(tx, ty)]
                if rotate_stats_out is not None:
                    rotate_stats_out["clipped_px"] = rotate_stats_out.get("clipped_px", 0) + clipped_cnt
                    rotate_stats_out["occluded_px"] = rotate_stats_out.get("occluded_px", 0) + occluded_cnt
                if lin is not None and op_table is not None:
                    ys, xs = np.nonzero(src_mask)
                    lifted = [(int(sx), int(sy)) for sy, sx in zip(ys.tolist(), xs.tolist())]
                    oid = op_table.record(
                        frame_id=frame_id,
                        source_file=source_file,
                        line_no=lineno,
                        op_kind="rotate",
                        canonical_cmd=cmd,
                        affected_px=len(written_dst),
                        params={"angle_deg": deg, "pivot_xy": [px, py], "clipped_px": clipped_cnt, "occluded_px": occluded_cnt},
                    )
                    lin.apply_warp_cells(lifted, written_dst, oid)
            commands += 1
            continue

        if is_vfx_command(cmd):
            from .vfx_ops import _compute_flat_body_mask

            parsed = parse_vfx_command(
                cmd,
                n,
                lineno,
                frame_id=frame_id,
                anchors_data=anchors_data,
                ground_y=ground_y,
                clamp_ground_y=clamp_ground_y,
                prev_frame_ids=prev_frame_ids,
            )
            body_mask = _compute_flat_body_mask(g, lin) if parsed.kind == "vfx_impact_flash" else None
            apply_flat_vfx(
                g,
                parsed,
                lineno=lineno,
                base_lineage=lin,
                op_table=op_table,
                frame_id=frame_id,
                source_file=source_file,
                canonical_cmd=cmd,
                body_mask=body_mask,
                clamp_ground_y=clamp_ground_y,
            )
            commands += 1
            continue

        if _RE_ANAT_ONLY.match(cmd):
            op = cmd.split()[0]
            raise PatchError(
                f"line {lineno}: {op!r} requires an anatomy/layers spec (`spec.json` with 'anatomy' or 'layers'); "
                "use `pixelsmith anim build` or `pixelsmith anim lint` instead of standalone `pixelsmith patch`.",
                code="invalid-patch-syntax",
            )

        raise PatchError(
            f"line {lineno}: unrecognized command {cmd!r}. Valid: at, move, copy, shift, set, fill, replace, flip x, rotate. "
            "(If this was meant as pixel rows, put a blank line before the block ends and check characters.)"
        )

    changed = int((g.data != base.data).sum())
    return PatchResult(g, changed, commands, lineage=lin)
