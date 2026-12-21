"""Task 10 TDD tests: Short-Prompt Benchmark (T1-T5), held_out_v15/, SKILL.md & 1.6.0 version alignment."""
from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

import pytest

import pixelsmith
from conftest import ROOT
from pixelsmith.anatomy import check_no_approval_keys
from pixelsmith.anim import load_spec, resolve_frames_with_trace
from pixelsmith.qa import evaluate_anim_qa, evaluate_scene_qa
from pixelsmith.scene import composite_scene_frames, load_scene_spec, render_scene_layers

EVALS = ROOT / "evals"
CASES_PATH = EVALS / "short_prompt_cases.json"
HELD_OUT_V15 = EVALS / "corpus" / "held_out_v15"
VERBATIM_T5_VI = (
    "Kết nối MCP Aseprite, sử dụng Pixelsmith Skill, tạo kiếm sĩ với run, idle, attack, die, "
    "mỗi animation ít nhất 8 frame; đồng thời tạo một cảnh làng quê 1920×1080."
)


def _import_bench():
    sys.path.insert(0, str(EVALS))
    try:
        from short_prompt_bench import run_short_prompt_benchmark

        return run_short_prompt_benchmark
    finally:
        if str(EVALS) in sys.path:
            sys.path.remove(str(EVALS))


def test_short_prompt_cases_has_t1_to_t5_and_verbatim_bilingual_t5():
    assert CASES_PATH.is_file(), f"missing {CASES_PATH}"
    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases = data["cases"] if isinstance(data, dict) else data
    by_id = {c["id"]: c for c in cases}
    assert set(by_id.keys()) == {"T1", "T2", "T3", "T4", "T5"}
    for cid, c in by_id.items():
        assert isinstance(c["short"], str) and c["short"].strip(), cid
        assert isinstance(c["long"], str) and c["long"].strip(), cid
        assert len(c["short"]) < len(c["long"]), cid
        assert isinstance(c.get("expected"), dict), cid
    assert by_id["T5"]["short"] == VERBATIM_T5_VI


def test_run_short_prompt_benchmark_end_to_end_and_held_out_v15(tmp_path: Path):
    run_short_prompt_benchmark = _import_bench()
    out_dir = tmp_path / "bench_out"

    report = run_short_prompt_benchmark(CASES_PATH, out_dir=out_dir)
    check_no_approval_keys(report)

    assert report["schema"] == "pixelsmith-short-prompt-bench/1"
    assert report["cases_compiled"] == 5
    assert report["all_cases_passed"] is True

    # Verify T5 compiled bilingual work order invariants
    t5 = report["case_results"]["T5"]["short"]
    assert t5["status"] == "ready"
    assert t5["aseprite_policy"] == "handoff_only"
    assert len(t5["deliverables"]) == 2
    assert t5["deliverables"][0]["kind"] == "character_sprite"
    assert t5["deliverables"][0]["animations"] == ["run", "idle", "attack", "death"]
    assert t5["deliverables"][0]["min_frames"] >= 12
    assert t5["deliverables"][1]["kind"] == "scene_background"
    assert t5["deliverables"][1]["native_size"] == [480, 270]
    assert t5["deliverables"][1]["export_scale"] == 4
    assert t5["deliverables"][1]["target_export_size"] == [1920, 1080]

    # Verify deterministic baseline 6f vs v1.5.0 12f+VFX rendered comparison blind pack
    cpack = report["comparison_pack"]
    assert cpack["tier4_status"] == "PENDING_HUMAN_REVIEW"
    assert cpack["clip_count"] >= 2
    html_p = Path(cpack["index_html"])
    key_p = Path(cpack["key_json"])
    assert html_p.is_file()
    assert key_p.is_file()
    html = html_p.read_text(encoding="utf-8")
    assert "Native 1x" in html
    assert "Diagnostic Only" in html
    assert "http://" not in html and "https://" not in html
    for secret in ("baseline_v1_4_6f", "candidate_v1_5_12f_vfx", "v1.4.0", "v1.5.0"):
        assert secret not in html

    # Verify held_out_v15 clean >= 4/4 pass and defect >= 4/4 recall
    hv15 = report["held_out_v15"]
    assert hv15["clean_total"] == 4
    assert hv15["clean_passed"] >= 4
    assert hv15["defect_total"] == 4
    assert hv15["defect_recalled"] >= 4
    assert hv15["exact_matches"] == 8

    # Frozen legacy held_out ho_01..12 remains untouched (12 entries)
    legacy_ho = json.loads((EVALS / "corpus" / "held_out" / "expected.json").read_text(encoding="utf-8"))
    assert len(legacy_ho) == 12


def test_held_out_v15_positive_clean_and_negative_defect_recall():
    exp_file = HELD_OUT_V15 / "expected.json"
    assert exp_file.is_file(), f"missing {exp_file}"
    entries = json.loads(exp_file.read_text(encoding="utf-8"))
    assert len(entries) == 8

    pairs = {e["pair"] for e in entries}
    assert len(pairs) == 4 and None not in pairs
    clean_entries = [e for e in entries if e["variant"] == "clean"]
    defect_entries = [e for e in entries if e["variant"] == "defect"]
    assert len(clean_entries) == 4
    assert len(defect_entries) == 4

    for item in entries:
        cdir = HELD_OUT_V15 / item["id"]
        assert cdir.is_dir(), item["id"]
        if item["kind"] == "scene":
            sc, bdir = load_scene_spec(str(cdir / "scene.json"))
            rendered = render_scene_layers(sc, base_dir=bdir)
            comp, lframes = composite_scene_frames(sc, rendered)
            vp = json.loads((cdir / "visual_plan.json").read_text(encoding="utf-8")) if (cdir / "visual_plan.json").is_file() else None
            rep = evaluate_scene_qa(sc, comp, layer_frames=lframes, layer_meta=rendered["layer_meta"], visual_plan=vp, base_dir=bdir)
        else:
            sp = load_spec(str(cdir / "spec.json"), workspace_root=str(ROOT))
            frames, ot = resolve_frames_with_trace(sp)
            vp = json.loads((cdir / "visual_plan.json").read_text(encoding="utf-8")) if (cdir / "visual_plan.json").is_file() else None
            ch = json.loads((cdir / "choreography.json").read_text(encoding="utf-8")) if (cdir / "choreography.json").is_file() else None
            rep = evaluate_anim_qa(sp, frames, op_table=ot, visual_plan=vp, choreo=ch)

        found_codes = {f["code"] for f in rep["findings"]}
        if not item["expect_warn"]:
            assert rep["tier1_invariants"]["state"] == "PASS", (item["id"], rep["findings"])
            assert rep["tier2_contracts"]["state"] in ("PASS", "INDETERMINATE"), (item["id"], rep["findings"])
            warns = [f for f in rep["findings"] if f["level"] in ("fail", "warn")]
            assert warns == [], (item["id"], warns)
        else:
            req = set(item["expect_codes"])
            assert req, f"defect fixture {item['id']} must require >= 1 code"
            assert req.issubset(found_codes), (item["id"], req, found_codes)


def test_short_prompt_bench_negative_and_runs_dir(tmp_path: Path):
    run_short_prompt_benchmark = _import_bench()

    # Negative 1: missing cases_path raises FileNotFoundError
    with pytest.raises(FileNotFoundError):
        run_short_prompt_benchmark(tmp_path / "missing_cases.json", out_dir=tmp_path / "out_missing")

    # Negative 2: malformed cases JSON missing required T1..T5 raises ValueError
    bad_cases = tmp_path / "bad_cases.json"
    bad_cases.write_text(json.dumps({"cases": [{"id": "T1", "short": "x", "long": "y"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="T1..T5"):
        run_short_prompt_benchmark(bad_cases, out_dir=tmp_path / "out_bad")

    # Positive: runs_dir ingestion summarizes present run directories cleanly
    runs_dir = tmp_path / "runs"
    (runs_dir / "T1" / "v15" / "run1").mkdir(parents=True)
    (runs_dir / "T1" / "v15" / "run1" / "work_order.json").write_text("{}", encoding="utf-8")
    rep = run_short_prompt_benchmark(CASES_PATH, runs_dir=runs_dir, out_dir=tmp_path / "out_with_runs")
    assert rep["runs_summary"]["mode"] == "runs_dir"
    assert rep["runs_summary"]["external_runs_count"] == 1


def test_version_alignment_1_6_0_and_skill_md_contract():
    with (ROOT / "pyproject.toml").open("rb") as fh:
        py_ver = tomllib.load(fh)["project"]["version"]
    assert py_ver == "1.6.0"
    assert pixelsmith.__version__ == "1.6.0"

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "version-1.6.0" in readme

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## 1.6.0" in changelog

    ctx = (ROOT / "prompts" / "context.md").read_text(encoding="utf-8")
    plan1 = (ROOT / "prompts" / "1-plan.md").read_text(encoding="utf-8")
    assert "v1.6.0" in ctx
    assert "v1.6.0" in plan1

    skill_text = (ROOT / "skills" / "pixelsmith" / "SKILL.md").read_text(encoding="utf-8")
    skill_lines = skill_text.splitlines()
    assert len(skill_lines) <= 110, f"SKILL.md exceeded 110 lines ({len(skill_lines)})"

    # Top-of-file Aseprite handoff-only rule & legacy + v1.6.0 command/invariant coverage
    head_text = "\n".join(skill_lines[:25]).lower()
    assert "aseprite" in head_text and "handoff" in head_text
    for token in (
        # Legacy tokens
        "spec compile",
        "spec resolve",
        "choreo",
        "motion",
        "rotate_part",
        "method rotsprite",
        "vfx_",
        "vfx_smear_fan",
        "anim draft",
        "rig init",
        "rig draft",
        "normal-map",
        "--normal-maps",
        "showcase",
        "ref pick",
        "gate",
        "--profile deliver",
        "--export-scale",
        # v1.6.0 dual-mode, ground-lock, body-lock, and export tokens
        "pure_2d",
        "hybrid_3d_2d",
        "ground_y",
        "fixed_floor",
        "backend detect",
        "render3d ingest",
        "lock-body",
        "locked-body-layer-mutated",
        "beat-strip",
        "--split-vfx",
        "--combat-events",
        "own -",
        "VR-001..VR-008",
    ):
        assert token in skill_text, f"SKILL.md missing {token!r}"
