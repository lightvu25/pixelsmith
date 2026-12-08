"""Wave 3 (WP3.4) — Deterministic Seeded Fault-Injection Mutant Corpus & Evaluator.

Generates 20 deterministic mutants per fault class (10 Dev + 10 Held-Out = 200 mutants total)
across all 10 required fault classes, plus 20 clean controls (10 Dev + 10 Held-Out),
evaluates Wave 3 Provenance + Repair Scope Lock + Four-Tier QA against each instance,
and writes `evals/mutants_v3/fault_injection_report.json`.
"""
from __future__ import annotations

import json
import random
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from pixelsmith.anatomy import format_parts_grid, load_anatomy
from pixelsmith.anim import load_spec, resolve_frames_with_trace
from pixelsmith.grid import Grid
from pixelsmith.layers import format_mask_grid, format_segments_grid, load_layers
from pixelsmith.palette import load_palette
from pixelsmith.qa import evaluate_anim_qa
from pixelsmith.repair import capture_snapshot
from pixelsmith.visual_plan import new_visual_plan, save_visual_plan

FAULT_CLASSES = (
    "stray_1px_other_part",
    "underpaint_seam_orphan",
    "ownership_swap",
    "material_color_leak",
    "layer_order_composite_error",
    "inplace_recolor_stationary",
    "stationary_erase",
    "weapon_grip_detached_1_2px",
    "displaced_hiding_painted",
    "downstream_base_leak",
)

EXPECTED_CODES_BY_CLASS: Dict[str, Tuple[str, ...]] = {
    "stray_1px_other_part": ("pixel-conservation-anomaly", "part-local-orphan", "repair-scope-violation"),
    "underpaint_seam_orphan": ("underpaint-boundary-orphan",),
    "ownership_swap": ("ownership-swap-anomaly",),
    "material_color_leak": ("material-color-violation",),
    "layer_order_composite_error": ("layer-composite-mismatch",),
    "inplace_recolor_stationary": ("repair-scope-violation", "pixel-conservation-anomaly"),
    "stationary_erase": ("pixel-conservation-anomaly", "repair-scope-violation"),
    "weapon_grip_detached_1_2px": ("grip-contact-insufficient",),
    "displaced_hiding_painted": ("pixel-conservation-anomaly",),
    "downstream_base_leak": ("downstream-base-regression",),
}


def _build_base_m2_rig(
    root: Path,
    *,
    arm_dx_f1: int = -2,
    arm_dx_f2: int = -1,
    chained_f2: bool = False,
    underpaint_mismatch_at: Optional[Tuple[int, int, int]] = None,
) -> Dict[str, Any]:
    """Build a crisp 32x32 M2 layered character+weapon rig with clean underpainting and 0 baseline defects."""
    root.mkdir(parents=True, exist_ok=True)
    pal = load_palette("sweetie16")
    w, h = 32, 32
    part_names = ["torso", "arm", "weapon"]

    # Layer 'body' (z=0): torso rectangle x=10..21, y=8..23 (color 1 shadow border, 2 warm fill)
    body_c = np.full((h, w), -1, dtype=np.int16)
    body_p = np.full((h, w), -1, dtype=np.int16)
    body_s = np.full((h, w), -1, dtype=np.int16)
    body_c[8:24, 10:22] = 2
    body_c[8, 10:22] = 1
    body_c[23, 10:22] = 1
    body_c[8:24, 10] = 1
    body_c[8:24, 21] = 1
    body_p[8:24, 10:22] = 0
    body_s[8:24, 10:22] = 0

    # Layer 'fg' (z=1): arm overlapping right edge of torso x=18..23, y=12..17 (color 3/4),
    # weapon gripped by arm x=24..27, y=10..17 (color c/d, 6px solid 4-connected grip contact!)
    fg_c = np.full((h, w), -1, dtype=np.int16)
    fg_p = np.full((h, w), -1, dtype=np.int16)
    fg_s = np.full((h, w), -1, dtype=np.int16)
    fg_c[12:18, 18:24] = 3
    fg_c[13:17, 19:23] = 4
    fg_p[12:18, 18:24] = 1
    fg_s[12:18, 18:24] = 1

    fg_c[10:18, 24:28] = 13  # 'd' steel mid
    fg_c[11:17, 25:27] = 12  # 'c' bright edge
    fg_p[10:18, 24:28] = 2
    fg_s[10:18, 24:28] = 2

    # Composite Frame-0 master
    master_c = body_c.copy()
    master_p = body_p.copy()
    master_s = body_s.copy()
    fg_op = fg_c >= 0
    master_c[fg_op] = fg_c[fg_op]
    master_p[fg_op] = fg_p[fg_op]
    master_s[fg_op] = fg_s[fg_op]

    # Underpaint of torso behind arm (x=18..21, y=12..17)
    up_mask = np.zeros((h, w), dtype=bool)
    up_mask[12:18, 18:22] = True
    up_c = np.full((h, w), -1, dtype=np.int16)
    up_c[up_mask] = body_c[up_mask]
    if underpaint_mismatch_at is not None:
        ux, uy, ucol = underpaint_mismatch_at
        # Inject mismatched color on revealed underpaint strip so adjacent visible torso pixel becomes 1px orphan!
        up_c[uy, ux] = ucol

    Grid(master_c, pal).save(str(root / "master.pgrid"))
    (root / "master.parts").write_text(format_parts_grid(master_p, part_names), encoding="utf-8")
    seg_names = ["seg_torso", "seg_arm", "seg_weapon"]
    (root / "master.segments").write_text(format_segments_grid(master_s, seg_names), encoding="utf-8")
    Grid(up_c, pal).save(str(root / "underpaint_body.pgrid"))
    (root / "underpaint_body.mask").write_text(format_mask_grid(up_mask), encoding="utf-8")

    anat = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "arm": {"parent": "torso", "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
            "weapon": {"parent": "arm", "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
        },
        "joints": {
            "j_shoulder": {"child": "arm", "connectivity": 4, "min_contact_edges": 2},
            "j_grip": {"child": "weapon", "connectivity": 4, "min_contact_edges": 1},
        },
        "overlaps": [],
        "separations": [],
        "occlusions": [],
        "cavities": [],
    }
    (root / "anatomy.json").write_text(json.dumps(anat, indent=2) + "\n", encoding="utf-8")

    layers = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body", "name": "Body", "z": 0, "visible": True, "opacity": 255},
            {"id": "fg", "name": "Foreground", "z": 1, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_torso": {"part": "torso", "layer": "body", "mirror_segment": None},
            "seg_arm": {"part": "arm", "layer": "fg", "mirror_segment": None},
            "seg_weapon": {"part": "weapon", "layer": "fg", "mirror_segment": None},
        },
        "underpaint_contracts": [
            {
                "layer": "body",
                "segment": "seg_torso",
                "underpaint_grid": "underpaint_body.pgrid",
                "allowed_occluders": ["seg_arm"],
                "expected_coverage_mask": "underpaint_body.mask",
            }
        ],
    }
    (root / "layers.json").write_text(json.dumps(layers, indent=2) + "\n", encoding="utf-8")

    vp = new_visual_plan(
        subject="mutant test rig",
        canvas=[32, 32],
        palette_source="sweetie16",
        light_dir="none",
        plane_mode="layered",
        anatomy_mode="rigged",
        motion_mode="animated",
        anatomy_ref="anatomy.json",
        layers_ref="layers.json",
        materials={
            "torso_mat": {"palette_chars": ["1", "2"], "surface_class": "cloth", "assigned_parts": ["torso"]},
            "arm_mat": {"palette_chars": ["3", "4"], "surface_class": "leather", "assigned_parts": ["arm"]},
            "weapon_mat": {"palette_chars": ["c", "d"], "surface_class": "metal", "assigned_parts": ["weapon"]},
        },
    )
    save_visual_plan(vp, root / "visual_plan.json")

    (root / "f1.patch").write_text(f"move_part arm by {arm_dx_f1},0 --with-children\n", encoding="utf-8")
    f2_base = "f1" if chained_f2 else "f0"
    (root / "f2.patch").write_text(f"move_part arm by {arm_dx_f2},0 --with-children\n", encoding="utf-8")

    spec_obj = {
        "name": "rig_test",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": False,
        "anchor": "none",
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
            {"id": "f2", "base": f2_base, "patch": "f2.patch", "duration_ms": 100},
        ],
    }
    (root / "spec.json").write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")
    return {
        "spec_path": root / "spec.json",
        "visual_plan": vp,
        "grip_contracts": [{"hand_part": "arm", "prop_part": "weapon", "min_contact_edges": 2}],
    }


def _evaluate_one_case(
    split: str,
    fault_class: Optional[str],
    idx: int,
    rng: random.Random,
    tmp_root: Path,
) -> Dict[str, Any]:
    case_dir = tmp_root / f"{split}_{fault_class or 'clean'}_{idx:02d}"
    dx1 = rng.choice([-2, -1, 1, 2])
    dx2 = rng.choice([d for d in (-2, -1, 1, 2) if d != dx1])

    if fault_class is None:
        # Clean control case
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=dx1, arm_dx_f2=dx2)
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(
            spec, frames, op_table=ops,
            visual_plan=ctx["visual_plan"],
            grip_contracts=ctx["grip_contracts"],
        )
        codes = [f["code"] for f in rep["findings"] if f.get("level") in ("fail", "warn")]
        return {"case": f"{split}_clean_{idx:02d}", "expected": None, "detected_codes": codes, "false_positive": len(codes) > 0}

    expected = EXPECTED_CODES_BY_CLASS[fault_class]

    if fault_class == "stray_1px_other_part":
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=dx1, arm_dx_f2=dx2)
        sx = rng.randint(11, 15)
        sy = rng.randint(10, 20)
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer body\nown torso\nset {sx},{sy} 4\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "underpaint_seam_orphan":
        # Slide arm right (+2) uncovering underpaint at x=18..19; make exposed border isolate a visible torso pixel
        # Specifically: torso visible col x=17 has color 2 at (17, y0); we paint color 1 on torso visible (17, y0)
        # surrounded by color 2 except at (18, y0) which was occluded by arm at f0; underpaint at (18, y0) has color 2
        # -> At f0 arm (color 3) sits at (18,y0), wait: make (17, y0) color 1 connected ONLY to (18, y0) via arm?
        # Better: at f0 torso has (17, y0)=2, (16, y0)=1, (17, y0-1)=1, (17, y0+1)=1, and (18, y0) under arm has underpaint=1!
        # Wait: at f0 (18, y0) is arm color 3 (diff from 2), so (17,y0)=2 would already be orphan at f0 unless (18,y0) was 2 at f0!
        # EXACT real tree_enemy mechanism: in master, (x,y) is adjacent to upper layer pixel of SAME color (e.g. color 1 border)!
        # When upper layer moves away, underpaint exposes a DIFFERENT color (color 2), isolating (x,y) as a brand-new 1px orphan!
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=2, arm_dx_f2=1)
        # Re-author f0 so (17, y0) on body has color 3 (matching arm edge at (18, y0)=3!) while neighbors are color 2,
        # and underpaint at (18, y0) has color 2 (mismatching 3). Moving arm +2 exposes (18, y0)=2, isolating (17, y0)=3!
        y0 = rng.randint(13, 16)
        from pixelsmith.grid import load_grid
        mgrid = load_grid(str(case_dir / "master.pgrid"))
        mgrid.data[y0, 17] = 3  # matches arm at (18, y0) in Frame 0 (NOT an orphan in f0!)
        mgrid.save(str(case_dir / "master.pgrid"))
        # Move arm right by +2 to reveal underpaint at (18, y0) which is color 2 -> (17, y0) becomes brand-new 1px orphan!
        (case_dir / "f1.patch").write_text("move_part arm by 2,0 --with-children\n", encoding="utf-8")
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "ownership_swap":
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=dx1, arm_dx_f2=dx2)
        # Reassign an existing arm pixel onto weapon via --reown with identical color
        tx = 22 + dx1
        ty = rng.randint(13, 16)
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer fg\nown weapon --reown\nset {tx},{ty} 4\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "material_color_leak":
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=dx1, arm_dx_f2=dx2)
        lx = rng.randint(11, 16)
        ly = rng.randint(10, 21)
        bad_ch = rng.choice(["7", "8", "9", "a", "b", "f"])
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer body\nown torso\nset {lx},{ly} {bad_ch}\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "layer_order_composite_error":
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=dx1, arm_dx_f2=dx2)
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        # Corrupt flattened composite grid directly so it disagrees with M2 layer stack
        cx = rng.randint(12, 16)
        cy = rng.randint(10, 20)
        frames[1].grid.data[cy, cx] = (int(frames[1].grid.data[cy, cx]) + 1) % len(frames[1].grid.palette)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "inplace_recolor_stationary":
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=dx1, arm_dx_f2=dx2)
        spec0 = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        fr0, _ = resolve_frames_with_trace(spec0)
        snap = capture_snapshot(spec0, fr0)
        # Recolor 2px on stationary torso while scope only allows arm layer 'fg'
        rx = rng.randint(12, 16)
        ry = rng.randint(10, 20)
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer body\nown torso\nset {rx},{ry} 1\nset {rx+1},{ry} 1\n",
            encoding="utf-8",
        )
        scope = {
            "schema": "pixelsmith-repair-scope/1",
            "reason": "arm adjustment only",
            "target_frames": ["f1"],
            "target_layers": ["fg"],
            "target_parts": ["arm", "weapon"],
        }
        spec1 = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        fr1, ops1 = resolve_frames_with_trace(spec1)
        rep = evaluate_anim_qa(
            spec1, fr1, op_table=ops1, visual_plan=ctx["visual_plan"],
            grip_contracts=ctx["grip_contracts"], repair_scope=scope, before_snapshot=snap,
        )

    elif fault_class == "stationary_erase":
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=dx1, arm_dx_f2=dx2)
        ex = rng.randint(12, 16)
        ey = rng.randint(10, 20)
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer body\nset {ex},{ey} .\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "weapon_grip_detached_1_2px":
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=dx1, arm_dx_f2=dx2)
        # Move weapon away by (1, 0) or (1, -6) so 4-connected grip contact drops to 0 or 1px!
        w_dx = rng.choice([1, 2])
        w_dy = rng.choice([0, -1, 1])
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nmove_part weapon by {w_dx},{w_dy} --self-only\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "displaced_hiding_painted":
        # Adversarial test: move arm by dx1, then paint 1-2 new pixels RIGHT along displaced arm edge
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=dx1, arm_dx_f2=dx2)
        px = 19 + dx1 + rng.randint(0, 2)
        py = 11  # directly above displaced arm top row y=12 (inside displaced silhouette boundary)
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer fg\nown arm\nset {px},{py} 3\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "downstream_base_leak":
        # Chained f0 -> f1 -> f2: edit f1 inside target_frames=["f1"] with isolated_only=True -> leaks into f2!
        ctx = _build_base_m2_rig(case_dir, arm_dx_f1=-1, arm_dx_f2=-1, chained_f2=True)
        spec0 = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        fr0, _ = resolve_frames_with_trace(spec0)
        snap = capture_snapshot(spec0, fr0)
        lx = rng.randint(12, 15)
        ly = rng.randint(10, 20)
        (case_dir / "f1.patch").write_text(
            f"move_part arm by -1,0 --with-children\nlayer body\nown torso\nset {lx},{ly} 1\n",
            encoding="utf-8",
        )
        scope = {
            "schema": "pixelsmith-repair-scope/1",
            "reason": "isolated f1 edit that must not leak into f2",
            "target_frames": ["f1"],
            "target_layers": ["body"],
            "target_regions": [[lx, ly, 1, 1]],
            "isolated_only": True,
        }
        spec1 = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        fr1, ops1 = resolve_frames_with_trace(spec1)
        rep = evaluate_anim_qa(
            spec1, fr1, op_table=ops1, visual_plan=ctx["visual_plan"],
            grip_contracts=ctx["grip_contracts"], repair_scope=scope, before_snapshot=snap,
        )
    else:
        raise ValueError(f"unknown fault_class {fault_class!r}")

    codes = sorted({f["code"] for f in rep["findings"] if f.get("level") in ("fail", "warn")})
    detected = any(c in expected for c in codes)
    return {
        "case": f"{split}_{fault_class}_{idx:02d}",
        "expected": list(expected),
        "detected_codes": codes,
        "detected": detected,
    }


def run_fault_injection_benchmark(
    *,
    per_class_dev: int = 10,
    per_class_held_out: int = 10,
    clean_dev: int = 10,
    clean_held_out: int = 10,
    out_report_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run deterministic Dev + Frozen Held-Out fault-injection evaluation."""
    results: Dict[str, Any] = {
        "schema": "pixelsmith-fault-injection-report/1",
        "seeds": {"dev": 20261208, "held_out": 20269999},
        "splits": {},
    }

    with tempfile.TemporaryDirectory(prefix="pixelsmith_mutants_") as td:
        tmp_root = Path(td)
        for split, seed, n_mut, n_clean in (
            ("dev", 20261208, per_class_dev, clean_dev),
            ("held_out", 20269999, per_class_held_out, clean_held_out),
        ):
            rng = random.Random(seed)
            clean_cases = [_evaluate_one_case(split, None, i, rng, tmp_root) for i in range(n_clean)]
            fp_cnt = sum(1 for c in clean_cases if c["false_positive"])
            fp_rate = fp_cnt / float(max(1, n_clean))

            class_stats: Dict[str, Any] = {}
            total_det = 0
            total_mut = 0
            for fcls in FAULT_CLASSES:
                cases = [_evaluate_one_case(split, fcls, i, rng, tmp_root) for i in range(n_mut)]
                det = sum(1 for c in cases if c["detected"])
                rec = det / float(max(1, n_mut))
                total_det += det
                total_mut += n_mut
                class_stats[fcls] = {
                    "count": n_mut,
                    "detected": det,
                    "recall": round(rec, 4),
                    "missed_cases": [c["case"] for c in cases if not c["detected"]],
                }

            results["splits"][split] = {
                "clean_controls": n_clean,
                "clean_false_positives": fp_cnt,
                "clean_fp_rate": round(fp_rate, 4),
                "total_mutants": total_mut,
                "total_detected": total_det,
                "overall_recall": round(total_det / float(max(1, total_mut)), 4),
                "by_class": class_stats,
            }

    if out_report_path is not None:
        out_report_path.parent.mkdir(parents=True, exist_ok=True)
        out_report_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return results


if __name__ == "__main__":
    report_path = Path(__file__).resolve().parent / "fault_injection_report.json"
    rep = run_fault_injection_benchmark(out_report_path=report_path)
    ho = rep["splits"]["held_out"]
    print(f"Held-Out Mutants: {ho['total_detected']}/{ho['total_mutants']} recall={ho['overall_recall']:.1%} | clean FP={ho['clean_false_positives']}/{ho['clean_controls']} ({ho['clean_fp_rate']:.1%})")
    for fcls, st in ho["by_class"].items():
        print(f"  {fcls:30s}: {st['detected']}/{st['count']} ({st['recall']:.0%})")
