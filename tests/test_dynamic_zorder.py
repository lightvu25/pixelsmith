"""Task 3 + Condition C2 tests: End-to-end dynamic per-frame Z-order across M2, provenance, QA, manifest, and Aseprite."""
from __future__ import annotations

import json
import shutil
import struct
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pytest
from PIL import Image

from pixelsmith import anim as anim_mod
from pixelsmith import aseprite_io, export_layers, layers as layers_mod, qa as qa_mod
from pixelsmith.anatomy import SpecError, save_parts_grid
from pixelsmith.aseprite_io import (
    ASE_FRAME_MAGIC,
    ASE_HEADER_MAGIC,
    CEL_TYPE_COMPRESSED,
    CEL_TYPE_LINKED,
    CHUNK_CEL,
    CHUNK_LAYER,
    LAYER_FLAG_EDITABLE,
    LAYER_FLAG_VISIBLE,
    LAYER_TYPE_GROUP,
    LAYER_TYPE_IMAGE,
    _pack_chunk,
    _pack_palette_chunk,
    _pack_string,
    encode_aseprite_layers_bytes,
    read_aseprite,
    read_aseprite_rgba,
)
from pixelsmith.export_layers import (
    build_manifest_dict,
    validate_manifest_dict,
    verify_frame_rgba_equivalence,
    verify_standalone_manifest,
)
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.layers import (
    blocked_between,
    components_g_k,
    compute_composite_stack,
    foreign_between,
    _g_k_neighbors,
    _has_direct_g_k_seam,
    inherit_m2_state,
    init_m2_frame0,
    lint_m2_frames,
    load_layers,
    pair_contact_unshielded,
    save_segments_grid,
    verify_isolated_layer_replay,
)
from pixelsmith.provenance import LINEAGE_UNDERPAINT_REVEAL, compute_m2_composite_lineage
from pixelsmith.qa import check_receding_limb_contrast, evaluate_anim_qa

ROOT = Path(__file__).resolve().parent.parent
PLAYER_RIGGED = ROOT / "examples" / "player_rigged"
PALETTE = [(20, 20, 30), (220, 70, 60), (60, 190, 95), (70, 130, 230), (235, 210, 90)]


def _copy_player_rigged_ws(tmp_path: Path, name: str = "player_zcross") -> Path:
    ws = tmp_path / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    for fname in (
        "master.pgrid",
        "master.parts",
        "master.segments",
        "anatomy.json",
        "layers.json",
        "visual_plan.json",
    ):
        shutil.copy2(PLAYER_RIGGED / fname, ws / fname)
    shutil.copytree(PLAYER_RIGGED / "underpaint", ws / "underpaint")
    return ws


def _rgba_diff_px(img_a: Image.Image, img_b: Image.Image) -> int:
    a = np.asarray(img_a.convert("RGBA"))
    b = np.asarray(img_b.convert("RGBA"))
    assert a.shape == b.shape, f"shape mismatch: {a.shape} vs {b.shape}"
    a_vis = a[..., 3] > 0
    b_vis = b[..., 3] > 0
    diff = (a_vis != b_vis) | (a_vis & np.any(a != b, axis=-1))
    return int(diff.sum())


def _rgba_diff_arr(arr_a: np.ndarray, img_b: Image.Image) -> int:
    b = np.asarray(img_b.convert("RGBA"))
    assert arr_a.shape == b.shape, f"shape mismatch: {arr_a.shape} vs {b.shape}"
    a_vis = arr_a[..., 3] > 0
    b_vis = b[..., 3] > 0
    diff = (a_vis != b_vis) | (a_vis & np.any(arr_a != b, axis=-1))
    return int(diff.sum())


def _build_custom_ase(
    *,
    width: int = 4,
    height: int = 4,
    color_depth: int = 8,
    n_frames: int = 1,
    num_colors: int = 4,
    frame_chunks: List[List[bytes]],
) -> bytes:
    frames_out = []
    for chunks in frame_chunks:
        payload = b"".join(chunks)
        n_c = len(chunks)
        fhdr = struct.pack("<IHHH2sI", 16 + len(payload), ASE_FRAME_MAGIC, n_c, 100, b"\x00\x00", n_c)
        frames_out.append(fhdr + payload)
    body = b"".join(frames_out)
    hdr = struct.pack(
        "<IHHHHHIHIIB3sHBBhhHH84s",
        128 + len(body),
        ASE_HEADER_MAGIC,
        n_frames,
        width,
        height,
        color_depth,
        1,
        100,
        0,
        0,
        0,
        b"\x00\x00\x00",
        num_colors,
        1,
        1,
        0,
        0,
        16,
        16,
        b"\x00" * 84,
    )
    return hdr + body


def _extract_cel_z_indices(ase_bytes: bytes) -> List[List[Tuple[int, int]]]:
    """Return [[(layer_idx, cel_z_index), ...], ...] per frame directly from raw .aseprite bytes."""
    n_frames = struct.unpack_from("<H", ase_bytes, 6)[0]
    off = 128
    out: List[List[Tuple[int, int]]] = []
    for _ in range(n_frames):
        f_bytes, _f_magic, old_c, _dur, _fut, new_c = struct.unpack_from("<IHHH2sI", ase_bytes, off)
        n_chunks = new_c if new_c != 0 else old_c
        c_off = off + 16
        cels: List[Tuple[int, int]] = []
        for _ in range(n_chunks):
            c_size, c_type = struct.unpack_from("<IH", ase_bytes, c_off)
            if c_type == CHUNK_CEL:
                l_idx, _cx, _cy, _cop, _ctype, cz, _cfut = struct.unpack_from("<HhhBHh5s", ase_bytes, c_off + 6)
                cels.append((int(l_idx), int(cz)))
            c_off += c_size
        out.append(cels)
        off += f_bytes
    return out


def _make_micro_z_shield_ws(tmp_path: Path, name: str = "micro_z") -> Tuple[Path, layers_mod.LayersSpec]:
    ws = tmp_path / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    c = np.full((6, 6), -1, dtype=np.int16)
    p = np.full((6, 6), -1, dtype=np.int16)
    s = np.full((6, 6), -1, dtype=np.int16)
    # body (idx=0) at (1..4, 1..4) on layer body_l (z=20)
    c[1:5, 1:5] = 0
    p[1:5, 1:5] = 0
    s[1:5, 1:5] = 0
    # limbs_back (idx=1) at (0..2, 2..3) on layer limbs_back (z=10)
    c[2:4, 0:1] = 1
    p[2:4, 0:1] = 1
    s[2:4, 0:1] = 1
    # limbs_front (idx=2) at (3..5, 2..3) on layer limbs_front (z=30)
    c[2:4, 5:6] = 2
    p[2:4, 5:6] = 2
    s[2:4, 5:6] = 2

    Grid(c.astype(np.int32), PALETTE).save(str(ws / "master.pgrid"))
    save_parts_grid(str(ws / "master.parts"), p, ["torso", "back_arm", "front_arm"])
    anat_json = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "groups": {},
        "parts": {
            "torso": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
            "back_arm": {"parent": "torso", "mirror_of": "front_arm", "is_attachment_unit": True, "topology": "single", "connectivity": 4},
            "front_arm": {"parent": "torso", "mirror_of": "back_arm", "is_attachment_unit": True, "topology": "single", "connectivity": 4},
        },
        "joints": {
            "j_b": {"child": "back_arm", "connectivity": 4, "min_contact_edges": 1},
            "j_f": {"child": "front_arm", "connectivity": 4, "min_contact_edges": 1},
        },
        "overlaps": [],
        "separations": [],
        "occlusions": [],
        "cavities": [],
    }
    (ws / "anatomy.json").write_text(json.dumps(anat_json, indent=2), encoding="utf-8")
    save_segments_grid(str(ws / "master.segments"), s, ["seg_torso", "seg_back", "seg_front"])
    lay_json = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "limbs_back", "name": "Back Limb", "z": 10, "visible": True, "opacity": 255},
            {"id": "body_l", "name": "Body", "z": 20, "visible": True, "opacity": 255},
            {"id": "limbs_front", "name": "Front Limb", "z": 30, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body_l", "mirror_segment": None},
            "seg_back": {"part": "back_arm", "layer": "limbs_back", "mirror_segment": None},
            "seg_front": {"part": "front_arm", "layer": "limbs_front", "mirror_segment": None},
        },
        "underpaint_contracts": [],
    }
    (ws / "layers.json").write_text(json.dumps(lay_json, indent=2), encoding="utf-8")
    return ws, load_layers(str(ws / "layers.json"), workspace_root=ws)


# ---------------------------------------------------------------------------
# 1. End-to-End Dynamic Z-Crossing (M2 + H1 QA + H6 Lineage + Replay + Manifest + Aseprite)
# ---------------------------------------------------------------------------


def test_dynamic_z_order_crossing_flips_composite_manifest_aseprite_and_passes_tier1_qa(tmp_path: Path):
    ws = _copy_player_rigged_ws(tmp_path)
    anim_dir = ws / "anims" / "zcross"
    anim_dir.mkdir(parents=True)
    (anim_dir / "f1.patch").write_text("move_part scarf by 16,0 --self-only\n", encoding="utf-8")
    spec_obj = {
        "name": "zcross",
        "master": "../../master.pgrid",
        "anatomy": "../../anatomy.json",
        "layers": "../../layers.json",
        "loop": False,
        "anchor": "bottom",
        "ppu": 32,
        "pivot": "bottom",
        "style": "sketch",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100, "kind": "key"},
            {
                "id": "f2",
                "base": "f0",
                "patch": "f1.patch",
                "layer_z_override": {"bg_scarf_arm": 40},
                "duration_ms": 100,
                "kind": "key",
            },
        ],
    }
    spec_path = anim_dir / "spec.json"
    spec_path.write_text(json.dumps(spec_obj, indent=2), encoding="utf-8")

    out_dir = ws / "out_zcross"
    summary, spec, frames, _ = anim_mod.build_with_resolved(
        str(spec_path),
        out_dir=str(out_dir),
        workspace_root=str(ws),
        trace_enabled=True,
        aseprite=True,
    )
    rf0, rf1, rf2 = frames
    lspec = spec.layers_spec
    assert lspec is not None
    bg_idx = lspec.layers_by_id["bg_scarf_arm"].index
    body_idx = lspec.layers_by_id["body"].index
    fg_idx = lspec.layers_by_id["fg_weapon_arm"].index

    # Verify scarf moved over both body (z=20) and fg_weapon_arm (z=30)
    m_bg = rf1.m2_state.layer_colors["bg_scarf_arm"] >= 0
    m_higher = (rf1.m2_state.layer_colors["body"] >= 0) | (rf1.m2_state.layer_colors["fg_weapon_arm"] >= 0)
    overlap = m_bg & m_higher
    assert int(overlap.sum()) >= 60

    # f1 (static Z): higher-base-Z layers win at every overlap pixel
    assert set(np.unique(rf1.m2_state.stack.top_layer_idx[overlap]).tolist()).issubset({body_idx, fg_idx})
    # f2 (bg_scarf_arm z=40): overridden bg_scarf_arm wins at every overlap pixel
    assert bool((rf2.m2_state.stack.top_layer_idx[overlap] == bg_idx).all())
    np.testing.assert_array_equal(rf2.grid.data[overlap], rf2.m2_state.layer_colors["bg_scarf_arm"][overlap])

    # H1: Tier-1 QA passes with 0 layer-composite-mismatch
    vp = json.loads((ws / "visual_plan.json").read_text(encoding="utf-8"))
    _, op_table = anim_mod.resolve_frames_with_trace(spec)
    qa_rep = evaluate_anim_qa(spec, frames, op_table=op_table, visual_plan=vp)
    assert qa_rep["tier1_invariants"]["state"] == "PASS"
    assert not any(f.get("code") == "layer-composite-mismatch" for f in qa_rep["findings"])

    # H6 / Condition C2: 0px false LINEAGE_UNDERPAINT_REVEAL on front-crossing Z-override pixels
    assert rf2.lineage is not None
    front_crossing_mask = rf2.m2_state.stack.top_layer_idx == bg_idx
    assert front_crossing_mask.any()
    false_reveal_px = int((rf2.lineage.lineage_class[front_crossing_mask] == LINEAGE_UNDERPAINT_REVEAL).sum())
    assert false_reveal_px == 0

    # M2 linter: 0 false joint-gap or topology-change
    m2_findings = lint_m2_frames(spec, frames)
    assert [f for f in m2_findings if f.get("code") in ("joint-gap", "topology-change")] == []

    # Condition C2 (layers.py:4215-4253): non-motion --hide-layer replay applies fs.layer_z_override cleanly
    iso_states, replay_findings = verify_isolated_layer_replay(spec, frames, hide_layers=["fg_weapon_arm"])
    assert replay_findings == []
    assert iso_states[2].layer_z_override == {"bg_scarf_arm": 40}
    expected_iso2 = compute_composite_stack(
        iso_states[2].layer_colors,
        iso_states[2].layer_parts,
        lspec,
        z_override={"bg_scarf_arm": 40},
    )
    np.testing.assert_array_equal(iso_states[2].grid.data, expected_iso2.comp_color)

    # Manifest omits z_order on static f0/f1, includes z_order on f2, and passes standalone verification
    manifest_p = Path(summary["files"]["manifest"])
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    assert "z_order" not in manifest["frames"][0]
    assert "z_order" not in manifest["frames"][1]
    assert manifest["frames"][2]["z_order"] == ["body", "fg_weapon_arm", "bg_scarf_arm"]
    m_rep = verify_standalone_manifest(manifest_p, workspace_root=out_dir)
    assert m_rep["rgba_diff_px"] == 0

    # Both read_aseprite_rgba and read_aseprite match flattened composite with 0px diff on ALL frames
    ase_p = Path(summary["files"]["aseprite"])
    doc_rgba = read_aseprite_rgba(ase_p)
    doc_idx = read_aseprite(ase_p)
    for fi, rf in enumerate(frames):
        assert _rgba_diff_arr(doc_rgba.composite_rgba[fi], rf.grid.to_image(1)) == 0
        assert _rgba_diff_px(doc_idx.composite_grids[fi].to_image(1), rf.grid.to_image(1)) == 0
        np.testing.assert_array_equal(doc_idx.composite_grids[fi].data, rf.grid.data)


def test_z_shielding_predicates_and_receding_limb_contrast_respect_z_override(tmp_path: Path):
    """Verify all 6 Z-shielding predicates + qa.py:2909-2962 check_receding_limb_contrast use effective Z."""
    _ws, lspec = _make_micro_z_shield_ws(tmp_path)
    st = init_m2_frame0(lspec)
    # Place torso (idx=0) on body_l (z=20), back_arm (idx=1) on limbs_back (z=10), front_arm (idx=2) on limbs_front (z=30)
    # all overlapping at (2, 2)
    st.layer_colors["limbs_back"][2, 2] = 1
    st.layer_parts["limbs_back"][2, 2] = 1
    st.layer_segments["limbs_back"][2, 2] = lspec.segments["seg_back"].index
    st.layer_colors["limbs_front"][2, 2] = 2
    st.layer_parts["limbs_front"][2, 2] = 2
    st.layer_segments["limbs_front"][2, 2] = lspec.segments["seg_front"].index

    # Static Z: limbs_back (10) vs limbs_front (30) is shielded by body_l (20)
    assert blocked_between(2, 2, 10, 30, 1, st.layer_colors, st.layer_parts, lspec) is True
    assert foreign_between(2, 2, 10, 30, 1, 2, st.layer_colors, st.layer_parts, lspec) is True
    assert pair_contact_unshielded("limbs_back", (2, 2), "limbs_front", (2, 2), 1, 2, 4, st.layer_colors, st.layer_parts, lspec) is False
    comps_static = components_g_k(
        [("limbs_back", 2, 2), ("limbs_front", 2, 2)],
        1,
        4,
        st.layer_colors,
        st.layer_parts,
        lspec,
    )
    assert len(comps_static) == 2

    # Override limbs_back to z=40: now nothing sits between 30 and 40 -> unshielded!
    z_ovr = {"limbs_back": 40}
    assert blocked_between(2, 2, 40, 30, 1, st.layer_colors, st.layer_parts, lspec, z_override=z_ovr) is False
    assert foreign_between(2, 2, 30, 40, 1, 2, st.layer_colors, st.layer_parts, lspec, z_override=z_ovr) is False
    assert pair_contact_unshielded("limbs_back", (2, 2), "limbs_front", (2, 2), 1, 2, 4, st.layer_colors, st.layer_parts, lspec, z_override=z_ovr) is True
    comps_ovr = components_g_k(
        [("limbs_back", 2, 2), ("limbs_front", 2, 2)],
        1,
        4,
        st.layer_colors,
        st.layer_parts,
        lspec,
        z_override=z_ovr,
    )
    assert len(comps_ovr) == 1
    assert _g_k_neighbors(
        {("limbs_back", 2, 2)},
        {("limbs_front", 2, 2)},
        1,
        4,
        st.layer_colors,
        st.layer_parts,
        lspec,
        z_override=z_ovr,
    ) is True

    # Verify _has_direct_g_k_seam uses st.layer_z_override
    st_seam = inherit_m2_state(st, "master", lspec)
    st_seam.layer_z_override = None
    assert _has_direct_g_k_seam(st_seam, lspec, 1, 4, lspec.segments["seg_back"], lspec.segments["seg_front"]) is False
    st_seam.layer_z_override = z_ovr
    assert _has_direct_g_k_seam(st_seam, lspec, 1, 4, lspec.segments["seg_back"], lspec.segments["seg_front"]) is True

    # Verify qa.py:2909-2962 check_receding_limb_contrast uses effective Z (fallback fg vs bg layer check)
    # Use non-mirrored part names so fallback path in check_receding_limb_contrast (lines 2947-2983) runs
    ws2 = tmp_path / "contrast_ws"
    ws2.mkdir(parents=True, exist_ok=True)
    (ws2 / ".git").mkdir(exist_ok=True)
    flat_pal = [(20, 20, 30), (130, 130, 130), (131, 131, 131)]  # colors 1 & 2 have |dL*| < 3.0
    c2 = np.full((6, 6), -1, dtype=np.int16)
    p2 = np.full((6, 6), -1, dtype=np.int16)
    s2 = np.full((6, 6), -1, dtype=np.int16)
    c2[1:5, 1:5] = 0
    p2[1:5, 1:5] = 0
    s2[1:5, 1:5] = 0
    c2[2:4, 0:2] = 1
    p2[2:4, 0:2] = 1
    s2[2:4, 0:2] = 1
    c2[2:4, 1:3] = 2
    p2[2:4, 1:3] = 2
    s2[2:4, 1:3] = 2
    Grid(c2.astype(np.int32), flat_pal).save(str(ws2 / "master.pgrid"))
    save_parts_grid(str(ws2 / "master.parts"), p2, ["core", "limb_a", "limb_b"])
    (ws2 / "anatomy.json").write_text(
        json.dumps(
            {
                "schema": "pixelsmith-anatomy/1",
                "master": "master.pgrid",
                "parts_grid": "master.parts",
                "handedness": "character",
                "groups": {},
                "parts": {
                    "core": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
                    "limb_a": {"parent": "core", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4},
                    "limb_b": {"parent": "core", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4},
                },
                "joints": {
                    "ja": {"child": "limb_a", "connectivity": 4, "min_contact_edges": 1},
                    "jb": {"child": "limb_b", "connectivity": 4, "min_contact_edges": 1},
                },
                "overlaps": [],
                "separations": [],
                "occlusions": [],
                "cavities": [],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    save_segments_grid(str(ws2 / "master.segments"), s2, ["seg_core", "seg_a", "seg_b"])
    (ws2 / "layers.json").write_text(
        json.dumps(
            {
                "schema": "pixelsmith-layers/1",
                "anatomy": "anatomy.json",
                "flip_x_policy": "forbidden",
                "segments_grid": "master.segments",
                "layers": [
                    {"id": "back_limb", "name": "Back Limb", "z": 10, "visible": True, "opacity": 255},
                    {"id": "body_l", "name": "Body", "z": 20, "visible": True, "opacity": 255},
                    {"id": "front_limb", "name": "Front Limb", "z": 30, "visible": True, "opacity": 255},
                ],
                "segments": {
                    "seg_core": {"part": "core", "layer": "body_l", "mirror_segment": None},
                    "seg_a": {"part": "limb_a", "layer": "back_limb", "mirror_segment": None},
                    "seg_b": {"part": "limb_b", "layer": "front_limb", "mirror_segment": None},
                },
                "underpaint_contracts": [],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    ls2 = load_layers(str(ws2 / "layers.json"), workspace_root=ws2)
    st_c = init_m2_frame0(ls2)
    f_static = check_receding_limb_contrast(
        st_c.grid, anatomy_spec=ls2.anatomy_spec, layers_spec=ls2, m2_state=st_c, frame_id="f0"
    )
    assert any(f["code"] == "receding-limb-contrast-flat" for f in f_static)
    st_c.layer_z_override = {"back_limb": 40}
    st_c.recompute_composite(ls2)
    f_crossed = check_receding_limb_contrast(
        st_c.grid, anatomy_spec=ls2.anatomy_spec, layers_spec=ls2, m2_state=st_c, frame_id="f1"
    )
    assert f_crossed == []

    # Also check mirrored limb path in check_receding_limb_contrast (qa.py:2909-2920):
    # back_arm (z=10) at x=0 and front_arm (z=30) at x=2 (2px apart, flat palette):
    # - When ez_a != ez_b (10 != 30), dilate(..., 2) marks them related -> warns
    # - When ez_a == ez_b (z_override={"limbs_back": 30}), dilate(..., 1) is used -> not related -> 0 warnings
    ws_mir = tmp_path / "mir_contrast"
    ws_mir.mkdir(parents=True, exist_ok=True)
    (ws_mir / ".git").mkdir(exist_ok=True)
    c_m = np.full((6, 6), -1, dtype=np.int16)
    p_m = np.full((6, 6), -1, dtype=np.int16)
    s_m = np.full((6, 6), -1, dtype=np.int16)
    c_m[1:5, 3:5] = 0
    p_m[1:5, 3:5] = 0
    s_m[1:5, 3:5] = 0
    c_m[2:4, 0] = 1
    p_m[2:4, 0] = 1
    s_m[2:4, 0] = 1
    c_m[2:4, 2] = 2
    p_m[2:4, 2] = 2
    s_m[2:4, 2] = 2
    Grid(c_m.astype(np.int32), flat_pal).save(str(ws_mir / "master.pgrid"))
    save_parts_grid(str(ws_mir / "master.parts"), p_m, ["torso", "back_arm", "front_arm"])
    (ws_mir / "anatomy.json").write_text(
        json.dumps(
            {
                "schema": "pixelsmith-anatomy/1",
                "master": "master.pgrid",
                "parts_grid": "master.parts",
                "handedness": "character",
                "groups": {},
                "parts": {
                    "torso": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
                    "back_arm": {"parent": "torso", "mirror_of": "front_arm", "is_attachment_unit": True, "topology": "single", "connectivity": 4},
                    "front_arm": {"parent": "torso", "mirror_of": "back_arm", "is_attachment_unit": True, "topology": "single", "connectivity": 4},
                },
                "joints": {
                    "jb": {"child": "back_arm", "connectivity": 4, "min_contact_edges": 1},
                    "jf": {"child": "front_arm", "connectivity": 4, "min_contact_edges": 1},
                },
                "overlaps": [],
                "separations": [],
                "occlusions": [],
                "cavities": [],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    save_segments_grid(str(ws_mir / "master.segments"), s_m, ["seg_torso", "seg_back", "seg_front"])
    (ws_mir / "layers.json").write_text(
        json.dumps(
            {
                "schema": "pixelsmith-layers/1",
                "anatomy": "anatomy.json",
                "flip_x_policy": "forbidden",
                "segments_grid": "master.segments",
                "layers": [
                    {"id": "limbs_back", "name": "Back Limb", "z": 10, "visible": True, "opacity": 255},
                    {"id": "body_l", "name": "Body", "z": 20, "visible": True, "opacity": 255},
                    {"id": "limbs_front", "name": "Front Limb", "z": 30, "visible": True, "opacity": 255},
                ],
                "segments": {
                    "seg_torso": {"part": "torso", "layer": "body_l", "mirror_segment": None},
                    "seg_back": {"part": "back_arm", "layer": "limbs_back", "mirror_segment": None},
                    "seg_front": {"part": "front_arm", "layer": "limbs_front", "mirror_segment": None},
                },
                "underpaint_contracts": [],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    ls_mir = load_layers(str(ws_mir / "layers.json"), workspace_root=ws_mir)
    st_mir = init_m2_frame0(ls_mir)
    assert any(
        f["code"] == "receding-limb-contrast-flat"
        for f in check_receding_limb_contrast(st_mir.grid, anatomy_spec=ls_mir.anatomy_spec, layers_spec=ls_mir, m2_state=st_mir, frame_id="m0")
    )
    st_mir.layer_z_override = {"limbs_back": 30}
    st_mir.recompute_composite(ls_mir)
    assert (
        check_receding_limb_contrast(st_mir.grid, anatomy_spec=ls_mir.anatomy_spec, layers_spec=ls_mir, m2_state=st_mir, frame_id="m1")
        == []
    )

    # Verify genuine UNDERPAINT_REVEAL still triggers when an upper layer moves laterally out of the way
    ws_rev = _copy_player_rigged_ws(tmp_path, "genuine_reveal")
    ad = ws_rev / "anims" / "rev"
    ad.mkdir(parents=True)
    (ad / "f1.patch").write_text("move_part front_arm by 0,-10 --self-only\n", encoding="utf-8")
    (ad / "spec.json").write_text(
        json.dumps(
            {
                "name": "rev",
                "master": "../../master.pgrid",
                "anatomy": "../../anatomy.json",
                "layers": "../../layers.json",
                "loop": False,
                "frames": [
                    {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
                    {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100, "kind": "key"},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    sp_rev = anim_mod.load_spec(str(ad / "spec.json"), workspace_root=str(ws_rev))
    fr_rev, _ = anim_mod.resolve_frames_with_trace(sp_rev)
    assert int((fr_rev[1].lineage.lineage_class == LINEAGE_UNDERPAINT_REVEAL).sum()) > 0

    # Verify motion_ops pipeline honors FrameSpec.layer_z_override (override_patch + layer_z_override)
    ws_mo = _copy_player_rigged_ws(tmp_path, "motion_zcross")
    ad_mo = ws_mo / "anims" / "mo_z"
    ad_mo.mkdir(parents=True)
    (ad_mo / "f1.patch").write_text("move_part scarf by 16,0 --self-only\n", encoding="utf-8")
    (ad_mo / "ov.patch").write_text("# empty pass-3 override\n", encoding="utf-8")
    (ad_mo / "spec.json").write_text(
        json.dumps(
            {
                "name": "mo_z",
                "master": "../../master.pgrid",
                "anatomy": "../../anatomy.json",
                "layers": "../../layers.json",
                "loop": False,
                "frames": [
                    {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
                    {
                        "id": "f1",
                        "base": "f0",
                        "patch": "f1.patch",
                        "override_patch": "ov.patch",
                        "layer_z_override": {"bg_scarf_arm": 40},
                        "duration_ms": 100,
                        "kind": "key",
                    },
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    sp_mo = anim_mod.load_spec(str(ad_mo / "spec.json"), workspace_root=str(ws_mo))
    fr_mo, ops_mo = anim_mod.resolve_frames_with_trace(sp_mo)
    qa_mo = evaluate_anim_qa(sp_mo, fr_mo, op_table=ops_mo)
    assert qa_mo["tier1_invariants"]["state"] == "PASS"
    bg_i = sp_mo.layers_spec.layers_by_id["bg_scarf_arm"].index
    m_bg_top = fr_mo[1].m2_state.stack.top_layer_idx == bg_i
    assert int((fr_mo[1].lineage.lineage_class[m_bg_top] == LINEAGE_UNDERPAINT_REVEAL).sum()) == 0


# ---------------------------------------------------------------------------
# 2. Aseprite Tie-Breaking (li + cz, cz, li) & Linked Cel z_index
# ---------------------------------------------------------------------------


def test_aseprite_z_index_tie_breaking_and_linked_cel_z_index(tmp_path: Path):
    """Both read_aseprite_rgba and read_aseprite obey (li + cz, cz, li) ties and linked cel z_index."""
    pal = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    pal_chunk = _pack_palette_chunk(pal)

    # Include a group layer at raw index 0 so image layers have raw indices 1, 2, 3
    grp = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", LAYER_FLAG_VISIBLE | LAYER_FLAG_EDITABLE, LAYER_TYPE_GROUP, 0, 0, 0, 0, 255, b"\x00\x00\x00")
        + _pack_string("grp"),
    )
    l1 = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", LAYER_FLAG_VISIBLE | LAYER_FLAG_EDITABLE, LAYER_TYPE_IMAGE, 1, 0, 0, 0, 255, b"\x00\x00\x00")
        + _pack_string("L1"),
    )
    l2 = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", LAYER_FLAG_VISIBLE | LAYER_FLAG_EDITABLE, LAYER_TYPE_IMAGE, 1, 0, 0, 0, 255, b"\x00\x00\x00")
        + _pack_string("L2"),
    )
    l3 = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", LAYER_FLAG_VISIBLE | LAYER_FLAG_EDITABLE, LAYER_TYPE_IMAGE, 1, 0, 0, 0, 255, b"\x00\x00\x00")
        + _pack_string("L3"),
    )

    # Frame 0 cels (8-bit indexed: 1=red, 2=green, 3=blue, 0=transparent):
    # - L1 (raw idx=1) at (0..1, 0..1) with cz=+1 -> (1+1, +1, 1) = (2, +1, 1)
    # - L2 (raw idx=2) at (1..2, 1..2) with cz=0  -> (2+0,  0, 2) = (2,  0, 2)
    # - L3 (raw idx=3) at (1..2, 1..2) with cz=-1 -> (3-1, -1, 3) = (2, -1, 3)
    # All three collide at (li + cz) == 2!
    # Aseprite 1.3.x order: L3 (cz=-1) < L2 (cz=0) < L1 (cz=+1), so:
    #   (1,1) -> L1 wins (palette index 0 = red)
    #   (2,2) -> L2 wins over L3 (palette index 1 = green)
    px_l1 = bytes([1, 1, 1, 1])
    px_l2 = bytes([2, 2, 2, 2])
    px_l3 = bytes([3, 3, 3, 3])
    c0_l1 = _pack_chunk(CHUNK_CEL, struct.pack("<HhhBHh5sHH", 1, 0, 0, 255, CEL_TYPE_COMPRESSED, +1, b"\x00" * 5, 2, 2) + zlib.compress(px_l1))
    c0_l2 = _pack_chunk(CHUNK_CEL, struct.pack("<HhhBHh5sHH", 2, 1, 1, 255, CEL_TYPE_COMPRESSED, 0, b"\x00" * 5, 2, 2) + zlib.compress(px_l2))
    c0_l3 = _pack_chunk(CHUNK_CEL, struct.pack("<HhhBHh5sHH", 3, 1, 1, 255, CEL_TYPE_COMPRESSED, -1, b"\x00" * 5, 2, 2) + zlib.compress(px_l3))

    # Frame 1: ALL three layers use CEL_TYPE_LINKED pointing to frame 0, with Frame 1's OWN z_index:
    # - L1 (raw idx=1) linked to f0 with cz=-1 -> (0, -1, 1)
    # - L2 (raw idx=2) linked to f0 with cz=0  -> (2,  0, 2)
    # - L3 (raw idx=3) linked to f0 with cz=+2 -> (5, +2, 3)
    # Order flips to L1 < L2 < L3:
    #   (1,1) -> L3 wins (palette index 2 = blue)
    #   (2,2) -> L3 wins (palette index 2 = blue)
    #   (0,0) -> L1 (palette index 0 = red)
    c1_l1 = _pack_chunk(CHUNK_CEL, struct.pack("<HhhBHh5sH", 1, 0, 0, 255, CEL_TYPE_LINKED, -1, b"\x00" * 5, 0))
    c1_l2 = _pack_chunk(CHUNK_CEL, struct.pack("<HhhBHh5sH", 2, 1, 1, 255, CEL_TYPE_LINKED, 0, b"\x00" * 5, 0))
    c1_l3 = _pack_chunk(CHUNK_CEL, struct.pack("<HhhBHh5sH", 3, 1, 1, 255, CEL_TYPE_LINKED, +2, b"\x00" * 5, 0))

    ase_p = tmp_path / "tie_linked.aseprite"
    ase_p.write_bytes(
        _build_custom_ase(
            width=4,
            height=4,
            color_depth=8,
            n_frames=2,
            num_colors=4,
            frame_chunks=[[pal_chunk, grp, l1, l2, l3, c0_l1, c0_l2, c0_l3], [c1_l1, c1_l2, c1_l3]],
        )
    )

    doc_idx = read_aseprite(ase_p, flatten_groups=True)
    doc_rgba = read_aseprite_rgba(ase_p, flatten_groups=True)

    # Frame 0 expected composite: L1 at (0..1, 0..1) = 0, L2 at (2,2) = 1
    assert int(doc_idx.composite_grids[0].data[1, 1]) == 0
    assert int(doc_idx.composite_grids[0].data[2, 2]) == 1
    assert int(doc_idx.composite_grids[0].data[0, 0]) == 0

    # Frame 1 expected composite (linked cels using Frame 1 z_index!): L3 at (1..2, 1..2) = 2, L1 at (0,0) = 0
    assert int(doc_idx.composite_grids[1].data[1, 1]) == 2
    assert int(doc_idx.composite_grids[1].data[2, 2]) == 2
    assert int(doc_idx.composite_grids[1].data[0, 0]) == 0

    for fi in range(2):
        assert _rgba_diff_arr(doc_rgba.composite_rgba[fi], doc_idx.composite_grids[fi].to_image(1)) == 0

    # Also test encode_aseprite_layers_bytes(..., cel_z_indices=...) with colliding sums across both readers
    arr0 = np.full((4, 4), TRANSPARENT, dtype=np.int16)
    arr0[0:2, 0:2] = 0
    arr1 = np.full((4, 4), TRANSPARENT, dtype=np.int16)
    arr1[1:3, 1:3] = 1
    arr2 = np.full((4, 4), TRANSPARENT, dtype=np.int16)
    arr2[1:3, 1:3] = 2
    raw_enc = encode_aseprite_layers_bytes(
        width=4,
        height=4,
        palette=pal,
        layer_defs=[("A", True), ("B", True), ("C", True)],
        layer_frame_arrays=[[arr0, arr1, arr2], [arr0, arr1, arr2]],
        frame_durations_ms=[100, 100],
        cel_z_indices=[[1, 0, -1], [-1, 0, 1]],
    )
    enc_p = tmp_path / "encoded_ties.aseprite"
    enc_p.write_bytes(raw_enc)
    enc_idx = read_aseprite(enc_p)
    enc_rgba = read_aseprite_rgba(enc_p)
    assert int(enc_idx.composite_grids[0].data[1, 1]) == 0
    assert int(enc_idx.composite_grids[0].data[2, 2]) == 1
    assert int(enc_idx.composite_grids[1].data[1, 1]) == 2
    for fi in range(2):
        assert _rgba_diff_arr(enc_rgba.composite_rgba[fi], enc_idx.composite_grids[fi].to_image(1)) == 0

    # Also verify 32-bit RGBA Aseprite with ties + linked cel z_index across both readers
    rgba_l1 = bytes([255, 0, 0, 255] * 4)
    rgba_l2 = bytes([0, 255, 0, 255] * 4)
    rgba_l3 = bytes([0, 0, 255, 255] * 4)
    r0_1 = _pack_chunk(CHUNK_CEL, struct.pack("<HhhBHh5sHH", 1, 0, 0, 255, CEL_TYPE_COMPRESSED, +1, b"\x00" * 5, 2, 2) + zlib.compress(rgba_l1))
    r0_2 = _pack_chunk(CHUNK_CEL, struct.pack("<HhhBHh5sHH", 2, 1, 1, 255, CEL_TYPE_COMPRESSED, 0, b"\x00" * 5, 2, 2) + zlib.compress(rgba_l2))
    r0_3 = _pack_chunk(CHUNK_CEL, struct.pack("<HhhBHh5sHH", 3, 1, 1, 255, CEL_TYPE_COMPRESSED, -1, b"\x00" * 5, 2, 2) + zlib.compress(rgba_l3))
    ase_32 = tmp_path / "tie_linked_32.aseprite"
    ase_32.write_bytes(
        _build_custom_ase(
            width=4,
            height=4,
            color_depth=32,
            n_frames=2,
            num_colors=0,
            frame_chunks=[[grp, l1, l2, l3, r0_1, r0_2, r0_3], [c1_l1, c1_l2, c1_l3]],
        )
    )
    d32_idx = read_aseprite(ase_32, flatten_groups=True)
    d32_rgba = read_aseprite_rgba(ase_32, flatten_groups=True)
    assert tuple(d32_rgba.composite_rgba[0][1, 1].tolist()) == (255, 0, 0, 255)
    assert tuple(d32_rgba.composite_rgba[0][2, 2].tolist()) == (0, 255, 0, 255)
    assert tuple(d32_rgba.composite_rgba[1][1, 1].tolist()) == (0, 0, 255, 255)
    for fi in range(2):
        assert _rgba_diff_arr(d32_rgba.composite_rgba[fi], d32_idx.composite_grids[fi].to_image(1)) == 0


# ---------------------------------------------------------------------------
# 3. inherit_m2_state Preserves layer_z_override
# ---------------------------------------------------------------------------


def test_inherit_m2_state_preserves_layer_z_override(tmp_path: Path):
    ws = _copy_player_rigged_ws(tmp_path, "inh_ws")
    lspec = load_layers(str(ws / "layers.json"), workspace_root=ws)
    st0 = init_m2_frame0(lspec)
    # Apply override where body (base z=20) moves above fg_weapon_arm (base z=30)
    st_ovr = inherit_m2_state(st0, "master", lspec)
    assert st_ovr.layer_z_override is None
    st_ovr.layer_z_override = {"body": 40}
    st_ovr.recompute_composite(lspec)

    inh = inherit_m2_state(st_ovr, "f1", lspec)
    assert inh.layer_z_override == {"body": 40}
    assert inh.layer_z_override is not st_ovr.layer_z_override
    overlap = (st0.layer_colors["body"] >= 0) & (st0.layer_colors["fg_weapon_arm"] >= 0)
    assert overlap.any()
    body_idx = lspec.layers_by_id["body"].index
    assert bool((inh.stack.top_layer_idx[overlap] == body_idx).all())
    np.testing.assert_array_equal(inh.grid.data[overlap], inh.layer_colors["body"][overlap])


# ---------------------------------------------------------------------------
# 4. Negative Validation on Manifest z_order and FrameSpec.layer_z_override
# ---------------------------------------------------------------------------


def test_manifest_and_spec_reject_invalid_z_order_keys_or_types(tmp_path: Path):
    # A. Manifest validation negative tests
    ws = _copy_player_rigged_ws(tmp_path, "neg_ws")
    sp_p = ws / "anims" / "static" / "spec.json"
    sp_p.parent.mkdir(parents=True)
    sp_p.write_text(
        json.dumps(
            {
                "name": "static_m2",
                "master": "../../master.pgrid",
                "anatomy": "../../anatomy.json",
                "layers": "../../layers.json",
                "loop": False,
                "frames": [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    sp = anim_mod.load_spec(str(sp_p), workspace_root=str(ws))
    frames = anim_mod.resolve_frames(sp)
    base_manifest = build_manifest_dict(sp, frames)

    # Missing layer ID in z_order
    m_missing = json.loads(json.dumps(base_manifest))
    m_missing["frames"][0]["z_order"] = ["bg_scarf_arm", "body"]
    with pytest.raises(SpecError) as exc_m:
        validate_manifest_dict(m_missing)
    assert exc_m.value.code == "invalid-spec-field"

    # Unknown layer ID in z_order
    m_unknown = json.loads(json.dumps(base_manifest))
    m_unknown["frames"][0]["z_order"] = ["bg_scarf_arm", "body", "ghost_layer"]
    with pytest.raises(SpecError) as exc_u:
        validate_manifest_dict(m_unknown)
    assert exc_u.value.code == "invalid-spec-field"

    # Duplicate layer ID in z_order
    m_dup = json.loads(json.dumps(base_manifest))
    m_dup["frames"][0]["z_order"] = ["bg_scarf_arm", "body", "body"]
    with pytest.raises(SpecError) as exc_d:
        validate_manifest_dict(m_dup)
    assert exc_d.value.code == "invalid-spec-field"

    # Non-list / non-str z_order
    m_type = json.loads(json.dumps(base_manifest))
    m_type["frames"][0]["z_order"] = {"bg_scarf_arm": 10}
    with pytest.raises(SpecError) as exc_t:
        validate_manifest_dict(m_type)
    assert exc_t.value.code == "invalid-spec-field"

    # verify_frame_rgba_equivalence rejects bad z_order
    import io

    def _png(g: Grid) -> bytes:
        b = io.BytesIO()
        g.to_image(1).save(b, format="PNG")
        return b.getvalue()

    st0 = frames[0].m2_state
    layer_pngs = {
        ld.id: _png(Grid(st0.layer_colors[ld.id], frames[0].grid.palette))
        for ld in sp.layers_spec.layers
    }
    with pytest.raises(SpecError) as exc_eq:
        verify_frame_rgba_equivalence(
            frames[0].grid.width,
            frames[0].grid.height,
            base_manifest["layers"],
            _png(frames[0].grid),
            layer_pngs,
            frame_index=0,
            z_order=["bg_scarf_arm", "body"],
        )
    assert exc_eq.value.code == "invalid-spec-field"

    # B. Spec validation negative tests (unknown layer ID, bool-as-int, non-M2)
    def _expect_spec_err(raw_spec: Dict[str, Any], name: str) -> None:
        bad_p = ws / "anims" / "static" / name
        bad_p.write_text(json.dumps(raw_spec, indent=2), encoding="utf-8")
        with pytest.raises(SpecError) as exc:
            anim_mod.load_spec(str(bad_p), workspace_root=str(ws))
        assert exc.value.code == "invalid-spec-field"

    base_spec_raw = json.loads(sp_p.read_text(encoding="utf-8"))

    # Unknown layer ID
    s_unk = json.loads(json.dumps(base_spec_raw))
    s_unk["frames"][0]["layer_z_override"] = {"no_such_layer": 40}
    _expect_spec_err(s_unk, "bad_unk.json")

    # Boolean value (bool is subclass of int in Python; must reject!)
    s_bool = json.loads(json.dumps(base_spec_raw))
    s_bool["frames"][0]["layer_z_override"] = {"bg_scarf_arm": True}
    _expect_spec_err(s_bool, "bad_bool.json")

    # Float / string value
    s_float = json.loads(json.dumps(base_spec_raw))
    s_float["frames"][0]["layer_z_override"] = {"bg_scarf_arm": 40.5}
    _expect_spec_err(s_float, "bad_float.json")

    # Non-dict value
    s_list = json.loads(json.dumps(base_spec_raw))
    s_list["frames"][0]["layer_z_override"] = ["bg_scarf_arm"]
    _expect_spec_err(s_list, "bad_list.json")

    # Non-M2 flat spec
    flat_ws = tmp_path / "flat_neg"
    flat_ws.mkdir(parents=True)
    (flat_ws / ".git").mkdir(exist_ok=True)
    Grid(np.zeros((4, 4), dtype=np.int32), PALETTE).save(str(flat_ws / "master.pgrid"))
    flat_sp = flat_ws / "spec.json"
    flat_sp.write_text(
        json.dumps(
            {
                "name": "flat_bad",
                "master": "master.pgrid",
                "frames": [{"id": "f0", "base": "master", "layer_z_override": {"body": 10}, "duration_ms": 100, "kind": "key"}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    with pytest.raises(SpecError) as exc_flat:
        anim_mod.load_spec(str(flat_sp), workspace_root=str(flat_ws))
    assert exc_flat.value.code == "invalid-spec-field"

    # Non-M2 M1 anatomy-only spec
    m1_sp = ws / "anims" / "static" / "bad_m1.json"
    m1_sp.write_text(
        json.dumps(
            {
                "name": "m1_bad",
                "master": "../../master.pgrid",
                "anatomy": "../../anatomy.json",
                "frames": [{"id": "f0", "base": "master", "layer_z_override": {"body": 10}, "duration_ms": 100, "kind": "key"}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    with pytest.raises(SpecError) as exc_m1:
        anim_mod.load_spec(str(m1_sp), workspace_root=str(ws))
    assert exc_m1.value.code == "invalid-spec-field"


# ---------------------------------------------------------------------------
# 5. Static Z-Order Backward Compatibility (No z_order key, cel_z_index == 0)
# ---------------------------------------------------------------------------


def test_static_z_order_omits_z_order_field_backward_compatible(tmp_path: Path):
    spec_p = PLAYER_RIGGED / "anims" / "sword_slash" / "spec.json"
    out_dir = tmp_path / "static_out"
    summary, spec, frames, _ = anim_mod.build_with_resolved(
        str(spec_p),
        out_dir=str(out_dir),
        aseprite=True,
    )
    manifest_p = Path(summary["files"]["manifest"])
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    for fobj in manifest["frames"]:
        assert "z_order" not in fobj

    assert verify_standalone_manifest(manifest_p, workspace_root=out_dir)["rgba_diff_px"] == 0

    ase_bytes = Path(summary["files"]["aseprite"]).read_bytes()
    cel_zs = _extract_cel_z_indices(ase_bytes)
    assert len(cel_zs) == len(frames)
    for frame_cels in cel_zs:
        assert frame_cels
        for _li, cz in frame_cels:
            assert cz == 0

    doc_rgba = read_aseprite_rgba(summary["files"]["aseprite"])
    doc_idx = read_aseprite(summary["files"]["aseprite"])
    for fi, rf in enumerate(frames):
        assert _rgba_diff_arr(doc_rgba.composite_rgba[fi], rf.grid.to_image(1)) == 0
        np.testing.assert_array_equal(doc_idx.composite_grids[fi].data, rf.grid.data)


# ---------------------------------------------------------------------------
# 6. Regression Tests: Empty {} Reset, UNDERPAINT_REVEAL Ref-Z, Equal-Z Ties
# ---------------------------------------------------------------------------


def test_empty_layer_z_override_resets_inherited_override_across_all_pipelines(tmp_path: Path):
    """Important #1 & Issue #2: f1 override -> f2 base='f1' with {} clears back to None across M2, motion_ops, and replay."""
    # A. Non-motion M2 pipeline (_resolve_frames_m2 + verify_isolated_layer_replay + build/manifest/aseprite)
    ws = _copy_player_rigged_ws(tmp_path, "reset_m2")
    anim_dir = ws / "anims" / "zreset"
    anim_dir.mkdir(parents=True)
    (anim_dir / "f1.patch").write_text("move_part scarf by 16,0 --self-only\n", encoding="utf-8")
    spec_obj = {
        "name": "zreset",
        "master": "../../master.pgrid",
        "anatomy": "../../anatomy.json",
        "layers": "../../layers.json",
        "loop": False,
        "anchor": "bottom",
        "ppu": 32,
        "pivot": "bottom",
        "style": "sketch",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
            {
                "id": "f1",
                "base": "f0",
                "patch": "f1.patch",
                "layer_z_override": {"bg_scarf_arm": 50},
                "duration_ms": 100,
                "kind": "key",
            },
            {
                "id": "f2",
                "base": "f1",
                "layer_z_override": {},
                "duration_ms": 100,
                "kind": "key",
            },
        ],
    }
    sp_p = anim_dir / "spec.json"
    sp_p.write_text(json.dumps(spec_obj, indent=2), encoding="utf-8")

    out_dir = ws / "out_zreset"
    summary, spec, frames, _ = anim_mod.build_with_resolved(
        str(sp_p),
        out_dir=str(out_dir),
        workspace_root=str(ws),
        trace_enabled=True,
        aseprite=True,
    )
    rf0, rf1, rf2 = frames
    lspec = spec.layers_spec
    assert lspec is not None
    assert rf1.m2_state.layer_z_override == {"bg_scarf_arm": 50}
    assert rf2.m2_state.layer_z_override is None

    # f2 composite matches static Z (higher base Z body/fg_weapon_arm win on overlap)
    expected_static_f2 = compute_composite_stack(
        rf2.m2_state.layer_colors, rf2.m2_state.layer_parts, lspec, z_override=None
    )
    np.testing.assert_array_equal(rf2.grid.data, expected_static_f2.comp_color)
    assert not np.array_equal(rf2.grid.data, rf1.grid.data)

    # Tier-1 QA passes with 0 layer-composite-mismatch and manifest/aseprite stay static on f2
    vp = json.loads((ws / "visual_plan.json").read_text(encoding="utf-8"))
    _, op_table = anim_mod.resolve_frames_with_trace(spec)
    qa_rep = evaluate_anim_qa(spec, frames, op_table=op_table, visual_plan=vp)
    assert qa_rep["tier1_invariants"]["state"] == "PASS"
    assert not any(f.get("code") == "layer-composite-mismatch" for f in qa_rep["findings"])

    manifest = json.loads(Path(summary["files"]["manifest"]).read_text(encoding="utf-8"))
    assert "z_order" not in manifest["frames"][0]
    assert manifest["frames"][1]["z_order"] == ["body", "fg_weapon_arm", "bg_scarf_arm"]
    assert "z_order" not in manifest["frames"][2]

    cel_zs = _extract_cel_z_indices(Path(summary["files"]["aseprite"]).read_bytes())
    assert all(cz == 0 for _li, cz in cel_zs[2])

    # Non-motion --hide-layer replay clears f2 override back to None and matches static composite
    iso_states, replay_findings = verify_isolated_layer_replay(spec, frames, hide_layers=["fg_weapon_arm"])
    assert replay_findings == []
    assert iso_states[1].layer_z_override == {"bg_scarf_arm": 50}
    assert iso_states[2].layer_z_override is None
    expected_iso2 = compute_composite_stack(
        iso_states[2].layer_colors, iso_states[2].layer_parts, lspec, z_override=None
    )
    np.testing.assert_array_equal(iso_states[2].grid.data, expected_iso2.comp_color)

    # B. Motion pipeline (evaluate_motion_pipeline + override_patch): {} resets AND non-empty replaces when mold_spec is None
    ws_mo = _copy_player_rigged_ws(tmp_path, "reset_motion_ops")
    ad_mo = ws_mo / "anims" / "mo_reset"
    ad_mo.mkdir(parents=True)
    (ad_mo / "f1.patch").write_text("move_part scarf by 16,0 --self-only\n", encoding="utf-8")
    (ad_mo / "ov.patch").write_text("# empty pass-3 override\n", encoding="utf-8")
    sp_mo_p = ad_mo / "spec.json"
    sp_mo_p.write_text(
        json.dumps(
            {
                "name": "mo_reset",
                "master": "../../master.pgrid",
                "anatomy": "../../anatomy.json",
                "layers": "../../layers.json",
                "loop": False,
                "frames": [
                    {"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"},
                    {
                        "id": "f1",
                        "base": "f0",
                        "patch": "f1.patch",
                        "override_patch": "ov.patch",
                        "layer_z_override": {"bg_scarf_arm": 50},
                        "duration_ms": 100,
                        "kind": "key",
                    },
                    {
                        "id": "f2",
                        "base": "f1",
                        "layer_z_override": {"body": 45},
                        "duration_ms": 100,
                        "kind": "key",
                    },
                    {
                        "id": "f3",
                        "base": "f2",
                        "override_patch": "ov.patch",
                        "layer_z_override": {},
                        "duration_ms": 100,
                        "kind": "key",
                    },
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    sp_mo = anim_mod.load_spec(str(sp_mo_p), workspace_root=str(ws_mo))
    fr_mo, ops_mo = anim_mod.resolve_frames_with_trace(sp_mo)
    assert fr_mo[1].m2_state.layer_z_override == {"bg_scarf_arm": 50}
    # When mold_spec is None, f2 replaces inherited override rather than merging stale bg_scarf_arm
    assert fr_mo[2].m2_state.layer_z_override == {"body": 45}
    # f3 with {} clears back to None and recomputes static composite
    assert fr_mo[3].m2_state.layer_z_override is None
    exp_mo3 = compute_composite_stack(
        fr_mo[3].m2_state.layer_colors, fr_mo[3].m2_state.layer_parts, sp_mo.layers_spec, z_override=None
    )
    np.testing.assert_array_equal(fr_mo[3].grid.data, exp_mo3.comp_color)
    qa_mo = evaluate_anim_qa(sp_mo, fr_mo, op_table=ops_mo)
    assert qa_mo["tier1_invariants"]["state"] == "PASS"
    assert not any(f.get("code") == "layer-composite-mismatch" for f in qa_mo["findings"])

    iso_mo, rep_mo = verify_isolated_layer_replay(sp_mo, fr_mo, hide_layers=["fg_weapon_arm"])
    assert rep_mo == []
    assert iso_mo[2].layer_z_override == {"body": 45}
    assert iso_mo[3].layer_z_override is None


def test_compute_m2_composite_lineage_dynamic_z_reference_frame_comparison(tmp_path: Path):
    """Issue #1: UNDERPAINT_REVEAL compares cur_li vs ref_li in reference frame Z, not cur_z_by_idx[cur_li]."""
    from pixelsmith.provenance import PixelLineageLayer

    _ws, lspec = _make_micro_z_shield_ws(tmp_path, "refz_ws")
    # (a) limbs_back (z=10) behind body_l (z=20) on f0; both shift upward on cur (35 < 40) while body_l vacates (2, 2)
    f0_st = init_m2_frame0(lspec)
    f0_st.layer_colors["limbs_back"][2, 2] = 1
    f0_st.layer_parts["limbs_back"][2, 2] = 1
    f0_st.layer_segments["limbs_back"][2, 2] = lspec.segments["seg_back"].index
    f0_st.recompute_composite(lspec)

    cur_a = inherit_m2_state(f0_st, "f0", lspec)
    cur_a.layer_colors["body_l"][2, 2] = TRANSPARENT
    cur_a.layer_parts["body_l"][2, 2] = -1
    cur_a.layer_segments["body_l"][2, 2] = -1
    cur_a.layer_z_override = {"limbs_back": 35, "body_l": 40}
    cur_a.recompute_composite(lspec)

    llin_a = {
        ld.id: PixelLineageLayer.init_master(f0_st.layer_colors[ld.id], part_grid=f0_st.layer_parts[ld.id], layer_idx=ld.index)
        for ld in lspec.layers
    }
    llin_a["body_l"].op_id_grid[2, 2] = np.uint32(7)
    comp_a = compute_m2_composite_lineage(
        llin_a,
        cur_a.stack,
        lspec,
        f0_stack=f0_st.stack,
        z_override=cur_a.layer_z_override,
        ref_z_override=None,
    )
    assert int(comp_a.lineage_class[2, 2]) == LINEAGE_UNDERPAINT_REVEAL

    # (b) limbs_back starts IN FRONT of limbs_front on f0 (40 > 30, offset at (2, 1)), then moves onto (2, 2) at z=10 < 30
    f0_b = init_m2_frame0(lspec)
    f0_b.layer_colors["limbs_front"][2, 2] = 2
    f0_b.layer_parts["limbs_front"][2, 2] = 2
    f0_b.layer_segments["limbs_front"][2, 2] = lspec.segments["seg_front"].index
    f0_b.layer_colors["limbs_back"][2, 1] = 1
    f0_b.layer_parts["limbs_back"][2, 1] = 1
    f0_b.layer_segments["limbs_back"][2, 1] = lspec.segments["seg_back"].index
    f0_b.layer_z_override = {"limbs_back": 40}
    f0_b.recompute_composite(lspec)

    cur_b = inherit_m2_state(f0_b, "f0", lspec)
    # Clear body_l and limbs_front at (2, 2), displace limbs_back from (1, 2) onto (2, 2) at z=10
    for lid in ("body_l", "limbs_front"):
        cur_b.layer_colors[lid][2, 2] = TRANSPARENT
        cur_b.layer_parts[lid][2, 2] = -1
        cur_b.layer_segments[lid][2, 2] = -1
    cur_b.layer_colors["limbs_back"][2, 1] = TRANSPARENT
    cur_b.layer_parts["limbs_back"][2, 1] = -1
    cur_b.layer_colors["limbs_back"][2, 2] = 1
    cur_b.layer_parts["limbs_back"][2, 2] = 1
    cur_b.layer_z_override = {"limbs_back": 10}
    cur_b.recompute_composite(lspec)

    llin_b = {
        ld.id: PixelLineageLayer.init_master(f0_b.layer_colors[ld.id], part_grid=f0_b.layer_parts[ld.id], layer_idx=ld.index)
        for ld in lspec.layers
    }
    llin_b["limbs_back"].apply_move_cells([(1, 2)], 1, 0, op_id=8)
    comp_b = compute_m2_composite_lineage(
        llin_b,
        cur_b.stack,
        lspec,
        f0_stack=f0_b.stack,
        z_override=cur_b.layer_z_override,
        ref_z_override=f0_b.layer_z_override,
    )
    assert int(comp_b.lineage_class[2, 2]) != LINEAGE_UNDERPAINT_REVEAL


def test_shielding_predicates_equal_z_tie_breaking_matches_composite_stack(tmp_path: Path):
    """Issue #10: blocked_between, foreign_between, pair_contact_unshielded, and components_g_k tie-break by (_eff_z, index)."""
    _ws, lspec = _make_micro_z_shield_ws(tmp_path, "tie_shield")
    st = init_m2_frame0(lspec)
    # Place limbs_back (idx=0, base z=10) and limbs_front (idx=2, base z=30) overlapping body_l (idx=1, base z=20) at (2, 2)
    st.layer_colors["limbs_back"][2, 2] = 1
    st.layer_parts["limbs_back"][2, 2] = 1
    st.layer_segments["limbs_back"][2, 2] = lspec.segments["seg_back"].index
    st.layer_colors["limbs_front"][2, 2] = 2
    st.layer_parts["limbs_front"][2, 2] = 2
    st.layer_segments["limbs_front"][2, 2] = lspec.segments["seg_front"].index

    # Override limbs_back to tie body_l at z=20: (20, 0) < (20, 1) < (30, 2) -> body_l STILL sits strictly between!
    z_tie = {"limbs_back": 20}
    assert blocked_between(2, 2, 20, 30, 1, st.layer_colors, st.layer_parts, lspec, z_override=z_tie, idx1=0, idx2=2) is True
    assert foreign_between(2, 2, 20, 30, 1, 2, st.layer_colors, st.layer_parts, lspec, z_override=z_tie, idx_lo=0, idx_hi=2) is True
    assert pair_contact_unshielded("limbs_back", (2, 2), "limbs_front", (2, 2), 1, 2, 4, st.layer_colors, st.layer_parts, lspec, z_override=z_tie) is False
    comps_tie = components_g_k(
        [("limbs_back", 2, 2), ("limbs_front", 2, 2)],
        1,
        4,
        st.layer_colors,
        st.layer_parts,
        lspec,
        z_override=z_tie,
    )
    assert len(comps_tie) == 2

    # All three tied at z=20: (20, 0) < (20, 1) < (20, 2) -> body_l STILL sits strictly between!
    z_all20 = {"limbs_back": 20, "limbs_front": 20}
    assert pair_contact_unshielded("limbs_back", (2, 2), "limbs_front", (2, 2), 1, 2, 4, st.layer_colors, st.layer_parts, lspec, z_override=z_all20) is False
    assert len(components_g_k([("limbs_back", 2, 2), ("limbs_front", 2, 2)], 1, 4, st.layer_colors, st.layer_parts, lspec, z_override=z_all20)) == 2
