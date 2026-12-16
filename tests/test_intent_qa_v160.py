"""Task 7b TDD tests: Era-1 structural & Era-2 anti-stiffness QA detectors calibrated on frozen held_out_v16."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np
import pytest

from pixelsmith.anatomy import PART_NONE, save_parts_grid
from pixelsmith.anim import load_spec, resolve_frames_with_trace
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.layers import save_segments_grid
from pixelsmith.mold import MOLD_SCHEMA
from pixelsmith.palette import load_palette
from pixelsmith.qa import evaluate_anim_qa, format_qa_report

ROOT = Path(__file__).resolve().parents[1]
HELD_OUT_V16 = ROOT / "evals" / "corpus" / "held_out_v16"

ERA1_CODES = frozenset({
    "part-missing",
    "weapon-limb-length-drift",
    "uncontrolled-calm-shimmer",
})
ERA2_CODES = frozenset({
    "rigid-spine-in-dynamic-motion",
    "disconnected-attack-smear",
    "weak-attack-anticipation-or-impact",
})
V16_ALL_CODES = ERA1_CODES | ERA2_CODES


def _load_ws_qa_inputs(ws_dir: Path, spec_path: Optional[Path] = None) -> Tuple[Any, List[Any], Any, Optional[Dict[str, Any]], Optional[List[Dict[str, Any]]], Optional[Dict[str, Any]]]:
    sp_p = spec_path or (ws_dir / "spec.json")
    spec = load_spec(str(sp_p), workspace_root=str(ws_dir))
    frames, ops = resolve_frames_with_trace(spec)
    vp = None
    for vp_cand in (sp_p.parent / "visual_plan.json", ws_dir / "visual_plan.json"):
        if vp_cand.is_file():
            vp = json.loads(vp_cand.read_text(encoding="utf-8"))
            break
    choreo = None
    if getattr(spec, "choreography", None):
        ch_cand = sp_p.parent / str(spec.choreography)
        if ch_cand.is_file():
            choreo = json.loads(ch_cand.read_text(encoding="utf-8"))
    elif (sp_p.parent / "choreography.json").is_file():
        choreo = json.loads((sp_p.parent / "choreography.json").read_text(encoding="utf-8"))
    grips = None
    if isinstance(choreo, dict) and isinstance(choreo.get("motion_contract"), dict):
        grips = choreo["motion_contract"].get("grip_contacts")
    return spec, frames, ops, vp, grips, choreo


def _make_idle_shimmer_ws(
    ws: Path,
    *,
    rigged: bool,
    noisy: bool,
    with_intentional_1px: bool = False,
    with_pixel_pulse: bool = False,
) -> Tuple[Path, Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")
    h, w = 32, 32
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), PART_NONE, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)

    # Coherent 12x14 body block (x=10..22, y=10..24)
    c[10:24, 10:22] = 9
    c[10, 10:22] = 0
    c[23, 10:22] = 0
    c[10:24, 10] = 0
    c[10:24, 21] = 0
    c[12:17, 12:17] = 10
    c[17:22, 16:20] = 8
    p[10:24, 10:22] = 0
    s[10:24, 10:22] = 0

    Grid(c, pal).save(str(ws / "master.pgrid"))
    vp_obj: Optional[Dict[str, Any]] = None
    if rigged:
        save_parts_grid(str(ws / "master.parts"), p, ["torso"])
        save_segments_grid(str(ws / "master.segments"), s, ["seg_torso"])
        (ws / "anatomy.json").write_text(
            json.dumps({
                "schema": "pixelsmith-anatomy/1",
                "master": "master.pgrid",
                "parts_grid": "master.parts",
                "handedness": "character",
                "parts": {"torso": {"parent": None, "topology": "single", "connectivity": 8}},
                "joints": {},
            }, indent=2),
            encoding="utf-8",
        )
        (ws / "layers.json").write_text(
            json.dumps({
                "schema": "pixelsmith-layers/1",
                "anatomy": "anatomy.json",
                "flip_x_policy": "forbidden",
                "segments_grid": "master.segments",
                "layers": [{"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255}],
                "segments": {"seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None}},
            }, indent=2),
            encoding="utf-8",
        )
        vp_obj = {
            "schema": "pixelsmith-visual-plan/1",
            "intent": {"subject": "idle guard", "role": "npc", "viewing_scale": "1x", "canvas": [32, 32]},
            "materials": {
                "armor": {
                    "palette_chars": ["0", "8", "9", "a"],
                    "surface_class": "cloth",
                    "assigned_parts": ["torso"],
                }
            },
            "pixel_grammar": {
                "intentional_1px": (
                    [{"label": "pin_glints", "part": "torso", "coords": [[14, 14], [18, 18], [13, 19], [18, 13]]}]
                    if with_intentional_1px
                    else []
                )
            },
        }
        (ws / "visual_plan.json").write_text(json.dumps(vp_obj, indent=2), encoding="utf-8")

    # 6f idle: noisy flips distinct isolated 1px positions inside body on every frame f1..f5
    noise_coords = [(14, 14), (18, 18), (13, 19), (18, 13), (15, 20)]
    frames_spec: List[Dict[str, Any]] = [{"id": "f0", "base": "master", "duration_ms": 140, "kind": "key", "role": "neutral"}]
    for k in range(1, 6):
        fid = f"f{k}"
        if noisy:
            lines = ["layer body"] if rigged else []
            nx, ny = noise_coords[k - 1]
            col = "4" if (k % 2 == 1) else "b"
            lines.append(f"set {nx},{ny} {col}")
            lines.append(f"set {nx + 1 if nx < 18 else 12},{ny} {col}")
            # Avoid exact pairs creating 2px cluster: offset y by 2
            lines[-1] = f"set {noise_coords[(k) % len(noise_coords)][0]},{noise_coords[(k) % len(noise_coords)][1]} 3"
            (ws / f"{fid}.patch").write_text("\n".join(lines) + "\n", encoding="utf-8")
            frames_spec.append({"id": fid, "base": "f0", "patch": f"{fid}.patch", "duration_ms": 120, "kind": "inbetween", "role": "neutral"})
        else:
            # Clean gentle 1px vertical breathing on f2/f3 without orphan flicker
            if k in (2, 3):
                p_txt = "layer body\nmove_part torso by 0,-1 --self-only\n" if rigged else "shift 0,-1\n"
                (ws / f"{fid}.patch").write_text(p_txt, encoding="utf-8")
                frames_spec.append({"id": fid, "base": "f0", "patch": f"{fid}.patch", "duration_ms": 130, "kind": "key", "role": "neutral"})
            else:
                frames_spec.append({"id": fid, "base": "f0", "duration_ms": 120, "kind": "inbetween", "role": "neutral"})

    motion_plan: Optional[Dict[str, Any]] = None
    spec_obj: Dict[str, Any] = {
        "name": "hero_idle",
        "master": "master.pgrid",
        "loop": True,
        "anchor": "none",
        "style": "smooth",
        "frames": frames_spec,
    }
    if rigged:
        spec_obj["anatomy"] = "anatomy.json"
        spec_obj["layers"] = "layers.json"
    if with_pixel_pulse:
        motion_plan = {
            "schema": "pixelsmith-motion-plan/1",
            "execution_profile": "character_cyclic",
            "part_compliance": {"torso": {"class": "rigid_skeleton"}},
            "operators": [
                {
                    "id": "pulse_dots",
                    "kind": "micro_motion",
                    "mode": "pixel_pulse",
                    "part": "torso",
                    "ramp_chars": ["9", "a"],
                    "region": [12, 12, 8, 10],
                }
            ],
        }
        (ws / "motion_plan.json").write_text(json.dumps(motion_plan, indent=2), encoding="utf-8")
        spec_obj["motion_plan"] = "motion_plan.json"

    sp_p = ws / "spec.json"
    sp_p.write_text(json.dumps(spec_obj, indent=2), encoding="utf-8")
    return sp_p, vp_obj, motion_plan


def _make_simple_64_rigged_attack(
    ws: Path,
    *,
    name: str = "golem_attack",
    torso_role: str = "supporting",
    part_compliance_class: Optional[str] = None,
    with_spine_bend: bool = False,
    one_part_undivided_torso: bool = True,
) -> Tuple[Path, Dict[str, Any], Dict[str, Any], Optional[Dict[str, Any]]]:
    """Build a standalone 12f 64x64 M2 attack (with or without mold.json / stoic opt-out / rigid_skeleton)."""
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")

    def _paint(c_arr, p_arr, s_arr, *, dy_top: int = 0, dx_top: int = 0, sq: int = 0, sword_dx: int = 0, smear_f4: bool = False):
        c_arr.fill(TRANSPARENT)
        p_arr.fill(PART_NONE)
        s_arr.fill(-1)
        # legs (stationary anchored)
        c_arr[48:57, 22:27] = 14
        p_arr[48:57, 22:27] = 3
        s_arr[48:57, 22:27] = 3
        c_arr[48:57, 29:34] = 9
        p_arr[48:57, 29:34] = 4
        s_arr[48:57, 29:34] = 4
        # torso y=30..48 with optional quadratic C-curve bend along height when curving 1-part spine
        for yy in range(30 + sq, 48):
            frac = max(0.0, (47 - yy) / 17.0)
            row_dx = int(round(dx_top * (frac ** 2)))
            rx0 = 20 + row_dx
            c_arr[yy, rx0 : rx0 + 16] = 0 if yy in (30 + sq, 47) else 9
            c_arr[yy, rx0] = 0
            c_arr[yy, rx0 + 15] = 0
            if 31 + sq <= yy < 39 + sq:
                c_arr[yy, rx0 + 1 : rx0 + 15] = 10
            p_arr[yy, rx0 : rx0 + 16] = 0
            s_arr[yy, rx0 : rx0 + 16] = 0

        tx0 = 20 + dx_top
        ty0 = 30 + dy_top + sq

        # head attached to upper torso
        hx0 = 22 + dx_top
        hy0 = 18 + dy_top + sq
        c_arr[hy0:ty0, hx0 : hx0 + 12] = 2
        c_arr[hy0, hx0 : hx0 + 12] = 0
        p_arr[hy0:ty0, hx0 : hx0 + 12] = 1
        s_arr[hy0:ty0, hx0 : hx0 + 12] = 1

        # sword touching upper torso right edge cleanly (rigid 12x4)
        sx0 = tx0 + 16 + sword_dx
        sy0 = 33 + dy_top + sq
        c_arr[sy0 : sy0 + 4, sx0 : sx0 + 12] = 12
        c_arr[sy0, sx0 : sx0 + 12] = 0
        c_arr[sy0 + 3, sx0 : sx0 + 12] = 0
        p_arr[sy0 : sy0 + 4, sx0 : sx0 + 12] = 2
        s_arr[sy0 : sy0 + 4, sx0 : sx0 + 12] = 2
        # Keep bridge pixels when sword shifts forward/back
        if sword_dx > 0:
            c_arr[sy0 : sy0 + 4, tx0 + 16 : sx0] = 10
            p_arr[sy0 : sy0 + 4, tx0 + 16 : sx0] = 0
            s_arr[sy0 : sy0 + 4, tx0 + 16 : sx0] = 0

        if smear_f4:
            c_arr[sy0 - 2 : sy0 + 6, sx0 + 4 : sx0 + 14] = 11
            p_arr[sy0 - 2 : sy0 + 6, sx0 + 4 : sx0 + 14] = 5
            s_arr[sy0 - 2 : sy0 + 6, sx0 + 4 : sx0 + 14] = 5

    c0 = np.full((64, 64), TRANSPARENT, dtype=np.int16)
    p0 = np.full((64, 64), PART_NONE, dtype=np.int16)
    s0 = np.full((64, 64), -1, dtype=np.int16)
    _paint(c0, p0, s0)
    c0[50, 50] = 11
    p0[50, 50] = 5
    s0[50, 50] = 5

    part_names = ["torso", "head", "sword", "leg_l", "leg_r", "vfx"]
    seg_names = [f"seg_{pn}" for pn in part_names]
    Grid(c0, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p0, part_names)
    save_segments_grid(str(ws / "master.segments"), s0, seg_names)

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.45},
            "head": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.40},
            "sword": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.50},
            "leg_l": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.45},
            "leg_r": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.45},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 8}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {
            "j_head": {"child": "head", "connectivity": 4, "min_contact_edges": 3},
            "j_sword": {"child": "sword", "connectivity": 4, "min_contact_edges": 2},
            "j_leg_l": {"child": "leg_l", "connectivity": 4, "min_contact_edges": 2},
            "j_leg_r": {"child": "leg_r", "connectivity": 4, "min_contact_edges": 2},
        },
    }
    (ws / "anatomy.json").write_text(json.dumps(anat_obj, indent=2), encoding="utf-8")

    layers_obj = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
            {"id": "vfx_fx", "name": "VFX", "z": 40, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_head": {"part": "head", "layer": "body", "mirror_segment": None},
            "seg_sword": {"part": "sword", "layer": "body", "mirror_segment": None},
            "seg_leg_l": {"part": "leg_l", "layer": "body", "mirror_segment": None},
            "seg_leg_r": {"part": "leg_r", "layer": "body", "mirror_segment": None},
            "seg_vfx": {"part": "vfx", "layer": "vfx_fx", "mirror_segment": None, "ephemeral_vfx": True},
        },
    }
    (ws / "layers.json").write_text(json.dumps(layers_obj, indent=2), encoding="utf-8")

    vp_obj = {
        "schema": "pixelsmith-visual-plan/1",
        "intent": {"subject": "stone golem attacker", "role": "enemy", "viewing_scale": "1x", "canvas": [64, 64]},
        "materials": {
            "stone_body": {"palette_chars": ["0", "2", "9", "a", "e"], "surface_class": "cloth", "assigned_parts": ["torso", "head", "leg_l", "leg_r"]},
            "blade": {"palette_chars": ["0", "c"], "surface_class": "metal", "assigned_parts": ["sword"]},
            "fx": {"palette_chars": ["b"], "surface_class": "vfx", "assigned_parts": ["vfx"]},
        },
    }
    (ws / "visual_plan.json").write_text(json.dumps(vp_obj, indent=2), encoding="utf-8")

    choreo_obj = {
        "schema": "pixelsmith-choreography/1",
        "spec": "spec.json",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "visual_plan": "visual_plan.json",
        "action_class": "attack_enemy",
        "motion_mode": "hybrid_discrete",
        "motion_contract": {
            "trajectory_kind": "arc",
            "expected_key_iou_max": 0.98,
            "body_participation_min": 0.4,
            "grip_contacts": [],
        },
        "part_roles": {
            "torso": torso_role,
            "head": "supporting",
            "sword": "primary_driver",
            "leg_l": "pinned_anchor",
            "leg_r": "pinned_anchor",
        },
        "beats": [
            {"frame_id": f"f{k}", "phase": ("neutral" if k in (0, 11) else ("anticipation" if k <= 3 else ("strike" if k in (4, 5) else ("follow_through" if k <= 7 else "recovery"))))}
            for k in range(12)
        ],
    }
    (ws / "choreography.json").write_text(json.dumps(choreo_obj, indent=2), encoding="utf-8")

    mp_obj: Optional[Dict[str, Any]] = None
    if part_compliance_class is not None:
        mp_obj = {
            "schema": "pixelsmith-motion-plan/1",
            "execution_profile": "character_action",
            "part_compliance": {
                "torso": {"class": part_compliance_class},
            },
            "operators": [],
        }
        (ws / "motion_plan.json").write_text(json.dumps(mp_obj, indent=2), encoding="utf-8")

    # Motion keyframes (using simple move ops when rigid, or --deform patches on upper torso if bendy 1-part test)
    frames_spec: List[Dict[str, Any]] = []
    # Anticipation coil f1..f3 (-3px left), strike f4 (smear, +5px right), impact f5 (hold 160ms, sq=3, +5px right), follow_through f6..f7 (+3..+2), recovery f8..f11
    dxs = [0, -1, -2, -3, 3, 5, 4, 3, 2, 1, 1, 0]
    sqs = [0, 0, 0, 0, 0, 3, 2, 1, 0, 0, 0, 0]
    for k in range(12):
        fid = f"f{k}"
        dur = 110 if k in (0, 11) else (120 if k == 3 else (60 if k == 4 else (160 if k == 5 else 100)))
        role = "neutral" if k == 0 else ("anticipation" if k == 3 else ("breakdown_smear" if k == 4 else ("impact_squash" if k == 5 else ("follow_through" if k == 6 else "recovery"))))
        fe: Dict[str, Any] = {
            "id": fid,
            "base": "master" if k == 0 else "f0",
            "duration_ms": dur,
            "kind": "key" if k in (0, 3, 4, 5, 6, 11) else "inbetween",
            "role": role,
        }
        if k >= 1:
            bend_curve = [0, -3, -6, -8, 6, 8, 6, 4, 2, 1, 0, 0]
            dx_top = bend_curve[k] if with_spine_bend else 0
            # Rigid whole-body shift OR curved 1-part quadratic torso bend without changing connectivity
            ck = np.full((64, 64), TRANSPARENT, dtype=np.int16)
            pk = np.full((64, 64), PART_NONE, dtype=np.int16)
            sk = np.full((64, 64), -1, dtype=np.int16)
            _paint(ck, pk, sk, dx_top=dx_top, sq=sqs[k], sword_dx=dxs[k], smear_f4=(k == 4))
            ck[50, 50] = 11
            pk[50, 50] = 5
            sk[50, 50] = 5
            p_lines: List[str] = []
            # Rigid shift or explicit deformed upper-torso bend (without changing torso connectivity/ownership)
            if not with_spine_bend:
                bx = dxs[k]
                by = sqs[k]
                if bx != 0 or by != 0:
                    p_lines.append(f"shift {bx},{by}")
                if k == 4:
                    p_lines.extend([
                        "layer vfx_fx",
                        "own vfx",
                        "vfx_smear_arc 46,35 r 12 from -40 to 40 thickness 3 style serrated colors b,4 layer vfx_fx part vfx segment seg_vfx",
                    ])
            else:
                # Repaint curved 1-part torso (upper shifted by dx_top relative to lower) via clean --deform
                p_lines.append("layer body")
                p_lines.append("deform_clear 14,15,48,44 layer body")
                # Emit opaque block rows cleanly per part
                for part_idx_k, part_nm_k in ((0, "torso"), (1, "head"), (2, "sword"), (3, "leg_l"), (4, "leg_r")):
                    m_pk = pk == part_idx_k
                    if not m_pk.any():
                        continue
                    ys_p, xs_p = np.nonzero(m_pk)
                    px0, py0, px1, py1 = int(xs_p.min()), int(ys_p.min()), int(xs_p.max()), int(ys_p.max())
                    p_lines.append(f"own {part_nm_k}")
                    p_lines.append(f"at {px0},{py0} --deform")
                    from pixelsmith.palette import CHARSET
                    for yy in range(py0, py1 + 1):
                        row_ch = "".join(CHARSET[int(ck[yy, xx])] if bool(m_pk[yy, xx]) else "~" for xx in range(px0, px1 + 1))
                        p_lines.append(row_ch)
                    p_lines.append("own -")
                if k == 4:
                    p_lines.extend([
                        "layer vfx_fx",
                        "own vfx",
                        "vfx_smear_arc 46,35 r 12 from -40 to 40 thickness 3 style serrated colors b,4 layer vfx_fx part vfx segment seg_vfx",
                    ])
            (ws / f"{fid}.patch").write_text("\n".join(p_lines) + "\n", encoding="utf-8")
            fe["patch"] = f"{fid}.patch"
        frames_spec.append(fe)

    spec_obj: Dict[str, Any] = {
        "name": name,
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "choreography": "choreography.json",
        "loop": False,
        "anchor": "none",
        "style": "smooth",
        "frames": frames_spec,
    }
    if mp_obj is not None:
        spec_obj["motion_plan"] = "motion_plan.json"
    sp_p = ws / "spec.json"
    sp_p.write_text(json.dumps(spec_obj, indent=2), encoding="utf-8")
    return sp_p, vp_obj, choreo_obj, mp_obj


# ---------------------------------------------------------------------------
# 1. Frozen held_out_v16 8/8 Precision/Recall & op_table=ops vs op_table=None Parity
# ---------------------------------------------------------------------------


def test_frozen_held_out_v16_corpus_100pct_precision_recall_and_op_table_none_parity():
    labels_path = HELD_OUT_V16 / "expected_labels.json"
    assert labels_path.is_file(), "pre-frozen held_out_v16/expected_labels.json must exist"
    labels = json.loads(labels_path.read_text(encoding="utf-8"))
    assert len(labels) == 8

    for fixture_name, exp in labels.items():
        ws = HELD_OUT_V16 / fixture_name
        spec, frames, ops, vp, grips, choreo = _load_ws_qa_inputs(ws)

        rep_ops = evaluate_anim_qa(
            spec,
            frames,
            op_table=ops,
            visual_plan=vp,
            grip_contracts=grips,
            choreo=choreo,
            strict_anti_stiffness=True,
        )
        rep_none = evaluate_anim_qa(
            spec,
            frames,
            op_table=None,
            visual_plan=vp,
            grip_contracts=grips,
            choreo=choreo,
            strict_anti_stiffness=True,
        )

        # Strict Tier-1/Tier-2/Tier-3 + v1.6 code parity across op_table vs op_table=None
        codes_ops = sorted(f["code"] for f in rep_ops["findings"])
        codes_none = sorted(f["code"] for f in rep_none["findings"])
        assert codes_ops == codes_none, f"{fixture_name}: op_table vs None parity mismatch: {codes_ops} vs {codes_none}"
        assert rep_ops["overridden_checks"] == rep_none["overridden_checks"]

        expected_codes = set(exp["expected_codes"])
        expected_overridden = set(exp.get("expected_overridden") or [])
        for label, rep in (("op_table=ops", rep_ops), ("op_table=None", rep_none)):
            found_v16 = {f["code"] for f in rep["findings"] if f["code"] in V16_ALL_CODES}
            assert found_v16 == expected_codes, f"{fixture_name} ({label}): expected {expected_codes}, got {found_v16}"

            if exp["verdict"] == "clean":
                assert rep["tier1_invariants"]["state"] == "PASS"
                assert rep["tier2_contracts"]["state"] == "PASS", (
                    f"{fixture_name} ({label}) clean fixture failed T2: {[f for f in rep['findings'] if f['tier'] == 'tier2_contracts']}"
                )
            else:
                assert exp["verdict"] == "defect"
                assert rep["tier2_contracts"]["state"] == "FAIL"
                t2_v16 = {
                    f["code"]
                    for f in rep["findings"]
                    if f["code"] in V16_ALL_CODES and f["tier"] == "tier2_contracts" and f["level"] == "fail"
                }
                assert t2_v16 == expected_codes, f"{fixture_name} ({label}): missing Tier-2 fail for {expected_codes - t2_v16}"

            ov_checks = {str(o.get("check") or o.get("key")) for o in rep["overridden_checks"]}
            assert expected_overridden.issubset(ov_checks), (
                f"{fixture_name} ({label}): expected overridden {expected_overridden}, got {rep['overridden_checks']}"
            )
            # Audit entries must format cleanly without KeyError
            assert isinstance(format_qa_report(rep), str)


# ---------------------------------------------------------------------------
# 2 & 3. Anti-Jitter Trap & Ruling 4 Stoic-Rig Audited Opt-Out
# ---------------------------------------------------------------------------


def test_alternating_spine_jitter_cannot_game_rigid_spine_check():
    ws = HELD_OUT_V16 / "defect_era2_jitter_trap_and_weak_attack"
    spec, frames, ops, vp, grips, choreo = _load_ws_qa_inputs(ws)

    for ot in (ops, None):
        rep_strict = evaluate_anim_qa(
            spec, frames, op_table=ot, visual_plan=vp, grip_contracts=grips, choreo=choreo, strict_anti_stiffness=True
        )
        assert any(
            f["code"] == "rigid-spine-in-dynamic-motion" and f["tier"] == "tier2_contracts" and f["level"] == "fail"
            for f in rep_strict["findings"]
        )
        assert any(
            f["code"] == "weak-attack-anticipation-or-impact" and f["tier"] == "tier2_contracts" and f["level"] == "fail"
            for f in rep_strict["findings"]
        )
        assert not any(
            (o.get("check") or o.get("key")) == "rigid-spine-in-dynamic-motion"
            for o in rep_strict["overridden_checks"]
        )


def test_quiet_torso_or_rigid_skeleton_opt_out_is_audited(tmp_path: Path):
    # A. Frozen clean_stoic_golem_attack (part_roles["torso"] == "quiet")
    ws_quiet = HELD_OUT_V16 / "clean_stoic_golem_attack"
    sp_q, fr_q, ops_q, vp_q, grips_q, ch_q = _load_ws_qa_inputs(ws_quiet)
    for ot in (ops_q, None):
        rep_q = evaluate_anim_qa(
            sp_q, fr_q, op_table=ot, visual_plan=vp_q, grip_contracts=grips_q, choreo=ch_q, strict_anti_stiffness=True
        )
        assert rep_q["tier2_contracts"]["state"] == "PASS"
        assert not any(f["code"] == "rigid-spine-in-dynamic-motion" for f in rep_q["findings"])
        assert any(
            o.get("check") == "rigid-spine-in-dynamic-motion" and bool(o.get("reason"))
            for o in rep_q["overridden_checks"]
        )
        assert "overridden checks" in format_qa_report(rep_q)

    # B. Pinned anchor torso (part_roles["torso"] == "pinned_anchor") -> ALSO audited opt-out
    sp_pin_p, vp_pin, ch_pin, _ = _make_simple_64_rigged_attack(
        tmp_path / "ws_pinned_torso", torso_role="pinned_anchor", with_spine_bend=False
    )
    sp_pin = load_spec(str(sp_pin_p), workspace_root=str(tmp_path / "ws_pinned_torso"))
    fr_pin, ops_pin = resolve_frames_with_trace(sp_pin)
    for ot in (ops_pin, None):
        rep_pin = evaluate_anim_qa(
            sp_pin, fr_pin, op_table=ot, visual_plan=vp_pin, choreo=ch_pin, strict_anti_stiffness=True
        )
        assert not any(f["code"] == "rigid-spine-in-dynamic-motion" for f in rep_pin["findings"])
        assert any(
            o.get("check") == "rigid-spine-in-dynamic-motion" and "pinned_anchor" in str(o.get("reason", ""))
            for o in rep_pin["overridden_checks"]
        )

    # C. Negative Ruling 4 proof: bare motion_plan.part_compliance["torso"].class == "rigid_skeleton"
    # with choreo.part_roles["torso"] == "supporting" MUST NOT silently opt out!
    sp_rs_p, vp_rs, ch_rs, mp_rs = _make_simple_64_rigged_attack(
        tmp_path / "ws_rigid_skeleton_supporting",
        torso_role="supporting",
        part_compliance_class="rigid_skeleton",
        with_spine_bend=False,
    )
    sp_rs = load_spec(str(sp_rs_p), workspace_root=str(tmp_path / "ws_rigid_skeleton_supporting"))
    fr_rs, ops_rs = resolve_frames_with_trace(sp_rs)
    for ot in (ops_rs, None):
        rep_rs = evaluate_anim_qa(
            sp_rs,
            fr_rs,
            op_table=ot,
            visual_plan=vp_rs,
            choreo=ch_rs,
            motion_plan=mp_rs,
            strict_anti_stiffness=True,
        )
        assert any(
            f["code"] == "rigid-spine-in-dynamic-motion" and f["tier"] == "tier2_contracts" and f["level"] == "fail"
            for f in rep_rs["findings"]
        ), "Ruling 4: bare motion_plan rigid_skeleton must NEVER exempt torso when part_roles['torso'] == 'supporting'"
        assert not any(o.get("check") == "rigid-spine-in-dynamic-motion" for o in rep_rs["overridden_checks"])


# ---------------------------------------------------------------------------
# 4. Era-1 `uncontrolled-calm-shimmer` on Flat & Rigged + Micro Exemptions
# ---------------------------------------------------------------------------


def test_uncontrolled_calm_shimmer_applies_to_flat_and_rigged_clips(tmp_path: Path):
    # Flat noisy idle -> Tier-2 FAIL uncontrolled-calm-shimmer
    sp_flat_bad_p, vp_fb, _ = _make_idle_shimmer_ws(tmp_path / "flat_bad", rigged=False, noisy=True)
    sp_flat_bad = load_spec(str(sp_flat_bad_p), workspace_root=str(tmp_path / "flat_bad"))
    fr_fb, ops_fb = resolve_frames_with_trace(sp_flat_bad)
    for ot in (ops_fb, None):
        rep_fb = evaluate_anim_qa(sp_flat_bad, fr_fb, op_table=ot, visual_plan=vp_fb)
        assert any(
            f["code"] == "uncontrolled-calm-shimmer" and f["tier"] == "tier2_contracts" and f["level"] == "fail"
            for f in rep_fb["findings"]
        )

    # Rigged noisy idle -> Tier-2 FAIL uncontrolled-calm-shimmer
    sp_rig_bad_p, vp_rb, _ = _make_idle_shimmer_ws(tmp_path / "rig_bad", rigged=True, noisy=True)
    sp_rig_bad = load_spec(str(sp_rig_bad_p), workspace_root=str(tmp_path / "rig_bad"))
    fr_rb, ops_rb = resolve_frames_with_trace(sp_rig_bad)
    for ot in (ops_rb, None):
        rep_rb = evaluate_anim_qa(sp_rig_bad, fr_rb, op_table=ot, visual_plan=vp_rb)
        assert any(
            f["code"] == "uncontrolled-calm-shimmer" and f["tier"] == "tier2_contracts" and f["level"] == "fail"
            for f in rep_rb["findings"]
        )

    # Clean flat & clean rigged idles + intentional_1px / pixel_pulse exemptions -> 0 uncontrolled-calm-shimmer
    sp_flat_ok_p, vp_fo, _ = _make_idle_shimmer_ws(tmp_path / "flat_ok", rigged=False, noisy=False)
    sp_flat_ok = load_spec(str(sp_flat_ok_p), workspace_root=str(tmp_path / "flat_ok"))
    fr_fo, ops_fo = resolve_frames_with_trace(sp_flat_ok)
    rep_fo = evaluate_anim_qa(sp_flat_ok, fr_fo, op_table=ops_fo, visual_plan=vp_fo)
    assert not any(f["code"] == "uncontrolled-calm-shimmer" for f in rep_fo["findings"])

    sp_int_ok_p, vp_io, _ = _make_idle_shimmer_ws(tmp_path / "rig_int1px", rigged=True, noisy=True, with_intentional_1px=True)
    sp_int_ok = load_spec(str(sp_int_ok_p), workspace_root=str(tmp_path / "rig_int1px"))
    fr_io, ops_io = resolve_frames_with_trace(sp_int_ok)
    for ot in (ops_io, None):
        rep_io = evaluate_anim_qa(sp_int_ok, fr_io, op_table=ot, visual_plan=vp_io)
        assert not any(f["code"] == "uncontrolled-calm-shimmer" for f in rep_io["findings"])

    sp_mp_ok_p, vp_mo, mp_mo = _make_idle_shimmer_ws(tmp_path / "rig_pulse", rigged=True, noisy=True, with_pixel_pulse=True)
    sp_mp_ok = load_spec(str(sp_mp_ok_p), workspace_root=str(tmp_path / "rig_pulse"))
    fr_mo, ops_mo = resolve_frames_with_trace(sp_mp_ok)
    for ot in (ops_mo, None):
        rep_mo = evaluate_anim_qa(sp_mp_ok, fr_mo, op_table=ot, visual_plan=vp_mo, motion_plan=mp_mo)
        assert not any(f["code"] == "uncontrolled-calm-shimmer" for f in rep_mo["findings"])


# ---------------------------------------------------------------------------
# 5. Edge Cases: Occlusion Exemption on part-missing, Bow/Elbow Guard, strict_anti_stiffness Default & Zero-FP
# ---------------------------------------------------------------------------


def test_part_missing_respects_complete_occlusion_contract(tmp_path: Path):
    ws = tmp_path / "ws_occ_ok"
    shutil_src = HELD_OUT_V16 / "defect_era1_missing_part"
    import shutil
    shutil.copytree(shutil_src, ws)
    (ws / ".git").mkdir(exist_ok=True)
    anat_raw = json.loads((ws / "anatomy.json").read_text(encoding="utf-8"))
    anat_raw["occlusions"] = [
        {
            "id": "occ_arm_l_f5",
            "part": "arm_l",
            "occluded_by": "torso",
            "frames": ["f5"],
            "region": [0, 0, 64, 46],
            "coordinate_space": "world_master",
            "complete_occlusion": True,
        }
    ]
    (ws / "anatomy.json").write_text(json.dumps(anat_raw, indent=2), encoding="utf-8")
    sp, fr, ops, vp, grips, ch = _load_ws_qa_inputs(ws)
    for ot in (ops, None):
        rep = evaluate_anim_qa(sp, fr, op_table=ot, visual_plan=vp, grip_contracts=grips, choreo=ch, strict_anti_stiffness=True)
        assert not any(f["code"] == "part-missing" for f in rep["findings"])


def test_legacy_idle_32px_walk_examples_and_strict_flag_default_have_zero_false_positives():
    # 1. Default strict_anti_stiffness=False emits Tier-3 WARNING (never Tier-2 FAIL) for Era-2 defects
    for def_name, exp_codes in (
        ("defect_era2_rigid_spine_and_detached_smear", {"rigid-spine-in-dynamic-motion", "disconnected-attack-smear"}),
        ("defect_era2_jitter_trap_and_weak_attack", {"rigid-spine-in-dynamic-motion", "weak-attack-anticipation-or-impact"}),
    ):
        sp, fr, ops, vp, grips, ch = _load_ws_qa_inputs(HELD_OUT_V16 / def_name)
        rep_default = evaluate_anim_qa(sp, fr, op_table=ops, visual_plan=vp, grip_contracts=grips, choreo=ch)
        assert rep_default["tier2_contracts"]["state"] == "PASS"
        era2_found = [f for f in rep_default["findings"] if f["code"] in ERA2_CODES]
        assert {f["code"] for f in era2_found} == exp_codes
        assert all(f["tier"] == "tier3_heuristics" and f["level"] == "warn" for f in era2_found)

    # 2. Zero false positives on examples/player_rigged & examples/tree_enemy_remediated & 32x32 walk & clean held_out
    zero_fp_targets = [
        (ROOT / "examples" / "player_rigged", ROOT / "examples" / "player_rigged" / "anims" / "idle_breathe" / "spec.json"),
        (ROOT / "examples" / "player_rigged", ROOT / "examples" / "player_rigged" / "anims" / "sword_slash" / "spec.json"),
        (ROOT / "examples" / "tree_enemy_remediated", ROOT / "examples" / "tree_enemy_remediated" / "anims" / "claw_strike_vslice" / "spec.json"),
        (ROOT / "evals" / "corpus" / "held_out_v15" / "hv15_01_rigged_walk_12f_clean", None),
        (ROOT / "evals" / "corpus" / "held_out_v15" / "hv15_03_attack_vfx_12f_clean", None),
        (ROOT / "evals" / "corpus" / "held_out_v15" / "hv15_07_advcase_motion_12f_clean", None),
    ]
    for ws_d, sp_p in zero_fp_targets:
        sp, fr, ops, vp, grips, ch = _load_ws_qa_inputs(ws_d, spec_path=sp_p)
        for strict in (False, True):
            rep = evaluate_anim_qa(
                sp, fr, op_table=ops, visual_plan=vp, grip_contracts=grips, choreo=ch, strict_anti_stiffness=strict
            )
            bad = [f for f in rep["findings"] if f["code"] in V16_ALL_CODES]
            assert not bad, f"{ws_d.name} (strict={strict}) false-positived v1.6 QA: {bad}"

    # 3. Unmodified abyssal_stalker_128 probe if generated workspace exists on disk
    stalker_spec = ROOT / "out" / "skill_stress_test" / "abyssal_stalker_128" / "source" / "anims" / "attack" / "spec.json"
    if stalker_spec.is_file():
        sp_s, fr_s, ops_s, vp_s, grips_s, ch_s = _load_ws_qa_inputs(
            stalker_spec.parents[2], spec_path=stalker_spec
        )
        rep_s = evaluate_anim_qa(
            sp_s, fr_s, op_table=ops_s, visual_plan=vp_s, grip_contracts=grips_s, choreo=ch_s, strict_anti_stiffness=True
        )
        hit_era2 = {
            f["code"] for f in rep_s["findings"] if f["code"] in ERA2_CODES and f["tier"] == "tier2_contracts"
        }
        assert "rigid-spine-in-dynamic-motion" in hit_era2, f"expected rigid-spine on abyssal_stalker_128, got {rep_s['findings']}"


def test_weapon_drift_elbow_token_guard_foreshorten_and_single_torso_curve(tmp_path: Path):
    # 1. Weapon keyword token matching must NOT false-trigger "bow" on part named "elbow"
    ws_el = tmp_path / "ws_elbow"
    ws_el.mkdir()
    (ws_el / ".git").mkdir()
    pal = load_palette("sweetie16")
    c = np.full((32, 32), TRANSPARENT, dtype=np.int16)
    p = np.full((32, 32), PART_NONE, dtype=np.int16)
    s = np.full((32, 32), -1, dtype=np.int16)
    c[8:20, 8:16] = 9
    p[8:20, 8:16] = 0
    s[8:20, 8:16] = 0
    c[12:15, 16:26] = 8  # elbow part (cloth, 10px long)
    p[12:15, 16:26] = 1
    s[12:15, 16:26] = 1
    Grid(c, pal).save(str(ws_el / "master.pgrid"))
    save_parts_grid(str(ws_el / "master.parts"), p, ["torso", "elbow"])
    save_segments_grid(str(ws_el / "master.segments"), s, ["seg_torso", "seg_elbow"])
    (ws_el / "anatomy.json").write_text(
        json.dumps({
            "schema": "pixelsmith-anatomy/1",
            "master": "master.pgrid",
            "parts_grid": "master.parts",
            "handedness": "character",
            "parts": {
                "torso": {"parent": None, "topology": "single", "connectivity": 8},
                "elbow": {"parent": "torso", "topology": "single", "connectivity": 8},
            },
            "joints": {"j_elbow": {"child": "elbow", "connectivity": 4, "min_contact_edges": 2}},
        }, indent=2),
        encoding="utf-8",
    )
    (ws_el / "layers.json").write_text(
        json.dumps({
            "schema": "pixelsmith-layers/1",
            "anatomy": "anatomy.json",
            "flip_x_policy": "forbidden",
            "segments_grid": "master.segments",
            "layers": [{"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255}],
            "segments": {
                "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
                "seg_elbow": {"part": "elbow", "layer": "body", "mirror_segment": None},
            },
        }, indent=2),
        encoding="utf-8",
    )
    # Contract elbow cleanly by 50% on f1; cloth elbow is NOT a "bow" weapon!
    (ws_el / "f1.patch").write_text(
        "layer body\ndeform_clear 16,12,12,4 segment seg_elbow\nown elbow\nfill 16,12,5,3 8 --deform\n",
        encoding="utf-8",
    )
    (ws_el / "spec.json").write_text(
        json.dumps({
            "name": "elbow_flex",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "layers": "layers.json",
            "loop": False,
            "anchor": "none",
            "style": "smooth",
            "frames": [
                {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "role": "neutral"},
                {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100, "kind": "key", "role": "neutral"},
            ],
        }, indent=2),
        encoding="utf-8",
    )
    vp_el = {
        "schema": "pixelsmith-visual-plan/1",
        "intent": {"subject": "elbow test", "role": "npc", "viewing_scale": "1x", "canvas": [32, 32]},
        "materials": {"cloth_m": {"palette_chars": ["8", "9"], "surface_class": "cloth", "assigned_parts": ["torso", "elbow"]}},
    }
    sp_el = load_spec(str(ws_el / "spec.json"), workspace_root=str(ws_el))
    fr_el, ops_el = resolve_frames_with_trace(sp_el)
    rep_el = evaluate_anim_qa(sp_el, fr_el, op_table=ops_el, visual_plan=vp_el)
    assert not any(f["code"] == "weapon-limb-length-drift" for f in rep_el["findings"])

    # 2. Foreshortening exemption via MoldFrameBlueprint yaw_deg > 35deg on rigid sword
    import shutil
    from pixelsmith.mold import MoldFrameBlueprint
    ws_yaw = tmp_path / "ws_yaw_exempt"
    shutil.copytree(HELD_OUT_V16 / "defect_era1_weapon_length_drift", ws_yaw)
    (ws_yaw / ".git").mkdir(exist_ok=True)
    sp_y, fr_y, ops_y, vp_y, grips_y, ch_y = _load_ws_qa_inputs(ws_yaw)
    for rf in fr_y:
        if rf.spec.id in ("f9", "f10") and rf.mold_blueprint is not None:
            pt = copy.deepcopy(rf.mold_blueprint.part_transforms)
            pt["sword"] = dict(pt.get("sword") or {}, part="sword", yaw_deg=48.0)
            rf.mold_blueprint = MoldFrameBlueprint(
                frame_id=rf.mold_blueprint.frame_id,
                role=rf.mold_blueprint.role,
                landmarks_2d=rf.mold_blueprint.landmarks_2d,
                landmarks_3d=rf.mold_blueprint.landmarks_3d,
                spine_curve_2d=rf.mold_blueprint.spine_curve_2d,
                spine_flex_deg=rf.mold_blueprint.spine_flex_deg,
                layer_z_override=rf.mold_blueprint.layer_z_override,
                part_transforms=pt,
                part_velocities_2d=rf.mold_blueprint.part_velocities_2d,
                smear_masks=rf.mold_blueprint.smear_masks,
                analytic_normals=rf.mold_blueprint.analytic_normals,
            )
    rep_y = evaluate_anim_qa(sp_y, fr_y, op_table=ops_y, visual_plan=vp_y, grip_contracts=grips_y, choreo=ch_y)
    assert not any(f["code"] == "weapon-limb-length-drift" for f in rep_y["findings"])

    # 3. 1-part undivided torso curvature fallback (no mold.json) passes with >=6deg coherent arc
    sp_bend_p, vp_bend, ch_bend, _ = _make_simple_64_rigged_attack(
        tmp_path / "ws_1part_bendy", torso_role="supporting", with_spine_bend=True
    )
    sp_b = load_spec(str(sp_bend_p), workspace_root=str(tmp_path / "ws_1part_bendy"))
    fr_b, ops_b = resolve_frames_with_trace(sp_b)
    for ot in (ops_b, None):
        rep_b = evaluate_anim_qa(sp_b, fr_b, op_table=ot, visual_plan=vp_bend, choreo=ch_bend, strict_anti_stiffness=True)
        assert not any(f["code"] == "rigid-spine-in-dynamic-motion" for f in rep_b["findings"]), rep_b["findings"]


@pytest.mark.parametrize(
    "clip_name",
    [
        "stoic_golem_attack",
        "stand_slash",
        "standing_slash",
        "idle_to_attack",
        "stand_slam",
        "stoic_bite",
        "idle_to_combo",
        "stand_finisher",
        "idle_special",
    ],
)
def test_no_choreo_stoic_or_compound_idle_stand_tokens_cannot_silently_bypass_era2(tmp_path: Path, clip_name: str):
    """Ruling 4 scope guard: token prefixes ('stoic', 'stand', 'idle') without choreography.json must NOT bypass Era-2."""
    import shutil

    ws = tmp_path / clip_name
    shutil.copytree(HELD_OUT_V16 / "defect_era2_rigid_spine_and_detached_smear", ws)
    (ws / ".git").mkdir(exist_ok=True)
    ch_p = ws / "choreography.json"
    if ch_p.is_file():
        ch_p.unlink()

    spec_raw = json.loads((ws / "spec.json").read_text(encoding="utf-8"))
    spec_raw.pop("choreography", None)
    spec_raw["name"] = clip_name
    for fe in spec_raw["frames"]:
        if fe["id"] in ("f3", "f5", "f6", "f8", "f10"):
            fe["role"] = None
            fe["duration_ms"] = 70
            fe.pop("events", None)
    (ws / "spec.json").write_text(json.dumps(spec_raw, indent=2), encoding="utf-8")

    mold_raw = json.loads((ws / "mold.json").read_text(encoding="utf-8"))
    mold_raw["keyframes"] = {
        "f0": {"role": "neutral"},
        "f4": {"role": "breakdown_smear", "root_offset_xy": [1.0, 0.0], "bones": {"arm_r": {"roll_deg": 4.0}, "sword": {"roll_deg": 4.0}}},
        "f5": {"role": "neutral", "root_offset_xy": [1.0, 0.0], "bones": {"arm_r": {"roll_deg": 4.0}, "sword": {"roll_deg": 4.0}}},
        "f11": {"role": "recovery"},
    }
    (ws / "mold.json").write_text(json.dumps(mold_raw, indent=2), encoding="utf-8")

    spec = load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    frames, ops = resolve_frames_with_trace(spec)
    vp = json.loads((ws / "visual_plan.json").read_text(encoding="utf-8"))

    for ot in (ops, None):
        rep = evaluate_anim_qa(spec, frames, op_table=ot, visual_plan=vp, choreo=None, strict_anti_stiffness=True)
        found_era2 = {
            f["code"] for f in rep["findings"] if f["code"] in ERA2_CODES and f["tier"] == "tier2_contracts" and f["level"] == "fail"
        }
        assert found_era2 == {
            "rigid-spine-in-dynamic-motion",
            "disconnected-attack-smear",
            "weak-attack-anticipation-or-impact",
        }, f"{clip_name} silently bypassed Era-2 checks: got {found_era2} from {rep['findings']}"
        assert not any(
            (o.get("check") or o.get("key")) == "rigid-spine-in-dynamic-motion"
            for o in rep["overridden_checks"]
        )


@pytest.mark.parametrize("clip_name", ["idle_gallop", "stand_pounce"])
def test_no_choreo_dynamic_non_melee_tokens_cannot_silently_bypass_era2(tmp_path: Path, clip_name: str):
    """Important #3: gallop & pounce tokens with idle/stand prefix still enforce Era-2 rigid-spine check."""
    import shutil

    ws = tmp_path / clip_name
    shutil.copytree(HELD_OUT_V16 / "defect_era2_rigid_spine_and_detached_smear", ws)
    (ws / ".git").mkdir(exist_ok=True)
    ch_p = ws / "choreography.json"
    if ch_p.is_file():
        ch_p.unlink()

    spec_raw = json.loads((ws / "spec.json").read_text(encoding="utf-8"))
    spec_raw.pop("choreography", None)
    spec_raw["name"] = clip_name
    (ws / "spec.json").write_text(json.dumps(spec_raw, indent=2), encoding="utf-8")

    spec = load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    frames, ops = resolve_frames_with_trace(spec)
    vp = json.loads((ws / "visual_plan.json").read_text(encoding="utf-8"))
    rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=vp, choreo=None, strict_anti_stiffness=True)
    assert any(
        f["code"] == "rigid-spine-in-dynamic-motion" and f["tier"] == "tier2_contracts" and f["level"] == "fail"
        for f in rep["findings"]
    ), f"{clip_name} bypassed Era-2 rigid-spine check: {rep['findings']}"


def test_bone_classed_organic_limb_exempt_on_impact_squash_and_checked_on_contact(tmp_path: Path):
    """Issue #3: organic leg_r (surface_class='bone') stretched on impact_squash passes, while contact/neutral catches drift."""
    ws = tmp_path / "ws_bone_limb"
    ws.mkdir(parents=True)
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")
    c = np.full((32, 32), TRANSPARENT, dtype=np.int16)
    p = np.full((32, 32), PART_NONE, dtype=np.int16)
    s = np.full((32, 32), -1, dtype=np.int16)
    c[6:16, 10:18] = 9
    p[6:16, 10:18] = 0
    s[6:16, 10:18] = 0
    # leg_r: 8px tall x 3px wide (y=16..24, x=13..16)
    c[16:24, 13:16] = 12
    p[16:24, 13:16] = 1
    s[16:24, 13:16] = 1
    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "leg_r"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_leg_r"])
    (ws / "anatomy.json").write_text(
        json.dumps({
            "schema": "pixelsmith-anatomy/1",
            "master": "master.pgrid",
            "parts_grid": "master.parts",
            "handedness": "character",
            "parts": {
                "torso": {"parent": None, "topology": "single", "connectivity": 8},
                "leg_r": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.8},
            },
            "joints": {"j_leg": {"child": "leg_r", "connectivity": 4, "min_contact_edges": 2}},
        }, indent=2),
        encoding="utf-8",
    )
    (ws / "layers.json").write_text(
        json.dumps({
            "schema": "pixelsmith-layers/1",
            "anatomy": "anatomy.json",
            "flip_x_policy": "forbidden",
            "segments_grid": "master.segments",
            "layers": [{"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255}],
            "segments": {
                "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
                "seg_leg_r": {"part": "leg_r", "layer": "body", "mirror_segment": None},
            },
        }, indent=2),
        encoding="utf-8",
    )
    vp = {
        "schema": "pixelsmith-visual-plan/1",
        "intent": {"subject": "skeleton limb", "role": "npc", "viewing_scale": "1x", "canvas": [32, 32]},
        "materials": {
            "armor": {"palette_chars": ["9"], "surface_class": "cloth", "assigned_parts": ["torso"]},
            "skel_bone": {"palette_chars": ["c"], "surface_class": "bone", "assigned_parts": ["leg_r"]},
        },
    }
    (ws / "visual_plan.json").write_text(json.dumps(vp, indent=2), encoding="utf-8")
    # Stretch leg_r from 8px to 12px (+50% > 25% cap)
    (ws / "stretch.patch").write_text(
        "layer body\ndeform_clear 13,16,3,8 segment seg_leg_r\nown leg_r\nfill 13,16,3,12 c --deform\n",
        encoding="utf-8",
    )

    # 1. On role="impact_squash" (and "overshoot"), organic bone limb is exempt from weapon-limb-length-drift
    (ws / "spec.json").write_text(
        json.dumps({
            "name": "skel_squash",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "layers": "layers.json",
            "loop": False,
            "anchor": "none",
            "style": "smooth",
            "frames": [
                {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "role": "neutral"},
                {"id": "f1", "base": "f0", "patch": "stretch.patch", "duration_ms": 100, "kind": "key", "role": "impact_squash"},
                {"id": "f2", "base": "f0", "patch": "stretch.patch", "duration_ms": 100, "kind": "key", "role": "overshoot"},
            ],
        }, indent=2),
        encoding="utf-8",
    )
    sp_ok = load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    fr_ok, ops_ok = resolve_frames_with_trace(sp_ok)
    rep_ok = evaluate_anim_qa(sp_ok, fr_ok, op_table=ops_ok, visual_plan=vp)
    assert not any(f["code"] == "weapon-limb-length-drift" for f in rep_ok["findings"]), rep_ok["findings"]

    # 2. On a non-deform contact/neutral frame (role="neutral" with choreo beat phase="contact"), drift IS caught
    choreo_c = {
        "schema": "pixelsmith-choreography/1",
        "spec": "spec_bad.json",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "visual_plan": "visual_plan.json",
        "action_class": "walk",
        "motion_mode": "hybrid_discrete",
        "beats": [
            {"frame_id": "f0", "phase": "neutral"},
            {"frame_id": "f1", "phase": "contact"},
        ],
    }
    (ws / "spec_bad.json").write_text(
        json.dumps({
            "name": "skel_walk",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "layers": "layers.json",
            "loop": False,
            "anchor": "none",
            "style": "smooth",
            "frames": [
                {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "role": "neutral"},
                {"id": "f1", "base": "f0", "patch": "stretch.patch", "duration_ms": 100, "kind": "key", "role": "neutral"},
            ],
        }, indent=2),
        encoding="utf-8",
    )
    sp_bad = load_spec(str(ws / "spec_bad.json"), workspace_root=str(ws))
    fr_bad, ops_bad = resolve_frames_with_trace(sp_bad)
    rep_bad = evaluate_anim_qa(sp_bad, fr_bad, op_table=ops_bad, visual_plan=vp, choreo=choreo_c)
    assert any(
        f["code"] == "weapon-limb-length-drift" and f["part"] == "leg_r" and f["tier"] == "tier2_contracts"
        for f in rep_bad["findings"]
    ), rep_bad["findings"]


def test_uncontrolled_calm_shimmer_4f_idle_and_pure_flicker_deadzone_closed(tmp_path: Path):
    """Issue #4: 4f idle clips with part-local-orphan on f1..f3 AND 4f/6f pure A-B-A flicker catch shimmer."""
    # A. 4f rigged idle with orphan on f1, f2, f3 (3/3 non-f0 frames)
    ws4 = tmp_path / "idle_4f_orphan"
    sp4_p, vp4, _ = _make_idle_shimmer_ws(ws4, rigged=True, noisy=True)
    raw4 = json.loads(sp4_p.read_text(encoding="utf-8"))
    raw4["frames"] = raw4["frames"][:4]
    sp4_p.write_text(json.dumps(raw4, indent=2), encoding="utf-8")
    sp4 = load_spec(str(sp4_p), workspace_root=str(ws4))
    fr4, ops4 = resolve_frames_with_trace(sp4)
    for ot in (ops4, None):
        rep4 = evaluate_anim_qa(sp4, fr4, op_table=ot, visual_plan=vp4)
        assert any(
            f["code"] == "uncontrolled-calm-shimmer" and f["tier"] == "tier2_contracts" and f["level"] == "fail"
            for f in rep4["findings"]
        ), f"4f idle orphan missed: {rep4['findings']}"

    # B. 4f & 6f flat idle with pure A-B-A flicker adjacent to same-color pixel (triggers flicker, NOT part-local-orphan)
    for nf in (4, 6):
        ws_fl = tmp_path / f"idle_{nf}f_pure_flicker"
        ws_fl.mkdir(parents=True)
        (ws_fl / ".git").mkdir()
        pal = load_palette("sweetie16")
        c0 = np.full((16, 16), TRANSPARENT, dtype=np.int16)
        c0[4:12, 4:12] = 9
        c0[6, 6] = 10  # adjacent color-10 anchor so toggling (7,6) 9 <-> 10 is NOT an 8-conn orphan!
        Grid(c0, pal).save(str(ws_fl / "master.pgrid"))
        fspecs = [{"id": "f0", "base": "master", "duration_ms": 120, "kind": "key", "role": "neutral"}]
        for k in range(1, nf):
            fid = f"f{k}"
            if k % 2 == 1:
                (ws_fl / f"{fid}.patch").write_text("set 7,6 a\n", encoding="utf-8")
                fspecs.append({"id": fid, "base": "f0", "patch": f"{fid}.patch", "duration_ms": 120, "kind": "inbetween", "role": "neutral"})
            else:
                fspecs.append({"id": fid, "base": "f0", "duration_ms": 120, "kind": "inbetween", "role": "neutral"})
        (ws_fl / "spec.json").write_text(
            json.dumps({
                "name": "hero_idle",
                "master": "master.pgrid",
                "loop": True,
                "anchor": "none",
                "style": "smooth",
                "frames": fspecs,
            }, indent=2),
            encoding="utf-8",
        )
        sp_fl = load_spec(str(ws_fl / "spec.json"), workspace_root=str(ws_fl))
        fr_fl, ops_fl = resolve_frames_with_trace(sp_fl)
        rep_fl = evaluate_anim_qa(sp_fl, fr_fl, op_table=ops_fl)
        assert any(
            f["code"] == "uncontrolled-calm-shimmer" and f["tier"] == "tier2_contracts" and f["level"] == "fail"
            for f in rep_fl["findings"]
        ), f"{nf}f pure flicker missed: {rep_fl['findings']}"

    # C. Unrigged f0 textured 1px features remain exempt when translating (legacy player/idle),
    # while unrigged f0 features + added shimmer specks STILL catch uncontrolled-calm-shimmer.
    sp_leg, fr_leg, ops_leg, vp_leg, grips_leg, ch_leg = _load_ws_qa_inputs(
        ROOT / "examples" / "player", spec_path=ROOT / "examples" / "player" / "anims" / "idle" / "spec.json"
    )
    rep_leg = evaluate_anim_qa(sp_leg, fr_leg, op_table=ops_leg, visual_plan=vp_leg, grip_contracts=grips_leg, choreo=ch_leg)
    assert not any(f["code"] == "uncontrolled-calm-shimmer" for f in rep_leg["findings"]), rep_leg["findings"]

    ws_ef = tmp_path / "flat_f0_eye_plus_shimmer"
    ws_ef.mkdir(parents=True)
    (ws_ef / ".git").mkdir()
    pal = load_palette("sweetie16")
    c_ef = np.full((16, 16), TRANSPARENT, dtype=np.int16)
    c_ef[3:13, 3:13] = 9
    c_ef[5, 4:10] = 0
    c_ef[6, 6] = 12  # textured f0 eye next to outline row 5 and fill row 6..7
    Grid(c_ef, pal).save(str(ws_ef / "master.pgrid"))
    shimmer_pts = [(10, 10), (11, 11), (9, 10)]
    ef_specs = [{"id": "f0", "base": "master", "duration_ms": 120, "kind": "key", "role": "neutral"}]
    for k in range(1, 4):
        fid = f"f{k}"
        sx, sy = shimmer_pts[k - 1]
        (ws_ef / f"{fid}.patch").write_text(f"set {sx},{sy} c\n", encoding="utf-8")
        ef_specs.append({"id": fid, "base": "f0", "patch": f"{fid}.patch", "duration_ms": 120, "kind": "inbetween", "role": "neutral"})
    (ws_ef / "spec.json").write_text(
        json.dumps({"name": "hero_idle", "master": "master.pgrid", "loop": True, "anchor": "none", "style": "smooth", "frames": ef_specs}, indent=2),
        encoding="utf-8",
    )
    sp_ef = load_spec(str(ws_ef / "spec.json"), workspace_root=str(ws_ef))
    fr_ef, ops_ef = resolve_frames_with_trace(sp_ef)
    for ot in (ops_ef, None):
        rep_ef = evaluate_anim_qa(sp_ef, fr_ef, op_table=ot)
        assert any(
            f["code"] == "uncontrolled-calm-shimmer" and f["tier"] == "tier2_contracts" and f["level"] == "fail"
            for f in rep_ef["findings"]
        ), f"4f flat idle with f0 eye + shimmer missed: {rep_ef['findings']}"


def test_part_missing_mirrored_m2_uses_m2_state_inv_sigma(tmp_path: Path):
    """Minor #6: _part_has_active_occlusion uses m2_state.inv_sigma when m1_state is None."""
    ws = tmp_path / "ws_mir_m2_occ"
    ws.mkdir(parents=True)
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")
    # 16x16 canvas: torso (idx 0) x=5..11, arm_l (idx 1) x=2..5, arm_r (idx 2) x=11..14
    c = np.full((16, 16), TRANSPARENT, dtype=np.int16)
    p = np.full((16, 16), PART_NONE, dtype=np.int16)
    s = np.full((16, 16), -1, dtype=np.int16)
    c[4:12, 5:11] = 9
    p[4:12, 5:11] = 0
    s[4:12, 5:11] = 0
    c[6:9, 2:5] = 8
    p[6:9, 2:5] = 1
    s[6:9, 2:5] = 1
    c[6:9, 11:14] = 10
    p[6:9, 11:14] = 2
    s[6:9, 11:14] = 2
    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "arm_l", "arm_r"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_arm_l", "seg_arm_r"])
    (ws / "anatomy.json").write_text(
        json.dumps({
            "schema": "pixelsmith-anatomy/1",
            "master": "master.pgrid",
            "parts_grid": "master.parts",
            "handedness": "character",
            "parts": {
                "torso": {"parent": None, "mirror_of": None, "topology": "single", "connectivity": 8},
                "arm_l": {"parent": "torso", "mirror_of": "arm_r", "topology": "single", "connectivity": 8},
                "arm_r": {"parent": "torso", "mirror_of": "arm_l", "topology": "single", "connectivity": 8},
            },
            "joints": {
                "j_al": {"child": "arm_l", "connectivity": 4, "min_contact_edges": 2},
                "j_ar": {"child": "arm_r", "connectivity": 4, "min_contact_edges": 2},
            },
            "occlusions": [
                {
                    "id": "occ_arm_l_f1",
                    "part": "arm_l",
                    "occluded_by": "torso",
                    "frames": ["f1"],
                    "region": [0, 0, 16, 16],
                    "coordinate_space": "world_master",
                    "complete_occlusion": True,
                }
            ],
        }),
        encoding="utf-8",
    )
    (ws / "layers.json").write_text(
        json.dumps({
            "schema": "pixelsmith-layers/1",
            "anatomy": "anatomy.json",
            "flip_x_policy": "in_place_same_layer",
            "segments_grid": "master.segments",
            "layers": [{"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255}],
            "segments": {
                "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
                "seg_arm_l": {"part": "arm_l", "layer": "body", "mirror_segment": "seg_arm_r"},
                "seg_arm_r": {"part": "arm_r", "layer": "body", "mirror_segment": "seg_arm_l"},
            },
        }),
        encoding="utf-8",
    )
    # On f1: flip x (so m2_state.inv_sigma("arm_l") == "arm_r") and hide arm_r behind torso
    (ws / "f1.patch").write_text(
        "layer body\nflip x\nown -\nfill 11,6,3,3 .\n",
        encoding="utf-8",
    )
    (ws / "spec.json").write_text(
        json.dumps({
            "name": "mir_occ",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "layers": "layers.json",
            "loop": False,
            "frames": [
                {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
                {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100, "kind": "key"},
            ],
        }),
        encoding="utf-8",
    )
    sp = load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    fr, ops = resolve_frames_with_trace(sp)
    assert fr[1].m2_state is not None and fr[1].m2_state.inv_sigma("arm_l") == "arm_r"
    for ot in (ops, None):
        rep = evaluate_anim_qa(sp, fr, op_table=ot)
        assert not any(f["code"] == "part-missing" and f["part"] == "arm_r" for f in rep["findings"]), rep["findings"]
