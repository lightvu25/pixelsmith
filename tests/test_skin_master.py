"""Tests for Task 3B: base='f0' Rigid + Split-Ready 2D-skin mode (--skin-master)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import load_anatomy, save_parts_grid
from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.grid import Grid
from pixelsmith.layers import save_segments_grid
from pixelsmith.palette import load_palette
from pixelsmith.rig25d import Rig25DError, draft_rig25d_animation, init_rig25d


def _build_master_workspace(ws: Path) -> tuple[Path, Path, Path, Path]:
    """Create a 64x64 M2 master with torso, unmapped jaw, rigid front_right, and split rear_right_upper+lower."""
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    pal = load_palette("sweetie16")
    h, w = 64, 64
    c = np.full((h, w), -1, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    s = np.full((h, w), -1, dtype=np.int16)

    # Part indices:
    # 0: torso, 1: jaw (unmapped!), 2: front_right (rigid), 3: rear_right_upper, 4: rear_right_lower
    part_names = ["torso", "jaw", "front_right", "rear_right_upper", "rear_right_lower"]
    seg_names = ["seg_torso", "seg_jaw", "seg_front_right", "seg_rear_upper", "seg_rear_lower"]

    # Torso: central body (x=22..40, y=22..34)
    c[22:35, 22:41] = 2
    c[24:33, 24:39] = 3
    p[22:35, 22:41] = 0
    s[22:35, 22:41] = 0

    # Unmapped secondary part `jaw`: child of torso (x=41..47, y=25..31)
    c[25:32, 41:48] = 12
    c[27:30, 43:47] = 13
    p[25:32, 41:48] = 1
    s[25:32, 41:48] = 1

    # Single-part rigid limb `front_right`: child of torso (x=35..39, y=35..49)
    c[35:50, 35:40] = 5
    c[36:49, 36:39] = 6
    p[35:50, 35:40] = 2
    s[35:50, 35:40] = 2

    # Split 2-bone limb: `rear_right_upper` (x=23..27, y=35..42) -> `rear_right_lower` (x=23..27, y=43..50)
    c[35:43, 23:28] = 8
    c[36:42, 24:27] = 9
    p[35:43, 23:28] = 3
    s[35:43, 23:28] = 3

    c[43:51, 23:28] = 10
    c[44:50, 24:27] = 11
    p[43:51, 23:28] = 4
    s[43:51, 23:28] = 4

    master_p = ws / "master.pgrid"
    Grid(c, pal).save(str(master_p))
    save_parts_grid(str(ws / "master.parts"), p, part_names)
    save_segments_grid(str(ws / "master.segments"), s, seg_names)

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
                    "jaw": {"parent": "torso", "topology": "single", "connectivity": 8, "is_attachment_unit": True},
                    "front_right": {
                        "parent": "torso",
                        "topology": "single",
                        "connectivity": 8,
                        "is_attachment_unit": True,
                    },
                    "rear_right_upper": {
                        "parent": "torso",
                        "topology": "single",
                        "connectivity": 8,
                        "is_attachment_unit": True,
                    },
                    "rear_right_lower": {
                        "parent": "rear_right_upper",
                        "topology": "single",
                        "connectivity": 8,
                        "is_attachment_unit": True,
                    },
                },
                "joints": {
                    "j_jaw": {"child": "jaw", "connectivity": 8, "min_contact_edges": 1},
                    "j_front_right": {"child": "front_right", "connectivity": 8, "min_contact_edges": 1},
                    "j_rear_upper": {"child": "rear_right_upper", "connectivity": 8, "min_contact_edges": 1},
                    "j_rear_lower": {"child": "rear_right_lower", "connectivity": 8, "min_contact_edges": 1},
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
                    {"id": "custom_body", "name": "Custom Body", "z": 10, "visible": True, "opacity": 255},
                    {"id": "custom_limbs", "name": "Custom Limbs", "z": 20, "visible": True, "opacity": 255},
                ],
                "segments": {
                    "seg_torso": {"part": "torso", "layer": "custom_body", "mirror_segment": None},
                    "seg_jaw": {"part": "jaw", "layer": "custom_body", "mirror_segment": None},
                    "seg_front_right": {"part": "front_right", "layer": "custom_limbs", "mirror_segment": None},
                    "seg_rear_upper": {"part": "rear_right_upper", "layer": "custom_limbs", "mirror_segment": None},
                    "seg_rear_lower": {"part": "rear_right_lower", "layer": "custom_limbs", "mirror_segment": None},
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    rig_p = ws / "quad_rig.json"
    rig_p.write_text(json.dumps(init_rig25d(archetype="quadruped", canvas_size=(64, 64)), indent=2), encoding="utf-8")
    return rig_p, master_p, anat_p, layers_p


def test_skin_master_base_f0_rigid_split_2bone_and_unmapped_parts(tmp_path: Path):
    ws = tmp_path / "ws_skin"
    rig_p, master_p, _anat_p, _layers_p = _build_master_workspace(ws)
    out_dir = ws / "anims" / "run"

    rep = draft_rig25d_animation(
        rig_p,
        action="run",
        out_dir=out_dir,
        frames=12,
        skin_master=master_p,
        part_map={
            "fore_r": "front_right",
            "hind_r": ["rear_right_upper", "rear_right_lower"],
        },
    )
    assert rep["skin_mode"] is True

    spec_raw = json.loads((out_dir / "spec.json").read_text(encoding="utf-8"))
    # Critical anti-melt invariant: EVERY frame f1..f11 has base == "f0" (ZERO chained melt!)
    assert spec_raw["frames"][0]["id"] == "f0"
    for fe in spec_raw["frames"][1:]:
        assert fe["base"] == "f0", f"frame {fe['id']} chained off {fe['base']!r} instead of 'f0'!"

    # Master layers preserved verbatim
    layers_out = json.loads((out_dir / "layers.json").read_text(encoding="utf-8"))
    assert [l["id"] for l in layers_out["layers"]] == ["custom_body", "custom_limbs"]

    # Check emitted patches: rotsprite + move_part, ZERO deform_clear wipes, distinct upper/lower angles
    all_patch_txt = ""
    upper_angles = set()
    lower_angles = set()
    for fe in spec_raw["frames"][1:]:
        ptxt = (out_dir / fe["patch"]).read_text(encoding="utf-8")
        assert "deform_clear" not in ptxt, f"skin-master must not emit deform_clear wipes in {fe['patch']}"
        all_patch_txt += ptxt + "\n"
        for line in ptxt.splitlines():
            if line.startswith("rotate_part rear_right_upper by "):
                upper_angles.add(round(float(line.split()[3]), 2))
            elif line.startswith("rotate_part rear_right_lower by "):
                lower_angles.add(round(float(line.split()[3]), 2))
    assert "method rotsprite" in all_patch_txt
    assert len(upper_angles) >= 2 and len(lower_angles) >= 2
    assert upper_angles != lower_angles, "split upper/lower parts should receive distinct IK shoulder/elbow angles!"

    # Resolve all 12 frames cleanly through Pixelsmith M2 engine
    spec = load_spec(str(out_dir / "spec.json"), workspace_root=str(ws))
    rfs = resolve_frames(spec)
    assert len(rfs) == 12

    # Unmapped jaw stays intact (100% pixel area preserved) across all frames and moves with torso
    anat_out = load_anatomy(str(out_dir / "anatomy.json"), workspace_root=ws)
    jaw_idx = anat_out.part_to_idx["jaw"]
    f0_jaw_area = int((rfs[0].m2_state.layer_parts["custom_body"] == jaw_idx).sum())
    assert f0_jaw_area == 49
    for rf in rfs[1:]:
        cur_jaw_area = int((rf.m2_state.layer_parts["custom_body"] == jaw_idx).sum())
        assert cur_jaw_area == f0_jaw_area, f"unmapped jaw lost pixels on {rf.spec.id} ({cur_jaw_area} vs {f0_jaw_area})"

    # Split limb parts keep healthy pixel retention (no cumulative pixel melt)
    ru_idx = anat_out.part_to_idx["rear_right_upper"]
    rl_idx = anat_out.part_to_idx["rear_right_lower"]
    ru0 = int((rfs[0].m2_state.layer_parts["custom_limbs"] == ru_idx).sum())
    rl0 = int((rfs[0].m2_state.layer_parts["custom_limbs"] == rl_idx).sum())
    for rf in rfs[1:]:
        ru_k = int((rf.m2_state.layer_parts["custom_limbs"] == ru_idx).sum())
        rl_k = int((rf.m2_state.layer_parts["custom_limbs"] == rl_idx).sum())
        assert ru_k >= int(0.70 * ru0), f"rear_right_upper degraded on {rf.spec.id}: {ru_k} vs {ru0}"
        assert rl_k >= int(0.70 * rl0), f"rear_right_lower degraded on {rf.spec.id}: {rl_k} vs {rl0}"

    # CLI roundtrip with --skin-master and --part-map JSON file + --normal-maps
    from pixelsmith.cli import main as cli_main

    pm_file = ws / "pm.json"
    pm_file.write_text(json.dumps({"fore_r": "front_right"}), encoding="utf-8")
    out_cli = ws / "anims" / "run_cli"
    rc = cli_main([
        "rig", "draft", str(rig_p),
        "--action", "run",
        "--out", str(out_cli),
        "--frames", "12",
        "--skin-master", str(master_p),
        "--part-map", str(pm_file),
        "--normal-maps",
        "--json",
    ])
    assert rc == 0
    cli_spec = json.loads((out_cli / "spec.json").read_text(encoding="utf-8"))
    assert cli_spec["normal_maps"] is True
    assert all(fe["base"] == "f0" for fe in cli_spec["frames"][1:])


def test_skin_master_symlink_or_workspace_escape_rejected(tmp_path: Path):
    ws = tmp_path / "ws_sec"
    rig_p, master_p, _anat_p, _layers_p = _build_master_workspace(ws)

    # 1. Parent-escaping skin_master outside trusted workspace root
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_master = outside_dir / "evil.pgrid"
    outside_master.write_bytes(master_p.read_bytes())
    with pytest.raises(Rig25DError) as ei:
        draft_rig25d_animation(
            rig_p,
            action="run",
            out_dir=ws / "anims" / "bad1",
            frames=12,
            skin_master=outside_master,
        )
    assert ei.value.code == "path-escapes-trusted-root"

    # 2. Parent-escaping part_map file outside trusted workspace root
    outside_pm = outside_dir / "evil_map.json"
    outside_pm.write_text(json.dumps({"fore_r": "front_right"}), encoding="utf-8")
    with pytest.raises(Rig25DError) as ei2:
        draft_rig25d_animation(
            rig_p,
            action="run",
            out_dir=ws / "anims" / "bad2",
            frames=12,
            skin_master=master_p,
            part_map=outside_pm,
        )
    assert ei2.value.code == "path-escapes-trusted-root"

    # 3. Symlinked skin_master (if OS supports symlink creation without admin)
    link_master = ws / "link_master.pgrid"
    try:
        os.symlink(str(master_p), str(link_master))
    except OSError:
        return
    with pytest.raises(Rig25DError) as ei3:
        draft_rig25d_animation(
            rig_p,
            action="run",
            out_dir=ws / "anims" / "bad3",
            frames=12,
            skin_master=link_master,
        )
    assert ei3.value.code == "path-escapes-trusted-root"
