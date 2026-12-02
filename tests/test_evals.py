import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT, SLIME
from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.animlint import lint_animation

CORPUS = ROOT / "evals" / "corpus"


def test_collect_script_separates_good_and_broken_runs(tmp_path):
    task = tmp_path / "runs" / "T1"
    task.mkdir(parents=True)
    (task / "task.json").write_text(json.dumps({"loop": True, "anchor": "bottom"}))
    for cond, name in (("good", "idle"), ("bad", "idle_broken")):
        d = task / cond / "run1" / "frames"
        d.mkdir(parents=True)
        spec = load_spec(str(SLIME / "anims" / name / "spec.json"))
        for i, f in enumerate(resolve_frames(spec)):
            f.grid.to_image(1).save(d / f"f{i}.png")
    out = tmp_path / "r.csv"
    subprocess.run(
        [sys.executable, str(ROOT / "evals" / "collect.py"), str(tmp_path / "runs"), "-o", str(out)],
        check=True,
        capture_output=True,
    )
    rows = {r["condition"]: r for r in csv.DictReader(out.open())}
    assert int(rows["good"]["warnings"]) == 0
    assert int(rows["bad"]["warnings"]) >= 4


def test_collect_script_honors_style_and_timings_in_task_json(tmp_path):
    from pixelsmith.anim import build

    task = tmp_path / "runs" / "T_smooth"
    task.mkdir(parents=True)
    (task / "task.json").write_text(json.dumps({"loop": True, "anchor": "bottom", "style": "smooth"}))
    for cond, name in (("smooth_ok", "idle"), ("choppy_bad", "idle_choppy")):
        run_dir = task / cond / "run1"
        build(str(SLIME / "anims" / name / "spec.json"), str(run_dir), scale=1)
    out = tmp_path / "r_smooth.csv"
    subprocess.run(
        [sys.executable, str(ROOT / "evals" / "collect.py"), str(tmp_path / "runs"), "-o", str(out)],
        check=True,
        capture_output=True,
    )
    rows = {r["condition"]: r for r in csv.DictReader(out.open())}
    assert int(rows["smooth_ok"]["warnings"]) == 0
    assert int(rows["choppy_bad"]["warnings"]) >= 2



def test_frozen_corpora_and_baseline_exist_and_resolve():
    for split, expected_count in (("calibration", 10), ("held_out", 12), ("blind_extra", 4)):
        exp_file = CORPUS / split / "expected.json"
        assert exp_file.exists(), f"missing {exp_file}"
        entries = json.loads(exp_file.read_text(encoding="utf-8"))
        assert len(entries) == expected_count
        for item in entries:
            spec_path = CORPUS / split / item["id"] / "spec.json"
            assert spec_path.exists(), f"missing {spec_path}"
            spec = load_spec(str(spec_path))
            frames = resolve_frames(spec)
            assert len(frames) >= 2
            rep = lint_animation(spec, frames)
            assert isinstance(rep["findings"], list)

    baseline = json.loads((CORPUS / "baseline_v0_2_0.json").read_text(encoding="utf-8"))
    assert len(baseline["calibration"]) == 10
    assert len(baseline["held_out"]) == 12
    assert "held_out_summary" in baseline


def test_blind_pack_anonymizes_separates_twins_and_adds_repeat(tmp_path):
    out = tmp_path / "pack"
    res = subprocess.run(
        [
            sys.executable,
            str(ROOT / "evals" / "blind_pack.py"),
            str(CORPUS / "calibration"),
            str(CORPUS / "held_out"),
            str(CORPUS / "blind_extra"),
            "-o",
            str(out),
            "--seed",
            "42",
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr
    html = (out / "index.html").read_text(encoding="utf-8")
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    clips = key["clips"]
    assert len(clips) == 21  # 8 matched pairs (16) + 4 blind_extra + 1 repeat
    # No original spec names leak into index.html
    for c in clips:
        assert c["name"] not in html
        assert (out / c["gif"]).exists()
    # Exactly 1 repeat clip, non-adjacent to its source
    repeats = [i for i, c in enumerate(clips) if c.get("repeat_of")]
    assert len(repeats) == 1
    r_idx = repeats[0]
    orig_idx = next(i for i, c in enumerate(clips) if c["clip_id"] == clips[r_idx]["repeat_of"])
    assert abs(r_idx - orig_idx) > 1
    # Matched twins never land adjacent
    by_pair = {}
    for i, c in enumerate(clips):
        if c.get("pair") and not c.get("repeat_of"):
            by_pair.setdefault(c["pair"], []).append(i)
    assert len(by_pair) == 8
    for pair_id, idxs in by_pair.items():
        assert len(idxs) == 2 and abs(idxs[0] - idxs[1]) > 1, f"adjacent twins for {pair_id}: {idxs}"


def test_blind_pack_rejects_empty_dir(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    res = subprocess.run(
        [sys.executable, str(ROOT / "evals" / "blind_pack.py"), str(empty), "-o", str(tmp_path / "o")],
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "no animation specs" in res.stderr.lower()


def test_score_ratings_computes_counts_tied_spearman_and_validates(tmp_path):
    out = tmp_path / "pack"
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "evals" / "blind_pack.py"),
            str(CORPUS / "calibration"),
            str(CORPUS / "held_out"),
            str(CORPUS / "blind_extra"),
            "-o",
            str(out),
            "--seed",
            "7",
        ],
        check=True,
        capture_output=True,
    )
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    ratings_csv = tmp_path / "ratings.csv"
    with ratings_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["clip_id", "score"])
        for c in key["clips"]:
            # Assign tied 5 for clean / 0-warning clips and tied 2 for defective / warned clips
            score = 5 if c.get("variant") == "clean" else (3 if c.get("split") == "blind_extra" else 2)
            w.writerow([c["clip_id"], score])

    res = subprocess.run(
        [sys.executable, str(ROOT / "evals" / "score_ratings.py"), str(out / "key.json"), str(ratings_csv), "--json"],
        check=True,
        capture_output=True,
        text=True,
    )
    summary = json.loads(res.stdout)
    assert summary["pairs_total"] == 8
    assert summary["pair_strict_wins"] == 8
    assert summary["repeat_abs_diff"] == 0
    assert summary["spearman_rho"] is not None

    # Negative: out-of-range rating and missing clip_id fail cleanly
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text("clip_id,score\nclip_01,9\n", encoding="utf-8")
    bad_res = subprocess.run(
        [sys.executable, str(ROOT / "evals" / "score_ratings.py"), str(out / "key.json"), str(bad_csv)],
        capture_output=True,
        text=True,
    )
    assert bad_res.returncode != 0


def _meets_targets(exact: int, clean_fp: int, defect_recall: int) -> bool:
    return exact >= 10 and clean_fp <= 1 and defect_recall >= 5


def test_held_out_corpus_improves_over_v0_2_0_baseline():
    baseline = json.loads((CORPUS / "baseline_v0_2_0.json").read_text(encoding="utf-8"))
    b_sum = baseline["held_out_summary"]
    # Negative proof: unchanged v0.2.0 baseline fails the held-out targets (4/12 exact, 3/6 FP, 1/6 recall)
    assert not _meets_targets(b_sum["exact_matches"], b_sum["clean_false_positives"], b_sum["defect_recall"])

    entries = json.loads((CORPUS / "held_out" / "expected.json").read_text(encoding="utf-8"))
    exact = clean_fp = defect_recall = 0
    for item in entries:
        sp = load_spec(str(CORPUS / "held_out" / item["id"] / "spec.json"))
        rep = lint_animation(sp, resolve_frames(sp))
        got = {f["code"] for f in rep["findings"] if f["level"] == "warn"}
        exp_warn = bool(item["expect_warn"])
        req = set(item.get("expect_codes", []))
        if (not exp_warn and not got) or (exp_warn and req.issubset(got)):
            exact += 1
        if not exp_warn and got:
            clean_fp += 1
        if exp_warn and req.issubset(got):
            defect_recall += 1

    assert _meets_targets(exact, clean_fp, defect_recall), (exact, clean_fp, defect_recall)
    assert exact > b_sum["exact_matches"]


