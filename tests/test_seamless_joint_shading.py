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
