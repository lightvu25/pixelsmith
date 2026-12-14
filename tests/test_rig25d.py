"""Tests for pixelsmith.rig25d (Task 9a): schema, 4 archetypes, keyframe poses, non-clamping IK, CLI."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import PatchError
from pixelsmith.anim import build, load_spec, resolve_frames_with_trace
from pixelsmith.aseprite_io import read_aseprite_rgba
from pixelsmith.cli import main
from pixelsmith.gate import run_gate
from pixelsmith.grid import Grid
from pixelsmith.palette import load_palette, to_hex
from pixelsmith.patch import apply_patch
from pixelsmith.provenance import (
    BuildOpTable,
    LINEAGE_LOCAL_DEFORM,
    LINEAGE_PATCH_PAINT,
    PixelLineageLayer,
)
from pixelsmith.qa import evaluate_anim_qa
from pixelsmith.rig25d import (
    ARCHETYPES,
    RIG25D_SCHEMA,
    Rig25DError,
    draft_rig25d_animation,
    init_rig25d,
    interpolate_pose,
    sample_action_poses,
    validate_rig25d,
)


# ---------------------------------------------------------------------------
# (a) 4 archetypes & default palette & closed-key starter pose tables
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("archetype", ARCHETYPES)
def test_init_all_four_archetypes_valid_and_default_sweetie16(archetype: str):
    assert set(ARCHETYPES) == {"humanoid", "heavy_boss", "quadruped", "slime_blob"}
    rig = init_rig25d(archetype=archetype)
    assert rig["schema"] == RIG25D_SCHEMA
    assert rig["archetype"] == archetype
    assert rig["canvas_size"] == [64, 64]

    expected_sweetie16 = [to_hex(c) for c in load_palette("sweetie16")]
    assert rig["palette"] == expected_sweetie16

    assert len(rig["actions"]) >= 4
    for action_name, keyframes in rig["actions"].items():
        assert 4 <= len(keyframes) <= 8, f"{archetype}.{action_name} must have 4-8 keyframes"
        for kf in keyframes:
            assert "torso_yaw_deg" in kf
            assert "torso_lean_deg" in kf
            assert "ik_targets" in kf
            assert isinstance(kf["ik_targets"], dict) and len(kf["ik_targets"]) >= 1

    rep = validate_rig25d(rig)
    assert rep["schema"] == RIG25D_SCHEMA
    assert rep["archetype"] == archetype
    assert rep["ik_ok"] is True
    assert rep["unreachable_count"] == 0
    assert len(rep["ik_diagnostics"]) >= 4
    assert all(d["constraints_status"] == "SATISFIED" for d in rep["ik_diagnostics"])


def test_init_custom_size_and_palette_scales_cleanly():
    custom_pal = [(10, 20, 30), (240, 240, 240)]
    rig = init_rig25d(archetype="humanoid", canvas_size=(32, 32), palette=custom_pal)
    assert rig["canvas_size"] == [32, 32]
    assert rig["palette"] == ["#0a141e", "#f0f0f0"]
    rep = validate_rig25d(rig)
    assert rep["ik_ok"] is True
    assert rep["unreachable_count"] == 0


# ---------------------------------------------------------------------------
# (b) Exact solve_two_bone_2d keys & zero silent IK clamping
# ---------------------------------------------------------------------------


def test_unreachable_hand_r_reports_beyond_max_reach_and_raw_residual():
    rig = init_rig25d(archetype="humanoid")
    rig["actions"]["idle"][0]["ik_targets"]["hand_r"] = [500.0, 500.0]

    rep = validate_rig25d(rig)
    assert rep["ik_ok"] is False
    assert rep["unreachable_count"] >= 1

    matches = [
        u
        for u in rep["ik_diagnostics"]
        if u["action"] == "idle" and u["frame_index"] == 0 and u["chain"] == "hand_r"
    ]
    assert len(matches) == 1
    u = matches[0]
    assert u["reachability_state"] == "BEYOND_MAX_REACH"
    assert u["constraints_status"] == "VIOLATED"
    assert u["raw_residual_px"] > 10.0
    assert tuple(u["requested_target"]) == (500.0, 500.0)


# ---------------------------------------------------------------------------
# (c) Negative fail-closed validation
# ---------------------------------------------------------------------------


def test_init_rejects_unknown_archetype_and_bad_inputs():
    with pytest.raises(Rig25DError):
        init_rig25d(archetype="mech_dragon")
    with pytest.raises(Rig25DError):
        init_rig25d(archetype="humanoid", canvas_size=(0, 64))
    with pytest.raises(Rig25DError):
        init_rig25d(archetype="humanoid", palette=[])


def test_validate_rejects_unknown_archetype():
    rig = init_rig25d(archetype="humanoid")
    rig["archetype"] = "centaur"
    with pytest.raises(Rig25DError):
        validate_rig25d(rig)


def test_validate_rejects_unknown_schema_keys():
    rig = init_rig25d(archetype="humanoid")
    bad_top = copy.deepcopy(rig)
    bad_top["unexpected_key"] = 123
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_top)

    bad_pose = copy.deepcopy(rig)
    bad_pose["actions"]["idle"][0]["extra_pose_field"] = True
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_pose)

    bad_chain = copy.deepcopy(rig)
    bad_chain["actions"]["idle"][0]["ik_targets"]["tail_tip"] = [0.0, 0.0]
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_chain)


@pytest.mark.parametrize("bad_key", ["approved", "approval_status", "approvalGate"])
def test_validate_rejects_approval_keys_anywhere(bad_key: str):
    rig = init_rig25d(archetype="humanoid")
    rig_top = copy.deepcopy(rig)
    rig_top[bad_key] = True
    with pytest.raises(Rig25DError):
        validate_rig25d(rig_top)

    rig_nested = copy.deepcopy(rig)
    rig_nested["actions"]["idle"][0][bad_key] = "yes"
    with pytest.raises(Rig25DError):
        validate_rig25d(rig_nested)


def test_validate_rejects_bad_schema_and_non_monotonic_timestamps():
    rig = init_rig25d(archetype="humanoid")
    bad_schema = copy.deepcopy(rig)
    bad_schema["schema"] = "pixelsmith-rig25d/99"
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_schema)

    bad_t = copy.deepcopy(rig)
    bad_t["actions"]["idle"][1]["t"] = 0.9
    bad_t["actions"]["idle"][2]["t"] = 0.2
    with pytest.raises(Rig25DError):
        validate_rig25d(bad_t)


# ---------------------------------------------------------------------------
# (d) Pose interpolation helpers (ready for Part B)
# ---------------------------------------------------------------------------


def test_interpolate_and_sample_poses():
    rig = init_rig25d(archetype="humanoid")
    p0 = interpolate_pose(rig, "walk", 0.0)
    p_mid = interpolate_pose(rig, "walk", 0.5)
    assert "torso_yaw_deg" in p0 and "torso_lean_deg" in p0 and "ik_targets" in p0
    assert set(p_mid["ik_targets"].keys()) == set(rig["actions"]["walk"][0]["ik_targets"].keys())

    sampled = sample_action_poses(rig, "attack", 6)
    assert len(sampled) == 6

    with pytest.raises(Rig25DError):
        interpolate_pose(rig, "nonexistent_action", 0.5)


# ---------------------------------------------------------------------------
# (e) CLI: pixelsmith rig init + pixelsmith rig check
# ---------------------------------------------------------------------------


def test_cli_rig_init_and_check_roundtrip_and_rejections(tmp_path, capsys):
    rig_path = tmp_path / "hero_rig.json"
    rc = main(["rig", "init", str(rig_path), "--archetype", "heavy_boss", "--size", "48x48", "--palette", "pico8"])
    assert rc == 0
    assert rig_path.is_file()
    out = capsys.readouterr().out
    assert "pixelsmith-rig25d/1" in out

    # Valid rig check exits 0 and emits valid --json report
    assert main(["rig", "check", str(rig_path), "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["archetype"] == "heavy_boss"
    assert rep["ik_ok"] is True

    # Unreachable IK target exits non-zero (1) and surfaces BEYOND_MAX_REACH
    data = json.loads(rig_path.read_text(encoding="utf-8"))
    data["actions"]["idle"][0]["ik_targets"]["hand_r"] = [500.0, 500.0]
    bad_ik_path = tmp_path / "bad_ik.json"
    bad_ik_path.write_text(json.dumps(data), encoding="utf-8")
    rc_bad_ik = main(["rig", "check", str(bad_ik_path)])
    assert rc_bad_ik != 0
    assert "BEYOND_MAX_REACH" in capsys.readouterr().out

    # Schema-invalid / approval-key rig exits non-zero (2)
    data["approved"] = True
    bad_schema_path = tmp_path / "bad_schema.json"
    bad_schema_path.write_text(json.dumps(data), encoding="utf-8")
    rc_bad_schema = main(["rig", "check", str(bad_schema_path)])
    assert rc_bad_schema != 0
    assert "error:" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# (f) Task 9a Polish: squash > 0, upfront interpolate_pose checks, symlink safety
# ---------------------------------------------------------------------------


def test_rig25d_validation_and_interpolation_polish(tmp_path: Path):
    rig = init_rig25d(archetype="humanoid")

    for bad_sq in ([0.0, 1.0], [1.0, -0.25]):
        bad_rig = copy.deepcopy(rig)
        bad_rig["actions"]["idle"][0]["squash"] = bad_sq
        with pytest.raises(Rig25DError):
            validate_rig25d(bad_rig)

    # Upfront easing, bool t, and bool loop checks even at boundary t=0.0 / single-keyframe
    with pytest.raises(Rig25DError):
        interpolate_pose(rig, "walk", 0.0, easing="cubic")
    with pytest.raises(Rig25DError):
        interpolate_pose(rig, "walk", 1.0, easing="bounce")
    with pytest.raises(Rig25DError):
        interpolate_pose(rig, "walk", True)  # type: ignore[arg-type]
    with pytest.raises(Rig25DError):
        interpolate_pose(rig, "walk", 0.5, loop="yes")  # type: ignore[arg-type]

    # Dir passed where rig file expected fails cleanly
    d = tmp_path / "not_a_file"
    d.mkdir()
    assert main(["rig", "check", str(d)]) != 0
    assert main(["rig", "init", str(d)]) != 0


# ---------------------------------------------------------------------------
# (g) Part B: .patch --deform / deform_clear & Provenance Isolation
# ---------------------------------------------------------------------------


def test_patch_deform_flag_and_provenance_isolation(tmp_path: Path):
    pal = load_palette("sweetie16")
    g = Grid.blank(16, 16, pal)
    g.data[4:10, 4:10] = 2

    # 1. Flat patch: standard at/fill WITHOUT --deform still stamps LINEAGE_PATCH_PAINT (4)
    ot_std = BuildOpTable("std_flat")
    lin0 = PixelLineageLayer.init_master(g.data)
    res_std = apply_patch(
        g,
        "at 1,1\n33\n33\n\nfill 12,12,2,2 4\n",
        base_lineage=lin0,
        op_table=ot_std,
        frame_id="f1",
    )
    assert res_std.lineage is not None
    assert int(res_std.lineage.lineage_class[1, 1]) == LINEAGE_PATCH_PAINT
    assert int(res_std.lineage.lineage_class[12, 12]) == LINEAGE_PATCH_PAINT
    assert not (res_std.lineage.lineage_class == LINEAGE_LOCAL_DEFORM).any()

    # 2. Flat patch: --deform on at/fill stamps LINEAGE_LOCAL_DEFORM (10); deform_clear records deform_clear
    ot_def = BuildOpTable("def_flat")
    res_def = apply_patch(
        g,
        "deform_clear 4,4,2,2\nat 1,1 --deform\n33\n33\n\nfill 12,12,2,2 4 --deform\n",
        base_lineage=PixelLineageLayer.init_master(g.data),
        op_table=ot_def,
        frame_id="f1",
    )
    assert res_def.lineage is not None
    assert int(res_def.lineage.lineage_class[1, 1]) == LINEAGE_LOCAL_DEFORM
    assert int(res_def.lineage.lineage_class[12, 12]) == LINEAGE_LOCAL_DEFORM
    assert int(res_def.grid.data[4, 4]) == -1
    assert any(op.op_kind == "deform_clear" for op in ot_def.ops)

    # Bad --deform / deform_clear tokens fail closed with PatchError
    with pytest.raises(PatchError):
        apply_patch(g, "at 1,1 --unknown\n3\n")
    with pytest.raises(PatchError):
        apply_patch(g, "deform_clear 0,0,2,2 layer torso\n")


def test_m2_deform_clear_exempts_swap_while_standard_erase_and_paint_still_fire(tmp_path: Path):
    from pixelsmith.anatomy import save_parts_grid
    from pixelsmith.layers import save_segments_grid

    ws = tmp_path / "ws_m2_iso"
    ws.mkdir()
    (ws / ".git").mkdir()
    pal = load_palette("sweetie16")

    c = np.full((16, 16), -1, dtype=np.int16)
    p = np.full((16, 16), -1, dtype=np.int16)
    s = np.full((16, 16), -1, dtype=np.int16)
    c[4:12, 4:10] = 2
    p[4:12, 4:10] = 0
    s[4:12, 4:10] = 0
    c[6:10, 10:13] = 4
    p[6:10, 10:13] = 1
    s[6:10, 10:13] = 1

    Grid(c, pal).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "hand_r"])
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_hand_r_fg", "seg_hand_r_bg"])
    (ws / "anatomy.json").write_text(json.dumps({
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8},
            "hand_r": {"parent": "torso", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
        },
        "joints": {"j_hr": {"child": "hand_r", "connectivity": 8, "min_contact_edges": 1}},
    }), encoding="utf-8")
    (ws / "layers.json").write_text(json.dumps({
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "limbs_back", "name": "Back", "z": 10, "visible": True, "opacity": 255},
            {"id": "torso_core", "name": "Torso", "z": 20, "visible": True, "opacity": 255},
            {"id": "limbs_front", "name": "Front", "z": 30, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "torso_core", "mirror_segment": None},
            "seg_hand_r_fg": {"part": "hand_r", "layer": "limbs_front", "mirror_segment": None},
            "seg_hand_r_bg": {"part": "hand_r", "layer": "limbs_back", "mirror_segment": None},
        },
    }), encoding="utf-8")

    # Standard regression patch WITHOUT --deform / deform_clear MUST STILL emit stationary-erase & isolated-patch-paint
    (ws / "f1_std.patch").write_text(
        "layer limbs_front\nfill 11,7,2,2 .\nown hand_r\nat 1,1\n44\n44\n\n",
        encoding="utf-8",
    )
    (ws / "spec_std.json").write_text(json.dumps({
        "name": "std_reg",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1_std.patch", "duration_ms": 100, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp_std = load_spec(str(ws / "spec_std.json"), workspace_root=str(ws))
    fr_std, ot_std = resolve_frames_with_trace(sp_std)
    qa_std = evaluate_anim_qa(sp_std, fr_std, op_table=ot_std)
    subcodes_std = {f.get("subcode") for f in qa_std["findings"] if f.get("code") == "pixel-conservation-anomaly"}
    assert "stationary-erase" in subcodes_std
    assert "isolated-patch-paint" in subcodes_std

    # Deform swap patch WITH deform_clear + at ... --deform MUST NOT trigger stationary-erase or isolated-patch-paint
    (ws / "f1_def.patch").write_text(
        "deform_clear 10,6,3,4 segment seg_hand_r_fg\n"
        "layer limbs_back\n"
        "own hand_r\n"
        "at 9,6 --deform\n444\n444\n444\n444\n\n",
        encoding="utf-8",
    )
    (ws / "spec_def.json").write_text(json.dumps({
        "name": "def_ok",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1_def.patch", "duration_ms": 100, "kind": "key"},
        ],
    }), encoding="utf-8")
    sp_def = load_spec(str(ws / "spec_def.json"), workspace_root=str(ws))
    fr_def, ot_def = resolve_frames_with_trace(sp_def)
    assert (fr_def[1].lineage.lineage_class == LINEAGE_LOCAL_DEFORM).any()
    qa_def = evaluate_anim_qa(sp_def, fr_def, op_table=ot_def)
    subcodes_def = {f.get("subcode") for f in qa_def["findings"] if f.get("code") == "pixel-conservation-anomaly"}
    assert "stationary-erase" not in subcodes_def
    assert "isolated-patch-paint" not in subcodes_def


# ---------------------------------------------------------------------------
# (h) Part B: 2.5D Rasterizer & Editable M2 Emitter across all 4 archetypes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("archetype", "action", "crossing_limb"),
    [
        ("humanoid", "attack", "hand_r"),
        ("heavy_boss", "attack", "hand_r"),
        ("quadruped", "walk", "fore_l"),
        ("slime_blob", "walk", "pseudopod_l"),
    ],
)
def test_draft_rig25d_animation_all_archetypes_m2_gate_and_aseprite(
    tmp_path: Path, archetype: str, action: str, crossing_limb: str
):
    ws = tmp_path / f"ws_{archetype}_{action}"
    ws.mkdir()
    (ws / ".git").mkdir()

    rig = init_rig25d(archetype=archetype)
    rig_path = ws / f"{archetype}_rig.json"
    rig_path.write_text(json.dumps(rig, indent=2), encoding="utf-8")

    anim_dir = ws / f"{archetype}_{action}"
    rep = draft_rig25d_animation(rig_path, action=action, out_dir=anim_dir)
    assert rep["archetype"] == archetype
    assert rep["action"] == action
    assert rep["frames"] == 12

    for req_file in (
        "spec.json",
        "anatomy.json",
        "layers.json",
        "anatomy.lock.json",
        "visual_plan.json",
        "choreography.json",
        "motion_plan.json",
        "master.pgrid",
        "master.parts",
        "master.segments",
    ):
        assert (anim_dir / req_file).is_file(), f"missing {req_file}"

    spec = load_spec(str(anim_dir / "spec.json"))
    frames, op_table = resolve_frames_with_trace(spec)
    assert len(frames) == 12
    assert spec.layers_spec is not None and "vfx" in spec.layers_spec.layer_ids
    assert {"limbs_back", "torso_core", "limbs_front", "vfx"}.issubset(set(spec.layers_spec.layer_ids))

    # Crossing / deformed pixels carry LINEAGE_LOCAL_DEFORM (10) with zero UNKNOWN opaque pixels
    assert any((rf.lineage.lineage_class == LINEAGE_LOCAL_DEFORM).any() for rf in frames[1:])
    assert all(rf.lineage.unknown_opaque_count(rf.grid.data >= 0) == 0 for rf in frames)

    # Torso undergoes genuine non-static >= 1px / yaw shift across poses
    anat = spec.anatomy_spec
    assert anat is not None
    torso_idx = anat.part_to_idx["torso"]
    torso_masks = [
        (rf.m2_state.layer_parts["torso_core"] == torso_idx) & (rf.m2_state.layer_colors["torso_core"] >= 0)
        for rf in frames
    ]
    assert torso_masks[0].any()
    max_torso_xor = max(int((m ^ torso_masks[0]).sum()) for m in torso_masks[1:])
    assert max_torso_xor >= 4, f"{archetype}.{action} torso stayed frozen (max_xor={max_torso_xor})"

    # Crossing limb switches fg/bg layer visibility cleanly across poses without vanishing
    limb_idx = anat.part_to_idx[crossing_limb]
    saw_fg = False
    saw_bg = False
    for rf in frames:
        m_fg = (rf.m2_state.layer_parts["limbs_front"] == limb_idx) & (rf.m2_state.layer_colors["limbs_front"] >= 0)
        m_bg = (rf.m2_state.layer_parts["limbs_back"] == limb_idx) & (rf.m2_state.layer_colors["limbs_back"] >= 0)
        assert (m_fg | m_bg).any(), f"{crossing_limb} lost all pixels on {rf.spec.id}"
        if m_fg.any():
            saw_fg = True
        if m_bg.any():
            saw_bg = True
    assert saw_fg and saw_bg, f"{crossing_limb} never crossed fg/bg in {archetype}.{action}"

    # Attack includes declared ephemeral vfx pixels and clears them by recovery
    if action == "attack":
        vfx_counts = [int((rf.m2_state.layer_colors["vfx"] >= 0).sum()) for rf in frames]
        assert max(vfx_counts) > 0
        assert vfx_counts[-1] == 0

    # QA sees zero stationary-erase / isolated-patch-paint
    vp_obj = json.loads((anim_dir / "visual_plan.json").read_text(encoding="utf-8"))
    ch_obj = json.loads((anim_dir / "choreography.json").read_text(encoding="utf-8"))
    qa_rep = evaluate_anim_qa(spec, frames, op_table=op_table, visual_plan=vp_obj, choreo=ch_obj)
    subcodes = {f.get("subcode") for f in qa_rep["findings"] if f.get("code") == "pixel-conservation-anomaly"}
    assert "stationary-erase" not in subcodes
    assert "isolated-patch-paint" not in subcodes

    # Unified DoD gate passes cleanly (tier1_state == PASS, tier2_state == PASS)
    gate_rep = run_gate(anim_dir / "spec.json", profile="review", build_missing=True)
    assert gate_rep["deliverables"][0]["tier1_state"] == "PASS", gate_rep["deliverables"][0]["messages"]
    assert gate_rep["deliverables"][0]["tier2_state"] == "PASS", gate_rep["deliverables"][0]["messages"]

    # Editable M2 --aseprite export roundtrips all 4 layers and 12 frames
    bsum = build(str(anim_dir / "spec.json"), out_dir=str(anim_dir / "out_ase"), workspace_root=str(ws), trace_enabled=True, aseprite=True)
    ase_p = Path(bsum["files"]["aseprite"])
    assert ase_p.is_file()
    doc = read_aseprite_rgba(ase_p)
    assert len(doc.frame_durations_ms) == 12
    assert len(doc.composite_rgba) == 12
    assert [ly.name for ly in doc.layers] == ["limbs_back", "torso_core", "limbs_front", "vfx"]
    assert set(doc.layer_rgba.keys()) == {"limbs_back", "torso_core", "limbs_front", "vfx"}


def test_draft_rig25d_negative_and_cli_roundtrip(tmp_path: Path, capsys):
    rig_path = tmp_path / "hero.json"
    assert main(["rig", "init", str(rig_path), "--archetype", "humanoid"]) == 0
    capsys.readouterr()

    with pytest.raises(Rig25DError):
        draft_rig25d_animation(rig_path, action="nonexistent_action", out_dir=tmp_path / "bad_act")
    with pytest.raises(Rig25DError):
        draft_rig25d_animation(rig_path, action="attack", out_dir=tmp_path / "bad_frames", frames=2)

    out_cli = tmp_path / "cli_attack"
    rc = main(["rig", "draft", str(rig_path), "--action", "attack", "--out", str(out_cli), "--frames", "12", "--json"])
    assert rc == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["archetype"] == "humanoid"
    assert rep["action"] == "attack"
    assert rep["frames"] == 12
    assert Path(rep["spec"]).is_file()

    # Standalone (no .git) gate passes cleanly on CLI-drafted output
    gate_rep = run_gate(out_cli / "spec.json", profile="review", build_missing=True)
    assert gate_rep["deliverables"][0]["tier1_state"] == "PASS", gate_rep["deliverables"][0]["messages"]
    assert gate_rep["deliverables"][0]["tier2_state"] == "PASS", gate_rep["deliverables"][0]["messages"]
