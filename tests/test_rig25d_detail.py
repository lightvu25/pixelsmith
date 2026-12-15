"""Tests for Task 2: vectorized rig25d UV-locked surface detail, depth AO, rim lighting, analytic normals, and slime surface class."""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.normal_map import verify_normal_map_parity
from pixelsmith.rig25d import (
    SURFACE_DETAIL_PRESETS,
    Rig25DError,
    draft_rig25d_animation,
    init_rig25d,
    validate_rig25d,
)
from pixelsmith.visual_plan import load_visual_plan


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


def test_surface_detail_schema_validation_closed_keys_and_presets():
    assert set(SURFACE_DETAIL_PRESETS) == {
        "auto",
        "armored",
        "organic_muscle",
        "cloth_draped",
        "chitin_plates",
        "slime_translucent",
        "none",
    }
    rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rig["surface_detail"] = {
        "preset": "armored",
        "ao_strength": 0.30,
        "rim_highlight": True,
        "uv_lock": True,
        "part_overrides": {"torso": {"preset": "chitin_plates"}},
    }
    rep = validate_rig25d(rig)
    assert rep["ik_ok"] is True

    bad_preset = copy.deepcopy(rig)
    bad_preset["surface_detail"]["preset"] = "chrome_invalid"
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_preset)

    bad_key = copy.deepcopy(rig)
    bad_key["surface_detail"]["extra_unknown"] = 1
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_key)

    bad_ao = copy.deepcopy(rig)
    bad_ao["surface_detail"]["ao_strength"] = 1.5
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_ao)


@pytest.mark.parametrize("size", [(64, 64), (128, 128)])
def test_rig25d_surface_detail_eliminates_flat_slabs_at_64_and_128_and_stays_fast(tmp_path: Path, size):
    ws = tmp_path / f"ws_{size[0]}"
    ws.mkdir()
    (ws / ".git").mkdir()

    # Regression proof: preset="none" produces low-detail flat slabs on humanoid.attack
    rig_flat = init_rig25d(archetype="humanoid", canvas_size=size)
    rig_flat["surface_detail"] = {"preset": "none", "ao_strength": 0.0, "rim_highlight": False, "uv_lock": False}
    rp_flat = ws / "flat.json"
    rp_flat.write_text(json.dumps(rig_flat), encoding="utf-8")
    od_flat = ws / "flat_out"
    draft_rig25d_animation(rp_flat, action="attack", out_dir=od_flat, frames=12)
    sp_flat = load_spec(str(od_flat / "spec.json"), workspace_root=str(ws))
    fr_flat = resolve_frames(sp_flat)
    anat_flat = sp_flat.anatomy_spec
    assert anat_flat is not None
    flat_bad = []
    for pname, pidx in anat_flat.part_to_idx.items():
        if anat_flat.parts[pname].ephemeral_vfx:
            continue
        m = _part_detail_metrics(fr_flat[0].grid.data, fr_flat[0].m2_state.stack.comp_part, pidx)
        if _fails_low_detail(m):
            flat_bad.append((pname, m))
    assert flat_bad, f"expected preset='none' at {size} to fail low-detail check (regression proof)"

    # Positive + speed test: default preset="auto" clears low-detail check on EVERY large part in < 5s
    for arch, act in (("humanoid", "attack"), ("quadruped", "run")):
        rig = init_rig25d(archetype=arch, canvas_size=size)
        rp = ws / f"{arch}.json"
        rp.write_text(json.dumps(rig), encoding="utf-8")
        od = ws / f"{arch}_{act}"
        t0 = time.perf_counter()
        draft_rig25d_animation(rp, action=act, out_dir=od, frames=12)
        elapsed = time.perf_counter() - t0
        assert elapsed < 5.0, f"{arch}.{act} at {size} took {elapsed:.2f}s >= 5.0s"

        sp = load_spec(str(od / "spec.json"), workspace_root=str(ws))
        fr = resolve_frames(sp)
        anat = sp.anatomy_spec
        assert anat is not None
        for pname, pidx in anat.part_to_idx.items():
            if anat.parts[pname].ephemeral_vfx:
                continue
            m = _part_detail_metrics(fr[0].grid.data, fr[0].m2_state.stack.comp_part, pidx)
            assert not _fails_low_detail(m), f"{arch}.{act} at {size} part {pname!r} failed low-detail: {m}"


def test_rig25d_analytic_normals_and_cache_keyed_by_frame_id(tmp_path: Path):
    ws = tmp_path / "ws_norm"
    ws.mkdir()
    (ws / ".git").mkdir()

    rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rp = ws / "hero.json"
    rp.write_text(json.dumps(rig), encoding="utf-8")
    od = ws / "attack_norm"
    rep = draft_rig25d_animation(rp, action="attack", out_dir=od, frames=12, normal_maps=True)

    spec_raw = json.loads((od / "spec.json").read_text(encoding="utf-8"))
    assert spec_raw.get("normal_maps") is True
    assert spec_raw.get("normal_y_convention") == "opengl"
    assert "normal_cache" in rep and Path(rep["normal_cache"]).is_file()

    cache = json.loads((od / "normals" / "normal_cache.json").read_text(encoding="utf-8"))
    assert cache["schema"] == "pixelsmith-normal-cache/1"
    assert "f0" in cache["frames"] and "f11" in cache["frames"]

    sp = load_spec(str(od / "spec.json"), workspace_root=str(ws))
    fr = resolve_frames(sp)
    for rf in fr:
        entry = cache["frames"][rf.spec.id]
        np_path = od / entry["normal_png"]
        assert np_path.is_file()
        diff_rgba = np.asarray(rf.grid.to_image(1), dtype=np.uint8)
        norm_rgba = np.asarray(Image.open(np_path).convert("RGBA"), dtype=np.uint8)
        assert verify_normal_map_parity(diff_rgba, norm_rgba, label=rf.spec.id) == []

    # Verify non-trivial 3D normal variation on f0
    n0 = np.asarray(Image.open(od / cache["frames"]["f0"]["normal_png"]).convert("RGBA"), dtype=np.uint8)
    op = n0[..., 3] == 255
    assert int(n0[op, 0].max()) - int(n0[op, 0].min()) >= 60
    assert int(n0[op, 1].max()) - int(n0[op, 1].min()) >= 60


def test_rig25d_slime_blob_assigns_slime_surface_class(tmp_path: Path):
    ws = tmp_path / "ws_slime"
    ws.mkdir()
    (ws / ".git").mkdir()

    rig = init_rig25d(archetype="slime_blob", canvas_size=(64, 64))
    rp = ws / "slime.json"
    rp.write_text(json.dumps(rig), encoding="utf-8")
    od = ws / "slime_walk"
    draft_rig25d_animation(rp, action="walk", out_dir=od, frames=12)

    vp = load_visual_plan(od / "visual_plan.json", workspace_root=str(ws))
    for k in ("torso", "head", "limb"):
        assert vp["materials"][k]["surface_class"] == "slime"
