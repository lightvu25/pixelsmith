"""Task 9 tests: SKILL.md <= 110 lines, Mode 1/Mode 2 playbooks, VR-008 schematic, and 2 runnable Golden Recipes."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image

from conftest import ROOT
from pixelsmith.anatomy import check_no_approval_keys
from pixelsmith.anchors import load_anchors
from pixelsmith.anim import COMBAT_EVENTS_SCHEMA, load_spec, resolve_frames
from pixelsmith.aseprite_io import read_aseprite_rgba
from pixelsmith.body_lock import verify_body_lock
from pixelsmith.cli import main as cli_main
from pixelsmith.export_layers import verify_standalone_manifest
from pixelsmith.ground import compute_ground_pivot_norm_unity, evaluate_ground_plane
from pixelsmith.normal_map import verify_normal_map_parity
from pixelsmith.ref_intel import pick_visual_references
from pixelsmith.rig25d import draft_rig25d_animation, validate_rig25d

SKILL_DIR = ROOT / "skills" / "pixelsmith"
SKILL_MD = SKILL_DIR / "SKILL.md"
REFS_DIR = SKILL_DIR / "references"
VR008_PATH = REFS_DIR / "visual" / "Animation Principles" / "VR-008_punchy_vfx_and_ground_lock.png"
PURE_2D_DIR = ROOT / "examples" / "golden_pure_2d_slash"
HYBRID_DIR = ROOT / "examples" / "golden_hybrid_combat"


def _assert_zero_px_parity_on_built_out(
    out_dir: Path,
    *,
    name: str,
    expected_frames: int,
    expected_ground_y: int,
    expected_canvas_h: int,
    workspace_root: Path,
) -> dict:
    """Verify 0px split-VFX diff, 0px normal/body-normal parity, 0px .aseprite diff, and combat_events."""
    manifest_p = out_dir / "manifest.json"
    assert manifest_p.is_file(), f"missing {manifest_p}"
    man_rep = verify_standalone_manifest(manifest_p, workspace_root=workspace_root)
    assert man_rep["ok"] is True and man_rep["rgba_diff_px"] == 0

    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    assert manifest["pivot_norm_unity"] == [0.5, 0.0]
    assert len(manifest["frames"]) == expected_frames

    # 1. Exact 0px split-VFX composite equivalence (`vfx_back -> body -> vfx_front == canonical sheet`)
    canon_im = Image.open(out_dir / f"{name}.png").convert("RGBA")
    vb_im = Image.open(out_dir / f"{name}_vfx_back.png").convert("RGBA")
    bd_im = Image.open(out_dir / f"{name}_body.png").convert("RGBA")
    vf_im = Image.open(out_dir / f"{name}_vfx_front.png").convert("RGBA")
    comp_sv = Image.alpha_composite(Image.alpha_composite(vb_im, bd_im), vf_im)
    diff_sv = int((np.asarray(comp_sv, dtype=np.uint8) != np.asarray(canon_im, dtype=np.uint8)).any(axis=-1).sum())
    assert diff_sv == 0, f"split-VFX composite diff={diff_sv}px"

    # 2. Exact 0px normal sheet & body_normal sheet alpha parity
    norm_rgba = np.asarray(Image.open(out_dir / f"{name}_normal.png").convert("RGBA"), dtype=np.uint8)
    bnorm_rgba = np.asarray(Image.open(out_dir / f"{name}_body_normal.png").convert("RGBA"), dtype=np.uint8)
    assert verify_normal_map_parity(np.asarray(canon_im, dtype=np.uint8), norm_rgba, label="normal_sheet") == []
    assert verify_normal_map_parity(np.asarray(bd_im, dtype=np.uint8), bnorm_rgba, label="body_normal_sheet") == []

    # 3. Exact 0px .aseprite parity across all frames
    ase_p = out_dir / f"{name}.aseprite"
    assert ase_p.is_file(), f"missing {ase_p}"
    ase_doc = read_aseprite_rgba(ase_p)
    assert len(ase_doc.composite_rgba) == expected_frames
    for idx, ase_fr in enumerate(ase_doc.composite_rgba):
        flat_p = out_dir / "frames" / f"{name}_{idx:02d}.png"
        flat_rgba = np.asarray(Image.open(flat_p).convert("RGBA"), dtype=np.uint8)
        diff_ase = int((ase_fr != flat_rgba).any(axis=-1).sum())
        assert diff_ase == 0, f"frame {idx} .aseprite diff={diff_ase}px"

    # 4. Combat events JSON schema, floor pivot, and hit frames
    ce_p = out_dir / f"{name}_combat_events.json"
    assert ce_p.is_file(), f"missing {ce_p}"
    ce = json.loads(ce_p.read_text(encoding="utf-8"))
    check_no_approval_keys(ce)
    assert ce["schema"] == COMBAT_EVENTS_SCHEMA
    assert ce["ground_y"] == expected_ground_y
    assert ce["ground_pivot_norm_unity"] == compute_ground_pivot_norm_unity(expected_canvas_h, expected_ground_y)
    assert len(ce["hit_frames"]) >= 1
    assert len(ce["frames"]) == expected_frames
    return ce


def test_skill_md_v16_overhaul_line_budget_references_and_vr008():
    skill_text = SKILL_MD.read_text(encoding="utf-8")
    skill_lines = skill_text.splitlines()
    assert len(skill_lines) <= 110, f"SKILL.md exceeded 110 lines ({len(skill_lines)})"

    # Upfront Mode 1 / Mode 2 user question wording
    low = skill_text.lower()
    assert "ask the user" in low
    assert "mode 1" in low and "pure_2d" in skill_text
    assert "mode 2" in low and "hybrid_3d_2d" in skill_text

    # 4 mandatory legacy reference links + 3 new mode/VFX reference links
    required_refs = (
        "references/anatomy-and-layers.md",
        "references/visual-discipline.md",
        "references/visual-index.md",
        "references/natural-motion-and-taxonomy.md",
        "references/mode-pure-2d.md",
        "references/mode-hybrid-3d-2d.md",
        "references/vfx-impact-craft.md",
    )
    for ref in required_refs:
        assert ref in skill_text, f"SKILL.md missing required link {ref!r}"
        assert (SKILL_DIR / ref).is_file(), f"missing file {SKILL_DIR / ref}"

    # New v1.6.0 CLI commands & invariants in SKILL.md
    for token in (
        "backend detect",
        "lock-body",
        "beat-strip",
        "--split-vfx",
        "--combat-events",
        "ground_y",
    ):
        assert token in skill_text, f"SKILL.md missing {token!r}"

    # Binding Condition C2d (`own -` protocol) documented clearly in hybrid, VFX, and patch references
    for ref_name in ("mode-hybrid-3d-2d.md", "vfx-impact-craft.md", "patch-format.md"):
        doc = (REFS_DIR / ref_name).read_text(encoding="utf-8")
        assert "own -" in doc, f"{ref_name} missing 'own -' protocol"
        assert "layer detail_overlay" in doc and "own detail_overlay" in doc, f"{ref_name} missing detail_overlay own protocol"
        assert "part-not-on-layer" in doc, f"{ref_name} missing part-not-on-layer explanation"

    # Updated existing references cover new v1.6.0 features accurately
    patch_doc = (REFS_DIR / "patch-format.md").read_text(encoding="utf-8")
    for tok in ("@weapon_tip", "@ground_y", "vfx_trail", "vfx_impact_flash", "rim_flare", "vfx_shockwave", "vfx_sparks", "erode", "--allow-below-ground"):
        assert tok in patch_doc, f"patch-format.md missing {tok!r}"

    unity_doc = (REFS_DIR / "unity-export.md").read_text(encoding="utf-8")
    for tok in ("--split-vfx", "_body_normal.png", "--combat-events", "combat_events.json", "ground_pivot_norm_unity", "[0.5, 0.0]"):
        assert tok in unity_doc, f"unity-export.md missing {tok!r}"

    fm_doc = (REFS_DIR / "pixel-art-failure-modes.md").read_text(encoding="utf-8")
    for tok in ("ground-plane-penetration", "suite-ground-plane-mismatch", "locked-body-layer-mutated", "Sticker-like"):
        assert tok in fm_doc, f"pixel-art-failure-modes.md missing {tok!r}"

    # VR-008 schematic exists as valid PNG, is indexed in visual-index.md, and is discovered by ref pick
    assert VR008_PATH.is_file(), f"missing {VR008_PATH}"
    with Image.open(VR008_PATH) as im:
        assert im.size == (480, 270)
    vis_idx = (REFS_DIR / "visual-index.md").read_text(encoding="utf-8")
    assert "VR-008" in vis_idx
    assert "visual/Animation Principles/VR-008_punchy_vfx_and_ground_lock.png" in vis_idx
    picked = pick_visual_references(
        "punchy combat VFX ground_y floor lock split-vfx",
        index_path=REFS_DIR / "visual-index.md",
        max_results=3,
    )
    assert any(m["id"] == "VR-008" and m["redistribution"] == "Explicitly confirmed" for m in picked["matches"]), picked


def test_golden_recipes_hygiene_zero_committed_out_and_rig_valid(tmp_path: Path):
    for rdir in (PURE_2D_DIR, HYBRID_DIR):
        assert (rdir / "README.md").is_file(), f"missing README in {rdir}"
        assert (rdir / "anims" / "attack" / "spec.json").is_file(), f"missing spec.json in {rdir}"
        out_dirs = [p for p in rdir.rglob("out") if p.is_dir()]
        assert out_dirs == [], f"must not commit generated out/ directories: {out_dirs}"
        for jp in rdir.rglob("*.json"):
            check_no_approval_keys(json.loads(jp.read_text(encoding="utf-8")))

    # Unified rig.json validates cleanly with validate_rig25d and drafts cleanly via pure-Python fallback
    rig_p = HYBRID_DIR / "rig.json"
    assert rig_p.is_file()
    rig_raw = json.loads(rig_p.read_text(encoding="utf-8"))
    val = validate_rig25d(rig_raw)
    assert val["unreachable_count"] == 0
    assert val["canvas_size"] == [64, 64]
    assert rig_raw.get("ground_y") == 56
    assert isinstance(rig_raw.get("style_3d"), dict)
    assert any(att.get("shape") == "blade" for att in rig_raw.get("attachments", []))

    draft_out = tmp_path / "redraft_py25d"
    rep = draft_rig25d_animation(rig_p, action="attack", out_dir=draft_out, frames=12, normal_maps=True, backend="python_25d")
    assert Path(rep["spec"]).is_file()
    assert rep["ground_y"] == 56


def test_golden_pure_2d_slash_strict_build_beat_strip_and_deliver_gate(tmp_path: Path, capsys):
    ws = tmp_path / "golden_pure_2d_slash"
    shutil.copytree(PURE_2D_DIR, ws)
    spec_p = ws / "anims" / "attack" / "spec.json"

    # 1. Strict build with all v1.6.0 flags
    rc_build = cli_main([
        "anim", "build", str(spec_p),
        "--strict", "--normal-maps", "--aseprite", "--split-vfx", "--combat-events",
        "--workspace-root", str(ws),
    ])
    capsys.readouterr()
    assert rc_build == 0, "golden_pure_2d_slash must pass anim build --strict cleanly"

    # 2. Combat beat-strip with 0px ground penetration (inside trusted workspace_root)
    beat_p = ws / "pure2d_beat_strip.png"
    rc_beat = cli_main([
        "anim", "beat-strip", str(spec_p),
        "-o", str(beat_p),
        "--scale", "3",
        "--max-frames", "12",
        "--workspace-root", str(ws),
        "--json",
    ])
    beat_out = capsys.readouterr().out
    assert rc_beat == 0
    beat_meta = json.loads(beat_out)
    assert beat_meta["ground_y"] == 43
    assert beat_meta["penetration_frames"] == 0
    assert beat_p.is_file()

    # 3. Direct ground-plane & built-package parity assertions
    spec = load_spec(str(spec_p), workspace_root=str(ws))
    assert spec.pipeline_mode == "pure_2d"
    assert spec.ground_policy == "fixed_floor"
    frames = resolve_frames(spec)
    assert len(frames) == 12
    gy, gp_findings = evaluate_ground_plane(spec, frames)
    assert gy == 43 and gp_findings == []

    _assert_zero_px_parity_on_built_out(
        spec_p.parent / "out",
        name="golden_pure_2d_slash",
        expected_frames=12,
        expected_ground_y=43,
        expected_canvas_h=48,
        workspace_root=ws,
    )

    # 4. Definition-of-Done deliver gate (`T1=PASS`, `T2=PASS`, `T4=PENDING_HUMAN_REVIEW`)
    rc_gate = cli_main(["gate", str(spec_p), "--profile", "deliver", "--workspace-root", str(ws), "--json"])
    gate_out = capsys.readouterr().out
    assert rc_gate == 0, gate_out
    gate_rep = json.loads(gate_out)
    assert gate_rep["overall_passed"] is True
    assert gate_rep["exit_code"] == 0
    d0 = gate_rep["deliverables"][0]
    assert d0["tier1_state"] == "PASS"
    assert d0["tier2_state"] == "PASS"
    assert d0["manifest_verified"] is True
    assert d0["tier4_state"] == "PENDING_HUMAN_REVIEW"


def test_golden_hybrid_combat_locked_build_beat_strip_and_deliver_gate(tmp_path: Path, capsys):
    ws = tmp_path / "golden_hybrid_combat"
    shutil.copytree(HYBRID_DIR, ws)
    spec_p = ws / "anims" / "attack" / "spec.json"

    # 1. Build with normal maps, Aseprite, split-VFX, and combat events
    rc_build = cli_main([
        "anim", "build", str(spec_p),
        "--normal-maps", "--aseprite", "--split-vfx", "--combat-events",
        "--workspace-root", str(ws),
    ])
    capsys.readouterr()
    assert rc_build == 0

    # 2. Combat beat-strip with 0px ground penetration (inside trusted workspace_root)
    beat_p = ws / "hybrid_beat_strip.png"
    rc_beat = cli_main([
        "anim", "beat-strip", str(spec_p),
        "-o", str(beat_p),
        "--scale", "3",
        "--max-frames", "14",
        "--workspace-root", str(ws),
        "--json",
    ])
    beat_out = capsys.readouterr().out
    assert rc_beat == 0
    beat_meta = json.loads(beat_out)
    assert beat_meta["ground_y"] == 56
    assert beat_meta["penetration_frames"] == 0
    assert beat_p.is_file()

    # 3. Direct body-lock, anchors, ground-plane, and built-package parity assertions
    spec = load_spec(str(spec_p), workspace_root=str(ws))
    assert spec.pipeline_mode == "hybrid_3d_2d"
    assert spec.ground_policy == "fixed_floor"
    assert spec.body_lock is not None and len(spec.body_lock["locked_layers"]) >= 1
    anc = load_anchors(spec_p.parent / "anchors.json")
    assert anc["ground_y"] == 56 and len(anc["frames"]) == 14

    frames = resolve_frames(spec)
    assert len(frames) == 14
    assert verify_body_lock(spec, frames) == []
    gy, gp_findings = evaluate_ground_plane(spec, frames)
    assert gy == 56 and gp_findings == []

    ce = _assert_zero_px_parity_on_built_out(
        spec_p.parent / "out",
        name="golden_hybrid_combat",
        expected_frames=14,
        expected_ground_y=56,
        expected_canvas_h=64,
        workspace_root=ws,
    )
    assert 6 in ce["hit_frames"]

    # 4. Definition-of-Done deliver gate (`T1=PASS`, `T2=PASS`, `0` locked-body-layer-mutated)
    rc_gate = cli_main(["gate", str(spec_p), "--profile", "deliver", "--workspace-root", str(ws), "--json"])
    gate_out = capsys.readouterr().out
    assert rc_gate == 0, gate_out
    gate_rep = json.loads(gate_out)
    assert gate_rep["overall_passed"] is True
    assert gate_rep["exit_code"] == 0
    d0 = gate_rep["deliverables"][0]
    assert d0["tier1_state"] == "PASS"
    assert d0["tier2_state"] == "PASS"
    assert d0["manifest_verified"] is True
    assert d0["tier4_state"] == "PENDING_HUMAN_REVIEW"
    assert "locked-body-layer-mutated" not in d0["codes"]
    assert "ground-plane-penetration" not in d0["codes"]
