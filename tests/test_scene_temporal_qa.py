"""Wave 1 (W1-7) tests for Temporal Pixel Churn, unified visible-state A-B-A,
motion compensation provenance, and audited QA / QA-evidence fixes.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from pixelsmith.grid import Grid
from pixelsmith.palette import parse_hex
from pixelsmith.qa import evaluate_scene_qa, evaluate_temporal_metrics_sequence
from pixelsmith.qa_evidence import _Cluster, _render_annotated_panel
from pixelsmith.scene import composite_scene_frames, render_scene_layers, validate_scene_spec


def test_w1_temporal_controls_t1_through_t9_and_no_buffer_mutation():
    """Verify all 9 Rev 1.4.2 §5.6 temporal metric controls without mutating input arrays."""
    h, w, n = 24, 24, 6

    # T1: Alpha-0 hidden RGB alternates -> visible churn & visible A-B-A == 0, raw > 0
    t1 = np.zeros((n, h, w, 4), dtype=np.uint8)
    for i in range(n):
        t1[i, 4:12, 4:12, :3] = (200, 100, 50) if (i % 2 == 0) else (20, 40, 220)
        t1[i, 4:12, 4:12, 3] = 0
    snap = t1.tobytes()
    r1 = evaluate_temporal_metrics_sequence(t1, include_seam=True)
    assert t1.tobytes() == snap  # zero mutation!
    assert r1["screen_space_churn"]["legacy_raw_rgba_mean_px"] == 64.0
    assert r1["screen_space_churn"]["visible_combined_churn_mean_px"] == 0.0
    assert r1["screen_space_aba"]["visible_combined"]["event_occurrences"] == 0
    assert r1["screen_space_aba"]["legacy_raw_rgba"]["event_occurrences"] > 0

    # T2: Partial alpha premultiplication via exact compositor `_mul_un8`
    t2 = np.zeros((n, h, w, 4), dtype=np.uint8)
    t2[:, 4:8, 4:8, :3] = (200, 100, 50)
    for i in range(n):
        t2[i, 4:8, 4:8, 3] = 128 if (i % 2 == 0) else 64
    r2 = evaluate_temporal_metrics_sequence(t2, include_seam=True)
    assert r2["contract"]["color_representation"] == "integer_premultiplied_mul_un8"
    assert r2["screen_space_churn"]["alpha_churn_mean_px"] == 16.0
    assert r2["screen_space_churn"]["visible_premul_color_churn_mean_px"] == 16.0

    # T3: Cel opacity variation separated from pixel churn
    t3 = np.zeros((n, h, w, 4), dtype=np.uint8)
    t3[:, 4:10, 4:10] = (120, 180, 90, 255)
    r3 = evaluate_temporal_metrics_sequence(t3, cel_opacities=[255, 200, 150, 200, 255, 200], include_seam=True)
    assert r3["screen_space_churn"]["visible_combined_churn_mean_px"] == 0.0
    assert r3["cel_opacity_step_changes"] == 6

    # T4: Static layer -> 0 everywhere
    r4 = evaluate_temporal_metrics_sequence(t3, include_seam=True)
    assert r4["screen_space_churn"]["visible_combined_churn_mean_px"] == 0.0
    assert r4["screen_space_aba"]["visible_combined"]["event_occurrences"] == 0

    # T5: Exact rigid translation -> screen churn > 0, MC residual churn == 0, object-space A-B-A == 0
    shifts = [(0, 0), (1, 0), (2, 0), (3, 0), (2, 0), (1, 0)]
    t5 = np.zeros((n, h, w, 4), dtype=np.uint8)
    for i, (dx, dy) in enumerate(shifts):
        t5[i, 6 + dy : 14 + dy, 6 + dx : 14 + dx] = (90, 150, 70, 255)
    r5 = evaluate_temporal_metrics_sequence(t5, validated_rigid_shifts=shifts, include_seam=True)
    assert r5["screen_space_churn"]["visible_combined_churn_mean_px"] > 0.0
    assert r5["motion_compensation"]["status"] == "VALIDATED_RIGID_CORRESPONDENCE"
    assert r5["motion_compensation"]["residual_churn_mean_px"] == 0.0
    assert r5["motion_compensation"]["object_space_aba"]["event_occurrences"] == 0

    # T6: Visible color toggle separates event_occurrences from unique_coords
    t6 = np.zeros((n, h, w, 4), dtype=np.uint8)
    for i in range(n):
        t6[i, 2:4, 2:4] = (255, 255, 0, 255) if (i % 2 == 0) else (20, 20, 20, 255)
    r6 = evaluate_temporal_metrics_sequence(t6, include_seam=True)
    assert r6["screen_space_aba"]["visible_combined"]["unique_coords"] == 4
    assert r6["screen_space_aba"]["visible_combined"]["event_occurrences"] == 24  # 4 px * 6 cyclic frames

    # T7: Missing rigid correspondence -> motion_compensation INDETERMINATE
    r7 = evaluate_temporal_metrics_sequence(t5, validated_rigid_shifts=None, include_seam=True)
    assert r7["motion_compensation"]["status"] == "INDETERMINATE"
    assert r7["motion_compensation"]["residual_churn_mean_px"] is None

    # T8: Report-only flag always True (even for high-churn sparkles)
    assert r6["report_only"] is True

    # T9: Seam inclusion toggles wrap step N-1 -> 0
    t9 = np.zeros((4, h, w, 4), dtype=np.uint8)
    for i in range(4):
        t9[i, 4:8, 4 + i * 2 : 8 + i * 2] = (200, 200, 200, 255)
    r9_seam = evaluate_temporal_metrics_sequence(t9, include_seam=True)
    r9_noseam = evaluate_temporal_metrics_sequence(t9, include_seam=False)
    assert len(r9_seam["screen_space_churn"]["per_step_visible_combined_px"]) == 4
    assert len(r9_noseam["screen_space_churn"]["per_step_visible_combined_px"]) == 3


def test_w1_scene_qa_temporal_metrics_and_pingpong_seam_fix(tmp_path: Path):
    """Scene QA populates report-only temporal metrics and skips N-1->0 seam penalty on pingpong."""
    g = Grid.blank(24, 24, [parse_hex("#55aa44")])
    g.data[6:14, 4:12] = 0
    p_path = tmp_path / "box.pgrid"
    g.save(str(p_path))

    # Linear monotonic drift with direction='pingpong' should NOT trigger loop-seam-continuity!
    raw_pp = {
        "schema": "pixelsmith-scene/1",
        "name": "pingpong_test",
        "canvas": {"width": 24, "height": 24},
        "frames": 5,
        "duration_ms": 100,
        "loop": True,
        "direction": "pingpong",
        "layers": [
            {
                "id": "mover",
                "kind": "pgrid",
                "z": 0,
                "source": p_path.name,
                "operators": [{"kind": "offset_frames", "offsets": [[0, 0], [2, 0], [4, 0], [6, 0], [8, 0]]}],
            }
        ],
    }
    sp = validate_scene_spec(raw_pp, base_dir=tmp_path)
    rend = render_scene_layers(sp, base_dir=tmp_path)
    comp, lf = composite_scene_frames(sp, rend)
    qa = evaluate_scene_qa(sp, comp, layer_frames=lf, layer_meta=rend["layer_meta"], detail_telemetry=rend, base_dir=tmp_path)

    assert not any(f["code"] == "loop-seam-continuity" for f in qa["findings"])
    tc = qa["metrics"]["temporal_churn"]
    ta = qa["metrics"]["temporal_aba"]
    assert tc["report_only"] is True and tc["include_seam"] is False
    assert tc["layers"]["mover"]["motion_compensation"]["status"] == "VALIDATED_RIGID_CORRESPONDENCE"
    assert tc["layers"]["mover"]["motion_compensation"]["residual_churn_mean_px"] == 0.0
    assert ta["layers"]["mover"]["object_space_aba"]["event_occurrences"] == 0


def test_w1_dither_shimmer_checks_loop_wrap_seam_and_evidence_on_checker_fix():
    """dither-shimmer includes N-1->0 wrap seam on cyclic loops; qa_evidence honors on_checker=False."""
    # Construct a 2-frame cyclic layer where frame 0 -> 1 has dx=0 (skipped) and 1 -> 0 has dx=1 with flipped RGB!
    # Wait: with 2 frames, uv_shifts=[(0,0), (1,0)]: 0->1 has dx=+1, 1->0 has dx=-1.
    # Make 3 frames where 0->1 has identical pixels (dx=0), 1->2 has identical shifted pixels (dx=+1),
    # and ONLY wrap 2->0 (dx=-1) breaks dither consistency!
    f0 = np.zeros((16, 16, 4), dtype=np.uint8)
    f0[2:14, 2:14] = (100, 120, 140, 255)
    f1 = f0.copy()
    f2 = np.roll(f0, 1, axis=1)
    # Corrupt f0 relative to f2? If f1 == f0 and f2 == roll(f0,1), wrap 2->0 is clean.
    # Instead: 3 frames with uv_shifts=[(0,0),(0,0),(1,0)]:
    # 0->1: dx=0 (ignored). 1->2: dx=+1, make f2 match roll(f1,+1) so 1->2 flip==0.
    # Make f0 different color from f1 so ONLY wrap 2->0 (dx=-1) exposes the mismatch!
    f0_diff = f0.copy()
    f0_diff[2:14, 2:14] = (220, 60, 40, 255)
    spec = {
        "schema": "pixelsmith-scene/1",
        "name": "seam_shimmer",
        "canvas": {"width": 16, "height": 16},
        "frames": 3,
        "loop": True,
        "direction": "forward",
        "layers": [],
    }
    lmeta = [
        {
            "id": "mist",
            "kind": "fog",
            "z": 0,
            "visible": True,
            "opacity": 255,
            "cel_opacities": [255, 255, 255],
            "blend_mode": "normal",
            "offset": [0, 0],
            "local_size": [16, 16],
            "uv_shifts": [(0, 0), (0, 0), (1, 0)],
            "frame_shifts": [(0, 0), (0, 0), (1, 0)],
            "dither": {"matrix": 4, "levels": 2},
            "operators": ["wrap_drift"],
            "has_wrap_op": True,
        }
    ]
    frames = [f0_diff, f1, f2]
    qa = evaluate_scene_qa(spec, frames, layer_frames={"mist": frames}, layer_meta=lmeta)
    assert qa["metrics"]["dither_shimmer"]["mist"] == 1.0
    assert any(f["code"] == "dither-shimmer" for f in qa["findings"])

    # Positive: intentional anchor_space="plane" on drifting fog does NOT false-warn dither-shimmer
    lmeta_plane = [dict(lmeta[0], dither={"matrix": 4, "levels": 2, "anchor_space": "plane"})]
    qa_plane = evaluate_scene_qa(spec, frames, layer_frames={"mist": frames}, layer_meta=lmeta_plane)
    assert not any(f["code"] == "dither-shimmer" for f in qa_plane["findings"])

    # Verify qa_evidence.py on_checker=False renders solid dark slate distinct from checkerboard
    empty = np.zeros((8, 8, 4), dtype=np.uint8)
    cl = _Cluster(bbox=(0, 0, 8, 8), coords=[], vis=[], occ=[])
    img_chk = np.asarray(_render_annotated_panel(empty, cx0=0, cy0=0, cw=8, ch=8, scale=2, on_checker=True, finding={"code": "x"}, cluster=cl, annotate=False))
    img_solid = np.asarray(_render_annotated_panel(empty, cx0=0, cy0=0, cw=8, ch=8, scale=2, on_checker=False, finding={"code": "x"}, cluster=cl, annotate=False))
    assert not np.array_equal(img_chk, img_solid)
    assert np.all(img_solid[..., :3] == np.array([18, 20, 26], dtype=np.uint8))
