"""Task 6 TDD tests — `pixelsmith mold init|check|inspect|bake` CLI & `rig draft --skin-master --mode soft-mold`."""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pytest
from PIL import Image

from conftest import ROOT
from pixelsmith.anatomy import save_parts_grid, verify_anatomy_lock
from pixelsmith.anim import build as anim_build, load_spec, resolve_frames
from pixelsmith.aseprite_io import read_aseprite, read_aseprite_rgba
from pixelsmith.cli import main as cli_main
from pixelsmith.grid import Grid
from pixelsmith.layers import compute_composite_stack, save_segments_grid, verify_isolated_layer_replay
from pixelsmith.mold import MOLD_SCHEMA, MoldError
from pixelsmith.palette import load_palette
from pixelsmith.rig25d import Rig25DError, draft_rig25d_animation, init_rig25d


def _copy_player_rigged_ws(tmp_path: Path, name: str = "ws_mold") -> tuple[Path, Path]:
    ws = tmp_path / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    pr = ws / "player_rigged"
    shutil.copytree(ROOT / "examples" / "player_rigged", pr)
    return ws, pr / "anims" / "sword_slash" / "spec.json"


def _make_humanoid_m2_master(ws: Path) -> tuple[Path, Path, Path, Path]:
    """Create a 64x64 M2 humanoid master compatible with humanoid rig25d."""
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")
    h, w = 64, 64
    c = np.full((h, w), -1, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)

    parts = ["torso", "head", "hand_l", "hand_r", "foot_l", "foot_r", "sword"]
    segs = [f"seg_{pn}" for pn in parts]

    # torso: x=26..38, y=24..42
    c[24:43, 26:39] = 2
    c[24, 26:39] = 1
    c[42, 26:39] = 1
    c[24:43, 26] = 1
    c[24:43, 38] = 1
    c[28:39, 30:35] = 3
    p[24:43, 26:39] = 0
    s[24:43, 26:39] = 0

    # head: x=28..36, y=14..23
    c[14:24, 28:37] = 4
    c[14, 28:37] = 1
    c[14:24, 28] = 1
    c[14:24, 36] = 1
    p[14:24, 28:37] = 1
    s[14:24, 28:37] = 1

    # hand_l: x=19..25, y=26..34
    c[26:35, 19:26] = 5
    p[26:35, 19:26] = 2
    s[26:35, 19:26] = 2

    # hand_r: x=39..45, y=26..34
    c[26:35, 39:46] = 6
    p[26:35, 39:46] = 3
    s[26:35, 39:46] = 3

    # foot_l: x=27..30, y=43..56
    c[43:57, 27:31] = 8
    p[43:57, 27:31] = 4
    s[43:57, 27:31] = 4

    # foot_r: x=34..37, y=43..56
    c[43:57, 34:38] = 9
    p[43:57, 34:38] = 5
    s[43:57, 34:38] = 5

    # sword: x=46..56, y=27..30 (child of hand_r)
    c[27:31, 46:57] = 12
    p[27:31, 46:57] = 6
    s[27:31, 46:57] = 6

    master_p = ws / "master.pgrid"
    Grid(c, pal).save(str(master_p))
    save_parts_grid(str(ws / "master.parts"), p, parts)
    save_segments_grid(str(ws / "master.segments"), s, segs)

    anat_p = ws / "anatomy.json"
    anat_p.write_text(
        json.dumps(
            {
                "schema": "pixelsmith-anatomy/1",
                "master": "master.pgrid",
                "parts_grid": "master.parts",
                "handedness": "character",
                "parts": {
                    "torso": {"parent": None, "topology": "single", "connectivity": 8},
                    "head": {"parent": "torso", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
                    "hand_l": {"parent": "torso", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
                    "hand_r": {"parent": "torso", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
                    "foot_l": {"parent": "torso", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
                    "foot_r": {"parent": "torso", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
                    "sword": {"parent": "hand_r", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
                },
                "joints": {
                    "j_head": {"child": "head", "connectivity": 4, "min_contact_edges": 3},
                    "j_hl": {"child": "hand_l", "connectivity": 4, "min_contact_edges": 3},
                    "j_hr": {"child": "hand_r", "connectivity": 4, "min_contact_edges": 3},
                    "j_fl": {"child": "foot_l", "connectivity": 4, "min_contact_edges": 2},
                    "j_fr": {"child": "foot_r", "connectivity": 4, "min_contact_edges": 2},
                    "j_sw": {"child": "sword", "connectivity": 4, "min_contact_edges": 2},
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    layers_p = ws / "layers.json"
    layers_p.write_text(
        json.dumps(
            {
                "schema": "pixelsmith-layers/1",
                "anatomy": "anatomy.json",
                "flip_x_policy": "forbidden",
                "segments_grid": "master.segments",
                "layers": [
                    {"id": "bg_limb", "name": "Back Limb", "z": 10, "visible": True, "opacity": 255},
                    {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
                    {"id": "fg_weapon", "name": "Weapon Arm", "z": 30, "visible": True, "opacity": 255},
                ],
                "segments": {
                    "seg_hand_l": {"part": "hand_l", "layer": "bg_limb", "mirror_segment": None},
                    "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
                    "seg_head": {"part": "head", "layer": "body", "mirror_segment": None},
                    "seg_foot_l": {"part": "foot_l", "layer": "body", "mirror_segment": None},
                    "seg_foot_r": {"part": "foot_r", "layer": "body", "mirror_segment": None},
                    "seg_hand_r": {"part": "hand_r", "layer": "fg_weapon", "mirror_segment": None},
                    "seg_sword": {"part": "sword", "layer": "fg_weapon", "mirror_segment": None},
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    rig_p = ws / "humanoid_rig.json"
    rig_p.write_text(json.dumps(init_rig25d(archetype="humanoid", canvas_size=(64, 64)), indent=2), encoding="utf-8")
    return rig_p, master_p, anat_p, layers_p


def test_cli_mold_init_check_inspect_and_bake_z_crossing_zero_px_parity(tmp_path: Path, capsys):
    ws, ss_spec = _copy_player_rigged_ws(tmp_path)

    # 1. pixelsmith mold init --preset humanoid --attach --json
    rc_init = cli_main([
        "mold", "init", str(ss_spec),
        "--preset", "humanoid",
        "--attach",
        "--workspace-root", str(ws),
        "--json",
    ])
    assert rc_init == 0
    init_rep = json.loads(capsys.readouterr().out)
    assert init_rep["attached"] is True
    assert "torso" in init_rep["spine_parts"]
    assert init_rep["bone_count"] >= 7
    assert init_rep["frame_count"] == 6

    mold_p = Path(init_rep["mold_path"])
    assert mold_p.is_file()
    mold_raw = json.loads(mold_p.read_text(encoding="utf-8"))
    assert mold_raw["schema"] == MOLD_SCHEMA
    assert mold_raw["rig"]["bones"]["sword"]["kind"] == "rigid_prop"
    assert mold_raw["rig"]["bones"]["sword"]["length_px"] > 0.0
    assert mold_raw["rig"]["bones"]["head"]["kind"] == "rigid"

    # Configure real Z-crossing weapon swing across torso (yaw -55 -> +55 + roll across body)
    # and explicit FrameSpec.role values (Condition C2).
    mold_raw["keyframes"]["f0"] = {"role": "neutral"}
    mold_raw["keyframes"]["f2"] = {
        "role": "anticipation",
        "spine": {"pelvis_pitch_deg": -6.0, "chest_pitch_deg": 12.0, "torso_yaw_deg": -12.0},
        "squash": {"axis_deg": 90.0, "factor": 0.90},
        "bones": {
            "front_arm": {"rot_deg": -25.0},
            "sword": {"dx": -14.0, "dy": 4.0, "yaw_deg": -55.0, "roll_deg": -110.0},
        },
    }
    mold_raw["keyframes"]["f3"] = {
        "role": "breakdown_smear",
        "spine": {"pelvis_pitch_deg": 8.0, "chest_pitch_deg": -16.0, "torso_yaw_deg": 18.0},
        "squash": {"axis_deg": 90.0, "factor": 0.85},
        "bones": {
            "front_arm": {"rot_deg": 30.0},
            "sword": {"dx": -8.0, "dy": 2.0, "yaw_deg": 55.0, "roll_deg": 45.0},
        },
    }
    mold_raw["keyframes"]["f4"] = {
        "role": "follow_through",
        "spine": {"pelvis_pitch_deg": 4.0, "chest_pitch_deg": -8.0},
        "bones": {"sword": {"yaw_deg": 25.0, "roll_deg": 20.0}},
    }
    mold_p.write_text(json.dumps(mold_raw, indent=2) + "\n", encoding="utf-8")

    spec_raw = json.loads(ss_spec.read_text(encoding="utf-8"))
    role_map = {
        "f0": "neutral",
        "f1": "anticipation",
        "f2": "anticipation",
        "f3": "breakdown_smear",
        "f4": "follow_through",
        "f5": "recovery",
    }
    for fe in spec_raw["frames"]:
        fe["role"] = role_map[fe["id"]]
    ss_spec.write_text(json.dumps(spec_raw, indent=2) + "\n", encoding="utf-8")

    # 2. pixelsmith mold check --strict --json -> exit 0
    rc_chk = cli_main([
        "mold", "check", str(ss_spec),
        "--workspace-root", str(ws),
        "--strict",
        "--json",
    ])
    assert rc_chk == 0
    chk_rep = json.loads(capsys.readouterr().out)
    assert chk_rep["ok"] is True
    assert chk_rep["schema"] == MOLD_SCHEMA
    assert chk_rep["frames"] == 6
    assert chk_rep["max_spine_flex_deg"] >= 10.0
    assert "f2" in chk_rep["z_crossing_frames"]
    assert chk_rep["warnings"] == []

    # 3. pixelsmith mold inspect -o guide/ --scale 3
    guide_dir = ss_spec.parent / "guide"
    rc_insp = cli_main([
        "mold", "inspect", str(ss_spec),
        "-o", str(guide_dir),
        "--scale", "3",
        "--workspace-root", str(ws),
        "--json",
    ])
    assert rc_insp == 0
    insp_rep = json.loads(capsys.readouterr().out)
    guide_png = Path(insp_rep["guide_png"])
    landmarks_json = Path(insp_rep["landmarks_json"])
    assert guide_png.is_file() and guide_png.name.endswith("_mold_guide.png")
    assert landmarks_json.is_file() and landmarks_json.name == "mold_landmarks.json"
    with Image.open(guide_png) as gim:
        assert gim.width > 100 and gim.height > 60
    lm_doc = json.loads(landmarks_json.read_text(encoding="utf-8"))
    assert len(lm_doc["frames"]) == 6
    for f_entry in lm_doc["frames"]:
        assert f_entry["role"] in role_map.values()
        assert math.isfinite(float(f_entry["spine_flex_deg"]))
        for k_lm, xy in f_entry["landmarks_2d"].items():
            assert len(xy) == 2 and all(math.isfinite(float(v)) for v in xy), f"non-finite 2d {k_lm}"
        for k_lm, xyz in f_entry["landmarks_3d"].items():
            assert len(xyz) == 3 and all(math.isfinite(float(v)) for v in xyz), f"non-finite 3d {k_lm}"
        assert "part_velocities_2d" in f_entry
        assert "smear_parts" in f_entry
        assert "layer_z_override" in f_entry

    # 4. pixelsmith mold bake -o baked/
    baked_dir = ws / "player_rigged" / "anims" / "sword_slash_baked"
    rc_bake = cli_main([
        "mold", "bake", str(ss_spec),
        "-o", str(baked_dir),
        "--workspace-root", str(ws),
        "--json",
    ])
    assert rc_bake == 0
    bake_rep = json.loads(capsys.readouterr().out)
    assert bake_rep["rgba_diff_px"] == 0
    assert bake_rep["ownership_diff_px"] == 0
    assert bake_rep["provenance_lossy"] is True
    assert "provenance_warning" in bake_rep and "root_origin_xy" in bake_rep["provenance_warning"]

    baked_spec_raw = json.loads((baked_dir / "spec.json").read_text(encoding="utf-8"))
    assert "mold" not in baked_spec_raw
    baked_frames_meta = {fr["id"]: fr for fr in baked_spec_raw["frames"]}
    # Condition C2: BOTH layer_z_override AND role preserved!
    assert "layer_z_override" in baked_frames_meta["f2"]
    assert baked_frames_meta["f2"]["layer_z_override"]["fg_weapon_arm"] < 20
    for fid, exp_role in role_map.items():
        assert baked_frames_meta[fid].get("role") == exp_role

    live_sp = load_spec(str(ss_spec), workspace_root=str(ws))
    live_frames = resolve_frames(live_sp)
    baked_sp = load_spec(str(baked_dir / "spec.json"), workspace_root=str(ws))
    baked_frames = resolve_frames(baked_sp)
    assert len(baked_frames) == len(live_frames) == 6

    for lf, bf in zip(live_frames, baked_frames):
        assert bf.spec.role == lf.spec.role
        assert np.array_equal(bf.grid.data, lf.grid.data), f"composite RGBA mismatch on {lf.spec.id}"
        assert bf.m2_state is not None and lf.m2_state is not None
        assert (bf.m2_state.layer_z_override or {}) == (lf.m2_state.layer_z_override or {})
        for lid in live_sp.layers_spec.layers_by_id:
            assert np.array_equal(bf.m2_state.layer_colors[lid], lf.m2_state.layer_colors[lid])
            assert np.array_equal(bf.m2_state.layer_parts[lid], lf.m2_state.layer_parts[lid])
            assert np.array_equal(bf.m2_state.layer_segments[lid], lf.m2_state.layer_segments[lid])

    # Confirm f2 Z-override actually changed composite output (non-vacuous Z-crossing test!)
    f2_live = live_frames[2]
    assert f2_live.m2_state is not None
    assert f2_live.m2_state.layer_z_override.get("fg_weapon_arm", 30) < 20
    f2_static_comp = compute_composite_stack(
        f2_live.m2_state.layer_colors,
        f2_live.m2_state.layer_parts,
        live_sp.layers_spec,
        z_override=None,
    ).comp_color
    assert int((f2_static_comp != f2_live.grid.data).sum()) > 0, (
        "f2 Z-crossing must visibly change composite pixels relative to static layer Z-order"
    )
    # Verify --hide-layer isolation replay passes on baked output
    _iso, replay_f = verify_isolated_layer_replay(baked_sp, baked_frames, ["fg_weapon_arm"])
    assert replay_f == []

    # Compact non-JSON CLI stdout smoke checks on inspect/bake
    guide_text_dir = ss_spec.parent / "guide_txt"
    assert cli_main(["mold", "inspect", str(ss_spec), "-o", str(guide_text_dir), "--workspace-root", str(ws)]) == 0
    out_insp_txt = capsys.readouterr().out
    assert "mold inspect ->" in out_insp_txt
    baked_text_dir = ws / "player_rigged" / "anims" / "sword_slash_baked_txt"
    assert cli_main(["mold", "bake", str(ss_spec), "-o", str(baked_text_dir), "--workspace-root", str(ws)]) == 0
    out_bake_txt = capsys.readouterr().out
    assert "rgba_diff=0px" in out_bake_txt and "WARNING:" in out_bake_txt

    # Export .aseprite for both live and baked -> 0px RGBA parity across all frames!
    live_build = anim_build(
        str(ss_spec), out_dir=str(ws / "out_live_ase"), workspace_root=str(ws), aseprite=True
    )
    baked_build = anim_build(
        str(baked_dir / "spec.json"), out_dir=str(ws / "out_baked_ase"), workspace_root=str(ws), aseprite=True
    )
    doc_live = read_aseprite_rgba(live_build["files"]["aseprite"])
    doc_baked = read_aseprite_rgba(baked_build["files"]["aseprite"])
    assert len(doc_live.composite_rgba) == len(doc_baked.composite_rgba) == 6
    for idx_f, (arr_l, arr_b) in enumerate(zip(doc_live.composite_rgba, doc_baked.composite_rgba)):
        assert np.array_equal(arr_l, arr_b), f".aseprite composite RGBA mismatch on frame {idx_f}"
    raw_live_ase = read_aseprite(live_build["files"]["aseprite"])
    raw_baked_ase = read_aseprite(baked_build["files"]["aseprite"])
    assert [ly.name for ly in raw_live_ase.layers] == [ly.name for ly in raw_baked_ase.layers]


def test_cli_mold_check_rejects_broken_mold_with_nonzero_exit(tmp_path: Path, capsys):
    ws, ss_spec = _copy_player_rigged_ws(tmp_path, "ws_neg")

    # 1. Missing mold reference in spec.json
    rc_missing = cli_main(["mold", "check", str(ss_spec), "--workspace-root", str(ws)])
    err_missing = capsys.readouterr().err
    assert rc_missing != 0
    assert "mold" in err_missing.lower()

    # Initialize valid mold first
    assert cli_main(["mold", "init", str(ss_spec), "--attach", "--workspace-root", str(ws)]) == 0
    capsys.readouterr()
    mold_p = ss_spec.parent / "mold.json"
    base_mold = json.loads(mold_p.read_text(encoding="utf-8"))

    # 2. Unknown part reference
    bad_part = json.loads(json.dumps(base_mold))
    bad_part["rig"]["bones"]["sword"]["part"] = "ghost_blade"
    mold_p.write_text(json.dumps(bad_part), encoding="utf-8")
    rc_part = cli_main(["mold", "check", str(ss_spec), "--workspace-root", str(ws)])
    err_part = capsys.readouterr().err
    assert rc_part != 0
    assert "ghost_blade" in err_part or "part" in err_part

    # 3. Invalid schema
    bad_schema = json.loads(json.dumps(base_mold))
    bad_schema["schema"] = "pixelsmith-mold/999"
    mold_p.write_text(json.dumps(bad_schema), encoding="utf-8")
    rc_schema = cli_main(["mold", "check", str(ss_spec), "--workspace-root", str(ws)])
    err_schema = capsys.readouterr().err
    assert rc_schema != 0
    assert "schema" in err_schema.lower()

    # 4. Strict check warns and exits non-zero when a bone is unattached or a part is omitted
    bad_cov = json.loads(json.dumps(base_mold))
    del bad_cov["rig"]["bones"]["scarf"]
    mold_p.write_text(json.dumps(bad_cov), encoding="utf-8")
    rc_strict = cli_main(["mold", "check", str(ss_spec), "--strict", "--workspace-root", str(ws)])
    out_strict = capsys.readouterr().out
    assert rc_strict != 0
    assert "scarf" in out_strict

    # 5. Non-M2 spec (slime flat spec) rejected by mold init with mold-requires-layers
    flat_ws = tmp_path / "flat_ws"
    shutil.copytree(ROOT / "examples" / "slime", flat_ws / "slime")
    (flat_ws / ".git").mkdir()
    rc_flat = cli_main([
        "mold", "init", str(flat_ws / "slime" / "anims" / "idle" / "spec.json"),
        "--workspace-root", str(flat_ws),
    ])
    err_flat = capsys.readouterr().err
    assert rc_flat != 0
    assert "layers" in err_flat.lower()

    # 6. Out-of-workspace out_dir rejected by mold inspect / bake
    mold_p.write_text(json.dumps(base_mold), encoding="utf-8")
    outside_dir = tmp_path / "outside_escape"
    rc_esc = cli_main([
        "mold", "inspect", str(ss_spec), "-o", str(outside_dir), "--workspace-root", str(ws),
    ])
    capsys.readouterr()
    assert rc_esc != 0


def test_rig_draft_skin_master_soft_mold_preserves_squash_and_yaw_and_keeps_skin_mode_bool(tmp_path: Path, capsys):
    ws = tmp_path / "ws_soft_skin"
    rig_p, master_p, _anat_p, _layers_p = _make_humanoid_m2_master(ws)

    # 1. Python API: soft-mold mode
    out_soft = ws / "anims" / "attack_soft"
    rep_soft = draft_rig25d_animation(
        rig_p,
        action="attack",
        out_dir=out_soft,
        frames=12,
        skin_master=master_p,
        skin_mode="soft-mold",
    )
    # Condition C5: skin_mode MUST stay boolean True; skin_driver records "soft-mold"
    assert rep_soft["skin_mode"] is True
    assert rep_soft["skin_driver"] == "soft-mold"
    mold_p = Path(rep_soft["mold"])
    assert mold_p.is_file() and (out_soft / "mold.json").is_file()

    mold_obj = json.loads(mold_p.read_text(encoding="utf-8"))
    assert mold_obj["schema"] == MOLD_SCHEMA
    kfs = mold_obj["keyframes"]
    has_nontrivial_squash = any(
        "squash" in kf and abs(float(kf["squash"]["factor"]) - 1.0) > 1e-3
        for kf in kfs.values()
    )
    has_nontrivial_yaw = any(
        abs(float(kf.get("spine", {}).get("torso_yaw_deg", 0.0))) > 1e-2
        or any(abs(float(bp.get("yaw_deg", 0.0))) > 1e-2 for bp in kf.get("bones", {}).values())
        for kf in kfs.values()
    )
    assert has_nontrivial_squash, "soft-mold must preserve rig25d squash != (1,1)"
    assert has_nontrivial_yaw, "soft-mold must preserve rig25d torso_yaw_deg != 0"

    roles_seen = {kf.get("role") for kf in kfs.values()}
    assert {"anticipation", "breakdown_smear", "impact_squash", "recovery"}.issubset(roles_seen)

    spec_soft_raw = json.loads((out_soft / "spec.json").read_text(encoding="utf-8"))
    assert spec_soft_raw["mold"] == "mold.json"
    assert all(fe["base"] == "master" for fe in spec_soft_raw["frames"][1:])

    spec_soft = load_spec(rep_soft["spec"], workspace_root=str(ws))
    resolved_soft = resolve_frames(spec_soft)
    assert len(resolved_soft) == 12
    assert all(rf.mold_blueprint is not None for rf in resolved_soft)
    verify_anatomy_lock(rep_soft["spec"], workspace_root=str(ws))

    # 2. CLI --mode soft-mold roundtrip
    out_cli_soft = ws / "anims" / "attack_soft_cli"
    rc_cli = cli_main([
        "rig", "draft", str(rig_p),
        "--action", "attack",
        "--out", str(out_cli_soft),
        "--frames", "12",
        "--skin-master", str(master_p),
        "--mode", "soft-mold",
        "--json",
    ])
    assert rc_cli == 0
    cli_rep = json.loads(capsys.readouterr().out)
    assert cli_rep["skin_mode"] is True
    assert cli_rep["skin_driver"] == "soft-mold"
    assert Path(cli_rep["mold"]).is_file()

    # 3. Legacy default --mode rigid stays unchanged
    out_rigid = ws / "anims" / "attack_rigid"
    rep_rigid = draft_rig25d_animation(
        rig_p,
        action="attack",
        out_dir=out_rigid,
        frames=12,
        skin_master=master_p,
    )
    assert rep_rigid["skin_mode"] is True
    assert rep_rigid["skin_driver"] == "rigid"
    assert "mold" not in rep_rigid
    assert not (out_rigid / "mold.json").exists()
    rigid_spec_raw = json.loads((out_rigid / "spec.json").read_text(encoding="utf-8"))
    assert "mold" not in rigid_spec_raw
    assert all(fe["base"] == "f0" for fe in rigid_spec_raw["frames"][1:])

    # 4. Negative: invalid mode rejected, --mode soft-mold without --skin-master rejected,
    # and soft-mold without layers.json rejected
    with pytest.raises(Rig25DError) as exc_bad_mode:
        draft_rig25d_animation(rig_p, action="attack", out_dir=ws / "bad_m", skin_master=master_p, skin_mode="wobbly")
    assert exc_bad_mode.value.code == "invalid-spec-field"

    with pytest.raises(Rig25DError) as exc_nomaster:
        draft_rig25d_animation(rig_p, action="attack", out_dir=ws / "bad_no_sm", skin_mode="soft-mold")
    assert exc_nomaster.value.code == "invalid-spec-field"

    m1_ws = tmp_path / "ws_m1_only"
    m1_ws.mkdir(parents=True, exist_ok=True)
    (m1_ws / ".git").mkdir()
    shutil.copy2(master_p, m1_ws / "master.pgrid")
    shutil.copy2(ws / "master.parts", m1_ws / "master.parts")
    shutil.copy2(ws / "anatomy.json", m1_ws / "anatomy.json")
    shutil.copy2(rig_p, m1_ws / "humanoid_rig.json")
    with pytest.raises(Rig25DError) as exc_nolayers:
        draft_rig25d_animation(
            m1_ws / "humanoid_rig.json",
            action="attack",
            out_dir=m1_ws / "out_fail",
            frames=12,
            skin_master=m1_ws / "master.pgrid",
            skin_mode="soft-mold",
        )
    assert exc_nolayers.value.code == "mold-requires-layers"
