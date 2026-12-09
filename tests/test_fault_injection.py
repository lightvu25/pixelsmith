"""Wave 3 tests — Reproducible Fault-Injection Mutant Evaluation (Recall >= 95%, Clean FP <= 5%)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from conftest import ROOT

GEN_PATH = ROOT / "evals" / "mutants_v3" / "generate_mutants.py"


def _load_gen():
    spec = importlib.util.spec_from_file_location("generate_mutants", GEN_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_fault_injection_held_out_recall_and_clean_fp():
    mod = _load_gen()
    report = mod.run_fault_injection_benchmark(
        per_class_dev=10,
        per_class_held_out=10,
        clean_dev=10,
        clean_held_out=10,
        out_report_path=None,
    )
    for split in ("dev", "held_out"):
        sp = report["splits"][split]
        assert len(sp["rig_profiles_tested"]) >= 4, f"{split} tested fewer than 4 rig profiles: {sp['rig_profiles_tested']}"
        assert sp["clean_fp_rate"] <= 0.05, f"{split} clean FP {sp['clean_fp_rate']} > 5%"
        assert sp["overall_recall"] >= 0.95, f"{split} overall recall {sp['overall_recall']} < 95%"
        for fcls, st in sp["by_class"].items():
            assert st["recall"] >= 0.95, f"{split}/{fcls} recall {st['recall']} < 95% (missed: {st['missed_cases']})"
