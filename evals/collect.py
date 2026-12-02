"""Collect consistency metrics for evaluation runs.

    python evals/collect.py runs/ -o results.csv

Expects runs/<task>/<condition>/<run>/frames/*.png and an optional runs/<task>/task.json
with {"loop": bool, "anchor": "bottom"|"none", "root_motion": bool}.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from pixelsmith.animlint import lint_png_frames


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="runs directory")
    ap.add_argument("-o", "--output", default="results.csv")
    args = ap.parse_args()

    rows = []
    codes_seen = set()
    for task_dir in sorted(p for p in Path(args.root).iterdir() if p.is_dir()):
        cfg_path = task_dir / "task.json"
        cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
        for cond_dir in sorted(p for p in task_dir.iterdir() if p.is_dir()):
            for run_dir in sorted(p for p in cond_dir.iterdir() if p.is_dir()):
                frames = sorted((run_dir / "frames").glob("*.png"))
                if len(frames) < 2:
                    print(f"skip {run_dir}: needs at least 2 PNG frames in frames/", file=sys.stderr)
                    continue
                rep = lint_png_frames(
                    [str(f) for f in frames],
                    loop=cfg.get("loop", True),
                    anchor=cfg.get("anchor", "bottom"),
                    root_motion=cfg.get("root_motion", False),
                    style=cfg.get("style"),
                )
                counts = Counter(f["code"] for f in rep["findings"] if f["level"] == "warn")
                codes_seen |= set(counts)
                ratios = rep["metrics"]["changed_ratio"]
                rows.append(
                    {
                        "task": task_dir.name,
                        "condition": cond_dir.name,
                        "run": run_dir.name,
                        "frames": rep["metrics"]["frames"],
                        "colors_total": rep["metrics"]["colors_total"],
                        "warnings": sum(counts.values()),
                        "mean_changed_ratio": round(sum(ratios) / len(ratios), 3) if ratios else 0,
                        "loop_seam": rep["metrics"]["loop_seam"],
                        "_counts": counts,
                    }
                )
    base = ["task", "condition", "run", "frames", "colors_total", "warnings", "mean_changed_ratio", "loop_seam"]
    cols = base + sorted(codes_seen)
    with open(args.output, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            counts = r.pop("_counts")
            r.update({c: counts.get(c, 0) for c in codes_seen})
            w.writerow(r)
    print(f"wrote {len(rows)} runs -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
