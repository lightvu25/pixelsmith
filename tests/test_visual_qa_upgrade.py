"""Tests for Visual Intelligence & Hybrid QA Upgrade (Schema Extensions, Static Scene QA-1..QA-6, Evidence & CLI Integration)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pytest
from PIL import Image

from conftest import ROOT
from pixelsmith.cli import main as cli_main
from pixelsmith.grid import Grid
from pixelsmith.qa import (
    QA_REPORT_SCHEMA,
    check_material_colors,
    evaluate_scene_qa,
    format_qa_report,
)
from pixelsmith.scene import (
    SCENE_SCHEMA,
    composite_scene_frames,
    render_scene_layers,
    validate_scene_spec,
)
from pixelsmith.visual_plan import (
    VisualPlanError,
    format_visual_plan,
    load_visual_plan,
    new_visual_plan,
    validate_visual_plan,
)


def _save_rgba(path: Path, arr: np.ndarray) -> str:
    Image.fromarray(arr.astype(np.uint8), mode="RGBA").save(path)
    return path.name


def _run_scene(
    spec_raw: Dict[str, Any],
    *,
    base_dir: Path | None = None,
    visual_plan: Dict[str, Any] | None = None,
    plan_dir: Path | None = None,
) -> Dict[str, Any]:
    spec = validate_scene_spec(spec_raw, base_dir=base_dir)
    rendered = render_scene_layers(spec, base_dir=base_dir)
    comp, lframes = composite_scene_frames(spec, rendered)
    return evaluate_scene_qa(
        spec,
        comp,
        layer_frames=lframes,
        layer_meta=rendered["layer_meta"],
        visual_plan=visual_plan,
        detail_telemetry=rendered,
        base_dir=base_dir,
        plan_dir=plan_dir,
    )


def _assert_structured_evidence(finding: Dict[str, Any]) -> None:
    for key in (
        "code",
        "qa_stage",
        "enforcement_class",
        "disposition",
        "severity",
        "confidence",
        "category",
        "detection_method",
        "message",
        "recommended_action",
        "evidence",
    ):
        assert key in finding, f"missing structured field {key!r} on finding {finding}"
    assert finding["qa_stage"] in ("QA-1", "QA-2", "QA-3", "QA-4", "QA-5", "QA-6", "QA-7")
    assert finding["enforcement_class"] in ("enforce", "detect")
    assert finding["disposition"] in ("confirmed_violation", "suspected_defect", "review_required")
    assert finding["severity"] in ("critical", "high", "medium", "low")
    assert finding["confidence"] in ("high", "medium", "low")


# ---------------------------------------------------------------------------
# A. Backward Compatibility (Rev 4.1 Plans & Legacy Lighting)
# ---------------------------------------------------------------------------


def test_backward_compatibility_rev41_visual_plans_and_legacy_lighting():
    # Legacy Rev 4.1 visual plans in examples validate unchanged (read-only)
    for rel in (
        "examples/clockwork_console_demo/visual_plan.json",
        "examples/golden_hour_valley/visual_plan.json",
    ):
        vp_path = ROOT / rel
        if vp_path.is_file():
            loaded = load_visual_plan(vp_path, workspace_root=ROOT)
            assert loaded["schema"] == "pixelsmith-visual-plan/1"
            summary = format_visual_plan(loaded)
            assert len(summary.splitlines()) <= 10

    # Default new_visual_plan remains unchanged
    base = new_visual_plan(subject="slime", canvas=[16, 16], light_dir="top-left")
    assert "lighting" not in base["palette_light"]
    assert "scene_coherence" not in base
    assert "semantic_components" not in base
    assert "structural_attachments" not in base
    validated = validate_visual_plan(base)
    assert validated["palette_light"]["light_dir"] == "top-left"


# ---------------------------------------------------------------------------
# B. Schema Extensions: General Material Ownership, Components & Multi-Source Lighting
# ---------------------------------------------------------------------------


def test_visual_plan_scene_extensions_and_multi_source_lighting():
    vp = new_visual_plan(
        subject="harbor_outpost",
        role="game_background_scene",
        canvas=[64, 48],
        palette_source="sweetie16",
        light_dir="top-left",
        plane_mode="parallax",
        form_mode="volumetric_2d",
        materials={
            "cliff_rock": {
                "palette_hex": ["#4a4654", "#6e697a", "#9c97a8"],
                "surface_class": "stone",
                "assigned_layers": ["terrain"],
                "assigned_components": ["left_cliff"],
                "palette_roles": {"shadow": ["#4a4654"], "mid": ["#6e697a"], "highlight": ["#9c97a8"]},
                "strict_palette": True,
                "texture_conventions": {"dither_allowed": False, "cluster_scale": "2-4px faceted"},
                "lighting_response": {"response_type": "matte_diffuse", "shadow_tint": "cool_slate"},
            },
            "lantern_glow": {
                "palette_hex": ["#ffd866", "#fff6cc"],
                "surface_class": "emissive",
                "assigned_layers": ["lanterns"],
                "lighting_response": {"emissive": True},
            },
        },
    )
    vp["intent"]["perspective"] = "side_parallax_2d"
    vp["intent"]["focal_hierarchy"] = ["tower", "bridge", "horizon"]
    vp["planes"]["depth_density"] = {"background": "low", "midground": "medium", "foreground": "high"}
    vp["planes"]["layer_roles"] = {"terrain": "terrain", "lanterns": "vfx"}
    vp["palette_light"]["strict_palette"] = True
    vp["palette_light"]["lighting"] = {
        "sources": [
            {
                "id": "sun",
                "kind": "directional",
                "role": "primary",
                "direction": "top-left",
                "elevation_deg": 25.0,
                "intensity": 1.0,
                "color": "#ffd88a",
                "casts_shadow": True,
                "shadow_dir": "bottom",
                "shadow_length": "long",
            },
            {
                "id": "window_lamp",
                "kind": "emissive",
                "role": "local",
                "position": [44, 24],
                "intensity": 0.7,
                "color": "#ffd866",
                "affects_layers": ["lanterns"],
            },
        ],
        "ambient": {"color": "#2a2b44", "intensity": 0.35},
        "cast_shadows": {"enabled": True, "length": "long"},
        "contact_shadows": {"enabled": True, "expected_on": ["left_cliff"]},
        "atmospheric_perspective": {"enabled": True, "far_tint": "#8a7899"},
    }
    vp["pixel_grammar"]["intentional_clusters"] = [
        {"label": "sparks", "layer_id": "lanterns", "kind": "sparks", "coords": [[44, 24]]}
    ]
    vp["pixel_grammar"]["allowed_holes"] = [
        {"label": "archway", "layer_id": "terrain", "bbox": [10, 10, 6, 6]}
    ]
    vp["pixel_grammar"]["dither_layers"] = ["sky"]
    vp["pixel_grammar"]["no_dither_layers"] = ["terrain"]
    vp["scene_coherence"] = {
        "pixel_scale": "1x native 64x48",
        "perspective": "side_parallax_2d",
        "focal_hierarchy": ["tower", "cliff"],
        "detail_density_rules": {"background": "low", "foreground": "high"},
    }
    vp["semantic_components"] = [
        {
            "id": "left_cliff",
            "category": "terrain",
            "layer_id": "terrain",
            "mask": [0, 20, 30, 28],
            "material": "cliff_rock",
            "depth_plane": "midground",
            "detail_density": "medium",
            "allow_holes": False,
        }
    ]
    vp["structural_attachments"] = [
        {
            "id": "lantern_on_cliff",
            "child": "lanterns",
            "parent": "left_cliff",
            "relation": "grounded_on",
            "min_contact_px": 2,
            "max_gap_px": 0,
        }
    ]

    validated = validate_visual_plan(vp)
    assert len(validated["palette_light"]["lighting"]["sources"]) == 2
    assert len(validated["semantic_components"]) == 1
    assert len(validated["structural_attachments"]) == 1
    summary = format_visual_plan(validated)
    assert "(2src)" in summary
    assert len(summary.splitlines()) <= 10


def test_visual_plan_rejects_invalid_lighting_unknown_keys_and_bad_refs():
    base = new_visual_plan(subject="scene", canvas=[32, 32], light_dir="top-left")

    # 1. Contradictory primary directional light vs legacy light_dir -> lighting-contract-contradiction
    bad_dir = copy.deepcopy(base)
    bad_dir["palette_light"]["lighting"] = {
        "sources": [{"id": "sun", "kind": "directional", "role": "primary", "direction": "top-right"}]
    }
    with pytest.raises(VisualPlanError) as exc1:
        validate_visual_plan(bad_dir)
    assert exc1.value.code == "lighting-contract-contradiction"

    # 2. Directional light without direction or position -> invalid-spec-field
    bad_missing = copy.deepcopy(base)
    bad_missing["palette_light"]["lighting"] = {
        "sources": [{"id": "sun", "kind": "directional", "role": "primary"}]
    }
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_missing)

    # 3. Invalid elevation out of [-90, 90] or bool intensity
    bad_elev = copy.deepcopy(base)
    bad_elev["palette_light"]["lighting"] = {
        "sources": [{"id": "sun", "kind": "directional", "direction": "top-left", "elevation_deg": 120.0}]
    }
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_elev)

    bad_int = copy.deepcopy(base)
    bad_int["palette_light"]["lighting"] = {
        "sources": [{"id": "lamp", "kind": "emissive", "intensity": True}]
    }
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_int)

    # 4. Unknown keys rejected in new sections (closed schema preserved!)
    bad_unknown = copy.deepcopy(base)
    bad_unknown["scene_coherence"] = {"unknown_key": "nope"}
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_unknown)

    bad_src_unknown = copy.deepcopy(base)
    bad_src_unknown["palette_light"]["lighting"] = {
        "sources": [{"id": "sun", "kind": "directional", "direction": "top-left", "ray_trace": True}]
    }
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_src_unknown)

    # 5. Overlapping dither_layers and no_dither_layers rejected
    bad_dith = copy.deepcopy(base)
    bad_dith["pixel_grammar"]["dither_layers"] = ["hill"]
    bad_dith["pixel_grammar"]["no_dither_layers"] = ["hill"]
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_dith)

    # 6. Material without palette_chars OR palette_hex rejected
    bad_mat = copy.deepcopy(base)
    bad_mat["materials"] = {"rock": {"surface_class": "stone"}}
    with pytest.raises(VisualPlanError):
        validate_visual_plan(bad_mat)

    # 7. palette_hex works inside check_material_colors on .pgrid too!
    pal = [(20, 20, 20), (100, 100, 100), (200, 50, 50)]
    g = Grid(np.full((8, 8), 1, dtype=np.int16), pal)
    vp_hex = new_visual_plan(
        subject="hex_test",
        canvas=[8, 8],
        materials={"stone": {"surface_class": "stone", "palette_hex": ["#141414", "#646464"]}},
    )
    f_ok, ind_ok = check_material_colors(g, vp_hex)
    assert f_ok == [] and ind_ok == []
    g.data[3, 3] = 2  # red pixel outside stone hex ramp
    f_bad, _ = check_material_colors(g, vp_hex)
    assert any(f["code"] == "material-color-violation" for f in f_bad)


# ---------------------------------------------------------------------------
# C. Static Scene QA Independence (1-Frame Static vs Animated)
# ---------------------------------------------------------------------------


def test_static_scene_runs_qa1_to_qa6_without_temporal_frames(tmp_path: Path):
    arr = np.zeros((24, 24, 4), dtype=np.uint8)
    arr[4:20, 4:20] = (80, 100, 120, 255)
    arr[10, 10] = (0, 0, 0, 0)  # 1px accidental 8-sealed alpha pinhole!
    fname = _save_rgba(tmp_path / "wall.png", arr)

    sc = {
        "schema": SCENE_SCHEMA,
        "name": "static_wall",
        "canvas": {"width": 24, "height": 24},
        "frames": 1,
        "layers": [{"id": "wall", "kind": "image", "source": fname}],
    }
    rep = _run_scene(sc, base_dir=tmp_path)
    assert rep["schema"] == QA_REPORT_SCHEMA
    assert rep["metrics"]["asset_kind"] == "static"
    assert rep["metrics"]["qa_stages"]["QA-7_temporal"] == "not_applicable_static"
    assert rep["metrics"]["static_qa"]["layers_inspected"] == 1
    hole_f = [f for f in rep["findings"] if f["code"] == "unexpected-alpha-hole"]
    assert len(hole_f) == 1
    _assert_structured_evidence(hole_f[0])
    assert hole_f[0]["coords"] == [[10, 10]]
    assert not any(f["code"] in ("loop-seam-continuity", "dither-shimmer") for f in rep["findings"])


# ---------------------------------------------------------------------------
# D. Pixel, Connectivity, Alpha-Hole & Color Integrity Diagnostics + False-Positive Control
# ---------------------------------------------------------------------------


def test_palette_strict_vs_drift_and_valid_palette(tmp_path: Path):
    arr = np.zeros((16, 16, 4), dtype=np.uint8)
    arr[2:14, 2:14] = (40, 60, 80, 255)
    fname_ok = _save_rgba(tmp_path / "ok.png", arr)

    arr_bad = arr.copy()
    arr_bad[6:8, 6:8] = (255, 0, 180, 255)  # off-palette magenta
    fname_bad = _save_rgba(tmp_path / "bad.png", arr_bad)

    base_sc = {
        "schema": SCENE_SCHEMA,
        "name": "pal_test",
        "canvas": {"width": 16, "height": 16},
        "palette": ["#283c50", "#5078a0"],
        "frames": 1,
    }

    # 1. Valid palette -> 0 palette findings
    rep_ok = _run_scene({**base_sc, "layers": [{"id": "a", "kind": "image", "source": fname_ok}]}, base_dir=tmp_path)
    assert not any(f["code"] in ("scene-palette-violation", "scene-palette-drift") for f in rep_ok["findings"])

    # 2. Non-strict rgba drift -> Tier-3 WARN scene-palette-drift
    rep_drift = _run_scene({**base_sc, "layers": [{"id": "a", "kind": "image", "source": fname_bad}]}, base_dir=tmp_path)
    assert rep_drift["tier2_contracts"]["state"] == "PASS"
    drift_f = [f for f in rep_drift["findings"] if f["code"] == "scene-palette-drift"]
    assert len(drift_f) == 1
    _assert_structured_evidence(drift_f[0])
    assert "#ff00b4" in drift_f[0]["evidence"]["offending_colors"]

    # 3. Strict palette -> Tier-2 FAIL scene-palette-violation
    rep_strict = _run_scene(
        {**base_sc, "layers": [{"id": "a", "kind": "image", "source": fname_bad, "strict_palette": True}]},
        base_dir=tmp_path,
    )
    assert rep_strict["tier2_contracts"]["state"] == "FAIL"
    viol_f = [f for f in rep_strict["findings"] if f["code"] == "scene-palette-violation"]
    assert len(viol_f) == 1
    _assert_structured_evidence(viol_f[0])
    assert viol_f[0]["enforcement_class"] == "enforce"
    assert viol_f[0]["disposition"] == "confirmed_violation"


def test_orphan_color_pixels_and_false_positive_control(tmp_path: Path):
    # Brown stone wall with ONE stray bright green pixel at (10, 10)
    arr = np.zeros((24, 24, 4), dtype=np.uint8)
    arr[2:22, 2:22] = (110, 80, 65, 255)
    arr[10, 10] = (40, 220, 70, 255)  # chromatic outlier (high delta_ab)
    fname = _save_rgba(tmp_path / "stone.png", arr)

    sc = {
        "schema": SCENE_SCHEMA,
        "name": "orphan_test",
        "canvas": {"width": 24, "height": 24},
        "frames": 1,
        "layers": [{"id": "stone", "kind": "image", "source": fname}],
    }

    # 1. Unexempted stray green speck -> flagged as orphan-color-pixel with Lab evidence
    rep_bad = _run_scene(sc, base_dir=tmp_path)
    orph_f = [f for f in rep_bad["findings"] if f["code"] == "orphan-color-pixel"]
    assert len(orph_f) == 1
    _assert_structured_evidence(orph_f[0])
    assert [10, 10] in orph_f[0]["coords"]
    assert orph_f[0]["evidence"]["max_min_delta_ab"] >= 22.0

    # 2. Declared intentional in visual_plan.pixel_grammar.intentional_1px -> 0 false positives!
    vp_exempt = new_visual_plan(subject="stone_moss", canvas=[24, 24], light_dir="none")
    vp_exempt["pixel_grammar"]["intentional_1px"] = [{"coords": [[10, 10]], "layer_id": "stone", "label": "moss_dot"}]
    rep_ok = _run_scene(sc, base_dir=tmp_path, visual_plan=vp_exempt)
    assert not any(f["code"] == "orphan-color-pixel" for f in rep_ok["findings"])

    # 3. Same-material multi-tone neighbor cluster (2px brass rivet: highlight + shadow on brass) -> 0 false positives!
    arr_rivet = np.zeros((24, 24, 4), dtype=np.uint8)
    arr_rivet[2:22, 2:22] = (90, 88, 96, 255)  # slate
    arr_rivet[10, 10] = (240, 196, 88, 255)    # bright brass
    arr_rivet[10, 11] = (140, 86, 36, 255)     # dark brass (neighbor in same material!)
    fname_r = _save_rgba(tmp_path / "rivet.png", arr_rivet)
    vp_mat = new_visual_plan(
        subject="rivet_plate",
        canvas=[24, 24],
        light_dir="none",
        materials={
            "slate": {"surface_class": "stone", "palette_hex": ["#5a5860"]},
            "brass": {"surface_class": "metal", "palette_hex": ["#8c5624", "#f0c458"]},
        },
    )
    sc_r = {
        "schema": SCENE_SCHEMA,
        "name": "rivet_test",
        "canvas": {"width": 24, "height": 24},
        "frames": 1,
        "layers": [{"id": "plate", "kind": "image", "source": fname_r}],
    }
    rep_rivet = _run_scene(sc_r, base_dir=tmp_path, visual_plan=vp_mat)
    assert not any(f["code"] == "orphan-color-pixel" for f in rep_rivet["findings"])


def test_alpha_holes_disconnected_clusters_and_negative_space_control(tmp_path: Path):
    # Frame with: large 6x6 architectural window opening (36px -> valid negative space),
    # 1px accidental pinhole at (5, 5), and 2px stray disconnected fragment at (22, 22)
    arr = np.zeros((28, 28, 4), dtype=np.uint8)
    arr[2:20, 2:20] = (70, 80, 95, 255)
    arr[10:16, 10:16] = (0, 0, 0, 0)  # 36px window opening (> 8px -> NOT flagged!)
    arr[5, 5] = (0, 0, 0, 0)          # 1px pinhole (8-sealed -> FLAGGED!)
    arr[23, 23] = (70, 80, 95, 255)   # 2px floating fragment
    arr[23, 24] = (70, 80, 95, 255)
    fname = _save_rgba(tmp_path / "arch.png", arr)

    sc = {
        "schema": SCENE_SCHEMA,
        "name": "conn_test",
        "canvas": {"width": 28, "height": 28},
        "frames": 1,
        "layers": [{"id": "arch", "kind": "image", "source": fname}],
    }
    rep = _run_scene(sc, base_dir=tmp_path)
    hole_f = [f for f in rep["findings"] if f["code"] == "unexpected-alpha-hole"]
    disc_f = [f for f in rep["findings"] if f["code"] == "disconnected-cluster"]
    assert len(hole_f) == 1 and hole_f[0]["coords"] == [[5, 5]]  # window NOT flagged!
    assert len(disc_f) == 1 and [23, 23] in disc_f[0]["coords"]

    # Exempting both via allowed_holes & intentional_clusters clears both cleanly!
    vp_ok = new_visual_plan(subject="arch_ok", canvas=[28, 28], light_dir="none")
    vp_ok["pixel_grammar"]["allowed_holes"] = [{"layer_id": "arch", "bbox": [4, 4, 3, 3], "label": "peephole"}]
    vp_ok["pixel_grammar"]["intentional_clusters"] = [{"layer_id": "arch", "coords": [[23, 23], [24, 23]], "kind": "decorative"}]
    rep_ok = _run_scene(sc, base_dir=tmp_path, visual_plan=vp_ok)
    assert not any(f["code"] in ("unexpected-alpha-hole", "disconnected-cluster") for f in rep_ok["findings"])


def test_broken_contour_partial_alpha_and_empty_component_mask(tmp_path: Path):
    # 1. Single-color outline box with a 1px gap on the top border + 1 semi-transparent edge pixel
    box = np.zeros((20, 20, 4), dtype=np.uint8)
    box[4:16, 4:16] = (140, 120, 95, 255)   # fill
    box[4, 4:16] = (20, 18, 28, 255)        # top outline
    box[15, 4:16] = (20, 18, 28, 255)       # bottom outline
    box[4:16, 4] = (20, 18, 28, 255)        # left outline
    box[4:16, 15] = (20, 18, 28, 255)       # right outline
    box[4, 10] = (140, 120, 95, 255)        # 1px broken contour gap!
    box[5, 3] = (20, 18, 28, 128)           # accidental partial alpha
    f_box = _save_rgba(tmp_path / "box.png", box)

    vp = new_visual_plan(subject="crate", canvas=[20, 20], outline_mode="single_color", light_dir="none")
    vp["semantic_components"] = [
        {"id": "missed_region", "category": "prop", "layer_id": "crate", "mask": [0, 0, 3, 3]}
    ]
    rep = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "crate_s", "canvas": {"width": 20, "height": 20}, "frames": 1,
         "layers": [{"id": "crate", "kind": "image", "source": f_box}]},
        base_dir=tmp_path, visual_plan=vp,
    )
    codes = {f["code"] for f in rep["findings"]}
    assert "broken-contour" in codes
    assert "unexpected-partial-alpha" in codes
    assert "component-mask-empty" in codes

    # Fixing the 1px gap, partial alpha, and mask removes all three warnings
    box[4, 10] = (20, 18, 28, 255)
    box[5, 3] = (0, 0, 0, 0)
    f_box2 = _save_rgba(tmp_path / "box_ok.png", box)
    vp["semantic_components"][0]["mask"] = [4, 4, 12, 12]
    rep_ok = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "crate_ok", "canvas": {"width": 20, "height": 20}, "frames": 1,
         "layers": [{"id": "crate", "kind": "image", "source": f_box2}]},
        base_dir=tmp_path, visual_plan=vp,
    )
    assert not any(f["code"] in ("broken-contour", "unexpected-partial-alpha", "component-mask-empty") for f in rep_ok["findings"])


def test_material_color_mismatch_and_boundary_color_contamination(tmp_path: Path):
    # Left half: rock component (grey); right half: foliage component (green),
    # with 4 green pixels leaking into rock right at the boundary!
    arr = np.zeros((24, 32, 4), dtype=np.uint8)
    arr[4:20, 2:16] = (110, 105, 115, 255)  # rock (#6e6973)
    arr[4:20, 16:30] = (50, 130, 60, 255)   # foliage (#32823c)
    arr[10:12, 14:16] = (50, 130, 60, 255)  # 4px green contamination inside rock component!
    fname = _save_rgba(tmp_path / "cliff.png", arr)

    vp = new_visual_plan(
        subject="cliff_and_bush",
        canvas=[32, 24],
        light_dir="none",
        materials={
            "rock": {"surface_class": "stone", "palette_hex": ["#6e6973", "#8c8694"]},
            "foliage": {"surface_class": "foliage", "palette_hex": ["#32823c", "#52a858"]},
        },
    )
    vp["semantic_components"] = [
        {"id": "rock_face", "category": "terrain", "layer_id": "scene_art", "mask": [2, 4, 14, 16], "material": "rock"},
        {"id": "bush", "category": "vegetation", "layer_id": "scene_art", "mask": [16, 4, 14, 16], "material": "foliage"},
    ]
    sc = {
        "schema": SCENE_SCHEMA,
        "name": "contam_test",
        "canvas": {"width": 32, "height": 24},
        "frames": 1,
        "layers": [{"id": "scene_art", "kind": "image", "source": fname}],
    }

    # 1. Non-strict material -> Tier-3 diagnostic material-color-mismatch + color-contamination (boundary leak!)
    rep = _run_scene(sc, base_dir=tmp_path, visual_plan=vp)
    assert rep["tier2_contracts"]["state"] == "PASS"
    mm = [f for f in rep["findings"] if f["code"] == "material-color-mismatch"]
    cc = [f for f in rep["findings"] if f["code"] == "color-contamination"]
    assert len(mm) == 1 and mm[0]["component"] == "rock_face"
    assert len(cc) == 1 and cc[0]["component"] == "rock_face"
    assert cc[0]["evidence"]["near_foreign_boundary"] is True
    assert "foliage" in cc[0]["evidence"]["foreign_materials"]
    _assert_structured_evidence(cc[0])

    # 2. Strict rock material -> Tier-2 FAIL material-color-violation
    vp_strict = copy.deepcopy(vp)
    vp_strict["materials"]["rock"]["strict_palette"] = True
    rep_s = _run_scene(sc, base_dir=tmp_path, visual_plan=vp_strict)
    assert rep_s["tier2_contracts"]["state"] == "FAIL"
    assert any(f["code"] == "material-color-violation" and f["component"] == "rock_face" for f in rep_s["findings"])


def test_structural_attachment_broken_vs_grounded_and_missing_layer(tmp_path: Path):
    ground = np.zeros((24, 24, 4), dtype=np.uint8)
    ground[18:24, :] = (60, 110, 50, 255)
    fg_ground = _save_rgba(tmp_path / "ground.png", ground)

    # Floating fence (4px gap above ground!)
    fence_float = np.zeros((24, 24, 4), dtype=np.uint8)
    fence_float[8:14, 6:18] = (140, 95, 60, 255)
    f_float = _save_rgba(tmp_path / "fence_float.png", fence_float)

    # Grounded fence (touches row 17 -> directly adjacent to ground row 18)
    fence_ok = np.zeros((24, 24, 4), dtype=np.uint8)
    fence_ok[12:18, 6:18] = (140, 95, 60, 255)
    f_ok = _save_rgba(tmp_path / "fence_ok.png", fence_ok)

    vp = new_visual_plan(subject="fence_scene", canvas=[24, 24], light_dir="none")
    vp["structural_attachments"] = [
        {"id": "fence_grounding", "child": "fence", "parent": "ground", "relation": "grounded_on", "min_contact_px": 4, "max_gap_px": 0}
    ]

    rep_float = _run_scene(
        {
            "schema": SCENE_SCHEMA, "name": "f_bad", "canvas": {"width": 24, "height": 24}, "frames": 1,
            "layers": [
                {"id": "ground", "kind": "image", "source": fg_ground},
                {"id": "fence", "kind": "image", "source": f_float},
            ],
        },
        base_dir=tmp_path, visual_plan=vp,
    )
    assert rep_float["tier2_contracts"]["state"] == "FAIL"
    att_f = [f for f in rep_float["findings"] if f["code"] == "structural-attachment-broken"]
    assert len(att_f) == 1
    _assert_structured_evidence(att_f[0])

    rep_ok = _run_scene(
        {
            "schema": SCENE_SCHEMA, "name": "f_ok", "canvas": {"width": 24, "height": 24}, "frames": 1,
            "layers": [
                {"id": "ground", "kind": "image", "source": fg_ground},
                {"id": "fence", "kind": "image", "source": f_ok},
            ],
        },
        base_dir=tmp_path, visual_plan=vp,
    )
    assert rep_ok["tier2_contracts"]["state"] == "PASS"
    assert not any(f["code"] == "structural-attachment-broken" for f in rep_ok["findings"])

    # Missing referenced layer -> Tier-2 FAIL scene-component-missing
    vp_missing = new_visual_plan(
        subject="missing_ref",
        canvas=[24, 24],
        materials={"wood": {"surface_class": "wood", "palette_hex": ["#8c5f3c"], "assigned_layers": ["nonexistent_layer"]}},
    )
    rep_m = _run_scene(
        {
            "schema": SCENE_SCHEMA, "name": "f_miss", "canvas": {"width": 24, "height": 24}, "frames": 1,
            "layers": [{"id": "ground", "kind": "image", "source": fg_ground}],
        },
        base_dir=tmp_path, visual_plan=vp_missing,
    )
    assert rep_m["tier2_contracts"]["state"] == "FAIL"
    assert any(f["code"] == "scene-component-missing" for f in rep_m["findings"])


# ---------------------------------------------------------------------------
# E. Texture, Spatial Detail Distribution, Multi-Source Lighting & Composite Seam Diagnostics
# ---------------------------------------------------------------------------


def test_texture_checkerboard_and_repetitive_pattern_diagnostics(tmp_path: Path):
    # 1. Pure 2x2 checkerboard on 24x24 hill
    chk = np.zeros((24, 24, 4), dtype=np.uint8)
    for y in range(2, 22):
        for x in range(2, 22):
            chk[y, x] = (70, 130, 60, 255) if (x + y) % 2 == 0 else (110, 165, 75, 255)
    f_chk = _save_rgba(tmp_path / "chk.png", chk)

    sc_chk = {
        "schema": SCENE_SCHEMA, "name": "chk_scene", "canvas": {"width": 24, "height": 24}, "frames": 1,
        "layers": [{"id": "hill", "kind": "image", "source": f_chk}],
    }
    vp_none = new_visual_plan(subject="hill", canvas=[24, 24], light_dir="none")
    vp_none["pixel_grammar"]["dither_policy"] = "none"
    rep_chk = _run_scene(sc_chk, base_dir=tmp_path, visual_plan=vp_none)
    assert any(f["code"] == "excessive-checkerboard" for f in rep_chk["findings"])

    # Intentional ordered dithering (dither_policy='ordered' or dither_layers=['hill']) -> 0 false positives!
    vp_ord = new_visual_plan(subject="hill", canvas=[24, 24], light_dir="none")
    vp_ord["pixel_grammar"]["dither_policy"] = "ordered"
    rep_ord = _run_scene(sc_chk, base_dir=tmp_path, visual_plan=vp_ord)
    assert not any(f["code"] == "excessive-checkerboard" for f in rep_ord["findings"])

    # Explicit no_dither_layers overrides global ordered policy -> catches unintended checkerboard on grass hill!
    vp_nodith = copy.deepcopy(vp_ord)
    vp_nodith["pixel_grammar"]["no_dither_layers"] = ["hill"]
    rep_nd = _run_scene(sc_chk, base_dir=tmp_path, visual_plan=vp_nodith)
    assert any(f["code"] == "excessive-checkerboard" for f in rep_nd["findings"])

    # 2. Repetitive 3x3 mechanical stamp texture vs non-repetitive organic clusters
    rep_tex = np.zeros((32, 32, 4), dtype=np.uint8)
    for y in range(2, 30):
        for x in range(2, 30):
            rep_tex[y, x] = (140, 120, 100, 255) if (x % 3 == 0 and y % 3 == 0) else (90, 78, 70, 255)
    f_rep = _save_rgba(tmp_path / "rep.png", rep_tex)
    sc_rep = {
        "schema": SCENE_SCHEMA, "name": "rep_scene", "canvas": {"width": 32, "height": 32}, "frames": 1,
        "layers": [{"id": "wall", "kind": "image", "source": f_rep}],
    }
    rep_r = _run_scene(sc_rep, base_dir=tmp_path, visual_plan=vp_none)
    assert any(f["code"] == "repetitive-texture-pattern" for f in rep_r["findings"])

    # Material explicitly declaring allow_repetition=True suppresses false positive!
    vp_brick = new_visual_plan(
        subject="brick_wall", canvas=[32, 32], light_dir="none",
        materials={"brick": {"surface_class": "stone", "palette_hex": ["#8c7864", "#5a4e46"], "assigned_layers": ["wall"], "texture_conventions": {"allow_repetition": True}}},
    )
    rep_brick = _run_scene(sc_rep, base_dir=tmp_path, visual_plan=vp_brick)
    assert not any(f["code"] == "repetitive-texture-pattern" for f in rep_brick["findings"])

    # Non-repetitive organic clusters -> 0 repetitive-texture-pattern warnings!
    org = np.full((32, 32, 4), (90, 82, 76, 255), dtype=np.uint8)
    org[4:12, 5:14] = (115, 106, 98, 255)
    org[15:25, 16:28] = (72, 66, 62, 255)
    org[18:22, 6:13] = (104, 96, 88, 255)
    f_org = _save_rgba(tmp_path / "org.png", org)
    rep_org = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "org_s", "canvas": {"width": 32, "height": 32}, "frames": 1,
         "layers": [{"id": "rock", "kind": "image", "source": f_org}]},
        base_dir=tmp_path, visual_plan=vp_none,
    )
    assert not any(f["code"] == "repetitive-texture-pattern" for f in rep_org["findings"])


def test_spatial_detail_distribution_and_multi_source_lighting_and_composite_seam(tmp_path: Path):
    # 1. Uneven detail distribution: left half completely flat, right half densely textured
    rng = np.random.default_rng(7)
    uneven = np.full((32, 48, 4), (110, 95, 105, 255), dtype=np.uint8)
    pal_tex = [(95, 82, 92, 255), (125, 108, 118, 255), (150, 130, 138, 255)]
    for y in range(0, 32):
        for x in range(24, 48):
            uneven[y, x] = pal_tex[int(rng.integers(0, 3))]
    f_un = _save_rgba(tmp_path / "uneven.png", uneven)
    vp_vol = new_visual_plan(subject="ridge", canvas=[48, 32], form_mode="volumetric_2d", light_dir="none")
    rep_un = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "un_s", "canvas": {"width": 48, "height": 32}, "frames": 1,
         "layers": [{"id": "ridge", "kind": "image", "source": f_un}]},
        base_dir=tmp_path, visual_plan=vp_vol,
    )
    un_f = [f for f in rep_un["findings"] if f["code"] == "uneven-detail-distribution"]
    assert len(un_f) == 1
    assert un_f[0]["disposition"] == "review_required"

    # minimal_style=True respects minimalist art -> skips uneven-detail-distribution
    vp_min = copy.deepcopy(vp_vol)
    vp_min["pixel_grammar"]["minimal_style"] = True
    rep_min = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "un_min", "canvas": {"width": 48, "height": 32}, "frames": 1,
         "layers": [{"id": "ridge", "kind": "image", "source": f_un}]},
        base_dir=tmp_path, visual_plan=vp_min,
    )
    assert not any(f["code"] == "uneven-detail-distribution" for f in rep_min["findings"])

    # 2. Multi-source lighting: inverted volumetric block flagged under single top-left sun,
    #    but suppressed when a local lantern on the bottom-right is declared!
    lit_inv = np.zeros((24, 24, 4), dtype=np.uint8)
    for y in range(2, 22):
        for x in range(2, 22):
            lit_inv[y, x] = (50, 50, 60, 255) if (x + y < 24) else (220, 215, 195, 255)
    f_lit = _save_rgba(tmp_path / "lit.png", lit_inv)
    sc_lit = {
        "schema": SCENE_SCHEMA, "name": "lit_s", "canvas": {"width": 24, "height": 24}, "frames": 1,
        "layers": [{"id": "tower", "kind": "image", "source": f_lit}],
    }
    vp_single = new_visual_plan(subject="tower", canvas=[24, 24], light_dir="top-left", form_mode="volumetric_2d")
    rep_lbad = _run_scene(sc_lit, base_dir=tmp_path, visual_plan=vp_single)
    assert any(f["code"] == "lighting-direction-mismatch" for f in rep_lbad["findings"])

    vp_multi = copy.deepcopy(vp_single)
    vp_multi["palette_light"]["lighting"] = {
        "sources": [
            {"id": "sun", "kind": "directional", "role": "primary", "direction": "top-left"},
            {"id": "brazier", "kind": "point", "role": "local", "position": [20, 20], "affects_layers": ["tower"]},
        ]
    }
    rep_lok = _run_scene(sc_lit, base_dir=tmp_path, visual_plan=vp_multi)
    assert not any(f["code"] == "lighting-direction-mismatch" for f in rep_lok["findings"])

    # 3. Empty composite -> Tier-1 FAIL empty-composite
    empty_sc = {
        "schema": SCENE_SCHEMA, "name": "empty_s", "canvas": {"width": 16, "height": 16}, "frames": 1,
        "layers": [{"id": "blank", "kind": "solid", "color": [0, 0, 0, 0]}],
    }
    rep_emp = _run_scene(empty_sc)
    assert rep_emp["tier1_invariants"]["state"] == "FAIL"
    assert any(f["code"] == "empty-composite" for f in rep_emp["findings"])

    # 4. Composite boundary artifact: emergent 1px chromatic pixel peeking out at overlap seam
    bg = np.full((16, 16, 4), (40, 70, 120, 255), dtype=np.uint8)
    bg[6:9, 6:9] = (230, 50, 40, 255)  # 3x3 coherent red block on bg (NOT an orphan on bg!)
    fg = np.zeros((16, 16, 4), dtype=np.uint8)
    fg[4:12, 4:12] = (50, 150, 60, 255)  # green fg covers 8 of the 9 red pixels, leaving 1 red pixel peeking!
    fg[7, 7] = (0, 0, 0, 0)
    f_bg = _save_rgba(tmp_path / "cbg.png", bg)
    f_fg = _save_rgba(tmp_path / "cfg.png", fg)
    sc_seam = {
        "schema": SCENE_SCHEMA, "name": "seam_s", "canvas": {"width": 16, "height": 16}, "frames": 1,
        "layers": [
            {"id": "bg", "kind": "image", "z": 0, "source": f_bg},
            {"id": "fg", "kind": "image", "z": 1, "source": f_fg, "allow_holes": True},
        ],
    }
    rep_seam = _run_scene(sc_seam, base_dir=tmp_path)
    assert any(f["code"] == "composite-boundary-artifact" for f in rep_seam["findings"])


# ---------------------------------------------------------------------------
# G. End-to-End CLI, Packaging & Doc-to-Code Linkage Integration
# ---------------------------------------------------------------------------


def test_cli_static_scene_qa_build_and_package_verify_end_to_end(tmp_path: Path, capsys):
    # Clean static 2-layer scene with visual_plan.json (valid materials, grounded attachment, strict palette)
    bg = np.full((24, 24, 4), (36, 54, 82, 255), dtype=np.uint8)
    bg[16:24, :] = (64, 102, 58, 255)
    fg = np.zeros((24, 24, 4), dtype=np.uint8)
    fg[10:17, 8:16] = (150, 104, 72, 255)  # cabin grounded on row 16!
    _save_rgba(tmp_path / "bg.png", bg)
    _save_rgba(tmp_path / "cabin.png", fg)

    sc = {
        "schema": SCENE_SCHEMA,
        "name": "static_outpost",
        "canvas": {"width": 24, "height": 24},
        "palette": ["#243652", "#40663a", "#966848"],
        "frames": 1,
        "layers": [
            {"id": "terrain", "kind": "image", "z": 0, "source": "bg.png", "strict_palette": True},
            {"id": "cabin", "kind": "image", "z": 1, "source": "cabin.png", "material": "timber", "strict_palette": True},
        ],
    }
    vp = new_visual_plan(
        subject="static_outpost",
        role="game_background_scene",
        canvas=[24, 24],
        light_dir="none",
        materials={
            "timber": {"surface_class": "wood", "palette_hex": ["#966848"], "assigned_layers": ["cabin"], "strict_palette": True},
        },
    )
    vp["structural_attachments"] = [
        {"id": "cabin_on_ground", "child": "cabin", "parent": "terrain", "relation": "grounded_on", "min_contact_px": 4, "max_gap_px": 0}
    ]
    sc_p = tmp_path / "scene.json"
    vp_p = tmp_path / "visual_plan.json"
    sc_p.write_text(json.dumps(sc, indent=2), encoding="utf-8")
    vp_p.write_text(json.dumps(vp, indent=2), encoding="utf-8")

    # 1. `pixelsmith plan check`
    assert cli_main(["plan", "check", str(vp_p), "--strict"]) == 0
    capsys.readouterr()

    # 2. `pixelsmith scene check --strict --json`
    rc_sc = cli_main(["scene", "check", str(sc_p), "--visual-plan", str(vp_p), "--strict", "--json"])
    out_sc = json.loads(capsys.readouterr().out)
    assert rc_sc == 0, out_sc
    assert out_sc["tier1_invariants"]["state"] == "PASS"
    assert out_sc["tier2_contracts"]["state"] == "PASS"
    assert out_sc["tier3_heuristics"]["state"] == "PASS"
    assert out_sc["metrics"]["qa_stages"]["QA-7_temporal"] == "not_applicable_static"

    # 3. `pixelsmith qa scene.json --strict` (unified qa entrypoint!)
    rc_qa = cli_main(["qa", str(sc_p), "--visual-plan", str(vp_p), "--strict"])
    txt_qa = capsys.readouterr().out
    assert rc_qa == 0, txt_qa
    assert "T1=PASS(0) T2=PASS(0) T3=PASS(0)" in txt_qa

    # 4. `pixelsmith scene build --qa` + `pixelsmith package verify`
    out_dir = tmp_path / "out_static"
    rc_bld = cli_main(["scene", "build", str(sc_p), "-o", str(out_dir), "--visual-plan", str(vp_p), "--qa", "--json"])
    out_bld = json.loads(capsys.readouterr().out)
    assert rc_bld == 0, out_bld
    assert out_bld["verification"]["passed"] is True

    rc_ver = cli_main(["package", "verify", str(out_dir), "--json"])
    out_ver = json.loads(capsys.readouterr().out)
    assert rc_ver == 0 and out_ver["passed"] is True

    # 5. Compact text formatting includes stage/severity/disposition when findings exist
    fg_broken = fg.copy()
    fg_broken[13, 11] = (0, 0, 0, 0)  # pinhole
    _save_rgba(tmp_path / "cabin.png", fg_broken)
    rc_warn = cli_main(["scene", "check", str(sc_p), "--visual-plan", str(vp_p)])
    txt_warn = capsys.readouterr().out
    assert rc_warn == 0  # non-strict warn
    assert "unexpected-alpha-hole|QA-2|" in txt_warn


def test_upgraded_skill_check_codes_map_to_real_source_validators():
    """Every newly documented scene/lighting/color check code in upgraded Skill references must exist in source."""
    refs = ROOT / "skills" / "pixelsmith" / "references"
    doc_corpus = "\n".join(
        (refs / name).read_text(encoding="utf-8")
        for name in ("pixel-art-failure-modes.md", "palette-and-shading.md", "scene-animation.md", "visual-planning.md")
    )
    src_corpus = "\n".join(
        (ROOT / "src" / "pixelsmith" / mod).read_text(encoding="utf-8")
        for mod in ("qa.py", "visual_plan.py", "scene.py", "game_workflows.py", "output_package.py")
    )
    new_codes = [
        "empty-composite",
        "scene-palette-violation",
        "scene-palette-drift",
        "scene-component-missing",
        "structural-attachment-broken",
        "component-mask-empty",
        "unexpected-partial-alpha",
        "unexpected-alpha-hole",
        "disconnected-cluster",
        "broken-contour",
        "orphan-color-pixel",
        "material-color-mismatch",
        "color-contamination",
        "excessive-checkerboard",
        "repetitive-texture-pattern",
        "uneven-detail-distribution",
        "lighting-contract-contradiction",
        "lighting-direction-mismatch",
        "composite-boundary-artifact",
    ]
    for code in new_codes:
        assert code in doc_corpus, f"Check code {code!r} missing from Skill reference docs"
        assert code in src_corpus, f"Check code {code!r} missing from Pixelsmith source validators"

    # Also verify no dead/unemitted legacy rig check codes remain in pixel-art-failure-modes.md
    fail_doc = (refs / "pixel-art-failure-modes.md").read_text(encoding="utf-8")
    dead_codes = (
        "joint-disconnected",
        "joint-contact-insufficient",
        "underpaint-gap",
        "underpaint-coverage-gap",
        "palette-too-large",
        "frame0-layer-composite-mismatch",
    )
    for dead in dead_codes:
        assert dead not in fail_doc, f"Dead check code {dead!r} should not be documented in pixel-art-failure-modes.md"
    full_src = src_corpus + "\n" + "\n".join(
        (ROOT / "src" / "pixelsmith" / mod).read_text(encoding="utf-8")
        for mod in ("anatomy.py", "layers.py", "animlint.py", "lint.py", "choreo.py", "repair.py")
    )
    for real_code in (
        "joint-gap",
        "wrong-contact-zone",
        "underpaint-incomplete",
        "underpaint-overwrites-visible",
        "palette-exceeds-255",
        "composite-mismatch-f0",
    ):
        assert real_code in fail_doc, f"Real emitted check code {real_code!r} missing from pixel-art-failure-modes.md"
        assert real_code in full_src, f"Check code {real_code!r} missing from Pixelsmith source"


# ---------------------------------------------------------------------------
# H. Adversarial Audit Regression Tests (Fixes #1-#20)
# ---------------------------------------------------------------------------


def test_audit_vegetation_material_not_blinded_and_offset_layer_details(tmp_path: Path):
    # Critical #1: vegetation semantic_component must STILL catch foreign material contamination!
    arr = np.zeros((24, 24, 4), dtype=np.uint8)
    arr[4:20, 4:20] = (50, 130, 60, 255)   # foliage (#32823c)
    arr[10:12, 10:12] = (224, 48, 176, 255)  # foreign magenta crystal (#e030b0)
    f_bush = _save_rgba(tmp_path / "bush.png", arr)

    vp_veg = new_visual_plan(
        subject="bush_test",
        canvas=[24, 24],
        light_dir="none",
        materials={
            "foliage": {"surface_class": "foliage", "palette_hex": ["#32823c", "#52a858"]},
            "crystal": {"surface_class": "emissive", "palette_hex": ["#e030b0"]},
        },
    )
    vp_veg["semantic_components"] = [
        {"id": "hedge", "category": "vegetation", "layer_id": "bush", "mask": [4, 4, 16, 16], "material": "foliage"}
    ]
    rep_veg = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "veg_s", "canvas": {"width": 24, "height": 24}, "frames": 1,
         "layers": [{"id": "bush", "kind": "image", "source": f_bush}]},
        base_dir=tmp_path, visual_plan=vp_veg,
    )
    assert any(f["code"] == "material-color-mismatch" and f["component"] == "hedge" for f in rep_veg["findings"])
    assert any(f["code"] == "color-contamination" and f["component"] == "hedge" for f in rep_veg["findings"])

    # Critical #2: cropped layer with non-zero offset + sub-layer details (pixels & colors) must NOT crash
    cropped = np.zeros((10, 12, 4), dtype=np.uint8)
    cropped[:, :] = (90, 90, 100, 255)
    cropped[4, 5] = (240, 200, 60, 255)   # gold accent at local (5,4) -> canvas (11,8)
    cropped[7, 8] = (220, 40, 40, 255)    # red button at local (8,7) -> canvas (14,11)
    f_crop = _save_rgba(tmp_path / "cropped.png", cropped)
    sc_off = {
        "schema": SCENE_SCHEMA,
        "name": "offset_detail_scene",
        "canvas": {"width": 24, "height": 20},
        "frames": 2,
        "layers": [
            {
                "id": "panel",
                "kind": "image",
                "source": f_crop,
                "offset": [6, 4],
                "details": [
                    {
                        "id": "led_dot",
                        "scale": "micro",
                        "motion_role": "dynamic",
                        "motion_kind": "appearance",
                        "pixels": [[5, 4]],
                        "operators": [{"kind": "pixel_pulse", "mode": "brightness", "amount": 0.4}],
                    },
                    {
                        "id": "red_btn",
                        "scale": "tertiary",
                        "motion_role": "static",
                        "colors": ["#dc2828"],
                        "material": "brass_only",
                    },
                ],
            }
        ],
    }
    vp_off = new_visual_plan(
        subject="panel_test",
        canvas=[24, 20],
        light_dir="none",
        materials={
            "brass_only": {"surface_class": "metal", "palette_hex": ["#f0c83c"], "strict_palette": True},
        },
    )
    rep_off = _run_scene(sc_off, base_dir=tmp_path, visual_plan=vp_off)
    # High #5: details[].material catches red_btn violating brass_only at canvas coords (14, 11)!
    viol_btn = [f for f in rep_off["findings"] if f["code"] == "material-color-violation" and f.get("component") == "red_btn"]
    assert len(viol_btn) == 1
    assert [14, 11] in viol_btn[0]["coords"]


def test_audit_appearance_pulse_assigned_details_and_unknown_refs(tmp_path: Path):
    # High #3: pixel_pulse(mode="brightness") must NOT trigger false scene-palette-drift or material-color-violation
    arr = np.zeros((16, 16, 4), dtype=np.uint8)
    arr[2:14, 2:14] = (60, 80, 100, 255)   # #3c5064
    arr[7:9, 7:9] = (200, 140, 60, 255)    # #c88c3c (pulsing lamp)
    f_lamp = _save_rgba(tmp_path / "lamp.png", arr)
    sc_pulse = {
        "schema": SCENE_SCHEMA,
        "name": "pulse_scene",
        "canvas": {"width": 16, "height": 16},
        "palette": ["#3c5064", "#c88c3c"],
        "frames": 4,
        "layers": [
            {
                "id": "wall",
                "kind": "image",
                "source": f_lamp,
                "strict_palette": True,
                "details": [
                    {
                        "id": "lamp_glow",
                        "scale": "tertiary",
                        "motion_role": "dynamic",
                        "motion_kind": "appearance",
                        "mask": [7, 7, 2, 2],
                        "operators": [{"kind": "pixel_pulse", "mode": "brightness", "amount": 0.4, "phase_rad": 1.2}],
                    }
                ],
            }
        ],
    }
    rep_p = _run_scene(sc_pulse, base_dir=tmp_path)
    assert not any(f["code"] in ("scene-palette-violation", "scene-palette-drift", "orphan-color-pixel") for f in rep_p["findings"])

    # High #5: assigned_details catches bad material + unknown assigned_details triggers scene-component-missing
    vp_bad_det = new_visual_plan(
        subject="bad_det",
        canvas=[16, 16],
        light_dir="none",
        materials={
            "stone": {
                "surface_class": "stone",
                "palette_hex": ["#3c5064"],
                "assigned_details": ["nonexistent_detail"],
            }
        },
    )
    rep_miss_det = _run_scene(sc_pulse, base_dir=tmp_path, visual_plan=vp_bad_det)
    assert rep_miss_det["tier2_contracts"]["state"] == "FAIL"
    assert any(
        f["code"] == "scene-component-missing"
        and f["evidence"].get("missing_detail_id") == "nonexistent_detail"
        for f in rep_miss_det["findings"]
    )

    # Medium #11: assigned_components without semantic_components must raise unknown-reference-id!
    vp_bad_comp = new_visual_plan(
        subject="orphan_comp_ref",
        canvas=[16, 16],
        light_dir="none",
        materials={
            "rock": {"surface_class": "stone", "palette_hex": ["#3c5064"], "assigned_components": ["ghost_comp"]}
        },
    )
    with pytest.raises(VisualPlanError) as exc_c:
        validate_visual_plan(vp_bad_comp)
    assert exc_c.value.code == "unknown-reference-id"


def test_audit_lighting_vector_contradiction_and_scoping(tmp_path: Path):
    # High #8a: vector direction [1, -1] (top-right) contradicts legacy light_dir="top-left"
    vp_vec = new_visual_plan(subject="vec_test", canvas=[24, 24], light_dir="top-left")
    vp_vec["palette_light"]["lighting"] = {
        "sources": [{"id": "sun", "kind": "directional", "role": "primary", "direction": [1.0, -1.0]}]
    }
    with pytest.raises(VisualPlanError) as exc_v:
        validate_visual_plan(vp_vec)
    assert exc_v.value.code == "lighting-contract-contradiction"

    # High #8b: scoped local light on OTHER layer must NOT suppress lighting-direction-mismatch on 'tower',
    # whereas scoping via affects_components=['tower_body'] DOES suppress it!
    lit_inv = np.zeros((24, 24, 4), dtype=np.uint8)
    for y in range(2, 22):
        for x in range(2, 22):
            lit_inv[y, x] = (50, 50, 60, 255) if (x + y < 24) else (220, 215, 195, 255)
    f_lit = _save_rgba(tmp_path / "tower_inv.png", lit_inv)
    other = np.zeros((24, 24, 4), dtype=np.uint8)
    other[0:4, 0:4] = (80, 80, 90, 255)
    f_other = _save_rgba(tmp_path / "other.png", other)

    sc = {
        "schema": SCENE_SCHEMA,
        "name": "scope_light",
        "canvas": {"width": 24, "height": 24},
        "frames": 1,
        "layers": [
            {"id": "other", "kind": "image", "source": f_other},
            {"id": "tower", "kind": "image", "source": f_lit},
        ],
    }
    vp_other = new_visual_plan(subject="tower", canvas=[24, 24], light_dir="top-left", form_mode="volumetric_2d")
    vp_other["palette_light"]["lighting"] = {
        "sources": [
            {"id": "sun", "kind": "directional", "role": "primary", "direction": "top-left"},
            {"id": "distant_lamp", "kind": "point", "role": "local", "position": [20, 20], "affects_layers": ["other"]},
        ]
    }
    rep_still_bad = _run_scene(sc, base_dir=tmp_path, visual_plan=vp_other)
    assert any(f["code"] == "lighting-direction-mismatch" and f.get("layer") == "tower" for f in rep_still_bad["findings"])

    vp_comp_scoped = copy.deepcopy(vp_other)
    vp_comp_scoped["semantic_components"] = [
        {"id": "tower_body", "category": "architecture", "layer_id": "tower", "mask": [2, 2, 20, 20]}
    ]
    vp_comp_scoped["palette_light"]["lighting"]["sources"][1] = {
        "id": "tower_lamp",
        "kind": "point",
        "role": "local",
        "position": [20, 20],
        "affects_components": ["tower_body"],
    }
    rep_scoped_ok = _run_scene(sc, base_dir=tmp_path, visual_plan=vp_comp_scoped)
    assert not any(f["code"] == "lighting-direction-mismatch" for f in rep_scoped_ok["findings"])


def test_audit_boundary_orphan_ordered_dither_ignore_and_strict_build(tmp_path: Path, capsys):
    # High #9a: 1px off-hue chromatic outlier on silhouette boundary (>=3 opaque neighbors) IS caught,
    # while same-hue bright green highlight on thin green silhouette is NOT falsely flagged!
    stone = np.zeros((20, 20, 4), dtype=np.uint8)
    stone[4:16, 4:16] = (110, 90, 75, 255)
    stone[4, 10] = (255, 20, 220, 255)  # off-hue magenta pixel right on top boundary (5 opaque neighbors)!
    f_stone = _save_rgba(tmp_path / "bstone.png", stone)
    rep_bo = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "bo", "canvas": {"width": 20, "height": 20}, "frames": 1,
         "layers": [{"id": "stone", "kind": "image", "source": f_stone}]},
        base_dir=tmp_path,
    )
    assert any(f["code"] == "orphan-color-pixel" and [10, 4] in f["coords"] for f in rep_bo["findings"])

    vine = np.zeros((20, 20, 4), dtype=np.uint8)
    vine[2:18, 8:10] = (35, 80, 42, 255)     # thin 2px dark green vine
    vine[6, 9] = (96, 174, 88, 255)          # bright sunlit green highlight on same hue ray!
    vine[12, 9] = (96, 174, 88, 255)
    f_vine = _save_rgba(tmp_path / "vine.png", vine)
    rep_vine = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "vine_s", "canvas": {"width": 20, "height": 20}, "frames": 1,
         "layers": [{"id": "vine", "kind": "image", "source": f_vine}]},
        base_dir=tmp_path,
    )
    assert not any(f["code"] == "orphan-color-pixel" for f in rep_vine["findings"])

    # High #9b: 25% ordered Bayer dithering under dither_policy="ordered" -> 0 orphan/uneven false positives
    bayer = np.full((32, 32, 4), (40, 70, 120, 255), dtype=np.uint8)
    bayer[0:16, 0:32] = (40, 70, 120, 255)
    for y in range(16, 32):
        for x in range(0, 32):
            if (x % 2 == 0) and (y % 2 == 0):
                bayer[y, x] = (220, 150, 90, 255)  # 25% Bayer transition dots!
    f_bayer = _save_rgba(tmp_path / "bayer.png", bayer)
    vp_ord = new_visual_plan(subject="sky_band", canvas=[32, 32], light_dir="none", form_mode="volumetric_2d")
    vp_ord["pixel_grammar"]["dither_policy"] = "ordered"
    rep_bayer = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "bayer_s", "canvas": {"width": 32, "height": 32}, "frames": 1,
         "layers": [{"id": "band", "kind": "image", "source": f_bayer}]},
        base_dir=tmp_path, visual_plan=vp_ord,
    )
    assert not any(f["code"] in ("orphan-color-pixel", "uneven-detail-distribution") for f in rep_bayer["findings"])

    # High #4 & High #10: --ignore works on `qa`, `scene check`, and `scene build --qa --strict`,
    # and `scene build --qa --strict` fails on Tier-3 warnings unless ignored!
    wall = np.zeros((20, 20, 4), dtype=np.uint8)
    wall[3:17, 3:17] = (80, 95, 110, 255)
    wall[10, 10] = (0, 0, 0, 0)  # 1px pinhole (Tier-3 unexpected-alpha-hole)
    _save_rgba(tmp_path / "w.png", wall)
    sc_p = tmp_path / "scene_strict.json"
    sc_p.write_text(
        json.dumps({
            "schema": SCENE_SCHEMA, "name": "strict_demo",
            "canvas": {"width": 20, "height": 20}, "frames": 1,
            "layers": [{"id": "wall", "kind": "image", "source": "w.png"}],
        }),
        encoding="utf-8",
    )

    # `scene build --qa --strict` MUST exit 1 when Tier-3 warning exists
    out_strict = tmp_path / "out_strict"
    assert cli_main(["scene", "build", str(sc_p), "-o", str(out_strict), "--qa", "--strict", "--json"]) == 1
    capsys.readouterr()

    # `qa --ignore unexpected-alpha-hole --strict` MUST exit 0 and record overridden_checks
    rc_ig = cli_main(["qa", str(sc_p), "--ignore", "unexpected-alpha-hole", "--strict", "--json"])
    out_ig = json.loads(capsys.readouterr().out)
    assert rc_ig == 0
    assert out_ig["tier3_heuristics"]["state"] == "PASS"
    assert any(ov["key"] == "unexpected-alpha-hole" for ov in out_ig["overridden_checks"])

    # `scene check --ignore unexpected-alpha-hole --strict` MUST also exit 0
    rc_sc_ig = cli_main(["scene", "check", str(sc_p), "--ignore", "unexpected-alpha-hole", "--strict", "--json"])
    out_sc_ig = json.loads(capsys.readouterr().out)
    assert rc_sc_ig == 0
    assert any(ov["key"] == "unexpected-alpha-hole" for ov in out_sc_ig["overridden_checks"])

    # Tier-2 failure CANNOT be suppressed by --ignore!
    sc_t2 = tmp_path / "scene_t2.json"
    sc_t2.write_text(
        json.dumps({
            "schema": SCENE_SCHEMA, "name": "t2_demo",
            "canvas": {"width": 20, "height": 20}, "frames": 1,
            "palette": ["#101010"],
            "layers": [{"id": "wall", "kind": "image", "source": "w.png", "strict_palette": True}],
        }),
        encoding="utf-8",
    )
    rc_t2 = cli_main(["qa", str(sc_t2), "--ignore", "scene-palette-violation", "--json"])
    out_t2 = json.loads(capsys.readouterr().out)
    assert rc_t2 == 1
    assert out_t2["tier2_contracts"]["state"] == "FAIL"


def test_audit_overlapping_layers_and_qa7_structured_evidence(tmp_path: Path):
    # Medium #16a: composite-boundary-artifact reports overlapping_layers in evidence
    bg = np.full((16, 16, 4), (40, 70, 120, 255), dtype=np.uint8)
    bg[6:9, 6:9] = (230, 50, 40, 255)
    fg = np.zeros((16, 16, 4), dtype=np.uint8)
    fg[4:12, 4:12] = (50, 150, 60, 255)
    fg[7, 7] = (0, 0, 0, 0)
    f_bg = _save_rgba(tmp_path / "ov_bg.png", bg)
    f_fg = _save_rgba(tmp_path / "ov_fg.png", fg)
    rep_ov = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "ov_s", "canvas": {"width": 16, "height": 16}, "frames": 1,
         "layers": [
             {"id": "bg", "kind": "image", "z": 0, "source": f_bg},
             {"id": "fg", "kind": "image", "z": 1, "source": f_fg, "allow_holes": True},
         ]},
        base_dir=tmp_path,
    )
    seam_f = [f for f in rep_ov["findings"] if f["code"] == "composite-boundary-artifact"]
    assert len(seam_f) == 1
    assert set(seam_f[0]["evidence"]["overlapping_layers"]) >= {"bg", "fg"}

    # Medium #16b: QA-7 temporal findings carry full structured evidence (qa_stage="QA-7")
    f0 = np.full((16, 16, 4), (30, 40, 60, 255), dtype=np.uint8)
    f1 = np.full((16, 16, 4), (32, 42, 62, 255), dtype=np.uint8)
    f2 = np.full((16, 16, 4), (34, 44, 64, 255), dtype=np.uint8)
    f3 = np.full((16, 16, 4), (240, 230, 220, 255), dtype=np.uint8)  # jarring loop seam jump back to f0!
    srcs = [_save_rgba(tmp_path / f"fr_{i}.png", arr) for i, arr in enumerate((f0, f1, f2, f3))]
    rep_t = _run_scene(
        {"schema": SCENE_SCHEMA, "name": "seam_anim", "canvas": {"width": 16, "height": 16},
         "frames": 4, "loop": True,
         "layers": [{"id": "seq", "kind": "sprite", "sources": srcs}]},
        base_dir=tmp_path,
    )
    loop_f = [f for f in rep_t["findings"] if f["code"] == "loop-seam-continuity"]
    assert len(loop_f) >= 1
    for lf in loop_f:
        _assert_structured_evidence(lf)
        assert lf["qa_stage"] == "QA-7"

