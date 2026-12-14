"""Task 0 contract tests for the opt-in `ephemeral_vfx` M1/M2 schema extension."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pytest

from pixelsmith.anatomy import (
    AnatomyError,
    check_anatomy_f0,
    lint_anatomy_frames,
    load_anatomy,
    save_parts_grid,
)
from pixelsmith.anim import load_spec, resolve_frames, resolve_frames_with_trace
from pixelsmith.grid import Grid
from pixelsmith.layers import LayerError, check_layers_f0, load_layers
from pixelsmith.provenance import LINEAGE_VFX_SMEAR

PALETTE: List[Tuple[int, int, int]] = [(20, 20, 30), (240, 210, 90), (80, 170, 255)]


def _make_ws(tmp_path: Path, name: str) -> Path:
    ws = tmp_path / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    return ws


def _write_m1_vfx_rig(
    ws: Path,
    *,
    vfx_part: Optional[Dict[str, Any]] = None,
    extra_parts: Optional[Dict[str, Any]] = None,
    joints: Optional[Dict[str, Any]] = None,
    frames: Optional[List[Dict[str, Any]]] = None,
    patches: Optional[Dict[str, str]] = None,
    vfx_f0_pixel: Optional[Tuple[int, int]] = None,
) -> Tuple[Path, Path]:
    w, h = 16, 12
    c = np.full((h, w), -1, dtype=np.int16)
    p = np.full((h, w), -1, dtype=np.int16)
    # Torso 4x4 block at x=6..9, y=4..7
    c[4:8, 6:10] = 0
    p[4:8, 6:10] = 0

    parts: Dict[str, Any] = {
        "torso": {
            "parent": None,
            "topology": "single",
            "connectivity": 8,
            "area_tolerance": 0.25,
        }
    }
    if vfx_part is not None:
        parts["vfx"] = vfx_part
        if vfx_f0_pixel is not None:
            vx, vy = vfx_f0_pixel
            c[vy, vx] = 1
            p[vy, vx] = 1
    if extra_parts:
        parts.update(extra_parts)

    Grid(c.astype(np.int32), PALETTE).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, list(parts.keys()))

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": parts,
        "joints": joints or {},
    }
    anat_path = ws / "anatomy.json"
    anat_path.write_text(json.dumps(anat_obj, indent=2), encoding="utf-8")

    for fname, txt in (patches or {}).items():
        (ws / fname).write_text(txt, encoding="utf-8")

    spec_obj = {
        "name": "vfx_m1_test",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "loop": False,
        "anchor": "none",
        "style": "sketch",
        "frames": frames or [{"id": "f0", "kind": "key", "base": "master"}],
    }
    spec_path = ws / "spec.json"
    spec_path.write_text(json.dumps(spec_obj, indent=2), encoding="utf-8")
    return anat_path, spec_path


def _write_m2_vfx_rig(
    ws: Path,
    *,
    vfx_part: Optional[Dict[str, Any]] = None,
    vfx_seg: Optional[Dict[str, Any]] = None,
    extra_parts: Optional[Dict[str, Any]] = None,
    extra_segs: Optional[Dict[str, Any]] = None,
    frames: Optional[List[Dict[str, Any]]] = None,
    patches: Optional[Dict[str, str]] = None,
) -> Tuple[Path, Path, Path]:
    if vfx_part is None:
        vfx_part = {
            "parent": None,
            "topology": {"mode": "multi", "max_components": 16},
            "connectivity": 8,
            "ephemeral_vfx": True,
        }
    anat_path, _ = _write_m1_vfx_rig(
        ws,
        vfx_part=vfx_part,
        extra_parts=extra_parts,
        frames=frames,
        patches=patches,
    )
    layers_list = [
        {"id": "body", "name": "Body", "z": 20, "visible": True, "opacity": 255},
        {"id": "fx_layer", "name": "Effects", "z": 40, "visible": True, "opacity": 255},
    ]
    segments: Dict[str, Any] = {
        "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
        "seg_vfx": vfx_seg
        if vfx_seg is not None
        else {"part": "vfx", "layer": "fx_layer", "mirror_segment": None, "ephemeral_vfx": True},
    }
    if extra_segs:
        segments.update(extra_segs)
    layers_obj = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": None,
        "layers": layers_list,
        "segments": segments,
        "underpaint_contracts": [],
    }
    layers_path = ws / "layers.json"
    layers_path.write_text(json.dumps(layers_obj, indent=2), encoding="utf-8")

    spec_obj = json.loads((ws / "spec.json").read_text(encoding="utf-8"))
    spec_obj["layers"] = "layers.json"
    spec_path = ws / "spec.json"
    spec_path.write_text(json.dumps(spec_obj, indent=2), encoding="utf-8")
    return anat_path, layers_path, spec_path


def test_ephemeral_vfx_m1_empty_f0_and_scattered_frames_pass(tmp_path: Path):
    ws = _make_ws(tmp_path, "m1_pos")
    # Paint 18 disconnected 1px VFX sparks (> max_components=16) plus a hollow 3x3 VFX ring on f1, then erase all on f2.
    spark_coords = [(x, y) for y in (0, 2, 10) for x in (0, 3, 6, 9, 12, 15)]  # 18 isolated pixels
    ring_cmds = [
        "at 1,5",
        "111",
        "1.1",
        "111",
    ]
    f1_lines = ["own vfx"] + [f"set {x},{y} 1" for x, y in spark_coords] + ring_cmds
    f2_lines = [f"set {x},{y} ." for x, y in spark_coords] + [
        "fill 1,5,3,3 .",
    ]
    anat_p, spec_p = _write_m1_vfx_rig(
        ws,
        vfx_part={
            "parent": None,
            "topology": {"mode": "multi", "max_components": 16},
            "connectivity": 8,
            "ephemeral_vfx": True,
        },
        frames=[
            {"id": "f0", "kind": "key", "base": "master"},
            {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch"},
            {"id": "f2", "kind": "key", "base": "f1", "patch": "f2.patch"},
        ],
        patches={"f1.patch": "\n".join(f1_lines) + "\n", "f2.patch": "\n".join(f2_lines) + "\n"},
    )

    anat = load_anatomy(str(anat_p), workspace_root=ws)
    assert anat.parts["vfx"].ephemeral_vfx is True
    assert anat.parts["torso"].ephemeral_vfx is False  # legacy default preserved
    assert anat.parts["vfx"].topology_mode == "multi"
    assert anat.parts["vfx"].max_components == 16

    f0_rep = check_anatomy_f0(str(anat_p), workspace_root=ws)
    assert f0_rep["ok"] is True
    assert [f for f in f0_rep["findings"] if f["level"] == "warn"] == []

    spec = load_spec(str(spec_p), workspace_root=ws)
    frames = resolve_frames(spec)
    findings = lint_anatomy_frames(spec, frames)
    warns = [f for f in findings if f["level"] == "warn"]
    assert warns == [], f"unexpected warnings on ephemeral_vfx M1 sequence: {warns}"

    tr_frames, _ = resolve_frames_with_trace(spec)
    assert int(tr_frames[1].m1_state.lineage.lineage_class[0, 0]) == LINEAGE_VFX_SMEAR

    # Non-empty Frame-0 ephemeral_vfx growing & disappearing across frames is also exempt from part-area-drift
    ws2 = _make_ws(tmp_path, "m1_nonempty_f0")
    _, spec_p2 = _write_m1_vfx_rig(
        ws2,
        vfx_part={
            "parent": None,
            "topology": {"mode": "multi", "max_components": 16},
            "connectivity": 8,
            "area_tolerance": 0.25,
            "ephemeral_vfx": True,
        },
        vfx_f0_pixel=(0, 0),
        frames=[
            {"id": "f0", "kind": "key", "base": "master"},
            {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch"},
            {"id": "f2", "kind": "key", "base": "f1", "patch": "f2.patch"},
        ],
        patches={
            "f1.patch": "own vfx\nset 2,0 1\nset 4,0 1\nset 12,0 1\nset 14,0 1\n",
            "f2.patch": "fill 0,0,16,1 .\n",
        },
    )
    sp2 = load_spec(str(spec_p2), workspace_root=ws2)
    warns2 = [f for f in lint_anatomy_frames(sp2, resolve_frames(sp2)) if f["level"] == "warn"]
    assert warns2 == [], f"unexpected warnings on non-empty-F0 ephemeral_vfx: {warns2}"


def test_ephemeral_vfx_m2_empty_f0_and_segment_contract_pass(tmp_path: Path):
    ws = _make_ws(tmp_path, "m2_pos")
    spark_coords = [(x, y) for y in (0, 3, 10) for x in (0, 3, 6, 9, 12, 15)]  # 18 scattered pixels
    f1_lines = ["layer fx_layer", "own vfx"] + [f"set {x},{y} 1" for x, y in spark_coords] + [
        "at 1,5",
        "111",
        "1.1",
        "111",
    ]
    f2_lines = ["layer fx_layer"] + [f"set {x},{y} ." for x, y in spark_coords] + ["fill 1,5,3,3 ."]
    anat_p, layers_p, spec_p = _write_m2_vfx_rig(
        ws,
        frames=[
            {"id": "f0", "kind": "key", "base": "master"},
            {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch"},
            {"id": "f2", "kind": "key", "base": "f1", "patch": "f2.patch"},
        ],
        patches={"f1.patch": "\n".join(f1_lines) + "\n", "f2.patch": "\n".join(f2_lines) + "\n"},
    )

    lspec = load_layers(str(layers_p), workspace_root=ws)
    assert lspec.segments["seg_vfx"].ephemeral_vfx is True
    assert lspec.segments["seg_torso"].ephemeral_vfx is False  # legacy default preserved
    assert lspec.anatomy_spec.parts["vfx"].ephemeral_vfx is True

    l0_rep = check_layers_f0(str(layers_p), workspace_root=ws)
    assert l0_rep["ok"] is True
    assert [f for f in l0_rep["findings"] if f["level"] == "warn"] == []

    spec = load_spec(str(spec_p), workspace_root=ws)
    frames = resolve_frames(spec)
    findings = lint_anatomy_frames(spec, frames)
    warns = [f for f in findings if f["level"] == "warn"]
    assert warns == [], f"unexpected warnings on ephemeral_vfx M2 sequence: {warns}"

    tr_frames, _ = resolve_frames_with_trace(spec)
    assert int(tr_frames[1].m2_state.lineage.lineage_class[0, 0]) == LINEAGE_VFX_SMEAR

    # Segment-level ephemeral_vfx=True also exempts scattered VFX segment pixels even if part omits ephemeral_vfx
    ws_seg = _make_ws(tmp_path, "m2_seg_only")
    _, _, spec_seg_p = _write_m2_vfx_rig(
        ws_seg,
        vfx_part={"parent": None, "topology": "single", "connectivity": 8},
        vfx_seg={"part": "vfx", "layer": "fx_layer", "mirror_segment": None, "ephemeral_vfx": True},
        frames=[
            {"id": "f0", "kind": "key", "base": "master"},
            {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch"},
        ],
        patches={"f1.patch": "layer fx_layer\nown vfx\nset 0,0 1\nset 14,10 1\nset 2,9 1\n"},
    )
    sp_seg = load_spec(str(spec_seg_p), workspace_root=ws_seg)
    warns_seg = [f for f in lint_anatomy_frames(sp_seg, resolve_frames(sp_seg)) if f["level"] == "warn"]
    assert warns_seg == [], f"segment-level ephemeral_vfx should exempt topology-change: {warns_seg}"


def test_ephemeral_vfx_schema_validation_errors(tmp_path: Path):
    ws = _make_ws(tmp_path, "schema_neg")

    # 1. Non-bool ephemeral_vfx on anatomy part -> AnatomyError(invalid-field-type)
    for bad_val in ("yes", 1):
        anat_p, _ = _write_m1_vfx_rig(
            ws,
            vfx_part={
                "parent": None,
                "topology": {"mode": "multi", "max_components": 16},
                "connectivity": 8,
                "ephemeral_vfx": bad_val,
            },
        )
        with pytest.raises(AnatomyError) as exc_info:
            load_anatomy(str(anat_p), workspace_root=ws)
        assert exc_info.value.code == "invalid-field-type"

    # 2. ephemeral_vfx=true on a child part (parent != None) -> AnatomyError(invalid-spec-field)
    anat_p, _ = _write_m1_vfx_rig(
        ws,
        vfx_part={
            "parent": "torso",
            "topology": {"mode": "multi", "max_components": 16},
            "connectivity": 8,
            "ephemeral_vfx": True,
        },
    )
    with pytest.raises(AnatomyError) as exc_child:
        load_anatomy(str(anat_p), workspace_root=ws)
    assert exc_child.value.code == "invalid-spec-field"

    # 3. Closed topology enums still enforced when ephemeral_vfx=true
    anat_p, _ = _write_m1_vfx_rig(
        ws,
        vfx_part={
            "parent": None,
            "topology": "ephemeral",
            "connectivity": 8,
            "ephemeral_vfx": True,
        },
    )
    with pytest.raises(AnatomyError) as exc_topo:
        load_anatomy(str(anat_p), workspace_root=ws)
    assert exc_topo.value.code == "invalid-field-type"

    anat_p, _ = _write_m1_vfx_rig(
        ws,
        vfx_part={
            "parent": None,
            "topology": {"mode": "multi", "max_components": 1},
            "connectivity": 8,
            "ephemeral_vfx": True,
        },
    )
    with pytest.raises(AnatomyError) as exc_maxc:
        load_anatomy(str(anat_p), workspace_root=ws)
    assert exc_maxc.value.code == "invalid-spec-field"

    # 3b. Group A mirror symmetry requires matching ephemeral_vfx
    anat_p, _ = _write_m1_vfx_rig(
        ws,
        vfx_part={
            "parent": None,
            "mirror_of": "vfx_r",
            "topology": {"mode": "multi", "max_components": 16},
            "connectivity": 8,
            "ephemeral_vfx": True,
        },
        extra_parts={
            "vfx_r": {
                "parent": None,
                "mirror_of": "vfx",
                "topology": {"mode": "multi", "max_components": 16},
                "connectivity": 8,
                "ephemeral_vfx": False,
            }
        },
    )
    with pytest.raises(AnatomyError) as exc_mir:
        load_anatomy(str(anat_p), workspace_root=ws)
    assert exc_mir.value.code == "asymmetric-mirror-contract"

    # 4. Non-bool ephemeral_vfx on layers segment -> LayerError(invalid-field-type)
    for bad_val in ("yes", 1):
        _, layers_p, _ = _write_m2_vfx_rig(
            ws,
            vfx_seg={"part": "vfx", "layer": "fx_layer", "mirror_segment": None, "ephemeral_vfx": bad_val},
        )
        with pytest.raises(LayerError) as exc_seg:
            load_layers(str(layers_p), workspace_root=ws)
        assert exc_seg.value.code == "invalid-field-type"


def test_ephemeral_vfx_negative_controls_non_ephemeral_parts(tmp_path: Path):
    # Control 1: non-ephemeral non-root empty Frame-0 part with no joint/separation still raises missing-joint-or-separation
    ws1 = _make_ws(tmp_path, "ctrl_missing_joint")
    anat_p, _ = _write_m1_vfx_rig(
        ws1,
        vfx_part=None,
        extra_parts={
            "arm": {
                "parent": "torso",
                "topology": "single",
                "connectivity": 8,
            }
        },
    )
    with pytest.raises(AnatomyError) as exc_mj:
        load_anatomy(str(anat_p), workspace_root=ws1)
    assert exc_mj.value.code == "missing-joint-or-separation"

    # Control 2: multi-fragment painting and area drift on a "single" non-ephemeral part still trigger topology-change & part-area-drift (M1 & M2)
    ws2 = _make_ws(tmp_path, "ctrl_m1_topo")
    _, spec_m1 = _write_m1_vfx_rig(
        ws2,
        vfx_part=None,
        frames=[
            {"id": "f0", "kind": "key", "base": "master"},
            {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch"},
        ],
        patches={"f1.patch": "own torso\nfill 0,0,4,4 0\nset 15,11 0\n"},
    )
    sp1 = load_spec(str(spec_m1), workspace_root=ws2)
    codes_m1 = {f["code"] for f in lint_anatomy_frames(sp1, resolve_frames(sp1)) if f["level"] == "warn"}
    assert {"topology-change", "part-area-drift"}.issubset(codes_m1)

    ws3 = _make_ws(tmp_path, "ctrl_m2_topo")
    _, _, spec_m2 = _write_m2_vfx_rig(
        ws3,
        vfx_part={"parent": None, "topology": {"mode": "multi", "max_components": 16}, "connectivity": 8, "ephemeral_vfx": True},
        vfx_seg={"part": "vfx", "layer": "fx_layer", "mirror_segment": None, "ephemeral_vfx": True},
        frames=[
            {"id": "f0", "kind": "key", "base": "master"},
            {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch"},
        ],
        patches={"f1.patch": "layer body\nown torso\nfill 0,0,4,4 0\nset 15,11 0\n"},
    )
    sp2 = load_spec(str(spec_m2), workspace_root=ws3)
    codes_m2 = {f["code"] for f in lint_anatomy_frames(sp2, resolve_frames(sp2)) if f["level"] == "warn"}
    assert {"topology-change", "part-area-drift"}.issubset(codes_m2)
