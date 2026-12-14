"""Offline Short-Prompt Benchmark (`T1..T5`), baseline 6f vs v1.5.0 12f+VFX pack, and held_out_v15 evaluation."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image

from pixelsmith.anatomy import check_no_approval_keys
from pixelsmith.anim import build as build_anim
from pixelsmith.anim import load_spec, resolve_frames_with_trace
from pixelsmith.qa import evaluate_anim_qa, evaluate_scene_qa
from pixelsmith.scene import composite_scene_frames, load_scene_spec, render_scene_layers
from pixelsmith.spec_compiler import compile_prompt_to_work_order, resolve_work_order

_EVALS_DIR = Path(__file__).resolve().parent


def _import_9axis_tools():
    if str(_EVALS_DIR) not in sys.path:
        sys.path.insert(0, str(_EVALS_DIR))
    from blind_pack_9axis import build_9axis_blind_pack
    from score_9axis import aggregate_9axis_scores

    return build_9axis_blind_pack, aggregate_9axis_scores


def _find_workspace_root(start: Path) -> Path:
    cur = start.resolve()
    while True:
        if (cur / ".git").exists() or (cur / "pyproject.toml").exists():
            return cur
        if cur == cur.parent:
            return start.resolve()
        cur = cur.parent


def _check_work_order_against_expected(
    wo: Dict[str, Any],
    wo_dir: Path,
    expected: Dict[str, Any],
) -> List[str]:
    errors: List[str] = []
    if wo.get("status") != "ready":
        errors.append(f"expected status='ready', got {wo.get('status')!r}")
    if wo.get("aseprite_policy") != expected.get("aseprite_policy"):
        errors.append(f"aseprite_policy={wo.get('aseprite_policy')!r} != {expected.get('aseprite_policy')!r}")

    delivs = wo.get("deliverables") or []
    got_kinds = [d.get("kind") for d in delivs]
    if got_kinds != expected.get("deliverable_kinds"):
        errors.append(f"deliverable_kinds={got_kinds!r} != {expected.get('deliverable_kinds')!r}")

    for d in delivs:
        if not d.get("materialized"):
            errors.append(f"deliverable {d.get('id')} not materialized")
        if d.get("form_mode") != "volumetric_2d":
            errors.append(f"deliverable {d.get('id')} form_mode={d.get('form_mode')!r}")
        for pkey in ("brief_path", "visual_plan_path"):
            rel = d.get(pkey)
            if not rel or not (wo_dir / rel).is_file():
                errors.append(f"missing materialized {pkey}={rel!r}")

    actor = next((d for d in delivs if d.get("kind") in ("character_sprite", "enemy_sprite")), None)
    if actor is not None:
        if actor.get("animations") != expected.get("animations"):
            errors.append(f"animations={actor.get('animations')!r} != {expected.get('animations')!r}")
        min_f = int(expected.get("min_character_frames", 12))
        if int(actor.get("min_frames") or 0) < min_f:
            errors.append(f"min_frames={actor.get('min_frames')} < {min_f}")

    scene = next((d for d in delivs if d.get("kind") == "scene_background"), None)
    if scene is not None and "scene_native_size" in expected:
        if scene.get("native_size") != expected["scene_native_size"]:
            errors.append(f"scene native_size={scene.get('native_size')} != {expected['scene_native_size']}")
        if int(scene.get("export_scale") or 0) != int(expected["scene_export_scale"]):
            errors.append(f"scene export_scale={scene.get('export_scale')} != {expected['scene_export_scale']}")
        if scene.get("target_export_size") != expected["scene_target_export_size"]:
            errors.append(f"scene target_export_size={scene.get('target_export_size')} != {expected['scene_target_export_size']}")

    return errors


def _build_baseline_6f_vs_v15_comparison_pack(
    out_dir: Path,
    held_out_v15_dir: Path,
) -> Dict[str, Any]:
    """Render deterministic 6f baseline vs v1.5.0 12f+VFX & static scene into an anonymized 9-axis blind pack."""
    build_9axis_blind_pack, aggregate_9axis_scores = _import_9axis_tools()

    assets_dir = out_dir / "comparison_assets"
    base_dir = assets_dir / "baseline_6f"
    cand_dir = assets_dir / "v15_12f_vfx"
    scene_dir = assets_dir / "v15_scene"
    for d in (base_dir, cand_dir, scene_dir):
        d.mkdir(parents=True, exist_ok=True)

    # Copy unseen 12f+VFX attack fixture into comparison workspace & synthesize a 6f baseline without VFX/arc
    src_v15 = held_out_v15_dir / "hv15_03_attack_vfx_12f_clean"
    for fname in ("master.pgrid", "master.parts", "master.segments", "anatomy.json", "layers.json", "visual_plan.json"):
        shutil.copy2(src_v15 / fname, cand_dir / fname)
        shutil.copy2(src_v15 / fname, base_dir / fname)
    for pf in src_v15.glob("*.patch"):
        shutil.copy2(pf, cand_dir / pf.name)
    for jf in ("spec.json", "choreography.json"):
        shutil.copy2(src_v15 / jf, cand_dir / jf)

    # 6f baseline (v1.4.0-style uniform 100ms 6 frames, 1px linear shift, no VFX)
    base_frames = [{"id": "f0", "base": "master", "duration_ms": 100, "kind": "key"}]
    for fi in range(1, 6):
        fid = f"f{fi}"
        if fi in (2, 3):
            (base_dir / f"{fid}.patch").write_text(
                "layer body\nmove_part torso by 1,0 --self-only --over\nmove_part head by 1,0 --self-only --over\n"
                "layer fg_weapon\nmove_part arm_r by 1,0 --with-children --over\n",
                encoding="utf-8",
            )
        else:
            (base_dir / f"{fid}.patch").write_text("# baseline hold\n", encoding="utf-8")
        base_frames.append({"id": fid, "base": "f0", "patch": f"{fid}.patch", "duration_ms": 100, "kind": "key"})
    (base_dir / "spec.json").write_text(
        json.dumps({
            "name": "baseline_6f_attack",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "layers": "layers.json",
            "loop": False,
            "anchor": "none",
            "style": "smooth",
            "frames": base_frames,
        }, indent=2) + "\n",
        encoding="utf-8",
    )

    # Ensure comparison_assets workspace has a pyproject.toml marker so build_anim containment works standalone
    (assets_dir / "pyproject.toml").write_text('[project]\nname = "pixelsmith-bench-tmp"\n', encoding="utf-8")

    base_build = build_anim(str(base_dir / "spec.json"), str(base_dir / "out"), scale=4, workspace_root=str(assets_dir), trace_enabled=True)
    cand_build = build_anim(str(cand_dir / "spec.json"), str(cand_dir / "out"), scale=4, workspace_root=str(assets_dir), trace_enabled=True)

    # Also render static 3D-BG scene PNG from held_out_v15/hv15_05_scene_depth_clean
    src_scene = held_out_v15_dir / "hv15_05_scene_depth_clean"
    sc, sc_bdir = load_scene_spec(str(src_scene / "scene.json"))
    rend = render_scene_layers(sc, base_dir=sc_bdir)
    comp_frames, _ = composite_scene_frames(sc, rend)
    scene_png = scene_dir / "scene_1x.png"
    Image.fromarray(comp_frames[0].astype("uint8"), "RGBA").save(scene_png)

    manifest = [
        {
            "id": "baseline_6f_no_vfx",
            "kind": "animation",
            "spec_path": str(base_dir / "spec.json"),
            "workspace_root": str(assets_dir),
            "candidate": "baseline_v1_4_6f",
            "role": "candidate",
            "run_id": "base_6f",
        },
        {
            "id": "candidate_12f_arc_vfx",
            "kind": "animation",
            "spec_path": str(cand_dir / "spec.json"),
            "workspace_root": str(assets_dir),
            "candidate": "candidate_v1_5_12f_vfx",
            "role": "candidate",
            "run_id": "v15_12f",
        },
        {
            "id": "candidate_scene_depth",
            "kind": "scene",
            "image_path": str(scene_png),
            "candidate": "candidate_v1_5_scene",
            "role": "candidate",
            "run_id": "v15_scene",
        },
    ]

    pack_dir = out_dir / "comparison_pack"
    key_path = out_dir / "private" / "comparison_key.json"
    meta = build_9axis_blind_pack(manifest, pack_dir, seed=15001, diag_scale=4, private_key_out=key_path)
    key_data = json.loads(key_path.read_text(encoding="utf-8"))
    tier4_eval = aggregate_9axis_scores(key_data, [])

    return {
        "index_html": meta["index_html"],
        "key_json": meta["key_json"],
        "clip_count": meta["clip_count"],
        "tier4_status": "PENDING_HUMAN_REVIEW",
        "tier4_summary_schema": tier4_eval["schema"],
        "rendered_specs": {
            "baseline_6f": {"frames": base_build["frames"], "gif": base_build["files"]["gif"]},
            "v15_12f_vfx": {"frames": cand_build["frames"], "gif": cand_build["files"]["gif"]},
            "v15_scene": {"png": str(scene_png)},
        },
    }


def _evaluate_held_out_v15(held_out_v15_dir: Path, ws_root: Path) -> Dict[str, Any]:
    exp_p = held_out_v15_dir / "expected.json"
    if not exp_p.is_file():
        raise FileNotFoundError(f"missing held_out_v15 expected.json at {exp_p}")
    entries = json.loads(exp_p.read_text(encoding="utf-8"))

    results: List[Dict[str, Any]] = []
    clean_total = clean_passed = defect_total = defect_recalled = exact_matches = 0

    for item in entries:
        cid = item["id"]
        cdir = held_out_v15_dir / cid
        if item.get("kind") == "scene":
            sc, bdir = load_scene_spec(str(cdir / "scene.json"))
            rend = render_scene_layers(sc, base_dir=bdir)
            comp, lf = composite_scene_frames(sc, rend)
            vp = json.loads((cdir / "visual_plan.json").read_text(encoding="utf-8")) if (cdir / "visual_plan.json").is_file() else None
            rep = evaluate_scene_qa(sc, comp, layer_frames=lf, layer_meta=rend["layer_meta"], visual_plan=vp, base_dir=bdir)
        else:
            sp = load_spec(str(cdir / "spec.json"), workspace_root=str(ws_root))
            fr, ot = resolve_frames_with_trace(sp)
            vp = json.loads((cdir / "visual_plan.json").read_text(encoding="utf-8")) if (cdir / "visual_plan.json").is_file() else None
            ch = json.loads((cdir / "choreography.json").read_text(encoding="utf-8")) if (cdir / "choreography.json").is_file() else None
            grips = ch.get("motion_contract", {}).get("grip_contacts") if isinstance(ch, dict) else None
            rep = evaluate_anim_qa(sp, fr, op_table=ot, visual_plan=vp, grip_contracts=grips, choreo=ch)

        found_codes = sorted({f["code"] for f in rep["findings"]})
        warns = [f["code"] for f in rep["findings"] if f["level"] in ("fail", "warn")]
        req = sorted(item.get("expect_codes", []))

        if item.get("expect_warn"):
            defect_total += 1
            ok = set(req).issubset(set(found_codes))
            if ok:
                defect_recalled += 1
                exact_matches += 1
        else:
            clean_total += 1
            ok = (
                rep["tier1_invariants"]["state"] == "PASS"
                and rep["tier2_contracts"]["state"] in ("PASS", "INDETERMINATE")
                and len(warns) == 0
            )
            if ok:
                clean_passed += 1
                exact_matches += 1

        results.append({
            "id": cid,
            "pair": item.get("pair"),
            "variant": item.get("variant"),
            "kind": item.get("kind"),
            "passed": ok,
            "expected_codes": req,
            "found_codes": found_codes,
            "tier1_state": rep["tier1_invariants"]["state"],
            "tier2_state": rep["tier2_contracts"]["state"],
            "tier3_state": rep["tier3_heuristics"]["state"],
        })

    return {
        "total": len(entries),
        "clean_total": clean_total,
        "clean_passed": clean_passed,
        "defect_total": defect_total,
        "defect_recalled": defect_recalled,
        "exact_matches": exact_matches,
        "results": results,
    }


def _summarize_runs_dir(runs_dir: Optional[str | Path]) -> Dict[str, Any]:
    if runs_dir is None:
        return {"mode": "offline_deterministic", "external_runs_count": 0, "tasks": []}
    rd = Path(runs_dir)
    if not rd.exists() or not rd.is_dir():
        raise FileNotFoundError(f"runs_dir not found: {rd}")
    run_markers = sorted(
        {p.parent for p in rd.rglob("*") if p.name in ("work_order.json", "spec.json", "scene.json") and p.is_file()}
    )
    return {
        "mode": "runs_dir",
        "runs_dir": str(rd.resolve()),
        "external_runs_count": len(run_markers),
        "tasks": [str(p.relative_to(rd)).replace("\\", "/") for p in run_markers],
    }


def run_short_prompt_benchmark(
    cases_path: str | Path,
    *,
    runs_dir: Optional[str | Path] = None,
    out_dir: str | Path,
) -> Dict[str, Any]:
    """Compile T1-T5 Short+Long pairs, render 6f vs 12f+VFX blind pack, and score held_out_v15/."""
    cp = Path(cases_path)
    if not cp.is_file():
        raise FileNotFoundError(f"cases file not found: {cp}")
    raw = json.loads(cp.read_text(encoding="utf-8"))
    cases = raw["cases"] if isinstance(raw, dict) else raw
    if not isinstance(cases, list):
        raise ValueError("cases_path must contain a list of cases")
    by_id = {c["id"]: c for c in cases if isinstance(c, dict) and "id" in c}
    required_ids = ("T1", "T2", "T3", "T4", "T5")
    if not all(cid in by_id for cid in required_ids):
        raise ValueError("cases_path must contain T1..T5 cases")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    case_results: Dict[str, Any] = {}
    all_cases_passed = True

    for cid in required_ids:
        case = by_id[cid]
        expected = case.get("expected") or {}
        per_variant: Dict[str, Any] = {}
        for variant in ("short", "long"):
            prompt = str(case[variant])
            wo_dir = out / "work_orders" / cid / variant
            wo_path = wo_dir / "work_order.json"
            wo = compile_prompt_to_work_order(prompt, out_path=wo_path, non_interactive=False)
            initial_status = wo["status"]
            initial_questions = len(wo["questions"])
            if wo["status"] == "needs_clarification":
                # Verify subdirs were deferred before resolve
                if any(p.is_dir() for p in wo_dir.iterdir()):
                    raise RuntimeError(f"{cid}.{variant}: materialized subdirs before resolve_work_order")
                wo = resolve_work_order(wo_path, accept_defaults=True)

            errs = _check_work_order_against_expected(wo, wo_dir, expected)
            if errs:
                all_cases_passed = False
            per_variant[variant] = {
                "initial_status": initial_status,
                "initial_questions": initial_questions,
                "status": wo["status"],
                "aseprite_policy": wo["aseprite_policy"],
                "deliverables": [
                    {
                        "id": d["id"],
                        "kind": d["kind"],
                        "native_size": d.get("native_size"),
                        "export_scale": d.get("export_scale"),
                        "target_export_size": d.get("target_export_size"),
                        "animations": d.get("animations"),
                        "min_frames": d.get("min_frames"),
                        "form_mode": d.get("form_mode"),
                        "materialized": d.get("materialized"),
                    }
                    for d in wo["deliverables"]
                ],
                "errors": errs,
                "passed": len(errs) == 0,
            }

        # Verify short vs long structural parity
        s_delivs = per_variant["short"]["deliverables"]
        l_delivs = per_variant["long"]["deliverables"]
        parity_ok = (
            [d["kind"] for d in s_delivs] == [d["kind"] for d in l_delivs]
            and [d["animations"] for d in s_delivs] == [d["animations"] for d in l_delivs]
            and per_variant["short"]["aseprite_policy"] == per_variant["long"]["aseprite_policy"]
        )
        if not parity_ok:
            all_cases_passed = False
        per_variant["short_long_parity"] = parity_ok
        case_results[cid] = per_variant

    hv15_dir = cp.resolve().parent / "corpus" / "held_out_v15"
    if not hv15_dir.is_dir():
        hv15_dir = _EVALS_DIR / "corpus" / "held_out_v15"
    ws_root = _find_workspace_root(hv15_dir)

    comparison_pack = _build_baseline_6f_vs_v15_comparison_pack(out, hv15_dir)
    hv15_summary = _evaluate_held_out_v15(hv15_dir, ws_root)
    runs_summary = _summarize_runs_dir(runs_dir)

    report: Dict[str, Any] = {
        "schema": "pixelsmith-short-prompt-bench/1",
        "cases_compiled": len(required_ids),
        "all_cases_passed": all_cases_passed,
        "case_results": case_results,
        "comparison_pack": comparison_pack,
        "held_out_v15": hv15_summary,
        "runs_summary": runs_summary,
    }
    check_no_approval_keys(report)
    (out / "short_prompt_bench_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Run Pixelsmith Short-Prompt Benchmark and held_out_v15 suite.")
    ap.add_argument("--cases", default=str(_EVALS_DIR / "short_prompt_cases.json"), help="short_prompt_cases.json path")
    ap.add_argument("--runs-dir", help="optional external agent runs directory")
    ap.add_argument("-o", "--out", required=True, help="output directory for compiled work orders and blind pack")
    args = ap.parse_args(argv)

    rep = run_short_prompt_benchmark(args.cases, runs_dir=args.runs_dir, out_dir=args.out)
    hv = rep["held_out_v15"]
    print(
        f"bench: cases={rep['cases_compiled']} ok={rep['all_cases_passed']} "
        f"held_out_v15 clean={hv['clean_passed']}/{hv['clean_total']} "
        f"defect={hv['defect_recalled']}/{hv['defect_total']} "
        f"pack={rep['comparison_pack']['index_html']} (tier4={rep['comparison_pack']['tier4_status']})"
    )
    return 0 if (rep["all_cases_passed"] and hv["exact_matches"] == hv["total"]) else 1


if __name__ == "__main__":
    sys.exit(main())
