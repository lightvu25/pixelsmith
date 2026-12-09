"""Tests for MDS Wave 2 operators (fields, wave_ripple, squash_stretch, micro_motion) & Dev calibration."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pixelsmith.anim import _make_op_table, load_spec, resolve_frames_with_motion_context
from pixelsmith.motion_ops import _collect_field_impulses, sample_continuous_field_accel, solve_spring_oneshot_rk4
from pixelsmith.motion_plan import MOTION_PLAN_SCHEMA
from pixelsmith.qa import evaluate_anim_qa, lint_animation


def test_motion_field_all_four_kinds():
    wind = {"id": "w", "kind": "wind", "axis": "x", "strength": 1.5, "gust_amp": 1.0, "gust_freq_hz": 2.0, "phase_rad": 0.0}
    vals_w = [sample_continuous_field_accel([wind], t) for t in (0.0, 0.125, 0.25, 0.375)]
    assert vals_w[0] == pytest.approx(1.5, abs=1e-6)
    assert vals_w[1] == pytest.approx(2.5, abs=1e-6)  # sin(pi/2)=1
    assert vals_w[3] == pytest.approx(0.5, abs=1e-6)  # sin(3pi/2)=-1

    grav = {"id": "g", "kind": "gravity", "axis": "y", "strength": 9.8}
    assert sample_continuous_field_accel([grav], 0.4) == pytest.approx(9.8)

    imp = {"id": "imp", "kind": "impulse", "axis": "x", "strength": 240.0, "time_ms": 150.0, "tau_s": 0.12, "recurrence": "one_shot"}
    cont_f, imp_evs = _collect_field_impulses([imp], ["imp"], "x")
    assert cont_f == [] and len(imp_evs) == 1
    res_i = solve_spring_oneshot_rk4([0, 0, 0, 0], [100, 100, 100, 100], 12.0, 0.18, 0.20, 1.5, 4, events=[(0.15, 240.0, 0.12)])
    assert res_i["y"][1] == pytest.approx(0.0, abs=1e-6) and abs(res_i["y"][2]) > 0.2

    water = {"id": "wat", "kind": "water_current", "axis": "x", "strength": 1.0, "gust_amp": 2.0, "speed_hz": 1.0, "phase_rad": 0.0}
    assert sample_continuous_field_accel([water], 0.25) == pytest.approx(3.0, abs=1e-6)
    assert sample_continuous_field_accel([water], 0.75) == pytest.approx(-1.0, abs=1e-6)


def test_squash_stretch_flat_volume_and_contour(tmp_path: Path):
    ws = tmp_path / "ws"
    sp_dir = ws / "slime" / "anims" / "sq"
    sp_dir.mkdir(parents=True)
    shutil.copytree(ROOT / "examples" / "slime" / "anims" / "idle", sp_dir, dirs_exist_ok=True)
    shutil.copy2(ROOT / "examples" / "slime" / "master.pgrid", ws / "slime" / "master.pgrid")
    (sp_dir / "motion_plan.json").write_text(json.dumps({
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "organic_environment",
        "operators": [{
            "id": "slime_sq",
            "kind": "squash_stretch",
            "anchor": "bottom",
            "preserve_volume": True,
            "frame_scales": {"f0": 1.0, "f0_1": 1.0, "f1": 1.12, "f1_1": 1.0, "f2": 0.88, "f2_1": 1.0},
            "bounds_policy": "clip",
        }],
    }), encoding="utf-8")
    sp_raw = json.loads((sp_dir / "spec.json").read_text(encoding="utf-8"))
    for fr in sp_raw["frames"]:
        fr.pop("patch", None)
    sp_raw["motion_plan"] = "motion_plan.json"
    (sp_dir / "spec.json").write_text(json.dumps(sp_raw), encoding="utf-8")

    sp = load_spec(str(sp_dir / "spec.json"), workspace_root=str(ws))
    op_table = _make_op_table(sp)
    frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True, op_table=op_table)
    qa = evaluate_anim_qa(sp, frames, op_table=op_table, motion_ctx=mctx)
    assert qa["tier1_invariants"]["state"] == "PASS"
    assert not any(f["code"] in ("deform-hole-created", "deform-connectivity-broken") for f in qa["findings"])
    # f1 (stretch y>1) increases height; f2 (squash y<1) lowers apex & widens width
    ys1, xs1 = np.nonzero(frames[2].grid.data >= 0)
    ys2, xs2 = np.nonzero(frames[4].grid.data >= 0)
    assert (ys1.max() - ys1.min()) > (ys2.max() - ys2.min())
    assert (xs2.max() - xs2.min()) >= (xs1.max() - xs1.min())


def test_wave_ripple_m2_and_flat_anchor_lock(tmp_path: Path):
    ws = tmp_path / "ws"
    # 1. Flat mode wave_ripple preserves locked top rows
    from pixelsmith.grid import Grid
    fl = ws / "banner" / "anims" / "wave"
    fl.mkdir(parents=True)
    arr = np.full((16, 16), -1, dtype=np.int16)
    arr[2:12, 6:10] = 2
    Grid(arr, [(0, 0, 0), (255, 0, 0), (0, 255, 0)]).save(str(ws / "banner" / "master.pgrid"))
    (fl / "spec.json").write_text(json.dumps({
        "name": "wave",
        "master": "../../master.pgrid",
        "motion_plan": "motion_plan.json",
        "loop": True,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 150, "kind": "key"},
            {"id": "f1", "base": "f0", "duration_ms": 150, "kind": "inbetween", "between": ["f0", "f2"]},
            {"id": "f2", "base": "f0", "duration_ms": 150, "kind": "key"},
        ],
    }), encoding="utf-8")
    (fl / "motion_plan.json").write_text(json.dumps({
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "organic_environment",
        "fields": [{"id": "gale", "kind": "water_current", "axis": "x", "strength": 1.0, "gust_amp": 1.0, "speed_hz": 1.0}],
        "operators": [{
            "id": "flag_ripple",
            "kind": "wave_ripple",
            "axis": "x",
            "anchor_edge": "top",
            "anchor_lock_lines": 3,
            "amplitude_px": 1.5,
            "wavelength_px": 8.0,
            "speed_hz": 2.0,
            "field_id": "gale",
            "slope_clamp": 1,
        }],
    }), encoding="utf-8")
    sp = load_spec(str(fl / "spec.json"), workspace_root=str(ws))
    frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True, op_table=_make_op_table(sp))
    # Locked top 3 rows (y=2,3,4) remain pixel-identical across all frames
    for rf in frames[1:]:
        assert np.array_equal(rf.grid.data[2:5, :], frames[0].grid.data[2:5, :])
    assert not np.array_equal(frames[1].grid.data[8:12, :], frames[0].grid.data[8:12, :]) or not np.array_equal(frames[2].grid.data[8:12, :], frames[0].grid.data[8:12, :])
    assert not any(f["tier"] == "tier1_invariants" for f in evaluate_anim_qa(sp, frames, motion_ctx=mctx)["findings"])

    # 2. M2 tree_enemy_remediated wave_ripple on hanging_vines keeps bark untouched
    te_bench = ROOT / "evals" / "mds_benchmarks" / "wave2" / "tree_enemy_bench"
    if (te_bench / "anims" / "mb03a_s2_wind_mds" / "spec.json").is_file():
        sp_te = load_spec(str(te_bench / "anims" / "mb03a_s2_wind_mds" / "spec.json"), workspace_root=str(te_bench.parent))
        ot_te = _make_op_table(sp_te)
        fr_te, mc_te = resolve_frames_with_motion_context(sp_te, trace_enabled=True, op_table=ot_te)
        qa_te = evaluate_anim_qa(sp_te, fr_te, op_table=ot_te, motion_ctx=mc_te)
        assert qa_te["tier1_invariants"]["state"] == "PASS"
        trunk_idx = sp_te.anatomy_spec.part_to_idx["trunk"]
        m_tr0 = fr_te[0].m2_state.layer_parts["body"] == trunk_idx
        for rf in fr_te[1:]:
            assert np.array_equal(rf.m2_state.layer_colors["body"][m_tr0], fr_te[0].m2_state.layer_colors["body"][m_tr0])


def test_micro_motion_all_modes_palette_locked_and_interior_only(tmp_path: Path):
    from pixelsmith.grid import Grid
    ws = tmp_path / "ws"
    d = ws / "foliage" / "anims" / "shimmer"
    d.mkdir(parents=True)
    # 12x12 rounded blob with outline '0' and interior ramp '1','2','3'
    arr = np.full((12, 12), -1, dtype=np.int16)
    arr[2:10, 2:10] = 0
    arr[3:9, 3:9] = 1
    arr[4:8, 4:8] = 2
    arr[5:7, 5:7] = 3
    pal = [(17, 17, 17), (34, 85, 34), (68, 170, 68), (136, 255, 102)]
    master_arr = arr.copy()
    Grid(master_arr, pal).save(str(ws / "foliage" / "master.pgrid"))
    outline_mask = master_arr == 0
    orig_alpha = master_arr >= 0

    for mm_mode in ("cluster_shift", "ramp_shimmer", "micro_beat"):
        (d / "spec.json").write_text(json.dumps({
            "name": "shimmer",
            "master": "../../master.pgrid",
            "motion_plan": "motion_plan.json",
            "loop": True,
            "frames": [
                {"id": "f0", "base": "master", "duration_ms": 150, "kind": "key"},
                {"id": "f1", "base": "f0", "duration_ms": 150, "kind": "inbetween", "between": ["f0", "f2"]},
                {"id": "f2", "base": "f0", "duration_ms": 150, "kind": "key"},
                {"id": "f3", "base": "f0", "duration_ms": 150, "kind": "inbetween", "between": ["f2", "f0"]},
            ],
        }), encoding="utf-8")
        (d / "motion_plan.json").write_text(json.dumps({
            "schema": MOTION_PLAN_SCHEMA,
            "execution_profile": "organic_environment",
            "operators": [{
                "id": f"mm_{mm_mode}",
                "kind": "micro_motion",
                "mode": mm_mode,
                "ramp_chars": ["1", "2", "3"],
                "min_cluster_px": 2,
                "shift_px": 1,
                "max_pixels_ratio": 0.4,
                "period_frames": 2,
            }],
        }), encoding="utf-8")
        sp = load_spec(str(d / "spec.json"), workspace_root=str(ws))
        frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True, op_table=_make_op_table(sp))
        for rf in frames:
            # Strict silhouette & outer outline preservation
            assert np.array_equal(rf.grid.data >= 0, orig_alpha)
            assert np.array_equal(rf.grid.data[outline_mask], master_arr[outline_mask])
            # Palette colors stay within original ramp {0,1,2,3}
            used = set(np.unique(rf.grid.data[rf.grid.data >= 0]).tolist())
            assert used.issubset({0, 1, 2, 3})


def test_calibrated_chatter_and_dev_calibration_zero_clean_fp():
    # 1. Calibrated chatter detection: 0 FP on single overshoot [0, -1, 0], catches 3-step zigzag [0, 1, 0, 1, 0]
    from pixelsmith.motion_plan import MotionEvalContext
    from pixelsmith.qa import _evaluate_motion_qa
    from pixelsmith.anim import FrameSpec

    class _DummyFrame:
        def __init__(self, fid, events=()):
            self.spec = FrameSpec(id=fid, base="f0", patch=None, override_patch=None, grid=None, duration_ms=100, events=list(events), note="", between=None, kind="key")
            self.grid = type("G", (), {"data": np.zeros((4, 4), dtype=np.int16)})()
            self.lineage = None
            self.m2_state = None
            self.m1_state = None

    class _DummySpec:
        name = "dummy"
        loop = False
        direction = "forward"

    dummy_frames = [_DummyFrame(f"f{i}") for i in range(5)]
    ctx_ok = MotionEvalContext(spring_states={"s": {"q": [0, -1, 0, 0, 0], "p": [0, 1, 1, 1, 1], "cyclic_delta_px": 0.0}})
    f_ok, _ = _evaluate_motion_qa(_DummySpec(), dummy_frames, motion_plan=None, motion_ctx=ctx_ok, visual_plan=None, choreo=None, exempt_1px=set())
    assert not any(f["code"] == "operator-quantization-chatter" for f in f_ok)

    ctx_bad = MotionEvalContext(spring_states={"s": {"q": [0, 1, 0, 1, 0], "p": [0, 0, 0, 0, 0], "cyclic_delta_px": 0.0}})
    f_bad, _ = _evaluate_motion_qa(_DummySpec(), dummy_frames, motion_plan=None, motion_ctx=ctx_bad, visual_plan=None, choreo=None, exempt_1px=set())
    assert any(f["code"] == "operator-quantization-chatter" for f in f_bad)

    # 2. Strict Dev calibration corpus: 0% FP on all 5 clean cases, 100% recall on defects
    cal_dir = ROOT / "evals" / "corpus" / "calibration"
    expected = json.loads((cal_dir / "expected.json").read_text(encoding="utf-8"))
    for item in expected:
        sp = load_spec(str(cal_dir / item["id"] / "spec.json"), workspace_root=str(ROOT))
        ot = _make_op_table(sp)
        fr, mc = resolve_frames_with_motion_context(sp, trace_enabled=True, op_table=ot)
        rep = lint_animation(sp, fr)
        got = {f["code"] for f in rep["findings"] if f["level"] == "warn"}
        if item["expect_warn"]:
            assert set(item["expect_codes"]).issubset(got)
        else:
            assert got == set()
        qa = evaluate_anim_qa(sp, fr, op_table=ot, motion_ctx=mc)
        assert not any(f["code"] == "operator-quantization-chatter" for f in qa["findings"])


def test_r02_m1_pass2b_deform_flat_field_id_and_micro_motion_qa_exemption(tmp_path: Path):
    """R0.2: M1 Pass 2b actually deforms (non-zero diff), flat anchored_shear honors field_id, and micro_motion is QA-exempt."""
    from pixelsmith import anatomy as anat_mod
    from pixelsmith.grid import Grid
    from pixelsmith.motion_plan import MOTION_PLAN_SCHEMA, MotionPlanError
    from pixelsmith.palette import load_palette
    from pixelsmith.provenance import BuildOpTable, LINEAGE_LOCAL_DEFORM

    pal = load_palette("sweetie16")

    # --- 1. Minimal M1-only spec (anatomy.json, NO layers.json) ---
    m1_dir = tmp_path / "m1_banner"
    m1_dir.mkdir()
    data = np.full((16, 16), -1, dtype=np.int16)
    data[2:12, 6:10] = 5  # vertical banner cloth
    Grid(data, pal).save(str(m1_dir / "master.pgrid"))

    pgrid1 = np.where(data >= 0, 0, -1).astype(np.int16)
    anat_mod.save_parts_grid(str(m1_dir / "master.parts"), pgrid1, ["cloth"])

    anat = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "cloth": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 4}
        },
        "joints": {},
    }
    (m1_dir / "anatomy.json").write_text(json.dumps(anat, indent=2), encoding="utf-8")

    mp_m1 = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "organic_environment",
        "operators": [
            {
                "id": "cloth_shear",
                "kind": "anchored_shear",
                "part": "cloth",
                "axis": "x",
                "anchor_edge": "top",
                "anchor_lock_lines": 2,
                "frame_q": {"f0": 0, "f1": 2},
                "bounds_policy": "error",
                "layer_collision": "forbid",
            },
            {
                "id": "cloth_shimmer",
                "kind": "micro_motion",
                "part": "cloth",
                "mode": "ramp_shimmer",
                "ramp_chars": ["5", "6"],
                "max_pixels_ratio": 0.5,
            },
        ],
    }
    (m1_dir / "motion_plan.json").write_text(json.dumps(mp_m1, indent=2), encoding="utf-8")
    spec_m1 = {
        "name": "m1_banner_wave",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [
            {"id": "f0", "kind": "key", "duration_ms": 100, "grid": "master.pgrid"},
            {"id": "f1", "kind": "key", "duration_ms": 100, "base": "f0"},
        ],
    }
    (m1_dir / "spec.json").write_text(json.dumps(spec_m1, indent=2), encoding="utf-8")

    sp = load_spec(str(m1_dir / "spec.json"), workspace_root=str(m1_dir))
    ot = BuildOpTable(spec_name=sp.name)
    frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True, op_table=ot)
    # Non-zero deformation in f1 vs f0!
    assert (frames[1].grid.data != frames[0].grid.data).any()
    assert frames[1].m1_state is not None
    assert frames[1].m1_state.rigid["cloth"] is False
    assert frames[1].lineage is not None
    assert (frames[1].lineage.lineage_class == LINEAGE_LOCAL_DEFORM).any()

    # R0.1 + R0.2 coordination: micro_motion shimmer must NOT trigger stationary-recolor false positive
    qa = evaluate_anim_qa(sp, frames, op_table=ot, motion_ctx=mctx)
    assert not any(
        f["code"] == "pixel-conservation-anomaly" and f.get("subcode") == "stationary-recolor"
        for f in qa["findings"]
    )

    # --- 2. Flat spec anchored_shear driven by field_id produces non-zero warp ---
    flat_dir = tmp_path / "flat_wind"
    flat_dir.mkdir()
    Grid(data, pal).save(str(flat_dir / "master.pgrid"))
    mp_flat = {
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "organic_environment",
        "fields": [{"id": "breeze", "kind": "wind", "axis": "x", "strength": 40.0, "gust_amp": 0.0}],
        "operators": [
            {
                "id": "wind_shear",
                "kind": "anchored_shear",
                "axis": "x",
                "anchor_edge": "top",
                "anchor_lock_lines": 2,
                "field_id": "breeze",
                "field_gain": 0.05,
                "max_disp_px": 2,
                "frames": ["f1"],
            }
        ],
    }
    (flat_dir / "motion_plan.json").write_text(json.dumps(mp_flat, indent=2), encoding="utf-8")
    spec_flat = {
        "name": "flat_wind_wave",
        "master": "master.pgrid",
        "motion_plan": "motion_plan.json",
        "loop": False,
        "frames": [
            {"id": "f0", "kind": "key", "duration_ms": 100, "grid": "master.pgrid"},
            {"id": "f1", "kind": "key", "duration_ms": 100, "base": "f0"},
        ],
    }
    (flat_dir / "spec.json").write_text(json.dumps(spec_flat, indent=2), encoding="utf-8")
    sp_f = load_spec(str(flat_dir / "spec.json"), workspace_root=str(flat_dir))
    fr_f, _ = resolve_frames_with_motion_context(sp_f, trace_enabled=True)
    assert (fr_f[1].grid.data != fr_f[0].grid.data).any()

    # --- 3. M1 squash_stretch collision enforcement (`forbid` raises, `under` occludes safely) ---
    m1_col = tmp_path / "m1_col"
    m1_col.mkdir()
    d2 = np.full((16, 16), -1, dtype=np.int16)
    d2[6:10, 4:8] = 3   # part a (left)
    d2[6:10, 8:12] = 7  # part b (immediately adjacent on right)
    Grid(d2, pal).save(str(m1_col / "master.pgrid"))
    pgrid2 = np.full((16, 16), -1, dtype=np.int16)
    pgrid2[6:10, 4:8] = 0
    pgrid2[6:10, 8:12] = 1
    anat_mod.save_parts_grid(str(m1_col / "master.parts"), pgrid2, ["a", "b"])
    anat2 = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": {
            "a": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 4},
            "b": {"parent": "a", "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 4},
        },
        "joints": {
            "j_b": {"child": "b", "connectivity": 4, "min_contact_edges": 1},
        },
    }
    (m1_col / "anatomy.json").write_text(json.dumps(anat2, indent=2), encoding="utf-8")
    for policy, expect_err in (("forbid", True), ("under", False)):
        mp_sq = {
            "schema": MOTION_PLAN_SCHEMA,
            "execution_profile": "organic_environment",
            "operators": [
                {
                    "id": "sq_a",
                    "kind": "squash_stretch",
                    "part": "a",
                    "anchor": "center",
                    "frame_scales": {"f0": [1.0, 1.0], "f1": [1.8, 0.7]},
                    "bounds_policy": "clip",
                    "layer_collision": policy,
                }
            ],
        }
        (m1_col / "motion_plan.json").write_text(json.dumps(mp_sq, indent=2), encoding="utf-8")
        (m1_col / "spec.json").write_text(json.dumps({
            "name": "m1_sq_col",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "motion_plan": "motion_plan.json",
            "loop": False,
            "frames": [
                {"id": "f0", "kind": "key", "duration_ms": 100, "grid": "master.pgrid"},
                {"id": "f1", "kind": "key", "duration_ms": 100, "base": "f0"},
            ],
        }, indent=2), encoding="utf-8")
        sp_c = load_spec(str(m1_col / "spec.json"), workspace_root=str(m1_col))
        if expect_err:
            with pytest.raises(MotionPlanError) as exc_i:
                resolve_frames_with_motion_context(sp_c)
            assert exc_i.value.code == "motion-layer-collision"
        else:
            fr_c, mc_c = resolve_frames_with_motion_context(sp_c)
            assert mc_c.deform_stats["sq_a"]["occluded_px"] > 0
            # Part b pixels remained intact (not overwritten!)
            assert (fr_c[1].grid.data[6:10, 8:12] == 7).all()


def test_harmonic_cycles_per_loop_closes_seam_and_edt_matches_exact():
    """R2b: harmonic `cycles_per_loop` closes `T_loop` cleanly, and O(H*W) EDT matches exact pairwise."""
    import math
    from pixelsmith.anatomy import _d_cell, edt2_squared
    from pixelsmith.motion_ops import _compute_wave_ripple_shifts, sample_continuous_field_accel

    # 1. Exact periodic closure at t=0 and t=t_loop (non-integer loop duration 0.72s!)
    t_loop = 0.72
    fld = {"id": "wind_h", "kind": "wind", "strength": 1.5, "gust_amp": 4.0, "cycles_per_loop": 2, "phase_rad": 0.35}
    a0 = sample_continuous_field_accel([fld], 0.0, t_loop=t_loop)
    aT = sample_continuous_field_accel([fld], t_loop, t_loop=t_loop)
    assert abs(a0 - aT) < 1e-12

    dop = {
        "axis": "x",
        "anchor_edge": "bottom",
        "anchor_lock_lines": 1,
        "amplitude_px": 3.0,
        "wavelength_px": 10.0,
        "cycles_per_loop": 1,
        "phase_rad": 0.2,
        "slope_clamp": 2,
    }
    s0 = _compute_wave_ripple_shifts(list(range(16)), dop, 0.0, t_loop=t_loop)
    sT = _compute_wave_ripple_shifts(list(range(16)), dop, t_loop, t_loop=t_loop)
    assert s0 == sT

    # 2. Exact O(H*W) EDT & _d_cell parity against brute force + 240x180 scale check
    rng = np.random.default_rng(19)
    for _ in range(10):
        a = np.zeros((48, 48), dtype=bool)
        b = np.zeros((48, 48), dtype=bool)
        a[rng.integers(0, 48, 20), rng.integers(0, 48, 20)] = True
        b[rng.integers(0, 48, 20), rng.integers(0, 48, 20)] = True
        ya, xa = np.nonzero(a)
        yb, xb = np.nonzero(b)
        dx = np.maximum(0, np.abs(xa[:, None] - xb[None, :]) - 1)
        dy = np.maximum(0, np.abs(ya[:, None] - yb[None, :]) - 1)
        brute = float(np.sqrt(dx * dx + dy * dy).min())
        assert abs(_d_cell(a, b) - brute) < 1e-12

    # 240x180 dense masks (would OOM under naive pairwise broadcasting)
    a_big = np.zeros((180, 240), dtype=bool)
    b_big = np.zeros((180, 240), dtype=bool)
    a_big[10:90, 10:110] = True
    b_big[110:175, 130:230] = True
    assert abs(_d_cell(a_big, b_big) - math.hypot(20, 20)) < 1e-12
    # Also test W > 512 Felzenszwalb-Huttenlocher exact branch!
    wide = np.zeros((8, 520), dtype=bool)
    wide[3, 10] = True
    wide[6, 500] = True
    d2 = edt2_squared(wide)
    assert int(d2[3, 10]) == 0
    assert int(d2[3, 15]) == 25
    assert int(d2[6, 510]) == 100


