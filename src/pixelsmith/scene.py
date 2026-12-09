"""Declarative multi-layer scene engine (`pixelsmith-scene/1`, OD-08 Option A).

Builds static or animated multi-layer pixel-art scenes directly over Pixelsmith's
shared Aseprite-parity compositor (`compositor.py`), alpha masks (`masks.py`), and
verified three-form output contract (`output_package.py`: Form A composite + Form B
independent alpha component PNGs & manifest + Form C editable `.aseprite`).
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .anatomy import SpecError, check_closed_keys, check_no_approval_keys, is_int_strict, is_num_strict, resolve_contained_file
from .compositor import normalize_blend_mode
from .grid import Grid
from .masks import apply_mask_to_rgba, build_mask_from_spec, shaft_mask
from .output_package import (
    SEPARABILITY_MODES,
    PackageLayerSpec,
    export_three_form_package,
    verify_output_package,
)
from .palette import MAX_INDEXED_COLORS, RGB, load_palette, parse_hex
from .safety import validate_canvas_bounds, validate_file_size

SCENE_SCHEMA = "pixelsmith-scene/1"

SCENE_LAYER_KINDS = (
    "solid",
    "gradient",
    "image",
    "pgrid",
    "sprite",
    "fog",
    "sunlight",
    "lighting",
    "particles",
    "post_processing",
)

MAX_SCENE_PARTICLES = 256

_TOP_REQ = {"schema", "name", "canvas", "layers"}
_TOP_OPT = {
    "color_mode",
    "palette",
    "frames",
    "fps",
    "duration_ms",
    "frame_durations_ms",
    "loop",
    "direction",
    "pivot_norm",
    "pivot_origin",
    "notes",
}

_LAYER_REQ = {"id", "kind"}
_LAYER_OPT = {
    "name",
    "z",
    "visible",
    "opacity",
    "blend_mode",
    "static",
    "separability",
    "offset",
    "mask",
    "color",
    "stops",
    "direction",
    "source",
    "sources",
    "resize_mode",
    "band_y",
    "band_height",
    "density",
    "wisp_scale",
    "seed",
    "shafts",
    "count",
    "size_px",
    "drift_x",
    "drift_y",
    "twinkle_cycles",
    "vignette",
    "dither",
    "operators",
    "notes",
}

_OP_KINDS = (
    "wrap_drift",
    "opacity_pulse",
    "wave_sway",
    "offset_frames",
    "dither_pulse",
    "palette_cycle",
    "ramp_shift",
)


def parse_rgba(value: Any, *, label: str = "color") -> Tuple[int, int, int, int]:
    """Parse hex `#rrggbb` / `#rrggbbaa` or `[r, g, b]` / `[r, g, b, a]` into 8-bit RGBA."""
    if isinstance(value, str):
        s = value.strip()
        if s.startswith("#"):
            s = s[1:]
        if len(s) == 6:
            r, g, b = parse_hex("#" + s)
            return (r, g, b, 255)
        if len(s) == 8:
            try:
                return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
            except ValueError as exc:
                raise SpecError(f"{label}: invalid RGBA hex {value!r}", code="invalid-spec-field") from exc
        raise SpecError(f"{label}: hex color must be #rrggbb or #rrggbbaa (got {value!r})", code="invalid-spec-field")
    if isinstance(value, (list, tuple)) and len(value) in (3, 4):
        vals: List[int] = []
        for c in value:
            if not is_int_strict(c) or not (0 <= int(c) <= 255):
                raise SpecError(f"{label}: channel must be int 0..255 (got {c!r})", code="invalid-spec-field")
            vals.append(int(c))
        if len(vals) == 3:
            vals.append(255)
        return (vals[0], vals[1], vals[2], vals[3])
    raise SpecError(f"{label}: expected #rrggbb[#aa] or [r,g,b[,a]]", code="invalid-field-type")


def _resolve_scene_palette(raw_pal: Any) -> Optional[List[RGB]]:
    if raw_pal is None:
        return None
    if isinstance(raw_pal, str):
        return load_palette(raw_pal, max_colors=MAX_INDEXED_COLORS)
    if isinstance(raw_pal, list):
        out: List[RGB] = []
        for idx, item in enumerate(raw_pal):
            r, g, b, _ = parse_rgba(item, label=f"palette[{idx}]")
            out.append((r, g, b))
        if len(out) > MAX_INDEXED_COLORS:
            raise SpecError(
                f"scene palette has {len(out)} colors (max {MAX_INDEXED_COLORS} for indexed mode)",
                code="palette-exceeds-255",
            )
        return out
    raise SpecError("scene.palette must be a palette name/path or list of colors", code="invalid-field-type")


def validate_scene_spec(
    raw: Any,
    *,
    base_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Validate and normalize a closed `pixelsmith-scene/1` specification."""
    check_no_approval_keys(raw, err_cls=SpecError)
    obj = copy.deepcopy(check_closed_keys(raw, _TOP_REQ, _TOP_OPT, "scene.json", err_cls=SpecError))

    if obj["schema"] != SCENE_SCHEMA:
        raise SpecError(f"scene.schema must be {SCENE_SCHEMA!r} (got {obj['schema']!r})", code="invalid-spec-field")
    if not isinstance(obj["name"], str) or not obj["name"].strip():
        raise SpecError("scene.name must be a non-empty string", code="invalid-field-type")

    canvas = obj["canvas"]
    if not isinstance(canvas, dict):
        raise SpecError("scene.canvas must be an object {width, height}", code="invalid-field-type")
    check_closed_keys(canvas, {"width", "height"}, set(), "scene.canvas", err_cls=SpecError)
    if not is_int_strict(canvas["width"]) or not is_int_strict(canvas["height"]):
        raise SpecError("scene.canvas width/height must be integers", code="invalid-field-type")
    width, height = int(canvas["width"]), int(canvas["height"])

    color_mode = str(obj.get("color_mode", "rgba"))
    if color_mode not in ("rgba", "indexed"):
        raise SpecError(f"scene.color_mode must be 'rgba' or 'indexed' (got {color_mode!r})", code="invalid-spec-field")
    obj["color_mode"] = color_mode
    pal = _resolve_scene_palette(obj.get("palette"))
    if color_mode == "indexed" and not pal:
        raise SpecError("scene.color_mode='indexed' requires an explicit 'palette'", code="invalid-spec-field")
    obj["_resolved_palette"] = pal

    # Timing resolution
    if "frame_durations_ms" in obj and obj["frame_durations_ms"] is not None:
        durs = obj["frame_durations_ms"]
        if not isinstance(durs, list) or not durs or any(not is_int_strict(d) or int(d) <= 0 for d in durs):
            raise SpecError("scene.frame_durations_ms must be a non-empty list of positive ints", code="invalid-spec-field")
        frame_durations_ms = [int(d) for d in durs]
    else:
        n_frames = int(obj.get("frames", 1))
        if not is_int_strict(obj.get("frames", 1)) or n_frames < 1:
            raise SpecError("scene.frames must be an integer >= 1", code="invalid-spec-field")
        if "duration_ms" in obj and obj["duration_ms"] is not None:
            if not is_int_strict(obj["duration_ms"]) or int(obj["duration_ms"]) <= 0:
                raise SpecError("scene.duration_ms must be a positive int", code="invalid-spec-field")
            per_ms = int(obj["duration_ms"])
        elif "fps" in obj and obj["fps"] is not None:
            if not is_num_strict(obj["fps"]) or float(obj["fps"]) <= 0.0:
                raise SpecError("scene.fps must be numeric > 0", code="invalid-spec-field")
            per_ms = max(10, int(round(1000.0 / float(obj["fps"]))))
        else:
            per_ms = 100
        frame_durations_ms = [per_ms] * n_frames

    n_frames = len(frame_durations_ms)
    validate_canvas_bounds(width, height, frames=n_frames, label=obj["name"])
    obj["frame_durations_ms"] = frame_durations_ms
    obj["frames"] = n_frames
    obj["asset_kind"] = "animated" if n_frames > 1 else "static"
    obj["loop"] = bool(obj.get("loop", True))
    direction = str(obj.get("direction", "forward"))
    if direction not in ("forward", "reverse", "pingpong"):
        raise SpecError(f"scene.direction must be forward|reverse|pingpong (got {direction!r})", code="invalid-spec-field")
    obj["direction"] = direction

    pnorm = obj.get("pivot_norm", [0.5, 0.0])
    if not isinstance(pnorm, list) or len(pnorm) != 2 or not all(is_num_strict(v) for v in pnorm):
        raise SpecError("scene.pivot_norm must be [x, y] numbers", code="invalid-spec-field")
    obj["pivot_norm"] = [float(pnorm[0]), float(pnorm[1])]
    obj["pivot_origin"] = str(obj.get("pivot_origin", "bottom_left"))

    raw_layers = obj["layers"]
    if not isinstance(raw_layers, list) or not raw_layers:
        raise SpecError("scene.layers must be a non-empty list", code="invalid-spec-field")

    seen_ids: set[str] = set()
    norm_layers: List[Dict[str, Any]] = []
    for li, raw_l in enumerate(raw_layers):
        label = f"scene.layers[{li}]"
        check_no_approval_keys(raw_l, err_cls=SpecError)
        ld = copy.deepcopy(check_closed_keys(raw_l, _LAYER_REQ, _LAYER_OPT, label, err_cls=SpecError))
        lid = ld["id"]
        if not isinstance(lid, str) or not lid.strip():
            raise SpecError(f"{label}.id must be a non-empty string", code="invalid-field-type")
        if lid in seen_ids:
            raise SpecError(f"duplicate scene layer id {lid!r}", code="invalid-spec-field")
        seen_ids.add(lid)

        kind = ld["kind"]
        if kind not in SCENE_LAYER_KINDS:
            raise SpecError(f"{label}.kind must be one of {SCENE_LAYER_KINDS} (got {kind!r})", code="invalid-spec-field")

        ld.setdefault("name", lid)
        ld.setdefault("z", li)
        if not is_int_strict(ld["z"]):
            raise SpecError(f"{label}.z must be an integer", code="invalid-field-type")
        ld["visible"] = bool(ld.get("visible", True))
        op_val = ld.get("opacity", 255)
        if not is_int_strict(op_val) or not (0 <= int(op_val) <= 255):
            raise SpecError(f"{label}.opacity must be int 0..255", code="invalid-spec-field")
        ld["opacity"] = int(op_val)

        default_bm = (
            "addition"
            if kind == "sunlight"
            else ("multiply" if kind == "lighting" else "normal")
        )
        bm, _ = normalize_blend_mode(str(ld.get("blend_mode", default_bm)))
        ld["blend_mode"] = bm

        sep = str(ld.get("separability", "independent_layer"))
        if sep not in SEPARABILITY_MODES:
            raise SpecError(f"{label}.separability must be one of {SEPARABILITY_MODES}", code="invalid-spec-field")
        ld["separability"] = sep

        off = ld.get("offset", [0, 0])
        if not isinstance(off, list) or len(off) != 2 or not all(is_int_strict(v) for v in off):
            raise SpecError(f"{label}.offset must be [x, y] integers", code="invalid-spec-field")
        ld["offset"] = [int(off[0]), int(off[1])]

        if kind == "particles":
            cnt = int(ld.get("count", 24))
            if cnt < 1 or cnt > MAX_SCENE_PARTICLES:
                raise SpecError(
                    f"{label}.count must be 1..{MAX_SCENE_PARTICLES} (got {cnt})",
                    code="invalid-spec-field",
                )
            ld["count"] = cnt

        if base_dir is not None:
            bdir = Path(base_dir).resolve()
            if isinstance(ld.get("source"), str) and ld["source"].strip():
                resolve_contained_file(bdir, ld["source"], bdir, bdir, max_leading_up=0)
            if isinstance(ld.get("sources"), list):
                for si, sp in enumerate(ld["sources"]):
                    if not isinstance(sp, str) or not sp.strip():
                        raise SpecError(f"{label}.sources[{si}] must be a non-empty path", code="invalid-field-type")
                    resolve_contained_file(bdir, sp, bdir, bdir, max_leading_up=0)

        ops = ld.get("operators") or []
        if not isinstance(ops, list):
            raise SpecError(f"{label}.operators must be a list", code="invalid-field-type")
        for oi, op in enumerate(ops):
            if not isinstance(op, dict) or op.get("kind") not in _OP_KINDS:
                raise SpecError(
                    f"{label}.operators[{oi}].kind must be one of {_OP_KINDS}",
                    code="invalid-spec-field",
                )
        ld["operators"] = ops
        norm_layers.append(ld)

    obj["layers"] = norm_layers
    return obj


def load_scene_spec(path: str | Path) -> Tuple[Dict[str, Any], Path]:
    """Load and validate a `pixelsmith-scene/1` JSON file with size & containment checks."""
    p = Path(path).resolve()
    validate_file_size(p.stat().st_size, label=p.name)
    raw = json.loads(p.read_text(encoding="utf-8"))
    spec = validate_scene_spec(raw, base_dir=p.parent)
    return spec, p.parent


def _load_rgba_image(path: Path, target_w: int, target_h: int, resize_mode: str = "none") -> np.ndarray:
    validate_file_size(path.stat().st_size, label=path.name)
    with Image.open(path) as img:
        w, h = img.size
        validate_canvas_bounds(w, h, label=path.name)
        rgba_img = img.convert("RGBA")
        if (w, h) != (target_w, target_h) and resize_mode == "nearest":
            rgba_img = rgba_img.resize((target_w, target_h), Image.Resampling.NEAREST)
        return np.asarray(rgba_img, dtype=np.uint8).copy()


def _load_pgrid_rgba(path: Path) -> Tuple[np.ndarray, np.ndarray]:
    validate_file_size(path.stat().st_size, label=path.name)
    g = Grid.from_text(path.read_text(encoding="utf-8"))
    validate_canvas_bounds(g.width, g.height, label=path.name)
    rgba = np.asarray(g.to_image(1).convert("RGBA"), dtype=np.uint8).copy()
    return rgba, g.data.copy()


def _render_gradient_frame(ld: Dict[str, Any], width: int, height: int) -> np.ndarray:
    stops_raw = ld.get("stops")
    if not isinstance(stops_raw, list) or len(stops_raw) < 2:
        c0 = parse_rgba(ld.get("color", "#1a2840"), label=f"{ld['id']}.color")
        stops = [(0.0, c0), (1.0, (c0[0] // 2, c0[1] // 2, c0[2] // 2, c0[3]))]
    else:
        stops = []
        for idx, st in enumerate(stops_raw):
            if isinstance(st, dict):
                pos = float(st.get("pos", idx / max(1, len(stops_raw) - 1)))
                col = parse_rgba(st["color"], label=f"{ld['id']}.stops[{idx}].color")
            else:
                pos = idx / max(1, len(stops_raw) - 1)
                col = parse_rgba(st, label=f"{ld['id']}.stops[{idx}]")
            stops.append((max(0.0, min(1.0, pos)), col))
        stops.sort(key=lambda it: it[0])

    direction = str(ld.get("direction", "vertical"))
    yy, xx = np.mgrid[0:height, 0:width]
    if direction == "horizontal":
        t = xx.astype(np.float64) / float(max(1, width - 1))
    elif direction == "radial":
        cx, cy = (width - 1) * 0.5, (height - 1) * 0.5
        rmax = max(1e-6, math.hypot(cx, cy))
        t = np.clip(np.hypot(xx - cx, yy - cy) / rmax, 0.0, 1.0)
    else:  # vertical
        t = yy.astype(np.float64) / float(max(1, height - 1))

    out = np.zeros((height, width, 4), dtype=np.float64)
    pos_arr = [p for p, _ in stops]
    col_arr = [np.array(c, dtype=np.float64) for _, c in stops]
    out[...] = col_arr[-1]
    for i in range(len(stops) - 1):
        p0, p1 = pos_arr[i], pos_arr[i + 1]
        if p1 <= p0:
            continue
        seg = (t >= p0) & (t <= p1) if i < len(stops) - 2 else (t >= p0)
        frac = np.clip((t - p0) / (p1 - p0), 0.0, 1.0)
        interp = col_arr[i][None, None, :] + (col_arr[i + 1] - col_arr[i])[None, None, :] * frac[..., None]
        out = np.where(seg[..., None], interp, out)
    out = np.where((t < pos_arr[0])[..., None], col_arr[0][None, None, :], out)
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def _render_fog_base(ld: Dict[str, Any], width: int, height: int) -> np.ndarray:
    """Deterministic horizontally tileable pixel-art mist/fog band with soft alpha."""
    r, g, b, a_max = parse_rgba(ld.get("color", [205, 228, 222, 128]), label=f"{ld['id']}.color")
    band_y = float(ld.get("band_y", height * 0.55))
    band_h = max(4.0, float(ld.get("band_height", height * 0.35)))
    density = max(0.0, min(1.0, float(ld.get("density", 0.85))))
    seed = int(ld.get("seed", 17))
    wisp_scale = max(1, int(ld.get("wisp_scale", 2)))

    yy, xx = np.mgrid[0:height, 0:width]
    # Strictly integer horizontal wave frequencies so `np.roll` wraps with 0 seam!
    theta_x = 2.0 * math.pi * (xx.astype(np.float64) / float(max(1, width)))
    p1 = (seed * 0.73) % (2.0 * math.pi)
    p2 = (seed * 1.91 + 0.8) % (2.0 * math.pi)
    p3 = (seed * 3.17 + 1.4) % (2.0 * math.pi)

    y_norm = (yy.astype(np.float64) - band_y) / band_h
    # Smooth vertical bell envelope concentrated inside [band_y, band_y + band_h]
    in_band = np.clip(1.0 - np.abs(y_norm - 0.5) * 2.0, 0.0, 1.0)
    vert_env = in_band * in_band * (3.0 - 2.0 * in_band)

    # Layered horizontal periodic wisps
    w1 = 0.5 + 0.5 * np.sin(wisp_scale * theta_x + 0.14 * yy + p1)
    w2 = 0.5 + 0.5 * np.sin((wisp_scale * 2) * theta_x - 0.23 * yy + p2)
    w3 = 0.5 + 0.5 * np.cos((wisp_scale * 3) * theta_x + 0.31 * yy + p3)
    wisp = 0.52 * w1 + 0.30 * w2 + 0.18 * w3

    alpha = np.clip(np.rint(a_max * density * vert_env * (0.35 + 0.65 * wisp)), 0, 255).astype(np.uint8)
    out = np.zeros((height, width, 4), dtype=np.uint8)
    out[..., 0] = r
    out[..., 1] = g
    out[..., 2] = b
    out[..., 3] = alpha
    return out


def _render_sunlight_base(ld: Dict[str, Any], width: int, height: int) -> np.ndarray:
    """Deterministic volumetric diagonal sunlight shafts with smooth alpha falloff."""
    r, g, b, a_max = parse_rgba(ld.get("color", [255, 240, 185, 110]), label=f"{ld['id']}.color")
    shafts = ld.get("shafts")
    if not isinstance(shafts, list) or not shafts:
        shafts = [
            {
                "x_top": width * 0.25,
                "width_top": max(6.0, width * 0.12),
                "x_bottom": width * 0.45,
                "width_bottom": max(12.0, width * 0.24),
                "top_alpha": 255,
                "bottom_alpha": 45,
                "edge_softness": 0.35,
            },
            {
                "x_top": width * 0.58,
                "width_top": max(6.0, width * 0.10),
                "x_bottom": width * 0.80,
                "width_bottom": max(12.0, width * 0.22),
                "top_alpha": 220,
                "bottom_alpha": 35,
                "edge_softness": 0.35,
            },
        ]
    acc = np.zeros((height, width), dtype=np.float64)
    for sh in shafts:
        m = shaft_mask(
            width,
            height,
            float(sh.get("x_top", width * 0.3)),
            float(sh.get("width_top", max(6.0, width * 0.12))),
            float(sh.get("x_bottom", width * 0.5)),
            float(sh.get("width_bottom", max(10.0, width * 0.22))),
            y_top=float(sh.get("y_top", 0.0)),
            y_bottom=float(sh["y_bottom"]) if sh.get("y_bottom") is not None else None,
            top_alpha=int(sh.get("top_alpha", 255)),
            bottom_alpha=int(sh.get("bottom_alpha", 40)),
            edge_softness=float(sh.get("edge_softness", 0.3)),
        )
        acc = np.maximum(acc, m.astype(np.float64) / 255.0)

    out = np.zeros((height, width, 4), dtype=np.uint8)
    out[..., 0] = r
    out[..., 1] = g
    out[..., 2] = b
    out[..., 3] = np.clip(np.rint(acc * a_max), 0, 255).astype(np.uint8)
    return out


def _render_particles_frames(ld: Dict[str, Any], width: int, height: int, n_frames: int) -> List[np.ndarray]:
    """Bounded (<=256) deterministic closed-loop integer particle stamps (dust, fireflies, spores)."""
    count = min(MAX_SCENE_PARTICLES, max(1, int(ld.get("count", 24))))
    seed = int(ld.get("seed", 42))
    r, g, b, a_base = parse_rgba(ld.get("color", [255, 248, 200, 200]), label=f"{ld['id']}.color")
    size_px = max(1, min(4, int(ld.get("size_px", 1))))
    drift_x = int(ld.get("drift_x", 0))
    drift_y = int(ld.get("drift_y", -height if n_frames > 1 else 0))
    twinkle = max(0, int(ld.get("twinkle_cycles", 1)))

    rng = np.random.default_rng(seed)
    x0 = rng.integers(0, max(1, width), size=count)
    y0 = rng.integers(0, max(1, height), size=count)
    phases = rng.uniform(0.0, 2.0 * math.pi, size=count)
    wobble_amp = rng.integers(0, 3, size=count)
    # Integer loop-exact displacements per particle (so t=1 wraps cleanly to t=0!)
    vx = np.where(drift_x != 0, drift_x, 0)
    vy = np.where(drift_y != 0, drift_y, 0)

    frames: List[np.ndarray] = []
    for fi in range(n_frames):
        u = float(fi) / float(max(1, n_frames))
        arr = np.zeros((height, width, 4), dtype=np.uint8)
        for pi in range(count):
            wx = int(round(float(wobble_amp[pi]) * math.sin(2.0 * math.pi * u + float(phases[pi]))))
            px = int((int(x0[pi]) + int(round(u * int(vx))) + wx) % width)
            py = int((int(y0[pi]) + int(round(u * int(vy)))) % height)
            if twinkle > 0 and n_frames > 1:
                tw = 0.45 + 0.55 * (0.5 + 0.5 * math.sin(2.0 * math.pi * twinkle * u + float(phases[pi])))
            else:
                tw = 1.0
            pa = int(max(1, min(255, round(a_base * tw))))
            for dy in range(size_px):
                for dx in range(size_px):
                    ty = (py + dy) % height
                    tx = (px + dx) % width
                    if pa > int(arr[ty, tx, 3]):
                        arr[ty, tx] = (r, g, b, pa)
        frames.append(arr)
    return frames


def _apply_wave_sway_rgba(
    arr: np.ndarray,
    *,
    frame_idx: int,
    n_frames: int,
    axis: str = "x",
    anchor_edge: str = "bottom",
    anchor_lock_lines: int = 2,
    amplitude_px: float = 2.0,
    wavelength_px: float = 24.0,
    cycles_per_loop: int = 1,
    phase_rad: float = 0.0,
) -> np.ndarray:
    """Harmonic scanline sway on an `(H, W, 4)` RGBA layer with exact loop closure."""
    h, w = arr.shape[:2]
    out = np.zeros_like(arr)
    u_t = float(frame_idx) / float(max(1, n_frames))
    lock_n = max(1, int(anchor_lock_lines))
    if axis == "x":
        for y in range(h):
            if anchor_edge == "bottom":
                u = max(0.0, float((h - lock_n) - y) / float(max(1, h - lock_n)))
            else:
                u = max(0.0, float(y - (lock_n - 1)) / float(max(1, h - lock_n)))
            sh = int(round(amplitude_px * u * math.sin(2.0 * math.pi * (y / max(1.0, wavelength_px) - cycles_per_loop * u_t) + phase_rad)))
            if sh == 0:
                out[y] = arr[y]
            elif sh > 0 and sh < w:
                out[y, sh:] = arr[y, : w - sh]
            elif sh < 0 and (-sh) < w:
                out[y, : w + sh] = arr[y, -sh:]
    else:
        for x in range(w):
            if anchor_edge == "right":
                u = max(0.0, float((w - lock_n) - x) / float(max(1, w - lock_n)))
            else:
                u = max(0.0, float(x - (lock_n - 1)) / float(max(1, w - lock_n)))
            sh = int(round(amplitude_px * u * math.sin(2.0 * math.pi * (x / max(1.0, wavelength_px) - cycles_per_loop * u_t) + phase_rad)))
            if sh == 0:
                out[:, x] = arr[:, x]
            elif sh > 0 and sh < h:
                out[sh:, x] = arr[: h - sh, x]
            elif sh < 0 and (-sh) < h:
                out[: h + sh, x] = arr[-sh:, x]
    return out


def render_scene_layers(
    spec: Dict[str, Any],
    *,
    base_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Render all layers in a validated `pixelsmith-scene/1` spec into `PackageLayerSpec`s."""
    width = int(spec["canvas"]["width"])
    height = int(spec["canvas"]["height"])
    n_frames = int(spec["frames"])
    asset_kind = str(spec["asset_kind"])
    bdir = Path(base_dir).resolve() if base_dir is not None else None

    pkg_layers: List[PackageLayerSpec] = []
    # Keep per-layer motion metadata for scene temporal QA (dither-shimmer / loop-seam)
    layer_meta: List[Dict[str, Any]] = []

    for ld in sorted(spec["layers"], key=lambda it: int(it["z"])):
        kind = ld["kind"]
        lid = ld["id"]
        ops: List[Dict[str, Any]] = list(ld.get("operators") or [])
        has_temporal_ops = bool(ops) and n_frames > 1
        dither_cfg = ld.get("dither")

        frames_idx: Optional[List[np.ndarray]] = None
        if kind == "solid":
            rgba_c = parse_rgba(ld.get("color", [0, 0, 0, 255]), label=f"{lid}.color")
            base = np.empty((height, width, 4), dtype=np.uint8)
            base[...] = rgba_c
            raw_frames = [base]
        elif kind == "gradient":
            raw_frames = [_render_gradient_frame(ld, width, height)]
        elif kind == "image":
            src = ld.get("source")
            if not isinstance(src, str) or not src.strip():
                raise SpecError(f"image layer {lid!r} requires 'source'", code="invalid-spec-field")
            p = resolve_contained_file(bdir, src, bdir, bdir, max_leading_up=0) if bdir is not None else Path(src)
            raw_frames = [_load_rgba_image(p, width, height, resize_mode=str(ld.get("resize_mode", "none")))]
        elif kind == "pgrid":
            src = ld.get("source")
            if not isinstance(src, str) or not src.strip():
                raise SpecError(f"pgrid layer {lid!r} requires 'source'", code="invalid-spec-field")
            p = resolve_contained_file(bdir, src, bdir, bdir, max_leading_up=0) if bdir is not None else Path(src)
            rgba_g, idx_g = _load_pgrid_rgba(p)
            raw_frames = [rgba_g]
            frames_idx = [idx_g]
        elif kind == "sprite":
            if isinstance(ld.get("sources"), list) and ld["sources"]:
                raw_frames = []
                for si, sp in enumerate(ld["sources"]):
                    p = resolve_contained_file(bdir, sp, bdir, bdir, max_leading_up=0) if bdir is not None else Path(sp)
                    if p.suffix.lower() == ".pgrid":
                        ra, _ = _load_pgrid_rgba(p)
                        raw_frames.append(ra)
                    else:
                        raw_frames.append(_load_rgba_image(p, width, height, resize_mode=str(ld.get("resize_mode", "none"))))
            elif isinstance(ld.get("source"), str) and ld["source"].strip():
                p = resolve_contained_file(bdir, ld["source"], bdir, bdir, max_leading_up=0) if bdir is not None else Path(ld["source"])
                if p.suffix.lower() == ".json":
                    from .anim import load_spec, resolve_frames

                    aspec = load_spec(p)
                    rframes = resolve_frames(aspec)
                    raw_frames = [np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8).copy() for rf in rframes]
                elif p.suffix.lower() == ".pgrid":
                    ra, _ = _load_pgrid_rgba(p)
                    raw_frames = [ra]
                else:
                    raw_frames = [_load_rgba_image(p, width, height, resize_mode=str(ld.get("resize_mode", "none")))]
            else:
                raise SpecError(f"sprite layer {lid!r} requires 'source' or 'sources'", code="invalid-spec-field")
        elif kind == "fog":
            raw_frames = [_render_fog_base(ld, width, height)]
        elif kind == "sunlight":
            raw_frames = [_render_sunlight_base(ld, width, height)]
        elif kind == "lighting":
            rgba_c = parse_rgba(ld.get("color", [35, 50, 75, 160]), label=f"{lid}.color")
            base = np.empty((height, width, 4), dtype=np.uint8)
            base[...] = rgba_c
            raw_frames = [base]
        elif kind == "particles":
            raw_frames = _render_particles_frames(ld, width, height, n_frames)
        elif kind == "post_processing":
            rgba_c = parse_rgba(ld.get("color", [18, 28, 42, 64]), label=f"{lid}.color")
            base = np.empty((height, width, 4), dtype=np.uint8)
            base[...] = rgba_c
            if ld.get("vignette"):
                yy, xx = np.mgrid[0:height, 0:width]
                cx, cy = (width - 1) * 0.5, (height - 1) * 0.5
                r_norm = np.hypot((xx - cx) / max(1.0, cx), (yy - cy) / max(1.0, cy))
                v_str = max(0.0, min(1.0, float(ld.get("vignette", 0.6))))
                v_alpha = np.clip((r_norm - (1.0 - v_str)) / max(1e-6, v_str), 0.0, 1.0)
                base[..., 3] = np.clip(np.rint(base[..., 3].astype(np.float64) * v_alpha), 0, 255).astype(np.uint8)
            raw_frames = [base]
        else:
            raise SpecError(f"unsupported scene layer kind {kind!r}", code="invalid-spec-field")

        # Determine whether this layer is static across frames or animated
        is_animated_layer = (
            asset_kind == "animated"
            and (
                len(raw_frames) > 1
                or has_temporal_ops
                or ld.get("static") is False
            )
        )
        if ld.get("static") is True and len(raw_frames) == 1 and not has_temporal_ops:
            is_animated_layer = False

        # Expand to full frame list when animated
        if is_animated_layer:
            frames_rgba = [raw_frames[fi % len(raw_frames)].copy() for fi in range(n_frames)]
            if frames_idx is not None:
                frames_idx = [frames_idx[fi % len(frames_idx)].copy() for fi in range(n_frames)]
        else:
            frames_rgba = [raw_frames[0].copy()]
            if frames_idx is not None:
                frames_idx = [frames_idx[0].copy()]

        # Optional static mask (applied on full-canvas size before/after ops depending on frame dims)
        mask_arr: Optional[np.ndarray] = None
        if ld.get("mask") is not None:
            mh, mw = frames_rgba[0].shape[:2]
            mask_arr = build_mask_from_spec(ld["mask"], mw, mh, base_dir=bdir)

        cel_opacities: Optional[List[int]] = None
        per_frame_uv_shift: List[Tuple[int, int]] = [(0, 0) for _ in range(len(frames_rgba))]

        # Execute layer temporal operators
        for op in ops:
            okind = op["kind"]
            if okind == "wrap_drift":
                dx_tot = int(op.get("dx_per_loop", op.get("dx", 0)))
                dy_tot = int(op.get("dy_per_loop", op.get("dy", 0)))
                for fi in range(len(frames_rgba)):
                    u = float(fi) / float(max(1, len(frames_rgba)))
                    sx = int(round(u * dx_tot))
                    sy = int(round(u * dy_tot))
                    if sx != 0:
                        frames_rgba[fi] = np.roll(frames_rgba[fi], sx, axis=1)
                    if sy != 0:
                        frames_rgba[fi] = np.roll(frames_rgba[fi], sy, axis=0)
                    ox_u, oy_u = per_frame_uv_shift[fi]
                    per_frame_uv_shift[fi] = (ox_u + sx, oy_u + sy)
            elif okind == "opacity_pulse":
                lo = int(max(0, min(255, int(op.get("min_opacity", 140)))))
                hi = int(max(0, min(255, int(op.get("max_opacity", 255)))))
                cyc = max(1, int(op.get("cycles_per_loop", 1)))
                ph = float(op.get("phase_rad", 0.0))
                cel_opacities = []
                for fi in range(n_frames):
                    u = float(fi) / float(max(1, n_frames))
                    w_val = 0.5 + 0.5 * math.cos(2.0 * math.pi * cyc * u + ph)
                    cel_opacities.append(int(round(lo + (hi - lo) * w_val)))
            elif okind == "wave_sway":
                for fi in range(len(frames_rgba)):
                    frames_rgba[fi] = _apply_wave_sway_rgba(
                        frames_rgba[fi],
                        frame_idx=fi,
                        n_frames=len(frames_rgba),
                        axis=str(op.get("axis", "x")),
                        anchor_edge=str(op.get("anchor_edge", "bottom")),
                        anchor_lock_lines=int(op.get("anchor_lock_lines", 2)),
                        amplitude_px=float(op.get("amplitude_px", 2.0)),
                        wavelength_px=float(op.get("wavelength_px", 24.0)),
                        cycles_per_loop=max(1, int(op.get("cycles_per_loop", 1))),
                        phase_rad=float(op.get("phase_rad", 0.0)),
                    )
            elif okind == "offset_frames":
                offs = op.get("offsets") or []
                for fi in range(len(frames_rgba)):
                    dx, dy = (int(offs[fi][0]), int(offs[fi][1])) if fi < len(offs) else (0, 0)
                    if dx != 0 or dy != 0:
                        fh, fw = frames_rgba[fi].shape[:2]
                        shifted = np.zeros_like(frames_rgba[fi])
                        sx0, sy0 = max(0, -dx), max(0, -dy)
                        dx0, dy0 = max(0, dx), max(0, dy)
                        cw, ch = min(fw - sx0, fw - dx0), min(fh - sy0, fh - dy0)
                        if cw > 0 and ch > 0:
                            shifted[dy0 : dy0 + ch, dx0 : dx0 + cw] = frames_rgba[fi][sy0 : sy0 + ch, sx0 : sx0 + cw]
                        frames_rgba[fi] = shifted
                        ox_u, oy_u = per_frame_uv_shift[fi]
                        per_frame_uv_shift[fi] = (ox_u + dx, oy_u + dy)
            elif okind in ("dither_pulse", "palette_cycle", "ramp_shift"):
                # Handled by dither/palette post-pass (extended in R3)
                try:
                    from .dither import apply_scene_ambient_operator
                except ImportError as exc:  # pragma: no cover
                    raise SpecError(f"operator {okind!r} requires pixelsmith.dither", code="invalid-spec-field") from exc
                frames_rgba = apply_scene_ambient_operator(
                    frames_rgba,
                    op,
                    uv_shifts=per_frame_uv_shift,
                )

        # Apply optional declarative Bayer ordered dithering (anchored to per-frame UV shifts!)
        if dither_cfg is not None:
            try:
                from .dither import apply_ordered_dither_rgba
            except ImportError as exc:  # pragma: no cover
                raise SpecError("layer.dither requires pixelsmith.dither", code="invalid-spec-field") from exc
            matrix_size = int(dither_cfg.get("matrix", 4))
            levels = int(dither_cfg.get("levels", 4))
            strength = float(dither_cfg.get("strength", 1.0))
            dither_alpha = bool(dither_cfg.get("dither_alpha", False))
            anchor_uv = bool(dither_cfg.get("anchor_uv", True))
            pal_d = _resolve_scene_palette(dither_cfg.get("palette"))
            frames_rgba = [
                apply_ordered_dither_rgba(
                    fa,
                    matrix_size=matrix_size,
                    levels=levels,
                    strength=strength,
                    palette=pal_d,
                    dither_alpha=dither_alpha,
                    uv_offset=per_frame_uv_shift[fi] if anchor_uv else (0, 0),
                )
                for fi, fa in enumerate(frames_rgba)
            ]

        if mask_arr is not None:
            frames_rgba = [apply_mask_to_rgba(fa, mask_arr) for fa in frames_rgba]

        pkg_layers.append(
            PackageLayerSpec(
                id=lid,
                frames_rgba=frames_rgba,
                name=str(ld.get("name") or lid),
                z=int(ld["z"]),
                visible=bool(ld["visible"]),
                opacity=int(ld["opacity"]),
                blend_mode=str(ld["blend_mode"]),
                static=not is_animated_layer,
                offset=(int(ld["offset"][0]), int(ld["offset"][1])),
                separability=str(ld["separability"]),
                frames_indexed=frames_idx if not has_temporal_ops else None,
                cel_opacities=cel_opacities,
            )
        )
        layer_meta.append(
            {
                "id": lid,
                "kind": kind,
                "static": not is_animated_layer,
                "uv_shifts": per_frame_uv_shift,
                "dither": dither_cfg,
                "operators": [op["kind"] for op in ops],
            }
        )

    return {
        "spec": spec,
        "layers": pkg_layers,
        "layer_meta": layer_meta,
    }


def composite_scene_frames(
    spec: Dict[str, Any],
    rendered: Dict[str, Any],
) -> Tuple[List[np.ndarray], Dict[str, List[np.ndarray]]]:
    """Composite rendered scene layers into full-canvas RGBA frames via shared `compositor.py`."""
    from .compositor import CompositeLayerInput, composite_rgba_stack
    from .output_package import _expand_to_canvas_rgba

    w = int(spec["canvas"]["width"])
    h = int(spec["canvas"]["height"])
    n_frames = int(spec["frames"])
    lframes: Dict[str, List[np.ndarray]] = {}
    for ld in rendered["layers"]:
        if ld.static:
            full0 = _expand_to_canvas_rgba(ld.frames_rgba[0], w, h, ld.offset)
            lframes[ld.id] = [full0] * n_frames
        else:
            lframes[ld.id] = [
                _expand_to_canvas_rgba(ld.frames_rgba[fi], w, h, ld.offset)
                for fi in range(n_frames)
            ]
    comp_frames: List[np.ndarray] = []
    for fi in range(n_frames):
        stack = [
            CompositeLayerInput(
                id=ld.id,
                rgba=lframes[ld.id][fi],
                z=ld.z,
                visible=ld.visible,
                opacity=ld.opacity,
                cel_opacity=(ld.cel_opacities[fi] if ld.cel_opacities and fi < len(ld.cel_opacities) else 255),
                blend_mode=ld.blend_mode,
            )
            for ld in rendered["layers"]
        ]
        comp_frames.append(composite_rgba_stack(w, h, stack))
    return comp_frames, lframes


def build_scene_package(
    spec_or_path: Dict[str, Any] | str | Path,
    out_dir: str | Path,
    *,
    base_dir: Optional[str | Path] = None,
    emit_sheet: bool = False,
    emit_apng: bool = False,
    preview_scale: int = 1,
    verify: bool = True,
    aseprite_cli: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Build and export a `pixelsmith-scene/1` spec as a verified three-form package (`OD-F`)."""
    if isinstance(spec_or_path, (str, Path)):
        spec, bdir = load_scene_spec(spec_or_path)
    else:
        bdir = Path(base_dir).resolve() if base_dir is not None else None
        spec = validate_scene_spec(spec_or_path, base_dir=bdir)

    rendered = render_scene_layers(spec, base_dir=bdir)
    pkg = export_three_form_package(
        name=str(spec["name"]),
        out_dir=out_dir,
        width=int(spec["canvas"]["width"]),
        height=int(spec["canvas"]["height"]),
        layers=rendered["layers"],
        asset_kind=str(spec["asset_kind"]),
        color_mode=str(spec["color_mode"]),
        palette=spec.get("_resolved_palette"),
        frame_durations_ms=spec["frame_durations_ms"],
        pivot_norm=(float(spec["pivot_norm"][0]), float(spec["pivot_norm"][1])),
        pivot_origin=str(spec["pivot_origin"]),
        loop=bool(spec["loop"]),
        direction=str(spec["direction"]),
        emit_sheet=emit_sheet,
        emit_apng=emit_apng,
        preview_scale=preview_scale,
    )
    verification = (
        verify_output_package(out_dir, aseprite_exe=aseprite_cli)
        if verify
        else None
    )
    return {
        "package": pkg,
        "verification": verification,
        "layer_meta": rendered["layer_meta"],
    }
