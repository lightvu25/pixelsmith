"""Tests for Task 3: Unified pixelsmith-anchors/1 contract, flat/M1/M2 containment, and unified rig.json extensions."""
from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from conftest import ROOT
from pixelsmith.anatomy import SpecError
from pixelsmith.anim import load_spec, resolve_frames, resolve_frames_with_trace
from pixelsmith.gate import run_gate
from pixelsmith.grid import Grid, load_grid
from pixelsmith.ground import evaluate_ground_plane, resolve_ground_y
from pixelsmith.palette import load_palette
from pixelsmith.qa import evaluate_anim_qa
from pixelsmith.rig25d import Rig25DError, draft_rig25d_animation, init_rig25d, validate_rig25d


def _make_simple_flat_workspace(ws: Path, *, anchors_ref: str | None = None, create_anchors: bool = False) -> Path:
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")[:6]
    arr = np.full((32, 32), -1, dtype=np.int16)
    arr[10:26, 10:22] = 1
    arr[12:24, 12:20] = 2
    anim_dir = ws / "anims" / "idle"
    anim_dir.mkdir(parents=True, exist_ok=True)
    Grid(arr, pal).save(str(ws / "master.pgrid"))
    (anim_dir / "f1.patch").write_text("shift 0,-1\n", encoding="utf-8")
    spec_obj: dict = {
        "name": "flat_test",
        "master": "../../master.pgrid",
        "style": "limited",
        "loop": True,
        "anchor": "bottom",
        "ground_policy": "fixed_floor",
        "ppu": 16,
        "pivot": "bottom",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 120, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 120, "kind": "key"},
        ],
    }
    if anchors_ref is not None:
        spec_obj["anchors"] = anchors_ref
    if create_anchors and anchors_ref is not None:
        from pixelsmith.anchors import build_anchors_doc, save_anchors

        doc = build_anchors_doc(
            source_backend="pure_2d",
            canvas_size=(32, 32),
            ground_y=25,
            frame_points={
                "f0": {"torso_center": {"x": 16.0, "y": 18.0}, "foot_l": {"x": 13.0, "y": 25.0}},
                "f1": {"torso_center": {"x": 16.0, "y": 17.0}, "foot_l": {"x": 13.0, "y": 24.0}},
            },
            frame_bboxes={"f0": [10, 10, 12, 16], "f1": [10, 9, 12, 16]},
        )
        save_anchors(anim_dir / anchors_ref, doc)
    spec_p = anim_dir / "spec.json"
    spec_p.write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")
    return spec_p


def test_anchors_schema_validates_computes_velocities_and_resolves_offset_tokens(tmp_path: Path):
    from pixelsmith.anchors import (
        ANCHORS_SCHEMA,
        ATTACHMENT_SHAPES,
        build_anchors_doc,
        load_anchors,
        resolve_anchor_token,
        save_anchors,
        validate_anchors,
    )

    assert ANCHORS_SCHEMA == "pixelsmith-anchors/1"
    assert ATTACHMENT_SHAPES == ("blade", "staff", "shield", "cape", "horn", "pauldron")

    doc = build_anchors_doc(
        source_backend="python_25d",
        canvas_size=(64, 64),
        ground_y=58,
        frame_points={
            "f0": {
                "torso_center": {"x": 32.0, "y": 34.0, "z_layer": "torso_core", "visible": True},
                "weapon_tip": {"x": 40.0, "y": 28.0, "z_layer": "limbs_front"},
                "foot_r": {"x": 36.0, "y": 58.0},
            },
            "f1": {
                "torso_center": {"x": 33.5, "y": 33.0, "z_layer": "torso_core", "visible": True},
                "weapon_tip": {"x": 48.0, "y": 22.0, "z_layer": "limbs_front"},
                "foot_r": {"x": 37.0, "y": 56.0},
            },
            "f2": {
                "torso_center": {"x": 34.0, "y": 34.0, "z_layer": "torso_core", "visible": True},
                "weapon_tip": {"x": 52.0, "y": 32.0, "z_layer": "limbs_front"},
                "foot_r": {"x": 38.0, "y": 58.0},
            },
        },
        frame_bboxes={
            "f0": [18, 12, 28, 47],
            "f1": [19, 11, 30, 46],
            "f2": [20, 12, 33, 47],
        },
    )

    out_p = save_anchors(tmp_path / "anchors.json", doc)
    loaded = load_anchors(out_p)
    assert loaded["schema"] == ANCHORS_SCHEMA
    assert loaded["canvas_size"] == [64, 64]
    assert loaded["ground_y"] == 58

    # Finite-difference velocities (0.0 on f0, x[k]-x[k-1] and y[k]-y[k-1] on f1/f2)
    assert loaded["frames"]["f0"]["points"]["weapon_tip"]["vx"] == 0.0
    assert loaded["frames"]["f0"]["points"]["weapon_tip"]["vy"] == 0.0
    assert loaded["frames"]["f1"]["points"]["weapon_tip"]["vx"] == pytest.approx(8.0)
    assert loaded["frames"]["f1"]["points"]["weapon_tip"]["vy"] == pytest.approx(-6.0)
    assert loaded["frames"]["f2"]["points"]["weapon_tip"]["vx"] == pytest.approx(4.0)
    assert loaded["frames"]["f2"]["points"]["weapon_tip"]["vy"] == pytest.approx(10.0)
    assert loaded["frames"]["f1"]["points"]["torso_center"]["vx"] == pytest.approx(1.5)
    assert loaded["frames"]["f1"]["points"]["torso_center"]["vy"] == pytest.approx(-1.0)

    # Token resolution
    assert resolve_anchor_token("@weapon_tip", frame_id="f1", anchors_data=loaded, ground_y=58) == (48.0, 22.0)
    assert resolve_anchor_token("@weapon_tip+3,-2", frame_id="f1", anchors_data=loaded, ground_y=58) == (51.0, 20.0)
    assert resolve_anchor_token("@foot_r-3,+1", frame_id="f0", anchors_data=loaded, ground_y=58) == (33.0, 59.0)
    assert resolve_anchor_token("32,@ground_y", frame_id="f1", anchors_data=loaded, ground_y=58) == (32.0, 58.0)
    assert resolve_anchor_token("32,@ground_y-2", frame_id="f1", anchors_data=loaded, ground_y=58) == (32.0, 56.0)
    assert resolve_anchor_token("@torso_center,@ground_y", frame_id="f1", anchors_data=loaded, ground_y=58) == (33.5, 58.0)

    # Unknown anchor / missing anchors_data / missing frame / missing ground_y -> unknown-anchor-reference
    with pytest.raises(SpecError) as ei_bad:
        resolve_anchor_token("@bad_anchor", frame_id="f1", anchors_data=loaded, ground_y=58)
    assert ei_bad.value.code == "unknown-anchor-reference"

    with pytest.raises(SpecError) as ei_none:
        resolve_anchor_token("@weapon_tip", frame_id="f1", anchors_data=None, ground_y=58)
    assert ei_none.value.code == "unknown-anchor-reference"

    with pytest.raises(SpecError) as ei_fid:
        resolve_anchor_token("@weapon_tip", frame_id="f99", anchors_data=loaded, ground_y=58)
    assert ei_fid.value.code == "unknown-anchor-reference"

    with pytest.raises(SpecError) as ei_gy:
        resolve_anchor_token("32,@ground_y", frame_id="f1", anchors_data=loaded, ground_y=None)
    assert ei_gy.value.code == "unknown-anchor-reference"

    # Closed schema & approval-key rejection
    bad_top = copy.deepcopy(loaded)
    bad_top["unexpected"] = 123
    with pytest.raises(SpecError) as ei_unk:
        validate_anchors(bad_top)
    assert ei_unk.value.code == "unknown-schema-field"

    bad_pt = copy.deepcopy(loaded)
    bad_pt["frames"]["f0"]["points"]["weapon_tip"]["bogus"] = 1
    with pytest.raises(SpecError) as ei_pt:
        validate_anchors(bad_pt)
    assert ei_pt.value.code == "unknown-schema-field"

    bad_app = copy.deepcopy(loaded)
    bad_app["approved"] = True
    with pytest.raises(SpecError) as ei_app:
        validate_anchors(bad_app)
    assert ei_app.value.code == "ai-approval-field-forbidden"

    bad_gy_oob = copy.deepcopy(loaded)
    bad_gy_oob["ground_y"] = 64
    with pytest.raises(SpecError) as ei_oob:
        validate_anchors(bad_gy_oob)
    assert ei_oob.value.code == "invalid-spec-field"


def test_extract_anchors_from_frames_works_on_flat_and_rigged_specs():
    from pixelsmith.anchors import ANCHORS_SCHEMA, extract_anchors_from_frames, validate_anchors

    # 1. Flat spec: examples/slime/anims/idle/spec.json
    slime_spec = load_spec(str(ROOT / "examples" / "slime" / "anims" / "idle" / "spec.json"), workspace_root=str(ROOT))
    slime_frames = resolve_frames(slime_spec)
    slime_gy = resolve_ground_y(slime_spec, slime_frames)
    assert slime_gy is not None
    slime_doc = extract_anchors_from_frames(slime_spec, slime_frames, ground_y=slime_gy)
    validate_anchors(slime_doc)
    assert slime_doc["schema"] == ANCHORS_SCHEMA
    assert slime_doc["ground_y"] == slime_gy
    assert len(slime_doc["frames"]) == len(slime_frames)
    for rf in slime_frames:
        pts = slime_doc["frames"][rf.spec.id]["points"]
        for req_pt in ("torso_center", "head", "weapon_tip", "foot_l", "foot_r"):
            assert req_pt in pts, f"flat slime frame {rf.spec.id} missing {req_pt}"

    # 2. Rigged M2 spec: examples/player_rigged/anims/sword_slash/spec.json (and idle_breathe)
    for anim_name in ("sword_slash", "idle_breathe"):
        pr_spec = load_spec(
            str(ROOT / "examples" / "player_rigged" / "anims" / anim_name / "spec.json"),
            workspace_root=str(ROOT),
        )
        pr_frames = resolve_frames(pr_spec)
        pr_gy = resolve_ground_y(pr_spec, pr_frames)
        assert pr_gy is not None
        pr_doc = extract_anchors_from_frames(pr_spec, pr_frames, ground_y=pr_gy)
        validate_anchors(pr_doc)
        assert pr_doc["ground_y"] == pr_gy
        assert len(pr_doc["frames"]) == len(pr_frames)
        for rf in pr_frames:
            pts = pr_doc["frames"][rf.spec.id]["points"]
            for req_pt in ("torso_center", "head", "weapon_tip", "foot_l", "foot_r"):
                assert req_pt in pts, f"player_rigged/{anim_name} {rf.spec.id} missing {req_pt}"
    # Verify sword_slash weapon_tip actually moves across frames
    slash_spec = load_spec(
        str(ROOT / "examples" / "player_rigged" / "anims" / "sword_slash" / "spec.json"),
        workspace_root=str(ROOT),
    )
    slash_frames = resolve_frames(slash_spec)
    slash_gy = resolve_ground_y(slash_spec, slash_frames)
    assert slash_gy is not None
    slash_doc = extract_anchors_from_frames(slash_spec, slash_frames, ground_y=slash_gy)
    tip_xs = {round(slash_doc["frames"][rf.spec.id]["points"]["weapon_tip"]["x"], 1) for rf in slash_frames}
    assert len(tip_xs) >= 2


def test_unified_rig_with_blade_attachment_drafts_in_python_and_emits_anchors_json(tmp_path: Path):
    from pixelsmith.anchors import ANCHORS_SCHEMA, load_anchors

    ws = tmp_path / "ws_blade"
    ws.mkdir()
    (ws / ".git").mkdir()

    # Baseline without attachment to prove blade adds real pixels
    base_rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    base_rig["ground_y"] = 60
    base_rp = ws / "base_rig.json"
    base_rp.write_text(json.dumps(base_rig, indent=2), encoding="utf-8")
    base_out = ws / "base_attack"
    base_rep = draft_rig25d_animation(base_rp, action="attack", out_dir=base_out, frames=12)
    assert "anchors" in base_rep and Path(base_rep["anchors"]).is_file()
    base_anchors = load_anchors(base_rep["anchors"])
    assert base_anchors["ground_y"] == 60
    # Even without a weapon attachment, humanoid emits weapon_tip at primary hand tip
    assert all("weapon_tip" in base_anchors["frames"][f"f{k}"]["points"] for k in range(12))

    # Unified rig with blade attachment mounted to arm_r + style_3d + explicit ground_y
    rig = copy.deepcopy(base_rig)
    rig["style_3d"] = {
        "outline": "selective",
        "cel_bands": 3,
        "surface_detail": True,
        "cel_only": False,
        "camera_elevation_deg": 0.0,
        "light_dir": [-0.6, 0.7, 0.4],
    }
    rig["attachments"] = [
        {
            "id": "hero_sword",
            "mount": "arm_r",
            "shape": "blade",
            "length_px": 14.0,
            "width_px": 3.0,
            "angle_offset_deg": 20.0,
            "offset_px": [0.0, 0.0],
            "color_indices": [0, 12, 13, 14],
            "anchors": ["weapon_base", "weapon_tip"],
        }
    ]

    val_rep = validate_rig25d(rig)
    assert val_rep["ik_ok"] is True
    assert val_rep["rig"]["ground_y"] == 60
    assert len(val_rep["rig"]["attachments"]) == 1

    # Negative schema checks on style_3d and attachments
    bad_s3 = copy.deepcopy(rig)
    bad_s3["style_3d"]["unknown_knob"] = 1
    with pytest.raises(Rig25DError) as ei_s3:
        validate_rig25d(bad_s3)
    assert ei_s3.value.code == "unknown-schema-field"

    bad_shape = copy.deepcopy(rig)
    bad_shape["attachments"][0]["shape"] = "bazooka"
    with pytest.raises(Rig25DError) as ei_sh:
        validate_rig25d(bad_shape)
    assert ei_sh.value.code == "invalid-spec-field"

    bad_mount = copy.deepcopy(rig)
    bad_mount["attachments"][0]["mount"] = "tail_tip_missing"
    with pytest.raises(Rig25DError) as ei_mt:
        validate_rig25d(bad_mount)
    assert ei_mt.value.code == "unknown-reference-id"

    rp = ws / "blade_rig.json"
    rp.write_text(json.dumps(rig, indent=2), encoding="utf-8")
    out_dir = ws / "blade_attack"
    rep = draft_rig25d_animation(rp, action="attack", out_dir=out_dir, frames=12)

    assert "anchors" in rep
    anchors_p = Path(rep["anchors"])
    assert anchors_p.is_file()
    anchors_doc = load_anchors(anchors_p)
    assert anchors_doc["schema"] == ANCHORS_SCHEMA
    assert anchors_doc["ground_y"] == 60
    assert len(anchors_doc["frames"]) == 12
    for k in range(12):
        fid = f"f{k}"
        pts = anchors_doc["frames"][fid]["points"]
        for req_pt in ("torso_center", "head", "weapon_base", "weapon_tip", "foot_l", "foot_r"):
            assert req_pt in pts, f"{fid} missing {req_pt}"
        # Blade has non-zero projected length between weapon_base and weapon_tip
        wb, wt = pts["weapon_base"], pts["weapon_tip"]
        dist = ((wt["x"] - wb["x"]) ** 2 + (wt["y"] - wb["y"]) ** 2) ** 0.5
        assert dist >= 6.0, f"{fid}: blade base->tip too short ({dist:.2f}px)"

    # spec.json references anchors.json and load_spec loads it into spec.anchors_data
    spec_raw = json.loads((out_dir / "spec.json").read_text(encoding="utf-8"))
    assert spec_raw.get("anchors") == "anchors.json"
    spec = load_spec(str(out_dir / "spec.json"), workspace_root=str(ws))
    assert spec.anchors == "anchors.json"
    assert spec.anchors_data is not None
    assert spec.anchors_data["ground_y"] == 60

    frames, op_table = resolve_frames_with_trace(spec)
    assert len(frames) == 12

    # Blade pixels visibly expanded hand_r pixel footprint vs baseline without attachment
    base_spec = load_spec(str(base_out / "spec.json"), workspace_root=str(ws))
    base_frames = resolve_frames(base_spec)
    base_f0_px = int((base_frames[0].grid.data >= 0).sum())
    blade_f0_px = int((frames[0].grid.data >= 0).sum())
    assert blade_f0_px > base_f0_px + 10, f"expected blade to add pixels ({blade_f0_px} vs {base_f0_px})"

    # 0px downward ground penetration
    gy, gp_findings = evaluate_ground_plane(spec, frames)
    assert gy == 60
    assert gp_findings == [], f"blade attack penetrated ground: {gp_findings}"

    # evaluate_anim_qa passes with 0 material-color-violation and 0 unmapped-part-in-layers
    vp_obj = json.loads((out_dir / "visual_plan.json").read_text(encoding="utf-8"))
    ch_obj = json.loads((out_dir / "choreography.json").read_text(encoding="utf-8"))
    qa_rep = evaluate_anim_qa(spec, frames, op_table=op_table, visual_plan=vp_obj, choreo=ch_obj)
    bad_codes = [f["code"] for f in qa_rep["findings"] if f["code"] in ("material-color-violation", "unmapped-part-in-layers", "ground-plane-penetration")]
    assert bad_codes == [], f"unexpected QA violations: {qa_rep['findings']}"
    assert qa_rep["tier1_invariants"]["state"] == "PASS", f"Tier-1 failed: {qa_rep['findings']}"
    assert qa_rep["tier2_contracts"]["count"] == 0, f"Tier-2 failed: {qa_rep['findings']}"
    gate_rep = run_gate(out_dir / "spec.json", workspace_root=str(ws), profile="review", build_missing=True)
    assert gate_rep["deliverables"][0]["tier1_state"] == "PASS", gate_rep["deliverables"][0]["messages"]
    assert gate_rep["deliverables"][0]["tier2_state"] == "PASS", gate_rep["deliverables"][0]["messages"]


def test_skin_master_emits_anchors_json_preserves_pixels_and_validates_ground_y(tmp_path: Path):
    from pixelsmith.anchors import ANCHORS_SCHEMA, load_anchors

    ws = tmp_path / "ws_skin_pr"
    ws.mkdir()
    (ws / ".git").mkdir()

    # Copy examples/player_rigged master files into isolated workspace
    pr_src = ROOT / "examples" / "player_rigged"
    pr_dst = ws / "player_rigged"
    pr_dst.mkdir()
    for fname in ("master.pgrid", "master.parts", "master.segments", "anatomy.json", "layers.json"):
        shutil.copyfile(pr_src / fname, pr_dst / fname)
    shutil.copytree(pr_src / "underpaint", pr_dst / "underpaint")

    rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rp = ws / "humanoid_rig.json"
    rp.write_text(json.dumps(rig, indent=2), encoding="utf-8")

    out_dir = ws / "anims" / "attack"
    rep = draft_rig25d_animation(
        rp,
        action="attack",
        out_dir=out_dir,
        frames=12,
        skin_master=pr_dst / "master.pgrid",
        part_map={"hand_r": "front_arm", "foot_l": "leg_left", "foot_r": "leg_right"},
    )
    assert rep["skin_mode"] is True
    assert "anchors" in rep
    anchors_p = Path(rep["anchors"])
    assert anchors_p.is_file()
    anchors_doc = load_anchors(anchors_p)
    assert anchors_doc["schema"] == ANCHORS_SCHEMA
    assert len(anchors_doc["frames"]) == 12
    for k in range(12):
        pts = anchors_doc["frames"][f"f{k}"]["points"]
        for req_pt in ("torso_center", "head", "weapon_tip", "foot_l", "foot_r"):
            assert req_pt in pts, f"skin-master f{k} missing {req_pt}"

    spec_raw = json.loads((out_dir / "spec.json").read_text(encoding="utf-8"))
    assert spec_raw.get("anchors") == "anchors.json"

    spec = load_spec(str(out_dir / "spec.json"), workspace_root=str(ws))
    assert spec.anchors == "anchors.json"
    assert spec.anchors_data is not None
    assert spec.anchors_data["ground_y"] == rep["ground_y"]

    # Preserves Frame-0 hand-drawn master pixels verbatim and 0px downward ground penetration
    rfs = resolve_frames(spec)
    assert len(rfs) == 12
    src_master = load_grid(str(pr_dst / "master.pgrid"))
    assert np.array_equal(rfs[0].grid.data, src_master.data)
    gy, gp_findings = evaluate_ground_plane(spec, rfs)
    assert gy == rep["ground_y"]
    assert gp_findings == []

    # Task 1 polish cleanup #1: out-of-bounds rig["ground_y"] >= skin_master h_c raises Rig25DError(invalid-spec-field)
    rig_oob = init_rig25d(archetype="humanoid", canvas_size=(128, 128))
    rig_oob["ground_y"] = 100  # Valid for 128x128 rig, but >= 64 skin_master height!
    rp_oob = ws / "rig_oob.json"
    rp_oob.write_text(json.dumps(rig_oob, indent=2), encoding="utf-8")
    with pytest.raises(Rig25DError) as ei_oob:
        draft_rig25d_animation(
            rp_oob,
            action="idle",
            out_dir=ws / "anims" / "oob_out",
            frames=12,
            skin_master=pr_dst / "master.pgrid",
        )
    assert ei_oob.value.code == "invalid-spec-field"


def test_spec_anchors_path_traversal_rejected_in_both_flat_and_m2_specs(tmp_path: Path):
    # 1. Flat spec with escaping anchors path "../../../outside.json" MUST raise path-escapes-trusted-root
    outside_f = tmp_path / "outside.json"
    outside_f.write_text("{}", encoding="utf-8")

    ws_flat = tmp_path / "ws_flat"
    flat_bad_p = _make_simple_flat_workspace(ws_flat, anchors_ref="../../../outside.json", create_anchors=False)
    with pytest.raises(SpecError) as ei_flat:
        load_spec(str(flat_bad_p), workspace_root=str(ws_flat))
    assert ei_flat.value.code == "path-escapes-trusted-root"

    # Also verify without explicit workspace_root (auto-detects .git)
    with pytest.raises(SpecError) as ei_flat_auto:
        load_spec(str(flat_bad_p))
    assert ei_flat_auto.value.code == "path-escapes-trusted-root"

    # Task 1 polish cleanup #2: valid flat spec with anchors sets spec.workspace_root and resolves workspace style.json["ground_y"]
    ws_flat_ok = tmp_path / "ws_flat_ok"
    flat_ok_p = _make_simple_flat_workspace(ws_flat_ok, anchors_ref="anchors.json", create_anchors=True)
    (ws_flat_ok / "style.json").write_text(json.dumps({"ground_y": 28}), encoding="utf-8")
    sp_ok = load_spec(str(flat_ok_p))
    assert sp_ok.workspace_root == ws_flat_ok.resolve()
    assert sp_ok.anchors == "anchors.json"
    assert sp_ok.anchors_data is not None
    assert sp_ok.anchors_data["ground_y"] == 25
    rfs_ok = resolve_frames(sp_ok)
    assert resolve_ground_y(sp_ok, rfs_ok) == 28

    # 2. M2 spec with escaping anchors path "../../../outside.json" MUST raise path-escapes-trusted-root
    ws_m2 = tmp_path / "ws_m2"
    ws_m2.mkdir()
    (ws_m2 / ".git").mkdir()
    rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rp = ws_m2 / "rig.json"
    rp.write_text(json.dumps(rig, indent=2), encoding="utf-8")
    m2_out = ws_m2 / "anims" / "idle"
    draft_rig25d_animation(rp, action="idle", out_dir=m2_out, frames=6)
    m2_spec_p = m2_out / "spec.json"
    m2_raw = json.loads(m2_spec_p.read_text(encoding="utf-8"))
    m2_raw["anchors"] = "../../../outside.json"
    m2_spec_p.write_text(json.dumps(m2_raw, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(SpecError) as ei_m2:
        load_spec(str(m2_spec_p), workspace_root=str(ws_m2))
    assert ei_m2.value.code == "path-escapes-trusted-root"

    # 3. Standalone flat spec (no .git/pyproject.toml) escaping anchors rejected
    st_dir = tmp_path / "standalone_flat"
    st_dir.mkdir()
    pal = load_palette("sweetie16")[:4]
    arr = np.full((16, 16), -1, dtype=np.int16)
    arr[4:14, 4:12] = 1
    Grid(arr, pal).save(str(st_dir / "master.pgrid"))
    st_spec_p = st_dir / "spec.json"
    st_spec_p.write_text(
        json.dumps(
            {
                "name": "st_flat",
                "master": "master.pgrid",
                "anchors": "../outside.json",
                "frames": [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(SpecError) as ei_st:
        load_spec(str(st_spec_p))
    assert ei_st.value.code == "path-escapes-trusted-root"


def test_all_attachment_shapes_and_symlink_anchors_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from pixelsmith.anchors import load_anchors

    ws = tmp_path / "ws_shapes"
    ws.mkdir()
    (ws / ".git").mkdir()

    rig = init_rig25d(archetype="humanoid", canvas_size=(64, 64))
    rig["ground_y"] = 60
    rig["attachments"] = [
        {"id": "st1", "mount": "hand_r", "shape": "staff", "length_px": 14.0, "width_px": 2.4, "color_indices": [0, 7, 15]},
        {"id": "sh1", "mount": "arm_l", "shape": "shield", "length_px": 8.0, "width_px": 6.0, "anchors": ["shield_center"]},
        {"id": "cp1", "mount": "torso", "shape": "cape", "length_px": 14.0, "width_px": 10.0, "color_indices": [1, 2, 3]},
        {"id": "hr1", "mount": "head", "shape": "horn", "length_px": 6.0, "width_px": 2.2, "angle_offset_deg": 25.0, "anchors": ["horn_tip"]},
        {"id": "pl1", "mount": "shoulder_r", "shape": "pauldron", "length_px": 6.0, "width_px": 5.0},
    ]
    val_rep = validate_rig25d(rig)
    assert val_rep["ik_ok"] is True

    rp = ws / "multi_att.json"
    rp.write_text(json.dumps(rig, indent=2), encoding="utf-8")
    out_dir = ws / "anims" / "idle"
    rep = draft_rig25d_animation(rp, action="idle", out_dir=out_dir, frames=6)
    anc = load_anchors(rep["anchors"])
    for k in range(6):
        pts = anc["frames"][f"f{k}"]["points"]
        assert "weapon_base" in pts and "weapon_tip" in pts
        assert "shield_center" in pts and "horn_tip" in pts

    spec = load_spec(str(out_dir / "spec.json"), workspace_root=str(ws))
    frames, op_table = resolve_frames_with_trace(spec)
    gy, gp_findings = evaluate_ground_plane(spec, frames)
    assert gy == 60
    assert gp_findings == []
    vp_obj = json.loads((out_dir / "visual_plan.json").read_text(encoding="utf-8"))
    ch_obj = json.loads((out_dir / "choreography.json").read_text(encoding="utf-8"))
    qa_rep = evaluate_anim_qa(spec, frames, op_table=op_table, visual_plan=vp_obj, choreo=ch_obj)
    bad = [f for f in qa_rep["findings"] if f["code"] in ("material-color-violation", "unmapped-part-in-layers", "ground-plane-penetration")]
    assert bad == [], f"unexpected attachment QA failure: {bad}"

    # Symlinked anchors.json rejected cleanly
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "anchors.json")
    with pytest.raises(SpecError) as ei_sym:
        load_spec(str(out_dir / "spec.json"), workspace_root=str(ws))
    assert ei_sym.value.code == "path-escapes-trusted-root"
