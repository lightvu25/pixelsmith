"""Wave 6 (WP6.1) — Native Pure-Python Aseprite (.ase / .aseprite) Binary Writer & Reader.

Zero new runtime dependencies: uses only Python stdlib (`struct`, `zlib`, `json`) + `numpy`.
Implements the official Aseprite 1.3.x binary file format:
  - 128-byte header (`0xA5E0`), 8-bit Indexed (writer) and 8-bit Indexed + 32-bit RGBA (reader)
  - Frame headers (`0xF1FA`) with per-frame `duration_ms`
  - Color Profile Chunk (`0x2007`, sRGB)
  - Palette Chunk (`0x2019`, transparent index 0 + `<=62` opaque colors shifted `+1`; reader also supports Old Palette `0x0004`)
  - Layer Chunk (`0x2004`, ascending z-order, visibility/editable flags, Normal blend_mode=0, opacity=255)
  - Cel Chunk (`0x2005`, tightly cropped zlib-compressed cels `cel_type=2`; reader supports Raw `0`, Linked `1`, Compressed `2`)
  - Tags Chunk (`0x2018`, `forward` / `pingpong` direction, `from`..`to` bounds, repeat)
"""
from __future__ import annotations

import json
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .anatomy import SpecError
from .compositor import (
    BLEND_ID_TO_NAME,
    BLEND_NAME_TO_ID,
    CompositeLayerInput,
    composite_rgba_stack,
    normalize_blend_mode,
)
from .grid import TRANSPARENT, Grid
from .palette import MAX_COLORS, MAX_INDEXED_COLORS, RGB, to_hex
from .safety import (
    MAX_ASEPRITE_BYTES,
    MAX_ZLIB_OUTPUT_BYTES,
    decompress_zlib_bounded,
    sanitize_layer_filename,
    validate_canvas_bounds,
    validate_file_size,
)

ASE_HEADER_MAGIC = 0xA5E0
ASE_FRAME_MAGIC = 0xF1FA

CHUNK_OLD_PALETTE_4 = 0x0004
CHUNK_OLD_PALETTE_11 = 0x0011
CHUNK_LAYER = 0x2004
CHUNK_CEL = 0x2005
CHUNK_COLOR_PROFILE = 0x2007
CHUNK_TAGS = 0x2018
CHUNK_PALETTE = 0x2019

LAYER_FLAG_VISIBLE = 1
LAYER_FLAG_EDITABLE = 2
LAYER_FLAG_BACKGROUND = 8

LAYER_TYPE_IMAGE = 0
LAYER_TYPE_GROUP = 1
LAYER_TYPE_TILEMAP = 2

CEL_TYPE_RAW = 0
CEL_TYPE_LINKED = 1
CEL_TYPE_COMPRESSED = 2
CEL_TYPE_TILEMAP = 3

TAG_DIR_TO_STR = {0: "forward", 1: "reverse", 2: "pingpong", 3: "pingpong_reverse"}
TAG_STR_TO_DIR = {"forward": 0, "reverse": 1, "pingpong": 2, "pingpong_reverse": 3}


class AsepriteFormatError(SpecError):
    """Typed Aseprite binary format or compatibility error with canonical error code."""


@dataclass
class AsepriteLayerInfo:
    index: int
    name: str
    visible: bool
    editable: bool
    blend_mode: int
    opacity: int
    layer_type: int
    child_level: int


@dataclass
class AsepriteTagInfo:
    name: str
    from_frame: int
    to_frame: int
    direction: str
    repeat: int


@dataclass
class AsepriteDocument:
    width: int
    height: int
    color_depth: int
    palette: List[RGB]
    layers: List[AsepriteLayerInfo]
    frame_durations_ms: List[int]
    tags: List[AsepriteTagInfo]
    layer_grids: Dict[str, List[Grid]]
    composite_grids: List[Grid]


@dataclass
class AsepriteRgbaDocument:
    """Lossless full-alpha / indexed-256 / blend-mode Aseprite document (R2a)."""

    width: int
    height: int
    color_depth: int
    palette: List[Tuple[int, int, int, int]]
    layers: List[AsepriteLayerInfo]
    frame_durations_ms: List[int]
    tags: List[AsepriteTagInfo]
    layer_rgba: Dict[str, List[np.ndarray]]  # layer_name -> list of (H, W, 4) uint8
    composite_rgba: List[np.ndarray]         # frame -> (H, W, 4) uint8
    cel_opacities: Dict[str, List[int]]      # layer_name -> list of 0..255 cel opacity per frame


# ---------------------------------------------------------------------------
# Binary Packing Helpers (Writer)
# ---------------------------------------------------------------------------


def _pack_string(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("<H", len(raw)) + raw


def _pack_chunk(chunk_type: int, payload: bytes) -> bytes:
    size = 6 + len(payload)
    return struct.pack("<IH", size, chunk_type) + payload


def _pack_color_profile_srgb() -> bytes:
    # type=1 (sRGB), flags=0, fixed_gamma=0, reserved[8]
    payload = struct.pack("<HHI8s", 1, 0, 0, b"\x00" * 8)
    return _pack_chunk(CHUNK_COLOR_PROFILE, payload)


def _pack_palette_chunk(palette: Sequence[RGB]) -> bytes:
    # Index 0 is transparent (0,0,0,0); opaque palette indices map to 1..len(palette)
    n_total = 1 + len(palette)
    parts = [struct.pack("<III8s", n_total, 0, n_total - 1, b"\x00" * 8)]
    parts.append(struct.pack("<HBBBB", 0, 0, 0, 0, 0))
    for r, g, b in palette:
        parts.append(struct.pack("<HBBBB", 0, int(r), int(g), int(b), 255))
    return _pack_chunk(CHUNK_PALETTE, b"".join(parts))


def _pack_layer_chunk(
    name: str,
    *,
    visible: bool = True,
    editable: bool = True,
    blend_mode: int = 0,
    opacity: int = 255,
) -> bytes:
    flags = (LAYER_FLAG_VISIBLE if visible else 0) | (LAYER_FLAG_EDITABLE if editable else 0)
    header = struct.pack(
        "<HHHHHHB3s",
        flags,
        LAYER_TYPE_IMAGE,
        0,  # child_level
        0,  # default_width
        0,  # default_height
        int(blend_mode),
        max(0, min(255, int(opacity))),
        b"\x00\x00\x00",
    )
    return _pack_chunk(CHUNK_LAYER, header + _pack_string(name))


def _pack_tags_chunk(tags: Sequence[AsepriteTagInfo]) -> bytes:
    parts = [struct.pack("<H8s", len(tags), b"\x00" * 8)]
    for t in tags:
        d_byte = TAG_STR_TO_DIR.get(t.direction, 0)
        parts.append(
            struct.pack(
                "<HHBH6s3sB",
                int(t.from_frame),
                int(t.to_frame),
                d_byte,
                int(t.repeat),
                b"\x00" * 6,
                b"\x00\x00\x00",
                0,
            )
            + _pack_string(t.name)
        )
    return _pack_chunk(CHUNK_TAGS, b"".join(parts))


def _validate_cel_z_index(z_index: int) -> int:
    if isinstance(z_index, bool) or not isinstance(z_index, (int, np.integer)):
        raise AsepriteFormatError(
            f"invalid-spec-field: cel z_index must be integer (got {z_index!r})",
            code="invalid-spec-field",
        )
    zi = int(z_index)
    if zi < -32768 or zi > 32767:
        raise AsepriteFormatError(
            f"invalid-spec-field: cel z_index={zi} out of int16 range [-32768, 32767]",
            code="invalid-spec-field",
        )
    return zi


def _pack_cel_chunk_indexed(
    layer_index: int,
    grid_data: np.ndarray,
    *,
    cel_opacity: int = 255,
    z_index: int = 0,
) -> Optional[bytes]:
    """Pack an int16 grid (-1 transparent, 0..254 color) into a tightly cropped compressed cel chunk."""
    zi = _validate_cel_z_index(z_index)
    op = grid_data >= 0
    if not op.any():
        return None
    ys, xs = np.nonzero(op)
    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())
    sub = grid_data[y0 : y1 + 1, x0 : x1 + 1]
    ch, cw = sub.shape
    # Transparent -> 0; opaque index k -> k + 1
    pix = np.where(sub < 0, 0, sub + 1).astype(np.uint8)
    compressed = zlib.compress(pix.tobytes(), level=6)
    cel_hdr = struct.pack(
        "<HhhBHh5sHH",
        int(layer_index),
        int(x0),
        int(y0),
        max(0, min(255, int(cel_opacity))),
        CEL_TYPE_COMPRESSED,
        zi,
        b"\x00" * 5,
        int(cw),
        int(ch),
    )
    return _pack_chunk(CHUNK_CEL, cel_hdr + compressed)


def _pack_cel_chunk_rgba(
    layer_index: int,
    rgba_data: np.ndarray,
    *,
    cel_opacity: int = 255,
    z_index: int = 0,
) -> Optional[bytes]:
    """Pack an `(H, W, 4)` uint8 RGBA frame into a tightly cropped compressed 32-bit cel chunk."""
    zi = _validate_cel_z_index(z_index)
    arr = np.asarray(rgba_data, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 4:
        raise AsepriteFormatError(f"expected (H, W, 4) RGBA array, got {arr.shape}", code="corrupt-aseprite-chunk")
    op = arr[..., 3] > 0
    if not op.any():
        return None
    ys, xs = np.nonzero(op)
    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())
    sub = np.ascontiguousarray(arr[y0 : y1 + 1, x0 : x1 + 1], dtype=np.uint8)
    ch, cw = sub.shape[:2]
    compressed = zlib.compress(sub.tobytes(), level=6)
    cel_hdr = struct.pack(
        "<HhhBHh5sHH",
        int(layer_index),
        int(x0),
        int(y0),
        max(0, min(255, int(cel_opacity))),
        CEL_TYPE_COMPRESSED,
        zi,
        b"\x00" * 5,
        int(cw),
        int(ch),
    )
    return _pack_chunk(CHUNK_CEL, cel_hdr + compressed)


def encode_aseprite_layers_bytes(
    *,
    width: int,
    height: int,
    palette: Sequence[RGB],
    layer_defs: Sequence[Tuple[str, bool]],
    layer_frame_arrays: Sequence[Sequence[np.ndarray]],
    frame_durations_ms: Sequence[int],
    tags: Optional[Sequence[AsepriteTagInfo]] = None,
    cel_z_indices: Optional[Sequence[Sequence[int]]] = None,
) -> bytes:
    """Encode multi-layer, multi-frame indexed pixel arrays into an Aseprite 1.3.x binary byte string.

    `layer_defs` is a sequence of `(layer_name, visible)` in ascending z-order (bottom to top).
    `layer_frame_arrays[frame_idx][layer_idx]` is an `(H, W)` int16 array (`-1` = transparent, `0..N-1` = palette idx).
    """
    if len(palette) > MAX_COLORS:
        raise AsepriteFormatError(
            f"palette-exceeds-62: palette has {len(palette)} colors (max {MAX_COLORS})",
            code="palette-exceeds-62",
        )
    n_frames = len(frame_durations_ms)
    if n_frames == 0:
        raise AsepriteFormatError("corrupt-aseprite-chunk: cannot encode 0 frames", code="corrupt-aseprite-chunk")

    frame_blobs: List[bytes] = []
    for fi in range(n_frames):
        chunks: List[bytes] = []
        if fi == 0:
            chunks.append(_pack_color_profile_srgb())
            chunks.append(_pack_palette_chunk(palette))
            for lname, vis in layer_defs:
                chunks.append(_pack_layer_chunk(lname, visible=vis, editable=True))
            if tags:
                chunks.append(_pack_tags_chunk(tags))
        for li in range(len(layer_defs)):
            cz = int(cel_z_indices[fi][li]) if cel_z_indices is not None else 0
            cel = _pack_cel_chunk_indexed(li, layer_frame_arrays[fi][li], z_index=cz)
            if cel is not None:
                chunks.append(cel)
        payload = b"".join(chunks)
        n_chunks = len(chunks)
        old_chunks = n_chunks if n_chunks < 0xFFFF else 0xFFFF
        dur = max(1, min(65535, int(frame_durations_ms[fi])))
        frame_size = 16 + len(payload)
        fhdr = struct.pack("<IHHH2sI", frame_size, ASE_FRAME_MAGIC, old_chunks, dur, b"\x00\x00", n_chunks)
        frame_blobs.append(fhdr + payload)

    body = b"".join(frame_blobs)
    total_size = 128 + len(body)
    num_colors = 1 + len(palette)
    speed = max(1, min(65535, int(frame_durations_ms[0])))
    header = struct.pack(
        "<IHHHHHIHII B3s H BB hh HH 84s".replace(" ", ""),
        total_size,
        ASE_HEADER_MAGIC,
        n_frames,
        int(width),
        int(height),
        8,  # Indexed 8-bit
        1,  # flags: valid layer opacity
        speed,
        0,
        0,
        0,  # transparent color index = 0
        b"\x00\x00\x00",
        num_colors,
        1,  # pixel width
        1,  # pixel height
        0,  # grid x
        0,  # grid y
        16,  # grid width
        16,  # grid height
        b"\x00" * 84,
    )
    assert len(header) == 128
    return header + body


def encode_aseprite_bytes(spec: Any, frames: Sequence[Any]) -> bytes:
    """Encode an AnimSpec + list of ResolvedFrame (flat or M2 layered) into `.aseprite` bytes."""
    if not frames:
        raise AsepriteFormatError("corrupt-aseprite-chunk: no frames to encode", code="corrupt-aseprite-chunk")
    g0: Grid = frames[0].grid
    w, h = g0.width, g0.height
    palette = list(g0.palette)
    durations = [int(f.spec.duration_ms) for f in frames]

    # Build tag representing the clip
    direction = getattr(spec, "direction", "forward")
    if direction not in TAG_STR_TO_DIR:
        direction = "forward"
    repeat = 0 if getattr(spec, "loop", True) else 1
    tags = [
        AsepriteTagInfo(
            name=str(getattr(spec, "name", "anim")),
            from_frame=0,
            to_frame=len(frames) - 1,
            direction=direction,
            repeat=repeat,
        )
    ]

    lspec = getattr(spec, "layers_spec", None)
    cel_z_indices: Optional[List[List[int]]] = None
    if lspec is not None and all(getattr(f, "m2_state", None) is not None for f in frames):
        # M2 layered export in ascending z-order
        ordered_layers = sorted(lspec.layers, key=lambda ld: ld.z)
        layer_defs = [(ld.id, bool(getattr(ld, "visible", True))) for ld in ordered_layers]
        layer_frame_arrays = [
            [f.m2_state.layer_colors[ld.id] for ld in ordered_layers]
            for f in frames
        ]
        if any(getattr(f.m2_state, "layer_z_override", None) for f in frames):
            from .layers import effective_layer_order_asc

            base_idx_by_id = {ld.id: i for i, ld in enumerate(ordered_layers)}
            cel_z_indices = []
            for f in frames:
                z_ovr = getattr(f.m2_state, "layer_z_override", None)
                if z_ovr:
                    eff_asc = effective_layer_order_asc(lspec, z_ovr, visible_only=False)
                    rank_by_id = {ld.id: r for r, ld in enumerate(eff_asc)}
                    cel_z_indices.append([rank_by_id[ld.id] - base_idx_by_id[ld.id] for ld in ordered_layers])
                else:
                    cel_z_indices.append([0] * len(ordered_layers))
    else:
        layer_defs = [("sprite", True)]
        layer_frame_arrays = [[f.grid.data] for f in frames]

    return encode_aseprite_layers_bytes(
        width=w,
        height=h,
        palette=palette,
        layer_defs=layer_defs,
        layer_frame_arrays=layer_frame_arrays,
        frame_durations_ms=durations,
        tags=tags,
        cel_z_indices=cel_z_indices,
    )


def write_aseprite(spec: Any, frames: Sequence[Any], out_path: str | Path) -> Path:
    """Write an AnimSpec + ResolvedFrames to an `.aseprite` file."""
    data = encode_aseprite_bytes(spec, frames)
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def write_grid_aseprite(grid: Grid, out_path: str | Path, *, layer_name: str = "sprite") -> Path:
    """Write a single static Grid to an `.aseprite` file."""
    data = encode_aseprite_layers_bytes(
        width=grid.width,
        height=grid.height,
        palette=grid.palette,
        layer_defs=[(layer_name, True)],
        layer_frame_arrays=[[grid.data]],
        frame_durations_ms=[100],
        tags=None,
    )
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _normalize_layer_spec(spec_item: Any) -> Tuple[str, bool, int, int]:
    """Accept `(name, visible)` or dict `{name, visible?, opacity?, blend_mode?}` -> `(name, vis, blend_id, opacity)`."""
    if isinstance(spec_item, dict):
        name = str(spec_item["name"])
        vis = bool(spec_item.get("visible", True))
        _bname, bid = normalize_blend_mode(spec_item.get("blend_mode", "normal"))
        op = int(spec_item.get("opacity", 255))
        if not (0 <= op <= 255):
            raise AsepriteFormatError(f"layer {name!r}: opacity must be 0..255 (got {op})", code="invalid-spec-field")
        return name, vis, bid, op
    if isinstance(spec_item, (tuple, list)):
        if len(spec_item) == 2:
            return str(spec_item[0]), bool(spec_item[1]), 0, 255
        if len(spec_item) == 4:
            _bname, bid = normalize_blend_mode(spec_item[2])
            return str(spec_item[0]), bool(spec_item[1]), bid, int(spec_item[3])
    raise AsepriteFormatError(f"invalid layer spec {spec_item!r}", code="invalid-spec-field")


def encode_aseprite_indexed256_bytes(
    *,
    width: int,
    height: int,
    palette: Sequence[RGB],
    layer_specs: Sequence[Any],
    layer_frame_arrays: Sequence[Sequence[np.ndarray]],
    frame_durations_ms: Sequence[int],
    tags: Optional[Sequence[AsepriteTagInfo]] = None,
    cel_opacities: Optional[Sequence[Sequence[int]]] = None,
) -> bytes:
    """Encode multi-layer/multi-frame 8-bit Indexed Aseprite (up to 255 opaque colors + index 0 transparent)."""
    validate_canvas_bounds(int(width), int(height), frames=len(frame_durations_ms), err_cls=AsepriteFormatError, code="corrupt-aseprite-chunk")
    if len(palette) > MAX_INDEXED_COLORS:
        raise AsepriteFormatError(
            f"palette-exceeds-255: indexed Aseprite supports at most {MAX_INDEXED_COLORS} opaque colors + transparent index 0 (got {len(palette)})",
            code="palette-exceeds-255",
        )
    n_frames = len(frame_durations_ms)
    norm_layers = [_normalize_layer_spec(s) for s in layer_specs]

    frame_blobs: List[bytes] = []
    for fi in range(n_frames):
        chunks: List[bytes] = []
        if fi == 0:
            chunks.append(_pack_color_profile_srgb())
            chunks.append(_pack_palette_chunk(palette))
            for lname, vis, bid, lop in norm_layers:
                chunks.append(_pack_layer_chunk(lname, visible=vis, editable=True, blend_mode=bid, opacity=lop))
            if tags:
                chunks.append(_pack_tags_chunk(tags))
        for li in range(len(norm_layers)):
            cop = int(cel_opacities[fi][li]) if cel_opacities is not None else 255
            cel = _pack_cel_chunk_indexed(li, layer_frame_arrays[fi][li], cel_opacity=cop)
            if cel is not None:
                chunks.append(cel)
        payload = b"".join(chunks)
        n_chunks = len(chunks)
        old_chunks = n_chunks if n_chunks < 0xFFFF else 0xFFFF
        dur = max(1, min(65535, int(frame_durations_ms[fi])))
        fhdr = struct.pack("<IHHH2sI", 16 + len(payload), ASE_FRAME_MAGIC, old_chunks, dur, b"\x00\x00", n_chunks)
        frame_blobs.append(fhdr + payload)

    body = b"".join(frame_blobs)
    total_size = 128 + len(body)
    num_colors = 1 + len(palette)
    speed = max(1, min(65535, int(frame_durations_ms[0])))
    header = struct.pack(
        "<IHHHHHIHIIB3sHBBhhHH84s",
        total_size, ASE_HEADER_MAGIC, n_frames, int(width), int(height),
        8, 1, speed, 0, 0, 0, b"\x00\x00\x00", num_colors,
        1, 1, 0, 0, 16, 16, b"\x00" * 84,
    )
    return header + body


def encode_aseprite_rgba_bytes(
    *,
    width: int,
    height: int,
    layer_specs: Sequence[Any],
    layer_frame_rgba: Sequence[Sequence[np.ndarray]],
    frame_durations_ms: Sequence[int],
    tags: Optional[Sequence[AsepriteTagInfo]] = None,
    palette: Optional[Sequence[RGB]] = None,
    cel_opacities: Optional[Sequence[Sequence[int]]] = None,
) -> bytes:
    """Encode multi-layer/multi-frame 32-bit RGBA Aseprite (uncapped colors, full 8-bit alpha, opacity & blend modes)."""
    validate_canvas_bounds(int(width), int(height), frames=len(frame_durations_ms), err_cls=AsepriteFormatError, code="corrupt-aseprite-chunk")
    n_frames = len(frame_durations_ms)
    norm_layers = [_normalize_layer_spec(s) for s in layer_specs]

    frame_blobs: List[bytes] = []
    for fi in range(n_frames):
        chunks: List[bytes] = []
        if fi == 0:
            chunks.append(_pack_color_profile_srgb())
            if palette:
                chunks.append(_pack_palette_chunk(list(palette)[:MAX_INDEXED_COLORS]))
            for lname, vis, bid, lop in norm_layers:
                chunks.append(_pack_layer_chunk(lname, visible=vis, editable=True, blend_mode=bid, opacity=lop))
            if tags:
                chunks.append(_pack_tags_chunk(tags))
        for li in range(len(norm_layers)):
            cop = int(cel_opacities[fi][li]) if cel_opacities is not None else 255
            cel = _pack_cel_chunk_rgba(li, layer_frame_rgba[fi][li], cel_opacity=cop)
            if cel is not None:
                chunks.append(cel)
        payload = b"".join(chunks)
        n_chunks = len(chunks)
        old_chunks = n_chunks if n_chunks < 0xFFFF else 0xFFFF
        dur = max(1, min(65535, int(frame_durations_ms[fi])))
        fhdr = struct.pack("<IHHH2sI", 16 + len(payload), ASE_FRAME_MAGIC, old_chunks, dur, b"\x00\x00", n_chunks)
        frame_blobs.append(fhdr + payload)

    body = b"".join(frame_blobs)
    total_size = 128 + len(body)
    num_colors = (1 + min(len(palette), MAX_INDEXED_COLORS)) if palette else 0
    speed = max(1, min(65535, int(frame_durations_ms[0])))
    header = struct.pack(
        "<IHHHHHIHIIB3sHBBhhHH84s",
        total_size, ASE_HEADER_MAGIC, n_frames, int(width), int(height),
        32, 1, speed, 0, 0, 0, b"\x00\x00\x00", num_colors,
        1, 1, 0, 0, 16, 16, b"\x00" * 84,
    )
    return header + body


def read_aseprite_rgba(path: str | Path, *, flatten_groups: bool = False) -> AsepriteRgbaDocument:
    """Lossless Aseprite reader preserving full 8-bit alpha, indexed-256, opacity (0..255), and supported blend modes."""
    p = Path(path)
    if not p.is_file():
        raise AsepriteFormatError(f"missing-referenced-file: {p}", code="missing-referenced-file")
    validate_file_size(
        p.stat().st_size,
        max_bytes=MAX_ASEPRITE_BYTES,
        label=str(p.name),
        err_cls=AsepriteFormatError,
        code="corrupt-aseprite-chunk",
    )
    buf = p.read_bytes()
    n_bytes = len(buf)
    if n_bytes < 128:
        raise AsepriteFormatError(f"truncated-file: file is {n_bytes} bytes (<128)", code="truncated-file")

    (
        file_size, magic, n_frames, width, height, color_depth, flags, speed,
        _z1, _z2, transparent_index, _ign, num_colors,
        _pw, _ph, _gx, _gy, _gw, _gh, _fut,
    ) = struct.unpack_from("<IHHHHHIHIIB3sHBBhhHH84s", buf, 0)

    if magic != ASE_HEADER_MAGIC:
        raise AsepriteFormatError(f"corrupt-aseprite-chunk: invalid header magic 0x{magic:04X}", code="corrupt-aseprite-chunk")
    if file_size > n_bytes:
        raise AsepriteFormatError(f"truncated-file: header declares {file_size} > {n_bytes}", code="truncated-file")
    if color_depth not in (8, 32):
        raise AsepriteFormatError(f"unsupported-color-depth: {color_depth}", code="unsupported-color-depth")
    validate_canvas_bounds(int(width), int(height), frames=int(n_frames), label=str(p.name), err_cls=AsepriteFormatError, code="corrupt-aseprite-chunk")

    layer_opacity_valid = bool(flags & 1)
    raw_layers: List[AsepriteLayerInfo] = []
    raw_palette: Dict[int, Tuple[int, int, int, int]] = {}
    tags: List[AsepriteTagInfo] = []
    frame_durations: List[int] = []
    frame_cels: List[Dict[int, Any]] = []

    off = 128
    for fi in range(n_frames):
        if off + 16 > n_bytes:
            raise AsepriteFormatError(f"truncated-file: frame {fi} header at {off}", code="truncated-file")
        f_bytes, f_magic, old_chunks, f_dur, _f_fut, new_chunks = struct.unpack_from("<IHHH2sI", buf, off)
        if f_magic != ASE_FRAME_MAGIC:
            raise AsepriteFormatError(f"corrupt-aseprite-chunk: frame {fi} magic 0x{f_magic:04X}", code="corrupt-aseprite-chunk")
        if f_bytes < 16 or off + f_bytes > n_bytes:
            raise AsepriteFormatError(f"truncated-file: frame {fi} size {f_bytes}", code="truncated-file")
        frame_end = off + f_bytes
        n_chunks = new_chunks if new_chunks != 0 else old_chunks
        frame_durations.append(int(f_dur if f_dur > 0 else speed or 100))
        cels_this_frame: Dict[int, Any] = {}

        c_off = off + 16
        for _ci in range(n_chunks):
            if c_off + 6 > frame_end:
                raise AsepriteFormatError(f"truncated-file: chunk header at {c_off}", code="truncated-file")
            c_size, c_type = struct.unpack_from("<IH", buf, c_off)
            if c_size < 6 or c_off + c_size > frame_end:
                raise AsepriteFormatError(f"corrupt-aseprite-chunk: chunk 0x{c_type:04X} size {c_size}", code="corrupt-aseprite-chunk")
            p_start, p_end = c_off + 6, c_off + c_size

            if c_type == CHUNK_PALETTE:
                if p_start + 20 > p_end:
                    raise AsepriteFormatError("corrupt-aseprite-chunk: palette too short", code="corrupt-aseprite-chunk")
                _psize, first_i, last_i, _res = struct.unpack_from("<III8s", buf, p_start)
                cur = p_start + 20
                for idx_c in range(first_i, last_i + 1):
                    if cur + 6 > p_end:
                        raise AsepriteFormatError("truncated-file: palette truncated", code="truncated-file")
                    e_flags, r, g, b, a = struct.unpack_from("<HBBBB", buf, cur)
                    cur += 6
                    if e_flags & 1:
                        _ename, cur = _read_string(buf, cur, p_end, ctx=f"palette[{idx_c}]")
                    raw_palette[idx_c] = (r, g, b, a)

            elif c_type == CHUNK_OLD_PALETTE_4 and not raw_palette:
                if p_start + 2 <= p_end:
                    (n_pkts,) = struct.unpack_from("<H", buf, p_start)
                    cur = p_start + 2
                    col_i = 0
                    for _ in range(n_pkts):
                        if cur + 2 > p_end:
                            break
                        skip, cnt = struct.unpack_from("<BB", buf, cur)
                        cur += 2
                        col_i += skip
                        n_c = 256 if cnt == 0 else cnt
                        for _k in range(n_c):
                            if cur + 3 > p_end:
                                break
                            r, g, b = struct.unpack_from("<BBB", buf, cur)
                            cur += 3
                            raw_palette[col_i] = (r, g, b, 255)
                            col_i += 1

            elif c_type == CHUNK_LAYER:
                if p_start + 16 > p_end:
                    raise AsepriteFormatError("corrupt-aseprite-chunk: layer chunk too short", code="corrupt-aseprite-chunk")
                l_flags, l_type, child_lvl, _dw, _dh, blend_mode, l_opacity, _lfut = struct.unpack_from(
                    "<HHHHHHB3s", buf, p_start
                )
                l_name, _ = _read_string(buf, p_start + 16, p_end, ctx=f"layer[{len(raw_layers)}]")
                li_idx = len(raw_layers)
                if l_type == LAYER_TYPE_TILEMAP:
                    raise AsepriteFormatError(f"unsupported-layer-type: tilemap {l_name!r}", code="unsupported-layer-type")
                if l_type == LAYER_TYPE_GROUP and not flatten_groups:
                    raise AsepriteFormatError(f"unsupported-layer-type: group {l_name!r}", code="unsupported-layer-type")
                if l_type == LAYER_TYPE_IMAGE and blend_mode not in BLEND_ID_TO_NAME:
                    raise AsepriteFormatError(
                        f"unsupported-blend-mode: layer {l_name!r} uses unsupported blend_mode={blend_mode}",
                        code="unsupported-blend-mode",
                    )
                eff_op = int(l_opacity) if layer_opacity_valid else 255
                raw_layers.append(
                    AsepriteLayerInfo(
                        index=li_idx, name=l_name,
                        visible=bool(l_flags & LAYER_FLAG_VISIBLE),
                        editable=bool(l_flags & LAYER_FLAG_EDITABLE),
                        blend_mode=int(blend_mode),
                        opacity=eff_op,
                        layer_type=int(l_type),
                        child_level=int(child_lvl),
                    )
                )

            elif c_type == CHUNK_CEL:
                if p_start + 16 > p_end:
                    raise AsepriteFormatError("corrupt-aseprite-chunk: cel chunk too short", code="corrupt-aseprite-chunk")
                l_idx, cx, cy, c_op, cel_type, cz, _cfut = struct.unpack_from("<HhhBHh5s", buf, p_start)
                cp = p_start + 16
                if cel_type == CEL_TYPE_LINKED:
                    if cp + 2 > p_end:
                        raise AsepriteFormatError("corrupt-aseprite-chunk: linked cel truncated", code="corrupt-aseprite-chunk")
                    (link_frame,) = struct.unpack_from("<H", buf, cp)
                    cels_this_frame[int(l_idx)] = ("linked", int(link_frame), int(c_op), int(cz))
                elif cel_type in (CEL_TYPE_RAW, CEL_TYPE_COMPRESSED):
                    if cp + 4 > p_end:
                        raise AsepriteFormatError("corrupt-aseprite-chunk: image cel dims missing", code="corrupt-aseprite-chunk")
                    cw, ch = struct.unpack_from("<HH", buf, cp)
                    bpp = 1 if color_depth == 8 else 4
                    expected_len = int(cw) * int(ch) * bpp
                    if expected_len > MAX_ZLIB_OUTPUT_BYTES:
                        raise AsepriteFormatError(f"corrupt-aseprite-chunk: cel {cw}x{ch} exceeds cap", code="corrupt-aseprite-chunk")
                    raw_pix = buf[cp + 4 : p_end]
                    if cel_type == CEL_TYPE_COMPRESSED:
                        raw_pix = decompress_zlib_bounded(
                            raw_pix,
                            max_output_bytes=max(1, expected_len),
                            err_cls=AsepriteFormatError,
                            code="corrupt-aseprite-chunk",
                        )
                    if len(raw_pix) != expected_len:
                        raise AsepriteFormatError(f"corrupt-aseprite-chunk: cel length {len(raw_pix)} != {expected_len}", code="corrupt-aseprite-chunk")
                    cels_this_frame[int(l_idx)] = ("image", int(cx), int(cy), int(cw), int(ch), raw_pix, int(c_op), int(cz))
                elif cel_type == CEL_TYPE_TILEMAP:
                    raise AsepriteFormatError("unsupported-layer-type: tilemap cel", code="unsupported-layer-type")
                else:
                    raise AsepriteFormatError(f"corrupt-aseprite-chunk: unknown cel_type={cel_type}", code="corrupt-aseprite-chunk")

            elif c_type == CHUNK_TAGS:
                if p_start + 10 > p_end:
                    raise AsepriteFormatError("corrupt-aseprite-chunk: tags too short", code="corrupt-aseprite-chunk")
                n_tags, _tres = struct.unpack_from("<H8s", buf, p_start)
                cur = p_start + 10
                for ti in range(n_tags):
                    if cur + 17 > p_end:
                        raise AsepriteFormatError("truncated-file: tag truncated", code="truncated-file")
                    t_from, t_to, t_dir, t_rep, _t6, _tcol, _tz = struct.unpack_from("<HHBH6s3sB", buf, cur)
                    cur += 17
                    t_name, cur = _read_string(buf, cur, p_end, ctx=f"tag[{ti}]")
                    tags.append(
                        AsepriteTagInfo(
                            name=t_name, from_frame=int(t_from), to_frame=int(t_to),
                            direction=TAG_DIR_TO_STR.get(t_dir, "forward"), repeat=int(t_rep),
                        )
                    )
            c_off += c_size
        frame_cels.append(cels_this_frame)
        off = frame_end

    image_layers: List[AsepriteLayerInfo] = []
    group_vis_stack: List[Tuple[int, bool]] = []
    for linfo in raw_layers:
        while group_vis_stack and group_vis_stack[-1][0] >= linfo.child_level:
            group_vis_stack.pop()
        eff_vis = linfo.visible and all(v for _lvl, v in group_vis_stack)
        if linfo.layer_type == LAYER_TYPE_GROUP:
            group_vis_stack.append((linfo.child_level, eff_vis))
            continue
        image_layers.append(
            AsepriteLayerInfo(
                index=linfo.index, name=linfo.name, visible=eff_vis, editable=linfo.editable,
                blend_mode=linfo.blend_mode, opacity=linfo.opacity,
                layer_type=linfo.layer_type, child_level=linfo.child_level,
            )
        )

    def _resolve_cel_rgba(fi: int, raw_li: int) -> Optional[Tuple[int, int, int, int, bytes, int, int]]:
        seen: set[int] = set()
        cur_f = fi
        outer_op: Optional[int] = None
        outer_cz: Optional[int] = None
        while cur_f not in seen:
            seen.add(cur_f)
            c = frame_cels[cur_f].get(raw_li)
            if c is None:
                return None
            if c[0] == "linked":
                if outer_op is None:
                    outer_op = int(c[2])
                if outer_cz is None:
                    outer_cz = int(c[3])
                cur_f = int(c[1])
                if not (0 <= cur_f < n_frames):
                    raise AsepriteFormatError(f"corrupt-aseprite-chunk: linked cel out of range {cur_f}", code="corrupt-aseprite-chunk")
                continue
            cop = outer_op if outer_op is not None else int(c[6])
            cz_eff = outer_cz if outer_cz is not None else int(c[7])
            return c[1], c[2], c[3], c[4], c[5], cop, cz_eff
        return None

    # Build 256-entry RGBA LUT for 8-bit indexed decoding
    pal_lut = np.zeros((256, 4), dtype=np.uint8)
    for pi, rgba in raw_palette.items():
        if 0 <= pi < 256:
            pal_lut[pi] = rgba
    if 0 <= transparent_index < 256:
        pal_lut[transparent_index] = (0, 0, 0, 0)

    seen_names: Dict[str, int] = {}
    unique_names: List[str] = []
    for linfo in image_layers:
        base = linfo.name or f"layer_{linfo.index}"
        if base in seen_names:
            seen_names[base] += 1
            unique_names.append(f"{base}_{seen_names[base]}")
        else:
            seen_names[base] = 0
            unique_names.append(base)

    layer_rgba: Dict[str, List[np.ndarray]] = {nm: [] for nm in unique_names}
    cel_opacities_out: Dict[str, List[int]] = {nm: [] for nm in unique_names}
    composite_rgba: List[np.ndarray] = []

    for fi in range(n_frames):
        frame_entries: List[Tuple[int, int, int, AsepriteLayerInfo, str, np.ndarray, int]] = []
        for linfo, lname in zip(image_layers, unique_names):
            canvas_l = np.zeros((height, width, 4), dtype=np.uint8)
            cop = 255
            cz = 0
            rc = _resolve_cel_rgba(fi, linfo.index)
            if rc is not None:
                cx, cy, cw, ch, raw_pix, cop, cz = rc
                sx0, sy0 = max(0, -cx), max(0, -cy)
                dx0, dy0 = max(0, cx), max(0, cy)
                copy_w = min(cw - sx0, width - dx0)
                copy_h = min(ch - sy0, height - dy0)
                if copy_w > 0 and copy_h > 0:
                    if color_depth == 8:
                        src = np.frombuffer(raw_pix, dtype=np.uint8).reshape(ch, cw)[sy0 : sy0 + copy_h, sx0 : sx0 + copy_w]
                        canvas_l[dy0 : dy0 + copy_h, dx0 : dx0 + copy_w] = pal_lut[src]
                    else:
                        src = np.frombuffer(raw_pix, dtype=np.uint8).reshape(ch, cw, 4)[sy0 : sy0 + copy_h, sx0 : sx0 + copy_w]
                        canvas_l[dy0 : dy0 + copy_h, dx0 : dx0 + copy_w] = src
            layer_rgba[lname].append(canvas_l)
            cel_opacities_out[lname].append(cop)
            frame_entries.append((linfo.index + cz, cz, linfo.index, linfo, lname, canvas_l, cop))
        frame_entries.sort(key=lambda item: (item[0], item[1], item[2]))
        stack_inputs: List[CompositeLayerInput] = [
            CompositeLayerInput(
                id=lname,
                rgba=canvas_l,
                z=z_rank,
                visible=linfo.visible,
                opacity=linfo.opacity,
                cel_opacity=cop,
                blend_mode=BLEND_ID_TO_NAME[linfo.blend_mode],
            )
            for z_rank, (_ord_sum, _cz, _li, linfo, lname, canvas_l, cop) in enumerate(frame_entries)
        ]
        composite_rgba.append(composite_rgba_stack(width, height, stack_inputs))

    pal_list = [raw_palette[k] for k in sorted(raw_palette.keys()) if 0 <= k < 256]
    return AsepriteRgbaDocument(
        width=int(width),
        height=int(height),
        color_depth=int(color_depth),
        palette=pal_list,
        layers=image_layers,
        frame_durations_ms=frame_durations,
        tags=tags,
        layer_rgba=layer_rgba,
        composite_rgba=composite_rgba,
        cel_opacities=cel_opacities_out,
    )


# ---------------------------------------------------------------------------
# Binary Parser (Reader)
# ---------------------------------------------------------------------------


def _read_string(buf: bytes, off: int, end: int, *, ctx: str) -> Tuple[str, int]:
    if off + 2 > end:
        raise AsepriteFormatError(
            f"truncated-file: truncated string length at offset {off} ({ctx})",
            code="truncated-file",
        )
    (slen,) = struct.unpack_from("<H", buf, off)
    off += 2
    if off + slen > end:
        raise AsepriteFormatError(
            f"truncated-file: truncated string body ({slen} bytes) at offset {off} ({ctx})",
            code="truncated-file",
        )
    return buf[off : off + slen].decode("utf-8", errors="replace"), off + slen


def read_aseprite(path: str | Path, *, flatten_groups: bool = False) -> AsepriteDocument:
    """Parse an Aseprite `.ase` / `.aseprite` binary file with strict error reporting."""
    p = Path(path)
    if not p.is_file():
        raise AsepriteFormatError(f"missing-referenced-file: {p}", code="missing-referenced-file")
    validate_file_size(
        p.stat().st_size,
        max_bytes=MAX_ASEPRITE_BYTES,
        label=str(p.name),
        err_cls=AsepriteFormatError,
        code="corrupt-aseprite-chunk",
    )
    buf = p.read_bytes()
    n_bytes = len(buf)
    if n_bytes < 128:
        raise AsepriteFormatError(
            f"truncated-file: file is {n_bytes} bytes (< 128-byte Aseprite header) at offset 0",
            code="truncated-file",
        )

    (
        file_size,
        magic,
        n_frames,
        width,
        height,
        color_depth,
        flags,
        speed,
        _z1,
        _z2,
        transparent_index,
        _ign,
        num_colors,
        _pw,
        _ph,
        _gx,
        _gy,
        _gw,
        _gh,
        _fut,
    ) = struct.unpack_from("<IHHHHHIHIIB3sHBBhhHH84s", buf, 0)

    if magic != ASE_HEADER_MAGIC:
        raise AsepriteFormatError(
            f"corrupt-aseprite-chunk: invalid header magic 0x{magic:04X} (expected 0xA5E0) at offset 4",
            code="corrupt-aseprite-chunk",
        )
    if file_size > n_bytes:
        raise AsepriteFormatError(
            f"truncated-file: header declares {file_size} bytes but file has {n_bytes} bytes at offset 0",
            code="truncated-file",
        )
    if color_depth not in (8, 32):
        raise AsepriteFormatError(
            f"unsupported-color-depth: color_depth={color_depth} at offset 12 (supported: 8-bit Indexed, 32-bit RGBA)",
            code="unsupported-color-depth",
        )
    if width <= 0 or height <= 0 or n_frames <= 0:
        raise AsepriteFormatError(
            f"corrupt-aseprite-chunk: invalid dimensions {width}x{height} or frames={n_frames} at offset 6",
            code="corrupt-aseprite-chunk",
        )
    validate_canvas_bounds(
        int(width),
        int(height),
        frames=int(n_frames),
        label=str(p.name),
        err_cls=AsepriteFormatError,
        code="corrupt-aseprite-chunk",
    )

    layer_opacity_valid = bool(flags & 1)
    raw_layers: List[AsepriteLayerInfo] = []
    raw_palette: Dict[int, Tuple[int, int, int, int]] = {}
    tags: List[AsepriteTagInfo] = []
    frame_durations: List[int] = []
    # Store raw cels per frame: frame_idx -> dict[raw_layer_idx] = (x, y, cw, ch, cel_bytes) | ("linked", target_frame)
    frame_cels: List[Dict[int, Any]] = []

    off = 128
    for fi in range(n_frames):
        if off + 16 > n_bytes:
            raise AsepriteFormatError(
                f"truncated-file: truncated frame {fi} header at offset {off}",
                code="truncated-file",
            )
        f_bytes, f_magic, old_chunks, f_dur, _f_fut, new_chunks = struct.unpack_from("<IHHH2sI", buf, off)
        if f_magic != ASE_FRAME_MAGIC:
            raise AsepriteFormatError(
                f"corrupt-aseprite-chunk: invalid frame {fi} magic 0x{f_magic:04X} at offset {off}",
                code="corrupt-aseprite-chunk",
            )
        if f_bytes < 16 or off + f_bytes > n_bytes:
            raise AsepriteFormatError(
                f"truncated-file: frame {fi} size {f_bytes} exceeds file bounds at offset {off}",
                code="truncated-file",
            )
        frame_end = off + f_bytes
        n_chunks = new_chunks if new_chunks != 0 else old_chunks
        frame_durations.append(int(f_dur if f_dur > 0 else speed or 100))
        cels_this_frame: Dict[int, Any] = {}

        c_off = off + 16
        for ci in range(n_chunks):
            if c_off + 6 > frame_end:
                raise AsepriteFormatError(
                    f"truncated-file: truncated chunk {ci} header in frame {fi} at offset {c_off}",
                    code="truncated-file",
                )
            c_size, c_type = struct.unpack_from("<IH", buf, c_off)
            if c_size < 6 or c_off + c_size > frame_end:
                raise AsepriteFormatError(
                    f"corrupt-aseprite-chunk: chunk 0x{c_type:04X} bad size {c_size} in frame {fi} at offset {c_off}",
                    code="corrupt-aseprite-chunk",
                )
            p_start = c_off + 6
            p_end = c_off + c_size

            if c_type == CHUNK_PALETTE:
                if p_start + 20 > p_end:
                    raise AsepriteFormatError(
                        f"corrupt-aseprite-chunk: palette chunk 0x2019 too short at offset {c_off}",
                        code="corrupt-aseprite-chunk",
                    )
                _psize, first_i, last_i, _res = struct.unpack_from("<III8s", buf, p_start)
                cur = p_start + 20
                for idx_c in range(first_i, last_i + 1):
                    if cur + 6 > p_end:
                        raise AsepriteFormatError(
                            f"truncated-file: palette entry {idx_c} truncated at offset {cur}",
                            code="truncated-file",
                        )
                    e_flags, r, g, b, a = struct.unpack_from("<HBBBB", buf, cur)
                    cur += 6
                    if e_flags & 1:
                        _ename, cur = _read_string(buf, cur, p_end, ctx=f"palette[{idx_c}]")
                    raw_palette[idx_c] = (r, g, b, a)

            elif c_type == CHUNK_OLD_PALETTE_4 and not raw_palette:
                if p_start + 2 <= p_end:
                    (n_pkts,) = struct.unpack_from("<H", buf, p_start)
                    cur = p_start + 2
                    col_i = 0
                    for _ in range(n_pkts):
                        if cur + 2 > p_end:
                            break
                        skip, cnt = struct.unpack_from("<BB", buf, cur)
                        cur += 2
                        col_i += skip
                        n_c = 256 if cnt == 0 else cnt
                        for _k in range(n_c):
                            if cur + 3 > p_end:
                                break
                            r, g, b = struct.unpack_from("<BBB", buf, cur)
                            cur += 3
                            raw_palette[col_i] = (r, g, b, 255)
                            col_i += 1

            elif c_type == CHUNK_LAYER:
                if p_start + 16 > p_end:
                    raise AsepriteFormatError(
                        f"corrupt-aseprite-chunk: layer chunk 0x2004 too short at offset {c_off}",
                        code="corrupt-aseprite-chunk",
                    )
                l_flags, l_type, child_lvl, _dw, _dh, blend_mode, l_opacity, _lfut = struct.unpack_from(
                    "<HHHHHHB3s", buf, p_start
                )
                l_name, _ = _read_string(buf, p_start + 16, p_end, ctx=f"layer[{len(raw_layers)}]")
                li_idx = len(raw_layers)
                if l_type == LAYER_TYPE_TILEMAP:
                    raise AsepriteFormatError(
                        f"unsupported-layer-type: tilemap layer {l_name!r} (layer {li_idx}) at offset {c_off}",
                        code="unsupported-layer-type",
                    )
                if l_type == LAYER_TYPE_GROUP and not flatten_groups:
                    raise AsepriteFormatError(
                        f"unsupported-layer-type: group layer {l_name!r} (layer {li_idx}) at offset {c_off}; pass --flatten-groups to import",
                        code="unsupported-layer-type",
                    )
                if l_type == LAYER_TYPE_IMAGE:
                    if blend_mode != 0:
                        raise AsepriteFormatError(
                            f"unsupported-blend-mode: layer {l_name!r} (layer {li_idx}) uses blend_mode={blend_mode} != 0 at offset {c_off}",
                            code="unsupported-blend-mode",
                        )
                    if layer_opacity_valid and l_opacity != 255:
                        raise AsepriteFormatError(
                            f"unsupported-layer-opacity: layer {l_name!r} (layer {li_idx}) uses opacity={l_opacity} != 255 at offset {c_off}",
                            code="unsupported-layer-opacity",
                        )
                raw_layers.append(
                    AsepriteLayerInfo(
                        index=li_idx,
                        name=l_name,
                        visible=bool(l_flags & LAYER_FLAG_VISIBLE),
                        editable=bool(l_flags & LAYER_FLAG_EDITABLE),
                        blend_mode=int(blend_mode),
                        opacity=int(l_opacity),
                        layer_type=int(l_type),
                        child_level=int(child_lvl),
                    )
                )

            elif c_type == CHUNK_CEL:
                if p_start + 16 > p_end:
                    raise AsepriteFormatError(
                        f"corrupt-aseprite-chunk: cel chunk 0x2005 too short in frame {fi} at offset {c_off}",
                        code="corrupt-aseprite-chunk",
                    )
                l_idx, cx, cy, c_op, cel_type, cz, _cfut = struct.unpack_from("<HhhBHh5s", buf, p_start)
                if c_op != 255:
                    raise AsepriteFormatError(
                        f"unsupported-layer-opacity: cel in frame {fi} layer {l_idx} has opacity={c_op} != 255 at offset {c_off}",
                        code="unsupported-layer-opacity",
                    )
                cp = p_start + 16
                if cel_type == CEL_TYPE_LINKED:
                    if cp + 2 > p_end:
                        raise AsepriteFormatError(
                            f"corrupt-aseprite-chunk: linked cel truncated in frame {fi} layer {l_idx} at offset {c_off}",
                            code="corrupt-aseprite-chunk",
                        )
                    (link_frame,) = struct.unpack_from("<H", buf, cp)
                    cels_this_frame[int(l_idx)] = ("linked", int(link_frame), int(cz))
                elif cel_type in (CEL_TYPE_RAW, CEL_TYPE_COMPRESSED):
                    if cp + 4 > p_end:
                        raise AsepriteFormatError(
                            f"corrupt-aseprite-chunk: image cel dimensions missing in frame {fi} layer {l_idx} at offset {c_off}",
                            code="corrupt-aseprite-chunk",
                        )
                    cw, ch = struct.unpack_from("<HH", buf, cp)
                    bpp = 1 if color_depth == 8 else 4
                    expected_len = int(cw) * int(ch) * bpp
                    if expected_len > MAX_ZLIB_OUTPUT_BYTES:
                        raise AsepriteFormatError(
                            f"corrupt-aseprite-chunk: cel size {cw}x{ch} ({expected_len} bytes) exceeds safety bound in frame {fi} layer {l_idx} at offset {c_off}",
                            code="corrupt-aseprite-chunk",
                        )
                    raw_pix = buf[cp + 4 : p_end]
                    if cel_type == CEL_TYPE_COMPRESSED:
                        raw_pix = decompress_zlib_bounded(
                            raw_pix,
                            max_output_bytes=max(1, expected_len),
                            err_cls=AsepriteFormatError,
                            code="corrupt-aseprite-chunk",
                            context=f"frame {fi} layer {l_idx} at offset {c_off}",
                        )
                    if len(raw_pix) != expected_len:
                        raise AsepriteFormatError(
                            f"corrupt-aseprite-chunk: cel pixel byte count {len(raw_pix)} != {expected_len} in frame {fi} layer {l_idx} at offset {c_off}",
                            code="corrupt-aseprite-chunk",
                        )
                    cels_this_frame[int(l_idx)] = ("image", int(cx), int(cy), int(cw), int(ch), raw_pix, int(cz))
                elif cel_type == CEL_TYPE_TILEMAP:
                    raise AsepriteFormatError(
                        f"unsupported-layer-type: tilemap cel in frame {fi} layer {l_idx} at offset {c_off}",
                        code="unsupported-layer-type",
                    )
                else:
                    raise AsepriteFormatError(
                        f"corrupt-aseprite-chunk: unknown cel_type={cel_type} in frame {fi} layer {l_idx} at offset {c_off}",
                        code="corrupt-aseprite-chunk",
                    )

            elif c_type == CHUNK_TAGS:
                if p_start + 10 > p_end:
                    raise AsepriteFormatError(
                        f"corrupt-aseprite-chunk: tags chunk 0x2018 too short at offset {c_off}",
                        code="corrupt-aseprite-chunk",
                    )
                n_tags, _tres = struct.unpack_from("<H8s", buf, p_start)
                cur = p_start + 10
                for ti in range(n_tags):
                    if cur + 17 > p_end:
                        raise AsepriteFormatError(
                            f"truncated-file: tag {ti} truncated at offset {cur}",
                            code="truncated-file",
                        )
                    t_from, t_to, t_dir, t_rep, _t6, _tcol, _tz = struct.unpack_from("<HHBH6s3sB", buf, cur)
                    cur += 17
                    t_name, cur = _read_string(buf, cur, p_end, ctx=f"tag[{ti}]")
                    tags.append(
                        AsepriteTagInfo(
                            name=t_name,
                            from_frame=int(t_from),
                            to_frame=int(t_to),
                            direction=TAG_DIR_TO_STR.get(t_dir, "forward"),
                            repeat=int(t_rep),
                        )
                    )

            c_off += c_size
        frame_cels.append(cels_this_frame)
        off = frame_end

    # Filter to image layers (preserving ascending visual order); inherit visibility from parent group if flattened
    image_layers: List[AsepriteLayerInfo] = []
    group_vis_stack: List[Tuple[int, bool]] = []
    for linfo in raw_layers:
        while group_vis_stack and group_vis_stack[-1][0] >= linfo.child_level:
            group_vis_stack.pop()
        eff_vis = linfo.visible and all(v for _lvl, v in group_vis_stack)
        if linfo.layer_type == LAYER_TYPE_GROUP:
            group_vis_stack.append((linfo.child_level, eff_vis))
            continue
        image_layers.append(
            AsepriteLayerInfo(
                index=linfo.index,
                name=linfo.name,
                visible=eff_vis,
                editable=linfo.editable,
                blend_mode=linfo.blend_mode,
                opacity=linfo.opacity,
                layer_type=linfo.layer_type,
                child_level=linfo.child_level,
            )
        )

    # Resolve palette and convert all cels into Pixelsmith Grid arrays
    def _resolve_cel(fi: int, raw_li: int) -> Optional[Tuple[int, int, int, int, bytes, int]]:
        seen = set()
        cur_f = fi
        outer_cz: Optional[int] = None
        while cur_f not in seen:
            seen.add(cur_f)
            c = frame_cels[cur_f].get(raw_li)
            if c is None:
                return None
            if c[0] == "linked":
                if outer_cz is None:
                    outer_cz = int(c[2])
                cur_f = c[1]
                if not (0 <= cur_f < n_frames):
                    raise AsepriteFormatError(
                        f"corrupt-aseprite-chunk: linked cel points to out-of-range frame {cur_f}",
                        code="corrupt-aseprite-chunk",
                    )
                continue
            cz_eff = outer_cz if outer_cz is not None else int(c[6])
            return c[1], c[2], c[3], c[4], c[5], cz_eff
        return None

    palette: List[RGB] = []
    idx_map_8bit: Dict[int, int] = {}
    rgb_map_32bit: Dict[RGB, int] = {}

    if color_depth == 8:
        # Scan actually used non-transparent pixel indices first (handles sparse palettes & 256-slot palettes cleanly)
        used_raw_indices: set[int] = set()
        for fi in range(n_frames):
            for linfo in image_layers:
                rc = _resolve_cel(fi, linfo.index)
                if rc is None:
                    continue
                _x, _y, _cw, _ch, raw_pix, _cz = rc
                arr = np.frombuffer(raw_pix, dtype=np.uint8)
                for u in np.unique(arr).tolist():
                    if int(u) != transparent_index:
                        used_raw_indices.add(int(u))

        if len(used_raw_indices) > MAX_COLORS:
            raise AsepriteFormatError(
                f"palette-exceeds-62: sprite uses {len(used_raw_indices)} > {MAX_COLORS} distinct opaque indexed colors; run `pixelsmith clean --colors 16`",
                code="palette-exceeds-62",
            )

        # Iterate sorted existing palette keys (never range(max_key + 1) which can hang on sparse keys)
        declared_non_trans = [pi for pi in sorted(raw_palette.keys()) if pi != transparent_index]
        if len(declared_non_trans) <= MAX_COLORS and used_raw_indices.issubset(set(declared_non_trans)):
            chosen_indices = declared_non_trans
        else:
            chosen_indices = sorted(used_raw_indices)

        for pi in chosen_indices:
            rgba = raw_palette.get(pi)
            if rgba is None:
                # Pixel references an index missing from palette chunk; fail closed
                raise AsepriteFormatError(
                    f"corrupt-aseprite-chunk: pixel references undefined palette index {pi}",
                    code="corrupt-aseprite-chunk",
                )
            idx_map_8bit[pi] = len(palette)
            palette.append((rgba[0], rgba[1], rgba[2]))
    else:
        # 32-bit RGBA: collect unique opaque colors (alpha >= 128)
        for fi in range(n_frames):
            for linfo in image_layers:
                rc = _resolve_cel(fi, linfo.index)
                if rc is None:
                    continue
                _x, _y, cw, ch, raw_pix, _cz = rc
                arr = np.frombuffer(raw_pix, dtype=np.uint8).reshape(ch, cw, 4)
                op_px = arr[arr[..., 3] >= 128, :3]
                if len(op_px):
                    for rgb_row in np.unique(op_px, axis=0):
                        t = (int(rgb_row[0]), int(rgb_row[1]), int(rgb_row[2]))
                        if t not in rgb_map_32bit:
                            if len(palette) >= MAX_COLORS:
                                raise AsepriteFormatError(
                                    f"palette-exceeds-62: RGBA sprite contains >{MAX_COLORS} unique opaque colors; quantize via `pixelsmith clean`",
                                    code="palette-exceeds-62",
                                )
                            rgb_map_32bit[t] = len(palette)
                            palette.append(t)

    if not palette:
        palette = [(0, 0, 0)]

    # Disambiguate duplicate layer names if any
    seen_names: Dict[str, int] = {}
    unique_layer_names: List[str] = []
    for linfo in image_layers:
        base = linfo.name or f"layer_{linfo.index}"
        if base in seen_names:
            seen_names[base] += 1
            unique_layer_names.append(f"{base}_{seen_names[base]}")
        else:
            seen_names[base] = 0
            unique_layer_names.append(base)

    layer_grids: Dict[str, List[Grid]] = {nm: [] for nm in unique_layer_names}
    composite_grids: List[Grid] = []

    for fi in range(n_frames):
        comp = np.full((height, width), TRANSPARENT, dtype=np.int16)
        frame_draw: List[Tuple[int, int, int, AsepriteLayerInfo, np.ndarray]] = []
        for linfo, lname in zip(image_layers, unique_layer_names):
            ldata = np.full((height, width), TRANSPARENT, dtype=np.int16)
            cz = 0
            rc = _resolve_cel(fi, linfo.index)
            if rc is not None:
                cx, cy, cw, ch, raw_pix, cz = rc
                # Compute intersection with canvas [0..width) x [0..height)
                sx0 = max(0, -cx)
                sy0 = max(0, -cy)
                dx0 = max(0, cx)
                dy0 = max(0, cy)
                copy_w = min(cw - sx0, width - dx0)
                copy_h = min(ch - sy0, height - dy0)
                if copy_w > 0 and copy_h > 0:
                    if color_depth == 8:
                        src = np.frombuffer(raw_pix, dtype=np.uint8).reshape(ch, cw)[
                            sy0 : sy0 + copy_h, sx0 : sx0 + copy_w
                        ]
                        sub_out = np.full((copy_h, copy_w), TRANSPARENT, dtype=np.int16)
                        for raw_i, p_i in idx_map_8bit.items():
                            sub_out[src == raw_i] = p_i
                        ldata[dy0 : dy0 + copy_h, dx0 : dx0 + copy_w] = sub_out
                    else:
                        src = np.frombuffer(raw_pix, dtype=np.uint8).reshape(ch, cw, 4)[
                            sy0 : sy0 + copy_h, sx0 : sx0 + copy_w
                        ]
                        sub_out = np.full((copy_h, copy_w), TRANSPARENT, dtype=np.int16)
                        for py in range(copy_h):
                            for px in range(copy_w):
                                if int(src[py, px, 3]) >= 128:
                                    t = (int(src[py, px, 0]), int(src[py, px, 1]), int(src[py, px, 2]))
                                    sub_out[py, px] = rgb_map_32bit[t]
                        ldata[dy0 : dy0 + copy_h, dx0 : dx0 + copy_w] = sub_out
            layer_grids[lname].append(Grid(ldata, list(palette)))
            frame_draw.append((linfo.index + cz, cz, linfo.index, linfo, ldata))
        frame_draw.sort(key=lambda item: (item[0], item[1], item[2]))
        for _ord_sum, _cz, _li, linfo, ldata in frame_draw:
            if linfo.visible:
                m = ldata >= 0
                comp[m] = ldata[m]
        composite_grids.append(Grid(comp, list(palette)))

    return AsepriteDocument(
        width=int(width),
        height=int(height),
        color_depth=int(color_depth),
        palette=palette,
        layers=image_layers,
        frame_durations_ms=frame_durations,
        tags=tags,
        layer_grids=layer_grids,
        composite_grids=composite_grids,
    )


def import_aseprite_to_dir(
    ase_path: str | Path,
    out_dir: str | Path,
    *,
    flatten_groups: bool = False,
) -> Dict[str, Any]:
    """Import an `.aseprite` file into editable `.pgrid` files + metadata manifest."""
    doc = read_aseprite(ase_path, flatten_groups=flatten_groups)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    master_p = out / "master.pgrid"
    doc.composite_grids[0].save(str(master_p))

    frame_paths: List[str] = []
    if len(doc.composite_grids) > 1:
        fdir = out / "frames"
        fdir.mkdir(parents=True, exist_ok=True)
        for fi, g in enumerate(doc.composite_grids):
            fp = fdir / f"f{fi:02d}.pgrid"
            g.save(str(fp))
            frame_paths.append(str(fp))

    layer_dirs: Dict[str, List[str]] = {}
    used_layer_dir_names: set[str] = set()
    if len(doc.layers) > 1:
        for lname, lgrids in doc.layer_grids.items():
            safe = sanitize_layer_filename(lname, used=used_layer_dir_names, fallback="layer")
            ldir = out / "layers" / safe
            ldir.mkdir(parents=True, exist_ok=True)
            lpaths: List[str] = []
            for fi, g in enumerate(lgrids):
                lp = ldir / f"f{fi:02d}.pgrid"
                g.save(str(lp))
                lpaths.append(str(lp))
            layer_dirs[lname] = lpaths

    meta = {
        "schema": "pixelsmith-aseprite-import/1",
        "source": str(ase_path),
        "size": [doc.width, doc.height],
        "color_depth": doc.color_depth,
        "palette": [to_hex(c) for c in doc.palette],
        "frames": len(doc.composite_grids),
        "frame_durations_ms": doc.frame_durations_ms,
        "layers": [
            {"name": l.name, "visible": l.visible, "opacity": l.opacity, "blend_mode": l.blend_mode}
            for l in doc.layers
        ],
        "tags": [
            {
                "name": t.name,
                "from_frame": t.from_frame,
                "to_frame": t.to_frame,
                "direction": t.direction,
                "repeat": t.repeat,
            }
            for t in doc.tags
        ],
        "master_pgrid": str(master_p),
        "frame_pgrids": frame_paths,
        "layer_pgrids": layer_dirs,
    }
    meta_p = out / "aseprite_import.json"
    meta_p.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    meta["manifest"] = str(meta_p)
    return meta
