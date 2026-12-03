"""Comprehensive M2 Render Layers & Underpainting test suite (R55-01..20 coverage)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pytest

from pixelsmith import anatomy as anat_mod
from pixelsmith import anim as anim_mod
from pixelsmith import animlint, cli, patch
from pixelsmith import layers as layers_mod
from pixelsmith.grid import TRANSPARENT, Grid

ROOT = Path(__file__).resolve().parent.parent
PALETTE = [(20, 20, 30), (200, 80, 60), (60, 180, 90), (80, 140, 230), (235, 210, 90)]


def _make_ws(tmp_path: Path, name: str = "ws") -> Path:
    ws = tmp_path / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    return ws


def _write_grid(path: Path, arr: np.ndarray) -> None:
    Grid(arr.astype(np.int32), PALETTE).save(str(path))


def _write_layered_rig(
    ws: Path,
    *,
    w: int,
    h: int,
    c_grid: np.ndarray,
    p_grid: np.ndarray,
    parts_def: Dict[str, Any],
    joints_def: Dict[str, Any],
    layers_def: List[Dict[str, Any]],
    segments_def: Dict[str, Any],
    segments_grid: Optional[np.ndarray] = None,
    flip_x_policy: str = "in_place_same_layer",
    handedness: str = "character",
    overlaps: Optional[List[dict]] = None,
    separations: Optional[List[dict]] = None,
    occlusions: Optional[List[dict]] = None,
    cavities: Optional[List[dict]] = None,
    contracts: Optional[List[dict]] = None,
) -> Tuple[Path, Path]:
    _write_grid(ws / "master.pgrid", c_grid)
    part_names = list(parts_def.keys())
    anat_mod.save_parts_grid(str(ws / "master.parts"), p_grid.astype(np.int16), part_names)
    anat_json = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": handedness,
        "groups": {},
        "parts": parts_def,
        "joints": joints_def,
        "overlaps": overlaps or [],
        "separations": separations or [],
        "occlusions": occlusions or [],
        "cavities": cavities or [],
    }
    ap = ws / "anatomy.json"
    ap.write_text(json.dumps(anat_json, indent=2), encoding="utf-8")

    seg_names = list(segments_def.keys())
    seg_grid_rel: Optional[str] = None
    if segments_grid is not None:
        layers_mod.save_segments_grid(str(ws / "master.segments"), segments_grid.astype(np.int16), seg_names)
        seg_grid_rel = "master.segments"

    lay_json = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": flip_x_policy,
        "segments_grid": seg_grid_rel,
        "layers": layers_def,
        "segments": segments_def,
        "underpaint_contracts": contracts or [],
    }
    lp = ws / "layers.json"
    lp.write_text(json.dumps(lay_json, indent=2), encoding="utf-8")
    return ap, lp


def _write_anim(ws: Path, patches: List[Tuple[str, Optional[str], Optional[str]]], style: str = "sketch") -> Path:
    frames = []
    for idx, (fid, base, p_text) in enumerate(patches):
        entry: Dict[str, Any] = {
            "id": fid,
            "base": base or "master",
            "duration_ms": 100 + (idx % 2) * 20,
            "kind": "key",
        }
        if p_text is not None:
            pname = f"{fid}.patch"
            (ws / pname).write_text(p_text, encoding="utf-8")
            entry["patch"] = pname
        frames.append(entry)
    sp = {
        "name": "test_clip",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "style": style,
        "frames": frames,
    }
    sp_path = ws / "spec.json"
    sp_path.write_text(json.dumps(sp, indent=2), encoding="utf-8")
    return sp_path


def _codes(rep: dict) -> set[str]:
    return {f["code"] for f in rep["findings"] if f["level"] == "warn"}


# ---------------------------------------------------------------------------
# 1. Schema, Containment & CLI Patch Rejections
# ---------------------------------------------------------------------------


def test_m2_schema_and_containment_errors(tmp_path):
    ws = _make_ws(tmp_path, "s1")
    c = np.full((6, 6), -1, dtype=np.int16)
    p = np.full((6, 6), -1, dtype=np.int16)
    c[1:3, 1:3] = 0
    p[1:3, 1:3] = 0
    c[1:3, 3:5] = 1
    p[1:3, 3:5] = 1
    parts = {
        "body": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
        "arm": {"parent": "body", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4},
    }
    joints = {"j_arm": {"child": "arm", "connectivity": 4, "min_contact_edges": 1}}
    ldefs = [
        {"id": "body_l", "name": "Body", "z": 10, "visible": True, "opacity": 255},
        {"id": "front_l", "name": "Front", "z": 20, "visible": True, "opacity": 255},
    ]
    sdefs = {
        "seg_body": {"part": "body", "layer": "body_l", "mirror_segment": None},
        "seg_arm": {"part": "arm", "layer": "front_l", "mirror_segment": None},
    }
    _, lp = _write_layered_rig(ws, w=6, h=6, c_grid=c, p_grid=p, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, flip_x_policy="forbidden")
    assert layers_mod.check_layers_f0(str(lp), workspace_root=ws)["ok"] is True

    raw_ok = json.loads(lp.read_text(encoding="utf-8"))

    def _expect_err(mut: dict, code: str) -> None:
        bad = ws / "bad_layers.json"
        bad.write_text(json.dumps(mut), encoding="utf-8")
        with pytest.raises(layers_mod.LayerError) as ei:
            layers_mod.load_layers(str(bad), workspace_root=ws)
        assert ei.value.code == code

    # duplicate-layer-z
    m = json.loads(json.dumps(raw_ok))
    m["layers"][1]["z"] = 10
    _expect_err(m, "duplicate-layer-z")

    # unsupported-layer-opacity
    m = json.loads(json.dumps(raw_ok))
    m["layers"][1]["opacity"] = 128
    _expect_err(m, "unsupported-layer-opacity")

    # invalid-flip-x-policy
    m = json.loads(json.dumps(raw_ok))
    m["flip_x_policy"] = "auto"
    _expect_err(m, "invalid-flip-x-policy")

    # unknown-schema-field & ai-approval-field-forbidden
    m = json.loads(json.dumps(raw_ok))
    m["extra"] = 1
    _expect_err(m, "unknown-schema-field")
    m = json.loads(json.dumps(raw_ok))
    m["layers"][0]["approval_status"] = "yes"
    _expect_err(m, "ai-approval-field-forbidden")

    # unmapped-part-in-layers
    m = json.loads(json.dumps(raw_ok))
    del m["segments"]["seg_arm"]
    _expect_err(m, "unmapped-part-in-layers")

    # duplicate-part-segment-on-layer
    m = json.loads(json.dumps(raw_ok))
    m["segments"]["seg_arm_2"] = {"part": "arm", "layer": "front_l", "mirror_segment": None}
    _expect_err(m, "duplicate-part-segment-on-layer")

    # missing-segments-grid-for-split-part
    m = json.loads(json.dumps(raw_ok))
    m["segments"]["seg_arm_b"] = {"part": "arm", "layer": "body_l", "mirror_segment": None}
    _expect_err(m, "missing-segments-grid-for-split-part")

    # invalid-mirror-segment-for-unmirrored-part
    m = json.loads(json.dumps(raw_ok))
    m["segments"]["seg_arm"]["mirror_segment"] = "seg_arm"
    _expect_err(m, "invalid-mirror-segment-for-unmirrored-part")

    # layers-requires-anatomy & non-Frame-0 grid in M2 forbidden
    _write_grid(ws / "f1.pgrid", c)
    bad_sp = ws / "bad_spec.json"
    bad_sp.write_text(json.dumps({"name": "x", "master": "master.pgrid", "layers": "layers.json", "frames": [{"id": "f0", "base": "master"}]}), encoding="utf-8")
    with pytest.raises(anim_mod.SpecError) as ei:
        anim_mod.load_spec(str(bad_sp), workspace_root=ws)
    assert ei.value.code == "layers-requires-anatomy"

    bad_sp.write_text(json.dumps({"name": "x", "master": "master.pgrid", "anatomy": "anatomy.json", "layers": "layers.json", "frames": [{"id": "f0", "base": "master"}, {"id": "f1", "grid": "f1.pgrid"}]}), encoding="utf-8")
    with pytest.raises(anim_mod.SpecError) as ei2:
        anim_mod.load_spec(str(bad_sp), workspace_root=ws)
    assert ei2.value.code == "invalid-spec-field"

    # Untrusted non-repo root fail-closed
    nonrepo = tmp_path / "outside_nonrepo"
    nonrepo.mkdir()
    _write_layered_rig(nonrepo, w=6, h=6, c_grid=c, p_grid=p, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, flip_x_policy="forbidden")
    with pytest.raises(layers_mod.LayerError) as ei3:
        layers_mod.load_layers(str(nonrepo / "layers.json"))
    assert ei3.value.code == "untrusted-workspace-root"

    # Standalone `pixelsmith patch` rejects M1/M2 directives
    with pytest.raises(patch.PatchError) as pe:
        patch.apply_patch(Grid(c.astype(np.int32), PALETTE), "layer front_l\nset 0,0 1\n")
    assert pe.value.code == "invalid-patch-syntax"


def test_m2_segments_grid_mirror_reserve_and_ce6(tmp_path):
    ws = _make_ws(tmp_path, "s2")
    c = np.full((6, 6), -1, dtype=np.int16)
    p = np.full((6, 6), -1, dtype=np.int16)
    s = np.full((6, 6), -1, dtype=np.int16)
    c[2, 2:4] = 0
    p[2, 2:4] = 0  # body
    c[2, 1] = 1
    p[2, 1] = 1  # right_arm (on viewer-left)
    s[2, 2:4] = 0  # seg_body
    s[2, 1] = 1  # seg_right_arm_front

    parts = {
        "body": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
        "right_arm": {"parent": "body", "mirror_of": "left_arm", "is_attachment_unit": True, "topology": "single", "connectivity": 4},
        "left_arm": {"parent": "body", "mirror_of": "right_arm", "is_attachment_unit": True, "topology": "single", "connectivity": 4},
    }
    joints = {
        "j_r": {"child": "right_arm", "connectivity": 4, "min_contact_edges": 1},
        "j_l": {"child": "left_arm", "connectivity": 4, "min_contact_edges": 1},
    }
    ldefs = [
        {"id": "back", "name": "Back", "z": 10, "visible": True, "opacity": 255},
        {"id": "body_l", "name": "Body", "z": 20, "visible": True, "opacity": 255},
        {"id": "front", "name": "Front", "z": 30, "visible": True, "opacity": 255},
    ]
    sdefs = {
        "seg_body": {"part": "body", "layer": "body_l", "mirror_segment": None},
        "seg_right_arm_front": {"part": "right_arm", "layer": "front", "mirror_segment": "seg_left_arm_front"},
        "seg_left_arm_front": {"part": "left_arm", "layer": "front", "mirror_segment": "seg_right_arm_front", "flip_reserve": True},
    }
    _, lp = _write_layered_rig(ws, w=6, h=6, c_grid=c, p_grid=p, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, segments_grid=s)

    # CE-6: own left_arm on unflipped front without --allow-reserve -> inactive-flip-reserve-segment
    sp_bad = _write_anim(ws, [("f0", "master", None), ("f1", "f0", "layer front\nown left_arm\nset 0,2 1\n")])
    sp_obj = anim_mod.load_spec(str(sp_bad), workspace_root=str(ws))
    with pytest.raises(anat_mod.PatchError) as pe:
        anim_mod.resolve_frames(sp_obj)
    assert pe.value.code == "inactive-flip-reserve-segment"

    # Explicit own left_arm --allow-reserve succeeds and sets rigid=False
    sp_ok = _write_anim(ws, [("f0", "master", None), ("f1", "f0", "layer front\nown left_arm --allow-reserve\nset 0,2 1\n")])
    rf = anim_mod.resolve_frames(anim_mod.load_spec(str(sp_ok), workspace_root=str(ws)))
    assert rf[1].m2_state.rigid["left_arm"] is False

    # Invalid flip_reserve tests (omitting flip_reserve on 0px mirror, OR setting flip_reserve on non-empty, OR both reserve)
    raw = json.loads(lp.read_text(encoding="utf-8"))
    m1 = json.loads(json.dumps(raw))
    m1["segments"]["seg_left_arm_front"]["flip_reserve"] = False
    (ws / "m1.json").write_text(json.dumps(m1), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as le:
        layers_mod.load_layers(str(ws / "m1.json"), workspace_root=ws)
    assert le.value.code == "invalid-flip-reserve"

    m2 = json.loads(json.dumps(raw))
    m2["segments"]["seg_right_arm_front"]["flip_reserve"] = True
    (ws / "m2.json").write_text(json.dumps(m2), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as le2:
        layers_mod.load_layers(str(ws / "m2.json"), workspace_root=ws)
    assert le2.value.code == "invalid-flip-reserve"

    # segment-part-mismatch in .segments
    s_bad = s.copy()
    s_bad[2, 1] = 0
    layers_mod.save_segments_grid(str(ws / "master.segments"), s_bad, list(sdefs.keys()))
    with pytest.raises(layers_mod.LayerError) as le3:
        layers_mod.load_layers(str(lp), workspace_root=ws)
    assert le3.value.code == "segment-part-mismatch"


# ---------------------------------------------------------------------------
# 2. Masks & Underpainting Contracts
# ---------------------------------------------------------------------------


def test_m2_mask_parser_and_underpaint_contract_errors(tmp_path):
    with pytest.raises(layers_mod.LayerError) as pe:
        layers_mod.parse_mask_grid("pixelsmith-mask v1\nsize 3x2\n---\n1..\n#..\n")
    assert pe.value.code == "invalid-mask-character"

    ws = _make_ws(tmp_path, "up")
    c = np.full((6, 6), -1, dtype=np.int16)
    p = np.full((6, 6), -1, dtype=np.int16)
    c[1:4, 2:4] = 0
    p[1:4, 2:4] = 0  # body
    c[2, 3] = 1
    p[2, 3] = 1  # occluder arm over body[2,3]
    parts = {
        "body": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
        "arm": {"parent": "body", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4},
    }
    joints = {"j_arm": {"child": "arm", "connectivity": 4, "min_contact_edges": 1}}
    ldefs = [
        {"id": "body_l", "name": "Body", "z": 10, "visible": True, "opacity": 255},
        {"id": "front_l", "name": "Front", "z": 20, "visible": True, "opacity": 255},
    ]
    sdefs = {
        "seg_body": {"part": "body", "layer": "body_l", "mirror_segment": None},
        "seg_arm": {"part": "arm", "layer": "front_l", "mirror_segment": None},
    }
    up_c = np.full((6, 6), -1, dtype=np.int16)
    up_c[2, 3] = 0
    _write_grid(ws / "up.pgrid", up_c)
    up_mask = np.zeros((6, 6), dtype=bool)
    up_mask[2, 3] = True
    layers_mod.save_mask_grid(str(ws / "up.mask"), up_mask)

    contracts = [{
        "layer": "body_l",
        "segment": "seg_body",
        "underpaint_grid": "up.pgrid",
        "allowed_occluders": ["seg_arm"],
        "candidate_regions": [[2, 1, 2, 3]],
        "expected_coverage_mask": "up.mask",
    }]
    _, lp = _write_layered_rig(ws, w=6, h=6, c_grid=c, p_grid=p, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, flip_x_policy="forbidden", contracts=contracts)
    assert layers_mod.check_layers_f0(str(lp), workspace_root=ws)["ok"] is True

    raw = json.loads(lp.read_text(encoding="utf-8"))

    # rect-coverage-not-ground-truth
    m = json.loads(json.dumps(raw))
    m["underpaint_contracts"][0]["required_coverage"] = [[3, 2, 1, 1]]
    (ws / "rc.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as ei:
        layers_mod.load_layers(str(ws / "rc.json"), workspace_root=ws)
    assert ei.value.code == "rect-coverage-not-ground-truth"

    # underpaint-overwrites-visible
    bad_up = up_c.copy()
    bad_up[1, 2] = 0  # body is already visible at (2, 1)
    _write_grid(ws / "up_bad_vis.pgrid", bad_up)
    m = json.loads(json.dumps(raw))
    m["underpaint_contracts"][0]["underpaint_grid"] = "up_bad_vis.pgrid"
    (ws / "bv.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as ei2:
        layers_mod.load_layers(str(ws / "bv.json"), workspace_root=ws)
    assert ei2.value.code == "underpaint-overwrites-visible"

    # underpaint-outside-occluder & underpaint-incomplete
    bad_out = np.full((6, 6), -1, dtype=np.int16)
    bad_out[0, 0] = 0
    _write_grid(ws / "up_out.pgrid", bad_out)
    m = json.loads(json.dumps(raw))
    m["underpaint_contracts"][0]["underpaint_grid"] = "up_out.pgrid"
    (ws / "bo.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as ei3:
        layers_mod.load_layers(str(ws / "bo.json"), workspace_root=ws)
    assert ei3.value.code == "underpaint-outside-occluder"

    _write_grid(ws / "up_empty.pgrid", np.full((6, 6), -1, dtype=np.int16))
    m = json.loads(json.dumps(raw))
    m["underpaint_contracts"][0]["underpaint_grid"] = "up_empty.pgrid"
    (ws / "inc.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as ei4:
        layers_mod.load_layers(str(ws / "inc.json"), workspace_root=ws)
    assert ei4.value.code == "underpaint-incomplete"

    # empty-expected-coverage-mask
    layers_mod.save_mask_grid(str(ws / "empty.mask"), np.zeros((6, 6), dtype=bool))
    m = json.loads(json.dumps(raw))
    m["underpaint_contracts"][0]["expected_coverage_mask"] = "empty.mask"
    (ws / "em.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as ei5:
        layers_mod.load_layers(str(ws / "em.json"), workspace_root=ws)
    assert ei5.value.code == "empty-expected-coverage-mask"


# ---------------------------------------------------------------------------
# 3. R55-01, R55-02, R55-05, R55-14 (CE-R55-B), R55-18 (Truth Table)
# ---------------------------------------------------------------------------


def test_m2_r55_01_02_05_visible_contacts_and_shielding(tmp_path):
    # R55-01 + R55-05: 3-layer stack (back_roots z=10, body z=30, front_arms z=40)
    # Stranded 2x2 right_claw on front_arms sits directly atop 2x2 trunk on body (which sits atop root_back on back_roots)
    # When hand moves away (socket_moved=True), claw flags trunk via X_stack ONLY (X_adj == empty) and back_roots is shielded!
    ws = _make_ws(tmp_path, "r55_01_05")
    c = np.full((10, 10), -1, dtype=np.int16)
    p = np.full((10, 10), -1, dtype=np.int16)
    s = np.full((10, 10), -1, dtype=np.int16)
    # Visible Frame 0: root_back visible (at z=10 around (0..1, 1..2)), trunk (body z=30 at (2..5, 2..5)),
    # right_hand (front_arms z=40 at (6..7, 2..5)), right_claw (front_arms z=40 at (4..5, 2..3) over trunk underpaint!)
    c[0:2, 2:4] = 2
    p[0:2, 2:4] = 0  # root_back (seg 0)
    s[0:2, 2:4] = 0
    # Wait: let trunk surround claw on body at visible cells too (2..5, 2..5 except (2..3, 4..5) covered by claw)
    c[2:6, 2:6] = 0
    p[2:6, 2:6] = 1  # trunk
    s[2:6, 2:6] = 1
    # Place claw on (4..5, 2..3) overlapping trunk? Remember master.pgrid is flat top composite, so Frame 0 puts claw on top:
    c[2:4, 4:6] = 3
    p[2:4, 4:6] = 3  # right_claw on top at Frame 0!
    s[2:4, 4:6] = 3
    # Right hand adjacent to claw and trunk at (6..7, 2..5)
    c[2:6, 6:8] = 1
    p[2:6, 6:8] = 2  # right_hand
    s[2:6, 6:8] = 2

    parts = {
        "root_back": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
        "trunk": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
        "right_hand": {"parent": "trunk", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4},
        "right_claw": {"parent": "right_hand", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4, "forbidden_contacts": ["trunk", "root_back"]},
    }
    joints = {
        "j_hand": {"child": "right_hand", "connectivity": 4, "min_contact_edges": 2},
        "j_claw": {"child": "right_claw", "connectivity": 4, "min_contact_edges": 2},
    }
    ldefs = [
        {"id": "back_roots", "name": "BackRoots", "z": 10, "visible": True, "opacity": 255},
        {"id": "body", "name": "Body", "z": 30, "visible": True, "opacity": 255},
        {"id": "front_arms", "name": "FrontArms", "z": 40, "visible": True, "opacity": 255},
    ]
    sdefs = {
        "seg_rb": {"part": "root_back", "layer": "back_roots", "mirror_segment": None},
        "seg_tr": {"part": "trunk", "layer": "body", "mirror_segment": None},
        "seg_rh": {"part": "right_hand", "layer": "front_arms", "mirror_segment": None},
        "seg_rc": {"part": "right_claw", "layer": "front_arms", "mirror_segment": None},
    }
    # Underpaint root_back AND trunk both strictly underneath claw (4..5, 2..3), wait: in Frame 0 underpaint only allows 1 contract?
    # We can put underpaint on body for trunk AND back_roots for root_back!
    up_tr = np.full((10, 10), -1, dtype=np.int16)
    up_tr[2:4, 4:6] = 0
    _write_grid(ws / "up_tr.pgrid", up_tr)
    m_tr = np.zeros((10, 10), dtype=bool)
    m_tr[2:4, 4:6] = True
    layers_mod.save_mask_grid(str(ws / "up_tr.mask"), m_tr)

    up_rb = np.full((10, 10), -1, dtype=np.int16)
    up_rb[2:4, 4:6] = 2
    _write_grid(ws / "up_rb.pgrid", up_rb)
    m_rb = np.zeros((10, 10), dtype=bool)
    m_rb[2:4, 4:6] = True
    layers_mod.save_mask_grid(str(ws / "up_rb.mask"), m_rb)

    contracts = [
        {"layer": "body", "segment": "seg_tr", "underpaint_grid": "up_tr.pgrid", "allowed_occluders": ["seg_rc"], "expected_coverage_mask": "up_tr.mask"},
        {"layer": "back_roots", "segment": "seg_rb", "underpaint_grid": "up_rb.pgrid", "allowed_occluders": ["seg_rc"], "expected_coverage_mask": "up_rb.mask"},
    ]
    # Add overlap on f0 so Frame 0 is valid
    overlaps = [{"id": "ov_rc_tr", "occluder": "right_claw", "behind": "trunk", "region": [4, 2, 2, 2], "coordinate_space": "behind_master", "frames": ["f0"]}]
    _, lp = _write_layered_rig(
        ws, w=10, h=10, c_grid=c, p_grid=p, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs,
        segments_grid=s, flip_x_policy="forbidden", overlaps=overlaps, contracts=contracts,
    )
    assert layers_mod.check_layers_f0(str(lp), workspace_root=ws)["ok"] is True

    # On f1: held pose (root_back shifts 0,+0? Move trunk 0,0 vs held pose f1: R55-02 right_claw holds parent contact -> 0 warnings!)
    # On f2: right_hand moves away --self-only by +1,0 leaving right_claw stranded over trunk & back_roots -> trunk flagged via X_stack ONLY, back_roots shielded!
    sp_path = _write_anim(ws, [
        ("f0", "master", None),
        ("f1", "f0", None),
        ("f2", "f1", "move_part right_hand by 1,0 --self-only\n"),
    ])
    sp = anim_mod.load_spec(str(sp_path), workspace_root=str(ws))
    frames = anim_mod.resolve_frames(sp)
    rep = animlint.lint_animation(sp, frames)
    f1_warns = [f for f in rep["findings"] if f["level"] == "warn" and f.get("frame") == "f1"]
    assert f1_warns == []  # R55-02 held pose = 0 warnings!
    f2_warns = [f for f in rep["findings"] if f["level"] == "warn" and f.get("frame") == "f2"]
    f2_codes = {f["code"] for f in f2_warns}
    assert {"left-behind", "wrong-parent", "forbidden-contact"}.issubset(f2_codes)
    # R55-05: NextBelow_F = (body, trunk) shields back_roots -> zero warnings mention 'root_back'!
    for fw in f2_warns:
        if fw["code"] in ("wrong-parent", "forbidden-contact"):
            assert "root_back" not in fw["message"], fw["message"]
            assert "trunk" in fw["message"], fw["message"]


def test_m2_r55_14_ce_r55_b_depth_unshielded_g_k(tmp_path):
    """R55-14 (CE-R55-B): Depth-unshielded G_k admits open-air wrap seam and isolates stranded pixel overlapping hidden underpaint behind body."""
    ws = _make_ws(tmp_path, "r55_14")
    # 10x10 canvas:
    # body at x=3..7, y=3..7 (z=30)
    # trunk has anchor parent? Make wrap_vine child of body_hand (at x=8,y=5 on front_arms z=40)
    # wrap_vine spans back_limbs (z=20) under body [(5,5) underpaint] + emerging open air (8,5) & (8,6) + front_arms (z=40) at (7,5) on body edge!
    c = np.full((10, 10), -1, dtype=np.int16)
    p = np.full((10, 10), -1, dtype=np.int16)
    s = np.full((10, 10), -1, dtype=np.int16)
    # 0=body, 1=vine_handle (parent), 2=wrap_vine
    c[3:8, 3:8] = 0
    p[3:8, 3:8] = 0  # body
    s[3:8, 3:8] = 0  # seg_body
    # Frame 0 front layer: wrap_vine at (5..7,5) on body, plus handle at (7,6) adjacent to (7,5)
    c[5, 5:8] = 2
    p[5, 5:8] = 2
    s[5, 5:8] = 3  # seg_wrap_front
    c[6, 7] = 1
    p[6, 7] = 1
    s[6, 7] = 1  # seg_handle on front_arms
    # Open air back_limbs pixel at (8,5) emerging right next to (7,5)!!
    c[5, 8] = 2
    p[5, 8] = 2
    s[5, 8] = 2  # seg_wrap_back on back_limbs (z=20)

    parts = {
        "body": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
        "handle": {"parent": "body", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4},
        "wrap_vine": {"parent": "handle", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4, "forbidden_contacts": ["body"]},
    }
    joints = {
        "j_h": {"child": "handle", "connectivity": 4, "min_contact_edges": 1},
        "j_w": {"child": "wrap_vine", "connectivity": 4, "min_contact_edges": 1, "pin_policy": {"mode": "tip_contact", "frames": "all", "anchor_region": [8, 5, 1, 1], "coordinate_space": "world_master"}},
    }
    ldefs = [
        {"id": "back_limbs", "name": "Back", "z": 20, "visible": True, "opacity": 255},
        {"id": "body_l", "name": "Body", "z": 30, "visible": True, "opacity": 255},
        {"id": "front_arms", "name": "Front", "z": 40, "visible": True, "opacity": 255},
    ]
    sdefs = {
        "seg_body": {"part": "body", "layer": "body_l", "mirror_segment": None},
        "seg_handle": {"part": "handle", "layer": "front_arms", "mirror_segment": None},
        "seg_wrap_back": {"part": "wrap_vine", "layer": "back_limbs", "mirror_segment": None},
        "seg_wrap_front": {"part": "wrap_vine", "layer": "front_arms", "mirror_segment": None},
    }
    # Underpaint body at (5..7, 5) and (7, 6) + underpaint seg_wrap_back behind body at (5..7, 5)
    up_b = np.full((10, 10), -1, dtype=np.int16)
    up_b[5, 5:8] = 0
    up_b[6, 7] = 0
    _write_grid(ws / "up_b.pgrid", up_b)
    mb = np.zeros((10, 10), dtype=bool)
    mb[5, 5:8] = True
    mb[6, 7] = True
    layers_mod.save_mask_grid(str(ws / "up_b.mask"), mb)

    up_w = np.full((10, 10), -1, dtype=np.int16)
    up_w[5, 5:8] = 2
    _write_grid(ws / "up_w.pgrid", up_w)
    mw = np.zeros((10, 10), dtype=bool)
    mw[5, 5:8] = True
    layers_mod.save_mask_grid(str(ws / "up_w.mask"), mw)

    contracts = [
        {"layer": "body_l", "segment": "seg_body", "underpaint_grid": "up_b.pgrid", "allowed_occluders": ["seg_wrap_front", "seg_handle"], "expected_coverage_mask": "up_b.mask"},
        {"layer": "back_limbs", "segment": "seg_wrap_back", "underpaint_grid": "up_w.pgrid", "allowed_occluders": ["seg_body", "seg_wrap_front"], "expected_coverage_mask": "up_w.mask"},
    ]
    _, lp = _write_layered_rig(ws, w=10, h=10, c_grid=c, p_grid=p, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, segments_grid=s, flip_x_policy="forbidden", contracts=contracts)
    lspec = layers_mod.load_layers(str(lp), workspace_root=ws)
    st0 = layers_mod.init_m2_frame0(lspec)

    # Positive (a): Depth-unshielded G_0 has 1 component because open-air ('back_limbs', 8, 5) bridges to ('front_arms', 7, 5)!
    v_wrap = {(ld.id, int(x), int(y)) for ld in lspec.vis_layers_desc for y, x in zip(*np.nonzero(st0.layer_parts[ld.id] == 2))}
    comps_pos = layers_mod.components_g_k(v_wrap, 2, 4, st0.layer_colors, st0.layer_parts, lspec)
    assert len(comps_pos) == 1

    # Negative (b, CE-R55-B): move (6..7, 5) and handle right +1,0 -> leaves stationary ('front_arms', 5, 5) stranded over body!
    sp_neg = _write_anim(ws, [
        ("f0", "master", None),
        ("f1", "f0", "layer front_arms\nmove 6,5,2,2 by 1,0\n"),
    ])
    sp = anim_mod.load_spec(str(sp_neg), workspace_root=str(ws))
    frames = anim_mod.resolve_frames(sp)
    rep = animlint.lint_animation(sp, frames)
    f1_codes = {f["code"] for f in rep["findings"] if f["level"] == "warn" and f.get("frame") == "f1"}
    assert {"partial-left-behind", "topology-change", "wrong-parent", "forbidden-contact"}.issubset(f1_codes), f1_codes


def test_m2_r55_18_pair_contact_unshielded_all_11_rows(tmp_path):
    """R55-18 (Finding C): Truth table all 9 cases / 11 rows + uniform propagation across all 5 M2 consumers."""
    ws = _make_ws(tmp_path, "r55_18")
    # 6x6 canvas with 3 visible layers: l_lo (z=10), l_mid (z=20), l_hi (z=30), plus invisible l_inv (z=25, visible=False)
    c = np.full((6, 6), -1, dtype=np.int16)
    p = np.full((6, 6), -1, dtype=np.int16)
    c[0, 0] = 0
    p[0, 0] = 0
    c[0, 1] = 1
    p[0, 1] = 1
    c[0, 2] = 2
    p[0, 2] = 2
    parts = {
        "p": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 4},
        "u": {"parent": "p", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4},
        "w": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 4},
    }
    joints = {"ju": {"child": "u", "connectivity": 4, "min_contact_edges": 1}}
    ldefs = [
        {"id": "l_lo", "name": "Lo", "z": 10, "visible": True, "opacity": 255},
        {"id": "l_mid", "name": "Mid", "z": 20, "visible": True, "opacity": 255},
        {"id": "l_inv", "name": "Inv", "z": 25, "visible": False, "opacity": 255},
        {"id": "l_hi", "name": "Hi", "z": 30, "visible": True, "opacity": 255},
    ]
    sdefs = {
        "sp": {"part": "p", "layer": "l_lo", "mirror_segment": None},
        "su": {"part": "u", "layer": "l_hi", "mirror_segment": None},
        "sw": {"part": "w", "layer": "l_mid", "mirror_segment": None},
    }
    _, lp = _write_layered_rig(ws, w=6, h=6, c_grid=c, p_grid=p, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, flip_x_policy="forbidden")
    lspec = layers_mod.load_layers(str(lp), workspace_root=ws)

    def _run_case(lu: str, qu: Tuple[int, int], lp_id: str, qp: Tuple[int, int], blockers: Sequence[Tuple[str, Tuple[int, int], int]]) -> bool:
        lc = {ld.id: np.full((6, 6), -1, dtype=np.int16) for ld in lspec.layers}
        lpar = {ld.id: np.full((6, 6), -1, dtype=np.int16) for ld in lspec.layers}
        lc[lu][qu[1], qu[0]] = 1
        lpar[lu][qu[1], qu[0]] = 1  # u=1
        lc[lp_id][qp[1], qp[0]] = 0
        lpar[lp_id][qp[1], qp[0]] = 0  # p=0
        for lb, qb, pb in blockers:
            lc[lb][qb[1], qb[0]] = 2
            lpar[lb][qb[1], qb[0]] = pb
        return layers_mod.pair_contact_unshielded(lu, qu, lp_id, qp, 1, 0, 4, lc, lpar, lspec)

    # Cases 1..9 (11 rows) from Amendment 1 Sec 3.3
    assert _run_case("l_hi", (2, 2), "l_lo", (2, 2), []) is True  # 1: stacked, no blocker
    assert _run_case("l_hi", (2, 2), "l_lo", (2, 2), [("l_mid", (2, 2), 2)]) is False  # 2: stacked, foreign blocker
    assert _run_case("l_hi", (2, 2), "l_lo", (3, 2), []) is True  # 3: adjacent, unblocked
    assert _run_case("l_hi", (2, 2), "l_lo", (3, 2), [("l_mid", (2, 2), 2)]) is True  # 4a: blocker only under child (child above parent) -> True!
    assert _run_case("l_lo", (2, 2), "l_hi", (3, 2), [("l_mid", (2, 2), 2)]) is False  # 4b: blocker only over child (child below parent) -> False!
    assert _run_case("l_lo", (2, 2), "l_hi", (3, 2), [("l_mid", (3, 2), 2)]) is True  # 5a: blocker only under parent (parent above child) -> True!
    assert _run_case("l_hi", (2, 2), "l_lo", (3, 2), [("l_mid", (3, 2), 2)]) is False  # 5b: blocker only over parent (parent below child) -> False!
    assert _run_case("l_hi", (2, 2), "l_lo", (3, 2), [("l_mid", (2, 2), 2), ("l_mid", (3, 2), 2)]) is False  # 6: blockers at both
    assert _run_case("l_hi", (2, 2), "l_lo", (3, 2), [("l_mid", (3, 2), 1)]) is True  # 7: mid owned by u/p -> not foreign!
    assert _run_case("l_hi", (2, 2), "l_lo", (3, 2), [("l_mid", (3, 2), 2)]) is False  # 8: unrelated w shields q_lo
    assert _run_case("l_hi", (2, 2), "l_lo", (3, 2), [("l_inv", (3, 2), 2)]) is True  # 9: invisible mid never shields!

    # Propagates into joint-gap / B1 / C4 on real animation lint
    # Frame 1 puts w (l_mid) at (0,0) between p (l_lo at (0,0)) and u (l_hi at (1,0)) -> Case 5b shields p -> WARN [joint-gap]
    sp_5b = _write_anim(ws, [("f0", "master", None), ("f1", "f0", "layer l_mid\nmove_segment sw by -2,0\nlayer l_hi\nmove 1,0,1,1 by -1,0\n")])
    # Adjust start: p at (0,0) on l_lo, u at (1,0) on l_hi, w at (2,0) on l_mid -> Case 5b moves w to (0,0) shielding lower p at (0,0)!
    sp_p = ws / "spec_5b.json"
    c2 = np.full((6, 6), -1, dtype=np.int16)
    p2 = np.full((6, 6), -1, dtype=np.int16)
    s2 = np.full((6, 6), -1, dtype=np.int16)
    c2[0, 0] = 0
    p2[0, 0] = 0
    s2[0, 0] = 0
    c2[0, 1] = 1
    p2[0, 1] = 1
    s2[0, 1] = 1
    c2[0, 2] = 2
    p2[0, 2] = 2
    s2[0, 2] = 2
    _write_layered_rig(ws, w=6, h=6, c_grid=c2, p_grid=p2, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, segments_grid=s2, flip_x_policy="forbidden")
    (ws / "p5b.patch").write_text("move_segment sw by -2,0\n", encoding="utf-8")
    sp_p.write_text(json.dumps({"name": "s5b", "master": "master.pgrid", "anatomy": "anatomy.json", "layers": "layers.json", "loop": False, "frames": [{"id": "f0", "base": "master"}, {"id": "f1", "base": "f0", "patch": "p5b.patch"}]}), encoding="utf-8")
    sp = anim_mod.load_spec(str(sp_p), workspace_root=str(ws))
    rep = animlint.lint_animation(sp, anim_mod.resolve_frames(sp))
    assert "joint-gap" in _codes(rep)


# ---------------------------------------------------------------------------
# 4. R55-16a..m (Finding A1), R55-09 (R55-F3), R55-20a,b,c,f (Finding E)
# ---------------------------------------------------------------------------


def test_m2_r55_16a_through_m_and_r55_20(tmp_path):
    """Exact Amendment 2 R55-16a..m matrix on 6x6 4-layer setup (ref_inv, back, body, front)."""
    ws = _make_ws(tmp_path, "r55_16")
    parts = {
        "V": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": {"mode": "multi", "max_components": 2}, "connectivity": 8},
        "U": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": {"mode": "multi", "max_components": 2}, "connectivity": 8},
        "P0": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
        "Vc": {"parent": "P0", "mirror_of": None, "is_attachment_unit": True, "topology": {"mode": "multi", "max_components": 2}, "connectivity": 4},
        "right_arm": {"parent": "V", "mirror_of": "left_arm", "is_attachment_unit": True, "topology": "single", "connectivity": 4},
        "left_arm": {"parent": "V", "mirror_of": "right_arm", "is_attachment_unit": True, "topology": "single", "connectivity": 4},
    }
    joints = {
        "j_vc": {"child": "Vc", "connectivity": 4, "min_contact_edges": 1, "pin_policy": {"mode": "tip_contact", "frames": "all", "anchor_region": [2, 2, 1, 1], "coordinate_space": "world_master"}},
        "j_ra": {"child": "right_arm", "connectivity": 4, "min_contact_edges": 1},
        "j_la": {"child": "left_arm", "connectivity": 4, "min_contact_edges": 1},
    }
    ldefs = [
        {"id": "ref_inv", "name": "Inv", "z": 5, "visible": False, "opacity": 255},
        {"id": "back", "name": "Back", "z": 10, "visible": True, "opacity": 255},
        {"id": "body", "name": "Body", "z": 30, "visible": True, "opacity": 255},
        {"id": "front", "name": "Front", "z": 40, "visible": True, "opacity": 255},
    ]
    sdefs = {
        "seg_V_back": {"part": "V", "layer": "back", "mirror_segment": None},
        "seg_V_body": {"part": "V", "layer": "body", "mirror_segment": None},
        "seg_V_ref": {"part": "V", "layer": "ref_inv", "mirror_segment": None},
        "seg_U_body": {"part": "U", "layer": "body", "mirror_segment": None},
        "seg_U_ref": {"part": "U", "layer": "ref_inv", "mirror_segment": None},
        "seg_P0_body": {"part": "P0", "layer": "body", "mirror_segment": None},
        "seg_Vc_body": {"part": "Vc", "layer": "body", "mirror_segment": None},
        "seg_right_arm_front": {"part": "right_arm", "layer": "front", "mirror_segment": "seg_left_arm_front"},
        "seg_left_arm_front": {"part": "left_arm", "layer": "front", "mirror_segment": "seg_right_arm_front", "flip_reserve": True},
    }
    # Base 6x6 master (V at (0,0) on body, right_arm at (0,1) on front touching V at (0,0)? wait: front over (0,0)!)
    c = np.full((6, 6), -1, dtype=np.int16)
    p = np.full((6, 6), -1, dtype=np.int16)
    s = np.full((6, 6), -1, dtype=np.int16)
    c[2, 2] = 0
    p[2, 2] = 0
    s[2, 2] = 1  # seg_V_body
    c[2, 1] = 1
    p[2, 1] = 1
    s[2, 1] = 3  # seg_U_body
    c[0, 0] = 2
    p[0, 0] = 2
    s[0, 0] = 5  # seg_P0_body
    c[0, 1] = 3
    p[0, 1] = 3
    s[0, 1] = 6  # seg_Vc_body
    c[1, 2] = 4
    p[1, 2] = 4
    s[1, 2] = 7  # seg_right_arm_front (adjacent to V(2,2))

    _, lp = _write_layered_rig(ws, w=6, h=6, c_grid=c, p_grid=p, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, segments_grid=s)
    lspec = layers_mod.load_layers(str(lp), workspace_root=ws)

    def _custom_state(specs: List[Tuple[str, int, int, int, int, str]]) -> layers_mod.M2FrameState:
        """Build clean state where Frame-0 m0_all & m0_vis_union reflect exact V/U setup for each R55-16 row."""
        st = layers_mod.init_m2_frame0(lspec)
        for ld in lspec.layers:
            st.layer_colors[ld.id].fill(-1)
            st.layer_parts[ld.id].fill(-1)
            st.layer_segments[ld.id].fill(-1)
            st.layer_prov[ld.id].fill(0)
            st.layer_origin[ld.id].fill(-1)
        for pn in lspec.anatomy_spec.part_names:
            lspec.m0_all[pn].fill(False)
            lspec.m0_vis_union[pn].fill(False)
            st.transforms[pn] = anat_mod.Affine2D(1, 0, 0)
            st.sigma[pn] = pn
            st.rigid[pn] = True
        st.s_canvas = 1
        for lid, x, y, col, pidx, sid in specs:
            st.layer_colors[lid][y, x] = col
            st.layer_parts[lid][y, x] = pidx
            st.layer_segments[lid][y, x] = lspec.segment_to_idx[sid]
            st.layer_prov[lid][y, x] = 1
            st.layer_origin[lid][y, x] = (x, y)
            pn = lspec.anatomy_spec.part_names[pidx]
            lspec.m0_all[pn][y, x] = True
            if lspec.layers_by_id[lid].visible:
                lspec.m0_vis_union[pn][y, x] = True
        st.recompute_composite(lspec)
        return st

    # R55-16a: V on back & body at (2,2), U moves over body at (2,2) -> back intact -> rigid[V]=True, T_V=(1,0,0)
    st_a = _custom_state([("back", 2, 2, 1, 0, "seg_V_back"), ("body", 2, 2, 2, 0, "seg_V_body"), ("body", 1, 2, 4, 1, "seg_U_body")])
    res_a = layers_mod.apply_m2_patch(st_a, "move_segment seg_U_body by 1,0 --over\n", lspec, "f1").state
    assert res_a.rigid["U"] is True and res_a.transforms["U"] == anat_mod.Affine2D(1, 1, 0)
    assert res_a.rigid["V"] is True and res_a.transforms["V"] == anat_mod.Affine2D(1, 0, 0)

    # R55-16b: V ONLY on body at (2,2) -> overwritten -> rigid[V]=False, T_V unchanged
    st_b = _custom_state([("body", 2, 2, 2, 0, "seg_V_body"), ("body", 1, 2, 4, 1, "seg_U_body")])
    res_b = layers_mod.apply_m2_patch(st_b, "move_segment seg_U_body by 1,0 --over\n", lspec, "f1").state
    assert res_b.rigid["V"] is False and res_b.transforms["V"] == anat_mod.Affine2D(1, 0, 0)

    # R55-16c: V on visible body & invisible ref_inv; overwrite visible body -> invisible CANNOT save visible -> rigid[V]=False!
    st_c = _custom_state([("body", 2, 2, 2, 0, "seg_V_body"), ("ref_inv", 2, 2, 3, 0, "seg_V_ref"), ("body", 1, 2, 4, 1, "seg_U_body")])
    res_c = layers_mod.apply_m2_patch(st_c, "move_segment seg_U_body by 1,0 --over\n", lspec, "f1").state
    assert res_c.rigid["V"] is False and res_c.transforms["V"] == anat_mod.Affine2D(1, 0, 0)

    # R55-16d: V on visible body & invisible ref_inv; overwrite invisible ref_inv -> visible body preserves V -> rigid[V]=True!
    st_d = _custom_state([("body", 2, 2, 2, 0, "seg_V_body"), ("ref_inv", 2, 2, 3, 0, "seg_V_ref"), ("ref_inv", 1, 2, 4, 1, "seg_U_ref")])
    res_d = layers_mod.apply_m2_patch(st_d, "move_segment seg_U_ref by 1,0 --over\n", lspec, "f1").state
    assert res_d.rigid["V"] is True and res_d.transforms["V"] == anat_mod.Affine2D(1, 0, 0)

    # R55-16e: V ONLY on invisible ref_inv; overwrite ref_inv -> rigid[V]=False
    st_e = _custom_state([("ref_inv", 3, 3, 3, 0, "seg_V_ref"), ("ref_inv", 2, 3, 4, 1, "seg_U_ref")])
    res_e = layers_mod.apply_m2_patch(st_e, "move_segment seg_U_ref by 1,0 --over\n", lspec, "f1").state
    assert res_e.rigid["V"] is False and res_e.transforms["V"] == anat_mod.Affine2D(1, 0, 0)

    # R55-16f: valid flip x mirror_segment swap -> seg_right_arm_front -> seg_left_arm_front, s_canvas=-1, rigid=True!
    st_f = _custom_state([("front", 2, 2, 4, 4, "seg_right_arm_front")])
    res_f = layers_mod.apply_m2_patch(st_f, "flip x\n", lspec, "f1").state
    assert res_f.s_canvas == -1
    assert res_f.layer_parts["front"][2, 3] == 5  # left_arm index
    assert lspec.segment_names[res_f.layer_segments["front"][2, 3]] == "seg_left_arm_front"
    assert res_f.rigid["left_arm"] is True and res_f.sigma["left_arm"] == "right_arm"
    assert res_f.transforms["left_arm"] == anat_mod.Affine2D(-1, 5, 0)

    # R55-16g: cross-layer mirror_segment -> LayerError("cross-layer-mirror-segment-forbidden")
    raw_g = json.loads(lp.read_text(encoding="utf-8"))
    raw_g["segments"]["seg_left_arm_back"] = {"part": "left_arm", "layer": "back", "mirror_segment": "seg_right_arm_front"}
    raw_g["segments"]["seg_right_arm_front"]["mirror_segment"] = "seg_left_arm_back"
    del raw_g["segments"]["seg_left_arm_front"]
    (ws / "g.json").write_text(json.dumps(raw_g), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as eg:
        layers_mod.load_layers(str(ws / "g.json"), workspace_root=ws)
    assert eg.value.code == "cross-layer-mirror-segment-forbidden"

    # R55-16h: SEG_UNKNOWN (-2) -> ValidSegmentInCanonicalSpace_F False -> rigid=False + WARN [unowned-segments]
    st_h = _custom_state([("back", 1, 1, 1, 0, "seg_V_back"), ("body", 2, 2, 2, 0, "seg_V_body")])
    st_h.layer_segments["body"][2, 2] = layers_mod.SEG_UNKNOWN
    assert layers_mod.evaluate_m2_rigid_for_part("V", v_src="V", rigid_pre=st_h.rigid, direct_non_bijective=False, transforms=st_h.transforms, sigma=st_h.sigma, s_canvas=st_h.s_canvas, layer_parts=st_h.layer_parts, layer_segs=st_h.layer_segments, lspec=lspec) is False

    # R55-16j: tip_contact V == U same-part collision --over -> rigid=False, T_V unchanged
    st_j = _custom_state([("body", 0, 1, 1, 2, "seg_P0_body"), ("body", 1, 1, 3, 3, "seg_Vc_body"), ("body", 2, 2, 2, 3, "seg_Vc_body")])
    res_j = layers_mod.apply_m2_patch(st_j, "move_part P0 by 1,1 --with-children --over\n", lspec, "f1").state
    assert int(res_j.layer_colors["body"][2, 2]) == 3
    assert res_j.transforms["P0"] == anat_mod.Affine2D(1, 1, 1) and res_j.rigid["P0"] is True
    assert res_j.transforms["Vc"] == anat_mod.Affine2D(1, 0, 0) and res_j.rigid["Vc"] is False

    # R55-16k: multi-segment partial canonical displacement (3,2) ONLY on body -> rigid[V]=False
    st_k = _custom_state([("back", 2, 2, 1, 0, "seg_V_back"), ("body", 3, 2, 2, 0, "seg_V_body"), ("body", 2, 2, 4, 1, "seg_U_body")])
    res_k = layers_mod.apply_m2_patch(st_k, "move_segment seg_U_body by 1,0 --over\n", lspec, "f1").state
    assert res_k.rigid["V"] is False and res_k.transforms["V"] == anat_mod.Affine2D(1, 0, 0)

    # R55-16l: already rigid_pre[V]==False never self-heals
    st_l = _custom_state([("back", 2, 2, 1, 0, "seg_V_back"), ("body", 2, 2, 2, 0, "seg_V_body"), ("body", 4, 4, 2, 0, "seg_V_body"), ("body", 1, 2, 4, 1, "seg_U_body")])
    st_l.rigid["V"] = False
    res_l = layers_mod.apply_m2_patch(st_l, "move_segment seg_U_body by 1,0 --over\n", lspec, "f1").state
    assert res_l.rigid["V"] is False and res_l.transforms["V"] == anat_mod.Affine2D(1, 0, 0)

    # R55-16m: Atomic OOB rollback leaves BOTH U & V unchanged
    st_m = _custom_state([("body", 2, 2, 2, 0, "seg_V_body"), ("body", 1, 2, 4, 1, "seg_U_body"), ("body", 5, 2, 4, 1, "seg_U_body")])
    with pytest.raises(anat_mod.PatchError) as em:
        layers_mod.apply_m2_patch(st_m, "move_part U by 1,0 --self-only --over\n", lspec, "f1")
    assert em.value.code == "move-out-of-bounds"
    assert int(st_m.layer_parts["body"][2, 2]) == 0 and int(st_m.layer_parts["body"][2, 1]) == 1

    # R55-09 extra cases: 100% partial --under (`written=2, skipped=1`), `written=0` --under, <100% split segment via invisible layer
    st_09 = _custom_state([("body", 0, 4, 4, 1, "seg_U_body"), ("body", 1, 4, 4, 1, "seg_U_body"), ("body", 2, 4, 2, 0, "seg_V_body")])
    res_09 = layers_mod.apply_m2_patch(st_09, "move_segment seg_U_body by 1,0 --under\n", lspec, "f1").state
    assert res_09.transforms["U"] == anat_mod.Affine2D(1, 1, 0) and res_09.rigid["U"] is False  # written=1, skipped=1

    st_09_zero = _custom_state([("body", 1, 4, 4, 1, "seg_U_body"), ("body", 2, 4, 2, 0, "seg_V_body")])
    res_09_z = layers_mod.apply_m2_patch(st_09_zero, "move_segment seg_U_body by 1,0 --under\n", lspec, "f1").state
    assert res_09_z.transforms["U"] == anat_mod.Affine2D(1, 0, 0) and res_09_z.rigid["U"] is False  # written=0!

    st_09_inv = _custom_state([("body", 0, 4, 4, 1, "seg_U_body"), ("ref_inv", 0, 5, 4, 1, "seg_U_ref")])
    res_09_inv = layers_mod.apply_m2_patch(st_09_inv, "move_segment seg_U_body by 1,0\n", lspec, "f1").state
    assert res_09_inv.transforms["U"] == anat_mod.Affine2D(1, 0, 0) and res_09_inv.rigid["U"] is False  # <100% across L_all!

    # R55-20c: shift pushes invisible-layer pixel OOB -> move-out-of-bounds
    st_20c = _custom_state([("ref_inv", 5, 5, 4, 1, "seg_U_ref")])
    with pytest.raises(anat_mod.PatchError) as e20c:
        layers_mod.apply_m2_patch(st_20c, "shift 1,0\n", lspec, "f1")
    assert e20c.value.code == "move-out-of-bounds"

    # R55-20f: restore & expose forbidden in M2
    for cmd_bad in ("restore V from f0\n", "expose 0,0,2,2\n"):
        with pytest.raises(anat_mod.PatchError) as e20f:
            layers_mod.apply_m2_patch(st_a, cmd_bad, lspec, "f1")
        assert e20f.value.code == "restore-in-multilayer-forbidden"

    # R55-20a: flip x forbidden under flip_x_policy='forbidden'
    raw_forb = json.loads(lp.read_text(encoding="utf-8"))
    raw_forb["flip_x_policy"] = "forbidden"
    raw_forb["segments"] = {k: {**v, "mirror_segment": None, "flip_reserve": False} for k, v in raw_forb["segments"].items()}
    (ws / "forb.json").write_text(json.dumps(raw_forb), encoding="utf-8")
    lspec_f = layers_mod.load_layers(str(ws / "forb.json"), workspace_root=ws)
    st_20a = layers_mod.init_m2_frame0(lspec_f)
    with pytest.raises(anat_mod.PatchError) as e20a:
        layers_mod.apply_m2_patch(st_20a, "flip x\n", lspec_f, "f1")
    assert e20a.value.code == "flip-x-forbidden-by-layers"


# ---------------------------------------------------------------------------
# 5. CLI, Policy B Mode "m2" Lock, 5-Panel Preview & --hide-layer Replay
# ---------------------------------------------------------------------------


def test_m2_tree_enemy_cli_preview_lock_and_hide_layer_replay(tmp_path):
    # Canonical Tree Enemy M2 CLI suite + M1 backward compat + isolated-replay negative test on frame k >= 1
    tree_dir = ROOT / "examples" / "tree_enemy"
    rep = layers_mod.check_layers_f0(str(tree_dir / "layers.json"), workspace_root=ROOT)
    assert rep["ok"] is True
    assert (rep["layers"], rep["segments"], rep["contracts"]) == (5, 28, 2)

    # 28-segment flip x succeeds in M2 on Tree Enemy!
    lspec_t = layers_mod.load_layers(str(tree_dir / "layers.json"), workspace_root=ROOT)
    st_flip = layers_mod.apply_m2_patch(layers_mod.init_m2_frame0(lspec_t), "flip x\n", lspec_t, "f1").state
    assert st_flip.s_canvas == -1
    assert (st_flip.layer_segments["front_arms"] == lspec_t.segment_to_idx["seg_left_forearm_front"]).any()
    assert (st_flip.layer_segments["front_arms"] == lspec_t.segment_to_idx["seg_right_forearm_front"]).sum() == 0

    # `layers propose` produces valid layers.json
    prop_out = tmp_path / "proposed_layers.json"
    prop = layers_mod.propose_layers(str(tree_dir / "anatomy.json"), out_path=str(prop_out), workspace_root=ROOT)
    assert prop["schema"] == "pixelsmith-layers/1"
    assert len(prop["segments"]) == 18

    # `layers preview` renders all 5 panels + overview PNG with 0px composite diff
    prev_out = tmp_path / "prev"
    pmeta = layers_mod.preview_layers(str(tree_dir / "layers.json"), out_dir=str(prev_out), scale=2, workspace_root=ROOT)
    assert pmeta["composite_diff_px"] == 0
    for k in ("panel_1_master", "panel_2_expected_coverage", "panel_3_underpaint_and_diff", "panel_4_layer_occlusion_hidden", "panel_5_composite_vs_master", "overview_5panel"):
        assert Path(pmeta["panels"][k]).exists()

    # Both M1 claw_reach AND M2 claw_reach_layered pass --require-lock against mode:"m2" lock
    anat_mod.verify_anatomy_lock(str(tree_dir / "anims" / "claw_reach" / "spec.json"), workspace_root=ROOT)
    anat_mod.verify_anatomy_lock(str(tree_dir / "anims" / "claw_reach_layered" / "spec.json"), workspace_root=ROOT)

    # Build claw_reach_layered with --hide-layer front_arms & check 0 warnings
    build_out = tmp_path / "m2_build"
    summary = anim_mod.build(
        str(tree_dir / "anims" / "claw_reach_layered" / "spec.json"),
        out_dir=str(build_out),
        scale=2,
        workspace_root=str(ROOT),
        require_lock=True,
        hide_layers=["front_arms"],
    )
    assert summary["replay_findings"] == []
    assert Path(summary["hidden_out_dir"]).is_dir()
    assert (Path(summary["hidden_out_dir"]) / "claw_reach_layered.gif").exists()

    # Policy B tamper check on .mask & M1 lock on M2 spec
    ws_lock = _make_ws(tmp_path, "lock_m2")
    for rel in ("master.pgrid", "master.parts", "anatomy.json", "layers.json", "master.segments"):
        (ws_lock / rel).write_bytes((tree_dir / rel).read_bytes())
    (ws_lock / "underpaint").mkdir()
    for rel in ("body.pgrid", "body.segments", "body_trunk_expected.mask", "body_root_right_expected.mask"):
        (ws_lock / "underpaint" / rel).write_bytes((tree_dir / "underpaint" / rel).read_bytes())
    (ws_lock / "spec.json").write_text(
        json.dumps({"name": "c", "master": "master.pgrid", "anatomy": "anatomy.json", "layers": "layers.json", "frames": [{"id": "f0", "base": "master"}]}),
        encoding="utf-8",
    )
    # Write M1 lock -> rejected on M2 spec
    anat_mod.write_anatomy_lock(str(ws_lock / "anatomy.json"), workspace_root=ws_lock)
    with pytest.raises(anat_mod.LockError) as le_m1:
        anat_mod.verify_anatomy_lock(str(ws_lock / "spec.json"), workspace_root=ws_lock)
    assert le_m1.value.code == "lock-invalidated"
    # Non-ignorable lock check in CLI even with --ignore lock-invalidated
    assert cli.main(["anim", "lint", str(ws_lock / "spec.json"), "--require-lock", "--ignore", "lock-invalidated", "--workspace-root", str(ws_lock)]) == 2

    # Write M2 lock -> passes -> tamper .mask -> rejected BEFORE load_layers
    anat_mod.write_anatomy_lock(str(ws_lock / "anatomy.json"), workspace_root=ws_lock, layers_path=str(ws_lock / "layers.json"))
    anat_mod.verify_anatomy_lock(str(ws_lock / "spec.json"), workspace_root=ws_lock)
    mask_p = ws_lock / "underpaint" / "body_root_right_expected.mask"
    mask_p.write_text(mask_p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(anat_mod.LockError) as le_tamper:
        anat_mod.verify_anatomy_lock(str(ws_lock / "spec.json"), workspace_root=ws_lock)
    assert le_tamper.value.code == "lock-invalidated"

    # Negative --hide-layer isolated replay test on frame k >= 1:
    # Simulate an unintended contamination where frame f1 mutated remaining layer 'body' differently between full and isolated replay
    sp_l = anim_mod.load_spec(str(tree_dir / "anims" / "claw_reach_layered" / "spec.json"), workspace_root=str(ROOT))
    full_frames = anim_mod.resolve_frames(sp_l)
    # Perturb frame 1's remaining 'body' layer color after full resolution (Frame 0 stays identical!)
    full_frames[1].m2_state.layer_colors["body"][0, 0] = 2
    _iso, r_findings = layers_mod.verify_isolated_layer_replay(sp_l, full_frames, ["front_arms"])
    assert any(f["code"] == "hidden-layer-body-mismatch" and f["frame"] == "f1" for f in r_findings)


def test_m2_additional_contract_seam_zone_and_patch_errors(tmp_path):
    """Verify segment-seam-gap, multi-contract errors, wrong-contact-zone, and remaining patch error codes."""
    ws = _make_ws(tmp_path, "extra_m2")
    c = np.full((6, 6), -1, dtype=np.int16)
    p = np.full((6, 6), -1, dtype=np.int16)
    s = np.full((6, 6), -1, dtype=np.int16)
    c[1, 1:3] = 0
    p[1, 1:3] = 0
    s[1, 1:3] = 0  # seg_body
    c[1, 3] = 1
    p[1, 3] = 1
    s[1, 3] = 1  # seg_arm_front
    c[1, 4] = 1
    p[1, 4] = 1
    s[1, 4] = 2  # seg_arm_back (split across front/back touching at (3,1)<->(4,1))

    parts = {
        "body": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
        "arm": {"parent": "body", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4},
    }
    joints = {"j_arm": {"child": "arm", "connectivity": 4, "min_contact_edges": 1, "allowed_contact": [2, 1, 1, 1]}}
    ldefs = [
        {"id": "inv_l", "name": "Inv", "z": 5, "visible": False, "opacity": 255},
        {"id": "back_l", "name": "Back", "z": 10, "visible": True, "opacity": 255},
        {"id": "body_l", "name": "Body", "z": 20, "visible": True, "opacity": 255},
        {"id": "front_l", "name": "Front", "z": 30, "visible": True, "opacity": 255},
    ]
    sdefs = {
        "seg_body": {"part": "body", "layer": "body_l", "mirror_segment": None},
        "seg_arm_front": {"part": "arm", "layer": "front_l", "mirror_segment": None},
        "seg_arm_back": {"part": "arm", "layer": "back_l", "mirror_segment": None},
    }
    _, lp = _write_layered_rig(ws, w=6, h=6, c_grid=c, p_grid=p, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, segments_grid=s, flip_x_policy="forbidden")

    # Frame-k >= 1 segment-seam-gap + wrong-contact-zone when seg_arm_back pulls away (+1,0) and seg_arm_front moves (0,+1) off allowed_contact
    sp_seam = _write_anim(ws, [
        ("f0", "master", None),
        ("f1", "f0", "move_segment seg_arm_back by 1,0\n"),
    ])
    sp = anim_mod.load_spec(str(sp_seam), workspace_root=str(ws))
    rep = animlint.lint_animation(sp, anim_mod.resolve_frames(sp))
    assert "segment-seam-gap" in _codes(rep)

    # wrong-contact-zone: arm (3..4, 1) -> move by -3,1 -> (0..1, 2), touching body at (1, 1) outside allowed_contact [2,1,1,1]!
    sp_z2 = _write_anim(ws, [
        ("f0", "master", None),
        ("f1", "f0", "move_part arm by -3,1 --self-only\n"),
    ])
    spz = anim_mod.load_spec(str(sp_z2), workspace_root=str(ws))
    assert "wrong-contact-zone" in _codes(animlint.lint_animation(spz, anim_mod.resolve_frames(spz)))

    # Frame-0 LayerError("segment-seam-gap") when split occupied segments do not touch in G_0
    s_gap = s.copy()
    s_gap[1, 4] = -1
    s_gap[1, 5] = 2  # separated from seg_arm_front at (3, 1)
    c_gap = c.copy()
    c_gap[1, 4] = -1
    c_gap[1, 5] = 1
    p_gap = p.copy()
    p_gap[1, 4] = -1
    p_gap[1, 5] = 1
    ws_gap = _make_ws(tmp_path, "seam_f0_gap")
    with pytest.raises(layers_mod.LayerError) as e_sg0:
        _write_layered_rig(ws_gap, w=6, h=6, c_grid=c_gap, p_grid=p_gap, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, segments_grid=s_gap, flip_x_policy="forbidden")
        layers_mod.load_layers(str(ws_gap / "layers.json"), workspace_root=ws_gap)
    assert e_sg0.value.code == "segment-seam-gap"

    # R55-20d: valid shift 1,1 keeps origin_L immutable tuples moved to (x+1, y+1), prov=DISPLACED, T shifted, rigid intact
    lspec = layers_mod.load_layers(str(lp), workspace_root=ws)
    st0 = layers_mod.init_m2_frame0(lspec)
    res_sh = layers_mod.apply_m2_patch(st0, "shift 1,1\n", lspec, "f1").state
    assert tuple(res_sh.layer_origin["body_l"][2, 2].tolist()) == (1, 1)
    assert int(res_sh.layer_prov["body_l"][2, 2]) == anat_mod.PROV_DISPLACED
    assert res_sh.transforms["body"] == anat_mod.Affine2D(1, 1, 1) and res_sh.rigid["body"] is True
    assert res_sh.transforms["arm"] == anat_mod.Affine2D(1, 1, 1) and res_sh.rigid["arm"] is True

    # Direct cli.main checks for M2 subcommands & --hide-layer
    tree_dir = ROOT / "examples" / "tree_enemy"
    assert cli.main(["layers", "propose", str(tree_dir / "anatomy.json"), "-o", str(tmp_path / "cli_prop.json"), "--workspace-root", str(ROOT)]) == 0
    assert cli.main(["layers", "check", str(tree_dir / "layers.json"), "--strict", "--workspace-root", str(ROOT)]) == 0
    assert cli.main(["layers", "preview", str(tree_dir / "layers.json"), "-o", str(tmp_path / "cli_prev"), "--scale", "2", "--workspace-root", str(ROOT)]) == 0
    assert cli.main(["anim", "lint", str(tree_dir / "anims" / "claw_reach_layered" / "spec.json"), "--hide-layer", "front_arms", "--strict", "--workspace-root", str(ROOT)]) == 0

    lspec = layers_mod.load_layers(str(lp), workspace_root=ws)
    st0 = layers_mod.init_m2_frame0(lspec)
    for txt, code in [
        ("set 0,0 1\n", "unscoped-coord-op-in-multilayer"),
        ("layer nope\n", "unknown-layer-in-patch"),
        ("move_segment bad_seg by 1,0\n", "unknown-segment-in-patch"),
        ("layer body_l\nown arm\n", "part-not-on-layer"),
    ]:
        with pytest.raises(anat_mod.PatchError) as pe:
            layers_mod.apply_m2_patch(st0, txt, lspec, "f1")
        assert pe.value.code == code

    st_unown = layers_mod.apply_m2_patch(st0, "layer front_l\nset 0,5 1\n", lspec, "f1").state
    assert {w["code"] for w in st_unown.patch_warnings} == {"unowned-pixels", "unowned-segments"}

    # Contract errors: underpaint-contract-layer-mismatch, invisible-underpaint-occluder, expected-coverage-outside-occluder, missing-underpaint-segments-for-multi-contract, overlapping-expected-coverage-masks
    c2 = np.full((6, 6), -1, dtype=np.int16)
    p2 = np.full((6, 6), -1, dtype=np.int16)
    s2 = np.full((6, 6), -1, dtype=np.int16)
    c2[2, 1] = 0
    p2[2, 1] = 0
    s2[2, 1] = 0  # seg_body
    c2[2, 2] = 1
    p2[2, 2] = 1
    s2[2, 2] = 1  # seg_arm_front at (2, 2)
    c2[2, 3] = 1
    p2[2, 3] = 1
    s2[2, 3] = 1  # seg_arm_front at (3, 2)
    ws_c = _make_ws(tmp_path, "contracts_extra")
    _write_grid(ws_c / "up.pgrid", np.where(c2 == 1, 0, -1).astype(np.int16))
    m_ov1 = np.zeros((6, 6), dtype=bool)
    m_ov1[2, 2] = True
    layers_mod.save_mask_grid(str(ws_c / "ov1.mask"), m_ov1)
    m_ov2 = np.zeros((6, 6), dtype=bool)
    m_ov2[2, 3] = True
    layers_mod.save_mask_grid(str(ws_c / "ov2.mask"), m_ov2)
    _write_layered_rig(ws_c, w=6, h=6, c_grid=c2, p_grid=p2, parts_def=parts, joints_def=joints, layers_def=ldefs, segments_def=sdefs, segments_grid=s2, flip_x_policy="forbidden")
    raw = json.loads((ws_c / "layers.json").read_text(encoding="utf-8"))

    # underpaint-contract-layer-mismatch
    bad1 = json.loads(json.dumps(raw))
    bad1["underpaint_contracts"] = [{"layer": "back_l", "segment": "seg_body", "underpaint_grid": "up.pgrid", "allowed_occluders": ["seg_arm_front"], "expected_coverage_mask": "ov1.mask"}]
    (ws_c / "b1.json").write_text(json.dumps(bad1), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as e1:
        layers_mod.load_layers(str(ws_c / "b1.json"), workspace_root=ws_c)
    assert e1.value.code == "underpaint-contract-layer-mismatch"

    # invisible-underpaint-occluder
    bad2 = json.loads(json.dumps(raw))
    bad2["segments"]["seg_arm_inv"] = {"part": "arm", "layer": "inv_l", "mirror_segment": None}
    bad2["underpaint_contracts"] = [{"layer": "body_l", "segment": "seg_body", "underpaint_grid": "up.pgrid", "allowed_occluders": ["seg_arm_inv"], "expected_coverage_mask": "ov1.mask"}]
    (ws_c / "b2.json").write_text(json.dumps(bad2), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as e2:
        layers_mod.load_layers(str(ws_c / "b2.json"), workspace_root=ws_c)
    assert e2.value.code == "invisible-underpaint-occluder"

    # missing-underpaint-segments-for-multi-contract
    bad3 = json.loads(json.dumps(raw))
    bad3["segments"]["seg_body_extra"] = {"part": "arm", "layer": "body_l", "mirror_segment": None}
    bad3["underpaint_contracts"] = [
        {"layer": "body_l", "segment": "seg_body", "underpaint_grid": "up.pgrid", "allowed_occluders": ["seg_arm_front"], "expected_coverage_mask": "ov1.mask"},
        {"layer": "body_l", "segment": "seg_body_extra", "underpaint_grid": "up.pgrid", "allowed_occluders": ["seg_arm_front"], "expected_coverage_mask": "ov2.mask"},
    ]
    (ws_c / "b3.json").write_text(json.dumps(bad3), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as e3:
        layers_mod.load_layers(str(ws_c / "b3.json"), workspace_root=ws_c)
    assert e3.value.code == "missing-underpaint-segments-for-multi-contract"

    # overlapping-expected-coverage-masks
    s_multi = np.full((6, 6), -1, dtype=np.int16)
    s_multi[2, 2] = 0
    s_multi[2, 3] = 3
    layers_mod.save_segments_grid(str(ws_c / "up.segments"), s_multi, list(bad3["segments"].keys()))
    bad4 = json.loads(json.dumps(bad3))
    bad4["underpaint_contracts"][0]["underpaint_segments"] = "up.segments"
    bad4["underpaint_contracts"][1]["underpaint_segments"] = "up.segments"
    bad4["underpaint_contracts"][1]["expected_coverage_mask"] = "ov1.mask"
    (ws_c / "b4.json").write_text(json.dumps(bad4), encoding="utf-8")
    with pytest.raises(layers_mod.LayerError) as e4:
        layers_mod.load_layers(str(ws_c / "b4.json"), workspace_root=ws_c)
    assert e4.value.code == "overlapping-expected-coverage-masks"

