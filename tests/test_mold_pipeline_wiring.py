"""Task 4 TDD tests — Unified Mold pipeline wiring, Condition C1/C3/C4, NB1/NB3, and Policy B H2 lock."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pytest
from PIL import Image

from pixelsmith import anim as anim_mod
from pixelsmith.anatomy import (
    LockError,
    SpecError,
    canonical_sha256,
    save_parts_grid,
    verify_anatomy_lock,
    write_anatomy_lock,
)
from pixelsmith.anim import build as anim_build, keys_only, load_spec, resolve_frames
from pixelsmith.cli import main as cli_main
from pixelsmith.gate import run_gate
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.layers import save_segments_grid, verify_isolated_layer_replay
from pixelsmith.mold import MOLD_SCHEMA, MoldError
from pixelsmith.motion_ops import evaluate_motion_pipeline
from pixelsmith.motion_plan import MOTION_PLAN_SCHEMA, MotionPlanError, load_motion_plan
from pixelsmith.normal_map import FLAT_NORMAL_RGBA, verify_normal_map_parity
from pixelsmith.palette import load_palette
from pixelsmith.qa import evaluate_anim_qa
from pixelsmith.review_pack import compute_build_input_hashes


def _make_m2_mold_ws(
    root: Path,
    *,
    with_crest: bool = False,
    with_vfx: bool = True,
    shared_subdir: Optional[str] = None,
) -> Dict[str, Path]:
    """Create a self-contained 32x32 M2 sprite workspace (optionally hosting anims under `shared_subdir`)."""
    root.mkdir(parents=True, exist_ok=True)
    (root / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")

    h, w = 32, 32
    c = np.full((h, w), TRANSPARENT, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)

    part_names: List[str] = ["torso", "front_arm"]
    seg_names: List[str] = ["seg_torso", "seg_front_arm"]

    # Torso: x in [11, 21), y in [8, 26)
    c[8:26, 11:21] = 2
    c[8, 11:21] = 1
    c[25, 11:21] = 1
    c[8:26, 11] = 1
    c[8:26, 20] = 1
    c[12:22, 14:18] = 4
    p[8:26, 11:21] = 0
    s[8:26, 11:21] = 0

    # Front arm: x in [21, 26), y in [12, 16) (4-adjacent along x=20..21)
    c[12:16, 21:26] = 3
    c[12, 21:26] = 1
    c[15, 21:26] = 1
    c[12:16, 25] = 1
    p[12:16, 21:26] = 1
    s[12:16, 21:26] = 1

    parts_def: Dict[str, Any] = {
        "torso": {"parent": None, "topology": "single", "connectivity": 8},
        "front_arm": {"parent": "torso", "topology": "single", "connectivity": 8},
    }
    joints_def: Dict[str, Any] = {
        "j_shld": {"child": "front_arm", "connectivity": 4, "min_contact_edges": 3},
    }
    layers_list: List[Dict[str, Any]] = [
        {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
        {"id": "fg_arm", "name": "Front Arm", "z": 30, "visible": True, "opacity": 255},
    ]
    segs_def: Dict[str, Any] = {
        "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
        "seg_front_arm": {"part": "front_arm", "layer": "fg_arm", "mirror_segment": None},
    }
    layer_base_z: Dict[str, int] = {"body": 20, "fg_arm": 30}

    if with_crest:
        c_idx = len(part_names)
        sc_idx = len(seg_names)
        part_names.append("crest")
        seg_names.append("seg_crest")
        # Crest: x in [13, 19), y in [4, 8) (4-adjacent to torso top y=8)
        c[4:8, 13:19] = 5
        p[4:8, 13:19] = c_idx
        s[4:8, 13:19] = sc_idx
        parts_def["crest"] = {"parent": "torso", "topology": "single", "connectivity": 8}
        joints_def["j_crest"] = {"child": "crest", "connectivity": 4, "min_contact_edges": 4}
        segs_def["seg_crest"] = {"part": "crest", "layer": "body", "mirror_segment": None}

    if with_vfx:
        v_idx = len(part_names)
        sv_idx = len(seg_names)
        part_names.append("vfx")
        seg_names.append("seg_vfx")
        # 1 seed pixel on ephemeral VFX layer at bottom-right away from body
        c[28, 28] = 6
        p[28, 28] = v_idx
        s[28, 28] = sv_idx
        parts_def["vfx"] = {"parent": None, "topology": "single", "connectivity": 8, "ephemeral_vfx": True}
        layers_list.append({"id": "vfx_fx", "name": "VFX", "z": 40, "visible": True, "opacity": 255})
        segs_def["seg_vfx"] = {
            "part": "vfx",
            "layer": "vfx_fx",
            "mirror_segment": None,
            "ephemeral_vfx": True,
        }
        layer_base_z["vfx_fx"] = 40

    Grid(c, pal).save(str(root / "master.pgrid"))
    save_parts_grid(str(root / "master.parts"), p, part_names)
    save_segments_grid(str(root / "master.segments"), s, seg_names)

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": parts_def,
        "joints": joints_def,
    }
    (root / "anatomy.json").write_text(json.dumps(anat_obj, indent=2), encoding="utf-8")

    layers_obj = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": layers_list,
        "segments": segs_def,
    }
    (root / "layers.json").write_text(json.dumps(layers_obj, indent=2), encoding="utf-8")

    mold_obj = {
        "schema": MOLD_SCHEMA,
        "mode": "master_cage25d",
        "bounds_policy": "clip",
        "interpolation": "ease_in_out",
        "defaults": {"max_depth_px": 6.0, "mls_alpha": 1.5, "micro_normal_strength": 0.35},
        "rig": {
            "spine": {
                "pelvis_xy": [16.0, 25.0],
                "mid_xy": [16.0, 17.0],
                "chest_xy": [16.0, 9.0],
                "parts": ["torso"],
                "layer": "body",
            },
            "bones": {
                "front_arm": {
                    "parent": "spine:chest",
                    "rest_xy": [21.0, 14.0],
                    "tip_xy": [25.0, 14.0],
                    "part": "front_arm",
                    "layer": "fg_arm",
                    "kind": "ik_limb",
                    "upper_length": 2.5,
                    "lower_length": 2.5,
                    "bend_sign": 1,
                },
            },
            "layer_base_z": layer_base_z,
            "torso_z_ref": 20,
        },
        "keyframes": {
            "f0": {"role": "neutral"},
            "f2": {
                "role": "impact_squash",
                "squash": {"axis_deg": 90.0, "factor": 0.85, "anchor_xy": [16.0, 25.0]},
                "spine": {"pelvis_pitch_deg": -6.0, "chest_pitch_deg": 12.0, "torso_yaw_deg": -12.0},
                "bones": {
                    "front_arm": {"ik_target_xy": [23.0, 10.0], "z_override": 10},
                },
            },
        },
    }
    (root / "mold.json").write_text(json.dumps(mold_obj, indent=2), encoding="utf-8")

    anim_dir = (root / shared_subdir) if shared_subdir else root
    anim_dir.mkdir(parents=True, exist_ok=True)
    rel_up = "../../" if shared_subdir and "/" in shared_subdir else ("../" if shared_subdir else "")

    vp_obj = {
        "schema": "pixelsmith-visual-plan/1",
        "intent": {
            "subject": "mold hero",
            "role": "player_character_sprite",
            "viewing_scale": "1x",
            "hard_constraints": ["palette-locked", "pixel-crisp-no-aa"],
            "acceptance_criteria": ["readable silhouette at 1x"],
            "canvas": [32, 32],
        },
        "planes": {"mode": "layered", "depth_order": [], "notes": "", "layers_ref": f"{rel_up}layers.json"},
        "anatomy": {"mode": "rigged", "parts_summary": [], "attachment_notes": "", "anatomy_ref": f"{rel_up}anatomy.json"},
        "shape": {
            "silhouette_goal": "clear 32x32 sprite",
            "proportion_notes": "",
            "negative_space_cues": [],
            "key_readability_features": [],
        },
        "form": {"mode": "volumetric_2d", "primary_masses": [], "plane_breaks": []},
        "materials": {
            "tunic": {"palette_chars": ["1", "2", "4"], "surface_class": "cloth", "assigned_parts": ["torso", "front_arm"]},
            **(
                {"bone_crest": {"palette_chars": ["5"], "surface_class": "bone", "assigned_parts": ["crest"]}}
                if with_crest
                else {}
            ),
        },
        "palette_light": {
            "palette_source": "sweetie16",
            "light_dir": "top-left",
            "outline_mode": "selective",
            "value_hierarchy": "dark outline -> mid fill -> bright highlight",
            "hue_shift_notes": "cool shadows, warm highlights",
        },
        "pixel_grammar": {
            "cluster_strategy": "coherent clusters",
            "dither_policy": "none",
            "intentional_1px": [],
            "contour_rules": "selective contour",
        },
        "motion": {"mode": "animated", "anticipated_clearance_parts": []},
    }
    (root / "visual_plan.json").write_text(json.dumps(vp_obj, indent=2), encoding="utf-8")

    return {
        "root": root,
        "anim_dir": anim_dir,
        "rel_up": rel_up,
        "anatomy": root / "anatomy.json",
        "layers": root / "layers.json",
        "mold": root / "mold.json",
        "visual_plan": root / "visual_plan.json",
    }


def test_resolve_frames_runs_live_mold_feeds_analytic_normals_keys_only_and_hide_layer_replay(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    paths = _make_m2_mold_ws(tmp_path / "ws_live_mold", with_vfx=True)
    ws = paths["root"]

    # f2.patch (Pass 1) adds non-VFX pixels outside Mold body; f2_ov.patch (Pass 3) adds a Pass-3 non-VFX pixel & VFX pixel (Condition C3 test)
    (ws / "f2.patch").write_text(
        "own -\nlayer body\nown torso\nset 2,2 3\nset 3,2 3\n",
        encoding="utf-8",
    )
    (ws / "f2_ov.patch").write_text(
        "own -\nlayer body\nown torso\nset 4,2 3\n"
        "own -\nlayer vfx_fx\nown vfx\nset 27,28 6\n",
        encoding="utf-8",
    )

    spec_obj = {
        "name": "mold_live",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "mold": "mold.json",
        "loop": True,
        "style": "limited",
        "normal_maps": True,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key", "role": "neutral"},
            {
                "id": "f1",
                "base": "f0",
                "duration_ms": 100,
                "kind": "inbetween",
                "between": ["f0", "f2"],
                "role": "anticipation",
            },
            {
                "id": "f2",
                "base": "master",
                "patch": "f2.patch",
                "override_patch": "f2_ov.patch",
                "duration_ms": 120,
                "kind": "key",
                "role": "impact_squash",
            },
        ],
    }
    sp_path = ws / "spec.json"
    sp_path.write_text(json.dumps(spec_obj, indent=2), encoding="utf-8")

    from pixelsmith.anim import spec_uses_layered_pipeline

    spec = load_spec(str(sp_path), workspace_root=str(ws))
    assert spec.mold_spec is not None
    assert spec.motion_plan_spec is None
    assert spec_uses_layered_pipeline(spec) is True

    frames = resolve_frames(spec)
    assert len(frames) == 3
    for rf in frames:
        assert rf.mold_blueprint is not None
        assert rf.mold_blueprint.analytic_normals is not None

    # Dynamic Z override from mold keyframe f2 applied to front_arm (z=10 < body z=20)
    assert frames[2].m2_state is not None
    assert frames[2].m2_state.layer_z_override.get("fg_arm") == 10

    # keys_only preserves mold_blueprint and analytic_normals
    k_frames = keys_only(frames)
    assert [kf.spec.id for kf in k_frames] == ["f0", "f2"]
    assert all(kf.mold_blueprint is not None and kf.mold_blueprint.analytic_normals is not None for kf in k_frames)

    # Full build + keys-only build with normal_maps=True -> 0px alpha parity (Condition C3!)
    for ok_flag, subdir in ((False, "out_full"), (True, "out_keys")):
        summ = anim_build(
            str(sp_path),
            out_dir=str(ws / subdir),
            workspace_root=str(ws),
            only_keys=ok_flag,
            normal_maps=True,
        )
        out_d = Path(summ["out_dir"])
        assert (out_d / "mold_live_normal.png").is_file()
        n_frames = 2 if ok_flag else 3
        for idx in range(n_frames):
            d_img = np.array(Image.open(out_d / "frames" / f"mold_live_{idx:02d}.png").convert("RGBA"), dtype=np.uint8)
            n_img = np.array(
                Image.open(out_d / "frames" / f"mold_live_{idx:02d}_normal.png").convert("RGBA"), dtype=np.uint8
            )
            assert verify_normal_map_parity(d_img, n_img, label=f"full={not ok_flag}_f{idx}") == []

    # Check f2 normal map specifically: added non-VFX pixels (2,2) and Pass-3 (4,2) have non-transparent normals; VFX pixel (27,28) is flat
    n_f2 = np.array(Image.open(ws / "out_full" / "frames" / "mold_live_02_normal.png").convert("RGBA"), dtype=np.uint8)
    assert n_f2[2, 2, 3] == 255 and n_f2[2, 2, 2] >= 128
    assert n_f2[2, 4, 3] == 255 and n_f2[2, 4, 2] >= 128
    assert tuple(int(v) for v in n_f2[28, 27]) == FLAT_NORMAL_RGBA

    # Isolated --hide-layer replay passes with 0 mismatches even without motion_plan.json
    _iso_states, r_findings = verify_isolated_layer_replay(spec, frames, ["fg_arm"])
    assert r_findings == []
    summ_hide = anim_build(
        str(sp_path),
        out_dir=str(ws / "out_hide"),
        workspace_root=str(ws),
        hide_layers=["fg_arm"],
    )
    assert summ_hide["replay_findings"] == []

    # Gate recognizes mold.json as valid motion contract (no missing-motion-contract)
    gate_rep = run_gate(sp_path, workspace_root=ws, profile="review", build_missing=False)
    assert "missing-motion-contract" not in gate_rep["deliverables"][0]["codes"]

    # NB3: choreo review-pack and cmd_qa execute layered pipeline cleanly for mold spec without motion_plan
    capsys.readouterr()
    rc_qa = cli_main([
        "qa", str(sp_path),
        "--workspace-root", str(ws),
        "--json",
    ])
    assert rc_qa in (0, 1)
    qa_json = json.loads(capsys.readouterr().out)
    assert qa_json["metrics"]["frames"] == 3
    rc_rp = cli_main([
        "choreo", "review-pack", str(sp_path),
        "--workspace-root", str(ws),
        "--visual-plan", str(paths["visual_plan"]),
        "-o", str(ws / "review_pack"),
    ])
    assert rc_rp == 0
    assert (ws / "review_pack" / "index.html").is_file()


def test_mode_m_rejects_chained_non_f0_base_and_mold_without_layers(tmp_path: Path):
    # 1. Chained non-f0 base in Mode M (f2.base == "f1") -> MoldError(code="invalid-spec-field")
    paths_chain = _make_m2_mold_ws(tmp_path / "ws_chain")
    ws_c = paths_chain["root"]
    sp_chain = ws_c / "spec.json"
    sp_chain.write_text(
        json.dumps(
            {
                "name": "chain_bad",
                "master": "master.pgrid",
                "anatomy": "anatomy.json",
                "layers": "layers.json",
                "mold": "mold.json",
                "frames": [
                    {"id": "f0", "base": "master", "kind": "key"},
                    {"id": "f1", "base": "f0", "kind": "inbetween", "between": ["f0", "f2"]},
                    {"id": "f2", "base": "f1", "kind": "key"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    with pytest.raises(MoldError) as exc_chain:
        load_spec(str(sp_chain), workspace_root=str(ws_c))
    assert exc_chain.value.code == "invalid-spec-field"

    # 2. "mold" without "layers" on M1 spec -> SpecError(code="mold-requires-layers")
    sp_m1_mold = ws_c / "spec_m1_mold.json"
    sp_m1_mold.write_text(
        json.dumps(
            {
                "name": "m1_mold_bad",
                "master": "master.pgrid",
                "anatomy": "anatomy.json",
                "mold": "mold.json",
                "frames": [{"id": "f0", "base": "master", "kind": "key"}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    with pytest.raises(SpecError) as exc_m1:
        load_spec(str(sp_m1_mold), workspace_root=str(ws_c))
    assert exc_m1.value.code == "mold-requires-layers"

    # 3. "mold" without "layers" on flat spec -> SpecError(code="mold-requires-layers")
    sp_flat_mold = ws_c / "spec_flat_mold.json"
    sp_flat_mold.write_text(
        json.dumps(
            {
                "name": "flat_mold_bad",
                "master": "master.pgrid",
                "mold": "mold.json",
                "frames": [{"id": "f0", "base": "master", "kind": "key"}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    with pytest.raises(SpecError) as exc_flat:
        load_spec(str(sp_flat_mold), workspace_root=str(ws_c))
    assert exc_flat.value.code == "mold-requires-layers"

    # 4. Condition C4 / Hostile Probe H7b: override_patch escaping trusted root WITHOUT motion_plan.json
    outside_patch = tmp_path / "evil_outside.patch"
    outside_patch.write_text("set 0,0 1\n", encoding="utf-8")

    # (a) Direct single-hop escape from ws_c/spec.json -> path-escapes-trusted-root
    sp_esc1 = ws_c / "spec_escape_1.json"
    sp_esc1.write_text(
        json.dumps(
            {
                "name": "escape_ov1",
                "master": "master.pgrid",
                "anatomy": "anatomy.json",
                "layers": "layers.json",
                "frames": [
                    {"id": "f0", "base": "master", "kind": "key"},
                    {"id": "f1", "base": "f0", "override_patch": "../evil_outside.patch", "kind": "key"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    with pytest.raises(SpecError) as exc_esc1:
        load_spec(str(sp_esc1), workspace_root=str(ws_c))
    assert exc_esc1.value.code == "path-escapes-trusted-root"

    # (b) Multi-hop ../../../evil_outside.patch from anim subdir WITHOUT motion_plan -> blocked before resolve!
    sub_anim = ws_c / "anims" / "walk"
    sub_anim.mkdir(parents=True, exist_ok=True)
    sp_esc3 = sub_anim / "spec.json"
    sp_esc3.write_text(
        json.dumps(
            {
                "name": "escape_ov3",
                "master": "../../master.pgrid",
                "anatomy": "../../anatomy.json",
                "layers": "../../layers.json",
                "frames": [
                    {"id": "f0", "base": "master", "kind": "key"},
                    {"id": "f1", "base": "f0", "override_patch": "../../../evil_outside.patch", "kind": "key"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    with pytest.raises(SpecError) as exc_esc3:
        load_spec(str(sp_esc3), workspace_root=str(ws_c))
    assert exc_esc3.value.code in ("path-escapes-trusted-root", "invalid-relative-path")


def test_frame_role_validation_and_role_scoped_rigid_material_policy_end_to_end(tmp_path: Path):
    paths = _make_m2_mold_ws(tmp_path / "ws_roles", with_crest=True, with_vfx=False)
    ws = paths["root"]
    vp = json.loads(paths["visual_plan"].read_text(encoding="utf-8"))

    # 1. Invalid FrameSpec.role -> SpecError(code="invalid-spec-field")
    sp_bad_role = ws / "spec_bad_role.json"
    sp_bad_role.write_text(
        json.dumps(
            {
                "name": "bad_role",
                "master": "master.pgrid",
                "anatomy": "anatomy.json",
                "layers": "layers.json",
                "frames": [
                    {"id": "f0", "base": "master", "kind": "key", "role": "invalid"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    with pytest.raises(SpecError) as exc_role:
        load_spec(str(sp_bad_role), workspace_root=str(ws))
    assert exc_role.value.code == "invalid-spec-field"

    # 2. squash_stretch on a bone part ("crest") strictly scoped to impact_squash frame f2 -> PASSES all 3 callers!
    mp_ok_obj = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [
            {
                "id": "squash_crest_impact",
                "kind": "squash_stretch",
                "part": "crest",
                "target_layer": "body",
                "anchor": "bottom",
                "frames": ["f2"],
                "frame_scales": {"f2": [1.0, 0.75]},
                "preserve_volume": False,
                "bounds_policy": "clip",
            }
        ],
    }
    (ws / "motion_plan_ok.json").write_text(json.dumps(mp_ok_obj, indent=2), encoding="utf-8")
    sp_ok = ws / "spec_ok.json"
    sp_ok.write_text(
        json.dumps(
            {
                "name": "role_ok",
                "master": "master.pgrid",
                "anatomy": "anatomy.json",
                "layers": "layers.json",
                "motion_plan": "motion_plan_ok.json",
                "loop": False,
                "frames": [
                    {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
                    {"id": "f1", "base": "f0", "kind": "key", "role": "neutral"},
                    {"id": "f2", "base": "f0", "kind": "key", "role": "impact_squash"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    spec_ok = load_spec(str(sp_ok), workspace_root=str(ws))
    loaded_ok = load_motion_plan(
        ws / "motion_plan_ok.json",
        spec=spec_ok,
        visual_plan=vp,
        anatomy_spec=spec_ok.anatomy_spec,
        layers_spec=spec_ok.layers_spec,
        strict_rigid_veto=True,
    )
    assert loaded_ok["operators"][0]["id"] == "squash_crest_impact"
    frames_ok = resolve_frames(spec_ok)
    assert len(frames_ok) == 3
    qa_ok = evaluate_anim_qa(spec_ok, frames_ok, visual_plan=vp)
    assert not any(f.get("code") == "material-deform-violation" for f in qa_ok["findings"])
    # NB3: CLI `choreo review-pack` with --visual-plan on role-exempt rigid material passes cleanly!
    rc_rp_role = cli_main([
        "choreo", "review-pack", str(sp_ok),
        "--workspace-root", str(ws),
        "--visual-plan", str(paths["visual_plan"]),
        "-o", str(ws / "review_pack_role"),
    ])
    assert rc_rp_role == 0
    assert (ws / "review_pack_role" / "index.html").is_file()

    # 3. Same operator targeting f1 (role="neutral") -> material-deform-violation across load_motion_plan, resolve, & QA!
    mp_bad_obj = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [
            {
                "id": "squash_crest_neutral",
                "kind": "squash_stretch",
                "part": "crest",
                "target_layer": "body",
                "anchor": "bottom",
                "frames": ["f1"],
                "frame_scales": {"f1": [1.0, 0.75]},
                "preserve_volume": False,
                "bounds_policy": "clip",
            }
        ],
    }
    mp_bad_p = ws / "motion_plan_bad.json"
    mp_bad_p.write_text(json.dumps(mp_bad_obj, indent=2), encoding="utf-8")

    # Caller 1: load_motion_plan
    with pytest.raises(MotionPlanError) as exc_mp:
        load_motion_plan(
            mp_bad_p,
            spec=spec_ok,
            visual_plan=vp,
            anatomy_spec=spec_ok.anatomy_spec,
            layers_spec=spec_ok.layers_spec,
            strict_rigid_veto=True,
        )
    assert exc_mp.value.code == "material-deform-violation"

    # Caller 2: evaluate_motion_pipeline / resolve_frames with unstrict loaded plan
    unstrict_bad = load_motion_plan(
        mp_bad_p,
        spec=spec_ok,
        visual_plan=vp,
        anatomy_spec=spec_ok.anatomy_spec,
        layers_spec=spec_ok.layers_spec,
        strict_rigid_veto=False,
    )
    with pytest.raises(MotionPlanError) as exc_ops:
        evaluate_motion_pipeline(spec_ok, unstrict_bad, visual_plan=vp)
    assert exc_ops.value.code == "material-deform-violation"

    # Caller 3: evaluate_anim_qa
    qa_bad = evaluate_anim_qa(spec_ok, frames_ok, motion_plan=unstrict_bad, visual_plan=vp)
    assert any(f.get("code") == "material-deform-violation" for f in qa_bad["findings"])

    # 4. part_compliance "articulated_armor" allows spine/torso flexion on metal-classed armored torso without veto
    vp_armor = json.loads(json.dumps(vp))
    vp_armor["materials"]["tunic"]["surface_class"] = "metal"
    (ws / "visual_plan.json").write_text(json.dumps(vp_armor, indent=2), encoding="utf-8")

    mp_armor_obj = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "part_compliance": {
            "torso": {"class": "articulated_armor", "layer": "body"},
        },
        "operators": [
            {
                "id": "flex_armored_torso",
                "kind": "anchored_shear",
                "part": "torso",
                "target_layer": "body",
                "axis": "x",
                "anchor_edge": "bottom",
                "anchor_lock_lines": 2,
                "frame_q": {"f1": 1},
                "bounds_policy": "clip",
            }
        ],
    }
    mp_armor_p = ws / "motion_plan_armor.json"
    mp_armor_p.write_text(json.dumps(mp_armor_obj, indent=2), encoding="utf-8")
    sp_armor = ws / "spec_armor.json"
    sp_armor.write_text(
        json.dumps(
            {
                "name": "armor_ok",
                "master": "master.pgrid",
                "anatomy": "anatomy.json",
                "layers": "layers.json",
                "motion_plan": "motion_plan_armor.json",
                "loop": False,
                "frames": [
                    {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
                    {"id": "f1", "base": "f0", "kind": "key", "role": "neutral"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    spec_armor = load_spec(str(sp_armor), workspace_root=str(ws))
    frames_armor = resolve_frames(spec_armor)
    qa_armor = evaluate_anim_qa(spec_armor, frames_armor, visual_plan=vp_armor)
    assert not any(f.get("code") == "material-deform-violation" for f in qa_armor["findings"])


def test_policy_b_lock_with_mold_rig_preserves_m1_and_non_mold_m2_shared_root_and_catches_tampering(tmp_path: Path):
    ws = tmp_path / "ws_shared_lock"
    _make_m2_mold_ws(ws, with_vfx=False)

    # Rename mold.json -> mold_rig.json to verify arbitrary valid relative path inside anat_dir
    mold_rig_p = ws / "mold_rig.json"
    mold_rig_p.write_text((ws / "mold.json").read_text(encoding="utf-8"), encoding="utf-8")
    (ws / "mold.json").unlink()

    # Create 3 animations sharing this sprite root: (a) mold M2, (b) non-mold M2, (c) M1
    for slug, extras, f_list in (
        (
            "mold_anim",
            {"layers": "../../layers.json", "mold": "../../mold_rig.json"},
            [
                {"id": "f0", "base": "master", "kind": "key"},
                {"id": "f1", "base": "f0", "kind": "inbetween", "between": ["f0", "f2"]},
                {"id": "f2", "base": "master", "kind": "key"},
            ],
        ),
        (
            "m2_anim",
            {"layers": "../../layers.json"},
            [
                {"id": "f0", "base": "master", "kind": "key"},
                {"id": "f1", "base": "f0", "kind": "key"},
            ],
        ),
        (
            "m1_anim",
            {},
            [
                {"id": "f0", "base": "master", "kind": "key"},
                {"id": "f1", "base": "f0", "kind": "key"},
            ],
        ),
    ):
        adir = ws / "anims" / slug
        adir.mkdir(parents=True, exist_ok=True)
        (adir / "spec.json").write_text(
            json.dumps(
                {
                    "name": slug,
                    "master": "../../master.pgrid",
                    "anatomy": "../../anatomy.json",
                    **extras,
                    "frames": f_list,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    # Write Policy B lock via CLI `pixelsmith anatomy lock --mold` (NB1!)
    rc_lock = cli_main([
        "anatomy",
        "lock",
        str(ws / "anatomy.json"),
        "--layers",
        str(ws / "layers.json"),
        "--mold",
        str(mold_rig_p),
        "--workspace-root",
        str(ws),
    ])
    assert rc_lock == 0

    lock_raw = json.loads((ws / "anatomy.lock.json").read_text(encoding="utf-8"))
    assert set(lock_raw.keys()) == {"schema", "mode", "canonicalization", "files", "mold_rig"}
    assert "mold_rig.json" not in lock_raw["files"]
    assert lock_raw["mold_rig"] == {
        "path": "mold_rig.json",
        "sha256": canonical_sha256(mold_rig_p),
    }

    # Verify ALL THREE specs sharing the sprite root PASS verify_anatomy_lock (closes H2!)
    for slug in ("mold_anim", "m2_anim", "m1_anim"):
        verify_anatomy_lock(str(ws / "anims" / slug / "spec.json"), workspace_root=ws)

    # Verify build_input_hashes hashes spec.mold and detects mold_rig tampering
    mold_spec = load_spec(str(ws / "anims" / "mold_anim" / "spec.json"), workspace_root=str(ws))
    hashes_before = compute_build_input_hashes(mold_spec)
    assert "mold.json" in hashes_before

    # Mutate mold_rig.json -> verify_anatomy_lock raises LockError("lock-invalidated") & hash changes
    mr_mut = json.loads(mold_rig_p.read_text(encoding="utf-8"))
    mr_mut["notes"] = "tampered rig"
    mold_rig_p.write_text(json.dumps(mr_mut, indent=2), encoding="utf-8")

    with pytest.raises(LockError) as exc_tamper:
        verify_anatomy_lock(str(ws / "anims" / "mold_anim" / "spec.json"), workspace_root=ws)
    assert exc_tamper.value.code == "lock-invalidated" or "lock-invalidated" in str(exc_tamper.value)

    hashes_after = compute_build_input_hashes(mold_spec)
    assert hashes_after["mold.json"] != hashes_before["mold.json"]

    # Important #4: malformed mold_rig.json raises LockError (never raw JSONDecodeError)
    mold_rig_p.write_text("{corrupt mold json", encoding="utf-8")
    with pytest.raises(LockError) as exc_bad_json:
        verify_anatomy_lock(str(ws / "anims" / "mold_anim" / "spec.json"), workspace_root=ws)
    assert "lock-invalidated" in str(exc_bad_json.value)


def test_autoload_visual_plan_skips_symlink_or_junction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Important #2: auto-loading visual_plan.json skips symlinked/junctioned files in anim.py and motion_ops.py."""
    from pixelsmith import anim as anim_pkg_mod, motion_ops as motion_ops_mod

    paths = _make_m2_mold_ws(tmp_path / "ws_sym_vp", with_vfx=False)
    ws = paths["root"]
    vp_p = paths["visual_plan"]
    # Put an invalid/trap visual_plan payload that would either fail or inject custom material if loaded
    vp_trap = json.loads(vp_p.read_text(encoding="utf-8"))
    vp_trap["materials"]["tunic"]["surface_class"] = "metal"
    vp_p.write_text(json.dumps(vp_trap, indent=2), encoding="utf-8")

    (ws / "f1_ov.patch").write_text(
        "layer body\nground_squash torso factor 0.85 anchor_y 25\n",
        encoding="utf-8",
    )
    sp_p = ws / "spec.json"
    sp_p.write_text(
        json.dumps(
            {
                "name": "sym_vp",
                "master": "master.pgrid",
                "anatomy": "anatomy.json",
                "layers": "layers.json",
                "loop": False,
                "frames": [
                    {"id": "f0", "base": "master", "kind": "key", "role": "neutral"},
                    {"id": "f1", "base": "f0", "override_patch": "f1_ov.patch", "kind": "key", "role": "neutral"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    sp = load_spec(str(sp_p), workspace_root=str(ws))

    from pixelsmith import polish2d as polish2d_mod

    orig_anim_sym = anim_pkg_mod.is_symlink_or_junction
    monkeypatch.setattr(anim_pkg_mod, "is_symlink_or_junction", lambda p: Path(p) == vp_p or orig_anim_sym(p))
    assert hasattr(motion_ops_mod, "is_symlink_or_junction")
    orig_mo_sym = motion_ops_mod.is_symlink_or_junction
    monkeypatch.setattr(motion_ops_mod, "is_symlink_or_junction", lambda p: Path(p) == vp_p or orig_mo_sym(p))

    # Spy on evaluate_motion_pipeline and apply_polish_patch to verify BOTH anim.py and motion_ops.py pass visual_plan=None
    seen_vp: List[Any] = []
    seen_polish_vp: List[Any] = []
    orig_emp = motion_ops_mod.evaluate_motion_pipeline
    orig_app = polish2d_mod.apply_polish_patch

    def _spy_emp(s, mp, **kw):
        seen_vp.append(kw.get("visual_plan"))
        return orig_emp(s, mp, **kw)

    def _spy_app(*args, **kwargs):
        seen_polish_vp.append(kwargs.get("visual_plan"))
        return orig_app(*args, **kwargs)

    monkeypatch.setattr(motion_ops_mod, "evaluate_motion_pipeline", _spy_emp)
    monkeypatch.setattr(polish2d_mod, "apply_polish_patch", _spy_app)
    frames, _ = anim_pkg_mod.resolve_frames_with_motion_context(sp)
    assert len(frames) == 2
    assert seen_vp == [None]
    assert seen_polish_vp == [None]

    # Direct evaluate_motion_pipeline call with visual_plan=None also ignores symlinked vp_p
    frames_direct, _ = orig_emp(sp, None, visual_plan=None)
    assert len(frames_direct) == 2
    assert seen_polish_vp == [None, None]


def test_choreo_review_pack_passes_alt_choreography_to_evaluate_anim_qa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Trivial Minor (cli.py:1359): --choreography <alt.json> flows to both evaluate_anim_qa and evaluate_choreo_qa."""
    import shutil
    from pixelsmith import cli as cli_mod

    ws = tmp_path / "ws_rp_choreo"
    shutil.copytree(Path(__file__).resolve().parents[1] / "evals" / "corpus" / "held_out_v16" / "defect_era2_rigid_spine_and_detached_smear", ws)
    (ws / ".git").mkdir(exist_ok=True)
    alt_choreo = json.loads((ws / "choreography.json").read_text(encoding="utf-8"))
    alt_choreo["part_roles"]["torso"] = "quiet"
    alt_p = ws / "alt_choreo.json"
    alt_p.write_text(json.dumps(alt_choreo, indent=2), encoding="utf-8")

    captured_choreos: List[Any] = []
    orig_eval_qa = cli_mod.evaluate_anim_qa

    def _spy_qa(*args, **kwargs):
        captured_choreos.append(kwargs.get("choreo"))
        return orig_eval_qa(*args, **kwargs)

    monkeypatch.setattr(cli_mod, "evaluate_anim_qa", _spy_qa)
    rc = cli_main([
        "choreo", "review-pack", str(ws / "spec.json"),
        "--workspace-root", str(ws),
        "--visual-plan", str(ws / "visual_plan.json"),
        "--choreography", str(alt_p),
        "-o", str(ws / "rp_out"),
    ])
    assert rc == 0
    assert len(captured_choreos) == 1 and captured_choreos[0] is not None
    assert captured_choreos[0]["part_roles"]["torso"] == "quiet"
