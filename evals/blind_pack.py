"""Build a shuffled, anonymized HTML + GIF blind human rating pack.

    python evals/blind_pack.py evals/corpus/calibration evals/corpus/held_out evals/corpus/blind_extra -o out/blind_pack --seed 42

Writes `index.html` (clips named only `clip_01`..`clip_NN`, 1-5 smoothness rating buttons, and a
Download `ratings.csv` button) plus `key.json` (kept aside for `evals/score_ratings.py`).
Matched twins and the single repeated consistency-check clip are constrained never to appear adjacent.
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

from pixelsmith.anim import build, load_spec, resolve_frames
from pixelsmith.animlint import lint_animation


def _discover(paths: List[str], include_unpaired: bool = False) -> List[dict]:
    items: List[dict] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            continue
        exp = p / "expected.json"
        if exp.exists():
            entries = json.loads(exp.read_text(encoding="utf-8"))
            has_pairs = any(e.get("pair") for e in entries)
            for e in entries:
                if has_pairs and not include_unpaired and p.name in ("calibration", "held_out") and not e.get("pair"):
                    continue
                spec_path = p / e["id"] / "spec.json"
                items.append({
                    "source_spec": str(spec_path),
                    "name": e["id"],
                    "split": p.name,
                    "pair": e.get("pair"),
                    "variant": e.get("variant", "unknown"),
                })
        elif (p / "spec.json").exists():
            items.append({"source_spec": str(p / "spec.json"), "name": p.name, "split": "custom", "pair": None, "variant": "unknown"})
        elif p.is_dir():
            for sp in sorted(p.rglob("spec.json")):
                items.append({"source_spec": str(sp), "name": sp.parent.name, "split": p.name, "pair": None, "variant": "unknown"})
    return items


def _valid_order(order: List[dict]) -> bool:
    for i in range(len(order) - 1):
        a, b = order[i], order[i + 1]
        if a["source_spec"] == b["source_spec"]:
            return False
        if a.get("pair") and a.get("pair") == b.get("pair"):
            return False
    return True


def _shuffle_non_adjacent(items: List[dict], seed: int) -> List[dict]:
    rng = random.Random(seed)
    pool = [dict(x) for x in items]
    if pool:
        dup = dict(pool[0])
        dup["_is_repeat"] = True
        pool.append(dup)
    if len(pool) <= 3:
        rng.shuffle(pool)
        return pool
    for _ in range(5000):
        cand = list(pool)
        rng.shuffle(cand)
        if _valid_order(cand):
            return cand
    return pool


_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Blind Pixel Animation Smoothness Rating</title>
<style>
  body {{ font-family: system-ui, sans-serif; max-width: 900px; margin: 2rem auto; padding: 0 1rem; background: #181a22; color: #ececf2; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 1rem; }}
  .card {{ background: #242836; border-radius: 8px; padding: 1rem; text-align: center; }}
  .card img {{ image-rendering: pixelated; background: #ececf2; border-radius: 4px; padding: 8px; max-width: 160px; }}
  .btns {{ display: flex; justify-content: center; gap: 6px; margin-top: 0.75rem; }}
  .btns button {{ width: 32px; height: 32px; border: 1px solid #566c86; border-radius: 4px; background: #1a1c2c; color: #ececf2; cursor: pointer; font-weight: 600; }}
  .btns button.sel {{ background: #38b764; color: #1a1c2c; border-color: #a7f070; }}
  #dl {{ margin: 1.5rem 0; padding: 0.7rem 1.2rem; font-size: 1rem; font-weight: 600; border-radius: 6px; border: none; background: #41a6f6; color: #1a1c2c; cursor: pointer; }}
</style>
</head>
<body>
<h1>Blind Animation Smoothness Check</h1>
<p>Rate each looping clip from <b>1</b> (choppy / broken / mechanical) to <b>5</b> (smooth / natural timing and motion), then download <code>ratings.csv</code>.</p>
<button id="dl" onclick="downloadCsv()">Download ratings.csv (<span id="cnt">0</span>/{total} rated)</button>
<div class="grid">
{cards}
</div>
<script>
const scores = {{}};
const total = {total};
const ids = {ids_json};
function pick(id, val, btn) {{
  scores[id] = val;
  btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('sel'));
  btn.classList.add('sel');
  document.getElementById('cnt').textContent = Object.keys(scores).length;
}}
function downloadCsv() {{
  if (Object.keys(scores).length < total) {{
    alert('Please rate all ' + total + ' clips before downloading.');
    return;
  }}
  let lines = ['clip_id,score'];
  ids.forEach(id => lines.push(id + ',' + scores[id]));
  const blob = new Blob([lines.join('\\n') + '\\n'], {{type: 'text/csv'}});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'ratings.csv';
  a.click();
}}
</script>
</body>
</html>
"""


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build a shuffled blind HTML + GIF smoothness rating pack.")
    ap.add_argument("dirs", nargs="+", help="folders containing animation specs or expected.json")
    ap.add_argument("--extra-dir", action="append", default=[], help="additional folder of blind specs")
    ap.add_argument("--all", action="store_true", help="include unpaired calibration/held-out specs too")
    ap.add_argument("-o", "--out", default="out/blind_pack", help="output directory")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--scale", type=int, default=8)
    args = ap.parse_args(argv)

    items = _discover(list(args.dirs) + list(args.extra_dir), include_unpaired=args.all)
    if not items:
        sys.stderr.write("error: no animation specs found in the given paths\n")
        return 2

    ordered = _shuffle_non_adjacent(items, args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    first_seen: Dict[str, str] = {}
    clips: List[dict] = []
    cards: List[str] = []

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for i, entry in enumerate(ordered):
            cid = f"clip_{i + 1:02d}"
            gif_name = f"{cid}.gif"
            spec = load_spec(entry["source_spec"])
            rep = lint_animation(spec, resolve_frames(spec))
            warns = [f["code"] for f in rep["findings"] if f["level"] == "warn"]
            b = build(entry["source_spec"], str(tmp / cid), scale=args.scale)
            shutil.copyfile(b["files"]["gif"], out / gif_name)

            repeat_of = first_seen.get(entry["source_spec"])
            if repeat_of is None:
                first_seen[entry["source_spec"]] = cid

            clips.append({
                "clip_id": cid,
                "gif": gif_name,
                "name": entry["name"],
                "split": entry["split"],
                "pair": entry.get("pair"),
                "variant": entry.get("variant"),
                "repeat_of": repeat_of,
                "lint_warnings": len(warns),
                "lint_codes": warns,
            })
            btns = "".join(
                f"<button onclick=\"pick('{cid}', {v}, this)\">{v}</button>" for v in range(1, 6)
            )
            cards.append(
                f"<div class='card'><div><b>{cid}</b></div>"
                f"<img src='{gif_name}' alt='{cid}'><div class='btns'>{btns}</div></div>"
            )

    html = _HTML.format(
        total=len(clips),
        cards="\n".join(cards),
        ids_json=json.dumps([c["clip_id"] for c in clips]),
    )
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "key.json").write_text(json.dumps({"seed": args.seed, "clips": clips}, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(clips)} anonymized clips -> {out / 'index.html'} (key: {out / 'key.json'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
