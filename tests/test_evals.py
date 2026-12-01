import csv
import json
import subprocess
import sys

from conftest import ROOT, SLIME
from pixelsmith.anim import load_spec, resolve_frames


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
