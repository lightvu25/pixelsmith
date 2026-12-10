"""Comprehensive regression suite for Adaptive Exhaustive Multi-Frame Scene QA,
detector refinements (connectivity, allow_holes, alpha-dither provenance, overlays),
cross-frame identity tracking, randomized bit-exact differential verification,
CLI/evidence export, and read-only Golden Hour Valley diagnostics.
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pytest
from PIL import Image

from conftest import ROOT, make_spec
from pixelsmith.anatomy import SpecError, connected_components_mask
from pixelsmith.cli import main as cli_main
from pixelsmith.grid import Grid
from pixelsmith.qa import (
    SCENE_QA_DETECTOR_VERSION,
    _find_sealed_alpha_holes_8conn,
    _find_tiny_islands_and_main_masses_8conn,
    evaluate_scene_qa,
)
from pixelsmith.scene import (
    SCENE_SCHEMA,
    composite_scene_frames,
    load_scene_spec,
    render_scene_layers,
    validate_scene_spec,
)
from pixelsmith.visual_plan import (
    VisualPlanError,
    load_visual_plan,
    new_visual_plan,
    validate_visual_plan,
)


def _save_rgba(path: Path, arr: np.ndarray) -> str:
    Image.fromarray(arr.astype(np.uint8), mode="RGBA").save(path)
    return path.name


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _solid_block(
    w: int = 32,
    h: int = 32,
    rgba: Tuple[int, int, int, int] = (90, 140, 100, 255),
    box: Tuple[int, int, int, int] = (4, 4, 24, 24),
) -> np.ndarray:
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    x0, y0, x1, y1 = box
    arr[y0:y1, x0:x1] = rgba
    return arr


def _make_base_plan(
    *,
    strict_palette: bool = False,
    semantic_components: Optional[List[Dict[str, Any]]] = None,
    detail_hierarchy: Optional[List[Dict[str, Any]]] = None,
    materials: Optional[Dict[str, Any]] = None,
    intentional_clusters: Optional[List[Dict[str, Any]]] = None,
    allowed_holes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    plan = new_visual_plan(
        subject="scene_qa_fixture",
        palette_source="inline-test",
        light_dir="top-left",
    )
    plan["palette_light"]["strict_palette"] = strict_palette
    if semantic_components is not None:
        plan["semantic_components"] = semantic_components
    if detail_hierarchy is not None:
        plan["detail_hierarchy"] = detail_hierarchy
    if materials is not None:
        plan["materials"] = materials
    if intentional_clusters is not None:
        plan["pixel_grammar"]["intentional_clusters"] = intentional_clusters
    if allowed_holes is not None:
        plan["pixel_grammar"]["allowed_holes"] = allowed_holes
    return validate_visual_plan(plan)


def _run_scene(
    spec_raw: Dict[str, Any],
    *,
    base_dir: Optional[Path] = None,
    visual_plan: Optional[Dict[str, Any]] = None,
    plan_dir: Optional[Path] = None,
    ignored_codes: Iterable[str] = (),
    evidence_store: Optional[Dict[int, Dict[str, Any]]] = None,
    force_full_scan: bool = False,
    validated: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, Any], List[np.ndarray], Dict[str, List[np.ndarray]], Dict[int, Dict[str, Any]]]:
    spec = spec_raw if (validated or "_resolved_palette" in spec_raw or "asset_kind" in spec_raw) else validate_scene_spec(spec_raw, base_dir=base_dir)
    rendered = render_scene_layers(spec, base_dir=base_dir)
    comp, lframes = composite_scene_frames(spec, rendered)
    ev_out = evidence_store if evidence_store is not None else {}
    rep = evaluate_scene_qa(
        spec,
        comp,
        layer_frames=lframes,
        layer_meta=rendered["layer_meta"],
        visual_plan=visual_plan,
        detail_telemetry=rendered,
        base_dir=base_dir,
        plan_dir=plan_dir,
        ignored_codes=ignored_codes,
        evidence_store=ev_out,
        _force_full_scan=force_full_scan,
    )
    return rep, rendered, comp, lframes, ev_out


def _run_cli(*args: str) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli_main(list(args))
    return rc, out.getvalue(), err.getvalue()


def _bfs_holes_ref(op: np.ndarray, max_area: int = 8) -> List[List[Tuple[int, int]]]:
    """Reference full-frame 8-connected transparent cavity oracle (`(x, y)` coords, border-excluded)."""
    h, w = op.shape
    if not op.any() or op.all():
        return []
    tcomps = connected_components_mask(~op, 8)
    holes: List[List[Tuple[int, int]]] = []
    for tc in tcomps:
        if 1 <= len(tc) <= max_area:
            if any(x <= 0 or y <= 0 or x >= w - 1 or y >= h - 1 for x, y in tc):
                continue
            holes.append(tc)
    return holes


def _normalize_report_for_diff(rep: Dict[str, Any], ev_store: Dict[int, Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[int, Any]]:
    return copy.deepcopy(rep["findings"]), copy.deepcopy(ev_store)


# =============================================================================
# Test 1: P0-1 Tiny 3x3 ring, small cavities, border/diagonal parity & scatter orthogonality
# =============================================================================

def test_p0_1_tiny_3x3_ring_small_cavities_and_scatter_orthogonality(tmp_path: Path):
    # 1) Direct oracle parity on 3x3 opaque ring (8 opaque pixels around (1,1))
    ring3 = np.ones((3, 3), dtype=bool)
    ring3[1, 1] = False
    assert _find_sealed_alpha_holes_8conn(ring3) == [[(1, 1)]]
    assert _find_sealed_alpha_holes_8conn(ring3) == _bfs_holes_ref(ring3)

    # 2) Tiny 1x5, 2x2 canvases + 4px enclosed cross + border/diagonal escapes
    tiny1x5 = np.ones((1, 5), dtype=bool)
    tiny1x5[0, 2] = False
    assert _find_sealed_alpha_holes_8conn(tiny1x5) == _bfs_holes_ref(tiny1x5) == []

    tiny2x2 = np.ones((2, 2), dtype=bool)
    tiny2x2[0, 0] = False
    assert _find_sealed_alpha_holes_8conn(tiny2x2) == _bfs_holes_ref(tiny2x2) == []

    canvas = np.zeros((16, 16), dtype=bool)
    canvas[2:8, 2:8] = True
    canvas[4, 4:6] = False
    canvas[3:6, 5] = False  # 4px cross cavity
    # Diagonal escape cavity (transparent pixel at (12, 12) missing NW corner (11,11))
    canvas[10:15, 10:15] = True
    canvas[12, 12] = False
    canvas[11, 11] = False
    canvas[10, 11] = False
    assert _find_sealed_alpha_holes_8conn(canvas) == _bfs_holes_ref(canvas)

    # 3) Tiny 3x3 ring sprite in scene + scatter layer still catches interior pinhole!
    ring_rgba = np.zeros((16, 16, 4), dtype=np.uint8)
    ring_rgba[2:5, 2:5] = (180, 120, 80, 255)
    ring_rgba[3, 3] = (0, 0, 0, 0)  # only 8 opaque pixels!
    scatter_rgba = np.zeros((16, 16, 4), dtype=np.uint8)
    scatter_rgba[8:11, 8:11] = (90, 200, 120, 255)
    scatter_rgba[9, 9] = (0, 0, 0, 0)
    scatter_rgba[1, 12] = (90, 200, 120, 255)  # isolated scatter pixel

    spec = {
        "schema": SCENE_SCHEMA,
        "name": "tiny_ring_scatter",
        "canvas": {"width": 16, "height": 16},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [20, 25, 35, 255]},
            {"id": "ring", "kind": "sprite", "source": _save_rgba(tmp_path / "ring.png", ring_rgba)},
            {
                "id": "scatter_l",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "scatter.png", scatter_rgba),
                "connectivity_policy": "scatter",
            },
        ],
    }
    rep, _, _, _, _ = _run_scene(spec, base_dir=tmp_path)
    hole_layers = {f.get("layer") for f in rep["findings"] if f["code"] == "unexpected-alpha-hole"}
    disc_layers = {f.get("layer") for f in rep["findings"] if f["code"] == "disconnected-cluster"}
    assert "ring" in hole_layers, rep["findings"]
    assert "scatter_l" in hole_layers, "Scatter layer must still report enclosed alpha holes"
    assert "scatter_l" not in disc_layers, "Scatter layer connectivity exemption must remain intact"

    # Also prove legacy allow_disconnected=True preserves alpha-hole detection
    spec2 = copy.deepcopy(spec)
    del spec2["layers"][2]["connectivity_policy"]
    spec2["layers"][2]["allow_disconnected"] = True
    rep2, _, _, _, _ = _run_scene(spec2, base_dir=tmp_path)
    assert "scatter_l" in {f.get("layer") for f in rep2["findings"] if f["code"] == "unexpected-alpha-hole"}


# =============================================================================
# Test 2: P0-2 Explicit opt-in animated fragments + Frame-18 stray detection
# =============================================================================

def test_p0_2_explicit_opt_in_animated_fragments_and_frame18_stray(tmp_path: Path):
    base = _solid_block(32, 32, (70, 90, 120, 255), (4, 4, 26, 26))
    # Detail smoke: dynamic wrap_drift, opacity=180, dither -> isolated 1px fragment at (10,10) inside detail box
    base[10, 10] = (200, 210, 220, 180)
    base[12:15, 12:15] = (200, 210, 220, 180)
    foliage = np.zeros((32, 32, 4), dtype=np.uint8)
    foliage[6:24, 6:24] = (40, 150, 60, 255)
    foliage[8, 8] = (0, 0, 0, 0)
    foliage[27, 27] = (40, 150, 60, 255)  # isolated leaf tip inside detail mask [24,24,8,8]

    src_smoke = _save_rgba(tmp_path / "smoke_base.png", base)
    src_foliage = _save_rgba(tmp_path / "foliage_base.png", foliage)

    # A) Dynamic smoke/foliage/colors/micro WITHOUT connectivity_policy -> STILL FLAGGED
    spec_implicit = {
        "schema": SCENE_SCHEMA,
        "name": "no_implicit_exemption",
        "canvas": {"width": 32, "height": 32},
        "frames": 4,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {
                "id": "smoke_layer",
                "kind": "sprite",
                "semantic_role": "smoke",
                "opacity": 180,
                "source": src_smoke,
                "dither": {"matrix": 4, "levels": 4, "strength": 0.4},
                "details": [
                    {
                        "id": "smoke_puff",
                        "mask": [9, 9, 8, 8],
                        "backfill": "solid",
                        "backfill_color": [70, 90, 120, 255],
                        "motion_role": "dynamic",
                        "semantic_role": "smoke",
                        "operators": [{"kind": "wrap_drift", "dx_per_loop": 2, "dy_per_loop": 0}],
                    }
                ],
            },
            {
                "id": "foliage_layer",
                "kind": "sprite",
                "semantic_role": "foliage",
                "source": src_foliage,
                "details": [
                    {
                        "id": "leaf_tip",
                        "mask": [24, 24, 8, 8],
                        "backfill": "transparent",
                        "motion_role": "dynamic",
                        "semantic_role": "foliage",
                        "operators": [{"kind": "wave_sway", "amp_x": 1.0, "cycles_per_loop": 1}],
                    },
                    {
                        "id": "micro_spark",
                        "colors": [[200, 210, 220]],
                        "pixels": [[27, 27]],
                        "motion_role": "dynamic",
                        "operators": [{"kind": "oscillate", "amp_x": 1.0, "amp_y": 0.0, "cycles_per_loop": 1}],
                    },
                ],
            },
        ],
    }
    # Add an isolated pixel in smoke_layer outside main mass (at (1, 1)) AND make foliage_layer have an isolated pixel (27,27)
    plan_implicit = _make_base_plan(
        detail_hierarchy=[
            {"id": "smoke_puff", "scale": "micro", "motion_role": "dynamic", "layer_id": "smoke_layer"},
            {"id": "leaf_tip", "scale": "micro", "motion_role": "dynamic", "layer_id": "foliage_layer"},
            {"id": "micro_spark", "scale": "micro", "motion_role": "dynamic", "layer_id": "foliage_layer"},
        ]
    )
    rep_imp, _, _, _, _ = _run_scene(spec_implicit, base_dir=tmp_path, visual_plan=plan_implicit)
    disc_imp = [f for f in rep_imp["findings"] if f["code"] == "disconnected-cluster"]
    assert len(disc_imp) >= 1, "Dynamic smoke/foliage/micro details without connectivity_policy must be flagged"

    # B) Explicit opt-in on dynamic detail (non-promoted & promoted) exempts ONLY detail footprint;
    #    Frame 18 stray cluster outside declared footprint IS caught across 20 frames!
    frame_dir = tmp_path / "f18_frames"
    frame_dir.mkdir()
    frame_files: List[str] = []
    for fi in range(20):
        arr = np.zeros((32, 32, 4), dtype=np.uint8)
        arr[6:22, 6:22] = (110, 90, 80, 255)
        arr[2, 2] = (110, 90, 80, 255)  # inside smoke detail [1,1,6,6]
        if fi == 18:
            arr[29, 29] = (110, 90, 80, 255)  # outside smoke detail -> STRAY on F18!
            arr[29, 30] = (110, 90, 80, 255)
        fn = f"f_{fi:02d}.png"
        Image.fromarray(arr, mode="RGBA").save(frame_dir / fn)
        frame_files.append(f"f18_frames/{fn}")

    for promote in (False, True):
        spec_explicit = {
            "schema": SCENE_SCHEMA,
            "name": f"explicit_anim_frag_{promote}",
            "canvas": {"width": 32, "height": 32},
            "frames": 20,
            "fps": 10,
            "layers": [
                {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
                {
                    "id": "chimney",
                    "kind": "sprite",
                    "sources": frame_files,
                    "details": [
                        {
                            "id": "wisp",
                            "mask": [1, 1, 6, 6],
                            "backfill": "transparent",
                            "promote_to_layer": promote,
                            "motion_role": "dynamic",
                            "connectivity_policy": "allow_animated_fragments",
                            "operators": [{"kind": "oscillate", "amp_x": 1.0, "amp_y": 0.0, "cycles_per_loop": 1}],
                        }
                    ],
                },
            ],
        }
        rep_exp, _, _, _, _ = _run_scene(spec_explicit, base_dir=tmp_path)
        disc_exp = [f for f in rep_exp["findings"] if f["code"] == "disconnected-cluster"]
        assert len(disc_exp) == 1, f"Expected only the F18 stray cluster for promote={promote}, got {disc_exp}"
        assert disc_exp[0]["frames"] == [18]
        assert any(pt in ([29, 29], [30, 29]) for pt in disc_exp[0]["coords"])

    # C) Schema rejections on invalid allow_animated_fragments / contradictory policies
    bad_layer_spec = copy.deepcopy(spec_explicit)
    bad_layer_spec["layers"][1]["connectivity_policy"] = "allow_animated_fragments"
    with pytest.raises(SpecError):
        validate_scene_spec(bad_layer_spec, base_dir=tmp_path)

    for bad_role_spec_mod in (
        {"motion_role": "static"},
        {},  # omitted motion_role
        {"motion_role": "conditional", "condition_active": False},
        {"motion_role": "conditional"},
    ):
        s_bad = copy.deepcopy(spec_explicit)
        det = s_bad["layers"][1]["details"][0]
        det.pop("motion_role", None)
        det.pop("condition_active", None)
        det.update(bad_role_spec_mod)
        if bad_role_spec_mod.get("motion_role") == "static":
            det.pop("operators", None)
        with pytest.raises(SpecError):
            validate_scene_spec(s_bad, base_dir=tmp_path)

    contradictory = copy.deepcopy(spec_explicit)
    contradictory["layers"][1]["connectivity_policy"] = "connected"
    contradictory["layers"][1]["allow_disconnected"] = True
    with pytest.raises(SpecError):
        validate_scene_spec(contradictory, base_dir=tmp_path)

    with pytest.raises(VisualPlanError):
        _make_base_plan(
            semantic_components=[{"id": "c1", "category": "smoke", "connectivity_policy": "allow_animated_fragments"}]
        )
    with pytest.raises(VisualPlanError):
        _make_base_plan(
            semantic_components=[{"id": "c1", "category": "smoke", "connectivity_policy": "connected", "allow_disconnected": True}]
        )

    # Cross-file static mismatch emits Tier-2 invalid-connectivity-policy
    spec_ok_static_detail = {
        "schema": SCENE_SCHEMA,
        "name": "cross_file_mismatch",
        "canvas": {"width": 16, "height": 16},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {
                "id": "obj",
                "kind": "sprite",
                "connectivity_policy": "connected",
                "source": _save_rgba(tmp_path / "obj.png", _solid_block(16, 16, (90, 120, 150, 255), (2, 2, 14, 14))),
                "details": [{"id": "d_static", "mask": [3, 3, 4, 4], "backfill": "transparent", "motion_role": "static"}],
            },
        ],
    }
    plan_contradict = _make_base_plan(
        semantic_components=[{"id": "sc_obj", "category": "smoke", "layer_id": "obj", "detail_id": "d_static", "connectivity_policy": "allow_animated_fragments"}],
    )
    rep_icp, _, _, _, _ = _run_scene(spec_ok_static_detail, base_dir=tmp_path, visual_plan=plan_contradict)
    assert any(f["code"] == "invalid-connectivity-policy" for f in rep_icp["findings"])


# =============================================================================
# Test 3: P0-3 Exact allow_holes semantic scope model & ambiguity fallback
# =============================================================================

def test_p0_3_allow_holes_semantic_scope_model_and_ambiguity_fallback(tmp_path: Path):
    arr = np.zeros((40, 40, 4), dtype=np.uint8)
    arr[4:16, 26:38] = (130, 110, 90, 255)
    arr[8, 34] = (0, 0, 0, 0)  # outside accidental hole
    arr[18:26, 4:12] = (130, 110, 90, 255)
    arr[21, 6] = (0, 0, 0, 0)  # valid hole inside allow_holes detail mask [2, 16, 14, 12]
    arr[18:26, 20:28] = (140, 120, 100, 255)
    arr[21, 24] = (0, 0, 0, 0)  # parent-layer hole inside coarse ROI [18,16,15,12] NOT matching colors!
    arr[18:21, 29:32] = (220, 60, 60, 255)
    arr[19, 30] = (0, 0, 0, 0)  # valid hole framed by colors=[220,60,60]

    spec1 = {
        "schema": SCENE_SCHEMA,
        "name": "allow_holes_scope",
        "canvas": {"width": 40, "height": 40},
        "frames": 4,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [10, 15, 20, 255]},
            {
                "id": "prop_layer",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "prop.png", arr),
                "details": [
                    {
                        "id": "swaying_arch",
                        "mask": [2, 16, 14, 12],
                        "backfill": "transparent",
                        "allow_holes": True,
                        "motion_role": "dynamic",
                        "operators": [
                            {"kind": "wave_sway", "amp_x": 1.0, "cycles_per_loop": 1, "bbox_normalize": True},
                            {"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0, "cycles_per_loop": 1},
                        ],
                    },
                    {
                        "id": "colored_ornament",
                        "mask": [18, 16, 15, 12],
                        "colors": [[220, 60, 60]],
                        "backfill": "transparent",
                        "allow_holes": True,
                        "motion_role": "static",
                    },
                ],
            },
        ],
    }
    rep1, _, _, _, ev1 = _run_scene(spec1, base_dir=tmp_path)
    hole_idxs = [i for i, f in enumerate(rep1["findings"]) if f["code"] == "unexpected-alpha-hole"]
    assert len(hole_idxs) == 1
    found_pts = {tuple(pt) for pf in ev1[hole_idxs[0]]["per_frame"].values() for pt in pf["coords"]}
    assert (34, 8) in found_pts, "Outside accidental hole must be detected"
    assert (24, 21) in found_pts, "Parent-layer hole inside coarse ROI of colors-filtered detail must STILL be detected"
    assert (30, 19) not in found_pts, "Hole framed by allow_holes colors-filtered detail must be exempted"
    assert all(not (3 <= px <= 13 and 17 <= py <= 27) for px, py in found_pts)

    # Subcase (3): Adjacent semantic components (comp_A allow_holes=True, comp_B allow_holes=False)
    adj = np.zeros((32, 32, 4), dtype=np.uint8)
    adj[4:20, 2:30] = (150, 150, 150, 255)
    adj[10, 8] = (0, 0, 0, 0)       # inside comp_A [2..16) -> EXEMPT
    adj[10, 22] = (0, 0, 0, 0)      # inside comp_B [16..30) -> CONFIRMED
    adj[10, 15:17] = (0, 0, 0, 0)   # 2px hole straddling x=15 and x=16 -> AMBIGUOUS!
    spec3 = {
        "schema": SCENE_SCHEMA,
        "name": "adjacent_components_straddle",
        "canvas": {"width": 32, "height": 32},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [10, 15, 20, 255]},
            {"id": "wall", "kind": "sprite", "source": _save_rgba(tmp_path / "adj.png", adj)},
        ],
    }
    plan3 = _make_base_plan(
        semantic_components=[
            {"id": "comp_A", "category": "architecture", "layer_id": "wall", "mask": [2, 4, 14, 16], "allow_holes": True},
            {"id": "comp_B", "category": "architecture", "layer_id": "wall", "mask": [16, 4, 14, 16], "allow_holes": False},
        ]
    )
    rep3, _, _, _, _ = _run_scene(spec3, base_dir=tmp_path, visual_plan=plan3)
    h3 = [f for f in rep3["findings"] if f["code"] == "unexpected-alpha-hole"]
    assert len(h3) == 2, f"Expected 2 separate hole findings, got {h3}"
    confirmed3 = [f for f in h3 if f["evidence"]["hole_bucket_kind"] == "confirmed"]
    ambig3 = [f for f in h3 if f["evidence"]["hole_bucket_kind"] == "ambiguous_ownership"]
    assert len(confirmed3) == 1 and confirmed3[0]["disposition"] == "suspected_defect"
    assert len(ambig3) == 1 and ambig3[0]["disposition"] == "review_required"
    assert ambig3[0]["evidence"]["ambiguous_hole_ownership"] is True
    assert ambig3[0]["evidence"]["candidate_allow_holes_owners"] == ["comp_A"]

    # Subcase (4): Moving detail_id-linked semantic_component with disconnected opaque pillars framing negative space
    pillar = np.zeros((32, 32, 4), dtype=np.uint8)
    pillar[4:16, 4:7] = (120, 100, 80, 255)
    pillar[4:16, 11:14] = (120, 100, 80, 255)
    pillar[4:6, 4:14] = (120, 100, 80, 255)
    pillar[14:16, 4:14] = (120, 100, 80, 255)
    spec4 = {
        "schema": SCENE_SCHEMA,
        "name": "moving_linked_sc_and_pillars",
        "canvas": {"width": 32, "height": 32},
        "frames": 4,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [10, 15, 20, 255]},
            {
                "id": "gate",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "gate.png", pillar),
                "details": [
                    {
                        "id": "arch_det",
                        "mask": [3, 3, 12, 14],
                        "backfill": "transparent",
                        "motion_role": "dynamic",
                        "operators": [{"kind": "oscillate", "amp_x": 4.0, "amp_y": 0.0, "cycles_per_loop": 1}],
                    }
                ],
            },
        ],
    }
    plan4 = _make_base_plan(
        semantic_components=[
            {"id": "sc_arch", "category": "architecture", "layer_id": "gate", "detail_id": "arch_det", "mask": [3, 3, 12, 14], "allow_holes": True}
        ]
    )
    rep4, _, _, _, _ = _run_scene(spec4, base_dir=tmp_path, visual_plan=plan4)
    assert not any(f["code"] == "component-mask-empty" for f in rep4["findings"])
    assert not any(f["code"] == "unexpected-alpha-hole" for f in rep4["findings"])

    # Subcase (5a): Sibling child detail (via parent_id) allow_holes=False overrides ancestor allow_holes=True
    # including straddle across allow_holes=False nested child AND detail_telemetry=None spec-walk!
    nested = np.zeros((32, 32, 4), dtype=np.uint8)
    nested[2:28, 2:28] = (110, 130, 110, 255)
    nested[10, 10] = (0, 0, 0, 0)       # inside canopy_group allow_holes=True [2,2,26,26] -> EXEMPT
    nested[20, 20] = (0, 0, 0, 0)       # inside solid_trunk allow_holes=False [16,16,10,10] -> CONFIRMED
    nested[15:17, 20] = (0, 0, 0, 0)    # straddles y=15 and y=16 -> AMBIGUOUS!
    spec5_raw = {
        "schema": SCENE_SCHEMA,
        "name": "nested_child_deny_override",
        "canvas": {"width": 32, "height": 32},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [10, 15, 20, 255]},
            {
                "id": "forest",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "nested.png", nested),
                "details": [
                    {
                        "id": "canopy_group",
                        "mask": [2, 2, 26, 26],
                        "backfill": "transparent",
                        "allow_holes": True,
                        "promote_to_layer": True,
                        "motion_role": "static",
                    },
                    {
                        "id": "solid_trunk",
                        "parent_id": "canopy_group",
                        "mask": [16, 16, 10, 10],
                        "backfill": "solid",
                        "backfill_color": [110, 130, 110, 255],
                        "allow_holes": False,
                        "motion_role": "static",
                    },
                ],
            },
        ],
    }
    rep5, rendered5, comp5, lframes5, _ = _run_scene(spec5_raw, base_dir=tmp_path)
    h5 = [f for f in rep5["findings"] if f["code"] == "unexpected-alpha-hole"]
    assert {f["evidence"]["hole_bucket_kind"] for f in h5} == {"confirmed", "ambiguous_ownership"}

    rep5_no_tel = evaluate_scene_qa(
        validate_scene_spec(spec5_raw, base_dir=tmp_path),
        comp5,
        layer_frames=lframes5,
        layer_meta=rendered5["layer_meta"],
        detail_telemetry=None,
        base_dir=tmp_path,
    )
    h5_nt = [f for f in rep5_no_tel["findings"] if f["code"] == "unexpected-alpha-hole"]
    assert any(f["evidence"]["hole_bucket_kind"] == "confirmed" for f in h5_nt)
    assert any(f["evidence"]["hole_bucket_kind"] == "ambiguous_ownership" for f in h5_nt)

    # Subcase (5b): Under-specified semantic_component(layer_id=..., allow_holes=True) without mask/detail_id
    simple = _solid_block(16, 16, (120, 120, 120, 255), (2, 2, 14, 14))
    simple[8, 8] = (0, 0, 0, 0)
    spec5c = {
        "schema": SCENE_SCHEMA,
        "name": "underspecified_allow_holes",
        "canvas": {"width": 16, "height": 16},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [10, 15, 20, 255]},
            {"id": "slab", "kind": "sprite", "source": _save_rgba(tmp_path / "simple.png", simple)},
        ],
    }
    plan5c = _make_base_plan(
        semantic_components=[{"id": "amb_sc", "category": "architecture", "layer_id": "slab", "allow_holes": True}]
    )
    rep5c, _, _, _, _ = _run_scene(spec5c, base_dir=tmp_path, visual_plan=plan5c)
    assert any(c.get("check") == "allow-holes-scope-ambiguous" for c in rep5c["indeterminate_checks"])
    amb_holes = [f for f in rep5c["findings"] if f["code"] == "unexpected-alpha-hole"]
    assert len(amb_holes) == 1 and amb_holes[0]["disposition"] == "suspected_defect"


# =============================================================================
# Test 4: Alpha-hole translucent and non-normal layers eligibility
# =============================================================================

def test_alpha_hole_translucent_and_non_normal_layers_eligibility(tmp_path: Path):
    ghost = _solid_block(16, 16, (180, 220, 255, 255), (2, 2, 14, 14))
    ghost[6, 6] = (0, 0, 0, 0)
    shield = _solid_block(16, 16, (100, 180, 255, 255), (2, 2, 14, 14))
    shield[7, 7] = (0, 0, 0, 0)
    shadow = _solid_block(16, 16, (40, 40, 70, 255), (2, 2, 14, 14))
    shadow[8, 8] = (0, 0, 0, 0)

    stipple = np.full((32, 32, 4), (240, 210, 120, 255), dtype=np.uint8)
    count1 = 0
    for y in range(2, 30, 3):
        for x in range(2, 30, 3):
            if count1 < 40:
                stipple[y, x] = (0, 0, 0, 0)
                count1 += 1

    mixed = np.full((64, 64, 4), (240, 210, 120, 255), dtype=np.uint8)
    placed = 0
    for y in range(2, 28, 3):
        for x in range(2, 60, 3):
            if placed < 32:
                mixed[y, x] = (0, 0, 0, 0)
                placed += 1
    for i in range(10):
        xx = 3 + i * 5
        mixed[36:38, xx:xx + 2] = (0, 0, 0, 0)

    spec = {
        "schema": SCENE_SCHEMA,
        "name": "translucent_alpha_holes",
        "canvas": {"width": 64, "height": 64},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {"id": "ghost", "kind": "sprite", "opacity": 160, "source": _save_rgba(tmp_path / "ghost.png", ghost)},
            {"id": "shield", "kind": "sprite", "blend_mode": "screen", "source": _save_rgba(tmp_path / "shield.png", shield)},
            {"id": "shadow", "kind": "sprite", "blend_mode": "multiply", "source": _save_rgba(tmp_path / "shadow.png", shadow)},
            {"id": "stipple", "kind": "sprite", "blend_mode": "screen", "opacity": 100, "source": _save_rgba(tmp_path / "stipple.png", stipple)},
            {"id": "mixed", "kind": "sprite", "blend_mode": "screen", "opacity": 120, "source": _save_rgba(tmp_path / "mixed.png", mixed)},
        ],
    }
    rep, _, _, _, _ = _run_scene(spec, base_dir=tmp_path)
    by_layer = {f["layer"]: f for f in rep["findings"] if f["code"] == "unexpected-alpha-hole"}
    for lid in ("ghost", "shield", "shadow"):
        assert lid in by_layer
        assert by_layer[lid]["disposition"] == "suspected_defect"
        assert by_layer[lid]["evidence"]["is_translucent_or_non_normal_layer"] is True
    assert by_layer["stipple"]["disposition"] == "review_required"
    assert by_layer["stipple"]["evidence"]["likely_alpha_stipple"] is True
    assert by_layer["mixed"]["disposition"] == "suspected_defect"
    assert by_layer["mixed"]["evidence"].get("likely_alpha_stipple", False) is False


# =============================================================================
# Test 5: Exact Per-Frame Alpha-Dither Pixel Provenance (All 8 Mandatory Cases)
# =============================================================================

def _make_dither_alpha_gradient_sprite(w: int = 32, h: int = 32) -> np.ndarray:
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[2:14, 2:30] = (180, 140, 100, 255)
    arr[16:30, 2:30] = (140, 170, 210, 45)
    arr[16:18, 2:30, 3] = 255
    arr[28:30, 2:30, 3] = 255
    arr[16:30, 2:4, 3] = 255
    arr[16:30, 28:30, 3] = 255
    return arr


def test_alpha_dither_exact_pixel_provenance_all_eight_cases(tmp_path: Path):
    # Case (1) & (2): Valid alpha dither (rest anchor_uv=True + deferred anchor_uv=False, rigid move, wave_sway)
    # vs same-layer unrelated pinhole at (10, 8)
    arr1 = _make_dither_alpha_gradient_sprite(32, 32)
    arr1[8, 10] = (0, 0, 0, 0)  # unrelated pinhole in solid opaque top region!
    for anchor_uv in (True, False):
        spec1 = {
            "schema": SCENE_SCHEMA,
            "name": f"dither_prov_case12_{anchor_uv}",
            "canvas": {"width": 36, "height": 36},
            "frames": 4,
            "fps": 8,
            "layers": [
                {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
                {
                    "id": "mist",
                    "kind": "sprite",
                    "source": _save_rgba(tmp_path / f"mist_{anchor_uv}.png", arr1),
                    "dither": {"matrix": 4, "levels": 2, "strength": 1.0, "dither_alpha": True, "anchor_uv": anchor_uv},
                    "operators": [
                        {"kind": "wave_sway", "amp_x": 1.0, "cycles_per_loop": 1},
                        {"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0, "cycles_per_loop": 1},
                    ],
                },
            ],
        }
        rep_opt, rendered, _, _, ev_opt = _run_scene(spec1, base_dir=tmp_path)
        rep_full, _, _, _, ev_full = _run_scene(spec1, base_dir=tmp_path, force_full_scan=True)
        assert _normalize_report_for_diff(rep_opt, ev_opt) == _normalize_report_for_diff(rep_full, ev_full)

        prov = rendered["dither_alpha_provenance"]["mist"]
        assert all(p["valid"] for p in prov)
        assert any(m.any() for m in rendered["dither_alpha_exemption_masks"]["mist"])
        hole_idxs = [i for i, f in enumerate(rep_opt["findings"]) if f["code"] == "unexpected-alpha-hole" and f.get("layer") == "mist"]
        assert len(hole_idxs) >= 1
        all_f_pts = []
        for hi in hole_idxs:
            assert rep_opt["findings"][hi]["disposition"] == "suspected_defect"
            for fev_h in ev_opt[hi]["per_frame"].values():
                pts_h = [tuple(p) for p in fev_h["coords"]]
                all_f_pts.extend(pts_h)
                assert all(py < 18 for _, py in pts_h), f"Dither-created holes in band y>=18 must be exempted, got {pts_h}"
        assert len(all_f_pts) == 4, f"Expected 1 top pinhole per frame, got {all_f_pts}"

    # Case (3) & (4): Pre-existing transparency & Partial overlap (1 pre-existing + 1 dither-created adjacent)
    arr34 = _solid_block(32, 32, (180, 140, 100, 255), (2, 2, 30, 30))
    arr34[6, 6] = (0, 0, 0, 0)  # isolated pre-existing pinhole
    # Put 1 isolated partial-alpha pixel at (18, 18) inside opaque solid block so Bayer dither drops (18, 18) -> 0
    arr34[18, 18] = (140, 170, 210, 30)
    probe_spec = {
        "schema": SCENE_SCHEMA,
        "name": "probe",
        "canvas": {"width": 32, "height": 32},
        "frames": 1,
        "fps": 8,
        "layers": [{"id": "m", "kind": "sprite", "source": _save_rgba(tmp_path / "probe.png", arr34), "dither": {"matrix": 4, "levels": 2, "strength": 1.0, "dither_alpha": True}}],
    }
    probe_r = render_scene_layers(validate_scene_spec(probe_spec, base_dir=tmp_path), base_dir=tmp_path)
    prov_mask = probe_r["dither_alpha_exemption_masks"]["m"][0]
    ys_d, xs_d = np.where(prov_mask)
    assert len(ys_d) > 0
    dy0, dx0 = int(ys_d[0]), int(xs_d[0])
    adj_x = dx0 + 1 if (not prov_mask[dy0, dx0 + 1] and arr34[dy0, dx0 + 1, 3] > 0) else dx0 - 1
    arr34[dy0, adj_x] = (0, 0, 0, 0)  # 2px cavity = 1 pre-existing + 1 dither-created!
    spec34 = {
        "schema": SCENE_SCHEMA,
        "name": "preexisting_and_partial_overlap",
        "canvas": {"width": 32, "height": 32},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {"id": "m", "kind": "sprite", "source": _save_rgba(tmp_path / "arr34.png", arr34), "dither": {"matrix": 4, "levels": 2, "strength": 1.0, "dither_alpha": True}},
        ],
    }
    rep34, _, _, _, ev34 = _run_scene(spec34, base_dir=tmp_path)
    hi34 = [i for i, f in enumerate(rep34["findings"]) if f["code"] == "unexpected-alpha-hole"]
    assert len(hi34) == 1
    pts34 = set(map(tuple, ev34[hi34[0]]["per_frame"][0]["coords"]))
    assert (6, 6) in pts34
    assert (adj_x, dy0) in pts34 and (dx0, dy0) in pts34
    assert rep34["findings"][hi34[0]]["evidence"]["partial_dither_alpha_overlap_holes"] >= 1

    # Case (5): Frame-specific activation (dither_pulse with dither_alpha=True across 8 frames)
    p5_dir = tmp_path / "pulse_f"
    p5_dir.mkdir()
    p5_files: List[str] = []
    for fi in range(8):
        a = _make_dither_alpha_gradient_sprite(24, 24)
        a[16:22, 2:22, 3] = 200
        a[16:18, 2:22, 3] = 255
        a[20:22, 2:22, 3] = 255
        a[16:22, 2:4, 3] = 255
        a[16:22, 20:22, 3] = 255
        if fi == 2:
            a[6, 6] = (0, 0, 0, 0)
        fn = f"pf_{fi}.png"
        Image.fromarray(a, mode="RGBA").save(p5_dir / fn)
        p5_files.append(f"pulse_f/{fn}")
    spec5 = {
        "schema": SCENE_SCHEMA,
        "name": "dither_pulse_frame_specific",
        "canvas": {"width": 24, "height": 24},
        "frames": 8,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {
                "id": "pulsing",
                "kind": "sprite",
                "sources": p5_files,
                "operators": [{"kind": "dither_pulse", "matrix": 4, "levels": 3, "strength": 0.6, "bias_amp": 0.45, "cycles_per_loop": 2, "dither_alpha": True}],
            },
        ],
    }
    rep5, _, _, _, ev5 = _run_scene(spec5, base_dir=tmp_path)
    assert any(
        2 in ev5[i]["per_frame"] and (6, 6) in [tuple(p) for p in ev5[i]["per_frame"][2]["coords"]]
        for i, f in enumerate(rep5["findings"]) if f["code"] == "unexpected-alpha-hole"
    )

    # Case (6): Region-specific activation — non-promoted detail dither_alpha=True does NOT exempt parent pinhole
    arr6 = _solid_block(32, 32, (120, 140, 160, 255), (2, 2, 30, 30))
    arr6[18:28, 4:28, 3] = 90
    arr6[18:20, 4:28, 3] = 255
    arr6[26:28, 4:28, 3] = 255
    arr6[18:28, 4:6, 3] = 255
    arr6[18:28, 26:28, 3] = 255
    arr6[6, 15] = (0, 0, 0, 0)  # parent pinhole outside detail!
    spec6 = {
        "schema": SCENE_SCHEMA,
        "name": "region_dither_alpha",
        "canvas": {"width": 32, "height": 32},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {
                "id": "combo",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "arr6.png", arr6),
                "details": [
                    {
                        "id": "sub_mist",
                        "mask": [4, 18, 24, 10],
                        "backfill": "transparent",
                        "motion_role": "static",
                        "dither": {"matrix": 4, "levels": 4, "strength": 0.5, "dither_alpha": True},
                    }
                ],
            },
        ],
    }
    rep6, _, _, _, ev6 = _run_scene(spec6, base_dir=tmp_path)
    hi6 = [i for i, f in enumerate(rep6["findings"]) if f["code"] == "unexpected-alpha-hole"]
    assert len(hi6) == 1
    assert set(map(tuple, ev6[hi6[0]]["per_frame"][0]["coords"])) == {(15, 6)}

    # Case (7): Cache invalidation & exact reuse + empty wave_sway guard
    arr7 = np.zeros((24, 24, 4), dtype=np.uint8)
    arr7[6:18, 6:18] = (140, 170, 200, 90)
    spec7 = {
        "schema": SCENE_SCHEMA,
        "name": "dither_cache_reuse",
        "canvas": {"width": 24, "height": 24},
        "frames": 8,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {
                "id": "d_l",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "arr7.png", arr7),
                "dither": {"matrix": 4, "levels": 4, "strength": 0.5, "dither_alpha": True},
            },
            {
                "id": "p_l",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "arr7p.png", arr7),
                "operators": [{"kind": "dither_pulse", "matrix": 4, "levels": 4, "strength": 0.5, "bias_amp": 0.25, "cycles_per_loop": 2, "dither_alpha": True}],
            },
            {
                "id": "empty_sway",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "arr7e.png", _solid_block(24, 24, (120, 120, 120, 40), (6, 6, 18, 18))),
                "operators": [
                    {"kind": "dither_pulse", "matrix": 2, "levels": 2, "strength": 1.0, "bias_amp": 0.99, "cycles_per_loop": 1, "dither_alpha": True},
                    {"kind": "wave_sway", "amp_x": 1.0, "cycles_per_loop": 1, "bbox_normalize": True},
                ],
            },
        ],
    }
    rep7, rendered7, _, _, _ = _run_scene(spec7, base_dir=tmp_path)
    fc7 = rep7["metrics"]["frame_coverage"]["layers"]
    assert fc7["d_l"]["hole_cache_hits"] == 7 and fc7["d_l"]["hole_cache_misses"] == 1
    assert fc7["p_l"]["hole_cache_hits"] >= 1, f"Expected F0/F4 cache reuse via _canon_float, got {fc7['p_l']}"
    assert all(p["valid"] for p in rendered7["dither_alpha_provenance"]["empty_sway"])

    # Case (8): No-provenance fallback
    spec8a_raw = {
        "schema": SCENE_SCHEMA,
        "name": "no_tel_dither",
        "canvas": {"width": 24, "height": 24},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {
                "id": "top",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "arr8.png", arr1[:24, :24]),
                "details": [
                    {
                        "id": "prom",
                        "mask": [2, 2, 20, 20],
                        "backfill": "transparent",
                        "promote_to_layer": True,
                        "motion_role": "static",
                    },
                    {
                        "id": "sub_d",
                        "parent_id": "prom",
                        "mask": [4, 4, 16, 16],
                        "backfill": "transparent",
                        "motion_role": "static",
                        "dither": {"matrix": 4, "levels": 2, "strength": 1.0, "dither_alpha": True},
                    },
                ],
            },
        ],
    }
    s8a = validate_scene_spec(spec8a_raw, base_dir=tmp_path)
    r8a = render_scene_layers(s8a, base_dir=tmp_path)
    c8a, lf8a = composite_scene_frames(s8a, r8a)
    rep8a = evaluate_scene_qa(s8a, c8a, layer_frames=lf8a, layer_meta=r8a["layer_meta"], detail_telemetry=None, base_dir=tmp_path)
    assert any(c.get("check") == "dither-alpha-provenance-unavailable" for c in rep8a["indeterminate_checks"])
    assert any(f["code"] == "unexpected-alpha-hole" and f["disposition"] == "review_required" and f["evidence"]["dither_alpha_provenance_valid"] is False for f in rep8a["findings"])

    spec8b_raw = {
        "schema": SCENE_SCHEMA,
        "name": "post_dither_shift",
        "canvas": {"width": 24, "height": 24},
        "frames": 2,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {
                "id": "shifty",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "arr8b.png", _make_dither_alpha_gradient_sprite(24, 24)),
                "dither": {"matrix": 4, "levels": 2, "strength": 1.0, "dither_alpha": True},
                "operators": [{"kind": "pixel_pulse", "mode": "shift", "shift_px": 1, "cycles_per_loop": 1}],
            },
        ],
    }
    rep8b, r8b, _, _, _ = _run_scene(spec8b_raw, base_dir=tmp_path)
    assert r8b["dither_alpha_provenance"]["shifty"][0]["reason"] == "post_dither_non_invertible_shift"
    assert any(c.get("check") == "dither-alpha-provenance-unavailable" for c in rep8b["indeterminate_checks"])

    s8c = validate_scene_spec({
        "schema": SCENE_SCHEMA,
        "name": "post_mutate_alpha",
        "canvas": {"width": 24, "height": 24},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {"id": "d", "kind": "sprite", "source": _save_rgba(tmp_path / "arr8c.png", _make_dither_alpha_gradient_sprite(24, 24)), "dither": {"matrix": 4, "levels": 2, "strength": 1.0, "dither_alpha": True}},
        ],
    }, base_dir=tmp_path)
    r8c = render_scene_layers(s8c, base_dir=tmp_path)
    c8c, lf8c = composite_scene_frames(s8c, r8c)
    lf8c["d"][0][6, 6] = (0, 0, 0, 0)
    rep8c = evaluate_scene_qa(s8c, c8c, layer_frames=lf8c, layer_meta=r8c["layer_meta"], detail_telemetry=r8c, base_dir=tmp_path)
    assert any(c.get("check") == "dither-alpha-provenance-unavailable" for c in rep8c["indeterminate_checks"])
    assert any(f["evidence"].get("dither_alpha_provenance_reason") == "raster_alpha_mismatch_post_render" for f in rep8c["findings"] if f["code"] == "unexpected-alpha-hole")


# =============================================================================
# Test 6: P1-1 Per-frame evidence, two-pass max-clusters cap, and --ignore sync
# =============================================================================

def test_p1_1_per_frame_evidence_moving_defect_two_pass_cap_and_ignore_sync(tmp_path: Path):
    arr = np.zeros((32, 80, 4), dtype=np.uint8)
    arr[4:28, 2:56] = (100, 120, 140, 255)
    # 3 holes spaced >= 20px apart (> cluster_gap_px=16) so each frame has 3 distinct clusters -> 3 * 19 = 57 clusters
    arr[8, 6] = (0, 0, 0, 0)
    arr[14, 28] = (0, 0, 0, 0)
    arr[20, 50] = (0, 0, 0, 0)

    scene_path = tmp_path / "scene.json"
    scene_path.write_text(json.dumps({
        "schema": SCENE_SCHEMA,
        "name": "moving_evidence",
        "canvas": {"width": 80, "height": 32},
        "frames": 19,
        "fps": 10,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {
                "id": "plate",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "plate.png", arr),
                "operators": [{"kind": "wrap_drift", "dx_per_loop": 19, "dy_per_loop": 0}],
            },
        ],
    }))

    ev_all = tmp_path / "ev_all"
    rc, out, err = _run_cli("qa", str(scene_path), "--json", "--evidence-dir", str(ev_all), "--evidence-max-clusters", "0")
    assert rc in (0, 1), err
    payload_all = json.loads(out)
    idx_all = json.loads((ev_all / "evidence_index.json").read_text(encoding="utf-8"))
    hole_entries = [e for e in idx_all["findings"] if e["code"] == "unexpected-alpha-hole"]
    assert len(hole_entries) == 1
    e0 = hole_entries[0]
    assert e0["frame_occurrences_total"] == 19
    assert e0["frame_occurrences_exported"] == 19
    assert e0["frame_occurrences_omitted"] == 0
    assert e0["clusters_total"] == 57
    assert e0["clusters_exported"] == 57
    assert e0["clusters_omitted"] == 0
    assert (ev_all / "overview_f0.png").is_file()
    assert (ev_all / "overview_f18.png").is_file()
    c_f0 = [c for c in e0["crops"] if c["frame"] == 0]
    c_f18 = [c for c in e0["crops"] if c["frame"] == 18]
    assert len(c_f0) == 3 and len(c_f18) == 3
    assert c_f0[0]["bbox"] != c_f18[0]["bbox"]

    ev_cap = tmp_path / "ev_cap"
    rc_c, _, _ = _run_cli("qa", str(scene_path), "--json", "--evidence-dir", str(ev_cap), "--evidence-max-clusters", "2")
    assert rc_c in (0, 1)
    idx_cap = json.loads((ev_cap / "evidence_index.json").read_text(encoding="utf-8"))
    ec = [e for e in idx_cap["findings"] if e["code"] == "unexpected-alpha-hole"][0]
    assert ec["frame_occurrences_exported"] == 2
    assert ec["frame_occurrences_omitted"] == 17
    assert ec["clusters_exported"] == 2
    assert ec["clusters_omitted"] == 55
    assert [c["frame"] for c in ec["crops"]] == [0, 18]
    assert ec["frame_occurrences_exported"] + ec["frame_occurrences_omitted"] == ec["frame_occurrences_total"]
    assert ec["clusters_exported"] + ec["clusters_omitted"] == ec["clusters_total"]
    assert len(ec["omitted_cluster_bboxes"]) == 55
    assert len(ec["omitted_frame_occurrences"]) == 17

    first_code = payload_all["findings"][0]["code"]
    ev_ign = tmp_path / "ev_ign"
    rc_i, out_i, _ = _run_cli("qa", str(scene_path), "--json", "--ignore", first_code, "--evidence-dir", str(ev_ign))
    assert rc_i in (0, 1)
    rep_i = json.loads(out_i)
    idx_i = json.loads((ev_ign / "evidence_index.json").read_text(encoding="utf-8"))
    assert [f["code"] for f in rep_i["findings"]] == [e["code"] for e in idx_i["findings"]]
    assert [e["index"] for e in idx_i["findings"]] == list(range(len(rep_i["findings"])))

    # .pgrid and spec.json --ignore + --evidence-dir sync
    g = Grid.blank(16, 16, [(0, 0, 0), (80, 160, 90), (200, 60, 60)])
    g.data[4:12, 4:12] = 1
    g.data[1, 1] = 2
    pg_path = tmp_path / "m.pgrid"
    pg_path.write_text(g.to_text(), encoding="utf-8")
    rc_pg, out_pg, _ = _run_cli("qa", str(pg_path), "--json", "--evidence-dir", str(tmp_path / "ev_pg"))
    assert rc_pg in (0, 1)
    rep_pg = json.loads(out_pg)
    if rep_pg["findings"]:
        ign_pg_code = rep_pg["findings"][0]["code"]
        ev_pg_i = tmp_path / "ev_pg_ign"
        rc_pg2, out_pg2, _ = _run_cli("qa", str(pg_path), "--json", "--ignore", ign_pg_code, "--evidence-dir", str(ev_pg_i))
        assert rc_pg2 in (0, 1)
        idx_pg2 = json.loads((ev_pg_i / "evidence_index.json").read_text(encoding="utf-8"))
        assert [f["code"] for f in json.loads(out_pg2)["findings"]] == [e["code"] for e in idx_pg2["findings"]]

    spec_p = make_spec(tmp_path, pg_path, [("idle_0", "master", None), ("idle_1", "idle_0", "set 2,2 2\n")])
    rc_sp, out_sp, err_sp = _run_cli("qa", str(spec_p), "--json", "--evidence-dir", str(tmp_path / "ev_sp"))
    assert rc_sp in (0, 1), err_sp
    rep_sp = json.loads(out_sp)
    if rep_sp["findings"]:
        ign_sp_code = rep_sp["findings"][0]["code"]
        ev_sp_i = tmp_path / "ev_sp_ign"
        rc_sp2, out_sp2, _ = _run_cli("qa", str(spec_p), "--json", "--ignore", ign_sp_code, "--evidence-dir", str(ev_sp_i))
        assert rc_sp2 in (0, 1)
        idx_sp2 = json.loads((ev_sp_i / "evidence_index.json").read_text(encoding="utf-8"))
        assert [f["code"] for f in json.loads(out_sp2)["findings"]] == [e["code"] for e in idx_sp2["findings"]]


# =============================================================================
# Test 7: Cross-frame identity tracking (nearby, moving, disappearing, new)
# =============================================================================

def test_identity_tracking_nearby_moving_disappearing_and_new_defects(tmp_path: Path):
    dn_dir = tmp_path / "dn"
    dn_dir.mkdir()
    dis_new_files = []
    for fi in range(4):
        a = _solid_block(32, 32, (120, 130, 140, 255), (2, 2, 30, 14))
        if fi < 2:
            a[8, 10] = (0, 0, 0, 0)
        else:
            a[10, 10] = (0, 0, 0, 0)  # 2px away (inside old 8px heuristic!) -> ZERO mask overlap!
        fn = f"dn_{fi}.png"
        Image.fromarray(a, mode="RGBA").save(dn_dir / fn)
        dis_new_files.append(f"dn/{fn}")

    # Two nearby layers whose holes are 3px apart -> never merged
    near1 = _solid_block(32, 32, (120, 130, 140, 255), (2, 2, 30, 14))
    near1[6, 6] = (0, 0, 0, 0)
    near2 = _solid_block(32, 32, (120, 130, 140, 255), (2, 2, 30, 14))
    near2[6, 9] = (0, 0, 0, 0)

    # Disjoint lower half (y=16..31) for moving layers so dn_l's occlusion stays identical F0..F3
    mv = _solid_block(16, 16, (130, 150, 110, 255), (2, 2, 14, 14))
    mv[8, 8] = (0, 0, 0, 0)

    spec_dn = {
        "schema": SCENE_SCHEMA,
        "name": "dn_only",
        "canvas": {"width": 32, "height": 32},
        "frames": 4,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {"id": "near1", "kind": "sprite", "source": _save_rgba(tmp_path / "near1.png", near1)},
            {"id": "near2", "kind": "sprite", "source": _save_rgba(tmp_path / "near2.png", near2)},
            {"id": "dn_l", "kind": "sprite", "sources": dis_new_files},
            {
                "id": "cropped_mv",
                "kind": "sprite",
                "offset": [4, 16],
                "source": _save_rgba(tmp_path / "mv2.png", mv),
                "operators": [{"kind": "wrap_drift", "dx_per_loop": 4, "dy_per_loop": 0}],
            },
            {
                "id": "off_mv",
                "kind": "sprite",
                "offset": [0, 16],
                "source": _save_rgba(tmp_path / "omv.png", mv),
                "operators": [{"kind": "offset_frames", "offsets": [[0, 0], [1, 0], [2, 0], [3, 0]]}],
            },
            {
                "id": "parent_wrap",
                "kind": "sprite",
                "offset": [0, 16],
                "source": _save_rgba(tmp_path / "pwrap2.png", mv),
                "operators": [{"kind": "wrap_drift", "dx_per_loop": 4, "dy_per_loop": 0}],
                "details": [
                    {"id": "child_prom", "mask": [3, 3, 10, 10], "backfill": "transparent", "promote_to_layer": True, "motion_role": "static"}
                ],
            },
        ],
    }
    rep_dn, _, _, _, _ = _run_scene(spec_dn, base_dir=tmp_path)
    dn_holes = [f for f in rep_dn["findings"] if f["code"] == "unexpected-alpha-hole" and f.get("layer") == "dn_l"]
    assert len(dn_holes) == 2, f"Disappearing (F0..1) and new (F2..3) 2px-apart defects must NOT merge: {dn_holes}"
    assert [f["frames"] for f in dn_holes] == [[0, 1], [2, 3]]

    near_holes = [f for f in rep_dn["findings"] if f["code"] == "unexpected-alpha-hole" and f.get("layer") in ("near1", "near2")]
    assert len(near_holes) == 2

    crop_holes = [f for f in rep_dn["findings"] if f["code"] == "unexpected-alpha-hole" and f.get("layer") == "cropped_mv"]
    off_holes = [f for f in rep_dn["findings"] if f["code"] == "unexpected-alpha-hole" and f.get("layer") == "off_mv"]
    prom_holes = [f for f in rep_dn["findings"] if f["code"] == "unexpected-alpha-hole" and f.get("layer") == "child_prom"]
    assert len(crop_holes) == 1 and crop_holes[0]["frames"] == [0, 1, 2, 3]
    assert len(off_holes) == 1 and off_holes[0]["frames"] == [0, 1, 2, 3]
    assert len(prom_holes) == 1 and prom_holes[0]["frames"] == [0, 1, 2, 3]


# =============================================================================
# Test 8: Translucent overlay kinds detect hard seams + greenhouse/clockwork zero FPs
# =============================================================================

def test_translucent_overlay_kinds_detect_hard_seams_and_preserve_greenhouse_zero_fp(tmp_path: Path):
    bg = np.zeros((32, 32, 4), dtype=np.uint8)
    bg[:16, :16] = (10, 15, 25, 255)
    bg[:16, 16:] = (240, 230, 20, 255)
    bg[16:, :16] = (20, 180, 60, 255)
    bg[16:, 16:] = (20, 160, 230, 255)
    bg_src = _save_rgba(tmp_path / "bg_split.png", bg)

    overlay_specs = [
        ("particles", {"id": "ov", "kind": "particles", "count": 256, "size_px": 4, "seed": 42, "color": [255, 40, 180, 255], "opacity": 100, "mask": [15, 15, 5, 5]}),
        ("fog", {"id": "ov", "kind": "fog", "band_y": 4, "band_height": 24, "density": 1.0, "color": [255, 40, 180, 255], "opacity": 220, "mask": [15, 15, 5, 5]}),
        ("sunlight", {"id": "ov", "kind": "sunlight", "color": [255, 40, 180, 240], "opacity": 220, "shafts": [{"x_top": 17.5, "width_top": 5, "x_bottom": 17.5, "width_bottom": 5, "top_alpha": 255, "bottom_alpha": 255, "edge_softness": 0.0}], "mask": [0, 15, 32, 5]}),
        ("lighting", {"id": "ov", "kind": "lighting", "blend_mode": "screen", "color": [255, 80, 180, 220], "opacity": 200, "mask": [15, 15, 5, 5]}),
        ("post_processing", {"id": "ov", "kind": "post_processing", "separability": "delta_overlay", "blend_mode": "screen", "color": [255, 50, 180, 220], "opacity": 200, "mask": [15, 15, 5, 5]}),
    ]
    for kind_name, ov_layer in overlay_specs:
        spec_ov = {
            "schema": SCENE_SCHEMA,
            "name": f"ov_hard_{kind_name}",
            "canvas": {"width": 32, "height": 32},
            "frames": 1,
            "fps": 8,
            "layers": [{"id": "bg", "kind": "sprite", "source": bg_src}, ov_layer],
        }
        rep_ov, _, _, _, _ = _run_scene(spec_ov, base_dir=tmp_path)
        cba = [f for f in rep_ov["findings"] if f["code"] == "composite-boundary-artifact"]
        assert cba, f"Hard-edged overlay of kind={kind_name!r} should produce composite-boundary-artifact"
        assert cba[0]["evidence"].get("attribution") == "uncertain_translucent_blend"

        ov_opt = copy.deepcopy(ov_layer)
        ov_opt["allow_hard_overlay_edges"] = True
        spec_opt = copy.deepcopy(spec_ov)
        spec_opt["layers"][1] = ov_opt
        rep_opt, _, _, _, _ = _run_scene(spec_opt, base_dir=tmp_path)
        assert not [f for f in rep_opt["findings"] if f["code"] == "composite-boundary-artifact"]

    # Zero-opacity overlay skips + buried layer non-leakage + Bayer 4-neighbor hole immunity
    zero_ov = {
        "schema": SCENE_SCHEMA,
        "name": "zero_op_buried_and_bayer",
        "canvas": {"width": 32, "height": 32},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "buried", "kind": "sprite", "source": bg_src, "z": 0},
            {"id": "dither_sky", "kind": "gradient", "stops": [[10, 20, 40, 255], [220, 120, 60, 255]], "dither": {"matrix": 4, "levels": 3, "strength": 0.9}, "z": 1},
            {"id": "fg_hole", "kind": "sprite", "source": _save_rgba(tmp_path / "fgh.png", (lambda a: (a.__setitem__((16, 16), (0, 0, 0, 0)), a)[1])(_solid_block(32, 32, (80, 90, 100, 255), (2, 2, 30, 30)))), "z": 2},
            {"id": "zero_light", "kind": "lighting", "opacity": 0, "color": [255, 0, 0, 255], "z": 3},
        ],
    }
    rep_z, _, _, _, _ = _run_scene(zero_ov, base_dir=tmp_path)
    assert not any(
        f["code"] == "composite-boundary-artifact" and "buried" in str(f["evidence"])
        for f in rep_z["findings"]
    )
    assert not any(
        f["code"] == "composite-boundary-artifact" and "zero_light" in str(f["evidence"])
        for f in rep_z["findings"]
    )

    # Real examples: greenhouse_demo and clockwork_console_demo must preserve ZERO composite-boundary-artifact false positives
    for ex_name in ("greenhouse_demo", "clockwork_console_demo"):
        ex_dir = ROOT / "examples" / ex_name
        spec_ex, bdir_ex = load_scene_spec(ex_dir / "scene.json")
        vp_path = ex_dir / "visual_plan.json"
        vp_ex = load_visual_plan(vp_path) if vp_path.is_file() else None
        rep_ex, _, _, _, _ = _run_scene(spec_ex, base_dir=bdir_ex, visual_plan=vp_ex, plan_dir=ex_dir if vp_ex else None, validated=True)
        assert not [f for f in rep_ex["findings"] if f["code"] == "composite-boundary-artifact"], ex_name


# =============================================================================
# Test 9: Alpha-hole self-opacity zero separated from higher-layer occlusion
# =============================================================================

def test_alpha_hole_self_opacity_zero_separated_from_occluding_layers(tmp_path: Path):
    base = _solid_block(32, 32, (120, 140, 160, 255), (2, 2, 30, 30))
    base[10:12, 10:12] = (0, 0, 0, 0)  # 4px cavity: x=10 visible (2px), x=11 occluded by hood (2px)
    base[24, 24] = (0, 0, 0, 0)        # 1px cavity occluded by hood
    occ = np.zeros((32, 32, 4), dtype=np.uint8)
    occ[0:32, 11:32] = (50, 70, 90, 255)

    zero_hole = _solid_block(32, 32, (180, 120, 90, 255), (4, 4, 20, 20))
    zero_hole[12, 12] = (0, 0, 0, 0)

    spec = {
        "schema": SCENE_SCHEMA,
        "name": "self_op_vs_occ",
        "canvas": {"width": 32, "height": 32},
        "frames": 2,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {"id": "partly_occ", "kind": "sprite", "source": _save_rgba(tmp_path / "po.png", base)},
            {"id": "hood", "kind": "sprite", "source": _save_rgba(tmp_path / "hood.png", occ)},
            {
                "id": "blink_l",
                "kind": "sprite",
                "source": _save_rgba(tmp_path / "zh.png", zero_hole),
                # F0 (u=0): cos(pi)=-1 -> opacity=0; F1 (u=0.5): cos(2*pi)=+1 -> opacity=255
                "operators": [{"kind": "opacity_pulse", "min_opacity": 0, "max_opacity": 255, "cycles_per_loop": 1, "phase_rad": math.pi}],
            },
        ],
    }
    rep, _, _, _, ev = _run_scene(spec, base_dir=tmp_path)
    po_idx = [i for i, f in enumerate(rep["findings"]) if f["code"] == "unexpected-alpha-hole" and f.get("layer") == "partly_occ"][0]
    po_ev = rep["findings"][po_idx]["evidence"]
    assert po_ev["visible_px"] == 2 and po_ev["occluded_px"] == 3
    assert po_ev["occluding_layers"] == ["hood"]
    assert po_ev["composite_visibility_status"] == "visible"
    assert ev[po_idx]["per_frame"][0]["composite_visibility_status"] == "visible"
    assert len(ev[po_idx]["per_frame"][0]["visible_coords"]) == 2
    assert len(ev[po_idx]["per_frame"][0]["occluded_coords"]) == 3

    bl_finds = [(i, f) for i, f in enumerate(rep["findings"]) if f["code"] == "unexpected-alpha-hole" and f.get("layer") == "blink_l"]
    assert len(bl_finds) == 2
    by_f_bl = {f["frames"][0]: (i, f) for i, f in bl_finds}
    bl0_ev = by_f_bl[0][1]["evidence"]
    assert bl0_ev["self_eff_opacity"] == 0
    assert bl0_ev["composite_visibility_status"] == "layer_transparent_on_frame"
    assert "self_opacity_0" not in bl0_ev["occluding_layers"]
    assert bl0_ev["occluding_layers"] == []
    bl1_ev = by_f_bl[1][1]["evidence"]
    assert bl1_ev["self_eff_opacity"] == 255 and bl1_ev["composite_visibility_status"] == "visible"


# =============================================================================
# Test 10: Randomized differential bit-exact equivalence across seeds & stress axes
# =============================================================================

def test_randomized_differential_bit_exact_rim_and_delta_equivalence(tmp_path: Path):
    for seed in (11, 29, 73, 101):
        rng = np.random.default_rng(seed)
        w, h = 24, 24
        rand_op = rng.random((h, w)) > 0.35
        assert _find_sealed_alpha_holes_8conn(rand_op) == _bfs_holes_ref(rand_op), f"seed={seed}"

        sub_dir = tmp_path / f"seed_{seed}"
        sub_dir.mkdir()
        frames_a = []
        base_img = np.zeros((h, w, 4), dtype=np.uint8)
        base_img[2:22, 2:22] = (90, 130, 170, 255)
        state_a = base_img.copy()
        state_b = base_img.copy()
        for _ in range(12):
            yy, xx = int(rng.integers(3, h - 3)), int(rng.integers(3, w - 3))
            state_b[yy, xx] = (0, 0, 0, 0)
            if rng.random() > 0.5:
                state_b[yy - 1, xx] = (220, 60, 60, 255)
        state_b[0:3, 0:3] = (90, 130, 170, 255)
        state_b[1, 1] = (0, 0, 0, 0)

        for fi in range(6):
            fn = f"f_{fi}.png"
            arr_fi = state_a if fi % 2 == 0 else state_b
            Image.fromarray(arr_fi, mode="RGBA").save(sub_dir / fn)
            frames_a.append(f"seed_{seed}/{fn}")

        ov_arr = np.zeros((h, w, 4), dtype=np.uint8)
        ov_arr[6:18, 6:18] = (200, 160, 80, 180)
        ov_arr[9, 9] = (0, 0, 0, 0)

        spec = {
            "schema": SCENE_SCHEMA,
            "name": f"diff_{seed}",
            "canvas": {"width": w, "height": h},
            "frames": 6,
            "fps": 8,
            "layers": [
                {"id": "bg", "kind": "solid", "color": [15, 25, 35, 255], "z": 0},
                {
                    "id": "dyn_ab",
                    "kind": "sprite",
                    "z": 1,
                    "sources": frames_a,
                    "details": [
                        {
                            "id": "ex_win",
                            "mask": [14, 14, 6, 6],
                            "backfill": "transparent",
                            "allow_holes": True,
                            "motion_role": "dynamic",
                            "operators": [{"kind": "oscillate", "amp_x": 1.0, "amp_y": 0.0, "cycles_per_loop": 1}],
                        }
                    ],
                },
                {"id": "ov1", "kind": "sprite", "z": 2, "opacity": 200, "blend_mode": "screen", "source": f"seed_{seed}/{_save_rgba(sub_dir / 'ov1.png', ov_arr)}"},
                {
                    "id": "ov2",
                    "kind": "sprite",
                    "z": 2,
                    "opacity": 140,
                    "source": f"seed_{seed}/{_save_rgba(sub_dir / 'ov2.png', ov_arr)}",
                    "operators": [{"kind": "opacity_pulse", "min_opacity": 0, "max_opacity": 255, "cycles_per_loop": 2}],
                },
            ],
        }
        rep_opt, _, _, _, ev_opt = _run_scene(spec, base_dir=tmp_path, force_full_scan=False)
        rep_full, _, _, _, ev_full = _run_scene(spec, base_dir=tmp_path, force_full_scan=True)
        assert _normalize_report_for_diff(rep_opt, ev_opt) == _normalize_report_for_diff(rep_full, ev_full), f"Mismatch on seed={seed}"


# =============================================================================
# Test 11: Frame-18 / between-keyframe defects, A/B cache reuse & metadata invalidation
# =============================================================================

def test_frame18_between_keyframe_static_cache_and_metadata_invalidation(tmp_path: Path):
    fdir = tmp_path / "bk"
    fdir.mkdir()
    clean = _solid_block(24, 24, (100, 130, 110, 255), (2, 2, 22, 22))
    flist = []
    for fi in range(20):
        a = clean.copy()
        if fi == 5:
            a[10, 10] = (0, 0, 0, 0)
        if fi == 18:
            a[14, 14] = (0, 0, 0, 0)
        fn = f"f_{fi:02d}.png"
        Image.fromarray(a, mode="RGBA").save(fdir / fn)
        flist.append(f"bk/{fn}")

    static_src = _save_rgba(tmp_path / "stat.png", clean)
    spec = {
        "schema": SCENE_SCHEMA,
        "name": "between_keyframes_and_cache",
        "canvas": {"width": 24, "height": 24},
        "frames": 20,
        "fps": 10,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {"id": "static_prop", "kind": "sprite", "source": static_src},
            {"id": "dyn_prop", "kind": "sprite", "sources": flist},
        ],
    }
    rep, _, _, _, _ = _run_scene(spec, base_dir=tmp_path)
    fc = rep["metrics"]["frame_coverage"]
    assert fc["layers"]["static_prop"]["distinct_states"] == 1
    assert fc["layers"]["static_prop"]["cache_hits"] == 19
    holes_dyn = [f for f in rep["findings"] if f["code"] == "unexpected-alpha-hole" and f.get("layer") == "dyn_prop"]
    frames_flagged = sorted(fr for f in holes_dyn for fr in f["frames"])
    assert frames_flagged == [5, 18]

    dots = _solid_block(16, 16, (100, 130, 110, 255), (4, 4, 15, 15))
    dots[1, 1] = (200, 100, 100, 255)
    spec_conn = {
        "schema": SCENE_SCHEMA,
        "name": "meta_inval",
        "canvas": {"width": 16, "height": 16},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {"id": "dots", "kind": "sprite", "source": _save_rgba(tmp_path / "dots.png", dots)},
        ],
    }
    rep_strict, _, _, _, _ = _run_scene(spec_conn, base_dir=tmp_path)
    spec_conn["layers"][1]["connectivity_policy"] = "scatter"
    rep_scat, _, _, _, _ = _run_scene(spec_conn, base_dir=tmp_path)
    assert any(f["code"] == "disconnected-cluster" for f in rep_strict["findings"])
    assert not any(f["code"] == "disconnected-cluster" for f in rep_scat["findings"])


# =============================================================================
# Test 12: Every frame-dependent operator invalidates appropriate checks
# =============================================================================

@pytest.mark.parametrize("op_cfg", [
    {"kind": "wrap_drift", "dx_per_loop": 2, "dy_per_loop": 0},
    {"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0, "cycles_per_loop": 1},
    {"kind": "pivot_rotate", "mode": "oscillate", "angle_deg": 25.0, "cycles_per_loop": 1, "pivot": "center"},
    {"kind": "wave_sway", "amp_x": 2.0, "cycles_per_loop": 1, "bbox_normalize": True},
    {"kind": "opacity_pulse", "min_opacity": 0, "max_opacity": 255, "cycles_per_loop": 1},
    {"kind": "brightness_pulse", "min_gain": 0.4, "max_gain": 1.6, "cycles_per_loop": 1},
    {"kind": "palette_cycle", "cycles_per_loop": 1, "ramp": [[120, 160, 120], [180, 90, 90]]},
    {"kind": "ramp_shift", "cycles_per_loop": 1, "ramp": [[120, 160, 120], [180, 90, 90]]},
    {"kind": "dither_pulse", "matrix": 4, "levels": 4, "strength": 0.5, "bias_amp": 0.4, "cycles_per_loop": 1},
    {"kind": "dither_pulse", "matrix": 4, "levels": 4, "strength": 0.6, "bias_amp": 0.45, "cycles_per_loop": 1, "palette": [[40, 40, 60], [120, 160, 120], [200, 170, 90]], "dither_alpha": True},
    {"kind": "pixel_pulse", "mode": "brightness", "max_cluster_px": 16, "min_gain": 0.6, "max_gain": 1.5, "cycles_per_loop": 1},
    {"kind": "offset_frames", "offsets": [[0, 0], [3, 0], [0, 0], [-3, 0]]},
])
def test_every_frame_dependent_operator_invalidates_appropriate_checks(tmp_path: Path, op_cfg: Dict[str, Any]):
    sprite = _solid_block(24, 24, (120, 160, 120, 255), (4, 4, 20, 20))
    sprite[8:10, 8:10] = (200, 170, 90, 255)
    # Include a moving whole-layer pixel_pulse + oscillate case, and a non-promoted detail opacity_pulse
    ops = [op_cfg]
    if op_cfg["kind"] == "pixel_pulse":
        ops.append({"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0, "cycles_per_loop": 1})
    spec: Dict[str, Any] = {
        "schema": SCENE_SCHEMA,
        "name": f"op_{op_cfg['kind']}",
        "canvas": {"width": 24, "height": 24},
        "frames": 4,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {"id": "actor", "kind": "sprite", "source": _save_rgba(tmp_path / f"sp_{op_cfg['kind']}.png", sprite), "operators": ops},
        ],
    }
    rep, _, _, _, _ = _run_scene(spec, base_dir=tmp_path)
    fc = rep["metrics"]["frame_coverage"]
    if op_cfg["kind"] in ("opacity_pulse", "offset_frames"):
        assert fc["composite_cache_misses"] >= 2, f"{op_cfg['kind']} must alter composite states"
    else:
        assert fc["layers"]["actor"]["distinct_states"] >= 2, f"{op_cfg['kind']} must invalidate actor layer raster states"

    if op_cfg["kind"] == "opacity_pulse":
        spec_det = {
            "schema": SCENE_SCHEMA,
            "name": "det_opacity_pulse",
            "canvas": {"width": 24, "height": 24},
            "frames": 4,
            "fps": 8,
            "layers": [
                {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
                {
                    "id": "host",
                    "kind": "sprite",
                    "source": _save_rgba(tmp_path / "sp_det_op.png", sprite),
                    "details": [{"id": "pulse_patch", "mask": [7, 7, 4, 4], "backfill": "transparent", "motion_role": "dynamic", "operators": [op_cfg]}],
                },
            ],
        }
        rep_d, _, _, _, _ = _run_scene(spec_det, base_dir=tmp_path)
        assert rep_d["metrics"]["frame_coverage"]["layers"]["host"]["distinct_states"] >= 2


# =============================================================================
# Test 13: Evidence >16 coords, CLI targets, fallbacks & scene build guard
# =============================================================================

def test_evidence_export_exceeding_16_coords_cli_targets_and_scene_build_guard(tmp_path: Path):
    arr = _solid_block(48, 48, (110, 130, 150, 255), (2, 2, 46, 46))
    for i in range(5):
        x0 = 4 + i * 8
        arr[10:12, x0:x0 + 2] = (0, 0, 0, 0)
    src = _save_rgba(tmp_path / "many.png", arr)
    scene_p = tmp_path / "scene.json"
    scene_p.write_text(json.dumps({
        "schema": SCENE_SCHEMA,
        "name": "cli_targets",
        "canvas": {"width": 48, "height": 48},
        "frames": 1,
        "fps": 8,
        "layers": [
            {"id": "bg", "kind": "solid", "color": [15, 20, 30, 255]},
            {"id": "slab", "kind": "sprite", "source": src},
        ],
    }))
    src_hash_before = _sha256_file(tmp_path / "many.png")

    out_guard = tmp_path / "guard_out"
    ev_guard = tmp_path / "guard_ev"
    rc_g, _, err_g = _run_cli("scene", "build", str(scene_p), "-o", str(out_guard), "--evidence-dir", str(ev_guard))
    assert rc_g == 2 and "--qa" in err_g
    assert not out_guard.exists() and not ev_guard.exists()

    ev_sc = tmp_path / "ev_sc"
    rc_sc, out_sc, _ = _run_cli("scene", "check", str(scene_p), "--json", "--evidence-dir", str(ev_sc))
    assert rc_sc in (0, 1)
    rep_sc = json.loads(out_sc)
    assert "evidence_store" not in rep_sc
    hole_sc = [f for f in rep_sc["findings"] if f["code"] == "unexpected-alpha-hole"][0]
    assert len(hole_sc["coords"]) <= 16
    assert (ev_sc / "evidence_index.json").is_file()
    assert _sha256_file(tmp_path / "many.png") == src_hash_before

    out_bld = tmp_path / "bld_out"
    ev_bld = tmp_path / "ev_bld"
    rc_b, _, _ = _run_cli("scene", "build", str(scene_p), "-o", str(out_bld), "--qa", "--json", "--evidence-dir", str(ev_bld))
    assert rc_b in (0, 1)
    assert (ev_bld / "evidence_index.json").is_file()

    plan_missing = _make_base_plan(semantic_components=[{"id": "ghost_sc", "category": "prop", "layer_id": "missing_l"}])
    plan_p = tmp_path / "vp.json"
    plan_p.write_text(json.dumps(plan_missing))
    ev_miss = tmp_path / "ev_miss"
    rc_m, _, _ = _run_cli("qa", str(scene_p), "--visual-plan", str(plan_p), "--json", "--evidence-dir", str(ev_miss))
    assert rc_m in (0, 1)
    idx_m = json.loads((ev_miss / "evidence_index.json").read_text(encoding="utf-8"))
    assert any(e["code"] == "scene-component-missing" and len(e["crops"]) >= 1 for e in idx_m["findings"])


# =============================================================================
# Test 14: Read-only Golden Hour Valley multi-frame & performance regression
# =============================================================================

def test_golden_hour_valley_readonly_multiframe_and_performance_sanity():
    ghv_dir = ROOT / "examples" / "golden_hour_valley"
    ghv_files = sorted(p for p in ghv_dir.rglob("*") if p.is_file())
    hashes_before = {p: _sha256_file(p) for p in ghv_files}

    spec, bdir = load_scene_spec(ghv_dir / "scene.json")
    vp = load_visual_plan(ghv_dir / "visual_plan.json")
    rep, _, _, _, ev = _run_scene(spec, base_dir=bdir, visual_plan=vp, plan_dir=ghv_dir, validated=True)

    assert rep["metrics"]["frame_coverage"]["detector_version"] == SCENE_QA_DETECTOR_VERSION
    assert rep["metrics"]["frame_coverage"]["total_frames"] == 24
    layers_cov = rep["metrics"]["frame_coverage"]["layers"]
    static_layers = [lid for lid, info in layers_cov.items() if info["is_static_content"] and info["distinct_states"] == 1]
    assert len(static_layers) >= 4
    for lid in static_layers:
        assert layers_cov[lid]["cache_hits"] == 23

    tree_disc = [
        f for f in rep["findings"]
        if f["code"] == "disconnected-cluster" and f.get("layer") == "trees_and_vegetation"
    ]
    assert any(18 in f.get("frames", []) for f in tree_disc), tree_disc

    cba_idxs = [i for i, f in enumerate(rep["findings"]) if f["code"] == "composite-boundary-artifact"]
    all_cba_pts = {
        tuple(pt)
        for ci in cba_idxs
        for pf in ev.get(ci, {}).get("per_frame", {}).values()
        for pt in pf.get("coords", [])
    }
    assert (162, 64) not in all_cba_pts

    sun_holes = [
        f for f in rep["findings"]
        if f["code"] == "unexpected-alpha-hole" and f.get("layer") == "sunlight_rays"
    ]
    assert sun_holes and sun_holes[0]["disposition"] == "review_required"
    assert sun_holes[0]["evidence"].get("likely_alpha_stipple") is True

    assert rep["metrics"]["frames"] == 24
    assert rep["metrics"]["qa_stages"]["QA-7_temporal"] == "evaluated"
    assert "seam" in rep["metrics"] and "dither_shimmer" in rep["metrics"]

    ghv_files_after = sorted(p for p in ghv_dir.rglob("*") if p.is_file())
    assert ghv_files_after == ghv_files
    assert {p: _sha256_file(p) for p in ghv_files_after} == hashes_before
