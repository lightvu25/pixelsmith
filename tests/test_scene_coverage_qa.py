"""Wave 1 (W1-6) tests for Motion Coverage Integrity (Fixtures a..k & end-to-end scene QA)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from pixelsmith.grid import Grid
from pixelsmith.palette import parse_hex
from pixelsmith.qa import evaluate_coverage_contract_frame, evaluate_scene_qa
from pixelsmith.scene import composite_scene_frames, render_scene_layers, validate_scene_spec


def _save_rect_pgrid(path: Path, w: int, h: int, rect: tuple[int, int, int, int], color: str = "#338844") -> str:
    g = Grid.blank(w, h, [parse_hex(color)])
    x0, y0, rw, rh = rect
    g.data[y0 : y0 + rh, x0 : x0 + rw] = 0
    g.save(str(path))
    return path.name


def test_w1_coverage_unit_fixtures_a_through_k():
    """Unit verification of all Rev 1.4.2 §5.5 coverage fixtures (a..k)."""
    h, w = 48, 48
    sq = np.zeros((h, w), dtype=bool)
    sq[12:36, 12:36] = True
    # (a) Rigid translation -> PASS
    shifted = np.roll(sq, 4, axis=1)
    from pixelsmith.qa import _coverage_erode_mask
    exp_a = np.roll(_coverage_erode_mask(sq, "box8", 1), 4, axis=1)
    r_a = evaluate_coverage_contract_frame(
        canonical_region_mask=sq, actual_layer_mask=shifted, oracle_kind="RIGID_BULK_TRANSFORM",
        expected_mask=exp_a, reserve_kernel="box8", contour_reserve_px=1,
    )
    assert r_a["status"] == "PASS" and r_a["unintended_exposure_px"] == 0

    # (b) Injected interior hole -> TIER2_FAIL
    holed = shifted.copy()
    holed[20:24, 24:28] = False
    r_b = evaluate_coverage_contract_frame(
        canonical_region_mask=sq, actual_layer_mask=holed, oracle_kind="RIGID_BULK_TRANSFORM",
        expected_mask=exp_a, reserve_kernel="box8", contour_reserve_px=1,
    )
    assert r_b["status"] == "TIER2_FAIL" and r_b["unintended_exposure_px"] == 16 and len(r_b["sample_coords"]) > 0

    # (c) Intentional void excluded -> PASS
    void = np.zeros((h, w), dtype=bool)
    void[20:24, 20:24] = True
    sq_c = sq & (~void)
    exp_c = _coverage_erode_mask(sq_c, "box8", 1) & (~void)
    r_c = evaluate_coverage_contract_frame(
        canonical_region_mask=sq, actual_layer_mask=sq_c, oracle_kind="RIGID_BULK_TRANSFORM",
        expected_mask=exp_c, intentional_void_mask=void, reserve_kernel="box8", contour_reserve_px=1,
    )
    assert r_c["status"] == "PASS" and r_c["unintended_exposure_px"] == 0

    # (d) Valid explicitly linked underpainting -> PASS_BACKED
    r_d = evaluate_coverage_contract_frame(
        canonical_region_mask=sq, actual_layer_mask=holed, oracle_kind="RIGID_BULK_TRANSFORM",
        expected_mask=exp_a, linked_backing_masks={"underpaint": shifted}, reserve_kernel="box8", contour_reserve_px=1,
    )
    assert r_d["status"] == "PASS_BACKED" and r_d["backed_px"] == 16 and r_d["unintended_exposure_px"] == 0

    # (e) Unrelated opaque sky backdrop MUST NOT count as valid backing -> still TIER2_FAIL
    sky = np.ones((h, w), dtype=bool)
    r_e = evaluate_coverage_contract_frame(
        canonical_region_mask=sq, actual_layer_mask=holed, oracle_kind="RIGID_BULK_TRANSFORM",
        expected_mask=exp_a, linked_backing_masks=None, unlinked_backdrop_mask=sky,
        reserve_kernel="box8", contour_reserve_px=1,
    )
    assert r_e["status"] == "TIER2_FAIL" and r_e["unintended_exposure_px"] == 16 and r_e["unrelated_backdrop_overlap_px"] == 16

    # (f) Protected contract overrides layer_allow_holes=True -> TIER2_FAIL
    r_f = evaluate_coverage_contract_frame(
        canonical_region_mask=sq, actual_layer_mask=holed, oracle_kind="RIGID_BULK_TRANSFORM",
        expected_mask=exp_a, layer_allow_holes=True, explicit_protected_contract=True,
        reserve_kernel="box8", contour_reserve_px=1,
    )
    assert r_f["status"] == "TIER2_FAIL"

    # (g) Unsupported deformation -> INDETERMINATE
    r_g = evaluate_coverage_contract_frame(
        canonical_region_mask=sq, actual_layer_mask=shifted, oracle_kind="UNSUPPORTED", expected_mask=None,
    )
    assert r_g["status"] == "INDETERMINATE" and r_g["reason"] == "correspondence_unavailable"

    # (i) Self-referential pointwise transport forbidden from Tier 2
    r_i = evaluate_coverage_contract_frame(
        canonical_region_mask=sq, actual_layer_mask=shifted, oracle_kind="SELF_REFERENTIAL", expected_mask=shifted,
    )
    assert r_i["status"] == "SELF_REFERENTIAL_DIAGNOSTIC_ONLY" and r_i["tier"] != "tier2_contracts"

    # (k) Vacuous / over-eroded thin 2px line -> INDETERMINATE, never silent PASS
    thin = np.zeros((h, w), dtype=bool)
    thin[10:30, 20:22] = True
    r_k = evaluate_coverage_contract_frame(
        canonical_region_mask=thin, actual_layer_mask=thin, oracle_kind="RIGID_BULK_TRANSFORM",
        expected_mask=thin, reserve_kernel="box8", contour_reserve_px=1,
    )
    assert r_k["status"] == "INDETERMINATE" and r_k["reason"] == "vacuous_or_over_eroded_protected_mask"


def test_w1_scene_coverage_multipart_assembly_tear_vs_linked_backing(tmp_path: Path):
    """End-to-end scene QA: multi-part canopy split exposes sky unless explicitly backed; allow_holes overridden."""
    # Two adjacent 12x16 halves forming a united 24x16 rest canopy at x=12..36, y=12..28
    left_src = _save_rect_pgrid(tmp_path / "left.pgrid", 48, 48, (12, 12, 12, 16), "#338844")
    right_src = _save_rect_pgrid(tmp_path / "right.pgrid", 48, 48, (24, 12, 12, 16), "#449955")
    back_src = _save_rect_pgrid(tmp_path / "underpaint.pgrid", 48, 48, (12, 12, 24, 16), "#1f4428")

    # Case 1: Right half moves +4px right while left stays stationary, NO backing_layers, opaque sky behind,
    # AND allow_holes=True on the layer -> MUST emit Tier 2 motion-coverage-tear!
    raw_tear = {
        "schema": "pixelsmith-scene/1",
        "name": "canopy_tear",
        "canvas": {"width": 48, "height": 48},
        "frames": 6,
        "duration_ms": 100,
        "loop": True,
        "layers": [
            {"id": "sky", "kind": "solid", "z": 0, "color": "#88bbff"},
            {
                "id": "canopy",
                "kind": "pgrid",
                "z": 1,
                "source": left_src,
                "allow_holes": True,
                "coverage_contract": {"contour_reserve_px": 1, "reserve_kernel": "cross4"},
                "details": [
                    {
                        "id": "right_clump",
                        "source": right_src,
                        "promote_to_layer": True,
                        "operators": [{"kind": "oscillate", "amp_x": 4.0, "amp_y": 0.0, "cycles_per_loop": 1}],
                    }
                ],
            },
        ],
    }
    sp1 = validate_scene_spec(raw_tear, base_dir=tmp_path)
    rend1 = render_scene_layers(sp1, base_dir=tmp_path)
    comp1, lf1 = composite_scene_frames(sp1, rend1)
    qa1 = evaluate_scene_qa(sp1, comp1, layer_frames=lf1, layer_meta=rend1["layer_meta"], detail_telemetry=rend1, base_dir=tmp_path)
    tears = [f for f in qa1["findings"] if f["code"] == "motion-coverage-tear"]
    assert len(tears) == 1
    assert tears[0]["tier"] == "tier2_contracts"
    assert tears[0]["evidence"]["unintended_exposure_px"] > 0
    assert tears[0]["evidence"]["unrelated_backdrop_overlap_px"] == tears[0]["evidence"]["unintended_exposure_px"]
    assert qa1["tier2_contracts"]["state"] == "FAIL"

    # Case 2: Add explicitly linked underpainting layer -> 0 unintended exposure, PASS_BACKED!
    raw_backed = {
        **raw_tear,
        "name": "canopy_backed",
        "layers": [
            {"id": "sky", "kind": "solid", "z": 0, "color": "#88bbff"},
            {"id": "canopy_underpaint", "kind": "pgrid", "z": 1, "source": back_src},
            {
                **raw_tear["layers"][1],
                "z": 2,
                "coverage_contract": {
                    "contour_reserve_px": 1,
                    "reserve_kernel": "cross4",
                    "backing_layers": ["canopy_underpaint"],
                },
            },
        ],
    }
    sp2 = validate_scene_spec(raw_backed, base_dir=tmp_path)
    rend2 = render_scene_layers(sp2, base_dir=tmp_path)
    comp2, lf2 = composite_scene_frames(sp2, rend2)
    qa2 = evaluate_scene_qa(sp2, comp2, layer_frames=lf2, layer_meta=rend2["layer_meta"], detail_telemetry=rend2, base_dir=tmp_path)
    assert not any(f["code"] == "motion-coverage-tear" for f in qa2["findings"])
    assert qa2["metrics"]["motion_coverage_integrity"]["canopy"]["worst_unintended_exposure_px"] == 0


def test_w1_scene_coverage_nonrigid_and_vacuous_emit_indeterminate(tmp_path: Path):
    """Single-part non-rigid wave_sway & vacuous thin strand emit INDETERMINATE, never silent PASS."""
    sq_src = _save_rect_pgrid(tmp_path / "sq.pgrid", 32, 32, (8, 8, 16, 16), "#448844")
    thin_src = _save_rect_pgrid(tmp_path / "thin.pgrid", 32, 32, (14, 4, 2, 24), "#448844")
    raw = {
        "schema": "pixelsmith-scene/1",
        "name": "cov_indeterminate",
        "canvas": {"width": 32, "height": 32},
        "frames": 4,
        "duration_ms": 100,
        "loop": True,
        "layers": [
            {
                "id": "sway_blob",
                "kind": "pgrid",
                "z": 0,
                "source": sq_src,
                "coverage_contract": {"contour_reserve_px": 1},
                "operators": [{"kind": "wave_sway", "axis": "x", "amplitude_px": 2.0}],
            },
            {
                "id": "thin_strand",
                "kind": "pgrid",
                "z": 1,
                "source": thin_src,
                "coverage_contract": {"contour_reserve_px": 1, "reserve_kernel": "box8"},
            },
        ],
    }
    sp = validate_scene_spec(raw, base_dir=tmp_path)
    rend = render_scene_layers(sp, base_dir=tmp_path)
    comp, lf = composite_scene_frames(sp, rend)
    qa = evaluate_scene_qa(sp, comp, layer_frames=lf, layer_meta=rend["layer_meta"], detail_telemetry=rend, base_dir=tmp_path)
    ind_layers = {c.get("layer") for c in qa["indeterminate_checks"] if c.get("check") == "motion-coverage-integrity"}
    assert "sway_blob" in ind_layers
    assert "thin_strand" in ind_layers
    assert not any(f["code"] == "motion-coverage-tear" for f in qa["findings"])
