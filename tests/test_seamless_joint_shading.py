"""Tests for Task 1: joint_shading schema, CLI flag, blender_bridge precedence, and python_25d C1 SDF seamless limbs."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Dict, List

import numpy as np
from PIL import Image
import pytest

from pixelsmith.anatomy import _extract_enclosed_holes
from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.cli import build_parser
from pixelsmith.normal_map import verify_normal_map_parity
from pixelsmith.palette import parse_hex, srgb_to_lab
from pixelsmith import blender_bridge as bb
from pixelsmith import rig25d as r25d
from pixelsmith.rig25d import (
    ARCHETYPES,
    Rig25DError,
    draft_rig25d_animation,
    init_rig25d,
    validate_rig25d,
)
def _part_detail_metrics(grid_arr: np.ndarray, comp_part: np.ndarray, part_idx: int) -> dict:
    h, w = grid_arr.shape
    op = grid_arr >= 0
    pad = np.pad(op, 1, constant_values=False)
    op4 = op & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    pm = op4 & (comp_part == part_idx)
    n_int = int(pm.sum())
    if n_int == 0:
        return {"n_int": 0, "vals": 0, "max_cc": 0.0, "cl_per_100": 0.0}
    vals = np.unique(grid_arr[pm])
    n_cl2 = 0
    max_cc = 0
    for v in vals.tolist():
        vm = pm & (grid_arr == v)
        vis = np.zeros_like(vm)
        for r0, c0 in zip(*np.nonzero(vm)):
            if vis[r0, c0]:
                continue
            st = [(int(r0), int(c0))]
            vis[r0, c0] = True
            sz = 0
            while st:
                cr, cc = st.pop()
                sz += 1
                for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nr, nc = cr + dr, cc + dc
                    if 0 <= nr < h and 0 <= nc < w and vm[nr, nc] and not vis[nr, nc]:
                        vis[nr, nc] = True
                        st.append((nr, nc))
            if sz >= 2:
                n_cl2 += 1
            if sz > max_cc:
                max_cc = sz
    return {
        "n_int": n_int,
        "vals": len(vals),
        "max_cc": max_cc / float(n_int),
        "cl_per_100": 100.0 * n_cl2 / float(n_int),
    }


def _fails_low_detail(m: dict) -> bool:
    if m["n_int"] < 80:
        return False
    if m["vals"] < 3:
        return True
    if m["max_cc"] >= 0.75:
        return True
    if m["n_int"] >= 120 and m["cl_per_100"] < 2.0:
        return True
    if m["max_cc"] >= 0.58 and m["cl_per_100"] < 4.5:
        return True
    return False


def _decode_normal_png(path: Path) -> np.ndarray:
    rgba = np.asarray(Image.open(path).convert("RGBA"), dtype=np.uint8)
    n = (rgba[..., :3].astype(np.float32) / 127.5) - 1.0
    mag = np.sqrt(np.sum(n * n, axis=-1, keepdims=True))
    safe = np.where(mag > 1e-6, mag, 1.0)
    out = np.where(rgba[..., 3:4] > 0, n / safe, np.array([0.0, 0.0, 1.0], dtype=np.float32))
    return out.astype(np.float32)


def _darkest_palette_idx(palette_hex: List[str]) -> int:
    rgb = np.array([parse_hex(hx) for hx in palette_hex], dtype=np.uint8)
    lab = srgb_to_lab(rgb)
    return int(np.argmin(lab[:, 0]))


def _measure_limb_continuity(
    c_grid: np.ndarray,
    p_grid: np.ndarray,
    n_grid: np.ndarray,
    dark_idx: int,
) -> Dict[str, int]:
    """Measure intra-part normal cliffs and interior dark-index pixels on opaque regions."""
    op = c_grid >= 0
    pad = np.pad(op, 1, constant_values=False)
    op4 = op & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]

    cos45 = math.cos(math.radians(45.0))
    cos55 = math.cos(math.radians(55.0))

    interior_gt45 = 0
    all_gt55 = 0

    # Horizontal adjacent 4-connected pairs
    same_h_all = op[:, :-1] & op[:, 1:] & (p_grid[:, :-1] >= 0) & (p_grid[:, :-1] == p_grid[:, 1:])
    if same_h_all.any():
        dots_h = np.sum(n_grid[:, :-1] * n_grid[:, 1:], axis=-1)
        all_gt55 += int(np.sum(same_h_all & (dots_h < cos55)))
        same_h_int = op4[:, :-1] & op4[:, 1:] & same_h_all
        interior_gt45 += int(np.sum(same_h_int & (dots_h < cos45)))

    # Vertical adjacent 4-connected pairs
    same_v_all = op[:-1, :] & op[1:, :] & (p_grid[:-1, :] >= 0) & (p_grid[:-1, :] == p_grid[1:, :])
    if same_v_all.any():
        dots_v = np.sum(n_grid[:-1, :] * n_grid[1:, :], axis=-1)
        all_gt55 += int(np.sum(same_v_all & (dots_v < cos55)))
        same_v_int = op4[:-1, :] & op4[1:, :] & same_v_all
        interior_gt45 += int(np.sum(same_v_int & (dots_v < cos45)))

    interior_dark_px = int(np.sum(op4 & (c_grid == int(dark_idx))))
    return {
        "interior_gt45": interior_gt45,
        "all_gt55": all_gt55,
        "interior_dark_px": interior_dark_px,
    }


def _run_rig_case(tmp_path: Path, name: str, rig: dict, action: str, *, frames: int = 12):
    ws = tmp_path / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    rp = ws / "rig.json"
    rp.write_text(json.dumps(rig, indent=2), encoding="utf-8")
    od = ws / "out"
    rep = draft_rig25d_animation(rp, action=action, out_dir=od, frames=frames, normal_maps=True)
    sp = load_spec(str(od / "spec.json"), workspace_root=str(ws))
    fr = resolve_frames(sp)
    cache = json.loads((od / "normals" / "normal_cache.json").read_text(encoding="utf-8"))
    dark_idx = _darkest_palette_idx(rig["palette"])

    max_int45 = 0
    max_all55 = 0
    max_int_dark = 0
    pal_rgb = np.array([parse_hex(hx) for hx in rig["palette"]], dtype=np.uint8)
    pal_lum = srgb_to_lab(pal_rgb)[:, 0]
    fg_lums: List[float] = []
    bg_lums: List[float] = []

    for rf in fr:
        norm_path = od / cache["frames"][rf.spec.id]["normal_png"]
        diff_rgba = np.asarray(rf.grid.to_image(1), dtype=np.uint8)
        norm_rgba = np.asarray(Image.open(norm_path).convert("RGBA"), dtype=np.uint8)
        assert verify_normal_map_parity(diff_rgba, norm_rgba, label=rf.spec.id) == []
        n_grid = _decode_normal_png(norm_path)
        lc_fg = rf.m2_state.layer_colors["limbs_front"]
        lp_fg = rf.m2_state.layer_parts["limbs_front"]
        vfx_ov = rf.m2_state.layer_colors["vfx"] >= 0
        m = _measure_limb_continuity(np.where(vfx_ov, -1, lc_fg), lp_fg, n_grid, dark_idx)
        max_int45 = max(max_int45, m["interior_gt45"])
        max_all55 = max(max_all55, m["all_gt55"])
        max_int_dark = max(max_int_dark, m["interior_dark_px"])

        lc_bg = rf.m2_state.layer_colors["limbs_back"]
        if (lc_fg >= 0).any():
            fg_lums.extend(pal_lum[lc_fg[lc_fg >= 0]].tolist())
        if (lc_bg >= 0).any():
            bg_lums.extend(pal_lum[lc_bg[lc_bg >= 0]].tolist())

    return {
        "rep": rep,
        "od": od,
        "sp": sp,
        "fr": fr,
        "max_int45": max_int45,
        "max_all55": max_all55,
        "max_int_dark": max_int_dark,
        "fg_mean_L": float(np.mean(fg_lums)) if fg_lums else 0.0,
        "bg_mean_L": float(np.mean(bg_lums)) if bg_lums else 0.0,
    }


def test_joint_shading_schema_defaults_validates_and_rejects_conflict():
    assert r25d.JOINT_SHADING_MODES == ("seamless", "articulated")

    for arch in ARCHETYPES:
        rig = init_rig25d(archetype=arch, canvas_size=(64, 64))
        assert r25d._resolve_joint_shading(rig) == "seamless"
        assert validate_rig25d(rig)["ik_ok"] is True

    rig_sd = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rig_sd["surface_detail"] = {"joint_shading": "articulated"}
    assert validate_rig25d(rig_sd)["rig"]["surface_detail"]["joint_shading"] == "articulated"
    assert r25d._resolve_joint_shading(rig_sd) == "articulated"

    rig_s3 = init_rig25d(archetype="quadruped", canvas_size=(64, 64))
    rig_s3["style_3d"] = {"joint_shading": "seamless"}
    assert validate_rig25d(rig_s3)["rig"]["style_3d"]["joint_shading"] == "seamless"
    assert r25d._resolve_joint_shading(rig_s3) == "seamless"

    rig_match = copy.deepcopy(rig_sd)
    rig_match["style_3d"] = {"joint_shading": "articulated"}
    assert validate_rig25d(rig_match)["ik_ok"] is True
    assert r25d._resolve_joint_shading(rig_match) == "articulated"

    for bad_val in ("blended_invalid", 123, True):
        bad_sd = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
        bad_sd["surface_detail"] = {"joint_shading": bad_val}
        with pytest.raises(Rig25DError) as ei_sd:
            validate_rig25d(bad_sd)
        assert ei_sd.value.code == "invalid-spec-field"

        bad_s3 = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
        bad_s3["style_3d"] = {"joint_shading": bad_val}
        with pytest.raises(Rig25DError) as ei_s3:
            validate_rig25d(bad_s3)
        assert ei_s3.value.code == "invalid-spec-field"

    conflict = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    conflict["surface_detail"] = {"joint_shading": "articulated"}
    conflict["style_3d"] = {"joint_shading": "seamless"}
    with pytest.raises(Rig25DError) as ei_cf:
        validate_rig25d(conflict)
    assert ei_cf.value.code == "invalid-spec-field"
    with pytest.raises(Rig25DError) as ei_rs:
        r25d._resolve_joint_shading(conflict)
    assert ei_rs.value.code == "invalid-spec-field"


def test_python25d_seamless_eliminates_intra_limb_cliffs_and_interior_dark_rings(tmp_path: Path):
    specs = (
        ("quadruped", (128, 128), "run", 1, 0, 45),
        ("humanoid", (64, 64), "attack", 2, 1, None),
        ("heavy_boss", (128, 128), "attack", 4, 3, 55),
    )
    for arch, size, act, cap_int45, cap_all55, cap_int_dark in specs:
        rig_s = init_rig25d(archetype=arch, canvas_size=size)
        rig_a = copy.deepcopy(rig_s)
        rig_a["surface_detail"] = {"joint_shading": "articulated"}

        res_s = _run_rig_case(tmp_path, f"{arch}_{size[0]}_{act}_seamless", rig_s, act)
        res_a = _run_rig_case(tmp_path, f"{arch}_{size[0]}_{act}_articulated", rig_a, act)

        assert res_s["max_int45"] <= cap_int45, f"{arch} {size} {act} seamless int45={res_s['max_int45']} (articulated={res_a['max_int45']})"
        assert res_s["max_all55"] <= cap_all55, f"{arch} {size} {act} seamless all55={res_s['max_all55']} (articulated={res_a['max_all55']})"
        if cap_int_dark is not None:
            assert res_s["max_int_dark"] <= cap_int_dark, (
                f"{arch} {size} {act} seamless int_dark={res_s['max_int_dark']} (articulated={res_a['max_int_dark']})"
            )
        assert (res_s["max_int45"] < res_a["max_int45"]) or (res_s["max_int_dark"] < res_a["max_int_dark"]), (
            f"{arch} {size} {act}: expected seamless to improve over articulated "
            f"(s={res_s['max_int45']}/{res_s['max_int_dark']} vs a={res_a['max_int45']}/{res_a['max_int_dark']})"
        )
        assert res_s["fg_mean_L"] - res_s["bg_mean_L"] >= 10.0, (
            f"{arch} {size} {act}: fg_mean_L={res_s['fg_mean_L']:.2f}, bg_mean_L={res_s['bg_mean_L']:.2f}"
        )


@pytest.mark.parametrize("size,radii", [((64, 64), (2.2, 1.9, 1.6)), ((128, 128), (4.4, 3.8, 3.2))])
@pytest.mark.parametrize("bend_deg", [0.0, 175.0])
def test_python25d_seamless_handles_extreme_collinear_and_folded_knees(size, radii, bend_deg):
    w_c, h_c = size
    scale = min(w_c, h_c) / 64.0
    l1 = 10.0 * scale
    l2 = 10.0 * scale
    rad = math.radians(bend_deg)
    p_a = (-6.0 * scale, 28.0 * scale, 2.0)
    p_b = (p_a[0] + l1, p_a[1], 2.0)
    p_c = (p_b[0] + l2 * math.cos(rad), p_b[1] + l2 * math.sin(rad), 2.0)

    zbuf = np.full((h_c, w_c), -1e9, dtype=np.float64)
    cbuf = np.full((h_c, w_c), -1, dtype=np.int16)
    pbuf = np.full((h_c, w_c), -1, dtype=np.int16)
    sbuf = np.full((h_c, w_c), -1, dtype=np.int16)
    shbuf = np.zeros((h_c, w_c), dtype=np.float32)
    nbuf = np.zeros((h_c, w_c, 3), dtype=np.float32)
    nbuf[..., 2] = 1.0

    r25d._rasterize_limb_chain_seamless(
        zbuf,
        cbuf,
        pbuf,
        sbuf,
        p_a=p_a,
        p_b=p_b,
        p_c=p_c,
        r_a=radii[0],
        r_b=radii[1],
        r_c=radii[2],
        w_canvas=w_c,
        h_canvas=h_c,
        part_idx=0,
        seg_idx=0,
        ramp=[0, 7, 13, 12],
        light_dir=r25d._norm3((-0.6, 0.7, 0.4)),
        shade_bias=0.05,
        shbuf=shbuf,
        nbuf=nbuf,
        detail_cfg={"preset": "organic_muscle", "rim_highlight": True, "uv_lock": True, "bands": 4, "joint_accent": False, "grit": 0.25},
    )

    op = cbuf >= 0
    assert op.any()
    assert np.isfinite(nbuf[op]).all()
    mags = np.sqrt(np.sum(nbuf[op] * nbuf[op], axis=-1))
    assert float(mags.min()) >= 0.98 and float(mags.max()) <= 1.02
    assert float(nbuf[op, 2].min()) >= 0.0
    assert _extract_enclosed_holes(op, 8) == []

    m = _measure_limb_continuity(cbuf, pbuf, nbuf, dark_idx=0)
    assert m["interior_gt45"] == 0, f"size={size} bend={bend_deg}: {m}"
    assert m["all_gt55"] == 0, f"size={size} bend={bend_deg}: {m}"


def test_python25d_seamless_honors_cel_bands_3_and_preserves_attachment_contrast(tmp_path: Path):
    base_rig = init_rig25d(archetype="quadruped", canvas_size=(128, 128))
    pal_rgb = np.array([parse_hex(hx) for hx in base_rig["palette"]], dtype=np.uint8)
    pal_lum = srgb_to_lab(pal_rgb)[:, 0]
    brightest_idx = int(np.argmax(pal_lum))

    # 1. Lineless + cel_bands=3 + bright horn attachment on BOTH run and idle
    for act in ("run", "idle"):
        rig = copy.deepcopy(base_rig)
        rig["style_3d"] = {"outline": "lineless", "cel_bands": 3}
        rig["attachments"] = [
            {
                "id": "bright_horn",
                "mount": "head",
                "shape": "horn",
                "length_px": 14.0,
                "width_px": 4.0,
                "angle_offset_deg": 15.0,
                "color_indices": [brightest_idx],
                "anchors": ["horn_base", "horn_tip"],
            }
        ]
        ws = tmp_path / f"quad_{act}_cel3"
        ws.mkdir()
        (ws / ".git").mkdir()
        rp = ws / "rig.json"
        rp.write_text(json.dumps(rig, indent=2), encoding="utf-8")
        od = ws / "out"
        draft_rig25d_animation(rp, action=act, out_dir=od, frames=12)
        sp = load_spec(str(od / "spec.json"), workspace_root=str(ws))
        fr = resolve_frames(sp)
        anat = sp.anatomy_spec
        assert anat is not None

        f0 = fr[0]
        c0 = f0.grid.data
        p0 = f0.m2_state.stack.comp_part
        # Check body/limb parts use <= 3 unique palette indices (excluding horn-only brightest color on head)
        for pname, pidx in anat.part_to_idx.items():
            if anat.parts[pname].ephemeral_vfx:
                continue
            pm = (c0 >= 0) & (p0 == pidx)
            if not pm.any():
                continue
            uniq = set(int(v) for v in np.unique(c0[pm]).tolist())
            if pname == "head":
                body_uniq = uniq - {brightest_idx}
                assert len(body_uniq) <= 3, f"{act} head used >3 tones: {body_uniq}"
            else:
                assert len(uniq) <= 3, f"{act} {pname} used >3 tones: {uniq}"

            m = _part_detail_metrics(c0, p0, pidx)
            assert not _fails_low_detail(m), f"{act} part {pname!r} failed low-detail with cel_bands=3: {m}"

        # Bright horn attachment pixels must exist and remain distinct from torso/limbs
        horn_mask = (c0 == brightest_idx) & (p0 == anat.part_to_idx["head"])
        assert int(horn_mask.sum()) >= 8, f"{act}: horn attachment pixels missing or overwritten"
        torso_limb_mask = (c0 >= 0) & (p0 != anat.part_to_idx["head"]) & (p0 != anat.part_to_idx["vfx"])
        torso_limb_mean_L = float(pal_lum[c0[torso_limb_mask]].mean())
        assert float(pal_lum[brightest_idx]) - torso_limb_mean_L >= 10.0

    # 2. cel_only=True emits visual_plan form.mode == "flat_cel" with <= 3 tones
    rig_co = copy.deepcopy(base_rig)
    rig_co["style_3d"] = {"cel_bands": 3, "cel_only": True}
    ws_co = tmp_path / "quad_cel_only"
    ws_co.mkdir()
    (ws_co / ".git").mkdir()
    rp_co = ws_co / "rig.json"
    rp_co.write_text(json.dumps(rig_co, indent=2), encoding="utf-8")
    od_co = ws_co / "out"
    draft_rig25d_animation(rp_co, action="idle", out_dir=od_co, frames=12)
    vp_co = json.loads((od_co / "visual_plan.json").read_text(encoding="utf-8"))
    assert vp_co["form"]["mode"] == "flat_cel"
    sp_co = load_spec(str(od_co / "spec.json"), workspace_root=str(ws_co))
    fr_co = resolve_frames(sp_co)
    anat_co = sp_co.anatomy_spec
    assert anat_co is not None
    for pname, pidx in anat_co.part_to_idx.items():
        if anat_co.parts[pname].ephemeral_vfx:
            continue
        pm = (fr_co[0].grid.data >= 0) & (fr_co[0].m2_state.stack.comp_part == pidx)
        if pm.any():
            assert len(np.unique(fr_co[0].grid.data[pm])) <= 3

    # 3. surface_detail=False also maps to form.mode == "flat_cel"
    rig_sd0 = copy.deepcopy(base_rig)
    rig_sd0["style_3d"] = {"surface_detail": False}
    ws_sd0 = tmp_path / "quad_sd_false"
    ws_sd0.mkdir()
    (ws_sd0 / ".git").mkdir()
    rp_sd0 = ws_sd0 / "rig.json"
    rp_sd0.write_text(json.dumps(rig_sd0, indent=2), encoding="utf-8")
    od_sd0 = ws_sd0 / "out"
    draft_rig25d_animation(rp_sd0, action="idle", out_dir=od_sd0, frames=12)
    vp_sd0 = json.loads((od_sd0 / "visual_plan.json").read_text(encoding="utf-8"))
    assert vp_sd0["form"]["mode"] == "flat_cel"


def test_render3d_ingest_cli_and_bridge_joint_shading_precedence(tmp_path: Path, monkeypatch):
    parser = build_parser()
    ns_def = parser.parse_args(["render3d", "ingest", "m.glb", "-o", "out"])
    assert ns_def.joint_shading == "seamless"

    ns_art = parser.parse_args(["render3d", "ingest", "m.glb", "-o", "out", "--joint-shading", "articulated"])
    assert ns_art.joint_shading == "articulated"

    with pytest.raises(SystemExit):
        parser.parse_args(["render3d", "ingest", "m.glb", "-o", "out", "--joint-shading", "bad_mode"])

    assert bb.BLENDER_JOINT_SHADING_MODES == ("seamless", "articulated")

    ws = tmp_path / "ws_br"
    ws.mkdir()
    (ws / ".git").mkdir()
    rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rig["style_3d"] = {"joint_shading": "articulated"}
    rp = ws / "rig.json"
    rp.write_text(json.dumps(rig), encoding="utf-8")
    glb = ws / "m.glb"
    glb.write_bytes(b"glb")

    with pytest.raises(bb.BlenderBridgeError) as ei_dr:
        bb.draft_blender_rig(rp, action="idle", out_dir=ws / "out_dr", joint_shading="nope")
    assert ei_dr.value.code == "invalid-spec-field"

    with pytest.raises(bb.BlenderBridgeError) as ei_in:
        bb.ingest_blender_asset(glb, out_dir=ws / "out_in", joint_shading="nope")
    assert ei_in.value.code == "invalid-spec-field"

    # draft_rig25d_animation forwards resolved joint_shading to draft_blender_rig
    captured = {}

    def _spy(rig_path_arg, **kwargs):
        captured.update(kwargs)
        return {"backend": "blender", "out_dir": str(kwargs["out_dir"])}

    monkeypatch.setattr(bb, "draft_blender_rig", _spy)
    monkeypatch.setattr(bb, "detect_blender", lambda explicit_path=None: {"supported": True, "available": True, "path": "blender", "version": "4.2.0"})
    draft_rig25d_animation(rp, action="idle", out_dir=ws / "out_fwd", frames=4, backend="blender")
    assert captured.get("joint_shading") == "articulated"


def _encode_unit_normal_rgba(vec: np.ndarray, *, y_convention: str = "opengl") -> np.ndarray:
    v = np.asarray(vec, dtype=np.float32)
    v = v / np.linalg.norm(v, axis=-1, keepdims=True)
    gy = -v[..., 1] if y_convention == "directx" else v[..., 1]
    r = np.rint(np.clip(v[..., 0] * 0.5 + 0.5, 0.0, 1.0) * 255.0).astype(np.uint8)
    g = np.rint(np.clip(gy * 0.5 + 0.5, 0.0, 1.0) * 255.0).astype(np.uint8)
    b = np.maximum(np.uint8(128), np.rint(np.clip(v[..., 2] * 0.5 + 0.5, 0.0, 1.0) * 255.0).astype(np.uint8))
    a = np.full(v.shape[:-1], 255, dtype=np.uint8)
    return np.stack([r, g, b, a], axis=-1)


def _decode_normal_rgba_array(rgba: np.ndarray, *, y_convention: str = "opengl") -> np.ndarray:
    nx = (rgba[..., 0].astype(np.float32) / 255.0) * 2.0 - 1.0
    ny = (rgba[..., 1].astype(np.float32) / 255.0) * 2.0 - 1.0
    if y_convention == "directx":
        ny = -ny
    nz = (rgba[..., 2].astype(np.float32) / 255.0) * 2.0 - 1.0
    vec = np.stack([nx, ny, nz], axis=-1)
    mag = np.linalg.norm(vec, axis=-1, keepdims=True)
    return vec / np.where(mag > 1e-6, mag, 1.0)


def _angle_deg(v1: np.ndarray, v2: np.ndarray) -> float:
    dot = float(np.clip(np.dot(v1, v2), -1.0, 1.0))
    return math.degrees(math.acos(dot))


def test_bridge_continuity_pass_smooths_same_material_joint_normals_opengl_and_directx():
    palette = [
        parse_hex("#788090"),  # 0: mid slate
        parse_hex("#646c7c"),  # 1: slightly darker same-hue slate (dL <= 12, dab <= 8)
    ]
    pal_lab = srgb_to_lab(np.array(palette, dtype=np.uint8))
    assert abs(float(pal_lab[0, 0] - pal_lab[1, 0])) <= 12.0
    assert math.hypot(float(pal_lab[0, 1] - pal_lab[1, 1]), float(pal_lab[0, 2] - pal_lab[1, 2])) <= 8.0

    # Orthonormal basis tilted +18 deg toward +Y so green channel clearly tests polarity
    tilt = math.radians(18.0)
    u = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    w = np.array([0.0, math.sin(tilt), math.cos(tilt)], dtype=np.float32)
    a42 = math.radians(21.0)
    a38 = math.radians(19.0)
    n42_l = math.cos(a42) * w - math.sin(a42) * u
    n42_r = math.cos(a42) * w + math.sin(a42) * u
    n38_l = math.cos(a38) * w - math.sin(a38) * u
    n38_r = math.cos(a38) * w + math.sin(a38) * u

    results = {}
    for conv in ("opengl", "directx"):
        c_grid = np.full((32, 32), -1, dtype=np.int16)
        p_grid = np.full((32, 32), -1, dtype=np.int16)
        norm_rgba = np.zeros((32, 32, 4), dtype=np.uint8)
        norm_rgba[..., :] = (128, 128, 255, 0)

        # Region 1 (rows 4..14): 42 deg intra-limb seam (same Part-ID 1, same color 0)
        c_grid[4:15, 6:26] = 0
        p_grid[4:15, 6:26] = 1
        norm_rgba[4:15, 6:16] = _encode_unit_normal_rgba(n42_l, y_convention=conv)
        norm_rgba[4:15, 16:26] = _encode_unit_normal_rgba(n42_r, y_convention=conv)

        # Region 2 (rows 17..27): 38 deg torso (part 0, color 0) <-> near-limb (part 1, color 1) seam
        c_grid[17:28, 6:16] = 0
        c_grid[17:28, 16:26] = 1
        p_grid[17:28, 6:16] = 0
        p_grid[17:28, 16:26] = 1
        norm_rgba[17:28, 6:16] = _encode_unit_normal_rgba(n38_l, y_convention=conv)
        norm_rgba[17:28, 16:26] = _encode_unit_normal_rgba(n38_r, y_convention=conv)

        c_before = c_grid.copy()
        op = c_grid >= 0
        dec_before = _decode_normal_rgba_array(norm_rgba, y_convention=conv)
        ang42_before = _angle_deg(dec_before[9, 15], dec_before[9, 16])
        ang38_before = _angle_deg(dec_before[22, 15], dec_before[22, 16])
        assert 40.0 <= ang42_before <= 44.0
        assert 36.0 <= ang38_before <= 40.0

        bb._apply_seamless_joint_continuity_pass(
            c_grid,
            p_grid,
            norm_rgba,
            palette,
            y_convention=conv,
            joint_shading="seamless",
        )

        assert np.array_equal(c_grid, c_before)
        assert (norm_rgba[op, 2] >= 128).all()
        assert (norm_rgba[op, 3] == 255).all()
        assert np.array_equal(norm_rgba[~op], np.broadcast_to(np.array([128, 128, 255, 0], dtype=np.uint8), (int((~op).sum()), 4)))

        if conv == "opengl":
            assert (norm_rgba[op, 1] > 128).all()
        else:
            assert (norm_rgba[op, 1] < 128).all()

        dec_after = _decode_normal_rgba_array(norm_rgba, y_convention=conv)
        ang42_after = _angle_deg(dec_after[9, 15], dec_after[9, 16])
        ang38_after = _angle_deg(dec_after[22, 15], dec_after[22, 16])
        assert ang42_after < 28.0, f"{conv}: intra-limb seam angle stayed {ang42_after:.2f}"
        assert ang38_after < 28.0, f"{conv}: torso-limb seam angle stayed {ang38_after:.2f}"

        diff_rgba = np.zeros((32, 32, 4), dtype=np.uint8)
        for idx, rgb in enumerate(palette):
            diff_rgba[c_grid == idx] = (*rgb, 255)
        assert verify_normal_map_parity(diff_rgba, norm_rgba, label=f"seamless_{conv}") == []
        results[conv] = norm_rgba[op]

    # Green channel flips strictly across OpenGL vs DirectX
    assert int(np.mean(results["opengl"][:, 1])) > 150
    assert int(np.mean(results["directx"][:, 1])) < 105


def test_bridge_continuity_pass_blocks_same_partid_attachment_and_single_mesh_bleed():
    palette = [
        parse_hex("#3a241b"),  # 0: dark skin / flesh
        parse_hex("#8ee0ff"),  # 1: bright cyan steel blade (dL > 25, dab > 20 vs dark skin)
        parse_hex("#b8c0c8"),  # 2: bright near leg (dL >= 25 vs dark far leg)
        parse_hex("#303846"),  # 3: dark far leg
        parse_hex("#f2dca4"),  # 4: warm bone spike (dL > 25, dab > 20 vs dark flesh)
    ]
    pal_lab = srgb_to_lab(np.array(palette, dtype=np.uint8))
    assert float(pal_lab[1, 0] - pal_lab[0, 0]) > 25.0
    assert math.hypot(float(pal_lab[1, 1] - pal_lab[0, 1]), float(pal_lab[1, 2] - pal_lab[0, 2])) > 20.0
    assert float(pal_lab[2, 0] - pal_lab[3, 0]) >= 25.0
    assert float(pal_lab[4, 0] - pal_lab[0, 0]) > 25.0

    # Use oblique uint8 normals with small angles (< 55 deg) so ONLY Lab gating blocks bleed,
    # AND test non-unit raw uint8 values to ensure untouched pixels stay strictly bit-exact.
    n_a = np.array([195, 145, 225, 255], dtype=np.uint8)
    n_b = np.array([105, 115, 235, 255], dtype=np.uint8)
    n_c = np.array([180, 130, 240, 255], dtype=np.uint8)
    assert _angle_deg(
        _decode_normal_rgba_array(n_a[None, None])[0, 0],
        _decode_normal_rgba_array(n_b[None, None])[0, 0],
    ) < 55.0

    # Case (a): single Part-ID == 0 ("hand_r") with dark skin adjacent to bright steel blade
    c_a = np.full((32, 32), -1, dtype=np.int16)
    p_a = np.full((32, 32), -1, dtype=np.int16)
    n_map_a = np.broadcast_to(np.array([128, 128, 255, 0], dtype=np.uint8), (32, 32, 4)).copy()
    c_a[6:26, 6:16] = 0
    c_a[6:26, 16:26] = 1
    p_a[6:26, 6:26] = 0
    n_map_a[6:26, 6:16] = n_a
    n_map_a[6:26, 16:26] = n_b
    before_a = n_map_a.copy()

    bb._apply_seamless_joint_continuity_pass(c_a, p_a, n_map_a, palette, y_convention="opengl", joint_shading="seamless")
    assert np.array_equal(n_map_a, before_a)

    # Case (b): single Part-ID == 0 ("body" single-mesh ingest) with near/far leg AND warm bone/dark flesh
    c_b = np.full((32, 32), -1, dtype=np.int16)
    p_b = np.full((32, 32), -1, dtype=np.int16)
    n_map_b = np.broadcast_to(np.array([128, 128, 255, 0], dtype=np.uint8), (32, 32, 4)).copy()
    c_b[4:14, 6:16] = 2  # bright near leg
    c_b[4:14, 16:26] = 3  # dark far leg
    p_b[4:14, 6:26] = 0
    n_map_b[4:14, 6:16] = n_a
    n_map_b[4:14, 16:26] = n_b

    c_b[18:28, 6:16] = 4  # warm bone spike
    c_b[18:28, 16:26] = 0  # dark flesh
    p_b[18:28, 6:26] = 0
    n_map_b[18:28, 6:16] = n_c
    n_map_b[18:28, 16:26] = n_b
    before_b = n_map_b.copy()

    bb._apply_seamless_joint_continuity_pass(c_b, p_b, n_map_b, palette, y_convention="opengl", joint_shading="seamless")
    assert np.array_equal(n_map_b, before_b)


def test_bridge_continuity_pass_preserves_90deg_sharp_box_edge_within_same_partid():
    palette = [parse_hex("#889098")]
    c_grid = np.full((32, 32), -1, dtype=np.int16)
    p_grid = np.full((32, 32), -1, dtype=np.int16)
    norm_rgba = np.broadcast_to(np.array([128, 128, 255, 0], dtype=np.uint8), (32, 32, 4)).copy()

    c_grid[6:26, 6:26] = 0
    p_grid[6:26, 6:26] = 0
    norm_rgba[6:26, 6:16] = (255, 128, 128, 255)  # +X face
    norm_rgba[6:26, 16:26] = (128, 128, 255, 255)  # +Z face (~90 deg, dot ~ 0 < cos(55))
    before = norm_rgba.copy()

    bb._apply_seamless_joint_continuity_pass(
        c_grid,
        p_grid,
        norm_rgba,
        palette,
        y_convention="opengl",
        joint_shading="seamless",
    )
    assert np.array_equal(norm_rgba, before)


def test_bridge_continuity_pass_is_noop_when_articulated_and_runs_pre_outline(tmp_path: Path, monkeypatch):
    # 1. articulated is a 100% bit-identical no-op even on a smoothable same-color seam
    palette = [parse_hex("#1a1c2c"), parse_hex("#e6e2da")]
    n_l = _encode_unit_normal_rgba(np.array([-math.sin(math.radians(19.0)), 0.0, math.cos(math.radians(19.0))]))
    n_r = _encode_unit_normal_rgba(np.array([math.sin(math.radians(19.0)), 0.0, math.cos(math.radians(19.0))]))

    c_noop = np.full((16, 16), -1, dtype=np.int16)
    p_noop = np.full((16, 16), -1, dtype=np.int16)
    n_noop = np.broadcast_to(np.array([128, 128, 255, 0], dtype=np.uint8), (16, 16, 4)).copy()
    c_noop[4:12, 4:12] = 1
    p_noop[4:12, 4:12] = 0
    n_noop[4:12, 4:8] = n_l
    n_noop[4:12, 8:12] = n_r
    before_noop = n_noop.copy()

    bb._apply_seamless_joint_continuity_pass(
        c_noop,
        p_noop,
        n_noop,
        palette,
        y_convention="opengl",
        joint_shading="articulated",
    )
    assert np.array_equal(n_noop, before_noop)

    # 2. Invalid joint_shading rejected with BlenderBridgeError(code="invalid-spec-field")
    with pytest.raises(bb.BlenderBridgeError) as ei_fn:
        bb._apply_seamless_joint_continuity_pass(c_noop, p_noop, n_noop, palette, joint_shading="bogus")
    assert ei_fn.value.code == "invalid-spec-field"

    ws = tmp_path / "ws_q"
    ws.mkdir()
    (ws / ".git").mkdir()

    diff_f = np.zeros((16, 16, 4), dtype=np.uint8)
    diff_f[4:12, 4:12] = (*palette[1], 255)  # bright interior whose selective outline darkens to #1a1c2c (dL > 70)
    norm_f = np.zeros((16, 16, 4), dtype=np.uint8)
    norm_f[4:12, 4:8] = n_l
    norm_f[4:12, 8:12] = n_r
    pid_f = np.zeros((16, 16, 4), dtype=np.uint8)
    pid_f[4:12, 4:12] = (255, 0, 0, 255)

    pal_str = "#1a1c2c,#e6e2da"
    with pytest.raises(bb.BlenderBridgeError) as ei_q:
        bb.quantize_blender_passes_to_m2_project(
            diffuse_frames=[diff_f],
            normal_frames=[norm_f],
            partid_frames=[pid_f],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec=pal_str,
            outline_mode="selective",
            joint_shading="bogus",
            ground_y=14,
            action="idle",
            out_dir=ws / "out_bad",
            durations_ms=[100],
            workspace_root=ws,
        )
    assert ei_q.value.code == "invalid-spec-field"

    # 3. C3 ordering proof: outline_mode="selective" produces bit-identical normals to "lineless"
    out_sel = ws / "out_sel"
    out_lin = ws / "out_lin"
    for mode, od in (("selective", out_sel), ("lineless", out_lin)):
        bb.quantize_blender_passes_to_m2_project(
            diffuse_frames=[diff_f],
            normal_frames=[norm_f],
            partid_frames=[pid_f],
            part_id_legend={"body": (255, 0, 0)},
            raw_anchors={},
            palette_spec=pal_str,
            outline_mode=mode,
            joint_shading="seamless",
            ground_y=14,
            action="idle",
            out_dir=od,
            durations_ms=[100],
            workspace_root=ws,
        )
    sel_rgba = np.asarray(Image.open(out_sel / "normals" / "f0_normal.png").convert("RGBA"), dtype=np.uint8)
    lin_rgba = np.asarray(Image.open(out_lin / "normals" / "f0_normal.png").convert("RGBA"), dtype=np.uint8)
    assert np.array_equal(sel_rgba, lin_rgba)
    # Confirm smoothing actually ran on the seam (including row 4 on the selective outline boundary)
    dec_sel = _decode_normal_rgba_array(sel_rgba)
    assert _angle_deg(dec_sel[4, 7], dec_sel[4, 8]) < 28.0

    # 4. draft_blender_rig & ingest_blender_asset forward joint_shading with exact precedence
    rig_art = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rig_art["style_3d"] = {"joint_shading": "articulated"}
    rp_art = ws / "rig_art.json"
    rp_art.write_text(json.dumps(rig_art), encoding="utf-8")

    rig_def = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rp_def = ws / "rig_def.json"
    rp_def.write_text(json.dumps(rig_def), encoding="utf-8")

    glb = ws / "m.glb"
    glb.write_bytes(b"glb")

    monkeypatch.setattr(
        bb,
        "_require_supported_blender",
        lambda bp=None: {"available": True, "supported": True, "path": "blender", "version": "4.2.0"},
    )
    monkeypatch.setattr(
        bb,
        "_run_blender_worker_and_read_passes",
        lambda *args, **kwargs: ([diff_f], [norm_f], [pid_f], {}, {"part_id_legend": {"body": [255, 0, 0]}}),
    )

    seen_modes: List[object] = []

    def _spy_quantize(**kwargs):
        seen_modes.append(kwargs.get("joint_shading"))
        return {"out_dir": str(kwargs["out_dir"])}

    monkeypatch.setattr(bb, "quantize_blender_passes_to_m2_project", _spy_quantize)

    bb.draft_blender_rig(rp_art, action="idle", out_dir=ws / "d1", frames=4, joint_shading=None, workspace_root=ws)
    bb.draft_blender_rig(rp_art, action="idle", out_dir=ws / "d2", frames=4, joint_shading="seamless", workspace_root=ws)
    bb.draft_blender_rig(rp_def, action="idle", out_dir=ws / "d3", frames=4, joint_shading="articulated", workspace_root=ws)
    bb.ingest_blender_asset(glb, out_dir=ws / "i1", frames=1, workspace_root=ws)
    bb.ingest_blender_asset(glb, out_dir=ws / "i2", frames=1, joint_shading="articulated", workspace_root=ws)

    assert seen_modes == ["articulated", "seamless", "articulated", "seamless", "articulated"]


def _blender_supported_on_host() -> bool:
    info = bb.detect_blender()
    return bool(info.get("available") and info.get("supported"))


def _measure_part_normal_cliffs(
    c_grid: np.ndarray,
    p_grid: np.ndarray,
    n_grid: np.ndarray,
    limb_idxs: set[int],
) -> Dict[str, int]:
    """Count all-opaque same-Part-ID normal cliffs >45 deg across all parts and across limbs."""
    op = c_grid >= 0
    cos45 = math.cos(math.radians(45.0))
    limb_arr = np.array(sorted(limb_idxs), dtype=np.int16) if limb_idxs else np.array([], dtype=np.int16)
    intra_part_gt45 = 0
    intra_limb_gt45 = 0

    same_h = op[:, :-1] & op[:, 1:] & (p_grid[:, :-1] >= 0) & (p_grid[:, :-1] == p_grid[:, 1:])
    if same_h.any():
        dots_h = np.sum(n_grid[:, :-1] * n_grid[:, 1:], axis=-1)
        cliff_h = same_h & (dots_h < cos45)
        intra_part_gt45 += int(cliff_h.sum())
        if limb_arr.size:
            intra_limb_gt45 += int((cliff_h & np.isin(p_grid[:, :-1], limb_arr)).sum())

    same_v = op[:-1, :] & op[1:, :] & (p_grid[:-1, :] >= 0) & (p_grid[:-1, :] == p_grid[1:, :])
    if same_v.any():
        dots_v = np.sum(n_grid[:-1, :] * n_grid[1:, :], axis=-1)
        cliff_v = same_v & (dots_v < cos45)
        intra_part_gt45 += int(cliff_v.sum())
        if limb_arr.size:
            intra_limb_gt45 += int((cliff_v & np.isin(p_grid[:-1, :], limb_arr)).sum())

    return {
        "intra_part_n_cliff_gt45": intra_part_gt45,
        "intra_limb_n_cliff_gt45": intra_limb_gt45,
    }


def _run_blender_rig_case(
    tmp_path: Path,
    name: str,
    rig: dict,
    action: str,
    *,
    frames: int = 12,
    outline: str = "selective",
    joint_shading: str | None = None,
):
    from pixelsmith.anim import resolve_frames_with_trace
    from pixelsmith.choreo import load_choreography
    from pixelsmith.ground import evaluate_ground_plane
    from pixelsmith.qa import check_low_detail_large_parts, evaluate_anim_qa
    from pixelsmith.visual_plan import load_visual_plan

    ws = tmp_path / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    rp = ws / "rig.json"
    rp.write_text(json.dumps(rig, indent=2) + "\n", encoding="utf-8")
    od = ws / "out"
    rep = bb.draft_blender_rig(
        rp,
        action=action,
        out_dir=od,
        frames=frames,
        normal_maps=True,
        normal_y_convention="opengl",
        outline=outline,
        joint_shading=joint_shading,
        workspace_root=ws,
    )
    sp = load_spec(rep["spec"], workspace_root=str(ws))
    fr, op_t = resolve_frames_with_trace(sp)
    vp = load_visual_plan(rep["visual_plan"])
    ch = load_choreography(
        rep["choreography"],
        anatomy_spec=sp.anatomy_spec,
        valid_frame_ids={f.id for f in sp.frames},
    )
    cache = json.loads(Path(rep["normal_cache"]).read_text(encoding="utf-8"))
    gy, gp_findings = evaluate_ground_plane(sp, fr)
    assert gy == rep["ground_y"]

    for rf in fr:
        d_rgba = np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
        n_rgba = np.asarray(Image.open(od / cache["frames"][rf.spec.id]["normal_png"]).convert("RGBA"), dtype=np.uint8)
        assert verify_normal_map_parity(d_rgba, n_rgba, label=f"{name}_{rf.spec.id}") == []

    anat = sp.anatomy_spec
    assert anat is not None
    limb_idxs = {anat.part_to_idx[ln] for ln in rig["ik_chains"] if ln in anat.part_to_idx}
    dark_idx = _darkest_palette_idx(rig["palette"])
    f0 = fr[0]
    n0 = _decode_normal_png(od / cache["frames"]["f0"]["normal_png"])
    c0 = f0.grid.data
    p0 = f0.m2_state.stack.comp_part
    cliffs = _measure_part_normal_cliffs(c0, p0, n0, limb_idxs)
    cont_f0 = _measure_limb_continuity(
        np.where(np.isin(p0, list(limb_idxs)), c0, -1),
        p0,
        n0,
        dark_idx,
    )
    ld_f0 = check_low_detail_large_parts(
        f0.grid,
        anatomy_spec=anat,
        layers_spec=sp.layers_spec,
        m2_state=f0.m2_state,
        visual_plan=vp,
        frame_id="f0",
        style=sp.style,
        spec_name=sp.name,
    )
    qa = evaluate_anim_qa(sp, fr, op_table=op_t, visual_plan=vp, choreo=ch)
    return {
        "rep": rep,
        "od": od,
        "sp": sp,
        "fr": fr,
        "vp": vp,
        "cache": cache,
        "gp_findings": gp_findings,
        "ld_f0": ld_f0,
        "qa": qa,
        "cliffs": cliffs,
        "cont_f0": cont_f0,
    }


@pytest.mark.skipif(not _blender_supported_on_host(), reason="Blender >= 4.2 not installed")
def test_blender_draft_rig_seamless_reduces_intra_limb_cliffs_and_honors_3tone_lineless(tmp_path: Path):
    # 1. quadruped 128x128 run (lineless, cel_bands=3, surface_detail=True): seamless vs articulated
    q_run_s_rig = init_rig25d(archetype="quadruped", canvas_size=(128, 128))
    q_run_s_rig["style_3d"] = {"cel_bands": 3, "surface_detail": True}
    q_run_a_rig = copy.deepcopy(q_run_s_rig)
    q_run_a_rig["style_3d"]["joint_shading"] = "articulated"

    q_run_s = _run_blender_rig_case(tmp_path, "quad128_run_s", q_run_s_rig, "run", frames=12, outline="lineless")
    q_run_a = _run_blender_rig_case(tmp_path, "quad128_run_a", q_run_a_rig, "run", frames=12, outline="lineless")

    assert q_run_s["cliffs"]["intra_limb_n_cliff_gt45"] <= 40, (
        f"quadruped 128 run seamless={q_run_s['cliffs']} articulated={q_run_a['cliffs']}"
    )
    assert q_run_s["cliffs"]["intra_part_n_cliff_gt45"] <= 110, (
        f"quadruped 128 run seamless={q_run_s['cliffs']} articulated={q_run_a['cliffs']}"
    )
    assert q_run_s["cliffs"]["intra_limb_n_cliff_gt45"] < q_run_a["cliffs"]["intra_limb_n_cliff_gt45"]
    assert q_run_s["cont_f0"]["interior_gt45"] <= q_run_a["cont_f0"]["interior_gt45"]

    # 2. quadruped 128x128 idle (lineless, cel_bands=3, surface_detail=True)
    q_idle_rig = init_rig25d(archetype="quadruped", canvas_size=(128, 128))
    q_idle_rig["style_3d"] = {"cel_bands": 3, "surface_detail": True}
    q_idle_s = _run_blender_rig_case(tmp_path, "quad128_idle_s", q_idle_rig, "idle", frames=12, outline="lineless")

    pal_rgb = np.array([parse_hex(hx) for hx in q_run_s_rig["palette"]], dtype=np.uint8)
    pal_lum = srgb_to_lab(pal_rgb)[:, 0]

    for label, res in (("quad128_run", q_run_s), ("quad128_idle", q_idle_s)):
        assert res["gp_findings"] == [], f"{label} ground penetration: {res['gp_findings']}"
        assert res["ld_f0"] == [], f"{label} low-detail-large-part: {res['ld_f0']}"
        codes = {f["code"] for f in res["qa"]["findings"]}
        for forbidden in ("new-part-hole", "low-detail-large-part", "ground-plane-penetration", "deform-shimmer-budget"):
            assert forbidden not in codes, f"{label} QA emitted {forbidden}: {res['qa']['findings']}"

        anat = res["sp"].anatomy_spec
        c0 = res["fr"][0].grid.data
        p0 = res["fr"][0].m2_state.stack.comp_part
        # <= 3 unique diffuse colors on foreground leg parts (and every body/limb part)
        for pname in ("fore_r", "hind_r", "fore_l", "hind_l", "torso", "head"):
            pidx = anat.part_to_idx[pname]
            pm = (c0 >= 0) & (p0 == pidx)
            assert pm.any(), f"{label} missing part {pname}"
            uniq = np.unique(c0[pm])
            assert len(uniq) <= 3, f"{label} part {pname} used >3 tones: {uniq.tolist()}"
            m = _part_detail_metrics(c0, p0, pidx)
            if m["n_int"] >= 120:
                assert m["cl_per_100"] >= 2.0, f"{label} part {pname} cl_per_100={m['cl_per_100']} < 2.0 ({m})"

        # Far limbs (fore_l/hind_l) stay darker than near limbs (fore_r/hind_r)
        near_m = (c0 >= 0) & np.isin(p0, [anat.part_to_idx["fore_r"], anat.part_to_idx["hind_r"]])
        far_m = (c0 >= 0) & np.isin(p0, [anat.part_to_idx["fore_l"], anat.part_to_idx["hind_l"]])
        assert float(pal_lum[c0[near_m]].mean()) > float(pal_lum[c0[far_m]].mean())

        # Directional lighting dominates torso and sunlit dorsal zone stays free of darkest mottling
        tm = (c0 >= 0) & (p0 == anat.part_to_idx["torso"])
        ys, _ = np.nonzero(tm)
        y_min, y_max = int(ys.min()), int(ys.max())
        y_mid = 0.5 * (y_min + y_max)
        y_q1 = y_min + 0.30 * (y_max - y_min)
        row_ys = np.arange(c0.shape[0])[:, None]
        top_m = tm & (row_ys < y_mid)
        bot_m = tm & (row_ys > y_mid)
        assert float(pal_lum[c0[top_m]].mean()) - float(pal_lum[c0[bot_m]].mean()) >= 12.0, (
            f"{label}: torso top-vs-bottom lum contrast too low"
        )
        torso_dark = int(min(np.unique(c0[tm]), key=lambda idx: float(pal_lum[idx])))
        dorsal_m = tm & (row_ys <= y_q1)
        assert float((c0[dorsal_m] == torso_dark).mean()) < 0.05, (
            f"{label}: dorsal zone mottled with darkest tone ({float((c0[dorsal_m] == torso_dark).mean()):.3f})"
        )

    # 3. quadruped 128x128 idle (lineless, cel_bands=3, cel_only=True) -> pure flat_cel <= 3 tones
    q_co_rig = init_rig25d(archetype="quadruped", canvas_size=(128, 128))
    q_co_rig["style_3d"] = {"cel_bands": 3, "cel_only": True}
    q_co = _run_blender_rig_case(tmp_path, "quad128_idle_celonly", q_co_rig, "idle", frames=12, outline="lineless")
    assert q_co["vp"]["form"]["mode"] == "flat_cel"
    anat_co = q_co["sp"].anatomy_spec
    c_co = q_co["fr"][0].grid.data
    p_co = q_co["fr"][0].m2_state.stack.comp_part
    for pname, pidx in anat_co.part_to_idx.items():
        if anat_co.parts[pname].ephemeral_vfx:
            continue
        pm = (c_co >= 0) & (p_co == pidx)
        if pm.any():
            assert len(np.unique(c_co[pm])) <= 3, f"cel_only {pname} used >3 tones"

    # 4. humanoid 64x64 attack (selective, cel_bands=4): seamless vs articulated
    h_atk_s_rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    h_atk_s_rig["style_3d"] = {"cel_bands": 4}
    h_atk_a_rig = copy.deepcopy(h_atk_s_rig)
    h_atk_a_rig["style_3d"]["joint_shading"] = "articulated"

    h_atk_s = _run_blender_rig_case(tmp_path, "hum64_atk_s", h_atk_s_rig, "attack", frames=12, outline="selective")
    h_atk_a = _run_blender_rig_case(tmp_path, "hum64_atk_a", h_atk_a_rig, "attack", frames=12, outline="selective")

    # Outer 1px rim of 3.5px 64x64 rounded tubes turns 46-56 deg/px under clean directional lighting;
    # enforce strict interior limb continuity alongside the overall reduction vs. articulated.
    assert h_atk_s["cliffs"]["intra_limb_n_cliff_gt45"] <= 28, (
        f"humanoid 64 attack seamless={h_atk_s['cliffs']} articulated={h_atk_a['cliffs']}"
    )
    assert h_atk_s["cont_f0"]["interior_gt45"] <= 10, (
        f"humanoid 64 attack interior_gt45={h_atk_s['cont_f0']}"
    )
    assert h_atk_s["cliffs"]["intra_limb_n_cliff_gt45"] < h_atk_a["cliffs"]["intra_limb_n_cliff_gt45"]
    assert h_atk_s["gp_findings"] == []
    assert "new-part-hole" not in {f["code"] for f in h_atk_s["qa"]["findings"]}


@pytest.mark.skipif(not _blender_supported_on_host(), reason="Blender >= 4.2 not installed")
def test_blender_draft_rig_extreme_fold_and_rigid_attachment_stay_clean(tmp_path: Path):
    rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    pal_rgb = np.array([parse_hex(hx) for hx in rig["palette"]], dtype=np.uint8)
    pal_lum = srgb_to_lab(pal_rgb)[:, 0]
    brightest_idx = int(np.argmax(pal_lum))

    # Sharp ~175 deg knee fold on foot_r/foot_l (target pulled tightly right up under origin)
    for kf in rig["actions"]["idle"]:
        ox_r, oy_r = rig["ik_chains"]["foot_r"]["origin"]
        kf["ik_targets"]["foot_r"] = [ox_r + 0.5, oy_r - 1.5]
        ox_l, oy_l = rig["ik_chains"]["foot_l"]["origin"]
        kf["ik_targets"]["foot_l"] = [ox_l - 0.5, oy_l - 1.5]

    rig["attachments"] = [
        {
            "id": "bright_blade",
            "mount": "hand_r",
            "shape": "blade",
            "length_px": 18.0,
            "width_px": 3.5,
            "angle_offset_deg": -25.0,
            "color_indices": [brightest_idx],
            "anchors": ["weapon_base", "weapon_tip"],
        }
    ]

    res = _run_blender_rig_case(tmp_path, "extreme_fold_blade", rig, "idle", frames=6, outline="selective")
    assert res["gp_findings"] == []
    assert "new-part-hole" not in {f["code"] for f in res["qa"]["findings"]}

    anat = res["sp"].anatomy_spec
    assert anat is not None
    hand_r_idx = anat.part_to_idx["hand_r"]
    for rf in res["fr"]:
        norm_rgba = np.asarray(
            Image.open(res["od"] / res["cache"]["frames"][rf.spec.id]["normal_png"]).convert("RGBA"),
            dtype=np.uint8,
        )
        diff_rgba = np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
        assert verify_normal_map_parity(diff_rgba, norm_rgba, label=rf.spec.id) == []

        op = rf.grid.data >= 0
        raw_n = (norm_rgba[..., :3].astype(np.float32) / 127.5) - 1.0
        assert np.isfinite(raw_n[op]).all()
        mags = np.linalg.norm(raw_n[op], axis=-1)
        assert float(mags.min()) >= 0.95 and float(mags.max()) <= 1.05, (
            f"{rf.spec.id}: |N| out of [0.95, 1.05]: min={mags.min():.3f}, max={mags.max():.3f}"
        )

    # Verify crisp weapon-vs-arm boundary on frame 0
    c0 = res["fr"][0].grid.data
    p0 = res["fr"][0].m2_state.stack.comp_part
    blade_m = (p0 == hand_r_idx) & (c0 == brightest_idx)
    arm_m = (p0 == hand_r_idx) & (c0 >= 0) & (c0 != brightest_idx)
    assert int(blade_m.sum()) >= 12, f"bright blade pixels missing: {int(blade_m.sum())}"
    assert int(arm_m.sum()) >= 10, f"arm pixels missing on hand_r: {int(arm_m.sum())}"
    assert float(pal_lum[brightest_idx]) - float(pal_lum[c0[arm_m]].mean()) >= 15.0


@pytest.mark.skipif(not _blender_supported_on_host(), reason="Blender >= 4.2 not installed")
def test_blender_continuous_limb_outward_winding_and_signed_volume():
    import subprocess
    import sys

    bl_info = bb.detect_blender()
    script_dir = str(Path(__file__).resolve().parents[1] / "src" / "pixelsmith" / "blender_scripts")
    probe = (
        "import json, math, sys\n"
        f"sys.path.insert(0, {script_dir!r})\n"
        "import bpy\n"
        "from mathutils import Vector\n"
        "import render_pixel_rig as rpr\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        "scene = bpy.context.scene\n"
        "cases = [\n"
        "    ('straight', (0.0, 0.0, 2.0), (0.0, 0.0, 1.0), (0.0, 0.0, 0.0)),\n"
        "    ('bend90', (0.0, 0.0, 2.0), (0.0, 0.0, 1.0), (1.0, 0.0, 1.0)),\n"
        "    ('fold175', (0.0, 0.0, 2.0), (0.0, 0.0, 0.0), (0.174, 0.0, 1.985)),\n"
        "]\n"
        "out = {}\n"
        "segs = 12\n"
        "for name, po, pe, pt in cases:\n"
        "    obj = rpr._build_continuous_limb_mesh(scene, f'limb_{name}', segs=segs)\n"
        "    p_o, p_e, p_t = Vector(po), Vector(pe), Vector(pt)\n"
        "    rpr._update_continuous_limb_mesh_vertices(obj, p_o, p_e, p_t, 0.22, 0.18, 0.15)\n"
        "    mesh = obj.data\n"
        "    verts = mesh.vertices\n"
        "    vol = 0.0\n"
        "    for poly in mesh.polygons:\n"
        "        vs = [verts[i].co for i in poly.vertices]\n"
        "        for k in range(1, len(vs) - 1):\n"
        "            vol += vs[0].dot(vs[k].cross(vs[k + 1])) / 6.0\n"
        "    n_rings = len(rpr._CONTINUOUS_LIMB_RING_VS)\n"
        "    ring_cs = [sum((verts[1 + ri * segs + j].co for j in range(segs)), Vector()) / float(segs) for ri in range(n_rings)]\n"
        "    t1 = (p_e - p_o).normalized()\n"
        "    t2 = (p_t - p_e).normalized()\n"
        "    side_inward = 0\n"
        "    side_total = 0\n"
        "    cap0_dots = []\n"
        "    cap1_dots = []\n"
        "    for poly in mesh.polygons:\n"
        "        c = poly.center\n"
        "        n = poly.normal\n"
        "        if len(poly.vertices) == 4:\n"
        "            ri = (min(poly.vertices) - 1) // segs\n"
        "            a, b = ring_cs[ri], ring_cs[ri + 1]\n"
        "            ab = b - a\n"
        "            u = max(0.0, min(1.0, (c - a).dot(ab) / max(1e-8, ab.length_squared)))\n"
        "            best_r = c - (a + ab * u)\n"
        "            if best_r.length > 1e-5:\n"
        "                side_total += 1\n"
        "                if n.dot(best_r) <= 0.0:\n"
        "                    side_inward += 1\n"
        "        elif 0 in poly.vertices:\n"
        "            cap0_dots.append(float(n.dot(-t1)))\n"
        "        else:\n"
        "            cap1_dots.append(float(n.dot(t2)))\n"
        "    out[name] = {\n"
        "        'vol': round(float(vol), 6),\n"
        "        'side_total': side_total,\n"
        "        'side_inward': side_inward,\n"
        "        'cap0_min_dot': round(min(cap0_dots), 4),\n"
        "        'cap1_min_dot': round(min(cap1_dots), 4),\n"
        "    }\n"
        "print('WINDING_JSON:' + json.dumps(out))\n"
    )
    argv = [
        str(bl_info["path"]),
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "1",
        "--python-expr",
        probe,
    ]
    res = subprocess.run(argv, shell=False, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, f"Blender probe failed: {res.stderr}"
    line = next(ln for ln in res.stdout.splitlines() if ln.startswith("WINDING_JSON:"))
    data = json.loads(line.split("WINDING_JSON:", 1)[1])

    for name in ("straight", "bend90", "fold175"):
        m = data[name]
        assert m["vol"] > 0.0, f"{name} inverted signed volume: {m}"
        assert m["side_total"] >= 80
        assert m["cap0_min_dot"] > 0.5, f"{name} origin cap points inward: {m}"
        assert m["cap1_min_dot"] > 0.5, f"{name} tip cap points inward: {m}"
        if name == "straight":
            assert m["side_inward"] == 0, f"straight tube had inward side polygons: {m}"
        else:
            assert m["side_inward"] == 0, f"{name} tube had inward side polygons: {m}"


def _measure_part_normal_cliffs_at_deg(
    c_grid: np.ndarray,
    p_grid: np.ndarray,
    n_grid: np.ndarray,
    part_idx: int,
    deg: float,
) -> int:
    op = (c_grid >= 0) & (p_grid == part_idx)
    cos_t = math.cos(math.radians(deg))
    total = 0
    same_h = op[:, :-1] & op[:, 1:]
    if same_h.any():
        dots_h = np.sum(n_grid[:, :-1] * n_grid[:, 1:], axis=-1)
        total += int((same_h & (dots_h < cos_t)).sum())
    same_v = op[:-1, :] & op[1:, :]
    if same_v.any():
        dots_v = np.sum(n_grid[:-1, :] * n_grid[1:, :], axis=-1)
        total += int((same_v & (dots_v < cos_t)).sum())
    return total


def _camera_34_opengl_to_world(n_gl: np.ndarray, *, yaw_deg: float = 22.0, elev_deg: float = 12.0) -> np.ndarray:
    yaw = math.radians(yaw_deg)
    elev = math.radians(elev_deg)
    right = np.array([math.cos(yaw), math.sin(yaw), 0.0], dtype=np.float32)
    up = np.array([-math.sin(elev) * math.sin(yaw), math.sin(elev) * math.cos(yaw), math.cos(elev)], dtype=np.float32)
    toward_cam = np.array(
        [math.cos(elev) * math.sin(yaw), -math.cos(elev) * math.cos(yaw), math.sin(elev)],
        dtype=np.float32,
    )
    return n_gl[..., 0:1] * right + n_gl[..., 1:2] * up + n_gl[..., 2:3] * toward_cam


@pytest.mark.skipif(not _blender_supported_on_host(), reason="Blender >= 4.2 not installed")
def test_blender_ingest_respects_joint_shading_on_blend_and_glb(tmp_path: Path):
    import subprocess

    ws = tmp_path / "ws_ingest_js"
    ws.mkdir()
    (ws / ".git").mkdir()

    blend_path = ws / "sphere_box.blend"
    glb_path = ws / "sphere_box.glb"
    make_script = ws / "make_scene.py"
    make_script.write_text(
        "import bpy, sys\n"
        "args = sys.argv[sys.argv.index('--') + 1:]\n"
        "out_blend, out_glb = args[0], args[1]\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        "bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=0.9, location=(-1.25, 0.0, 1.0))\n"
        "sph = bpy.context.active_object\n"
        "sph.name = 'OrganicTube'\n"
        "for p in sph.data.polygons:\n"
        "    p.use_smooth = False\n"
        "bpy.ops.mesh.primitive_cube_add(size=1.4, location=(1.25, 0.0, 1.0))\n"
        "box = bpy.context.active_object\n"
        "box.name = 'SharpBox'\n"
        "for p in box.data.polygons:\n"
        "    p.use_smooth = False\n"
        "bpy.ops.wm.save_as_mainfile(filepath=out_blend)\n"
        "bpy.ops.export_scene.gltf(filepath=out_glb, export_format='GLB', export_normals=True)\n",
        encoding="utf-8",
    )

    bl_info = bb.detect_blender()
    mk = subprocess.run(
        bb.build_blender_argv(bl_info["path"], make_script, [str(blend_path), str(glb_path)]),
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert mk.returncode == 0, f"failed to build ingest fixtures: {mk.stderr}"
    assert blend_path.is_file() and glb_path.is_file()

    def _run_ingest(model_p: Path, tag: str, joint_shading: str | None = None):
        od = ws / tag
        kwargs = {
            "out_dir": od,
            "size": (128, 64),
            "palette": "sweetie16",
            "frames": 1,
            "camera_view": "3/4",
            "outline": "lineless",
            "normal_maps": True,
            "normal_y_convention": "opengl",
            "workspace_root": ws,
        }
        if joint_shading is not None:
            kwargs["joint_shading"] = joint_shading
        rep = bb.ingest_blender_asset(model_p, **kwargs)
        sp = load_spec(rep["spec"], workspace_root=str(ws))
        fr = resolve_frames(sp)
        cache = json.loads(Path(rep["normal_cache"]).read_text(encoding="utf-8"))
        for rf in fr:
            d_rgba = np.asarray(rf.grid.to_image(1).convert("RGBA"), dtype=np.uint8)
            n_rgba = np.asarray(Image.open(od / cache["frames"][rf.spec.id]["normal_png"]).convert("RGBA"), dtype=np.uint8)
            assert verify_normal_map_parity(d_rgba, n_rgba, label=f"{tag}_{rf.spec.id}") == []

        f0 = fr[0]
        n0_rgba = np.asarray(Image.open(od / cache["frames"]["f0"]["normal_png"]).convert("RGBA"), dtype=np.uint8)
        n0_gl = _decode_normal_rgba_array(n0_rgba, y_convention="opengl")
        c0 = f0.grid.data
        p0 = f0.m2_state.stack.comp_part
        anat = sp.anatomy_spec
        assert anat is not None
        assert "organictube" in anat.part_to_idx and "sharpbox" in anat.part_to_idx, (
            f"{tag}: unexpected part names {anat.part_names}"
        )
        sph_idx = anat.part_to_idx["organictube"]
        box_idx = anat.part_to_idx["sharpbox"]
        # A 12x8 UV sphere has max dihedral angle 29.45 deg (max 4-neighbor pixel delta ~36.94 deg),
        # so gt45 is 0 mathematically on both modes; gt15/gt20/gt25 and flat-plateau count
        # distinguish true 3D vertex-normal smoothing from 2D post-pass blurring alone.
        sph_op = (c0 >= 0) & (p0 == sph_idx)
        sph_zero = 0
        sh_s = sph_op[:, :-1] & sph_op[:, 1:]
        if sh_s.any():
            sph_zero += int((sh_s & (np.sum(n0_gl[:, :-1] * n0_gl[:, 1:], axis=-1) > math.cos(math.radians(0.5)))).sum())
        sv_s = sph_op[:-1, :] & sph_op[1:, :]
        if sv_s.any():
            sph_zero += int((sv_s & (np.sum(n0_gl[:-1, :] * n0_gl[1:, :], axis=-1) > math.cos(math.radians(0.5)))).sum())
        sph_gt15 = _measure_part_normal_cliffs_at_deg(c0, p0, n0_gl, sph_idx, 15.0)
        sph_gt20 = _measure_part_normal_cliffs_at_deg(c0, p0, n0_gl, sph_idx, 20.0)
        sph_gt25 = _measure_part_normal_cliffs_at_deg(c0, p0, n0_gl, sph_idx, 25.0)
        sph_gt45 = _measure_part_normal_cliffs(
            np.where(p0 == sph_idx, c0, -1),
            p0,
            n0_gl,
            {sph_idx},
        )["intra_part_n_cliff_gt45"]

        box_mask = (c0 >= 0) & (p0 == box_idx)
        assert int(box_mask.sum()) >= 120, f"{tag}: SharpBox too small ({int(box_mask.sum())}px)"
        box_world_n = _camera_34_opengl_to_world(n0_gl[box_mask])
        box_max_axis = np.max(np.abs(box_world_n), axis=-1)
        box_cliffs = _measure_part_normal_cliffs(
            np.where(p0 == box_idx, c0, -1),
            p0,
            n0_gl,
            {box_idx},
        )["intra_part_n_cliff_gt45"]
        return {
            "n0_rgba": n0_rgba,
            "sph_zero": sph_zero,
            "sph_gt15": sph_gt15,
            "sph_gt20": sph_gt20,
            "sph_gt25": sph_gt25,
            "sph_gt45": sph_gt45,
            "box_cliffs": box_cliffs,
            "box_min_axis": float(np.min(box_max_axis)),
            "box_world_n": box_world_n,
        }

    for fmt, model_p in (("blend", blend_path), ("glb", glb_path)):
        res_def = _run_ingest(model_p, f"{fmt}_default", joint_shading=None)
        res_s = _run_ingest(model_p, f"{fmt}_seamless", joint_shading="seamless")
        res_a = _run_ingest(model_p, f"{fmt}_articulated", joint_shading="articulated")

        # Omitted arg defaults to "seamless"
        assert np.array_equal(res_def["n0_rgba"], res_s["n0_rgba"]), f"{fmt}: default != seamless normals"

        # Seamless substantially reduces OrganicTube normal faceting vs articulated
        # AND removes flat polygonal facet plateaus (proving 3D normal smoothing ran, not just 2D blur).
        assert res_a["sph_gt20"] > 0 and res_a["sph_gt25"] > 0, (
            f"{fmt}: expected flat-shaded OrganicTube facet steps under articulated "
            f"(gt20={res_a['sph_gt20']}, gt25={res_a['sph_gt25']})"
        )
        assert res_s["sph_gt45"] == 0, f"{fmt}: unexpected >45 deg normal cliff on smooth sphere ({res_s['sph_gt45']})"
        assert res_s["sph_gt20"] < 0.45 * res_a["sph_gt20"], (
            f"{fmt}: seamless gt20={res_s['sph_gt20']} >= 0.45 * articulated {res_a['sph_gt20']}"
        )
        assert res_s["sph_gt25"] < 0.45 * res_a["sph_gt25"], (
            f"{fmt}: seamless gt25={res_s['sph_gt25']} >= 0.45 * articulated {res_a['sph_gt25']}"
        )
        assert res_s["sph_gt15"] <= 20, (
            f"{fmt}: OrganicTube still faceted under seamless (gt15={res_s['sph_gt15']}, zero={res_s['sph_zero']})"
        )
        assert res_s["sph_zero"] < 200, (
            f"{fmt}: OrganicTube retained flat facet plateaus under seamless (zero={res_s['sph_zero']})"
        )

        # SharpBox preserves crisp 90 deg flat face normals aligned to world axes
        assert res_s["box_min_axis"] >= 0.96, (
            f"{fmt}: SharpBox face normals blurred off axis (min max|n|={res_s['box_min_axis']:.4f})"
        )
        assert res_s["box_cliffs"] >= 10, (
            f"{fmt}: SharpBox lost crisp 90 deg corner cliffs ({res_s['box_cliffs']})"
        )


@pytest.mark.skipif(not _blender_supported_on_host(), reason="Blender >= 4.2 not installed")
def test_blender_ingest_smoothing_shape_keys_guard_and_shared_mesh_dedup():
    import subprocess

    bl_info = bb.detect_blender()
    script_dir = str(Path(__file__).resolve().parents[1] / "src" / "pixelsmith" / "blender_scripts")
    probe = (
        "import json, sys, bmesh, bpy\n"
        f"sys.path.insert(0, {script_dir!r})\n"
        "import render_pixel_rig as rpr\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        "scene = bpy.context.scene\n"
        "# 1. Shape-key mesh with unwelded duplicate verts must NOT be welded\n"
        "bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=6, radius=1.0)\n"
        "sk_obj = bpy.context.active_object\n"
        "sk_me = sk_obj.data\n"
        "bm = bmesh.new()\n"
        "bm.from_mesh(sk_me)\n"
        "bmesh.ops.split_edges(bm, edges=list(bm.edges))\n"
        "bm.to_mesh(sk_me)\n"
        "bm.free()\n"
        "sk_obj.shape_key_add(name='Basis')\n"
        "sk_def = sk_obj.shape_key_add(name='Blink')\n"
        "sk_def.data[0].co.z += 0.2\n"
        "verts_before = len(sk_me.vertices)\n"
        "kb_before = [len(kb.data) for kb in sk_me.shape_keys.key_blocks]\n"
        "rd_orig = bmesh.ops.remove_doubles\n"
        "rd_calls = {'sk': 0, 'sh': 0}\n"
        "def _spy_sk(*a, **kw):\n"
        "    rd_calls['sk'] += 1\n"
        "    return rd_orig(*a, **kw)\n"
        "def _spy_sh(*a, **kw):\n"
        "    rd_calls['sh'] += 1\n"
        "    return rd_orig(*a, **kw)\n"
        "bmesh.ops.remove_doubles = _spy_sk\n"
        "rpr._apply_ingest_seamless_smoothing([sk_obj], 55.0)\n"
        "verts_after = len(sk_me.vertices)\n"
        "kb_after = [len(kb.data) for kb in sk_me.shape_keys.key_blocks]\n"
        "blink_dz = round(float(sk_me.shape_keys.key_blocks['Blink'].data[0].co.z - sk_me.shape_keys.key_blocks['Basis'].data[0].co.z), 4)\n"
        "# 2. Shared mesh datablock with split verts & custom_normal processed exactly once\n"
        "bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=1.0)\n"
        "sh_a = bpy.context.active_object\n"
        "sh_me = sh_a.data\n"
        "sh_b = bpy.data.objects.new('SharedB', sh_me)\n"
        "scene.collection.objects.link(sh_b)\n"
        "bm2 = bmesh.new()\n"
        "bm2.from_mesh(sh_me)\n"
        "bmesh.ops.split_edges(bm2, edges=list(bm2.edges))\n"
        "bm2.to_mesh(sh_me)\n"
        "bm2.free()\n"
        "sh_me.normals_split_custom_set([(0.0, 0.0, 1.0)] * len(sh_me.loops))\n"
        "sh_verts_split = len(sh_me.vertices)\n"
        "has_cn_before = 'custom_normal' in sh_me.attributes\n"
        "has_cn_prop_before = bool(sh_me.has_custom_normals)\n"
        "bmesh.ops.remove_doubles = _spy_sh\n"
        "rpr._apply_ingest_seamless_smoothing([sh_a, sh_b], 55.0)\n"
        "bmesh.ops.remove_doubles = rd_orig\n"
        "has_cn_after = 'custom_normal' in sh_me.attributes\n"
        "has_cn_prop_after = bool(sh_me.has_custom_normals)\n"
        "sh_verts_after = len(sh_me.vertices)\n"
        "out = {\n"
        "    'sk_verts_before': verts_before,\n"
        "    'sk_verts_after': verts_after,\n"
        "    'kb_before': kb_before,\n"
        "    'kb_after': kb_after,\n"
        "    'blink_dz': blink_dz,\n"
        "    'has_cn_before': has_cn_before,\n"
        "    'has_cn_after': has_cn_after,\n"
        "    'has_cn_prop_before': has_cn_prop_before,\n"
        "    'has_cn_prop_after': has_cn_prop_after,\n"
        "    'sh_verts_split': sh_verts_split,\n"
        "    'sh_verts_after': sh_verts_after,\n"
        "    'rd_calls': rd_calls,\n"
        "}\n"
        "print('GUARD_JSON:' + json.dumps(out))\n"
    )
    argv = [
        str(bl_info["path"]),
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "1",
        "--python-expr",
        probe,
    ]
    res = subprocess.run(argv, shell=False, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, f"Blender guard probe failed: {res.stderr}\n{res.stdout}"
    line = next(ln for ln in res.stdout.splitlines() if ln.startswith("GUARD_JSON:"))
    data = json.loads(line.split("GUARD_JSON:", 1)[1])

    assert data["rd_calls"] == {"sk": 0, "sh": 1}
    assert data["sk_verts_after"] == data["sk_verts_before"]
    assert data["kb_after"] == data["kb_before"]
    assert abs(data["blink_dz"] - 0.2) < 1e-3
    assert data["has_cn_before"] is True
    assert data["has_cn_after"] is False
    assert data["has_cn_prop_before"] is True
    assert data["has_cn_prop_after"] is False
    assert data["sh_verts_after"] < data["sh_verts_split"]


def test_skill_references_document_seamless_joint_shading_rules():
    from conftest import ROOT
    from test_prompts import bad_commands

    refs_dir = ROOT / "skills" / "pixelsmith" / "references"
    ref_names = (
        "mode-hybrid-3d-2d.md",
        "palette-and-shading.md",
        "pixel-art-failure-modes.md",
    )
    for name in ref_names:
        doc = (refs_dir / name).read_text(encoding="utf-8")
        low = doc.lower()
        assert "joint_shading" in doc, f"{name} missing joint_shading"
        assert '"seamless"' in doc and "default" in low, f"{name} missing default \"seamless\""
        assert '"articulated"' in doc, f"{name} missing \"articulated\" opt-out"
        assert "--joint-shading" in doc, f"{name} missing --joint-shading CLI flag"
        assert "welded" in low and "smooth" in low and ("limb" in low or "tube" in low), (
            f"{name} missing welded smooth limb tube rule"
        )
        assert "sphere cap" in low and ("fresnel" in low or "layerweight" in low or "cuff" in low), (
            f"{name} missing no sphere caps / Fresnel cuffs rule"
        )
        assert ("near" in low and "far" in low) and ("material" in low or "attachment" in low), (
            f"{name} missing near-vs-far & distinct-material separation rule"
        )

    all_modified_docs = [
        *(refs_dir / name for name in ref_names),
        ROOT / "README.md",
        ROOT / "CHANGELOG.md",
        ROOT / "prompts" / "context.md",
    ]
    for path in all_modified_docs:
        assert path.is_file(), f"missing doc {path}"
        assert bad_commands(path.read_text(encoding="utf-8")) == [], f"bad CLI command in {path.name}"

