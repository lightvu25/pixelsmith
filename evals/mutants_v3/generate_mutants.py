"""Wave 3 / R1 — Deterministic Multi-Rig Seeded Fault-Injection Mutant Corpus & Evaluator.

Generates deterministic mutants across 4 diverse rig profiles (`24x24` compact,
`32x32` standard, `48x48` tall pico8, `64x64` boss) and 1..12px defect sizes across
all 10 required fault classes plus clean controls, evaluates Four-Tier QA + Provenance +
Repair Scope Lock, and writes `evals/mutants_v3/fault_injection_report.json`.
"""
from __future__ import annotations

import json
import random
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from pixelsmith.anatomy import format_parts_grid
from pixelsmith.anim import load_spec, resolve_frames_with_trace
from pixelsmith.grid import Grid, load_grid
from pixelsmith.layers import format_mask_grid, format_segments_grid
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

RIG_PROFILES: Dict[str, Dict[str, Any]] = {
    "compact_24": {
        "size": (24, 24),
        "palette": "sweetie16",
        "torso": (4, 5, 14, 19),
        "arm": (11, 9, 16, 15),
        "weapon": (16, 7, 20, 16),
        "dx_choices": (-1, 1),
        "patch_wh": (1, 1),
    },
    "standard_32": {
        "size": (32, 32),
        "palette": "sweetie16",
        "torso": (10, 8, 22, 24),
        "arm": (18, 12, 24, 18),
        "weapon": (24, 10, 28, 18),
        "dx_choices": (-2, -1, 1, 2),
        "patch_wh": (2, 1),
    },
    "tall_48": {
        "size": (48, 48),
        "palette": "pico8",
        "torso": (14, 8, 30, 40),
        "arm": (24, 18, 33, 26),
        "weapon": (33, 12, 39, 34),
        "dx_choices": (-2, -1, 1, 2),
        "patch_wh": (3, 2),
    },
    "boss_64": {
        "size": (64, 64),
        "palette": "sweetie16",
        "torso": (14, 12, 42, 54),
        "arm": (34, 24, 46, 36),
        "weapon": (46, 16, 56, 44),
        "dx_choices": (-3, -2, -1, 1, 2, 3),
        "patch_wh": (4, 3),
    },
}
RIG_PROFILE_NAMES = tuple(RIG_PROFILES.keys())


def _build_base_m2_rig(
    root: Path,
    *,
    rig_profile: str = "standard_32",
    arm_dx_f1: int = -2,
    arm_dx_f2: int = -1,
    chained_f2: bool = False,
    underpaint_mismatch_at: Optional[Tuple[int, int, int]] = None,
) -> Dict[str, Any]:
    """Build a crisp M2 layered character+weapon rig from `RIG_PROFILES` with 0 baseline defects."""
    cfg = RIG_PROFILES[rig_profile]
    root.mkdir(parents=True, exist_ok=True)
    pal_name = cfg["palette"]
    pal = load_palette(pal_name)
    w, h = cfg["size"]
    tx0, ty0, tx1, ty1 = cfg["torso"]
    ax0, ay0, ax1, ay1 = cfg["arm"]
    wx0, wy0, wx1, wy1 = cfg["weapon"]
    part_names = ["torso", "arm", "weapon"]

    # Layer 'body' (z=0): torso rectangle (color 1 border, color 2 interior fill)
    body_c = np.full((h, w), -1, dtype=np.int16)
    body_p = np.full((h, w), -1, dtype=np.int16)
    body_s = np.full((h, w), -1, dtype=np.int16)
    body_c[ty0:ty1, tx0:tx1] = 2
    body_c[ty0, tx0:tx1] = 1
    body_c[ty1 - 1, tx0:tx1] = 1
    body_c[ty0:ty1, tx0] = 1
    body_c[ty0:ty1, tx1 - 1] = 1
    body_p[ty0:ty1, tx0:tx1] = 0
    body_s[ty0:ty1, tx0:tx1] = 0

    # Layer 'fg' (z=1): arm overlapping right edge of torso (color 3/4), weapon gripped by arm (color c/d)
    fg_c = np.full((h, w), -1, dtype=np.int16)
    fg_p = np.full((h, w), -1, dtype=np.int16)
    fg_s = np.full((h, w), -1, dtype=np.int16)
    fg_c[ay0:ay1, ax0:ax1] = 3
    fg_c[ay0 + 1 : ay1 - 1, ax0 + 1 : ax1 - 1] = 4
    fg_p[ay0:ay1, ax0:ax1] = 1
    fg_s[ay0:ay1, ax0:ax1] = 1

    fg_c[wy0:wy1, wx0:wx1] = 13  # 'd' steel mid
    fg_c[wy0 + 1 : wy1 - 1, wx0 + 1 : wx1 - 1] = 12  # 'c' bright edge
    fg_p[wy0:wy1, wx0:wx1] = 2
    fg_s[wy0:wy1, wx0:wx1] = 2

    # Composite Frame-0 master
    master_c = body_c.copy()
    master_p = body_p.copy()
    master_s = body_s.copy()
    fg_op = fg_c >= 0
    master_c[fg_op] = fg_c[fg_op]
    master_p[fg_op] = fg_p[fg_op]
    master_s[fg_op] = fg_s[fg_op]

    # Underpaint of torso behind arm
    up_mask = np.zeros((h, w), dtype=bool)
    up_mask[ay0:ay1, ax0:tx1] = True
    up_c = np.full((h, w), -1, dtype=np.int16)
    up_c[up_mask] = body_c[up_mask]
    if underpaint_mismatch_at is not None:
        ux, uy, ucol = underpaint_mismatch_at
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
        subject=f"mutant test rig ({rig_profile})",
        canvas=[w, h],
        palette_source=pal_name,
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
        "name": f"rig_{rig_profile}",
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
        "cfg": cfg,
        "rig_profile": rig_profile,
    }


def _evaluate_one_case(
    split: str,
    fault_class: Optional[str],
    idx: int,
    rng: random.Random,
    tmp_root: Path,
) -> Dict[str, Any]:
    rig_profile = RIG_PROFILE_NAMES[idx % len(RIG_PROFILE_NAMES)]
    cfg = RIG_PROFILES[rig_profile]
    tx0, ty0, tx1, ty1 = cfg["torso"]
    ax0, ay0, ax1, ay1 = cfg["arm"]
    pw, ph = cfg["patch_wh"]
    dx_opts = list(cfg["dx_choices"])

    case_dir = tmp_root / f"{split}_{fault_class or 'clean'}_{rig_profile}_{idx:02d}"
    dx1 = rng.choice(dx_opts)
    dx2 = rng.choice([d for d in dx_opts if d != dx1])

    # Safe interior region on stationary torso (never touching arm overlap or torso border)
    safe_x_lo = tx0 + 1
    safe_x_hi = max(safe_x_lo, ax0 - pw - 2)
    safe_y_lo = ty0 + 2
    safe_y_hi = max(safe_y_lo, ty1 - ph - 2)

    if fault_class is None:
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=dx1, arm_dx_f2=dx2)
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(
            spec,
            frames,
            op_table=ops,
            visual_plan=ctx["visual_plan"],
            grip_contracts=ctx["grip_contracts"],
        )
        codes = [f["code"] for f in rep["findings"] if f.get("level") in ("fail", "warn")]
        return {
            "case": f"{split}_clean_{rig_profile}_{idx:02d}",
            "rig_profile": rig_profile,
            "expected": None,
            "detected_codes": codes,
            "false_positive": len(codes) > 0,
        }

    expected = EXPECTED_CODES_BY_CLASS[fault_class]

    if fault_class == "stray_1px_other_part":
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=dx1, arm_dx_f2=dx2)
        sx = rng.randint(safe_x_lo, safe_x_hi)
        sy = rng.randint(safe_y_lo, safe_y_hi)
        sets = "\n".join(
            f"set {sx + ox},{sy + oy} 4"
            for oy in range(ph)
            for ox in range(pw)
        )
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer body\nown torso\n{sets}\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "underpaint_seam_orphan":
        rev_dx = min(2, max(1, tx1 - ax0 - 1))
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=rev_dx, arm_dx_f2=1)
        y0 = rng.randint(ay0 + 1, ay1 - 2)
        mgrid = load_grid(str(case_dir / "master.pgrid"))
        mgrid.data[y0, ax0 - 1] = 3  # matches arm edge at (ax0, y0) in f0, isolated when arm moves right!
        mgrid.save(str(case_dir / "master.pgrid"))
        (case_dir / "f1.patch").write_text(f"move_part arm by {rev_dx},0 --with-children\n", encoding="utf-8")
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "ownership_swap":
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=dx1, arm_dx_f2=dx2)
        tx = ax1 - 2 + dx1
        ty = rng.randint(ay0 + 1, ay1 - 2)
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer fg\nown weapon --reown\nset {tx},{ty} 4\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "material_color_leak":
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=dx1, arm_dx_f2=dx2)
        lx = rng.randint(safe_x_lo, safe_x_hi)
        ly = rng.randint(safe_y_lo, safe_y_hi)
        bad_ch = rng.choice(["7", "8", "9", "a", "b", "f"])
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer body\nown torso\nset {lx},{ly} {bad_ch}\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "layer_order_composite_error":
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=dx1, arm_dx_f2=dx2)
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        cx = rng.randint(safe_x_lo, safe_x_hi)
        cy = rng.randint(safe_y_lo, safe_y_hi)
        frames[1].grid.data[cy, cx] = (int(frames[1].grid.data[cy, cx]) + 1) % len(frames[1].grid.palette)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "inplace_recolor_stationary":
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=dx1, arm_dx_f2=dx2)
        spec0 = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        fr0, _ = resolve_frames_with_trace(spec0)
        snap = capture_snapshot(spec0, fr0)
        rx = rng.randint(safe_x_lo, safe_x_hi)
        ry = rng.randint(safe_y_lo, safe_y_hi)
        sets = "\n".join(
            f"set {rx + ox},{ry + oy} 1"
            for oy in range(ph)
            for ox in range(pw)
        )
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer body\nown torso\n{sets}\n",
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
            spec1,
            fr1,
            op_table=ops1,
            visual_plan=ctx["visual_plan"],
            grip_contracts=ctx["grip_contracts"],
            repair_scope=scope,
            before_snapshot=snap,
        )

    elif fault_class == "stationary_erase":
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=dx1, arm_dx_f2=dx2)
        ex = rng.randint(safe_x_lo, safe_x_hi)
        ey = rng.randint(safe_y_lo, safe_y_hi)
        sets = "\n".join(
            f"set {ex + ox},{ey + oy} ."
            for oy in range(ph)
            for ox in range(pw)
        )
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer body\n{sets}\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "weapon_grip_detached_1_2px":
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=dx1, arm_dx_f2=dx2)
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
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=dx1, arm_dx_f2=dx2)
        px = ax0 + 1 + dx1 + rng.randint(0, max(0, (ax1 - ax0) - 4))
        py = ay0 - 1
        (case_dir / "f1.patch").write_text(
            f"move_part arm by {dx1},0 --with-children\nlayer fg\nown arm\nset {px},{py} 3\n",
            encoding="utf-8",
        )
        spec = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        frames, ops = resolve_frames_with_trace(spec)
        rep = evaluate_anim_qa(spec, frames, op_table=ops, visual_plan=ctx["visual_plan"], grip_contracts=ctx["grip_contracts"])

    elif fault_class == "downstream_base_leak":
        ctx = _build_base_m2_rig(case_dir, rig_profile=rig_profile, arm_dx_f1=-1, arm_dx_f2=-1, chained_f2=True)
        spec0 = load_spec(str(ctx["spec_path"]), workspace_root=str(case_dir))
        fr0, _ = resolve_frames_with_trace(spec0)
        snap = capture_snapshot(spec0, fr0)
        lx = rng.randint(safe_x_lo, safe_x_hi)
        ly = rng.randint(safe_y_lo, safe_y_hi)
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
            spec1,
            fr1,
            op_table=ops1,
            visual_plan=ctx["visual_plan"],
            grip_contracts=ctx["grip_contracts"],
            repair_scope=scope,
            before_snapshot=snap,
        )
    else:
        raise ValueError(f"unknown fault_class {fault_class!r}")

    codes = sorted({f["code"] for f in rep["findings"] if f.get("level") in ("fail", "warn")})
    detected = any(c in expected for c in codes)
    return {
        "case": f"{split}_{fault_class}_{rig_profile}_{idx:02d}",
        "rig_profile": rig_profile,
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
    """Run deterministic multi-rig Dev + Frozen Held-Out fault-injection evaluation."""
    results: Dict[str, Any] = {
        "schema": "pixelsmith-fault-injection-report/2",
        "seeds": {"dev": 20261208, "held_out": 20269999},
        "rig_profiles": list(RIG_PROFILE_NAMES),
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
            seen_rigs: set[str] = {c["rig_profile"] for c in clean_cases}
            for fcls in FAULT_CLASSES:
                cases = [_evaluate_one_case(split, fcls, i, rng, tmp_root) for i in range(n_mut)]
                for c in cases:
                    seen_rigs.add(c["rig_profile"])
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
                "rig_profiles_tested": sorted(seen_rigs),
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
    print(
        f"Held-Out Mutants ({len(ho['rig_profiles_tested'])} rigs): "
        f"{ho['total_detected']}/{ho['total_mutants']} recall={ho['overall_recall']:.1%} | "
        f"clean FP={ho['clean_false_positives']}/{ho['clean_controls']} ({ho['clean_fp_rate']:.1%})"
    )
    for fcls, st in ho["by_class"].items():
        print(f"  {fcls:30s}: {st['detected']}/{st['count']} ({st['recall']:.0%})")
