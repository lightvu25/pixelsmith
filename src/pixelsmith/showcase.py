"""Built-in multi-clip showcase reel builder (`pixelsmith showcase`) and Frame-0 viewport verifier."""
from __future__ import annotations

import io
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageSequence

from .anatomy import (
    SpecError,
    _longest_workspace_prefix,
    establish_trusted_workspace_root,
    is_int_strict,
    is_symlink_or_junction,
    verify_entry_contained,
)
from .anim import load_spec, resolve_frames, resolve_frames_with_trace
from .export_layers import png_bytes
from .normal_map import resolve_frame_normal_masks, synthesize_normal_map_2d, verify_normal_map_parity
from .palette import parse_hex
from .safety import _WINDOWS_RESERVED_NAMES

_CLIP_PRIORITY = {
    "idle": 0,
    "walk": 1,
    "run": 2,
    "attack": 3,
    "slash": 3,
    "attack_hero": 3,
    "attack_enemy": 3,
    "jump": 4,
    "hurt": 5,
    "hit_reaction": 5,
    "death": 6,
    "die": 6,
}

_STEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

# Compact deterministic 3x5 pixel bitmap font (uppercase + digits + basic symbols)
_FONT_3X5: Dict[str, Tuple[str, ...]] = {
    "A": ("010", "101", "111", "101", "101"),
    "B": ("110", "101", "110", "101", "110"),
    "C": ("011", "100", "100", "100", "011"),
    "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"),
    "F": ("111", "100", "110", "100", "100"),
    "G": ("011", "100", "101", "101", "011"),
    "H": ("101", "101", "111", "101", "101"),
    "I": ("111", "010", "010", "010", "111"),
    "J": ("001", "001", "001", "101", "010"),
    "K": ("101", "101", "110", "101", "101"),
    "L": ("100", "100", "100", "100", "111"),
    "M": ("101", "111", "111", "101", "101"),
    "N": ("110", "101", "101", "101", "101"),
    "O": ("010", "101", "101", "101", "010"),
    "P": ("110", "101", "110", "100", "100"),
    "Q": ("010", "101", "101", "011", "001"),
    "R": ("110", "101", "110", "101", "101"),
    "S": ("011", "100", "010", "001", "110"),
    "T": ("111", "010", "010", "010", "010"),
    "U": ("101", "101", "101", "101", "111"),
    "V": ("101", "101", "101", "101", "010"),
    "W": ("101", "101", "111", "111", "101"),
    "X": ("101", "101", "010", "101", "101"),
    "Y": ("101", "101", "010", "010", "010"),
    "Z": ("111", "001", "010", "100", "111"),
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("110", "001", "010", "100", "111"),
    "3": ("110", "001", "010", "001", "110"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "110", "001", "110"),
    "6": ("011", "100", "111", "101", "111"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "110"),
    ":": ("000", "010", "000", "010", "000"),
    "-": ("000", "000", "111", "000", "000"),
    "+": ("000", "010", "111", "010", "000"),
    "/": ("001", "001", "010", "100", "100"),
    ".": ("000", "000", "000", "000", "010"),
    "_": ("000", "000", "000", "000", "111"),
    "(": ("010", "100", "100", "100", "010"),
    ")": ("010", "001", "001", "001", "010"),
    " ": ("000", "000", "000", "000", "000"),
}


def _draw_text(arr: np.ndarray, x: int, y: int, text: str, rgb: Tuple[int, int, int], scale: int = 1) -> None:
    h, w = arr.shape[:2]
    cx = int(x)
    s = max(1, int(scale))
    for ch in text.upper():
        glyph = _FONT_3X5.get(ch, _FONT_3X5[" "])
        for ry, row in enumerate(glyph):
            for rx, bit in enumerate(row):
                if bit == "1":
                    y0 = y + ry * s
                    x0 = cx + rx * s
                    if 0 <= y0 < h and 0 <= x0 < w:
                        arr[y0 : min(h, y0 + s), x0 : min(w, x0 + s)] = rgb
        cx += 4 * s


def _assert_no_symlink_below_root(p: Path, w_root: Path) -> None:
    """Verify `p` lies inside `w_root` with zero symlinks/junctions at or below `w_root` (safe on macOS `/var -> /private/var`)."""
    p_abs = Path(os.path.abspath(p))
    if is_symlink_or_junction(p_abs):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction {p}", code="path-escapes-trusted-root")
    anchor = p_abs if p_abs.is_dir() else p_abs.parent
    p0 = _longest_workspace_prefix(anchor, w_root, SpecError)
    walk = p0
    for seg in p_abs.relative_to(p0).parts:
        walk = walk / seg
        if is_symlink_or_junction(walk):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {walk}", code="path-escapes-trusted-root")
        if walk.exists() and not walk.resolve(strict=True).is_relative_to(w_root):
            raise SpecError(
                f"path-escapes-trusted-root: {walk} escapes trusted root {w_root}",
                code="path-escapes-trusted-root",
            )


def _clip_sort_key(spec_path: Path) -> Tuple[int, str]:
    parent_l = spec_path.parent.name.lower()
    for key, prio in _CLIP_PRIORITY.items():
        if parent_l == key or parent_l.endswith(f"_{key}"):
            return (prio, parent_l)
    return (99, spec_path.as_posix().lower())


def _discover_spec_paths(targets: Sequence[str | Path], w_root: Path) -> List[Path]:
    found: List[Path] = []
    seen: set[Path] = set()
    for raw in targets:
        tp = Path(raw)
        if is_symlink_or_junction(tp):
            raise SpecError(f"path-escapes-trusted-root: symlink/junction {tp}", code="path-escapes-trusted-root")
        if not tp.exists():
            raise SpecError(f"missing-referenced-file: showcase target not found: {tp}", code="missing-referenced-file")
        _assert_no_symlink_below_root(tp, w_root)
        if tp.is_file():
            res_f, _ = verify_entry_contained(tp, w_root, err_cls=SpecError)
            if res_f not in seen:
                seen.add(res_f)
                found.append(res_f)
        elif tp.is_dir():
            res_d = tp.resolve(strict=True)
            if not res_d.is_relative_to(w_root):
                raise SpecError(f"path-escapes-trusted-root: {tp} escapes {w_root}", code="path-escapes-trusted-root")
            direct = res_d / "spec.json"
            if direct.is_file():
                _assert_no_symlink_below_root(direct, w_root)
                res_f, _ = verify_entry_contained(direct, w_root, err_cls=SpecError)
                if res_f not in seen:
                    seen.add(res_f)
                    found.append(res_f)
            else:
                # Discover clip subdirectories containing spec.json
                cands: List[Path] = []
                for child in sorted(res_d.iterdir()):
                    if child.is_dir() and not is_symlink_or_junction(child):
                        c_sp = child / "spec.json"
                        if c_sp.is_file() and not is_symlink_or_junction(c_sp):
                            cands.append(c_sp)
                        elif child.name == "anims":
                            for sub_c in sorted(child.iterdir()):
                                if sub_c.is_dir() and not is_symlink_or_junction(sub_c):
                                    sc_sp = sub_c / "spec.json"
                                    if sc_sp.is_file() and not is_symlink_or_junction(sc_sp):
                                        cands.append(sc_sp)
                for c_sp in sorted(cands, key=_clip_sort_key):
                    res_f, _ = verify_entry_contained(c_sp, w_root, err_cls=SpecError)
                    if res_f not in seen:
                        seen.add(res_f)
                        found.append(res_f)
        else:
            raise SpecError(f"invalid-relative-path: unsupported target {tp}", code="invalid-relative-path")
    if not found:
        raise SpecError("missing-referenced-file: no spec.json animation clips found in targets", code="missing-referenced-file")
    return found


def _frame_normal_rgba(spec: Any, rf: Any, idx: int) -> np.ndarray:
    """Load built frame normal PNG if valid & matching, else synthesize part-isolated 2D normal map."""
    out_d = spec.dir / "out"
    frames_d = out_d / "frames"
    cand = frames_d / f"{spec.name}_{idx:02d}_normal.png"
    d_rgba = np.array(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
    if (
        not is_symlink_or_junction(out_d)
        and not is_symlink_or_junction(frames_d)
        and cand.is_file()
        and not is_symlink_or_junction(cand)
    ):
        try:
            with Image.open(cand) as nim:
                n_rgba = np.array(nim.convert("RGBA"), dtype=np.uint8)
            if not verify_normal_map_parity(d_rgba, n_rgba, label=f"{spec.name}_{idx:02d}"):
                return n_rgba
        except Exception:
            pass
    part_g, vfx_m = resolve_frame_normal_masks(spec, rf)
    return synthesize_normal_map_2d(
        rf.grid,
        part_grid=part_g,
        vfx_mask=vfx_m,
        y_convention=getattr(spec, "normal_y_convention", "opengl"),
    )


def _alpha_composite_rgb(dst_rgb: np.ndarray, src_rgba: np.ndarray, x0: int, y0: int) -> None:
    sh, sw = src_rgba.shape[:2]
    dh, dw = dst_rgb.shape[:2]
    rx0, ry0 = max(0, x0), max(0, y0)
    rx1, ry1 = min(dw, x0 + sw), min(dh, y0 + sh)
    if rx1 <= rx0 or ry1 <= ry0:
        return
    sx0, sy0 = rx0 - x0, ry0 - y0
    sub_src = src_rgba[sy0 : sy0 + (ry1 - ry0), sx0 : sx0 + (rx1 - rx0)]
    alpha = sub_src[..., 3:4].astype(np.float32) / 255.0
    sub_dst = dst_rgb[ry0:ry1, rx0:rx1].astype(np.float32)
    blended = sub_src[..., :3].astype(np.float32) * alpha + sub_dst * (1.0 - alpha)
    dst_rgb[ry0:ry1, rx0:rx1] = np.clip(np.round(blended), 0, 255).astype(np.uint8)


def _scale_rgba_nearest(rgba: np.ndarray, scale: int) -> np.ndarray:
    if scale <= 1:
        return rgba
    return np.repeat(np.repeat(rgba, scale, axis=0), scale, axis=1)


def _encode_gif_bytes(frames_rgb: Sequence[np.ndarray], durations_ms: Sequence[int]) -> bytes:
    """Deterministically encode RGB frames into a looping animated GIF."""
    pil_frames = [
        Image.fromarray(f, mode="RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        for f in frames_rgb
    ]
    buf = io.BytesIO()
    pil_frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=pil_frames[1:],
        duration=[max(20, int(d)) for d in durations_ms],
        loop=0,
        disposal=2,
    )
    return buf.getvalue()


def build_showcase(
    targets: Sequence[str | Path],
    out_dir: str | Path,
    *,
    name: str = "showcase",
    title: Optional[str] = None,
    scale: int = 3,
    bg_hex: str = "#14141E",
    normal_side_by_side: bool = False,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Assemble one or more animation clips into a hero-Frame-0 showcase GIF + contact sheet."""
    if not targets:
        raise SpecError("invalid-spec-field: showcase requires at least one target", code="invalid-spec-field")
    stem = str(name).strip()
    if (
        not stem
        or not _STEM_RE.match(stem)
        or "/" in stem
        or "\\" in stem
        or ".." in stem
        or stem.split(".")[0].upper() in _WINDOWS_RESERVED_NAMES
    ):
        raise SpecError(f"invalid-relative-path: invalid showcase --name {name!r}", code="invalid-relative-path")
    if not is_int_strict(scale) or int(scale) < 1 or int(scale) > 16:
        raise SpecError(f"invalid-spec-field: scale must be integer in [1, 16], got {scale!r}", code="invalid-spec-field")
    sc = int(scale)
    try:
        bg_rgb = parse_hex(bg_hex)
    except ValueError as exc:
        raise SpecError(f"invalid-spec-field: invalid --bg color {bg_hex!r}: {exc}", code="invalid-spec-field") from exc

    first_t = Path(targets[0])
    if is_symlink_or_junction(first_t):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction {first_t}", code="path-escapes-trusted-root")
    w_root = establish_trusted_workspace_root(
        first_t,
        workspace_root=workspace_root,
        err_cls=SpecError,
    )

    out_p = Path(out_dir)
    _assert_no_symlink_below_root(out_p, w_root)
    out_abs = Path(os.path.abspath(out_p))
    if not out_abs.resolve(strict=False).is_relative_to(w_root):
        raise SpecError(
            f"path-escapes-trusted-root: output dir {out_p} escapes trusted root {w_root}",
            code="path-escapes-trusted-root",
        )

    spec_paths = _discover_spec_paths(targets, w_root)

    from .ground import evaluate_suite_ground_parity, is_fixed_floor_enforced, resolve_ground_y

    loaded_clips: List[Tuple[Any, List[Any], List[np.ndarray], Optional[List[np.ndarray]]]] = []
    ground_y_by_clip: Dict[str, Optional[int]] = {}
    clip_ground_map: Dict[str, Tuple[bool, Optional[int]]] = {}
    max_w, max_h = 0, 0
    for sp in spec_paths:
        spec = load_spec(str(sp), workspace_root=str(w_root))
        rfs = resolve_frames_with_trace(spec)[0] if normal_side_by_side else resolve_frames(spec)
        gy = resolve_ground_y(spec, rfs)
        clip_key = spec.name if spec.name not in ground_y_by_clip else f"{spec.name}_{len(ground_y_by_clip)}"
        ground_y_by_clip[clip_key] = gy
        clip_ground_map[clip_key] = (is_fixed_floor_enforced(spec), gy)
        diff_list = [np.array(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8) for rf in rfs]
        norm_list = (
            [_frame_normal_rgba(spec, rf, i) for i, rf in enumerate(rfs)]
            if normal_side_by_side
            else None
        )
        max_w = max(max_w, rfs[0].grid.width)
        max_h = max(max_h, rfs[0].grid.height)
        loaded_clips.append((spec, rfs, diff_list, norm_list))
    suite_ground_ok = len(evaluate_suite_ground_parity(clip_ground_map)) == 0

    # Compact HUD layout so sprite occupies central HUD-free band (y=18%..82%) on Frame 0 even for 16x16 sprites!
    pad_x = 12
    pad_y = 8
    header_h = 20
    footer_h = 14
    panel_w = max_w * sc
    panel_h = max(max_h * sc, 72)
    divider_w = 6 if normal_side_by_side else 0
    vp_w = (panel_w * 2 + divider_w) if normal_side_by_side else panel_w
    canvas_w = vp_w + 2 * pad_x
    canvas_h = header_h + pad_y + panel_h + pad_y + footer_h

    hud_bg = (max(0, bg_rgb[0] - 4), max(0, bg_rgb[1] - 4), max(0, bg_rgb[2] - 4))
    hud_line = (min(255, bg_rgb[0] + 36), min(255, bg_rgb[1] + 40), min(255, bg_rgb[2] + 54))
    txt_main = (232, 238, 248)
    txt_accent = (104, 214, 240)
    txt_muted = (156, 168, 192)

    title_str = (title or loaded_clips[0][0].name.replace("_", " ")).upper()[:28]
    n_clips = len(loaded_clips)

    gif_frames: List[np.ndarray] = []
    gif_durs: List[int] = []
    hero_strip_tiles: List[np.ndarray] = []
    clip_summaries: List[Dict[str, Any]] = []

    for c_idx, (spec, rfs, diff_list, norm_list) in enumerate(loaded_clips):
        clip_label = spec.name.replace("_", " ").upper()[:22]
        clip_summaries.append({
            "name": spec.name,
            "spec": str(spec.path),
            "frames": len(rfs),
            "size": [rfs[0].grid.width, rfs[0].grid.height],
        })
        n_f = len(rfs)
        for f_idx, rf in enumerate(rfs):
            frame = np.empty((canvas_h, canvas_w, 3), dtype=np.uint8)
            frame[:, :] = bg_rgb
            # Top & bottom compact HUD bars
            frame[0:header_h, :] = hud_bg
            frame[header_h - 1, :] = hud_line
            frame[canvas_h - footer_h :, :] = hud_bg
            frame[canvas_h - footer_h, :] = hud_line

            _draw_text(frame, 6, 4, f"{title_str}", txt_main, scale=1)
            badge = f"{c_idx + 1:02d}/{n_clips:02d} {clip_label}"
            _draw_text(frame, 6, 12, badge, txt_accent, scale=1)

            f_tag = f"F{f_idx:02d}/{n_f:02d}"
            _draw_text(frame, max(6, canvas_w - len(f_tag) * 4 - 6), 4, f_tag, txt_muted, scale=1)

            # Blit hero sprite directly on Frame 0 and every frame (NO blank title card!)
            d_scaled = _scale_rgba_nearest(diff_list[f_idx], sc)
            dy_off = header_h + pad_y + (panel_h - d_scaled.shape[0]) // 2
            dx_off = pad_x + (panel_w - d_scaled.shape[1]) // 2
            _alpha_composite_rgb(frame, d_scaled, dx_off, dy_off)

            if normal_side_by_side and norm_list is not None:
                div_x = pad_x + panel_w + divider_w // 2
                frame[header_h + 2 : canvas_h - footer_h - 2, div_x : div_x + 1] = hud_line
                n_scaled = _scale_rgba_nearest(norm_list[f_idx], sc)
                nx_off = pad_x + panel_w + divider_w + (panel_w - n_scaled.shape[1]) // 2
                ny_off = header_h + pad_y + (panel_h - n_scaled.shape[0]) // 2
                _alpha_composite_rgb(frame, n_scaled, nx_off, ny_off)

            # Footer progress bar + metadata
            prog_w = max(2, int(round((canvas_w - 12) * ((f_idx + 1) / float(max(1, n_f))))))
            frame[canvas_h - footer_h + 2 : canvas_h - footer_h + 4, 6 : 6 + prog_w] = txt_accent
            foot_txt = f"{max_w}X{max_h} {sc}X" + (" DIFFUSE+NORMAL" if normal_side_by_side else " PIXELSMITH")
            _draw_text(frame, 6, canvas_h - footer_h + 6, foot_txt, txt_muted, scale=1)

            gif_frames.append(frame)
            gif_durs.append(int(rf.spec.duration_ms))
            if f_idx == 0:
                hero_strip_tiles.append(frame.copy())

    gif_raw = _encode_gif_bytes(gif_frames, gif_durs)

    # Build compact contact sheet showing Frame 0 hero pose of each clip side by side (up to 3 columns)
    cols_c = min(3, max(1, len(hero_strip_tiles)))
    rows_c = (len(hero_strip_tiles) + cols_c - 1) // cols_c
    contact_arr = np.empty((rows_c * canvas_h, cols_c * canvas_w, 3), dtype=np.uint8)
    contact_arr[:, :] = bg_rgb
    for i, tile in enumerate(hero_strip_tiles):
        rr, cc = i // cols_c, i % cols_c
        contact_arr[rr * canvas_h : (rr + 1) * canvas_h, cc * canvas_w : (cc + 1) * canvas_w] = tile
    contact_raw = png_bytes(Image.fromarray(contact_arr, mode="RGB"))

    _write_atomic_contained(out_abs, f"{stem}.gif", gif_raw, w_root)
    _write_atomic_contained(out_abs, f"{stem}_contact.png", contact_raw, w_root)

    return {
        "name": stem,
        "clips": clip_summaries,
        "total_frames": len(gif_frames),
        "size": [canvas_w, canvas_h],
        "scale": sc,
        "bg_rgb": [int(bg_rgb[0]), int(bg_rgb[1]), int(bg_rgb[2])],
        "normal_side_by_side": bool(normal_side_by_side),
        "ground_y_by_clip": ground_y_by_clip,
        "suite_ground_ok": suite_ground_ok,
        "gif": str(out_p / f"{stem}.gif"),
        "contact": str(out_p / f"{stem}_contact.png"),
    }


def _write_atomic_contained(out_dir: Path, filename: str, data: bytes, w_root: Path) -> Path:
    """Atomically write a single file inside `out_dir` without disturbing sibling files, rejecting symlinks."""
    _assert_no_symlink_below_root(out_dir, w_root)
    out_dir.mkdir(parents=True, exist_ok=True)
    res_dir = out_dir.resolve(strict=True)
    if is_symlink_or_junction(out_dir) or not res_dir.is_relative_to(w_root):
        raise SpecError(
            f"path-escapes-trusted-root: output dir {out_dir} escapes trusted root {w_root}",
            code="path-escapes-trusted-root",
        )
    dst = res_dir / filename
    if is_symlink_or_junction(dst):
        raise SpecError(
            f"path-escapes-trusted-root: symlink/junction target {dst}",
            code="path-escapes-trusted-root",
        )
    fd, tmp_name = tempfile.mkstemp(dir=str(res_dir), prefix=f".{filename}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if is_symlink_or_junction(dst):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction target {dst}",
                code="path-escapes-trusted-root",
            )
        os.replace(tmp_path, dst)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return dst


def _dominant_perimeter_rgb(band_rgb: np.ndarray) -> Tuple[int, int, int]:
    """Derive dominant RGB from the 1px perimeter of the HUD-free sprite band."""
    top = band_rgb[0, :, :]
    bot = band_rgb[-1, :, :]
    left = band_rgb[:, 0, :]
    right = band_rgb[:, -1, :]
    perim = np.concatenate([top, bot, left, right], axis=0).astype(np.int32)
    packed = (perim[:, 0] << 16) | (perim[:, 1] << 8) | perim[:, 2]
    vals, counts = np.unique(packed, return_counts=True)
    best = int(vals[int(np.argmax(counts))])
    return ((best >> 16) & 0xFF, (best >> 8) & 0xFF, best & 0xFF)


def _band_fg_metrics(frame_rgb: np.ndarray, bg_arr: np.ndarray) -> Tuple[float, float, float, int]:
    h, w = frame_rgb.shape[:2]
    y0, y1 = int(round(0.18 * h)), int(round(0.82 * h))
    x0, x1 = int(round(0.05 * w)), int(round(0.95 * w))
    if y1 <= y0 + 2 or x1 <= x0 + 2:
        band = frame_rgb
    else:
        band = frame_rgb[y0:y1, x0:x1]
    area = max(1, band.shape[0] * band.shape[1])
    diff = np.abs(band.astype(np.int16) - bg_arr).max(axis=-1)
    fg = diff > 12
    fg_px = int(fg.sum())
    if band.shape[0] >= 3 and band.shape[1] >= 3:
        int_fg = (
            fg[1:-1, 1:-1]
            & fg[:-2, 1:-1]
            & fg[2:, 1:-1]
            & fg[1:-1, :-2]
            & fg[1:-1, 2:]
        )
        int_px = int(int_fg.sum())
    else:
        int_px = fg_px
    vp_fg_ratio = fg_px / float(area)
    int_fg_ratio = int_px / float(area)
    solid_ratio = int_px / float(max(1, fg_px))
    return vp_fg_ratio, int_fg_ratio, solid_ratio, int_px


def verify_showcase_gif(
    gif_path: str | Path,
    *,
    bg_rgb: Optional[Tuple[int, int, int]] = None,
) -> Dict[str, Any]:
    """Verify Frame 0 of a showcase GIF renders a real hero sprite in the HUD-free band (not a blank/title card)."""
    p = Path(gif_path)
    if is_symlink_or_junction(p):
        return {
            "passed": False,
            "code": "path-escapes-trusted-root",
            "metrics": {},
            "message": f"showcase GIF is a symlink/junction: {p}",
        }
    if not p.is_file():
        return {
            "passed": False,
            "code": "missing-showcase-gif",
            "metrics": {},
            "message": f"showcase GIF not found: {p}",
        }

    frames_rgb: List[np.ndarray] = []
    try:
        with Image.open(p) as im:
            for fr in ImageSequence.Iterator(im):
                frames_rgb.append(np.array(fr.convert("RGB"), dtype=np.uint8))
    except (OSError, ValueError, SyntaxError, EOFError) as exc:
        return {
            "passed": False,
            "code": "corrupt-showcase-gif",
            "metrics": {},
            "message": f"{p.name}: unreadable or corrupt GIF ({exc}).",
        }

    if not frames_rgb:
        return {
            "passed": False,
            "code": "showcase-frame0-blank",
            "metrics": {"frames": 0},
            "message": f"{p.name}: GIF has 0 frames.",
        }

    f0 = frames_rgb[0]
    h, w = f0.shape[:2]
    y0, y1 = int(round(0.18 * h)), int(round(0.82 * h))
    x0, x1 = int(round(0.05 * w)), int(round(0.95 * w))
    band0 = f0[y0:y1, x0:x1] if (y1 > y0 + 2 and x1 > x0 + 2) else f0
    eff_bg = tuple(int(c) for c in bg_rgb) if bg_rgb is not None else _dominant_perimeter_rgb(band0)
    bg_arr = np.array(eff_bg, dtype=np.int16).reshape(1, 1, 3)

    vp_fg_ratio, int_fg_ratio, solid_ratio, f0_int_px = _band_fg_metrics(f0, bg_arr)

    median_body_int_fg = float(f0_int_px)
    if len(frames_rgb) >= 2:
        body_ints = [_band_fg_metrics(fr, bg_arr)[3] for fr in frames_rgb[1:]]
        median_body_int_fg = float(np.median(body_ints))

    metrics = {
        "frames": len(frames_rgb),
        "size": [w, h],
        "bg_rgb": list(eff_bg),
        "vp_fg_ratio": round(vp_fg_ratio, 4),
        "interior_fg_ratio": round(int_fg_ratio, 4),
        "solid_ratio": round(solid_ratio, 4),
        "f0_interior_fg_px": f0_int_px,
        "median_body_interior_fg_px": round(median_body_int_fg, 2),
    }

    fail_a = vp_fg_ratio < 0.015
    fail_b = (int_fg_ratio < 0.015) and (solid_ratio < 0.45)
    fail_c = (
        len(frames_rgb) >= 2
        and median_body_int_fg > 0.0
        and (f0_int_px < 0.20 * median_body_int_fg)
        and (solid_ratio < 0.45)
    )
    if fail_a or fail_b or fail_c:
        return {
            "passed": False,
            "code": "showcase-frame0-blank",
            "metrics": metrics,
            "message": (
                f"{p.name}: Frame 0 fails hero viewport check "
                f"(vp_fg={vp_fg_ratio:.3f}, int_fg={int_fg_ratio:.3f}, solid={solid_ratio:.2f})."
            ),
        }

    return {
        "passed": True,
        "code": None,
        "metrics": metrics,
        "message": (
            f"{p.name}: Frame 0 verified "
            f"(vp_fg={vp_fg_ratio:.3f}, int_fg={int_fg_ratio:.3f}, solid={solid_ratio:.2f})."
        ),
    }
