"""Wave 3 tests for Scene Review Pack, hash-bound scene acceptance, CLI wiring,
visual_plan.motion.motion_hierarchy, and calibrated oversized-continuous-patch diagnostics.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.grid import Grid
from pixelsmith.palette import parse_hex
from pixelsmith.qa import evaluate_scene_qa
from pixelsmith.review_pack import (
    SCENE_ACCEPTANCE_SCHEMA,
    AcceptanceError,
    generate_scene_review_pack,
    verify_scene_acceptance,
    write_scene_acceptance,
)
from pixelsmith.scene import composite_scene_frames, load_scene_spec, render_scene_layers, validate_scene_spec
from pixelsmith.visual_plan import VisualPlanError, new_visual_plan, validate_visual_plan


def _make_sample_scene(tmp_path: Path) -> Path:
    g = Grid.blank(32, 24, [parse_hex("#338844"), parse_hex("#225533")])
    g.data[4:16, 8:24] = 0
    (tmp_path / "tree.pgrid").write_text(g.to_text(), encoding="utf-8")
    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "w3_test_scene",
        "canvas": {"width": 32, "height": 24},
        "frames": 4,
        "duration_ms": 125,
        "loop": True,
        "fields": [{"id": "breeze", "kind": "wind", "wavelength_px": 64.0, "cycles_per_loop": 1, "strength": 0.0, "gust_amp": 1.0}],
        "layers": [
            {"id": "sky", "kind": "solid", "z": 0, "color": "#446699", "semantic_role": "sky"},
            {
                "id": "shadow",
                "kind": "cast_shadow",
                "z": 1,
                "source_layers": ["tree"],
                "color": [15, 25, 30, 120],
                "shadow_offset": [2.0, 6.0],
                "shadow_scale_y": 0.5,
            },
            {
                "id": "tree",
                "kind": "pgrid",
                "z": 2,
                "source": "tree.pgrid",
                "semantic_role": "vegetation",
                "operators": [{"kind": "oscillate", "field_id": "breeze", "amp_x": 2.0, "amp_y": 0.0}],
            },
        ],
    }
    # Also write a binary PNG mask to verify binary asset hashing (regression guard)
    from PIL import Image as _PILImage
    m_arr = np.zeros((24, 32, 4), dtype=np.uint8)
    m_arr[2:22, 2:30] = (255, 255, 255, 255)
    _PILImage.fromarray(m_arr, "RGBA").save(tmp_path / "tree_mask.png")
    raw["layers"][2]["mask"] = {"kind": "png", "path": "tree_mask.png", "channel": "alpha"}
    sp = tmp_path / "scene.json"
    sp.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    return sp


def test_w3_scene_review_pack_and_hash_bound_acceptance_roundtrip(tmp_path: Path):
    """Scene review pack generates self-contained HTML + heatmap + contact strip; acceptance catches input drift."""
    scene_p = _make_sample_scene(tmp_path)
    spec, bdir = load_scene_spec(scene_p)
    rend = render_scene_layers(spec, base_dir=bdir)
    comp, lf = composite_scene_frames(spec, rend)
    qa = evaluate_scene_qa(spec, comp, layer_frames=lf, layer_meta=rend["layer_meta"], detail_telemetry=rend, base_dir=bdir)

    pack_dir = tmp_path / "review_pack"
    meta = generate_scene_review_pack(
        spec, comp, pack_dir,
        scene_path=scene_p, base_dir=bdir, layer_frames=lf, layer_meta=rend["layer_meta"], qa_report=qa,
    )
    idx_p = Path(meta["index_html"])
    assert idx_p.is_file()
    assert Path(meta["aba_heatmap"]).is_file()
    assert Path(meta["contact_sheet"]).is_file()
    assert Path(meta["qa_report"]).is_file()
    html_txt = idx_p.read_text(encoding="utf-8")
    assert "Scene Review Pack: w3_test_scene" in html_txt
    assert "Motion Coverage Integrity" in html_txt
    assert "Temporal Pixel Churn" in html_txt
    assert SCENE_ACCEPTANCE_SCHEMA in html_txt
    assert "http://" not in html_txt and "https://" not in html_txt  # zero external CDNs!

    # Missing acceptance -> PENDING_HUMAN_REVIEW
    acc_p = tmp_path / "scene_acceptance.json"
    v_miss = verify_scene_acceptance(scene_p, spec, acc_p, base_dir=bdir)
    assert v_miss["state"] == "PENDING_HUMAN_REVIEW"

    # Valid acceptance -> PASS
    write_scene_acceptance(
        scene_p, spec, acc_p,
        reviewer="owner", reviewed_at="2026-12-12T00:00:00Z",
        visual_rating=5, motion_rating=5, defect_ticks=[], verdict="accepted", base_dir=bdir,
    )
    v_ok = verify_scene_acceptance(scene_p, spec, acc_p, base_dir=bdir)
    assert v_ok["state"] == "PASS" and v_ok["code"] == "human-accepted"

    # Negative: formal_c2 spoofing rejected
    with pytest.raises(AcceptanceError):
        write_scene_acceptance(
            scene_p, spec, tmp_path / "bad.json",
            reviewer="owner", reviewed_at="2026-12-12T00:00:00Z",
            visual_rating=5, motion_rating=5, defect_ticks=[], verdict="accepted",
            evaluation_scope="formal_c2", base_dir=bdir,
        )

    # Negative: 1-byte mutation to tree.pgrid invalidates hash-bound acceptance!
    (tmp_path / "tree.pgrid").write_text((tmp_path / "tree.pgrid").read_text(encoding="utf-8") + "\n", encoding="utf-8")
    v_drift = verify_scene_acceptance(scene_p, spec, acc_p, base_dir=bdir)
    assert v_drift["state"] == "FAIL" and v_drift["code"] == "acceptance-hash-mismatch"
    assert any("tree.pgrid" in d for d in v_drift["drifted_inputs"])


def test_w3_cli_scene_review_pack_and_verify_acceptance(tmp_path: Path):
    """CLI `pixelsmith scene review-pack` & `verify-acceptance` work end-to-end."""
    scene_p = _make_sample_scene(tmp_path)
    out_pack = tmp_path / "cli_pack"
    from pixelsmith.cli import main as cli_main
    rc1 = cli_main(["scene", "review-pack", str(scene_p), "-o", str(out_pack)])
    assert rc1 == 0
    assert (out_pack / "index.html").is_file()

    acc_p = tmp_path / "acc.json"
    spec, bdir = load_scene_spec(scene_p)
    write_scene_acceptance(
        scene_p, spec, acc_p,
        reviewer="owner", reviewed_at="2026-12-12T00:00:00Z",
        visual_rating=4, motion_rating=4, defect_ticks=[], verdict="accepted", base_dir=bdir,
    )
    rc2 = cli_main(["scene", "verify-acceptance", str(scene_p), str(acc_p)])
    assert rc2 == 0


def test_w3_motion_hierarchy_validation_and_quiet_zone_qa(tmp_path: Path):
    """visual_plan.motion.motion_hierarchy validates closed keys and flags moving quiet_layers."""
    vp = new_visual_plan(subject="mh_scene", role="environment", canvas=[32, 24], palette_source="sweetie16", motion_mode="animated")
    vp["motion"]["motion_hierarchy"] = {
        "focal_layers": ["tree"],
        "quiet_layers": ["tree"],  # deliberately moving layer marked quiet -> triggers warning!
        "ambient_movers": ["missing_layer"],  # unknown id -> INDETERMINATE!
    }
    vp_norm = validate_visual_plan(vp)
    assert vp_norm["motion"]["motion_hierarchy"]["focal_layers"] == ["tree"]

    # Negative: unknown key inside motion_hierarchy rejected
    vp_bad = json.loads(json.dumps(vp))
    vp_bad["motion"]["motion_hierarchy"]["illegal_key"] = []
    with pytest.raises(VisualPlanError):
        validate_visual_plan(vp_bad)

    scene_p = _make_sample_scene(tmp_path)
    spec, bdir = load_scene_spec(scene_p)
    rend = render_scene_layers(spec, base_dir=bdir)
    comp, lf = composite_scene_frames(spec, rend)
    qa = evaluate_scene_qa(spec, comp, layer_frames=lf, layer_meta=rend["layer_meta"], visual_plan=vp_norm, detail_telemetry=rend, base_dir=bdir)
    assert any(f["code"] == "quiet-layer-unexpected-motion" and f.get("layer") == "tree" for f in qa["findings"])
    assert any(c.get("check") == "motion-hierarchy-reference" and c.get("layer") == "missing_layer" for c in qa["indeterminate_checks"])


def test_w3_calibrated_oversized_continuous_patch_fp_fn_matrix(tmp_path: Path):
    """Calibrated oversized-continuous-patch: catches unexempt continuous patch dumps, zero FP on exempt/character/small."""
    def _make_anim_sprite(subdir: Path, n_frames: int, lines_per_patch: int) -> str:
        subdir.mkdir(parents=True, exist_ok=True)
        g = Grid.blank(16, 16, [parse_hex("#5588cc"), parse_hex("#aaccff")])
        g.data[4:12, 4:12] = 0
        (subdir / "master.pgrid").write_text(g.to_text(), encoding="utf-8")
        frames_spec = []
        for fi in range(n_frames):
            pname = f"f{fi:02d}.patch"
            # Write exact valid patch lines (repeated set commands)
            body = "\n".join(f"set {(k % 8) + 4},{(k // 8) % 8 + 4} 1" for k in range(lines_per_patch))
            (subdir / pname).write_text(body + "\n", encoding="utf-8")
            frames_spec.append({"id": f"f{fi}", "base": "master", "duration_ms": 125, "patch": pname})
        aspec = {"name": subdir.name, "master": "master.pgrid", "loop": True, "frames": frames_spec}
        (subdir / "spec.json").write_text(json.dumps(aspec), encoding="utf-8")
        return f"{subdir.name}/spec.json"

    # 1. True Positive: continuous role='sky', 6 frames x 500 lines (3000 total, mean 500 >= 400)
    sky_heavy = _make_anim_sprite(tmp_path / "sky_heavy", 6, 500)
    # 2. True Negative (Exempt): same heavy continuous sky with allow_manual_continuous_patches=True
    sky_exempt = _make_anim_sprite(tmp_path / "sky_exempt", 6, 500)
    # 3. True Negative (Non-continuous character/prop): role='props', 6 frames x 500 lines
    char_heavy = _make_anim_sprite(tmp_path / "char_heavy", 6, 500)
    # 4. True Negative (Small patch count): role='water', 6 frames x 20 lines
    water_small = _make_anim_sprite(tmp_path / "water_small", 6, 20)

    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "patch_calibration",
        "canvas": {"width": 16, "height": 16},
        "frames": 6,
        "duration_ms": 125,
        "loop": True,
        "layers": [
            {"id": "sky_bad", "kind": "sprite", "z": 0, "source": sky_heavy, "semantic_role": "sky"},
            {"id": "sky_ok_exempt", "kind": "sprite", "z": 1, "source": sky_exempt, "semantic_role": "sky", "allow_manual_continuous_patches": True},
            {"id": "hero_cat", "kind": "sprite", "z": 2, "source": char_heavy, "semantic_role": "props"},
            {"id": "puddle_small", "kind": "sprite", "z": 3, "source": water_small, "semantic_role": "water"},
        ],
    }
    sp = validate_scene_spec(raw, base_dir=tmp_path)
    rend = render_scene_layers(sp, base_dir=tmp_path)
    comp, lf = composite_scene_frames(sp, rend)
    qa = evaluate_scene_qa(sp, comp, layer_frames=lf, layer_meta=rend["layer_meta"], detail_telemetry=rend, base_dir=tmp_path)

    flagged = [f["layer"] for f in qa["findings"] if f["code"] == "oversized-continuous-patch"]
    assert flagged == ["sky_bad"]  # 100% recall on bad continuous dump, 0% FP on exempt / hero / small!
    assert qa["tier1_invariants"]["state"] == "PASS"
    assert qa["tier2_contracts"]["state"] == "PASS"  # strictly Tier-3 advisory!
    assert any(o.get("key") == "oversized-continuous-patch" and "sky_ok_exempt" in o.get("source", "") for o in qa["overridden_checks"])
