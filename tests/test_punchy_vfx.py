"""Tests for Task 6A: Anchor-driven punchy 2D VFX primitives and full patch-replay wiring."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import PatchError, save_parts_grid
from pixelsmith.anchors import build_anchors_doc, resolve_anchor_token, save_anchors
from pixelsmith.anim import (
    build_with_resolved,
    load_spec,
    resolve_frames,
    resolve_frames_with_motion_context,
    resolve_frames_with_trace,
)
from pixelsmith.body_lock import lock_body_layers, verify_body_lock
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.inbetween import _resolve_single_frame_state
from pixelsmith.layers import save_segments_grid, verify_isolated_layer_replay
from pixelsmith.motion_plan import MOTION_PLAN_SCHEMA, MotionPlanError, validate_motion_plan
from pixelsmith.palette import load_palette
from pixelsmith.qa import evaluate_anim_qa
from pixelsmith.rig25d import draft_rig25d_animation, init_rig25d
from pixelsmith.visual_plan import load_visual_plan
from pixelsmith.vfx_ops import (
    VFX_CMD_NAMES,
    VFX_PRIMITIVES,
    parse_vfx_command,
    render_dust_puff,
    render_impact_flash,
    render_shockwave,
    render_smear_fan,
    render_sparks,
    render_vfx_command,
    render_vfx_trail,
)


def _legacy_v151_smear_fan_reference(
    width: int,
    height: int,
    *,
    center: tuple[float, float],
    r_in: float,
    r_out: float,
    angle0_deg: float,
    angle1_deg: float,
    colors: tuple[int, ...],
    style: str = "serrated",
    serration: int = 4,
    taper_power: float = 0.65,
) -> np.ndarray:
    """Exact copy of v1.5.1 `render_smear_fan` math to prove byte-for-byte parity."""
    ri, ro = float(r_in), float(r_out)
    n_ser = int(serration)
    tp = float(taper_power)
    h, w = int(height), int(width)
    out = np.full((h, w), TRANSPARENT, dtype=np.int16)
    cx, cy = float(center[0]), float(center[1])
    a0, a1 = float(angle0_deg), float(angle1_deg)
    span = a1 - a0
    x0 = max(0, int(math.floor(cx - ro)) - 1)
    x1 = min(w - 1, int(math.ceil(cx + ro)) + 1)
    y0 = max(0, int(math.floor(cy - ro)) - 1)
    y1 = min(h - 1, int(math.ceil(cy + ro)) + 1)
    yy, xx = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
    dx = xx.astype(np.float64) - cx
    dy = yy.astype(np.float64) - cy
    rr = np.hypot(dx, dy)
    ang_deg = np.degrees(np.arctan2(dy, dx))
    if span > 0.0:
        rel = np.mod(ang_deg - a0, 360.0)
        t = rel / span
    else:
        rel = np.mod(a0 - ang_deg, 360.0)
        t = rel / (-span)
    in_wedge = (t >= 0.0) & (t <= 1.0) & (rr <= ro + 0.35) & (rr >= max(0.0, ri - 0.35))
    t_cl = np.clip(t, 0.0, 1.0)
    eff_r_in = ri + (ro - ri) * np.power(1.0 - t_cl, 1.0 / max(0.15, tp))
    keep = in_wedge & (rr >= eff_r_in - 0.25)
    u_rad = np.clip((rr - ri) / max(1e-6, ro - ri), 0.0, 1.0)
    if style == "serrated":
        phase = np.mod(u_rad * float(n_ser), 1.0)
        tooth = 1.0 - np.abs(2.0 * phase - 1.0)
        t_cut = 0.32 * tooth * (1.0 - 0.35 * u_rad)
        keep &= (t_cl >= t_cut) | (u_rad >= 0.88)
    elif style == "streaked":
        band_idx = np.floor((rr - ri) * 0.6).astype(np.int64)
        gap = (band_idx % 2 == 1) & (t_cl < 0.62) & (u_rad < 0.86)
        keep &= ~gap
    score = np.clip(0.58 * (1.0 - t_cl) + 0.42 * (1.0 - u_rad), 0.0, 1.0)
    near_lead = (t_cl >= 0.86) | (u_rad >= 0.88)
    score = np.where(near_lead, score * 0.45, score)
    n_cols = len(colors)
    col_lut = np.array(colors, dtype=np.int16)
    c_idx = np.clip((score * float(n_cols) - 1e-9).astype(np.int64), 0, n_cols - 1)
    out_sub = out[y0 : y1 + 1, x0 : x1 + 1]
    out_sub[keep] = col_lut[c_idx[keep]]
    return out


def _draft_rig25d_attack(ws: Path, out_dir: Path) -> Path:
    rig_p = ws / "rig.json"
    rig_doc = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rig_p.write_text(json.dumps(rig_doc, indent=2) + "\n", encoding="utf-8")
    rep = draft_rig25d_animation(rig_p, action="attack", out_dir=out_dir, frames=12)
    return Path(rep["spec"])


def test_anchor_vfx_works_end_to_end_through_motion_ops_and_hide_layer_on_rig25d_spec(tmp_path: Path):
    for cmd_name in ("vfx_trail", "vfx_impact_flash", "vfx_shockwave", "vfx_sparks"):
        assert cmd_name in VFX_CMD_NAMES
    for prim_name in ("trail", "impact_flash", "shockwave", "sparks"):
        assert prim_name in VFX_PRIMITIVES

    ws = tmp_path / "ws_rig_vfx"
    ws.mkdir()
    (ws / ".git").mkdir()
    out_dir = ws / "attack"
    spec_p = _draft_rig25d_attack(ws, out_dir)

    # Lock body layers (adds vfx_back=5, detail_overlay=35, vfx_front=50)
    lock_body_layers(spec_p, workspace_root=ws)
    anc = json.loads((out_dir / "anchors.json").read_text(encoding="utf-8"))
    ground_y = int(anc["ground_y"])
    f0_tip = (anc["frames"]["f0"]["points"]["weapon_tip"]["x"], anc["frames"]["f0"]["points"]["weapon_tip"]["y"])
    f4_tip = (anc["frames"]["f4"]["points"]["weapon_tip"]["x"], anc["frames"]["f4"]["points"]["weapon_tip"]["y"])
    f5_tip = (anc["frames"]["f5"]["points"]["weapon_tip"]["x"], anc["frames"]["f5"]["points"]["weapon_tip"]["y"])
    f6_tip = (anc["frames"]["f6"]["points"]["weapon_tip"]["x"], anc["frames"]["f6"]["points"]["weapon_tip"]["y"])
    assert abs(f4_tip[1] - f0_tip[1]) >= 8.0, "expected f4 weapon_tip to differ markedly from f0"

    f6_patch_p = out_dir / "f6.patch"
    base_f6_txt = f6_patch_p.read_text(encoding="utf-8")
    pass2_cmds = "\n".join([
        "own -",
        "vfx_trail @weapon_tip frames 3 width 5 colors 12,11,10 erode 0.5 hot_edge layer vfx_front",
        "vfx_impact_flash @weapon_tip r 12 style rim_flare colors 12,11 layer detail_overlay",
        "vfx_shockwave @foot_r rx 12 ry 3 debris 5 colors 12,11 layer vfx_front",
        "vfx_sparks @weapon_tip dir 15 spread 40 count 6 size 2 colors 12,11 layer vfx_front",
        "vfx_dust @foot_r r 5 dir left style pushoff colors 13,14 layer vfx_front",
        "",
    ])
    f6_patch_p.write_text(base_f6_txt + "\n" + pass2_cmds, encoding="utf-8")

    spec = load_spec(str(spec_p), workspace_root=str(ws))
    assert spec.motion_plan_spec is not None  # Executes via motion_ops.evaluate_motion_pipeline!
    frames, mctx = resolve_frames_with_motion_context(spec, trace_enabled=True)
    assert mctx is not None
    by_id = {rf.spec.id: rf for rf in frames}
    st6 = by_id["f6"].m2_state
    assert st6 is not None

    # 1. vfx_trail spans sequential f4 -> f5 -> f6 @weapon_tip (NOT collapsing to base="f0"!)
    vf6 = st6.layer_colors["vfx_front"]
    vf_ys, vf_xs = np.nonzero(vf6 >= 0)
    assert len(vf_xs) >= 35
    near_f4 = np.hypot(vf_xs - f4_tip[0], vf_ys - f4_tip[1]) <= 4.5
    near_f5 = np.hypot(vf_xs - f5_tip[0], vf_ys - f5_tip[1]) <= 4.5
    near_f6 = np.hypot(vf_xs - f6_tip[0], vf_ys - f6_tip[1]) <= 4.5
    assert near_f4.any(), f"vfx_trail did not reach f4 weapon_tip={f4_tip} (collapsed to base=f0?)"
    assert near_f5.any(), f"vfx_trail did not pass through f5 weapon_tip={f5_tip}"
    assert near_f6.any(), f"vfx_trail did not reach f6 weapon_tip={f6_tip}"

    # 2. rim_flare paints non-empty pixels strictly on body_mask boundary inside detail_overlay
    det6 = st6.layer_colors["detail_overlay"]
    det_mask = det6 >= 0
    assert int(det_mask.sum()) >= 4, "rim_flare painted 0 pixels on detail_overlay"
    body_mask = np.zeros_like(det_mask, dtype=bool)
    for lid in ("limbs_back", "torso_core", "limbs_front"):
        body_mask |= st6.layer_colors[lid] >= 0
    assert np.all(body_mask[det_mask]), "rim_flare painted outside body_mask"
    # Every rim_flare pixel must lie within 2px of the silhouette edge of body_mask
    pad1 = np.pad(body_mask, 1, constant_values=False)
    rim1 = body_mask & (~pad1[:-2, 1:-1] | ~pad1[2:, 1:-1] | ~pad1[1:-1, :-2] | ~pad1[1:-1, 2:])
    pad2 = np.pad(rim1, 1, constant_values=False)
    rim2 = body_mask & (rim1 | pad2[:-2, 1:-1] | pad2[2:, 1:-1] | pad2[1:-1, :-2] | pad2[1:-1, 2:])
    assert np.all(rim2[det_mask]), "rim_flare painted deep interior pixels instead of 1-2px body rim"
    det_ys, det_xs = np.nonzero(det_mask)
    assert float(np.hypot(det_xs - f6_tip[0], det_ys - f6_tip[1]).max()) <= 12.01
    assert set(np.unique(det6[det_mask]).tolist()) <= {12, 11}

    # 3. vfx_shockwave & vfx_dust paint 0px at y > ground_y (hard floor clamp!)
    if ground_y + 1 < vf6.shape[0]:
        assert not (vf6[ground_y + 1 :, :] >= 0).any(), (
            f"vfx_shockwave/vfx_dust painted pixels below ground_y={ground_y}"
        )

    # 4. verify_body_lock == [] (0 locked-body mutations!) and QA Tier-1 PASS
    assert verify_body_lock(spec, frames) == []
    frames_tr, op_tr = resolve_frames_with_trace(spec)
    vp = load_visual_plan(str(out_dir / "visual_plan.json"), workspace_root=ws)
    qa_rep = evaluate_anim_qa(spec, frames_tr, op_table=op_tr, visual_plan=vp)
    assert qa_rep["tier1_invariants"]["state"] == "PASS"

    # 5. verify_isolated_layer_replay & build_with_resolved(..., hide_layers=("vfx_front",)) succeed cleanly!
    iso_states, replay_findings = verify_isolated_layer_replay(spec, frames, ("vfx_front",))
    assert len(iso_states) == len(frames)
    assert replay_findings == []
    summary, _sp_b, _fr_b, _lint_b = build_with_resolved(
        str(spec_p),
        out_dir=str(tmp_path / "build_out"),
        workspace_root=str(ws),
        hide_layers=("vfx_front",),
    )
    assert summary["replay_findings"] == []

    # 5b. Also exercise layers.py:4228 (non-motion_plan branch of verify_isolated_layer_replay) + inbetween replay!
    spec_nomp = load_spec(str(spec_p), workspace_root=str(ws))
    spec_nomp.motion_plan = None
    spec_nomp.motion_plan_spec = None
    frames_nomp = resolve_frames(spec_nomp)
    iso_nomp, findings_nomp = verify_isolated_layer_replay(spec_nomp, frames_nomp, ("vfx_front",))
    assert len(iso_nomp) == len(frames_nomp)
    assert findings_nomp == []
    # inbetween single-frame helper resolves @weapon_tip patch cleanly too
    rf_inb = _resolve_single_frame_state(
        spec_nomp,
        spec_nomp.frames[6],
        frames_nomp[0],
        f6_patch_p.read_text(encoding="utf-8"),
    )
    assert int((rf_inb.m2_state.layer_colors["vfx_front"] >= 0).sum()) >= 35

    # 3b. Opt-in `--allow-below-ground` allows shockwave & dust below ground_y when explicitly requested
    f6_allow_txt = base_f6_txt + "\n" + "\n".join([
        "own -",
        "vfx_shockwave @foot_r rx 12 ry 4 debris 3 colors 12,11 --allow-below-ground layer vfx_front",
        "vfx_dust @foot_r r 5 dir radial style clump colors 13,14 --allow-below-ground layer vfx_front",
        "",
    ])
    f6_patch_p.write_text(f6_allow_txt, encoding="utf-8")
    spec_allow = load_spec(str(spec_p), workspace_root=str(ws))
    frames_allow, _ = resolve_frames_with_motion_context(spec_allow)
    vf6_allow = {rf.spec.id: rf for rf in frames_allow}["f6"].m2_state.layer_colors["vfx_front"]
    assert (vf6_allow[ground_y + 1 :, :] >= 0).any(), (
        "expected --allow-below-ground to permit pixels at y > ground_y"
    )

    # 6. Pass 3 override_patch also receives anchors_data, ground_y, clamp_ground_y, prev_frame_ids
    (out_dir / "f6_ov.patch").write_text(
        "own -\nvfx_trail @weapon_tip frames 3 width 4 colors 12,11 layer vfx_back\n",
        encoding="utf-8",
    )
    raw_spec = json.loads(spec_p.read_text(encoding="utf-8"))
    raw_spec["frames"][6]["override_patch"] = "f6_ov.patch"
    spec_p.write_text(json.dumps(raw_spec, indent=2) + "\n", encoding="utf-8")
    spec_ov = load_spec(str(spec_p), workspace_root=str(ws))
    frames_ov, _ = resolve_frames_with_motion_context(spec_ov)
    vb6 = {rf.spec.id: rf for rf in frames_ov}["f6"].m2_state.layer_colors["vfx_back"]
    assert int((vb6 >= 0).sum()) >= 15


def test_vfx_smear_fan_default_remains_bit_identical_to_v151_and_erode_chips_tail():
    cols = (12, 10, 9)
    for style in ("solid", "serrated", "streaked"):
        legacy = _legacy_v151_smear_fan_reference(
            64, 64,
            center=(26.0, 34.0),
            r_in=8.0,
            r_out=26.0,
            angle0_deg=-115.0,
            angle1_deg=25.0,
            colors=cols,
            style=style,
            serration=5,
            taper_power=0.65,
        )
        default_out = render_smear_fan(
            64, 64,
            center=(26.0, 34.0),
            r_in=8.0,
            r_out=26.0,
            angle0_deg=-115.0,
            angle1_deg=25.0,
            colors=cols,
            style=style,
            serration=5,
            taper_power=0.65,
        )
        explicit_off = render_smear_fan(
            64, 64,
            center=(26.0, 34.0),
            r_in=8.0,
            r_out=26.0,
            angle0_deg=-115.0,
            angle1_deg=25.0,
            colors=cols,
            style=style,
            serration=5,
            taper_power=0.65,
            erode=0.0,
            hot_edge=False,
        )
        assert np.array_equal(default_out, legacy), f"vfx_smear_fan default drifted from v1.5.1 for style={style}"
        assert np.array_equal(explicit_off, legacy), f"vfx_smear_fan erode=0/hot_edge=False drifted for style={style}"

    # Eroded variant deterministically chips trailing pixels and spawns detached embers
    base_solid = render_smear_fan(
        64, 64, center=(26.0, 34.0), r_in=8.0, r_out=26.0, angle0_deg=-115.0, angle1_deg=25.0,
        colors=cols, style="solid",
    )
    eroded1 = render_smear_fan(
        64, 64, center=(26.0, 34.0), r_in=8.0, r_out=26.0, angle0_deg=-115.0, angle1_deg=25.0,
        colors=cols, style="solid", erode=0.55, hot_edge=True, seed=7,
    )
    eroded2 = render_smear_fan(
        64, 64, center=(26.0, 34.0), r_in=8.0, r_out=26.0, angle0_deg=-115.0, angle1_deg=25.0,
        colors=cols, style="solid", erode=0.55, hot_edge=True, seed=7,
    )
    assert np.array_equal(eroded1, eroded2)
    chipped = (base_solid >= 0) & (eroded1 < 0)
    embers = (base_solid < 0) & (eroded1 >= 0)
    assert int(chipped.sum()) >= 15, "erode=0.55 did not chip trailing smear_fan pixels"
    assert int(embers.sum()) >= 3, "erode=0.55 did not spawn detached embers"
    assert set(np.unique(eroded1[eroded1 >= 0]).tolist()) <= set(cols)

    # Also verify .patch parsing of erode + hot_edge + seed
    parsed_fan = parse_vfx_command(
        "vfx_smear_fan 26,34 r_in 8 r_out 26 from -115 to 25 colors 12,10,9 style solid erode 0.55 hot_edge seed 7",
        16,
        lineno=4,
    )
    assert parsed_fan.params["erode"] == pytest.approx(0.55)
    assert parsed_fan.params["hot_edge"] is True
    assert parsed_fan.params["seed"] == 7
    assert np.array_equal(render_vfx_command(parsed_fan, 64, 64), eroded1)


def test_vfx_dust_legacy_spec_without_fixed_floor_keeps_below_f0_pixels(tmp_path: Path):
    """Condition C3a: ground_policy=None keeps legacy dust below f0 bottom; fixed_floor clamps y <= ground_y."""
    ws = tmp_path / "ws_c3a"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")
    h, w = 48, 48
    c = np.full((h, w), -1, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)
    # Body ends at y=35 (just like test_vfx_crunchy.py:169!)
    c[18:36, 16:28] = 2
    p[18:36, 16:28] = 0
    s[18:36, 16:28] = 0
    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "vfx"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_vfx"])
    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 32}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {},
    }), encoding="utf-8")
    (ws / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "vfx", "name": "VFX", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_vfx": {"part": "vfx", "layer": "vfx", "mirror_segment": None, "ephemeral_vfx": True},
        },
    }), encoding="utf-8")

    # Dust at (18, 36) r=5 paints pixels below f0 bottom y=35 (y=36, 37)
    (ws / "f1.patch").write_text(
        "vfx_dust 18,36 r 5 dir left style pushoff colors d,e layer vfx\n",
        encoding="utf-8",
    )
    # Frame f2 proves @ground_y token STILL resolves even when ground_policy is None!
    (ws / "f2.patch").write_text(
        "vfx_clear layer vfx\nvfx_sparks 20,@ground_y dir -45 spread 30 count 4 colors c,a layer vfx\n",
        encoding="utf-8",
    )

    # Case A: legacy spec (ground_policy omitted / None, ground_y omitted / None)
    spec_legacy_p = ws / "spec_legacy.json"
    spec_legacy_p.write_text(json.dumps({
        "name": "legacy_dust",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 80, "kind": "key"},
            {"id": "f2", "base": "f1", "patch": "f2.patch", "duration_ms": 80, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp_leg = load_spec(str(spec_legacy_p), workspace_root=str(ws))
    fr_leg = resolve_frames(sp_leg)
    vfx_leg = fr_leg[1].m2_state.layer_colors["vfx"]
    expected_unclamped = render_dust_puff(48, 48, center=(18.0, 36.0), radius=5.0, direction="left", colors=(13, 14), style="pushoff")
    assert np.array_equal(vfx_leg, expected_unclamped)
    assert int((vfx_leg[36:, :] >= 0).sum()) > 0, "legacy spec must keep dust pixels below f0 bottom (y=35)"
    # @ground_y resolved cleanly on legacy spec too!
    assert int((fr_leg[2].m2_state.layer_colors["vfx"] >= 0).sum()) > 0

    # Case B: fixed_floor spec clamps automatic vfx_dust strictly to y <= ground_y (35)
    spec_ff_p = ws / "spec_fixed.json"
    spec_ff_p.write_text(json.dumps({
        "name": "fixed_dust",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "ground_policy": "fixed_floor",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 80, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp_ff = load_spec(str(spec_ff_p), workspace_root=str(ws))
    fr_ff = resolve_frames(sp_ff)
    vfx_ff = fr_ff[1].m2_state.layer_colors["vfx"]
    assert int((vfx_ff[:36, :] >= 0).sum()) > 0
    assert int((vfx_ff[36:, :] >= 0).sum()) == 0, "fixed_floor must clamp vfx_dust to y <= ground_y (35)"


def test_unknown_anchor_token_raises_patch_error_with_line_number(tmp_path: Path):
    anc = build_anchors_doc(
        source_backend="pure_2d",
        canvas_size=(32, 32),
        ground_y=28,
        frame_points={"f0": {"weapon_tip": (20.0, 12.0)}},
        frame_bboxes={"f0": [10, 8, 12, 20]},
    )

    with pytest.raises(PatchError) as ei:
        parse_vfx_command(
            "vfx_trail @nonexistent_bone frames 3 width 4 colors c,b",
            16,
            lineno=17,
            frame_id="f0",
            anchors_data=anc,
            ground_y=28,
        )
    assert ei.value.code == "unknown-anchor-reference"
    assert "line 17" in str(ei.value)
    assert "unknown-anchor-reference" in str(ei.value)

    # Also verify @weapon_tip,-2 offset syntax on resolve_anchor_token
    assert resolve_anchor_token("@weapon_tip,-2", frame_id="f0", anchors_data=anc, ground_y=28) == (20.0, 10.0)
    assert resolve_anchor_token("@weapon_tip,+3", frame_id="f0", anchors_data=anc, ground_y=28) == (20.0, 15.0)
    assert resolve_anchor_token("@weapon_tip,14", frame_id="f0", anchors_data=anc, ground_y=28) == (20.0, 14.0)

    # End-to-end through flat spec resolve_frames reports line number + unknown-anchor-reference
    ws = tmp_path / "ws_bad_anc"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")
    c = np.full((32, 32), -1, dtype=np.int16)
    c[10:28, 10:20] = 2
    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_anchors(ws / "anchors.json", anc)
    (ws / "f1.patch").write_text(
        "# comment line 1\n"
        "# comment line 2\n"
        "vfx_sparks @nonexistent_bone dir 0 spread 30 count 4 colors 12,11\n",
        encoding="utf-8",
    )
    (ws / "spec.json").write_text(json.dumps({
        "name": "bad_anc",
        "master": "master.pgrid",
        "anchors": "anchors.json",
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp = load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    with pytest.raises(PatchError) as ei2:
        resolve_frames(sp)
    assert ei2.value.code == "unknown-anchor-reference"
    assert "line 3" in str(ei2.value)
    assert "unknown-anchor-reference" in str(ei2.value)


def test_new_vfx_primitives_unit_styles_f0_fallback_and_validation():
    # vfx_trail: explicit polyline + single-point f0 velocity tail + determinism
    t1 = render_vfx_trail(
        48, 48,
        points=[(10.0, 14.0), (22.0, 20.0), (36.0, 30.0)],
        width_px=5,
        colors=(12, 11, 10),
        erode=0.5,
        hot_edge=True,
        seed=3,
    )
    t2 = render_vfx_trail(
        48, 48,
        points=[(10.0, 14.0), (22.0, 20.0), (36.0, 30.0)],
        width_px=5,
        colors=(12, 11, 10),
        erode=0.5,
        hot_edge=True,
        seed=3,
    )
    assert np.array_equal(t1, t2)
    assert int((t1 >= 0).sum()) >= 30
    assert set(np.unique(t1[t1 >= 0]).tolist()) <= {12, 11, 10}
    assert 12 in set(np.unique(t1[t1 >= 0]).tolist())

    # Single-point f0 with velocity fallback in parse_vfx_command never crashes
    anc_f0 = build_anchors_doc(
        source_backend="pure_2d",
        canvas_size=(48, 48),
        ground_y=42,
        frame_points={"f0": {"weapon_tip": {"x": 24.0, "y": 20.0}}},
        frame_bboxes={"f0": [12, 10, 16, 32]},
    )
    anc_f0["frames"]["f0"]["points"]["weapon_tip"]["vx"] = 6.0
    anc_f0["frames"]["f0"]["points"]["weapon_tip"]["vy"] = 4.0
    p_f0 = parse_vfx_command(
        "vfx_trail @weapon_tip frames 3 width 4 colors 12,11",
        16,
        lineno=1,
        frame_id="f0",
        anchors_data=anc_f0,
        ground_y=42,
        prev_frame_ids=(),
    )
    assert len(p_f0.params["points"]) == 2
    arr_f0 = render_vfx_command(p_f0, 48, 48)
    assert int((arr_f0 >= 0).sum()) >= 8

    # Zero-velocity f0 single point also renders cleanly without crashing
    anc_f0["frames"]["f0"]["points"]["weapon_tip"]["vx"] = 0.0
    anc_f0["frames"]["f0"]["points"]["weapon_tip"]["vy"] = 0.0
    p_f0_zero = parse_vfx_command(
        "vfx_trail @weapon_tip frames 3 width 4 colors 12,11",
        16,
        lineno=1,
        frame_id="f0",
        anchors_data=anc_f0,
        ground_y=42,
        prev_frame_ids=(),
    )
    arr_f0_zero = render_vfx_command(p_f0_zero, 48, 48)
    assert int((arr_f0_zero >= 0).sum()) >= 1

    # impact_flash: star_burst + white_pop
    sb = render_impact_flash(48, 48, center=(24.0, 24.0), radius=10.0, style="star_burst", colors=(12, 11, 10), dir_deg=20.0)
    wp = render_impact_flash(48, 48, center=(24.0, 24.0), radius=10.0, style="white_pop", colors=(12, 11, 10))
    assert int((sb >= 0).sum()) >= 20
    assert int((wp >= 0).sum()) >= 20
    assert not np.array_equal(sb, wp)
    assert set(np.unique(sb[sb >= 0]).tolist()) <= {12, 11, 10}
    assert set(np.unique(wp[wp >= 0]).tolist()) <= {12, 11, 10}

    # shockwave: ground clamp vs allow_below_ground
    sw_clamped = render_shockwave(
        48, 48, center=(24.0, 40.0), rx=12.0, ry=4.0, colors=(12, 11), debris=5, ground_y=40, allow_below_ground=False, seed=2
    )
    sw_open = render_shockwave(
        48, 48, center=(24.0, 40.0), rx=12.0, ry=4.0, colors=(12, 11), debris=5, ground_y=40, allow_below_ground=True, seed=2
    )
    assert int((sw_clamped[:41, :] >= 0).sum()) >= 15
    assert int((sw_clamped[41:, :] >= 0).sum()) == 0
    assert int((sw_open[41:, :] >= 0).sum()) > 0

    # sparks: size 1 vs size 2 + determinism
    sp1 = render_sparks(48, 48, origin=(16.0, 24.0), dir_deg=15.0, spread_deg=45.0, count=6, colors=(12, 11), size=1, length=12.0, seed=4)
    sp2a = render_sparks(48, 48, origin=(16.0, 24.0), dir_deg=15.0, spread_deg=45.0, count=6, colors=(12, 11), size=2, length=12.0, seed=4)
    sp2b = render_sparks(48, 48, origin=(16.0, 24.0), dir_deg=15.0, spread_deg=45.0, count=6, colors=(12, 11), size=2, length=12.0, seed=4)
    assert np.array_equal(sp2a, sp2b)
    assert int((sp1 >= 0).sum()) >= 10
    assert int((sp2a >= 0).sum()) > int((sp1 >= 0).sum())
    assert set(np.unique(sp2a[sp2a >= 0]).tolist()) <= {12, 11}

    # Negative validation
    with pytest.raises(ValueError):
        render_sparks(32, 32, origin=(16, 16), dir_deg=0, spread_deg=30, count=4, colors=(12,), size=3)
    with pytest.raises(ValueError):
        render_impact_flash(32, 32, center=(16, 16), radius=6.0, style="invalid_style", colors=(12,))
    with pytest.raises(ValueError):
        render_smear_fan(32, 32, center=(16, 16), r_in=4.0, r_out=12.0, angle0_deg=0, angle1_deg=90, colors=(12,), erode=1.5)


def test_m1_anchor_vfx_trail_rim_flare_and_ground_clamp(tmp_path: Path):
    """M1 anatomy spec resolves @anchor trails, rim_flare on body_mask, and fixed_floor clamping."""
    ws = tmp_path / "ws_m1_anc"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")
    c = np.full((32, 32), TRANSPARENT, dtype=np.int16)
    p = np.full((32, 32), -1, dtype=np.int16)
    c[10:26, 10:18] = 2
    p[10:26, 10:18] = 0
    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["body", "vfx"])
    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "body": {"parent": None, "topology": "single", "connectivity": 8},
            "vfx": {"parent": None, "topology": {"mode": "multi", "max_components": 32}, "connectivity": 8, "ephemeral_vfx": True},
        },
        "joints": {},
    }), encoding="utf-8")
    anc = build_anchors_doc(
        source_backend="pure_2d",
        canvas_size=(32, 32),
        ground_y=25,
        frame_points={
            "f0": {"weapon_tip": (18.0, 12.0), "foot_r": (16.0, 25.0)},
            "f1": {"weapon_tip": (22.0, 16.0), "foot_r": (16.0, 25.0)},
            "f2": {"weapon_tip": (26.0, 20.0), "foot_r": (16.0, 25.0)},
        },
        frame_bboxes={"f0": [10, 10, 8, 16], "f1": [10, 10, 8, 16], "f2": [10, 10, 8, 16]},
    )
    save_anchors(ws / "anchors.json", anc)
    (ws / "f1.patch").write_text("vfx_trail @weapon_tip frames 2 width 3 colors 12,11 part vfx\n", encoding="utf-8")
    (ws / "f2.patch").write_text(
        "vfx_clear\n"
        "vfx_trail @weapon_tip frames 3 width 3 colors 12,11,10 erode 0.4 hot_edge part vfx\n"
        "vfx_shockwave @foot_r rx 8 ry 3 debris 3 colors 12,11 part vfx\n"
        "vfx_impact_flash 20,16 r 6 style rim_flare colors 12,11 part vfx --over\n",
        encoding="utf-8",
    )
    (ws / "spec.json").write_text(json.dumps({
        "name": "m1_anc_vfx",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "anchors": "anchors.json",
        "ground_policy": "fixed_floor",
        "ground_y": 25,
        "loop": False,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 80, "kind": "key"},
            {"id": "f2", "base": "f0", "patch": "f2.patch", "duration_ms": 80, "kind": "key"},
        ],
    }), encoding="utf-8")

    sp = load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    fr = resolve_frames(sp)
    vfx_idx = sp.anatomy_spec.part_to_idx["vfx"]
    m2_vfx = fr[2].m1_state.part_grid == vfx_idx
    assert int(m2_vfx.sum()) >= 20
    # Shockwave strictly clamped to y <= 25
    assert not (fr[2].grid.data[26:, :] >= 0).any()
    # rim_flare with --over illuminated right-facing edge of body (x=17, y=10..25)
    assert (fr[2].m1_state.part_grid[12:21, 17] == vfx_idx).any()


def test_validate_motion_plan_rejects_patch_only_vfx_primitives_on_vfx_emit():
    """vfx_emit only supports VFX_EMIT_PRIMITIVES; patch-only primitives must fail closed-schema validation."""
    for bad_prim in ("trail", "impact_flash", "shockwave", "sparks"):
        mp_top = {
            "schema": MOTION_PLAN_SCHEMA,
            "execution_profile": "character_action",
            "operators": [
                {
                    "id": f"op_{bad_prim}",
                    "kind": "vfx_emit",
                    "primitive": bad_prim,
                    "colors": ["c", "b"],
                    "center": [16.0, 16.0],
                    "radius": 6.0,
                }
            ],
        }
        with pytest.raises(MotionPlanError) as ei:
            validate_motion_plan(mp_top)
        assert ei.value.code == "invalid-spec-field"

        # Also rejected inside per-frame frame_params overrides
        mp_fp = {
            "schema": MOTION_PLAN_SCHEMA,
            "execution_profile": "character_action",
            "operators": [
                {
                    "id": f"op_fp_{bad_prim}",
                    "kind": "vfx_emit",
                    "primitive": "impact",
                    "colors": ["c", "b"],
                    "frame_params": {
                        "f1": {"primitive": bad_prim, "center": [16.0, 16.0], "radius": 6.0},
                    },
                }
            ],
        }
        with pytest.raises(MotionPlanError) as ei_fp:
            validate_motion_plan(mp_fp)
        assert ei_fp.value.code == "invalid-spec-field"


def test_rim_flare_illuminates_both_facing_rim1_and_rim2_on_straight_edge_leaving_back_unlit():
    """rim_flare lights both 1px rim1 and 2px rim2 along straight vertical edges while back-facing edge stays unlit."""
    bm = np.zeros((32, 32), dtype=bool)
    bm[8:24, 8:18] = True  # 16x10 vertical rectangle: left edge x=8, right edge x=17, inner right rim x=16

    out = render_impact_flash(
        32,
        32,
        center=(22.0, 16.0),
        radius=10.0,
        style="rim_flare",
        colors=(12, 11),
        body_mask=bm,
    )
    # Facing outer rim1 (x=17) illuminated with hot core color 12
    assert (out[10:22, 17] >= 0).all()
    assert 12 in set(np.unique(out[10:22, 17]).tolist())
    # Facing 2nd-pixel inner rim2 (x=16) illuminated with secondary rim color 11 on straight vertical edge
    assert (out[13:20, 16] == 11).all()
    # Back-facing left edge (x=8) and interior deep pixels (x=10..15) stay completely unlit
    assert not (out[:, 8] >= 0).any()
    assert not (out[10:22, 10:16] >= 0).any()
    # Zero leakage outside body_mask
    assert np.all(bm[out >= 0])


