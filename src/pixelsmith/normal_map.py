"""Deterministic pixel-art tangent-space normal map engine (OpenGL +Y / DirectX -Y).

Provides:
- `encode_normal_rgba`: zero-AA, alpha-locked unit-vector RGBA encoding.
- `synthesize_normal_map_2d`: part-isolated cylindrical macro dome + intra-part luminance relief
  (with flat viewer-facing normals on `ephemeral_vfx` pixels).
- `pack_normal_sheet`: 1:1 sprite-sheet packing matching `anim.write_sheet` geometry.
- `verify_normal_map_parity`: fail-closed dimension, alpha, Z-hemisphere, and transparent-pad checks.
"""
from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .anatomy import SpecError, establish_trusted_workspace_root, is_symlink_or_junction, verify_entry_contained
from .grid import Grid, load_grid

NORMAL_Y_CONVENTIONS: Tuple[str, ...] = ("opengl", "directx")
FLAT_NORMAL_RGBA: Tuple[int, int, int, int] = (128, 128, 255, 255)
TRANSPARENT_NORMAL_RGBA: Tuple[int, int, int, int] = (128, 128, 255, 0)


def normalize_y_convention(y_convention: str) -> str:
    conv = str(y_convention).strip().lower()
    if conv not in NORMAL_Y_CONVENTIONS:
        raise ValueError(
            f"invalid y_convention {y_convention!r}; expected one of {', '.join(NORMAL_Y_CONVENTIONS)}"
        )
    return conv


def convention_label(y_convention: str) -> str:
    conv = normalize_y_convention(y_convention)
    return "opengl_yup" if conv == "opengl" else "directx_ydown"


def encode_normal_rgba(
    normals_xyz: np.ndarray,
    alpha_mask: np.ndarray,
    *,
    y_convention: str = "opengl",
) -> np.ndarray:
    """Encode `(H, W, 3)` tangent-space unit normals into zero-AA alpha-locked `(H, W, 4)` uint8 RGBA."""
    conv = normalize_y_convention(y_convention)
    n_arr = np.asarray(normals_xyz, dtype=np.float32)
    a_mask = np.asarray(alpha_mask, dtype=bool)
    if n_arr.ndim != 3 or n_arr.shape[2] != 3:
        raise ValueError(f"normals_xyz must have shape (H, W, 3), got {n_arr.shape}")
    if a_mask.ndim != 2 or a_mask.shape != n_arr.shape[:2]:
        raise ValueError(f"alpha_mask shape {a_mask.shape} != normals shape {n_arr.shape[:2]}")

    h, w = a_mask.shape
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., 0] = TRANSPARENT_NORMAL_RGBA[0]
    out[..., 1] = TRANSPARENT_NORMAL_RGBA[1]
    out[..., 2] = TRANSPARENT_NORMAL_RGBA[2]
    out[..., 3] = TRANSPARENT_NORMAL_RGBA[3]

    if not a_mask.any():
        return out

    nx = n_arr[..., 0].astype(np.float64)
    ny = n_arr[..., 1].astype(np.float64)
    nz = np.maximum(0.0, n_arr[..., 2].astype(np.float64))

    mag = np.sqrt(nx * nx + ny * ny + nz * nz)
    zero_vec = mag <= 1e-12
    safe_mag = np.where(zero_vec, 1.0, mag)
    nx = np.where(zero_vec, 0.0, nx / safe_mag)
    ny = np.where(zero_vec, 0.0, ny / safe_mag)
    nz = np.where(zero_vec, 1.0, nz / safe_mag)

    ny_enc = ny if conv == "opengl" else -ny

    def _u8(v: np.ndarray) -> np.ndarray:
        return np.clip(np.floor((v * 0.5 + 0.5) * 255.0 + 0.5), 0.0, 255.0).astype(np.uint8)

    r_u8 = _u8(nx)
    g_u8 = _u8(ny_enc)
    b_u8 = np.maximum(np.uint8(128), _u8(nz))

    out[a_mask, 0] = r_u8[a_mask]
    out[a_mask, 1] = g_u8[a_mask]
    out[a_mask, 2] = b_u8[a_mask]
    out[a_mask, 3] = 255
    return out


def _bounded_edt_2d(mask: np.ndarray, max_radius: int) -> np.ndarray:
    """Exact Euclidean distance to `~mask` up to `max_radius` (vectorized pure numpy)."""
    h, w = mask.shape
    r = max(1, int(max_radius))
    pad = np.pad(mask, r, mode="constant", constant_values=False)
    min_d2 = np.full((h, w), float(r * r + 1), dtype=np.float32)
    outside_pad = ~pad

    offsets: List[Tuple[int, int, float]] = []
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            d2 = float(dx * dx + dy * dy)
            if 0.0 < d2 <= float(r * r):
                offsets.append((dy, dx, d2))
    offsets.sort(key=lambda item: item[2])

    for dy, dx, d2 in offsets:
        out_s = outside_pad[r + dy : r + dy + h, r + dx : r + dx + w]
        if out_s.any():
            min_d2 = np.where(out_s & (d2 < min_d2), d2, min_d2)

    dist = np.where(mask, np.sqrt(min_d2), 0.0).astype(np.float32)
    return dist


def _grid_luminance(grid: Grid) -> np.ndarray:
    h, w = grid.height, grid.width
    lum = np.zeros((h, w), dtype=np.float32)
    if not grid.palette:
        return lum
    pal_lum = np.array(
        [(0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0 for r, g, b in grid.palette],
        dtype=np.float32,
    )
    op = (grid.data >= 0) & (grid.data < len(pal_lum))
    lum[op] = pal_lum[grid.data[op]]
    return lum


def _synthesize_region_normals(
    region_mask: np.ndarray,
    lum: np.ndarray,
    *,
    micro_strength: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute `(nx, ny, nz)` (OpenGL +Y up) strictly inside one isolated part mask."""
    ys, xs = np.nonzero(region_mask)
    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())
    bh = y1 - y0 + 1
    bw = x1 - x0 + 1

    sub_mask = region_mask[y0 : y1 + 1, x0 : x1 + 1]
    sub_lum = lum[y0 : y1 + 1, x0 : x1 + 1]

    minor_axis = float(min(bw, bh))
    r_bevel = max(2.5, min(6.0, 0.22 * minor_axis))
    dist = _bounded_edt_2d(sub_mask, int(math.ceil(r_bevel)) + 1)

    # Quarter-circle dome height profile h(u) = sqrt(2u - u^2), smoothly flat at u >= 1
    u = np.clip(dist / float(r_bevel), 0.0, 1.0)
    h_dome = np.sqrt(np.maximum(0.0, 2.0 * u - u * u)).astype(np.float32)

    # Central difference of dome heightfield (outside mask has h_dome == 0)
    hp = np.pad(h_dome, 1, mode="constant", constant_values=0.0)
    dh_dx = 0.5 * (hp[1:-1, 2:] - hp[1:-1, :-2])
    dh_dy = 0.5 * (hp[2:, 1:-1] - hp[:-2, 1:-1])

    # Heightfield gradient -> outward normal: nx = -dH/dx, ny_opengl = +dH/dy
    dome_gain = 1.65
    nx = -dome_gain * dh_dx
    ny = dome_gain * dh_dy

    # Strictly intra-part luminance relief (clamp out-of-part neighbors to self luminance -> 0 cross-part bleed)
    ms = float(micro_strength)
    if ms > 0.0:
        lp = np.pad(sub_lum, 1, mode="edge")
        mp = np.pad(sub_mask, 1, mode="constant", constant_values=False)

        def _nbr(dy: int, dx: int) -> np.ndarray:
            nm = mp[1 + dy : 1 + dy + bh, 1 + dx : 1 + dx + bw]
            nl = lp[1 + dy : 1 + dy + bh, 1 + dx : 1 + dx + bw]
            return np.where(nm, nl, sub_lum)

        # Sobel kernel strictly inside sub_mask
        gx = (
            (_nbr(-1, 1) + 2.0 * _nbr(0, 1) + _nbr(1, 1))
            - (_nbr(-1, -1) + 2.0 * _nbr(0, -1) + _nbr(1, -1))
        ) * 0.25
        gy = (
            (_nbr(1, -1) + 2.0 * _nbr(1, 0) + _nbr(1, 1))
            - (_nbr(-1, -1) + 2.0 * _nbr(-1, 0) + _nbr(-1, 1))
        ) * 0.25

        nx = nx - (ms * 1.4) * gx
        ny = ny + (ms * 1.4) * gy

    # Clamp tangential tilt so nz stays solidly positive
    xy2 = nx * nx + ny * ny
    max_xy = 0.94
    over = xy2 > (max_xy * max_xy)
    if over.any():
        scale_xy = max_xy / np.sqrt(np.where(over, xy2, 1.0))
        nx = np.where(over, nx * scale_xy, nx)
        ny = np.where(over, ny * scale_xy, ny)
        xy2 = nx * nx + ny * ny

    nz = np.sqrt(np.maximum(0.08, 1.0 - xy2)).astype(np.float32)
    return nx.astype(np.float32), ny.astype(np.float32), nz


def synthesize_normal_map_2d(
    grid: Grid,
    *,
    part_grid: Optional[np.ndarray] = None,
    vfx_mask: Optional[np.ndarray] = None,
    micro_strength: float = 0.35,
    quantize_steps: int = 0,
    y_convention: str = "opengl",
) -> np.ndarray:
    """Synthesize a pixel-snapped tangent-space normal map from a 2D indexed `Grid`."""
    conv = normalize_y_convention(y_convention)
    h, w = grid.height, grid.width
    op = grid.data >= 0

    if vfx_mask is not None:
        vm = np.asarray(vfx_mask, dtype=bool)
        if vm.shape != (h, w):
            raise ValueError(f"vfx_mask shape {vm.shape} != grid shape {(h, w)}")
        vm = vm & op
    else:
        vm = np.zeros((h, w), dtype=bool)

    normals = np.zeros((h, w, 3), dtype=np.float32)
    normals[..., 2] = 1.0

    non_vfx = op & (~vm)
    if non_vfx.any():
        lum = _grid_luminance(grid)
        if part_grid is not None:
            pg = np.asarray(part_grid)
            if pg.shape != (h, w):
                raise ValueError(f"part_grid shape {pg.shape} != grid shape {(h, w)}")
            part_ids = [int(v) for v in np.unique(pg[non_vfx]).tolist()]
            for pid in part_ids:
                pm = non_vfx & (pg == pid)
                if not pm.any():
                    continue
                ys, xs = np.nonzero(pm)
                y0, y1 = int(ys.min()), int(ys.max())
                x0, x1 = int(xs.min()), int(xs.max())
                sub_pm = pm[y0 : y1 + 1, x0 : x1 + 1]
                rx, ry, rz = _synthesize_region_normals(pm, lum, micro_strength=micro_strength)
                normals[y0 : y1 + 1, x0 : x1 + 1, 0][sub_pm] = rx[sub_pm]
                normals[y0 : y1 + 1, x0 : x1 + 1, 1][sub_pm] = ry[sub_pm]
                normals[y0 : y1 + 1, x0 : x1 + 1, 2][sub_pm] = rz[sub_pm]
        else:
            ys, xs = np.nonzero(non_vfx)
            y0, y1 = int(ys.min()), int(ys.max())
            x0, x1 = int(xs.min()), int(xs.max())
            sub_m = non_vfx[y0 : y1 + 1, x0 : x1 + 1]
            rx, ry, rz = _synthesize_region_normals(non_vfx, lum, micro_strength=micro_strength)
            normals[y0 : y1 + 1, x0 : x1 + 1, 0][sub_m] = rx[sub_m]
            normals[y0 : y1 + 1, x0 : x1 + 1, 1][sub_m] = ry[sub_m]
            normals[y0 : y1 + 1, x0 : x1 + 1, 2][sub_m] = rz[sub_m]

    q_steps = int(quantize_steps)
    if q_steps > 0 and non_vfx.any():
        nx_q = np.round(normals[..., 0] * q_steps) / float(q_steps)
        ny_q = np.round(normals[..., 1] * q_steps) / float(q_steps)
        nz_q = np.sqrt(np.maximum(0.08, 1.0 - np.clip(nx_q * nx_q + ny_q * ny_q, 0.0, 0.92)))
        normals[..., 0] = np.where(non_vfx, nx_q, normals[..., 0])
        normals[..., 1] = np.where(non_vfx, ny_q, normals[..., 1])
        normals[..., 2] = np.where(non_vfx, nz_q, normals[..., 2])

    # VFX pixels always stay flat viewer-facing (0, 0, 1) -> (128, 128, 255, 255)
    if vm.any():
        normals[vm, 0] = 0.0
        normals[vm, 1] = 0.0
        normals[vm, 2] = 1.0

    return encode_normal_rgba(normals, op, y_convention=conv)


def pack_normal_sheet(
    normal_frames_rgba: Sequence[np.ndarray],
    columns: Optional[int] = None,
) -> Tuple[bytes, Tuple[int, int, int]]:
    """Pack per-frame RGBA normal maps into a sprite sheet matching `anim.write_sheet` geometry."""
    if not normal_frames_rgba:
        raise ValueError("normal_frames_rgba must be non-empty")
    f0 = np.asarray(normal_frames_rgba[0], dtype=np.uint8)
    if f0.ndim != 3 or f0.shape[2] != 4:
        raise ValueError(f"normal frame 0 must have shape (H, W, 4), got {f0.shape}")
    h, w = f0.shape[:2]
    n = len(normal_frames_rgba)
    cols = int(columns) if columns else n
    if cols < 1:
        raise ValueError(f"columns must be >= 1, got {cols}")
    rows = (n + cols - 1) // cols

    sheet = np.empty((rows * h, cols * w, 4), dtype=np.uint8)
    sheet[..., 0] = TRANSPARENT_NORMAL_RGBA[0]
    sheet[..., 1] = TRANSPARENT_NORMAL_RGBA[1]
    sheet[..., 2] = TRANSPARENT_NORMAL_RGBA[2]
    sheet[..., 3] = TRANSPARENT_NORMAL_RGBA[3]

    for i, frame in enumerate(normal_frames_rgba):
        fa = np.asarray(frame, dtype=np.uint8)
        if fa.shape != (h, w, 4):
            raise ValueError(f"normal frame {i} shape {fa.shape} != expected {(h, w, 4)}")
        r_idx = i // cols
        c_idx = i % cols
        sheet[r_idx * h : (r_idx + 1) * h, c_idx * w : (c_idx + 1) * w] = fa

    buf = io.BytesIO()
    Image.fromarray(sheet, mode="RGBA").save(buf, format="PNG")
    return buf.getvalue(), (cols * w, rows * h, cols)


def verify_normal_map_parity(
    diffuse_rgba: np.ndarray,
    normal_rgba: np.ndarray,
    *,
    label: str = "frame",
) -> List[Dict[str, Any]]:
    """Verify exact dimension, binary alpha parity, Z-hemisphere (`B >= 128`), and transparent padding."""
    d = np.asarray(diffuse_rgba, dtype=np.uint8)
    n = np.asarray(normal_rgba, dtype=np.uint8)
    findings: List[Dict[str, Any]] = []

    if d.ndim != 3 or d.shape[2] != 4 or n.ndim != 3 or n.shape[2] != 4:
        findings.append({
            "level": "fail",
            "tier": "tier1_invariants",
            "code": "normal-map-parity-mismatch",
            "message": f"{label}: invalid RGBA array shapes diffuse={d.shape} normal={n.shape}.",
        })
        return findings

    if d.shape != n.shape:
        findings.append({
            "level": "fail",
            "tier": "tier1_invariants",
            "code": "normal-map-parity-mismatch",
            "message": f"{label}: normal map size {n.shape[1]}x{n.shape[0]} != diffuse size {d.shape[1]}x{d.shape[0]}.",
        })
        return findings

    d_op = d[..., 3] > 0
    n_alpha = n[..., 3]
    partial_a = (n_alpha > 0) & (n_alpha < 255)
    if partial_a.any():
        cnt = int(partial_a.sum())
        findings.append({
            "level": "fail",
            "tier": "tier1_invariants",
            "code": "normal-map-parity-mismatch",
            "count": cnt,
            "message": f"{label}: normal map contains {cnt} anti-aliased partial-alpha pixel(s).",
        })

    n_op = n_alpha == 255
    alpha_diff = d_op ^ n_op
    if alpha_diff.any():
        cnt = int(alpha_diff.sum())
        findings.append({
            "level": "fail",
            "tier": "tier1_invariants",
            "code": "normal-map-parity-mismatch",
            "count": cnt,
            "message": f"{label}: normal map alpha disagrees with diffuse silhouette on {cnt} pixel(s).",
        })

    bad_z = n_op & (n[..., 2] < 128)
    if bad_z.any():
        cnt = int(bad_z.sum())
        findings.append({
            "level": "fail",
            "tier": "tier1_invariants",
            "code": "normal-map-parity-mismatch",
            "count": cnt,
            "message": f"{label}: normal map has {cnt} opaque pixel(s) with negative-Z B < 128.",
        })

    tr = ~n_op
    if tr.any():
        expected_tr = np.array(TRANSPARENT_NORMAL_RGBA, dtype=np.uint8)
        bad_tr = tr & np.any(n != expected_tr, axis=-1)
        if bad_tr.any():
            cnt = int(bad_tr.sum())
            findings.append({
                "level": "fail",
                "tier": "tier1_invariants",
                "code": "normal-map-parity-mismatch",
                "count": cnt,
                "message": f"{label}: {cnt} transparent normal pixel(s) != {TRANSPARENT_NORMAL_RGBA}.",
            })

    return findings


def generate_normal_map_file(
    input_path: str | Path,
    out_path: str | Path,
    *,
    anatomy_path: Optional[str | Path] = None,
    layers_path: Optional[str | Path] = None,
    y_convention: str = "opengl",
    micro_strength: float = 0.35,
    quantize_steps: int = 0,
    workspace_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Generate a single `_normal.png` from a `.pgrid` or `.png` sprite with containment checks."""
    conv = normalize_y_convention(y_convention)
    inp = Path(input_path)
    outp = Path(out_path)
    if is_symlink_or_junction(inp):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction {inp}", code="path-escapes-trusted-root")
    if not inp.exists() or not inp.is_file():
        raise FileNotFoundError(f"input sprite not found: {inp}")
    if is_symlink_or_junction(outp):
        raise SpecError(f"path-escapes-trusted-root: symlink/junction {outp}", code="path-escapes-trusted-root")

    if workspace_root is not None:
        w_root = establish_trusted_workspace_root(inp, workspace_root=workspace_root, err_cls=SpecError)
        verify_entry_contained(inp, w_root, err_cls=SpecError)

    part_grid: Optional[np.ndarray] = None
    vfx_mask: Optional[np.ndarray] = None

    if inp.suffix.lower() == ".pgrid":
        grid = load_grid(str(inp))
        if anatomy_path is not None:
            from .anatomy import load_anatomy

            anat = load_anatomy(str(anatomy_path), workspace_root=workspace_root)
            part_grid = anat.parts_grid
            vfx_mask = np.zeros((grid.height, grid.width), dtype=bool)
            for pname, pdef in anat.parts.items():
                if pdef.ephemeral_vfx:
                    vfx_mask |= part_grid == anat.part_to_idx[pname]
        if layers_path is not None:
            from .layers import load_layers

            lspec = load_layers(str(layers_path), workspace_root=workspace_root)
            if vfx_mask is None:
                vfx_mask = np.zeros((grid.height, grid.width), dtype=bool)
            for ldef in lspec.layers:
                if ldef.ephemeral_vfx:
                    for sname, sdef in lspec.segments.items():
                        if sdef.layer == ldef.id:
                            vfx_mask |= lspec.segments_grid == lspec.segment_to_idx[sname]
        normal_rgba = synthesize_normal_map_2d(
            grid,
            part_grid=part_grid,
            vfx_mask=vfx_mask,
            micro_strength=micro_strength,
            quantize_steps=quantize_steps,
            y_convention=conv,
        )
        diffuse_rgba = np.asarray(grid.to_image(1), dtype=np.uint8)
    else:
        with Image.open(inp) as im:
            diffuse_rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
        h, w = diffuse_rgba.shape[:2]
        op = diffuse_rgba[..., 3] > 0
        lum = (
            0.2126 * diffuse_rgba[..., 0].astype(np.float32)
            + 0.7152 * diffuse_rgba[..., 1].astype(np.float32)
            + 0.0722 * diffuse_rgba[..., 2].astype(np.float32)
        ) / 255.0
        normals = np.zeros((h, w, 3), dtype=np.float32)
        normals[..., 2] = 1.0
        if op.any():
            ys, xs = np.nonzero(op)
            y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
            sub_op = op[y0 : y1 + 1, x0 : x1 + 1]
            rx, ry, rz = _synthesize_region_normals(op, lum, micro_strength=micro_strength)
            normals[y0 : y1 + 1, x0 : x1 + 1, 0][sub_op] = rx[sub_op]
            normals[y0 : y1 + 1, x0 : x1 + 1, 1][sub_op] = ry[sub_op]
            normals[y0 : y1 + 1, x0 : x1 + 1, 2][sub_op] = rz[sub_op]
        normal_rgba = encode_normal_rgba(normals, op, y_convention=conv)

    parity = verify_normal_map_parity(diffuse_rgba, normal_rgba, label=outp.name)
    if parity:
        raise SpecError(parity[0]["message"], code="normal-map-parity-mismatch")

    outp.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(normal_rgba, mode="RGBA").save(outp, format="PNG")
    return {
        "input": str(inp),
        "output": str(outp),
        "width": int(normal_rgba.shape[1]),
        "height": int(normal_rgba.shape[0]),
        "convention": convention_label(conv),
        "opaque_px": int((normal_rgba[..., 3] == 255).sum()),
    }
