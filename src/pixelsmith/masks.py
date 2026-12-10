"""Shared binary & soft alpha mask primitives for multi-layer scenes and atmospheric effects.

All masks are deterministic 2D `uint8` arrays of shape `(height, width)` with values
in `0..255` (`0` = fully masked out, `255` = fully unmasked).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

from .anatomy import SpecError, is_int_strict, is_num_strict, resolve_contained_file
from .grid import Grid
from .safety import validate_canvas_bounds, validate_file_size

MASK_KINDS = (
    "rect",
    "ellipse",
    "polygon",
    "linear_gradient",
    "radial_gradient",
    "shaft",
    "png",
    "pgrid",
    "composite",
)

COMBINE_MODES = ("intersect", "union", "subtract", "multiply")


def _clip_u8(arr: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(arr), 0, 255).astype(np.uint8)


def feather_mask(mask: np.ndarray, radius: int) -> np.ndarray:
    """Separable integer-safe box-blur feathering on a `(H, W) uint8` mask."""
    r = int(radius)
    m = np.asarray(mask, dtype=np.uint8)
    if r <= 0:
        return m.copy()
    h, w = m.shape
    if h == 0 or w == 0:
        return m.copy()
    k = 2 * r + 1
    # Horizontal pass with edge padding
    pad_h = np.pad(m.astype(np.int32), ((0, 0), (r, r)), mode="edge")
    cs_h = np.zeros((h, w + 2 * r + 1), dtype=np.int32)
    cs_h[:, 1:] = pad_h.cumsum(axis=1)
    tmp = (cs_h[:, k:] - cs_h[:, :-k] + r) // k
    # Vertical pass with edge padding
    pad_v = np.pad(tmp, ((r, r), (0, 0)), mode="edge")
    cs_v = np.zeros((h + 2 * r + 1, w), dtype=np.int32)
    cs_v[1:, :] = pad_v.cumsum(axis=0)
    out = (cs_v[k:, :] - cs_v[:-k, :] + r) // k
    return np.clip(out, 0, 255).astype(np.uint8)


def invert_mask(mask: np.ndarray) -> np.ndarray:
    """Invert a `(H, W) uint8` mask (`255 - m`)."""
    return (255 - np.asarray(mask, dtype=np.uint8)).astype(np.uint8)


def combine_masks(a: np.ndarray, b: np.ndarray, mode: str = "intersect") -> np.ndarray:
    """Combine two equal-shape `(H, W) uint8` masks."""
    ma = np.asarray(a, dtype=np.uint8)
    mb = np.asarray(b, dtype=np.uint8)
    if ma.shape != mb.shape:
        raise SpecError(f"mask shape mismatch: {ma.shape} vs {mb.shape}", code="invalid-spec-field")
    if mode == "intersect":
        return np.minimum(ma, mb)
    if mode == "union":
        return np.maximum(ma, mb)
    if mode == "subtract":
        return np.clip(ma.astype(np.int16) - mb.astype(np.int16), 0, 255).astype(np.uint8)
    if mode == "multiply":
        return ((ma.astype(np.uint16) * mb.astype(np.uint16) + 127) // 255).astype(np.uint8)
    raise SpecError(f"unknown mask combine mode {mode!r}; expected one of {COMBINE_MODES}", code="invalid-spec-field")


def rect_mask(
    width: int,
    height: int,
    x: int,
    y: int,
    w: int,
    h: int,
    *,
    value: int = 255,
    feather: int = 0,
) -> np.ndarray:
    validate_canvas_bounds(int(width), int(height), label="rect_mask")
    out = np.zeros((int(height), int(width)), dtype=np.uint8)
    x0 = max(0, int(x))
    y0 = max(0, int(y))
    x1 = min(int(width), int(x) + max(0, int(w)))
    y1 = min(int(height), int(y) + max(0, int(h)))
    if x1 > x0 and y1 > y0:
        out[y0:y1, x0:x1] = int(max(0, min(255, value)))
    return feather_mask(out, feather) if feather > 0 else out


def ellipse_mask(
    width: int,
    height: int,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    *,
    value: int = 255,
    feather: int = 0,
) -> np.ndarray:
    validate_canvas_bounds(int(width), int(height), label="ellipse_mask")
    rx_f = max(1e-6, float(rx))
    ry_f = max(1e-6, float(ry))
    yy, xx = np.mgrid[0 : int(height), 0 : int(width)]
    dist = ((xx + 0.5 - float(cx)) / rx_f) ** 2 + ((yy + 0.5 - float(cy)) / ry_f) ** 2
    out = np.where(dist <= 1.0, int(max(0, min(255, value))), 0).astype(np.uint8)
    return feather_mask(out, feather) if feather > 0 else out


def polygon_mask(
    width: int,
    height: int,
    points: Sequence[Sequence[float]],
    *,
    value: int = 255,
    feather: int = 0,
) -> np.ndarray:
    validate_canvas_bounds(int(width), int(height), label="polygon_mask")
    if len(points) < 3:
        raise SpecError("polygon mask requires at least 3 vertices", code="invalid-spec-field")
    img = Image.new("L", (int(width), int(height)), 0)
    draw = ImageDraw.Draw(img)
    pts = [(float(p[0]), float(p[1])) for p in points]
    draw.polygon(pts, fill=int(max(0, min(255, value))))
    out = np.asarray(img, dtype=np.uint8)
    return feather_mask(out, feather) if feather > 0 else out


def linear_gradient_mask(
    width: int,
    height: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    start: int = 255,
    end: int = 0,
) -> np.ndarray:
    validate_canvas_bounds(int(width), int(height), label="linear_gradient_mask")
    dx = float(x1) - float(x0)
    dy = float(y1) - float(y0)
    denom = dx * dx + dy * dy
    if denom <= 1e-12:
        return np.full((int(height), int(width)), int(max(0, min(255, start))), dtype=np.uint8)
    yy, xx = np.mgrid[0 : int(height), 0 : int(width)]
    t = ((xx + 0.5 - float(x0)) * dx + (yy + 0.5 - float(y0)) * dy) / denom
    t = np.clip(t, 0.0, 1.0)
    return _clip_u8(float(start) + (float(end) - float(start)) * t)


def radial_gradient_mask(
    width: int,
    height: int,
    cx: float,
    cy: float,
    inner_r: float,
    outer_r: float,
    *,
    inner: int = 255,
    outer: int = 0,
) -> np.ndarray:
    validate_canvas_bounds(int(width), int(height), label="radial_gradient_mask")
    yy, xx = np.mgrid[0 : int(height), 0 : int(width)]
    dist = np.hypot(xx + 0.5 - float(cx), yy + 0.5 - float(cy))
    ir = max(0.0, float(inner_r))
    orr = max(ir + 1e-6, float(outer_r))
    t = np.clip((dist - ir) / (orr - ir), 0.0, 1.0)
    return _clip_u8(float(inner) + (float(outer) - float(inner)) * t)


def shaft_mask(
    width: int,
    height: int,
    x_top: float,
    width_top: float,
    x_bottom: float,
    width_bottom: float,
    *,
    y_top: float = 0.0,
    y_bottom: Optional[float] = None,
    top_alpha: int = 255,
    bottom_alpha: int = 40,
    edge_softness: float = 0.25,
) -> np.ndarray:
    """Angled trapezoidal light-shaft mask with smooth cross-beam and vertical falloff."""
    validate_canvas_bounds(int(width), int(height), label="shaft_mask")
    yb = float(height) if y_bottom is None else float(y_bottom)
    yt = float(y_top)
    span_y = max(1e-6, yb - yt)
    yy, xx = np.mgrid[0 : int(height), 0 : int(width)]
    yf = yy.astype(np.float64) + 0.5
    xf = xx.astype(np.float64) + 0.5

    v = (yf - yt) / span_y
    in_y = (v >= 0.0) & (v <= 1.0)
    vc = np.clip(v, 0.0, 1.0)

    cx = float(x_top) + (float(x_bottom) - float(x_top)) * vc
    half_w = np.maximum(0.5, 0.5 * (float(width_top) + (float(width_bottom) - float(width_top)) * vc))
    norm_x = np.abs(xf - cx) / half_w

    soft = max(0.0, min(1.0, float(edge_softness)))
    if soft <= 1e-6:
        cross = (norm_x <= 1.0).astype(np.float64)
    else:
        inner = max(0.0, 1.0 - soft)
        cross = np.clip((1.0 - norm_x) / max(1e-6, 1.0 - inner), 0.0, 1.0)
        # Smoothstep falloff across beam edges
        cross = cross * cross * (3.0 - 2.0 * cross)

    vert = float(top_alpha) + (float(bottom_alpha) - float(top_alpha)) * vc
    val = np.where(in_y, cross * vert, 0.0)
    return _clip_u8(val)


def load_mask_png(
    path: str | Path,
    *,
    expected_size: Optional[Tuple[int, int]] = None,
    channel: str = "alpha",
) -> np.ndarray:
    """Load a PNG mask (`alpha` or `luma`) with size & dimension safety bounds."""
    p = Path(path)
    validate_file_size(p.stat().st_size, label=str(p.name))
    with Image.open(p) as img:
        w, h = img.size
        validate_canvas_bounds(w, h, label=str(p.name))
        if expected_size is not None and (w, h) != (int(expected_size[0]), int(expected_size[1])):
            raise SpecError(
                f"mask PNG {p.name!r} is {w}x{h}, expected {expected_size[0]}x{expected_size[1]}",
                code="invalid-spec-field",
            )
        if channel == "alpha":
            arr = np.asarray(img.convert("RGBA"), dtype=np.uint8)[..., 3]
        elif channel == "luma":
            arr = np.asarray(img.convert("L"), dtype=np.uint8)
        else:
            raise SpecError(f"mask PNG channel must be 'alpha' or 'luma' (got {channel!r})", code="invalid-spec-field")
    return arr.copy()


def load_mask_pgrid(
    path: str | Path,
    *,
    expected_size: Optional[Tuple[int, int]] = None,
) -> np.ndarray:
    """Load a `.pgrid` file as a binary `0/255` silhouette mask."""
    p = Path(path)
    validate_file_size(p.stat().st_size, label=str(p.name))
    g = Grid.from_text(p.read_text(encoding="utf-8"))
    validate_canvas_bounds(g.width, g.height, label=str(p.name))
    if expected_size is not None and (g.width, g.height) != (int(expected_size[0]), int(expected_size[1])):
        raise SpecError(
            f"mask pgrid {p.name!r} is {g.width}x{g.height}, expected {expected_size[0]}x{expected_size[1]}",
            code="invalid-spec-field",
        )
    return np.where(g.data >= 0, 255, 0).astype(np.uint8)


def validate_mask_spec_structure(
    spec: Any,
    *,
    label: str = "mask",
    base_dir: Optional[str | Path] = None,
    err_cls: type[Exception] = SpecError,
) -> None:
    """Validate declarative mask spec syntax (dict or `[x, y, w, h]` shorthand) and optional file containment."""
    if isinstance(spec, (list, tuple)):
        if len(spec) != 4 or not all(is_int_strict(v) for v in spec):
            raise err_cls(
                f"{label}: rect mask shorthand must be [x, y, w, h] integers",
                code="invalid-field-type",
            )
        if int(spec[2]) < 1 or int(spec[3]) < 1:
            raise err_cls(
                f"{label}: rect mask shorthand [x, y, w, h] requires w >= 1 and h >= 1",
                code="invalid-spec-field",
            )
        return
    if not isinstance(spec, dict):
        raise err_cls(f"{label} spec must be a JSON object or [x, y, w, h] list", code="invalid-field-type")
    kind = spec.get("kind")
    if kind not in MASK_KINDS:
        raise err_cls(f"{label}.kind must be one of {MASK_KINDS} (got {kind!r})", code="invalid-spec-field")
    if "feather" in spec and spec["feather"] is not None:
        if not is_int_strict(spec["feather"]) or int(spec["feather"]) < 0:
            raise err_cls(f"{label}.feather must be int >= 0", code="invalid-spec-field")
    if kind == "polygon":
        pts = spec.get("points")
        if not isinstance(pts, list) or len(pts) < 3:
            raise err_cls(f"{label}: polygon mask requires 'points' list with >= 3 vertices", code="invalid-spec-field")
    elif kind in ("png", "pgrid"):
        rel = spec.get("path")
        if not isinstance(rel, str) or not rel.strip():
            raise err_cls(f"{label}: mask kind {kind!r} requires a non-empty 'path'", code="invalid-spec-field")
        if base_dir is not None:
            bdir = Path(base_dir).resolve()
            resolve_contained_file(bdir, rel, bdir, bdir, max_leading_up=0, err_cls=err_cls)
    elif kind == "composite":
        items = spec.get("items")
        if not isinstance(items, list) or not items:
            raise err_cls(f"{label}: composite mask requires non-empty 'items' list", code="invalid-spec-field")
        mode = str(spec.get("mode", "union"))
        if mode not in COMBINE_MODES:
            raise err_cls(f"{label}.mode must be one of {COMBINE_MODES} (got {mode!r})", code="invalid-spec-field")
        for idx, sub in enumerate(items):
            validate_mask_spec_structure(sub, label=f"{label}.items[{idx}]", base_dir=base_dir, err_cls=err_cls)


def build_mask_from_spec(
    spec: Dict[str, Any] | Sequence[int],
    width: int,
    height: int,
    *,
    base_dir: Optional[str | Path] = None,
) -> np.ndarray:
    """Evaluate a declarative mask specification (dict or `[x, y, w, h]` shorthand) into a `(height, width) uint8` mask."""
    if isinstance(spec, (list, tuple)):
        if len(spec) != 4 or not all(is_int_strict(v) for v in spec):
            raise SpecError("rect mask shorthand must be [x, y, w, h] integers", code="invalid-field-type")
        if int(spec[2]) < 1 or int(spec[3]) < 1:
            raise SpecError("rect mask shorthand [x, y, w, h] requires w >= 1 and h >= 1", code="invalid-spec-field")
        return rect_mask(width, height, int(spec[0]), int(spec[1]), int(spec[2]), int(spec[3]))
    if not isinstance(spec, dict):
        raise SpecError("mask spec must be a JSON object or [x, y, w, h] list", code="invalid-field-type")
    kind = spec.get("kind")
    if kind not in MASK_KINDS:
        raise SpecError(f"mask.kind must be one of {MASK_KINDS} (got {kind!r})", code="invalid-spec-field")

    feather = int(spec.get("feather", 0))
    if feather < 0:
        raise SpecError("mask.feather must be >= 0", code="invalid-spec-field")

    if kind == "rect":
        m = rect_mask(
            width,
            height,
            int(spec.get("x", 0)),
            int(spec.get("y", 0)),
            int(spec.get("w", width)),
            int(spec.get("h", height)),
            value=int(spec.get("value", 255)),
        )
    elif kind == "ellipse":
        m = ellipse_mask(
            width,
            height,
            float(spec.get("cx", width * 0.5)),
            float(spec.get("cy", height * 0.5)),
            float(spec.get("rx", width * 0.5)),
            float(spec.get("ry", height * 0.5)),
            value=int(spec.get("value", 255)),
        )
    elif kind == "polygon":
        pts = spec.get("points")
        if not isinstance(pts, list):
            raise SpecError("polygon mask requires 'points' list", code="invalid-spec-field")
        m = polygon_mask(width, height, pts, value=int(spec.get("value", 255)))
    elif kind == "linear_gradient":
        m = linear_gradient_mask(
            width,
            height,
            float(spec.get("x0", 0.0)),
            float(spec.get("y0", 0.0)),
            float(spec.get("x1", 0.0)),
            float(spec.get("y1", float(height))),
            start=int(spec.get("start", 255)),
            end=int(spec.get("end", 0)),
        )
    elif kind == "radial_gradient":
        m = radial_gradient_mask(
            width,
            height,
            float(spec.get("cx", width * 0.5)),
            float(spec.get("cy", height * 0.5)),
            float(spec.get("inner_r", 0.0)),
            float(spec.get("outer_r", max(width, height) * 0.5)),
            inner=int(spec.get("inner", 255)),
            outer=int(spec.get("outer", 0)),
        )
    elif kind == "shaft":
        m = shaft_mask(
            width,
            height,
            float(spec.get("x_top", width * 0.3)),
            float(spec.get("width_top", max(4.0, width * 0.15))),
            float(spec.get("x_bottom", width * 0.5)),
            float(spec.get("width_bottom", max(8.0, width * 0.3))),
            y_top=float(spec.get("y_top", 0.0)),
            y_bottom=float(spec["y_bottom"]) if spec.get("y_bottom") is not None else None,
            top_alpha=int(spec.get("top_alpha", 255)),
            bottom_alpha=int(spec.get("bottom_alpha", 40)),
            edge_softness=float(spec.get("edge_softness", 0.25)),
        )
    elif kind in ("png", "pgrid"):
        rel = spec.get("path")
        if not isinstance(rel, str) or not rel.strip():
            raise SpecError(f"mask kind {kind!r} requires a non-empty 'path'", code="invalid-spec-field")
        if base_dir is not None:
            bdir = Path(base_dir).resolve()
            resolved = resolve_contained_file(bdir, rel, bdir, bdir, max_leading_up=0)
        else:
            resolved = Path(rel)
        if kind == "png":
            m = load_mask_png(resolved, expected_size=(width, height), channel=str(spec.get("channel", "alpha")))
        else:
            m = load_mask_pgrid(resolved, expected_size=(width, height))
    else:  # composite
        items = spec.get("items")
        if not isinstance(items, list) or not items:
            raise SpecError("composite mask requires non-empty 'items' list", code="invalid-spec-field")
        mode = str(spec.get("mode", "union"))
        m = build_mask_from_spec(items[0], width, height, base_dir=base_dir)
        for sub in items[1:]:
            m = combine_masks(m, build_mask_from_spec(sub, width, height, base_dir=base_dir), mode=mode)

    if feather > 0:
        m = feather_mask(m, feather)
    if bool(spec.get("invert", False)):
        m = invert_mask(m)
    return m


def apply_mask_to_rgba(rgba: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Modulate an `(H, W, 4)` RGBA array's alpha channel by a `(H, W) uint8` mask."""
    arr = np.asarray(rgba, dtype=np.uint8)
    m = np.asarray(mask, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] != 4:
        raise SpecError(f"expected (H, W, 4) RGBA array, got {arr.shape}", code="invalid-spec-field")
    if arr.shape[:2] != m.shape:
        raise SpecError(f"mask shape {m.shape} does not match RGBA shape {arr.shape[:2]}", code="invalid-spec-field")
    out = arr.copy()
    out[..., 3] = ((out[..., 3].astype(np.uint16) * m.astype(np.uint16) + 127) // 255).astype(np.uint8)
    return out
