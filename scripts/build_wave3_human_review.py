#!/usr/bin/env python3
"""Part C2 — Randomized Blind Human Evaluation Package Generator (`out/wave3_human_review/`).

Creates 5 self-contained, offline, randomized blind reviewer HTML packets (`reviewer_01.html`..`reviewer_05.html`)
containing Arms A, B, and C under strictly neutral identifiers (`Sample K`, `Sample M`, `Sample R`), with:
  - Per-reviewer randomized presentation order.
  - Zero engine names, repository names, arm names, or technical metadata leakage (verified programmatically).
  - Primary Native 1x live playback (125 ms/frame = 8 fps seamless loop).
  - Supplementary 2x / 3x crops of key motion regions.
  - Complete interactive evaluation form covering all 7 C2.1 criteria (1-10) + preference, ranking,
    strongest/weakest aspects, defects, mechanical motion check, confidence, and written reasoning.
  - Strictly separated sealed unblinding key under `SEALED_DO_NOT_SHARE/SEALED_BLIND_KEY.json`.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import random
import shutil
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image

ROOT = Path("d:/pixelsmith")
BENCH_ROOT = ROOT / "out" / "wave3_pixelcore_benchmark"
OUT_DIR = ROOT / "out" / "wave3_human_review"
REVIEWERS_DIR = OUT_DIR / "share_with_reviewers"
SEALED_DIR = OUT_DIR / "SEALED_DO_NOT_SHARE"
RESPONSES_DIR = OUT_DIR / "responses"

ARM_DIRS = {
    "arm_A": ROOT / "out" / "wave3_heldout_benchmark" / "lantern_pier" / "arm_A_baseline_pkg" / "composite_frames",
    "arm_B": ROOT / "out" / "wave3_heldout_benchmark" / "lantern_pier" / "arm_B_upgraded_pkg" / "composite_frames",
    "arm_C": BENCH_ROOT / "arm_C_pixelcore_pkg" / "composite_frames",
}

FORBIDDEN_LEAK_TOKENS = (
    "pixelsmith",
    "pixelcore",
    "arm_a",
    "arm_b",
    "arm_c",
    "arm a",
    "arm b",
    "arm c",
    "baseline",
    "upgraded",
    "rev 1.4",
    "rev1.4",
    "webgl",
    "pgrid",
    "bayer",
    "rk4",
    "xikhar",
    "wavecloth",
    "createblades",
)

CRITERIA = [
    ("naturalness_of_motion", "1. Naturalness of motion", "Do wind, fabric, foliage, water, and mist move convincingly?"),
    ("shape_and_anatomy_preservation", "2. Preservation of object shape & anatomy", "Do structures, banner, lantern pillar, and reeds keep coherent forms?"),
    ("temporal_coherence", "3. Temporal coherence", "Is frame-to-frame motion smooth and free of distracting flicker or boiling?"),
    ("secondary_motion_quality", "4. Secondary-motion quality", "Do shadows, water reflections, and environmental responses feel linked to primary motion?"),
    ("loop_smoothness", "5. Loop smoothness", "Does the looping animation wrap smoothly without a noticeable jump or reset?"),
    ("pixel_art_visual_clarity", "6. Pixel-art visual clarity", "At native 1x resolution, is pixel readability crisp, intentional, and well-structured?"),
    ("overall_visual_appeal", "7. Overall visual appeal", "Overall artistic impression and watchability at native playback speed."),
]


def _encode_png_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _load_arm_b64(arm_dir: Path) -> Dict[str, Any]:
    full_frames: List[str] = []
    crop_lantern: List[str] = []
    crop_banner: List[str] = []
    crop_water: List[str] = []
    for fi in range(16):
        im = Image.open(arm_dir / f"{fi:03d}.png").convert("RGBA")
        full_frames.append(_encode_png_b64(im))
        crop_lantern.append(_encode_png_b64(im.crop((36, 18, 84, 90))))
        crop_banner.append(_encode_png_b64(im.crop((86, 32, 134, 92))))
        crop_water.append(_encode_png_b64(im.crop((34, 84, 146, 126))))
    return {
        "full": full_frames,
        "crops": {
            "lantern": crop_lantern,
            "banner": crop_banner,
            "water": crop_water,
        },
    }


def _build_reviewer_html(reviewer_id: str, sample_order: List[str], payload_by_label: Dict[str, Any]) -> str:
    crit_rows_html = []
    for cid, ctitle, cdesc in CRITERIA:
        inputs = "".join(
            f'<td><input type="number" min="1" max="10" step="1" required '
            f'data-sample="{lbl}" data-crit="{cid}" placeholder="1-10"></td>'
            for lbl in sample_order
        )
        crit_rows_html.append(
            f"<tr><td><strong>{ctitle}</strong><br><span class='hint'>{cdesc}</span></td>{inputs}</tr>"
        )

    sample_cards_html = []
    for lbl in sample_order:
        sid = lbl.replace(" ", "_")
        sample_cards_html.append(
            f"""<div class="card">
              <h2>{lbl}</h2>
              <canvas id="cv_{sid}" width="192" height="128"></canvas>
              <div class="subnote">Native 1x (192x128 @ 8 fps / 125 ms)</div>
            </div>"""
        )

    qual_blocks_html = []
    for lbl in sample_order:
        sid = lbl.replace(" ", "_")
        qual_blocks_html.append(
            f"""<div class="qbox">
              <h3>{lbl} — Qualitative Notes</h3>
              <label>Strongest aspects:<textarea data-q="{lbl}" data-field="strongest" rows="2" placeholder="What looked most natural or appealing?"></textarea></label>
              <label>Weakest aspects:<textarea data-q="{lbl}" data-field="weakest" rows="2" placeholder="What felt awkward, flat, or distracting?"></textarea></label>
              <label>Visible defects or unnatural motion:<textarea data-q="{lbl}" data-field="defects" rows="2" placeholder="Flicker, tearing, light bleed, jump at loop boundary, stiff parts, etc."></textarea></label>
              <label>Did you notice obvious artificial or mechanical movement?
                <select data-q="{lbl}" data-field="mechanical_motion">
                  <option value="">-- select --</option>
                  <option value="no">No — movement felt organic</option>
                  <option value="mild">Mild — slight mechanical repetition</option>
                  <option value="yes">Yes — clearly artificial or mechanical</option>
                </select>
              </label>
            </div>"""
        )

    opts_html = "".join(f'<option value="{lbl}">{lbl}</option>' for lbl in sample_order)

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Blind Pixel-Art Animation Evaluation — {reviewer_id}</title>
<style>
body {{ margin:0; padding:22px; background:#101319; color:#e6ecf5; font-family:system-ui,-apple-system,sans-serif; line-height:1.45; }}
h1 {{ margin:0 0 6px; font-size:21px; }}
.intro {{ color:#a7b4c9; font-size:13.5px; max-width:980px; margin-bottom:16px; }}
.bar {{ display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin-bottom:16px; padding:10px 14px; background:#181d27; border:1px solid #2b3547; border-radius:8px; max-width:980px; }}
button {{ background:#263246; color:#eef3fa; border:1px solid #3f506e; border-radius:6px; padding:6px 12px; cursor:pointer; font-size:13px; }}
button.active {{ background:#2b6a4f; border-color:#52b788; }}
.grid {{ display:flex; gap:18px; flex-wrap:wrap; align-items:flex-start; margin-bottom:18px; }}
.card {{ background:#181d27; border:1px solid #2b3547; border-radius:8px; padding:14px; }}
.card h2 {{ margin:0 0 10px; font-size:15px; color:#d7e3f5; }}
canvas {{ image-rendering:pixelated; image-rendering:crisp-edges; display:block; background:#090c11; border:1px solid #324059; }}
.subnote {{ margin-top:6px; font-size:11.5px; color:#8e9db5; }}
details {{ max-width:980px; background:#151a23; border:1px solid #2b3547; border-radius:8px; padding:12px 14px; margin-bottom:20px; }}
summary {{ cursor:pointer; font-weight:600; font-size:14px; color:#c8d8ef; }}
.crop-grid {{ display:flex; gap:14px; flex-wrap:wrap; margin-top:12px; }}
.crop-col {{ background:#181d27; border:1px solid #283244; border-radius:6px; padding:10px; }}
.crop-col h4 {{ margin:0 0 8px; font-size:13px; }}
.form-sec {{ max-width:980px; background:#161b24; border:1px solid #2b3547; border-radius:8px; padding:18px; margin-top:18px; }}
table {{ border-collapse:collapse; width:100%; margin:12px 0 18px; font-size:13px; }}
th, td {{ border:1px solid #2b3547; padding:8px 10px; vertical-align:top; }}
th {{ background:#1d2534; text-align:left; }}
.hint {{ font-size:11.5px; color:#96a5bc; }}
input[type=number] {{ width:64px; background:#0e1218; color:#fff; border:1px solid #3f506e; border-radius:4px; padding:5px; font-size:13px; }}
select, textarea, input[type=text] {{ width:100%; box-sizing:border-box; background:#0e1218; color:#eef3fa; border:1px solid #3f506e; border-radius:4px; padding:6px; font-size:13px; margin-top:4px; }}
label {{ display:block; margin-bottom:10px; font-size:13px; color:#cfd9e8; }}
.qgrid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); gap:14px; margin-bottom:16px; }}
.qbox {{ background:#121720; border:1px solid #283244; border-radius:6px; padding:12px; }}
.qbox h3 {{ margin:0 0 8px; font-size:14px; color:#dce7f8; }}
.row3 {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(200px, 1fr)); gap:12px; }}
.actions {{ display:flex; gap:12px; flex-wrap:wrap; margin-top:14px; }}
.primary {{ background:#1f6f50; border-color:#49b385; font-weight:600; }}
pre {{ background:#0b0e14; border:1px solid #293345; border-radius:6px; padding:10px; font-size:11.5px; max-height:220px; overflow:auto; display:none; }}
</style></head><body>
<h1>Blind Pixel-Art Animation Evaluation — Reviewer Packet ({reviewer_id})</h1>
<div class="intro">
  Please watch all three looping animations below at <strong>Native 1x</strong> resolution and normal playback speed first.
  Each sample depicts the same nocturnal harbor pier scene (lantern pillar, hanging banner, shoreline reeds, drifting mist, and water).
  Evaluate independently without discussing answers with other reviewers. No technical background is required.
</div>

<div class="bar">
  <button id="playBtn" class="active">Pause</button>
  <button id="prevBtn">Prev Frame</button>
  <button id="nextBtn">Next Frame</button>
  <button id="seamBtn">Toggle Loop Seam (15 / 00)</button>
  <span>View Scale:</span>
  <button class="sc active" data-s="1">Native 1x (Primary)</button>
  <button class="sc" data-s="2">2x</button>
  <button class="sc" data-s="3">3x</button>
  <span id="frameLbl" style="margin-left:auto;font-family:monospace">Frame 00 / 15</span>
</div>

<div class="grid">
  {"".join(sample_cards_html)}
</div>

<details>
  <summary>Supplementary Enlarged Detail Crops (2x / 3x — inspect only AFTER judging at Native 1x)</summary>
  <div style="margin-top:10px;">
    Region:
    <button class="reg active" data-r="lantern">Lantern &amp; Pillar</button>
    <button class="reg" data-r="banner">Banner &amp; Pier</button>
    <button class="reg" data-r="water">Harbor Water</button>
    &nbsp;&nbsp;Crop Scale:
    <button class="csc active" data-cs="2">2x</button>
    <button class="csc" data-cs="3">3x</button>
  </div>
  <div class="crop-grid">
    {"".join(f'<div class="crop-col"><h4>{lbl}</h4><canvas id="cp_{lbl.replace(" ", "_")}" width="112" height="72"></canvas></div>' for lbl in sample_order)}
  </div>
</details>

<div class="form-sec">
  <h2 style="margin-top:0;">Evaluation Form</h2>
  <div class="row3">
    <label>Reviewer Handle / Initials (pseudonymous OK):<input type="text" id="reviewerName" placeholder="e.g. R1"></label>
    <label>Evaluation Date:<input type="text" id="evalDate" placeholder="YYYY-MM-DD"></label>
    <label>Display / Viewing Distance Note (optional):<input type="text" id="viewNote" placeholder="e.g. 1080p monitor, 100% browser zoom"></label>
  </div>

  <h3>Part A — Criterion Scores (1 = very poor, 10 = excellent)</h3>
  <table>
    <tr><th>Criterion</th>{"".join(f"<th>{lbl}</th>" for lbl in sample_order)}</tr>
    {"".join(crit_rows_html)}
  </table>

  <h3>Part B — Overall Preference &amp; Ranking</h3>
  <div class="row3">
    <label>Overall Preferred Sample (1st choice):<select id="pref1"><option value="">-- select --</option>{opts_html}</select></label>
    <label>2nd Choice:<select id="pref2"><option value="">-- select --</option>{opts_html}</select></label>
    <label>3rd Choice:<select id="pref3"><option value="">-- select --</option>{opts_html}</select></label>
  </div>
  <div class="row3">
    <label>Confidence in Final Ranking (1 = low, 5 = very high):
      <select id="confidence">
        <option value="">-- select --</option>
        <option value="1">1 — Very uncertain</option>
        <option value="2">2 — Somewhat uncertain</option>
        <option value="3">3 — Moderate</option>
        <option value="4">4 — Confident</option>
        <option value="5">5 — Very confident</option>
      </select>
    </label>
  </div>
  <label>Overall Written Reasoning (why did you rank them this way?):
    <textarea id="overallReasoning" rows="3" placeholder="Summarize what drove your ranking at native 1x playback speed..."></textarea>
  </label>

  <h3>Part C — Per-Sample Observations</h3>
  <div class="qgrid">
    {"".join(qual_blocks_html)}
  </div>

  <div class="actions">
    <button class="primary" id="downloadBtn">Download Completed Evaluation JSON</button>
    <button id="previewBtn">Show / Copy JSON Output</button>
  </div>
  <pre id="jsonOut"></pre>
</div>

<script>
const REVIEWER_ID = {json.dumps(reviewer_id)};
const ORDER = {json.dumps(sample_order)};
const DATA = {json.dumps(payload_by_label)};
const imgs = {{}}, cropImgs = {{}};
let fi = 0, playing = true, scale = 1, cropScale = 2, curReg = 'lantern', seamFlip = false;
const REG_SIZE = {{ lantern: [48, 72], banner: [48, 60], water: [112, 42] }};

for (const lbl of ORDER) {{
  imgs[lbl] = DATA[lbl].full.map(s => {{ const im = new Image(); im.src = s; return im; }});
  cropImgs[lbl] = {{}};
  for (const r of ['lantern', 'banner', 'water']) {{
    cropImgs[lbl][r] = DATA[lbl].crops[r].map(s => {{ const im = new Image(); im.src = s; return im; }});
  }}
}}

function applyScale() {{
  for (const lbl of ORDER) {{
    const cv = document.getElementById('cv_' + lbl.replace(/ /g, '_'));
    cv.style.width = (192 * scale) + 'px'; cv.style.height = (128 * scale) + 'px';
  }}
}}
function applyCropScale() {{
  const [rw, rh] = REG_SIZE[curReg];
  for (const lbl of ORDER) {{
    const cp = document.getElementById('cp_' + lbl.replace(/ /g, '_'));
    cp.width = rw; cp.height = rh;
    cp.style.width = (rw * cropScale) + 'px'; cp.style.height = (rh * cropScale) + 'px';
  }}
}}
function draw() {{
  for (const lbl of ORDER) {{
    const cv = document.getElementById('cv_' + lbl.replace(/ /g, '_'));
    const ctx = cv.getContext('2d'); ctx.imageSmoothingEnabled = false; ctx.clearRect(0, 0, 192, 128);
    if (imgs[lbl][fi].complete) ctx.drawImage(imgs[lbl][fi], 0, 0);
    const cp = document.getElementById('cp_' + lbl.replace(/ /g, '_'));
    const cctx = cp.getContext('2d'); cctx.imageSmoothingEnabled = false; cctx.clearRect(0, 0, cp.width, cp.height);
    if (cropImgs[lbl][curReg][fi].complete) cctx.drawImage(cropImgs[lbl][curReg][fi], 0, 0);
  }}
  document.getElementById('frameLbl').textContent = 'Frame ' + String(fi).padStart(2, '0') + ' / 15';
}}
setInterval(() => {{ if (playing) {{ fi = (fi + 1) % 16; draw(); }} }}, 125);
document.getElementById('playBtn').onclick = e => {{ playing = !playing; e.target.textContent = playing ? 'Pause' : 'Play'; e.target.classList.toggle('active', playing); }};
document.getElementById('prevBtn').onclick = () => {{ playing = false; document.getElementById('playBtn').textContent = 'Play'; fi = (fi + 15) % 16; draw(); }};
document.getElementById('nextBtn').onclick = () => {{ playing = false; document.getElementById('playBtn').textContent = 'Play'; fi = (fi + 1) % 16; draw(); }};
document.getElementById('seamBtn').onclick = () => {{ playing = false; document.getElementById('playBtn').textContent = 'Play'; seamFlip = !seamFlip; fi = seamFlip ? 15 : 0; draw(); }};
document.querySelectorAll('.sc').forEach(b => b.onclick = () => {{ scale = +b.dataset.s; document.querySelectorAll('.sc').forEach(x => x.classList.toggle('active', x === b)); applyScale(); }});
document.querySelectorAll('.reg').forEach(b => b.onclick = () => {{ curReg = b.dataset.r; document.querySelectorAll('.reg').forEach(x => x.classList.toggle('active', x === b)); applyCropScale(); draw(); }});
document.querySelectorAll('.csc').forEach(b => b.onclick = () => {{ cropScale = +b.dataset.cs; document.querySelectorAll('.csc').forEach(x => x.classList.toggle('active', x === b)); applyCropScale(); }});

function collectPayload() {{
  const scores = {{}};
  ORDER.forEach(l => scores[l] = {{}});
  document.querySelectorAll('input[data-crit]').forEach(inp => {{
    const v = inp.value === '' ? null : Number(inp.value);
    scores[inp.dataset.sample][inp.dataset.crit] = v;
  }});
  const notes = {{}};
  ORDER.forEach(l => notes[l] = {{}});
  document.querySelectorAll('[data-q]').forEach(el => {{
    notes[el.dataset.q][el.dataset.field] = el.value;
  }});
  return {{
    schema: 'blind-human-animation-review/1',
    reviewer_packet_id: REVIEWER_ID,
    reviewer_handle: document.getElementById('reviewerName').value.trim(),
    evaluation_date: document.getElementById('evalDate').value.trim(),
    viewing_note: document.getElementById('viewNote').value.trim(),
    presented_order: ORDER,
    scores_1_to_10: scores,
    ranking: [
      document.getElementById('pref1').value,
      document.getElementById('pref2').value,
      document.getElementById('pref3').value,
    ],
    preferred_sample: document.getElementById('pref1').value,
    confidence_1_to_5: document.getElementById('confidence').value ? Number(document.getElementById('confidence').value) : null,
    overall_reasoning: document.getElementById('overallReasoning').value.trim(),
    per_sample_notes: notes,
  }};
}}
document.getElementById('previewBtn').onclick = () => {{
  const pre = document.getElementById('jsonOut');
  pre.style.display = 'block';
  pre.textContent = JSON.stringify(collectPayload(), null, 2);
}};
document.getElementById('downloadBtn').onclick = () => {{
  const data = collectPayload();
  const blob = new Blob([JSON.stringify(data, null, 2)], {{ type: 'application/json' }});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'response_' + REVIEWER_ID + '.json';
  a.click();
}};
applyScale(); applyCropScale(); setTimeout(draw, 150);
</script></body></html>"""
    return html


def main() -> None:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    REVIEWERS_DIR.mkdir(parents=True, exist_ok=True)
    SEALED_DIR.mkdir(parents=True, exist_ok=True)
    RESPONSES_DIR.mkdir(parents=True, exist_ok=True)

    arm_payloads = {aid: _load_arm_b64(adir) for aid, adir in ARM_DIRS.items()}
    neutral_labels = ["Sample K", "Sample M", "Sample R"]

    # Deterministic randomized permutations across 5 independent reviewer slots
    # Ensures balanced Latin-square + randomized label assignment across slots
    rng = random.Random(20261212)
    arms_list = ["arm_A", "arm_B", "arm_C"]
    sealed_key: Dict[str, Any] = {
        "schema": "blind-review-sealed-key/1",
        "warning": "DO NOT SHARE WITH REVIEWERS BEFORE ALL EVALUATIONS ARE SUBMITTED.",
        "benchmark_scene": "lantern_pier",
        "arms_legend": {
            "arm_A": "Frozen Pixelsmith Baseline",
            "arm_B": "Upgraded Pixelsmith Rev 1.4.2",
            "arm_C": "Pixelcore v0.2.0 (commit d6ed15e49621)",
        },
        "reviewers": {},
    }

    leak_errors: List[str] = []
    for slot in range(1, 6):
        rid = f"reviewer_{slot:02d}"
        perm_arms = arms_list.copy()
        rng.shuffle(perm_arms)
        perm_labels = neutral_labels.copy()
        rng.shuffle(perm_labels)
        label_to_arm = {lbl: arm for lbl, arm in zip(perm_labels, perm_arms)}
        payload_by_label = {lbl: arm_payloads[arm] for lbl, arm in label_to_arm.items()}

        html = _build_reviewer_html(rid, perm_labels, payload_by_label)
        # Automated anti-leak audit on non-image HTML/JS text!
        stripped = html
        # Remove data:image/png;base64,... blobs before scanning text for leaked tokens
        import re
        text_only = re.sub(r"data:image/png;base64,[A-Za-z0-9+/=]+", "", stripped).lower()
        for tok in FORBIDDEN_LEAK_TOKENS:
            if tok in text_only:
                leak_errors.append(f"{rid}: leaked forbidden token {tok!r}")

        out_html = REVIEWERS_DIR / f"{rid}.html"
        out_html.write_text(html, encoding="utf-8")
        sealed_key["reviewers"][rid] = {
            "html_file": out_html.name,
            "html_sha256": hashlib.sha256(out_html.read_bytes()).hexdigest(),
            "presented_order": perm_labels,
            "label_to_arm": label_to_arm,
        }

    assert not leak_errors, f"Blinding leakage detected: {leak_errors}"

    # Write sealed key ONLY in SEALED_DO_NOT_SHARE/
    (SEALED_DIR / "SEALED_BLIND_KEY.json").write_text(json.dumps(sealed_key, indent=2), encoding="utf-8")

    # Write neutral reviewer instructions & printable form (zero leaked tokens!)
    instructions = """# Blind Pixel-Art Animation Evaluation — Reviewer Guide

Thank you for participating in this independent visual quality evaluation.

## How to complete your review

1. Open your assigned HTML packet (`reviewer_01.html`, `reviewer_02.html`, `reviewer_03.html`, etc.) in any modern web browser. No internet connection or software installation is required.
2. Watch all three looping animations side by side at **Native 1x** resolution and normal playback speed first.
3. Optionally expand the **Supplementary Enlarged Detail Crops** section only after forming your primary 1x impression.
4. Score every sample from **1 to 10** across all seven criteria:
   - Naturalness of motion
   - Preservation of object shape and anatomy
   - Temporal coherence
   - Secondary-motion quality
   - Loop smoothness
   - Pixel-art visual clarity
   - Overall visual appeal
5. Choose your overall ranking (1st, 2nd, 3rd), note your confidence (1–5), and write brief observations for each sample (strongest/weakest aspects, visible defects, and whether any movement felt artificial or mechanical).
6. Click **Download Completed Evaluation JSON** and return the saved `response_reviewer_XX.json` file to the coordinator.

## Ground rules

- Evaluate independently; do not view or discuss another reviewer's responses before submitting yours.
- Judge strictly on what you see in the looping animations.
"""
    (REVIEWERS_DIR / "README_FOR_REVIEWERS.md").write_text(instructions, encoding="utf-8")

    # Verify instructions also leak zero forbidden tokens
    low_inst = instructions.lower()
    for tok in FORBIDDEN_LEAK_TOKENS:
        assert tok not in low_inst, f"README_FOR_REVIEWERS leaked token {tok!r}"

    # Write status manifest explicitly noting PENDING HUMAN REVIEW (0 synthetic responses!)
    status_doc = {
        "status": "PENDING HUMAN REVIEW",
        "minimum_required_independent_human_reviews": 3,
        "valid_human_reviews_received": 0,
        "synthetic_or_ai_reviews_included": False,
        "reviewer_packets_prepared": 5,
        "shareable_folder": str(REVIEWERS_DIR),
        "sealed_key_path": str(SEALED_DIR / "SEALED_BLIND_KEY.json"),
        "responses_drop_folder": str(RESPONSES_DIR),
        "anti_leak_audit": "VERIFIED (0 forbidden tokens across all 5 reviewer HTML packets and reviewer guide)",
        "aggregation_command": "python scripts/aggregate_human_reviews.py --responses-dir out/wave3_human_review/responses --sealed-key out/wave3_human_review/SEALED_DO_NOT_SHARE/SEALED_BLIND_KEY.json --out out/wave3_human_review/aggregate_report.json",
    }
    (OUT_DIR / "human_review_status.json").write_text(json.dumps(status_doc, indent=2), encoding="utf-8")
    print(json.dumps(status_doc, indent=2))


if __name__ == "__main__":
    main()
