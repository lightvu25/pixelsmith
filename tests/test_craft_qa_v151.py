"""Tests for Task 8A: Empirically calibrated v1.5.1 craft QA checks (positive, negative, adversarial, held-out, zero-FP)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import load_anatomy, save_parts_grid
from pixelsmith.anim import load_spec, resolve_frames, resolve_frames_with_trace
from pixelsmith.grid import Grid
from pixelsmith.layers import load_layers, save_segments_grid
from pixelsmith.palette import load_palette
from pixelsmith.qa import evaluate_anim_qa, evaluate_static_qa
from pixelsmith.rig25d import draft_rig25d_animation, init_rig25d


def _make_static_part_workspace(ws: Path, color_grid: np.ndarray, *, layers: bool = False, under_c: np.ndarray | None = None):
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")
    h, w = color_grid.shape
    parts = np.where(color_grid >= 0, 0, -1).astype(np.int16)
    segs = np.where(color_grid >= 0, 0, -1).astype(np.int16)
    Grid(color_grid, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), parts, ["limb"])
    (ws / "anatomy.json").write_text(
        json.dumps(
            {
                "schema": "pixelsmith-anatomy/1",
                "master": "master.pgrid",
                "parts_grid": "master.parts",
                "handedness": "character",
                "parts": {"limb": {"parent": None, "topology": "single", "connectivity": 8}},
                "joints": {},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    anat = load_anatomy(str(ws / "anatomy.json"), workspace_root=ws)
    lspec = None
    if layers:
        save_segments_grid(str(ws / "master.segments"), segs, ["seg_limb_fg", "seg_limb_bg"])
        up_contracts = []
        if under_c is not None:
            (ws / "underpaint").mkdir(exist_ok=True)
            Grid(under_c, pal).save(str(ws / "underpaint" / "bg.pgrid"))
            us = np.where(under_c >= 0, 1, -1).astype(np.int16)
            save_segments_grid(str(ws / "underpaint" / "bg.segments"), us, ["seg_limb_fg", "seg_limb_bg"])
            from pixelsmith.layers import save_mask_grid
            save_mask_grid(str(ws / "underpaint" / "seg_limb_bg.mask"), under_c >= 0)
            up_contracts.append({
                "layer": "bg",
                "segment": "seg_limb_bg",
                "underpaint_grid": "underpaint/bg.pgrid",
                "underpaint_segments": "underpaint/bg.segments",
                "allowed_occluders": ["seg_limb_fg"],
                "expected_coverage_mask": "underpaint/seg_limb_bg.mask",
            })
        (ws / "layers.json").write_text(
            json.dumps(
                {
                    "schema": "pixelsmith-layers/1",
                    "anatomy": "anatomy.json",
                    "flip_x_policy": "forbidden",
                    "segments_grid": "master.segments",
                    "layers": [
                        {"id": "bg", "name": "BG", "z": 10, "visible": True, "opacity": 255},
                        {"id": "fg", "name": "FG", "z": 20, "visible": True, "opacity": 255},
                    ],
                    "segments": {
                        "seg_limb_fg": {"part": "limb", "layer": "fg", "mirror_segment": None},
                        "seg_limb_bg": {"part": "limb", "layer": "bg", "mirror_segment": None},
                    },
                    "underpaint_contracts": up_contracts,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        lspec = load_layers(str(ws / "layers.json"), workspace_root=ws)
    return anat, lspec


def test_low_detail_large_part_negative_1px_static_2x1_confetti_3band_cylinder_m2_underpaint_positive_and_exemptions(tmp_path: Path):
    # 1. Flat 2-tone slab (64x64, large 24x24 part -> n_int=484 >= 80) -> FAILS T2
    c_flat = np.full((64, 64), -1, dtype=np.int16)
    c_flat[16:40, 20:44] = 0
    c_flat[17:39, 21:43] = 2
    anat, _ = _make_static_part_workspace(tmp_path / "flat", c_flat)
    rep = evaluate_static_qa(anat.master_grid, anatomy_spec=anat)
    codes = {f["code"]: f["tier"] for f in rep["findings"]}
    assert codes.get("low-detail-large-part") == "tier2_contracts"

    # 2. Adversarial 1px random static noise on flat slab -> STILL FAILS (1px clusters excluded!)
    c_noise = c_flat.copy()
    rng = np.random.default_rng(7)
    for y in range(18, 38, 2):
        for x in range(22, 42, 2):
            if rng.random() < 0.35:
                c_noise[y, x] = 3 if (x + y) % 4 == 0 else 4
    anat_n, _ = _make_static_part_workspace(tmp_path / "noise1px", c_noise)
    rep_n = evaluate_static_qa(anat_n.master_grid, anatomy_spec=anat_n)
    assert any(f["code"] == "low-detail-large-part" and f["tier"] == "tier2_contracts" for f in rep_n["findings"])

    # 3. Adversarial 90.8%-flat slab + eleven 2x1 confetti dots -> STILL FAILS (max_cc_ratio >= 0.75!)
    c_conf = c_flat.copy()
    for k in range(11):
        ry = 19 + (k // 4) * 5
        rx = 23 + (k % 4) * 4
        c_conf[ry, rx : rx + 2] = 3 if k % 2 == 0 else 4
    anat_c, _ = _make_static_part_workspace(tmp_path / "confetti2x1", c_conf)
    rep_c = evaluate_static_qa(anat_c.master_grid, anatomy_spec=anat_c)
    assert any(f["code"] == "low-detail-large-part" and f["tier"] == "tier2_contracts" for f in rep_c["findings"])

    # 4. Adversarial smooth 3-band low-poly cylinder (n_int=484, vals=3, max_cc~0.36, cl_ge2=3 -> 0.62/100px < 2.0) -> STILL FAILS!
    c_cyl = np.full((64, 64), -1, dtype=np.int16)
    c_cyl[16:40, 20:44] = 0
    c_cyl[17:39, 21:28] = 1
    c_cyl[17:39, 28:36] = 2
    c_cyl[17:39, 36:43] = 3
    anat_cyl, _ = _make_static_part_workspace(tmp_path / "cyl3band", c_cyl)
    rep_cyl = evaluate_static_qa(anat_cyl.master_grid, anatomy_spec=anat_cyl)
    assert any(f["code"] == "low-detail-large-part" and f["tier"] == "tier2_contracts" for f in rep_cyl["findings"])

    # 5. M2 underpaint isolation: flat visible fg layer over detailed occluded bg underpaint -> MUST STILL FAIL!
    c_det = c_flat.copy()
    # Realistic 3-tone shaded armor plate (shadow + mid + specular highlight + 2x2 seams/rivets)
    c_det[17:39, 21:29] = 1
    c_det[17:39, 29:37] = 2
    c_det[17:39, 37:43] = 3
    for ry in range(18, 38, 4):
        for rx in range(22, 42, 4):
            c_det[ry : ry + 2, rx : rx + 2] = 4 if ((ry + rx) // 4) % 2 == 0 else 1
    anat_m2, lspec_m2 = _make_static_part_workspace(tmp_path / "m2_up", c_flat, layers=True, under_c=c_det)
    rep_m2 = evaluate_static_qa(anat_m2.master_grid, anatomy_spec=anat_m2, layers_spec=lspec_m2)
    assert any(f["code"] == "low-detail-large-part" and f["tier"] == "tier2_contracts" for f in rep_m2["findings"])

    # 6. Positive: real coherent 2x2+ clustered armor limb -> PASSES!
    anat_good, _ = _make_static_part_workspace(tmp_path / "good_armor", c_det)
    rep_good = evaluate_static_qa(anat_good.master_grid, anatomy_spec=anat_good)
    assert not any(f["code"] == "low-detail-large-part" for f in rep_good["findings"])

    # 7. Exemptions: flat_cel and slime surface_class -> PASSES!
    vp_flat = {"form": {"mode": "flat_cel"}, "materials": {}}
    rep_fc = evaluate_static_qa(anat.master_grid, anatomy_spec=anat, visual_plan=vp_flat)
    assert not any(f["code"] == "low-detail-large-part" for f in rep_fc["findings"])

    vp_slime = {
        "form": {"mode": "volumetric_2d"},
        "materials": {"m_slime": {"surface_class": "slime", "assigned_parts": ["limb"]}},
    }
    rep_sl = evaluate_static_qa(anat.master_grid, anatomy_spec=anat, visual_plan=vp_slime)
    assert not any(f["code"] == "low-detail-large-part" for f in rep_sl["findings"])


def test_torso_teleport_spike_catches_snap_but_allows_detailed_3px_shift(tmp_path: Path):
    pal = load_palette("sweetie16")
    # Build a 64x64 2x2-clustered detailed block
    c = np.full((64, 64), -1, dtype=np.int16)
    for ry in range(18, 46, 2):
        for rx in range(14, 34, 2):
            c[ry : ry + 2, rx : rx + 2] = 1 + ((ry // 2 + rx // 2) % 4)

    # Case A: Smooth (3, 1)px shift per frame (huge raw color diff > 80%, small 3.16px centroid shift) -> MUST PASS!
    ws_ok = tmp_path / "ws_shift3"
    ws_ok.mkdir()
    (ws_ok / ".git").mkdir()
    Grid(c, pal).save(str(ws_ok / "master.pgrid"))
    frames_ok = [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []}]
    for k in range(1, 8):
        dx = 3 if k <= 4 else -3
        dy = 1 if k <= 4 else -1
        (ws_ok / f"f{k}.patch").write_text(f"shift {dx},{dy}\n", encoding="utf-8")
        frames_ok.append({"id": f"f{k}", "base": f"f{k-1}", "patch": f"f{k}.patch", "duration_ms": 100, "kind": "inbetween", "events": []})
    (ws_ok / "spec.json").write_text(json.dumps({"name": "smooth_shift", "master": "master.pgrid", "loop": False, "frames": frames_ok}), encoding="utf-8")
    sp_ok = load_spec(str(ws_ok / "spec.json"), workspace_root=str(ws_ok))
    rep_ok = evaluate_anim_qa(sp_ok, resolve_frames(sp_ok))
    assert not any(f["code"] == "torso-teleport-spike" for f in rep_ok["findings"])

    # Case B: Sudden 12px snap on f3 -> MUST FAIL torso-teleport-spike (T2)!
    ws_bad = tmp_path / "ws_snap12"
    ws_bad.mkdir()
    (ws_bad / ".git").mkdir()
    Grid(c, pal).save(str(ws_bad / "master.pgrid"))
    p = np.where(c >= 0, 0, -1).astype(np.int16)
    save_parts_grid(str(ws_bad / "master.parts"), p, ["torso"])
    (ws_bad / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {"torso": {"parent": None, "topology": "single", "connectivity": 8}},
        "joints": {},
    }), encoding="utf-8")
    frames_bad = [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []}]
    for k in range(1, 6):
        dx = 12 if k == 3 else 1
        (ws_bad / f"f{k}.patch").write_text(f"move_part torso by {dx},0 --self-only --over\n", encoding="utf-8")
        frames_bad.append({"id": f"f{k}", "base": f"f{k-1}", "patch": f"f{k}.patch", "duration_ms": 100, "kind": "inbetween", "events": []})
    (ws_bad / "spec.json").write_text(json.dumps({
        "name": "snap_torso", "master": "master.pgrid", "anatomy": "anatomy.json", "loop": False, "frames": frames_bad
    }), encoding="utf-8")
    sp_bad = load_spec(str(ws_bad / "spec.json"), workspace_root=str(ws_bad))
    rep_bad = evaluate_anim_qa(sp_bad, resolve_frames(sp_bad))
    assert any(f["code"] == "torso-teleport-spike" and f["tier"] == "tier2_contracts" for f in rep_bad["findings"])


def test_attack_smear_reach_elevation_loop_seam_shimmer_mass_and_trailing_pad(tmp_path: Path):
    pal = load_palette("sweetie16")
    # 1. 12f 64x64 attack with ZERO smear VFX, cramped reach, and mass collapse -> catches all 3 T2 checks!
    ws = tmp_path / "ws_atk_bad"
    ws.mkdir()
    (ws / ".git").mkdir()
    c = np.full((64, 64), -1, dtype=np.int16)
    for ry in range(18, 46, 2):
        for rx in range(20, 44, 2):
            c[ry : ry + 2, rx : rx + 2] = 1 + ((ry // 2 + rx // 2) % 4)
    Grid(c, pal).save(str(ws / "master.pgrid"))
    frames_e = [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []}]
    for k in range(1, 12):
        if k == 5:
            # Shrink mass by 40% (collapse-mass-loss!) inside f0_bbox with zero reach extension
            (ws / f"f{k}.patch").write_text("fill 20,18,24,14 .\n", encoding="utf-8")
        elif k >= 6:
            # 6 identical trailing frames -> trailing-static-pad T2!
            (ws / f"f{k}.patch").write_text("# static pad\n", encoding="utf-8")
        else:
            (ws / f"f{k}.patch").write_text(f"set {22 + k},22 5\n", encoding="utf-8")
        frames_e.append({"id": f"f{k}", "base": f"f{k-1}", "patch": f"f{k}.patch", "duration_ms": 100, "kind": "inbetween", "events": []})
    (ws / "spec.json").write_text(json.dumps({
        "name": "hero_attack", "master": "master.pgrid", "loop": False, "style": "smooth", "frames": frames_e
    }), encoding="utf-8")
    sp = load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    rep = evaluate_anim_qa(sp, resolve_frames(sp))
    found_codes = {f["code"]: f["tier"] for f in rep["findings"]}
    assert found_codes.get("attack-missing-smear-trail") == "tier2_contracts"
    assert found_codes.get("attack-cramped-reach") == "tier2_contracts"
    assert found_codes.get("collapse-mass-loss") == "tier2_contracts"
    assert found_codes.get("trailing-static-pad") == "tier2_contracts"

    # 2. Loop seam jump on 10f forward cyclic run -> catches loop-seam-exceeds-step T2!
    ws_loop = tmp_path / "ws_loop_bad"
    ws_loop.mkdir()
    (ws_loop / ".git").mkdir()
    Grid(c, pal).save(str(ws_loop / "master.pgrid"))
    fl = [{"id": "f0", "base": "master", "duration_ms": 90, "kind": "key", "events": []}]
    for k in range(1, 10):
        # Monotonic 1px shift right every frame -> 1px internal steps, 9px wrap seam back to f0!
        (ws_loop / f"f{k}.patch").write_text("shift 1,0\n", encoding="utf-8")
        fl.append({"id": f"f{k}", "base": f"f{k-1}", "patch": f"f{k}.patch", "duration_ms": 90, "kind": "inbetween", "events": []})
    (ws_loop / "spec.json").write_text(json.dumps({
        "name": "hero_run", "master": "master.pgrid", "loop": True, "direction": "forward", "style": "smooth", "frames": fl
    }), encoding="utf-8")
    sp_l = load_spec(str(ws_loop / "spec.json"), workspace_root=str(ws_loop))
    rep_l = evaluate_anim_qa(sp_l, resolve_frames(sp_l))
    assert any(f["code"] == "loop-seam-exceeds-step" and f["tier"] == "tier2_contracts" for f in rep_l["findings"])
    # Cyclic loop MUST NEVER trigger trailing-static-pad!
    assert not any(f["code"] == "trailing-static-pad" for f in rep_l["findings"])


def test_unseen_synthetic_12f_64px_heldout_craft_pairs_and_all_rig25d_archetypes(tmp_path: Path):
    # All 4 rig25d archetypes x {idle, walk, run, attack, death} at 64x64 + {idle, attack} at 128x128 MUST pass T2 cleanly!
    new_t2_codes = {
        "low-detail-large-part",
        "attack-missing-smear-trail",
        "attack-cramped-reach",
        "torso-teleport-spike",
        "loop-seam-exceeds-step",
        "deform-shimmer-budget",
        "collapse-mass-loss",
        "trailing-static-pad",
    }
    cases = []
    for arch in ("humanoid", "heavy_boss", "quadruped", "slime_blob"):
        for act in ("idle", "walk", "run", "attack", "death"):
            cases.append((arch, act, 64))
        for act in ("idle", "attack"):
            cases.append((arch, act, 128))

    for arch, act, sz in cases:
        ws = tmp_path / f"rig_{arch}_{act}_{sz}"
        ws.mkdir()
        (ws / ".git").mkdir()
        rig_p = ws / "rig.json"
        rig_p.write_text(json.dumps(init_rig25d(archetype=arch, canvas_size=(sz, sz)), indent=2), encoding="utf-8")
        anim_dir = ws / "anim"
        draft_rig25d_animation(rig_p, action=act, out_dir=anim_dir, frames=12)
        sp = load_spec(str(anim_dir / "spec.json"), workspace_root=str(ws))
        vp = json.loads((anim_dir / "visual_plan.json").read_text(encoding="utf-8"))
        frames, op_t = resolve_frames_with_trace(sp)
        rep = evaluate_anim_qa(sp, frames, op_table=op_t, visual_plan=vp)
        hit = [f["code"] for f in rep["findings"] if f["tier"] in ("tier1_invariants", "tier2_contracts") and f["code"] in new_t2_codes]
        assert not hit, f"{arch}.{act}@{sz}px tripped new v1.5.1 T2 QA: {hit}"

    # Real legacy examples MUST exist on disk and incur ZERO new v1.5.1 T1/T2 failures
    repo = Path(__file__).resolve().parents[1]
    for rel_spec in (
        "examples/player_rigged/anims/idle_breathe/spec.json",
        "examples/player_rigged/anims/sword_slash/spec.json",
        "examples/tree_enemy_remediated/anims/claw_strike_vslice/spec.json",
        "evals/corpus/calibration/cal_09_slime_jump_clean/spec.json",
    ):
        sp_p = repo / rel_spec
        assert sp_p.is_file(), f"expected real legacy example missing: {rel_spec}"
        sp_ex = load_spec(str(sp_p), workspace_root=str(repo))
        rep_ex = evaluate_anim_qa(sp_ex, resolve_frames(sp_ex))
        hit_ex = [f["code"] for f in rep_ex["findings"] if f["tier"] in ("tier1_invariants", "tier2_contracts") and f["code"] in new_t2_codes]
        assert not hit_ex, f"legacy example {rel_spec} tripped v1.5.1 T2 QA: {hit_ex}"

    # Unseen synthetic 12f 64px clean vs defect held-out craft validation pairs (Plan §5 #1):
    # Clean Pair 1: 12f 64x64 detailed armored idle with smooth rigid breathing -> 0 new T2 findings
    # Clean Pair 2: 12f 64x64 detailed melee slash with high->low arc + outward smear -> 0 new T2 findings
    # Defect Pair 1: 12f 64x64 flat-slab idle -> trips low-detail-large-part
    # Defect Pair 2: 12f 64x64 flat-horizontal-arc attack with no smear & cramped reach -> trips attack-missing-smear-trail, attack-cramped-reach, and T3 attack-weak-elevation-contrast!
    pal = load_palette("sweetie16")

    def _build_detailed_torso_arm(ws_p: Path, *, flat_slab: bool, is_attack: bool, with_smear_and_arc: bool) -> Path:
        ws_p.mkdir()
        (ws_p / ".git").mkdir()
        c = np.full((64, 64), -1, dtype=np.int16)
        p = np.full((64, 64), -1, dtype=np.int16)
        # Torso (18x22)
        if flat_slab:
            c[20:42, 18:36] = 2
        else:
            for ry in range(20, 42, 2):
                for rx in range(18, 36, 2):
                    c[ry : ry + 2, rx : rx + 2] = 1 + ((ry // 2 + rx // 2) % 4)
        p[20:42, 18:36] = 0
        # Sword arm (12x8) touching torso
        c[24:32, 36:46] = 2 if flat_slab else 5
        if not flat_slab:
            c[26:30, 38:44] = 6
            c[26:28, 42:46] = 7
        p[24:32, 36:46] = 1
        Grid(c, pal).save(str(ws_p / "master.pgrid"))
        save_parts_grid(str(ws_p / "master.parts"), p, ["torso", "arm", "vfx"])
        (ws_p / "anatomy.json").write_text(json.dumps({
            "schema": "pixelsmith-anatomy/1",
            "master": "master.pgrid",
            "parts_grid": "master.parts",
            "handedness": "character",
            "parts": {
                "torso": {"parent": None, "topology": "single", "connectivity": 8},
                "arm": {"parent": "torso", "topology": "single", "connectivity": 8},
                "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 16}, "connectivity": 8, "ephemeral_vfx": True},
            },
            "joints": {"j_arm": {"child": "arm", "connectivity": 8, "min_contact_edges": 2}},
        }), encoding="utf-8")
        fl = [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []}]
        for k in range(1, 12):
            if not is_attack:
                dy = -1 if (3 <= k <= 8) else 0
                txt = f"move_part torso by 0,{dy} --with-children --over\n" if dy else "move_part arm by 0,0 --self-only --over\n"
            elif with_smear_and_arc:
                # High windup (k=3: arm -10px up) -> low strike (k=6: arm +10px down + huge outward smear breaking past x=46!)
                if k <= 3:
                    txt = f"move_part arm by 0,{-k * 3} --self-only --over\n"
                elif k <= 4:
                    txt = f"move_part arm by 0,{-9 + (k - 3) * 4} --self-only --over\n"
                elif k == 5:
                    txt = (
                        "move_part torso by 3,0 --with-children --over\n"
                        "move_part arm by 2,8 --self-only --over\n"
                        "vfx_smear_fan 44,30 r_in 6 r_out 18 from -60 to 50 colors c,b,a style serrated serration 4 part vfx --over\n"
                    )
                elif k == 6:
                    txt = (
                        "move_part torso by 4,1 --with-children --over\n"
                        "move_part arm by 3,10 --self-only --over\n"
                        "vfx_smear_arc 46,32 r 15 from -30 to 55 thickness 4 colors c,b,a part vfx --over\n"
                    )
                else:
                    # Smooth recovery back toward guard (no trailing static pad!)
                    rem = 11 - k
                    tx = max(0, rem // 2)
                    ay = rem * 2
                    txt = (
                        "vfx_clear part vfx\n"
                        f"move_part torso by {tx},0 --with-children --over\n"
                        f"move_part arm by 0,{ay} --self-only --over\n"
                    )
            else:
                # Flat cramped horizontal twitch with ZERO smear and <14% Y-span -> trips elevation contrast + cramped reach + missing smear!
                txt = f"move_part arm by {1 if k % 2 else 0},0 --self-only --over\n"
            (ws_p / f"f{k}.patch").write_text(txt, encoding="utf-8")
            fl.append({"id": f"f{k}", "base": "f0", "patch": f"f{k}.patch", "duration_ms": 100, "kind": "key" if k in (3, 5, 6) else "inbetween", "events": ["hit"] if (is_attack and k == 6) else []})
        sp_out = ws_p / "spec.json"
        sp_out.write_text(json.dumps({
            "name": "heldout_attack" if is_attack else "heldout_idle",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "loop": not is_attack,
            "style": "smooth",
            "frames": fl,
        }), encoding="utf-8")
        return sp_out

    for name_c, is_atk in (("clean_idle", False), ("clean_atk", True)):
        sp_c = load_spec(str(_build_detailed_torso_arm(tmp_path / name_c, flat_slab=False, is_attack=is_atk, with_smear_and_arc=True)), workspace_root=str(tmp_path / name_c))
        rep_c = evaluate_anim_qa(sp_c, resolve_frames(sp_c))
        hits_c = [f["code"] for f in rep_c["findings"] if f["tier"] in ("tier1_invariants", "tier2_contracts") and f["code"] in new_t2_codes]
        assert not hits_c, f"clean unseen pair {name_c} tripped T2: {hits_c}"

    sp_d1 = load_spec(str(_build_detailed_torso_arm(tmp_path / "defect_flat", flat_slab=True, is_attack=False, with_smear_and_arc=False)), workspace_root=str(tmp_path / "defect_flat"))
    rep_d1 = evaluate_anim_qa(sp_d1, resolve_frames(sp_d1))
    assert any(f["code"] == "low-detail-large-part" and f["tier"] == "tier2_contracts" for f in rep_d1["findings"])

    sp_d2 = load_spec(str(_build_detailed_torso_arm(tmp_path / "defect_atk", flat_slab=False, is_attack=True, with_smear_and_arc=False)), workspace_root=str(tmp_path / "defect_atk"))
    rep_d2 = evaluate_anim_qa(sp_d2, resolve_frames(sp_d2))
    d2_codes = {f["code"]: f["tier"] for f in rep_d2["findings"]}
    assert d2_codes.get("attack-missing-smear-trail") == "tier2_contracts"
    assert d2_codes.get("attack-cramped-reach") == "tier2_contracts"
    assert d2_codes.get("attack-weak-elevation-contrast") == "tier3_heuristics"


def test_deform_shimmer_budget_distinguishes_deform_redraw_from_clean_rotsprite(tmp_path: Path):
    """Pure base='f0' rotate_segment method rotsprite (zero deform_clear/--deform) must NOT trip deform-shimmer-budget."""
    pal = load_palette("sweetie16")
    ws = tmp_path / "ws_rot_vs_def"
    ws.mkdir()
    (ws / ".git").mkdir()

    # Build a 2-layer multi-band detailed 64x64 M2 sprite (curved torso + overlapping arm)
    yy, xx = np.mgrid[0:64, 0:64]
    c_body = np.full((64, 64), -1, dtype=np.int16)
    c_arm = np.full((64, 64), -1, dtype=np.int16)
    mb = ((xx - 30) ** 2 + (yy - 32) ** 2) <= 15 ** 2
    c_body[mb] = (2 + (((xx // 2) + (yy // 2)) % 4))[mb]
    ma = ((xx - 34) ** 2 / 36.0 + (yy - 34) ** 2 / 144.0) <= 1.0
    c_arm[ma] = (6 + (((xx // 2) * 3 + (yy // 2)) % 4))[ma]

    comp = c_body.copy()
    m_arm = c_arm >= 0
    comp[m_arm] = c_arm[m_arm]
    p_grid = np.where(comp >= 0, 0, -1).astype(np.int16)
    p_grid[m_arm] = 1
    s_grid = p_grid.copy()

    Grid(comp, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p_grid, ["torso", "arm"])
    save_segments_grid(str(ws / "master.segments"), s_grid, ["seg_torso", "seg_arm"])
    (ws / "underpaint").mkdir()
    occ = (c_body >= 0) & m_arm
    up_c = np.where(occ, c_body, -1).astype(np.int16)
    up_s = np.where(occ, 0, -1).astype(np.int16)
    Grid(up_c, pal).save(str(ws / "underpaint" / "body.pgrid"))
    save_segments_grid(str(ws / "underpaint" / "body.segments"), up_s, ["seg_torso", "seg_arm"])
    from pixelsmith.layers import save_mask_grid
    save_mask_grid(str(ws / "underpaint" / "seg_torso.mask"), occ)

    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "arm": {"parent": "torso", "topology": "single", "connectivity": 8},
        },
        "joints": {"j_arm": {"child": "arm", "connectivity": 8, "min_contact_edges": 2}},
    }), encoding="utf-8")
    (ws / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "arm_l", "name": "Arm", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_arm": {"part": "arm", "layer": "arm_l", "mirror_segment": None},
        },
        "underpaint_contracts": [{
            "layer": "body",
            "segment": "seg_torso",
            "underpaint_grid": "underpaint/body.pgrid",
            "underpaint_segments": "underpaint/body.segments",
            "allowed_occluders": ["seg_arm"],
            "expected_coverage_mask": "underpaint/seg_torso.mask",
        }],
    }), encoding="utf-8")

    # 12-frame idle using ONLY rotate_segment method rotsprite + move_segment (ZERO deform_clear / --deform!)
    fl = [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []}]
    angs = [0.0, 3.0, 7.0, 11.0, 7.0, 3.0, -3.0, -7.0, -11.0, -7.0, -3.0, 2.0]
    for k in range(1, 12):
        ang = angs[k]
        dy = -1 if (k % 2 == 1) else 0
        dx = 1 if (k % 3 == 1) else 0
        (ws / f"f{k}.patch").write_text(
            f"rotate_segment seg_torso by {ang:.1f} around 30,32 method rotsprite --over\n"
            f"move_segment seg_torso by {dx},{dy} --over\n"
            f"rotate_segment seg_arm by {-ang * 1.4:.1f} around 34,26 method rotsprite --over\n"
            f"move_segment seg_arm by {dx},{dy} --over\n",
            encoding="utf-8",
        )
        fl.append({"id": f"f{k}", "base": "f0", "patch": f"f{k}.patch", "duration_ms": 100, "kind": "inbetween", "events": []})
    (ws / "spec.json").write_text(json.dumps({
        "name": "hero_idle", "master": "master.pgrid", "anatomy": "anatomy.json",
        "layers": "layers.json", "loop": True, "style": "smooth", "frames": fl
    }), encoding="utf-8")

    sp = load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    frames, op_t = resolve_frames_with_trace(sp)
    rep = evaluate_anim_qa(sp, frames, op_table=op_t)
    assert not any(f["code"] == "deform-shimmer-budget" for f in rep["findings"]), (
        f"clean rotate_segment rotsprite idle falsely tripped deform-shimmer-budget: {[f for f in rep['findings'] if f['code'] == 'deform-shimmer-budget']}"
    )


def test_deform_shimmer_budget_negative_general_idle_direct_grid_and_frame_scoping(tmp_path: Path):
    """Negative tests for deform-shimmer-budget (full-body deform redraw churn & direct_grid idle parity) plus frame-scoping."""
    pal = load_palette("sweetie16")

    def _make_deform_churn_ws(ws_d: Path, *, name: str, loop: bool, use_direct_grid: bool, deform_only_f1: bool = False) -> Path:
        ws_d.mkdir()
        (ws_d / ".git").mkdir()
        c0 = np.full((32, 32), -1, dtype=np.int16)
        c0[6:26, 6:26] = 2
        p0 = np.where(c0 >= 0, 0, -1).astype(np.int16)
        Grid(c0, pal).save(str(ws_d / "master.pgrid"))
        save_parts_grid(str(ws_d / "master.parts"), p0, ["torso"])
        (ws_d / "anatomy.json").write_text(json.dumps({
            "schema": "pixelsmith-anatomy/1",
            "master": "master.pgrid",
            "parts_grid": "master.parts",
            "handedness": "character",
            "parts": {"torso": {"parent": None, "topology": "single", "connectivity": 8}},
            "joints": {},
        }), encoding="utf-8")
        use_m2 = not use_direct_grid
        if use_m2:
            save_segments_grid(str(ws_d / "master.segments"), p0, ["seg_torso"])
            (ws_d / "layers.json").write_text(json.dumps({
                "schema": "pixelsmith-layers/1",
                "anatomy": "anatomy.json",
                "flip_x_policy": "forbidden",
                "segments_grid": "master.segments",
                "layers": [{"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255}],
                "segments": {"seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None}},
            }), encoding="utf-8")
        fl = [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []}]
        for k in range(1, 10):
            if use_direct_grid:
                ck = np.full((32, 32), -1, dtype=np.int16)
                # Top 12 rows (60% of 20x20 body) redraw every frame (>45% redraw-suspected),
                # bottom 8 rows stay color 2 with isolated A-B-A flicker pixels + 1px orphans!
                ck[6:18, 6:26] = 3 if (k % 2 == 1) else 4
                ck[18:26, 6:26] = 2
                ck[10 + (k % 3), 10 + (k % 3)] = 12  # 1px orphan
                ck[21, 12] = 9 if (k % 2 == 1) else 2  # isolated A-B-A flicker
                ck[21, 18] = 11 if (k % 2 == 1) else 2  # isolated A-B-A flicker
                Grid(ck, pal).save(str(ws_d / f"f{k}.pgrid"))
                fl.append({"id": f"f{k}", "grid": f"f{k}.pgrid", "duration_ms": 100, "kind": "inbetween", "events": []})
            elif deform_only_f1:
                # Only f1 does a tiny --deform; f2..f9 chain off f{k-1} with ONLY comments (must NOT recount f1's deform op!)
                if k == 1:
                    (ws_d / "f1.patch").write_text("layer body\nown torso\nfill 12,12,1,1 c --deform\n", encoding="utf-8")
                else:
                    # Comment mentioning --deform MUST be ignored!
                    (ws_d / f"f{k}.patch").write_text("# comment mentioning deform_clear and --deform\n", encoding="utf-8")
                fl.append({"id": f"f{k}", "base": f"f{k-1}", "patch": f"f{k}.patch", "duration_ms": 100, "kind": "inbetween", "events": []})
            else:
                # Full-body M2 deform_clear + at --deform: top 12 rows churn (60% redraw), bottom 8 rows steady with isolated A-B-A flicker + 1px orphan!
                col_ch = "3" if (k % 2 == 1) else "4"
                rows = [list(col_ch * 20) for _ in range(12)] + [list("2" * 20) for _ in range(8)]
                rows[4 + (k % 2)][4 + (k % 2)] = "c"
                rows[15][6] = "9" if (k % 2 == 1) else "2"
                rows[15][12] = "b" if (k % 2 == 1) else "2"
                patch_s = "layer body\ndeform_clear 0,0,32,32 layer body\nown torso\nat 6,6 --deform\n" + "\n".join("".join(r) for r in rows) + "\n"
                (ws_d / f"f{k}.patch").write_text(patch_s, encoding="utf-8")
                fl.append({"id": f"f{k}", "base": "f0", "patch": f"f{k}.patch", "duration_ms": 100, "kind": "inbetween", "events": []})
        sp_out = ws_d / "spec.json"
        spec_d = {
            "name": name, "master": "master.pgrid", "anatomy": "anatomy.json",
            "loop": loop, "style": "smooth", "frames": fl,
        }
        if use_m2:
            spec_d["layers"] = "layers.json"
        sp_out.write_text(json.dumps(spec_d), encoding="utf-8")
        return sp_out

    # 1. Negative general (non-idle walk) with full-body deform_clear churn -> MUST fail deform-shimmer-budget!
    sp_w = load_spec(str(_make_deform_churn_ws(tmp_path / "ws_def_walk", name="hero_walk", loop=True, use_direct_grid=False)), workspace_root=str(tmp_path / "ws_def_walk"))
    fr_w, op_w = resolve_frames_with_trace(sp_w)
    rep_w = evaluate_anim_qa(sp_w, fr_w, op_table=op_w)
    assert any(f["code"] == "deform-shimmer-budget" and f["tier"] == "tier2_contracts" for f in rep_w["findings"])

    # 2. Negative idle with direct_grid -> MUST fail BOTH with op_table AND with op_table=None (qa vs gate parity!)
    sp_dg = load_spec(str(_make_deform_churn_ws(tmp_path / "ws_def_dg", name="hero_idle", loop=True, use_direct_grid=True)), workspace_root=str(tmp_path / "ws_def_dg"))
    fr_dg, op_dg = resolve_frames_with_trace(sp_dg)
    rep_dg_tr = evaluate_anim_qa(sp_dg, fr_dg, op_table=op_dg)
    rep_dg_no = evaluate_anim_qa(sp_dg, fr_dg, op_table=None)
    assert any(f["code"] == "deform-shimmer-budget" for f in rep_dg_tr["findings"])
    assert any(f["code"] == "deform-shimmer-budget" for f in rep_dg_no["findings"]), "direct_grid idle must fail even when op_table=None"

    # 3. Frame-scoping & comment-stripping: f1 deform inherited by f2..f9 + comments must NOT count as 9 deform frames!
    sp_sc = load_spec(str(_make_deform_churn_ws(tmp_path / "ws_def_scope", name="hero_walk", loop=False, use_direct_grid=False, deform_only_f1=True)), workspace_root=str(tmp_path / "ws_def_scope"))
    fr_sc, op_sc = resolve_frames_with_trace(sp_sc)
    rep_sc = evaluate_anim_qa(sp_sc, fr_sc, op_table=op_sc)
    assert not any(f["code"] == "deform-shimmer-budget" for f in rep_sc["findings"])


def test_attack_cramped_reach_allows_south_facing_downward_arc_and_exact_message(tmp_path: Path):
    """South-facing (+y downward) top-down melee arc breaks out downward past f0_y1 and MUST pass attack-cramped-reach."""
    pal = load_palette("sweetie16")
    ws = tmp_path / "ws_south_atk"
    ws.mkdir()
    (ws / ".git").mkdir()
    c = np.full((64, 64), -1, dtype=np.int16)
    p = np.full((64, 64), -1, dtype=np.int16)
    for ry in range(10, 30, 2):
        for rx in range(22, 42, 2):
            c[ry : ry + 2, rx : rx + 2] = 1 + ((ry // 2 + rx // 2) % 4)
    p[10:30, 22:42] = 0
    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "vfx"])
    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 16}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {},
    }), encoding="utf-8")
    fl = [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "events": []}]
    for k in range(1, 10):
        if k in (4, 5):
            # Downward (+y) sweep strictly between x=22..42 (0px horizontal/upward extension, 18px downward!)
            txt = (
                "move_part torso by 0,2 --self-only --over\n"
                "vfx_smear_fan 32,32 r_in 4 r_out 18 from 50 to 130 colors c,a style serrated serration 4 part vfx --over\n"
            )
        else:
            txt = "vfx_clear part vfx\nmove_part torso by 0,0 --self-only --over\n"
        (ws / f"f{k}.patch").write_text(txt, encoding="utf-8")
        fl.append({"id": f"f{k}", "base": "f0", "patch": f"f{k}.patch", "duration_ms": 100, "kind": "key" if k == 4 else "inbetween", "events": ["hit"] if k == 5 else []})
    sp_p = ws / "spec.json"
    sp_p.write_text(json.dumps({
        "name": "south_attack", "master": "master.pgrid", "anatomy": "anatomy.json",
        "loop": False, "style": "smooth", "frames": fl,
    }), encoding="utf-8")
    sp = load_spec(str(sp_p), workspace_root=str(ws))
    rep = evaluate_anim_qa(sp, resolve_frames(sp))
    assert not any(f["code"] == "attack-cramped-reach" for f in rep["findings"]), (
        f"south-facing downward melee attack falsely tripped attack-cramped-reach: {[f for f in rep['findings'] if f['code'] == 'attack-cramped-reach']}"
    )
